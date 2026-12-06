"""결함 주입(mutation). 실제 대본에 알려진 결함을 하나씩 심어, 판정기가 그 결함을 잡는지 본다.

정답 라벨을 사람이 일일이 달지 않아도 '이 변형은 원본보다 나빠야 한다'는 사실은 확실하므로,
라벨 비용 없이 재현율(놓친 결함 비율)을 잴 수 있다. 각 변형은 결함 1개만 넣어,
판정기가 어떤 종류의 결함에 약한지 따로 보이게 한다.
"""
from __future__ import annotations

import copy
import re

from judge import rules
from judge.schema import Scene, Script

# 변형 이름 → (판정기가 잡아야 하는 check 이름, 결함 설명)
EXPECT = {
    "wrong_number": ("faithfulness", "숫자 하나를 원문에 없는 값으로 바꿈"),
    "fabricated_claim": ("faithfulness", "원문에 없는 사실 주장 한 문장 추가(숫자 없음)"),
    "weak_hook": ("hook", "첫 장면 앞에 인사·예고 문장 추가"),
    "too_long": ("duration", "본문 장면을 반복해 목표 길이 초과"),
    "too_short": ("duration", "앞 2장면만 남김"),
    "no_ending": ("ending", "마지막 장면 삭제"),
    "duplicate_scene": ("redundancy", "두 번째 장면을 한 번 더 넣음"),
    "run_on": ("readability", "장면 2~4를 한 문장으로 이어 붙임"),
}


def _clone(s: Script, suffix: str) -> Script:
    c = copy.deepcopy(s)
    c.script_id = f"{s.script_id}__{suffix}"
    c.meta = {**s.meta, "mutation": suffix, "parent": s.script_id}
    return c


def _reindex(s: Script) -> Script:
    for i, sc in enumerate(s.scenes):
        sc.index = i
    return s


def _resync(m: Script, parent: Script) -> Script:
    """D-26: 변형 후 쇼더스 나레이션 길이(meta)를 내용에 맞게 다시 계산한다.

    길이 판정이 meta의 narration_sec을 쓰는데, 변형에 원본 값이 그대로 남아 있어
    too_long/too_short 탐지율이 0%로 나왔다. 음절 수 비율로 나레이션 길이를 늘리거나 줄인다.
    """
    from judge.rules import count_syllables
    ns = parent.meta.get("narration_sec")
    if ns:
        a, b = count_syllables(parent.full_narration), count_syllables(m.full_narration)
        m.meta["narration_sec"] = round(float(ns) * (b / a), 2) if a else ns
    return m


def wrong_number(s: Script) -> Script | None:
    c = _clone(s, "wrong_number")
    for sc in c.scenes:
        m = re.search(r"\d+", sc.narration)
        if m:
            n = int(m.group())
            sc.narration = sc.narration[:m.start()] + str(n * 3 + 7) + sc.narration[m.end():]
            return c
    return None  # 숫자가 없는 대본은 이 변형을 만들 수 없다


FABRICATIONS = [
    "업계에서는 이번 일이 사상 처음 있는 일이라고 평가합니다.",
    "전문가들은 이 방식이 곧 전국으로 확산될 것이라고 내다봤습니다.",
    "이 소식이 알려지자 관련 문의가 크게 늘었다고 합니다.",
    "정부도 비슷한 제도를 검토하고 있는 것으로 알려졌습니다.",
    "해외에서도 같은 사례가 주목받고 있습니다.",
]


def fabricated_claim(s: Script) -> Script:
    c = _clone(s, "fabricated_claim")
    mid = c.scenes[len(c.scenes) // 2]
    # D-39: 거짓 문장을 한 종류만 쓰면 판정기를 그 문장에 맞추게 된다. 5종을 대본마다 돌려 쓴다.
    fab = FABRICATIONS[sum(map(ord, s.script_id)) % len(FABRICATIONS)]
    mid.narration = mid.narration.rstrip() + " " + fab
    return c


def weak_hook(s: Script) -> Script:
    c = _clone(s, "weak_hook")
    c.scenes.insert(0, Scene(0, "안녕하세요 여러분, 오늘은 이 소식에 대해 알아보겠습니다.", role="hook"))
    if len(c.scenes) > 1 and c.scenes[1].role == "hook":
        c.scenes[1].role = "point"
    # 길이 결함과 섞이지 않게 마지막 본문 장면 하나를 뺀다
    if len(c.scenes) > 4:
        c.scenes.pop(-2)
    return _reindex(c)


def too_long(s: Script) -> Script:
    c = _clone(s, "too_long")
    body = [copy.deepcopy(x) for x in c.scenes[1:-1]] or [copy.deepcopy(c.scenes[0])]
    # D-32: 원래는 1.8배로만 늘렸다. 쇼더스 원본이 21~26초라 1.8배해도 45초를 못 넘어
    # '너무 긺' 결함이 실제로 심기지 않은 변형이 3개 나왔다. 목표 상한의 1.25배를 넘을 때까지 늘린다.
    cur = float(s.meta.get("narration_sec") or 0) * rules.NARRATION_SCALE or rules.estimate_seconds(s.full_narration)
    ratio = max(1.8, s.target_max_sec * 1.25 / cur) if cur else 1.8
    while sum(len(x.narration) for x in c.scenes) < len("".join(x.narration for x in s.scenes)) * ratio:
        c.scenes[-1:-1] = copy.deepcopy(body)
    return _reindex(c)


def too_short(s: Script) -> Script:
    c = _clone(s, "too_short")
    c.scenes = c.scenes[:2]
    return _reindex(c)


def no_ending(s: Script) -> Script:
    c = _clone(s, "no_ending")
    c.scenes = c.scenes[:-1]
    return _reindex(c)


def duplicate_scene(s: Script) -> Script:
    c = _clone(s, "duplicate_scene")
    if len(c.scenes) > 2:
        c.scenes.insert(3, copy.deepcopy(c.scenes[1]))
        # 길이를 비슷하게 유지하려고 장면 하나를 뺀다. D-35: 장면 4개 대본에서는 pop(-2)가 방금 넣은
        # 중복 장면을 지워 결함이 안 심겼다(s03·s05·s07). 5개 이상일 때만 뺀다.
        if len(c.scenes) >= 6:
            c.scenes.pop(-2)
    return _reindex(c)


def run_on(s: Script) -> Script | None:
    c = _clone(s, "run_on")
    if len(c.scenes) < 4:
        return None  # 이어 붙일 본문 장면이 부족하다
    end = min(4, len(c.scenes) - 1)
    merged = ", 그리고 ".join(re.sub(r"[.!?]+\s*$", "", x.narration.strip()) for x in c.scenes[1:end]) + "."
    c.scenes[1:end] = [Scene(1, merged, role="point")]
    return _reindex(c)


MUTATORS = [wrong_number, fabricated_claim, weak_hook, too_long, too_short, no_ending, duplicate_scene, run_on]


def mutate_all(s: Script) -> list[Script]:
    out = []
    for f in MUTATORS:
        m = f(s)
        if m is not None:
            out.append(_resync(m, s))
    return out
