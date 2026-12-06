"""규칙 기반 검사. 결과가 항상 같고, 비용이 0이고, 근거를 정확히 짚을 수 있는 것만 여기서 본다.

각 검사는 Finding 목록을 돌려준다. severity:
  - "block": 렌더링하면 안 되는 결함 (보류 사유)
  - "warn" : 점수를 깎는 결함
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .schema import Script

# 한국어 TTS 내레이션 속도. 방송 아나운서 평균이 분당 약 300음절(초당 5음절)이라는
# 일반적인 수치를 기본값으로 두고, 쇼더스 실제 영상 길이로 보정한다(DECISIONS.md D-07 참고).
SYLLABLES_PER_SEC = 5.0
SCENE_PAUSE_SEC = 0.3          # 장면 전환마다 생기는 쉼
HOOK_MAX_SEC = 6.0             # 첫 문장이 이보다 길면 요점이 늦게 나온다 (D-24: 3초×1.5에서 바꿈)
MAX_SENTENCE_SYLLABLES = 40    # 한 호흡으로 읽기 어려운 문장 기준
MAX_SCENE_SEC = 10.0           # 한 장면이 이보다 길면 화면이 오래 멈춘다 (D-24: 실제 쇼더스 섹션은 대부분 5~7초)
# 쇼더스 narration_sec(TTS 1.1배속 추정) → 실제 나레이션 오디오 길이 보정 배율 (D-25).
# s01: 쇼더스 추정 23.29초, 디자인 단계에서 만들어진 실제 나레이션 오디오 25.37초 → 1.089배. 표본 1개다.
NARRATION_SCALE = 25.37 / 23.29

WEAK_HOOK_PATTERNS = [
    r"^(안녕하세요|여러분 안녕)",
    r"^오늘은\s",
    r"^이번\s?(영상|시간)에서는",
    r"에 대해\s?(알아|소개해)",
    r"^지금부터",
    r"정리해\s?드(립|릴)",        # 예고형: "~를 정리해 드립니다"(s06)
]
ENDING_CUES = [
    r"[?？]$", r"(구독|좋아요|댓글|팔로우)", r"(정리하면|결론적으로|한마디로|핵심은)",
    r"(기억해|확인해\s?보세요|해\s?보세요|챙기세요|잊지\s?마세요|하세요|입으세요)",
]
# D-24: '(다음|앞으로|이제)'는 뺐다. s09 마지막 문장 "제미나이는 이제 ~ 됐습니다"처럼 사실 진술에도 걸려
# 마무리가 없는 대본을 통과시켰다.

# 원문이 스스로 결론·질문·당부를 말하는 문장 표시 (그 문장이 대본에 살아남았는지 본다)
TAKEAWAY_CUES = [r"하고\s?싶은\s?말", r"결론", r"핵심은", r"정리하면", r"요약하면", r"[?？]\s*$",
                 r"(하세요|해\s?보세요|마세요)[.!]?\s*$"]
CTA_CUES = ENDING_CUES

HANGUL = re.compile(r"[가-힣]")
LATIN_WORD = re.compile(r"[A-Za-z]+")
DIGITS = re.compile(r"\d")


@dataclass
class Finding:
    check: str
    severity: str           # block | warn | info
    message: str
    scene: int | None = None
    evidence: str = ""


def count_syllables(text: str) -> float:
    """읽는 데 걸리는 양을 음절 수로 근사한다.

    한글은 글자 1개 = 1음절. 영어 단어는 평균 2음절, 숫자는 한 자리당 1.5음절로 본다
    (예: 2026 → '이천이십육' 5음절이라 자릿수보다 길게 읽힌다).
    """
    n = len(HANGUL.findall(text))
    n += 2 * len(LATIN_WORD.findall(text))
    n += 1.5 * len(DIGITS.findall(text))
    return n


def estimate_seconds(text: str) -> float:
    return count_syllables(text) / SYLLABLES_PER_SEC


def _rate_factor(script: Script) -> float:
    """쇼더스 실제 낭독 속도에 맞추는 배율. narration_sec이 있으면 대본별로 계산한다(D-24)."""
    ns = script.meta.get("narration_sec")
    syl = count_syllables(script.full_narration)
    if not ns or not syl:
        return 1.0
    real = float(ns) * NARRATION_SCALE
    return real / (syl / SYLLABLES_PER_SEC)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。？！])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def check_duration(script: Script) -> tuple[list[Finding], float]:
    # D-19: 쇼더스가 계산한 나레이션 길이가 있으면 그것을 쓴다(실제 TTS 속도 반영). 없으면 음절 추정.
    if script.meta.get("narration_sec"):
        total = float(script.meta["narration_sec"]) * NARRATION_SCALE
    else:
        total = sum(
            s.duration_sec if s.duration_sec else estimate_seconds(s.narration) + SCENE_PAUSE_SEC
            for s in script.scenes
        )
    out: list[Finding] = []
    lo, hi = script.target_min_sec, script.target_max_sec
    # D-28(Q-04 기본값): 짧은 쪽은 보류하지 않고 검토로 보낸다. 쇼더스는 35초 요청에 21~26초를 만드는 게
    # 보통이라(11개 중 9개) 짧다고 보류하면 대부분이 막힌다. 짧은 영상은 렌더링해도 망가지진 않으니
    # "원문 내용 보강" 수정 제안과 함께 사람이 고르게 한다. 긴 쪽은 플랫폼 규격(45초)을 넘으므로 보류 유지.
    if total < lo:
        out.append(Finding("duration", "warn",
                           f"예상 길이 {total:.1f}초로 목표({lo:.0f}~{hi:.0f}초)보다 짧음 → 원문 내용(빠진 결론·사례)을 보강해 재생성 권장"))
    elif total > hi * 1.1:
        out.append(Finding("duration", "block", f"예상 길이 {total:.1f}초로 목표({lo:.0f}~{hi:.0f}초)보다 김"))
    elif total > hi:
        out.append(Finding("duration", "warn", f"예상 길이 {total:.1f}초로 목표 경계에 걸침"))
    return out, total


def check_hook(script: Script) -> list[Finding]:
    if not script.scenes:
        return [Finding("hook", "block", "장면이 없음")]
    first = script.scenes[0].narration.strip()
    out: list[Finding] = []
    if script.scenes[0].role and script.scenes[0].role != "hook":
        out.append(Finding("hook", "warn", f"첫 섹션 역할이 hook이 아님({script.scenes[0].role})", scene=0))
    first_sentence = split_sentences(first)[0] if first else ""
    for pat in WEAK_HOOK_PATTERNS:
        if re.search(pat, first_sentence):
            out.append(Finding("hook", "warn", "첫 문장이 인사·예고형이라 시청자를 붙잡는 내용이 아님",
                               scene=script.scenes[0].index, evidence=first_sentence))
            break
    sec = estimate_seconds(first_sentence) * _rate_factor(script)
    if sec > HOOK_MAX_SEC:
        out.append(Finding("hook", "warn", f"첫 문장이 약 {sec:.1f}초로 길어 3초 안에 요점이 안 나옴",
                           scene=script.scenes[0].index, evidence=first_sentence))
    return out


def check_sentences(script: Script) -> list[Finding]:
    out: list[Finding] = []
    for s in script.scenes:
        for sent in split_sentences(s.narration):
            n = count_syllables(sent)
            if n > MAX_SENTENCE_SYLLABLES:
                out.append(Finding("readability", "warn", f"한 문장이 약 {n:.0f}음절로 길어 듣기 어려움",
                                   scene=s.index, evidence=sent))
        nums = re.findall(r"\d[\d,.]*", s.narration)
        if len(nums) >= 3:
            out.append(Finding("readability", "warn", f"한 장면에 숫자가 {len(nums)}개라 귀로 따라가기 어려움",
                               scene=s.index, evidence=", ".join(nums)))
    return out


def check_scenes(script: Script) -> list[Finding]:
    out: list[Finding] = []
    if len(script.scenes) < 3:
        out.append(Finding("structure", "warn", f"장면이 {len(script.scenes)}개뿐이라 화면 전환이 거의 없음"))
    for s in script.scenes:
        if not s.narration.strip():
            out.append(Finding("structure", "block", "내레이션이 비어 있는 장면", scene=s.index))
            continue
        sec = s.duration_sec or estimate_seconds(s.narration) * _rate_factor(script)
        if sec > MAX_SCENE_SEC:
            out.append(Finding("structure", "warn", f"한 장면이 약 {sec:.1f}초로 길어 화면이 오래 멈춤",
                               scene=s.index, evidence=s.narration[:60]))
    return out


def _ngrams(text: str, n: int = 4) -> set[str]:
    t = re.sub(r"\s+", "", text)
    return {t[i:i + n] for i in range(max(0, len(t) - n + 1))}


def check_repetition(script: Script) -> list[Finding]:
    out: list[Finding] = []
    grams = [_ngrams(s.narration) for s in script.scenes]
    for i in range(len(grams)):
        for j in range(i + 1, len(grams)):
            a, b = grams[i], grams[j]
            if not a or not b:
                continue
            overlap = len(a & b) / min(len(a), len(b))
            if overlap >= 0.6:
                out.append(Finding("redundancy", "warn",
                                   f"{script.scenes[i].index}번과 {script.scenes[j].index}번 장면 내용이 {overlap:.0%} 겹침",
                                   scene=script.scenes[j].index, evidence=script.scenes[j].narration[:60]))
    return out


def check_ending(script: Script) -> list[Finding]:
    if not script.scenes:
        return []
    last = script.scenes[-1].narration.strip()
    if any(re.search(p, last) for p in ENDING_CUES):
        return []
    return [Finding("ending", "warn", "마지막 장면에 정리·질문·행동 유도가 없어 영상이 갑자기 끝나는 느낌",
                    scene=script.scenes[-1].index, evidence=last[:60])]


def check_roles(script: Script) -> list[Finding]:
    """D-23: 쇼더스 섹션 역할 표기와 실제 내용이 맞는지 본다.

    실제 대본 11개 중 cta 칸이 있는 7개에서 행동 유도는 1개뿐이었다(관찰-2).
    역할 표기를 믿고 '마무리가 있다'고 보면 안 된다.
    """
    out: list[Finding] = []
    roles = [s.role for s in script.scenes if s.role]
    if not roles:
        return out
    for s in script.scenes:
        t = s.narration.strip()
        if s.role == "cta" and not any(re.search(p, t) for p in CTA_CUES):
            out.append(Finding("roles", "warn", "cta 섹션인데 행동 유도·질문·정리가 없고 사실 진술임",
                               scene=s.index, evidence=t[:60]))
        elif s.role == "quote" and not re.search(r"[\"“”']|라고|말했|밝혔|조언", t):
            out.append(Finding("roles", "warn", "quote 섹션인데 누가 한 말인지 드러나지 않음", scene=s.index, evidence=t[:60]))
        elif s.role == "stat" and not DIGITS.search(t):
            out.append(Finding("roles", "warn", "stat 섹션인데 숫자가 없음", scene=s.index, evidence=t[:60]))
    return out


def _cgrams(text: str, n: int = 3) -> set[str]:
    t = re.sub(r"[^가-힣A-Za-z0-9]", "", text)
    return {t[i:i + n] for i in range(max(0, len(t) - n + 1))}


def check_takeaway(script: Script) -> list[Finding]:
    """원문이 스스로 밝힌 결론·질문·당부가 대본에서 사라졌는지 본다 (관찰-1: s01 '메뉴는 적을수록 좋다' 누락).

    규칙으로는 '원문이 결론이라고 표시한 문장'만 찾을 수 있다. 표시 없는 핵심 메시지는 LLM의
    core_message 기준이 맡는다. 그래서 warn만 낸다.
    """
    if not script.source_text.strip():
        return []
    sents = split_sentences(re.sub(r"\n+", "\n", script.source_text))
    tail = sents[-4:]                       # 결론은 보통 끝에 온다
    marked = [x for x in tail if any(re.search(p, x) for p in TAKEAWAY_CUES)]
    if not marked:
        return []
    # 표시 문장과 그 바로 뒤 문장(“하고 싶은 말은 하나다. 메뉴는 적을수록 좋다.”)을 묶어 본다
    idx = sents.index(marked[0])
    target = " ".join(sents[idx: idx + 2])
    tg, sg = _cgrams(target), _cgrams(script.full_narration)
    if not tg:
        return []
    overlap = len(tg & sg) / len(tg)
    if overlap < 0.25:
        return [Finding("takeaway", "warn", f"원문의 결론·질문·당부가 대본에 없음(겹침 {overlap:.0%})",
                        evidence=target[:80])]
    return []


NUM_TOKEN = re.compile(r"\d+(?:[.,]\d+)*\s*(?:%|퍼센트|원|만|억|조|명|개|년|월|일|배|위|시간|분|초|km|kg)?")


def _norm_num(tok: str) -> str:
    return re.sub(r"[\s,]", "", tok).replace("퍼센트", "%")


def _derivable(digits: str, src_digits: set[str]) -> bool:
    """원문 숫자로 바꿔 말할 수 있는 값인가 (70% → 10건 중 7건, 12만 → 120000 등).

    D-09: 첫 실행에서 '10건 중 7건'(원문 70%)을 지어낸 숫자로 보고 보류하는 오탐이 났다.
    재표현을 전부 잡는 건 규칙으로 불가능하므로, 흔한 변환(자릿수 0 붙이기·떼기, 비율의 분자·분모)만
    허용하고 나머지는 LLM 사실 확인에 맡긴다.
    """
    if not digits:
        return True
    for s in src_digits:
        if not s:
            continue
        if s.rstrip("0") == digits.rstrip("0") and s.rstrip("0"):
            return True  # 70 ↔ 7, 12 ↔ 120000
    return digits in {"1", "10", "100", "1000"}  # '10명 중', '100명 중' 같은 분모


def check_numbers_against_source(script: Script) -> list[Finding]:
    """대본의 숫자가 원문에 없으면 지어낸 수치일 가능성이 높다.

    의미 수준의 사실 확인은 LLM 판정이 맡고, 여기서는 가장 흔하고 치명적인 '숫자 환각'만
    값싸게 잡는다. 바꿔 말한 수치를 규칙이 다 알 수는 없으므로, 원문 숫자로 설명되지 않는 값은
    '확인 필요'(warn)로만 표시하고 보류 여부는 LLM의 주장 단위 판정이 정한다(D-09).
    """
    if not script.source_text.strip():
        return [Finding("faithfulness", "info", "원문이 없어 숫자 대조를 건너뜀")]
    src_nums = {_norm_num(m.group()) for m in NUM_TOKEN.finditer(script.source_text)}
    src_digits = {re.sub(r"\D", "", n) for n in src_nums}
    out: list[Finding] = []
    for s in script.scenes:
        for m in NUM_TOKEN.finditer(s.narration):
            tok = _norm_num(m.group())
            digits = re.sub(r"\D", "", tok)
            if not digits:
                continue
            if tok in src_nums or digits in src_digits:
                continue
            if _derivable(digits, src_digits):
                continue
            out.append(Finding("faithfulness", "warn", f"원문에서 확인되지 않는 숫자 '{m.group().strip()}'",
                               scene=s.index, evidence=s.narration[:80]))
    return out


def run_all(script: Script) -> tuple[list[Finding], dict]:
    findings: list[Finding] = []
    dur_f, total = check_duration(script)
    findings += dur_f
    findings += check_hook(script)
    findings += check_sentences(script)
    findings += check_scenes(script)
    findings += check_repetition(script)
    findings += check_ending(script)
    findings += check_roles(script)
    findings += check_takeaway(script)
    findings += check_numbers_against_source(script)
    stats = {
        "estimated_sec": round(total, 1),
        "duration_source": "shortus_narration_sec" if script.meta.get("narration_sec") else "syllable_estimate",
        "scene_count": len(script.scenes),
        "syllables": round(count_syllables(script.full_narration)),
    }
    return findings, stats
