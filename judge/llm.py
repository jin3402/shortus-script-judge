"""LLM 판정. 규칙으로 못 보는 '의미' 쪽 기준(훅의 힘, 메시지 명확성, 원문 충실성)을 본다.

설계 원칙
- LLM은 점수만 내지 않고, 판단 근거로 대본 문장을 그대로 인용해야 한다.
  인용이 대본에 실제로 없으면 그 항목은 무효로 처리한다(근거 없는 점수 차단).
- 사실 충실성은 '점수'가 아니라 주장 단위 판정(지지/근거없음/모순)으로 받는다.
  점수 하나로 뭉개면 어떤 문장이 틀렸는지 알 수 없어서 수정에 못 쓴다.
- API 키(ANTHROPIC_API_KEY)가 없으면 LLM 판정을 건너뛰고 규칙 판정만 낸다(결과에 표시).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from . import grounding
from .schema import Script

CRITERIA = {
    "hook": "첫 장면이 3초 안에 시청자가 계속 볼 이유(놀라운 사실, 질문, 갈등, 이득)를 주는가",
    "clarity": "영상 전체가 하나의 핵심 메시지로 모이고, 장면 순서가 논리적으로 이어지는가",
    # D-23: 쇼더스 실제 대본에서 가장 자주 본 결함이 '원문의 결론·당부가 빠짐'(s01·s11)이라 따로 본다.
    "core_message": "원문 글쓴이가 가장 하고 싶었던 말(결론·교훈·당부·핵심 주장)이 대본에 살아 있고, 원문의 주장을 화자의 단정으로 바꾸지 않았는가",
    "visual_fit": "각 장면이 화면 하나로 보여줄 수 있는 한 가지 내용만 담고 있는가",
    "spoken_style": "귀로 들었을 때 자연스러운 구어체이고, 원문 문어체·나열을 그대로 옮기지 않았는가",
    "ending": "마지막 장면이 정리, 여운, 질문, 행동 유도 중 하나로 끝나 갑자기 끊기지 않는가",
}

SYSTEM = (
    "너는 숏폼(30~45초 세로 영상) 대본 편집자다. 렌더링 전에 대본 품질을 판정한다. "
    "반드시 JSON만 출력한다. 근거(evidence)는 대본에 있는 문장을 한 글자도 바꾸지 말고 그대로 인용한다."
)


def _prompt(script: Script) -> str:
    scenes = "\n".join(f"[{s.index}] {s.narration}" for s in script.scenes)
    crit = "\n".join(f"- {k}: {v}" for k, v in CRITERIA.items())
    return f"""## 원문
{script.source_text[:6000]}

## 대본 (장면 번호와 내레이션)
{scenes}

## 할 일
1) 아래 기준마다 1~5점(5가 최고)을 주고, 점수의 근거가 되는 대본 문장 1개를 evidence로 그대로 인용하고,
   점수가 4점 미만이면 고칠 방향을 fix에 한 문장으로 적어라.
{crit}

2) 대본에서 사실을 주장하는 문장(숫자, 인물, 사건, 인과, 비교)을 모두 claims로 뽑고,
   원문과 대조해 label을 supported(원문이 뒷받침) / unsupported(원문에 없음) / contradicted(원문과 다름) 중 하나로 정하라.
   supported면 source_quote에 원문 문장을 그대로 인용하라. 의견이나 감탄은 claims에 넣지 마라.

## 출력 JSON 형식
{{"scores": {{"hook": {{"score": 1, "evidence": "", "fix": ""}}, ...}},
  "claims": [{{"scene": 0, "claim": "", "label": "supported", "source_quote": ""}}]}}"""


# D-30: 과제 기본값인 최신 Claude. 비용을 줄이려면 JUDGE_MODEL=claude-sonnet-5-5.
DEFAULT_MODEL = "claude-opus-5-5"


# D-36: 로컬 LLM(Ollama). API 크레딧 없이 같은 프롬프트·같은 근거 검증으로 돌린다.
# JUDGE_BACKEND=ollama 로 켠다. 기본 모델 qwen2.5:7b (한국어·JSON 출력이 안정적, 16GB 메모리에서 동작).
OLLAMA_MODEL = "qwen2.5:7b"


def _backend() -> str:
    return os.getenv("JUDGE_BACKEND", "anthropic")


def _model() -> str:
    return os.getenv("JUDGE_MODEL", OLLAMA_MODEL if _backend() == "ollama" else DEFAULT_MODEL)


def _call_ollama(prompt: str) -> tuple[str, str]:
    import urllib.request
    model = _model()
    body = {"model": model, "stream": False, "format": "json",
            # 로컬 모델은 temperature를 받으므로 0으로 고정한다. 원문이 길어 문맥 창을 넓힌다.
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    req = urllib.request.Request(f"{host}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=600) as r:
        res = json.loads(r.read())
    return res["message"]["content"], f"ollama/{model}"


def _call(prompt: str) -> tuple[str, str]:
    """기본은 Anthropic 공식 SDK. 키는 ANTHROPIC_API_KEY 환경변수로만 받는다."""
    if _backend() == "ollama":
        return _call_ollama(prompt)
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("no_api_key")
    import anthropic  # 선택 의존성: 규칙만 쓸 때는 설치하지 않아도 된다

    model = _model()
    client = anthropic.Anthropic()
    # Opus 5.5는 temperature를 받지 않고 생각(thinking)이 항상 켜져 있다. 깊이는 effort로 정한다.
    # 안전 분류기가 거절하면 서버가 다른 모델로 이어서 답하게 한다(fallbacks="default").
    res = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": os.getenv("JUDGE_EFFORT", "medium")},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if res.stop_reason == "refusal":
        raise ValueError("refusal")
    text = "".join(b.text for b in res.content if b.type == "text")
    return text, res.model


CACHE_DIR = Path(os.getenv("JUDGE_CACHE", "reports/llm_cache"))


def _cached_call(prompt: str, cache: bool = True) -> tuple[str, str]:
    """D-34: 같은 프롬프트·모델의 응답을 디스크에 저장해 다시 실행할 때 비용을 또 쓰지 않는다.
    반복 안정성 측정(--repeat)은 cache=False로 캐시를 건너뛴다."""
    model = _backend() + ":" + _model()
    if not cache or os.getenv("JUDGE_NO_CACHE"):
        return _call(prompt)
    key = hashlib.sha256((model + "\n" + SYSTEM + "\n" + prompt).encode()).hexdigest()[:24]
    f = CACHE_DIR / f"{key}.json"
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        return d["raw"], d["model"]
    raw, used = _call(prompt)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"model": used, "raw": raw}, ensure_ascii=False), encoding="utf-8")
    return raw, used


def _norm(t: str) -> str:
    return re.sub(r"[\s\"'“”‘’.,!?…·]", "", t)


def judge(script: Script, temperature: float | None = None, cache: bool = True) -> dict:
    # temperature 인자는 하위 호환용으로 남겨 두고 쓰지 않는다(Opus 5.5는 받지 않음).
    prompt = _prompt(script)
    try:
        raw, model = _cached_call(prompt, cache)
    except RuntimeError:
        return {"available": False, "reason": "API 키가 없어 LLM 판정을 건너뜀"}
    except ValueError:
        return {"available": False, "reason": "모델이 응답을 거절함"}
    except Exception as e:  # API 오류(잔액 부족·요청 한도 등): 판정 전체를 멈추지 않고 규칙만으로 간다
        return {"available": False, "reason": f"LLM 호출 실패: {type(e).__name__}"}
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group() if m else raw)
    except json.JSONDecodeError:
        return {"available": False, "reason": "LLM 응답이 JSON이 아님"}
    if not isinstance(data, dict):
        return {"available": False, "reason": "LLM 응답 형식이 다름"}

    script_text = _norm(" ".join(s.narration for s in script.scenes))
    source_text = _norm(script.source_text)

    scores = {}
    for key in CRITERIA:
        item = (data.get("scores") or {}).get(key) if isinstance(data.get("scores"), dict) else None
        if not isinstance(item, dict):
            item = {}
        # D-37: 프롬프트가 "[번호] 내레이션" 형식으로 대본을 보여주므로 모델이 인용 앞에 장면 번호를 붙이기도 한다.
        # 번호 표시만 떼고, 나머지 인용은 그대로 대본과 대조한다.
        ev = re.sub(r"^\s*\[\d+\]\s*", "", item.get("evidence", "") or "")
        grounded = bool(ev) and _norm(ev) in script_text
        scores[key] = {
            "score": item.get("score") if grounded else None,
            "raw_score": item.get("score"),
            "evidence": ev,
            "grounded": grounded,
            "fix": item.get("fix", ""),
        }

    claims = []
    for c in data.get("claims") or []:
        if not isinstance(c, dict):  # 작은 모델은 형식을 어기기도 한다(문자열만 냄). 그런 항목은 버린다.
            continue
        label = c.get("label", "unsupported")
        quote = c.get("source_quote", "")
        # 'supported'라고 하면서 원문 인용이 실제 원문에 없으면 믿지 않는다.
        if label == "supported" and (not quote or _norm(quote) not in source_text):
            label = "unsupported"
            c["downgraded"] = True
        c["label"] = label
        c.setdefault("check", "overall")
        claims.append(c)

    # D-39: 원문과 겹침이 낮은 문장만 골라 좁은 질문으로 한 번 더 확인한다.
    grounding_error = None
    grounding_ran = False
    if os.getenv("JUDGE_GROUNDING", "1") != "0":
        cands = grounding.candidates(script)
        grounding_ran = True
        if cands:
            try:
                graw, _ = _cached_call(grounding.build_prompt(cands), cache)
                claims += grounding.parse(graw, cands, source_text, _norm)
            except Exception as e:
                grounding_error = type(e).__name__

    return {"available": True, "model": model, "scores": scores, "claims": claims,
            "grounding_error": grounding_error, "grounding_ran": grounding_ran and not grounding_error}
