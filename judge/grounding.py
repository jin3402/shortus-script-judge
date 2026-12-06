"""문장 단위 근거 확인 (D-39). 작은 모델에게도 맡길 수 있게 질문을 좁힌다.

1) 코드가 대본 문장마다 원문 문장과의 글자 3-gram 겹침을 계산한다.
   겹침이 낮은 문장만 '원문에 없을 수 있는 문장' 후보로 고른다. (같은 11개 대본에서 측정:
   일부러 넣은 거짓 문장 55개 중 54개, 쇼더스가 만든 문장 52개 중 12개가 후보가 됨)
2) 후보 문장마다 겹침이 높은 원문 문장 5개를 붙여, LLM에게 "이 발췌로 뒷받침되나"만 묻는다.
   대본 전체를 보고 여러 기준을 한꺼번에 매기는 것보다 7B 모델이 훨씬 안정적으로 답한다.
3) LLM이 supported라고 하면 인용한 원문 문장이 실제 원문에 있는지 코드가 확인한다. 없으면 unsupported.

규칙이 후보를 찾고 LLM이 최종 판정한다는 원칙(D-09)을 숫자 밖의 사실 주장까지 넓힌 것이다.
"""
from __future__ import annotations

import json
import re

from . import rules
from .schema import Script

OVERLAP_BELOW = 0.25   # 이보다 겹침이 낮으면 후보
EXCERPTS = 5
# D-40: '사실 주장이 아닌 문장'은 모델이 아니라 코드가 정한다. 7B 모델에게 not_claim 선택지를 주자
# 일부러 넣은 거짓 문장("업계에서는 ~라고 평가합니다")까지 not_claim으로 넘겼다(s02·s04·s10).
NOT_CLAIM = [r"[?？]\s*$", r"(부탁드립니다|하세요|해\s?보세요|마세요|챙기세요)[.!]?\s*$",
             r"(구독|좋아요|댓글|팔로우)"] + rules.WEAK_HOOK_PATTERNS

PROMPT = """원문 발췌와 숏폼 대본 문장을 비교해 대본 문장마다 판정한다. JSON만 출력한다.

판정 기준
- supported: 대본 문장의 사실이 원문 발췌에 있다 (바꿔 말해도 뜻이 같으면 supported)
- unsupported: 원문 발췌에 없는 새 사실이 들어 있다 (평가, 반응, 전망, 수치, 사건, 다른 사람의 말 등)
- contradicted: 원문 발췌와 어긋난다
supported이면 quote에 근거가 된 원문 발췌 문장을 한 글자도 바꾸지 말고 그대로 적는다.

{items}

출력 형식: {{"items": [{{"id": 1, "label": "supported", "quote": ""}}]}}"""


def _overlap(sent: str, src: str) -> float:
    g = rules._ngrams(sent, 3)
    return len(g & rules._ngrams(src, 3)) / len(g) if g else 1.0


def candidates(script: Script) -> list[dict]:
    srcs = rules.split_sentences(script.source_text)
    out = []
    for sc in script.scenes:
        for sent in rules.split_sentences(sc.narration):
            if len(re.sub(r"\s", "", sent)) < 8 or any(re.search(p, sent) for p in NOT_CLAIM):
                continue
            scored = sorted(((_overlap(sent, x), x) for x in srcs), reverse=True)
            best = scored[0][0] if scored else 0.0
            if best < OVERLAP_BELOW:
                out.append({"scene": sc.index, "sentence": sent, "overlap": round(best, 2),
                            "excerpts": [x for _, x in scored[:EXCERPTS]]})
    return out


def build_prompt(cands: list[dict]) -> str:
    blocks = []
    for i, c in enumerate(cands, 1):
        ex = "\n".join(f"  - {x}" for x in c["excerpts"])
        blocks.append(f"[{i}] 대본 문장: {c['sentence']}\n원문 발췌:\n{ex}")
    return PROMPT.format(items="\n\n".join(blocks))


def parse(raw: str, cands: list[dict], source_norm: str, norm) -> list[dict]:
    m = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(m.group() if m else raw)
    items = data.get("items") if isinstance(data, dict) else None
    got = {int(it["id"]): it for it in items or [] if isinstance(it, dict) and str(it.get("id", "")).isdigit()}
    claims = []
    for i, c in enumerate(cands, 1):
        it = got.get(i, {})
        label = it.get("label", "unsupported")
        if label not in ("supported", "unsupported", "contradicted"):
            label = "unsupported"
        quote = it.get("quote", "") or ""
        downgraded = False
        if label == "supported" and (not quote or norm(quote) not in source_norm):
            label, downgraded = "unsupported", True
        claims.append({"scene": c["scene"], "claim": c["sentence"], "label": label, "source_quote": quote,
                       "check": "grounding", "overlap": c["overlap"], "downgraded": downgraded})
    return claims
