"""규칙 결과 + LLM 결과 → 최종 판정.

판정은 세 단계다.
  - 통과(PASS): 그대로 렌더링해도 된다.
  - 보류(HOLD): 렌더링하면 안 되는 결함이 있다. 재생성하거나 사람이 고쳐야 한다.
  - 검토(REVIEW): 치명적이진 않지만 품질 점수가 낮다. 자동 수정 후 다시 판정하거나 사람이 본다.

왜 점수 하나가 아니라 단계인가: 렌더링은 비용(크레딧·시간)이 드는 결정이라
"이 대본을 지금 렌더링할까?"에 바로 답해야 한다. 점수는 그 판단의 근거로 함께 낸다.
"""
from __future__ import annotations

from dataclasses import asdict

from . import llm, rules
from .schema import Script

# 가중치: 시청 유지에 가장 크게 영향을 주는 훅과 명확성을 무겁게 둔다(DECISIONS.md D-05).
# D-31: core_message 추가로 재배분(합 1.0).
WEIGHTS = {"hook": 0.25, "clarity": 0.2, "core_message": 0.2, "visual_fit": 0.1, "spoken_style": 0.1, "ending": 0.15}
REVIEW_BELOW = 3.5   # 가중 평균이 이 아래면 검토
RULE_WARN_PENALTY = 0.15


def evaluate(script: Script, use_llm: bool = True, temperature: float = 0.0, cache: bool = True) -> dict:
    findings, stats = rules.run_all(script)
    llm_res = llm.judge(script, temperature, cache) if use_llm else {"available": False, "reason": "--no-llm"}

    reasons: list[str] = []
    blocks = [f for f in findings if f.severity == "block"]
    for f in blocks:
        reasons.append(f"[{f.check}] {f.message}" + (f" (장면 {f.scene})" if f.scene is not None else ""))

    bad_claims = []
    if llm_res.get("available"):
        claims = llm_res["claims"]
        # D-40: 문장 단위 근거 확인을 했으면 사실 판정은 그 결과만 쓴다. 대본 전체를 한 번에 보는
        # 주장 확인은 7B 모델에서 원본의 맞는 문장 대부분을 근거 없음으로 냈다(인용 형식 불일치).
        if any(c.get("check") == "grounding" for c in claims) or llm_res.get("grounding_ran"):
            claims = [c for c in claims if c.get("check") == "grounding"]
        bad_claims = [c for c in claims if c["label"] in ("contradicted", "unsupported")]
        for c in bad_claims:
            if c["label"] == "contradicted":
                reasons.append(f"[faithfulness] 원문과 다른 주장: {c.get('claim', '')} (장면 {c.get('scene')})")

    # 점수
    score = None
    if llm_res.get("available"):
        got = {k: v["score"] for k, v in llm_res["scores"].items() if v["score"] is not None}
        if got:
            wsum = sum(WEIGHTS[k] for k in got)
            score = sum(WEIGHTS[k] * s for k, s in got.items()) / wsum
    warns = [f for f in findings if f.severity == "warn"]
    rule_only_score = max(1.0, 5.0 - RULE_WARN_PENALTY * 5 * len(warns))  # 규칙만으로 낸 근사 점수
    final_score = round(score - RULE_WARN_PENALTY * len(warns), 2) if score is not None else round(rule_only_score, 2)

    # D-09: 규칙은 '원문에서 확인 안 되는 숫자'를 경고만 한다. LLM이 없으면 그 숫자가 맞는지
    # 아무도 확인하지 않은 것이므로 통과시키지 않고 검토로 보낸다.
    unverified_numbers = (not llm_res.get("available")) and any(
        f.check == "faithfulness" and f.severity == "warn" for f in findings)

    # D-28: 길이 경고(짧음·경계)는 점수와 무관하게 사람 검토로 보낸다.
    length_warn = any(f.check == "duration" and f.severity == "warn" for f in findings)

    if reasons:
        verdict = "HOLD"
    elif final_score < REVIEW_BELOW or unverified_numbers or length_warn or any(c["label"] == "unsupported" for c in bad_claims):
        verdict = "REVIEW"
    else:
        verdict = "PASS"

    return {
        "script_id": script.script_id,
        "verdict": verdict,
        "score": final_score,
        "score_source": "llm+rules" if score is not None else "rules_only",
        "hold_reasons": reasons,
        "stats": stats,
        "rule_findings": [asdict(f) for f in findings],
        "llm": llm_res,
    }


def to_markdown(res: dict) -> str:
    label = {"PASS": "통과", "REVIEW": "검토", "HOLD": "보류"}[res["verdict"]]
    lines = [f"## {res['script_id']} — {label} (점수 {res['score']}, {res['score_source']})",
             f"- 예상 길이 {res['stats']['estimated_sec']}초 · 장면 {res['stats']['scene_count']}개"]
    if res["hold_reasons"]:
        lines.append("- 보류 사유")
        lines += [f"  - {r}" for r in res["hold_reasons"]]
    if res["llm"].get("available"):
        lines.append("- 항목별 점수")
        for k, v in res["llm"]["scores"].items():
            s = v["score"] if v["score"] is not None else f"무효(근거 인용 불일치, 원점수 {v['raw_score']})"
            lines.append(f"  - {k}: {s} — \"{v['evidence']}\"" + (f" → {v['fix']}" if v.get("fix") else ""))
    else:
        lines.append(f"- LLM 판정 없음: {res['llm'].get('reason')}")
    warns = [f for f in res["rule_findings"] if f["severity"] == "warn"]
    if warns:
        lines.append("- 규칙 경고")
        lines += [f"  - [{f['check']}] {f['message']}" + (f" (장면 {f['scene']})" if f["scene"] is not None else "")
                  for f in warns]
    return "\n".join(lines)
