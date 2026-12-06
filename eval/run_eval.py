"""판정기를 믿을 수 있는지 세 가지로 확인한다.

1) 결함 탐지(mutation): 결함을 심은 변형을 판정기가 잡는가 → 결함 종류별 탐지율
2) 오탐: 사람이 '통과'라고 한 원본을 판정기가 보류하지 않는가 → 원본 오탐률
3) 사람 판정과 일치: data/labels/labels.csv 가 있으면 판정 일치율·항목 점수 순위상관
4) 안정성(--repeat N): 같은 대본을 N번 판정했을 때 판정이 뒤집히는 비율 (LLM 사용 시)

사용법
  python -m eval.run_eval data/scripts/*.json --no-llm
  python -m eval.run_eval data/scripts/*.json --repeat 3
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from pathlib import Path

from judge.schema import Script
from judge.verdict import evaluate

from .mutate import EXPECT, mutate_all

RANK = {"PASS": 0, "REVIEW": 1, "HOLD": 2}


LLM_KEY = {"hook": "hook", "ending": "ending", "readability": "spoken_style", "redundancy": "clarity"}


def _n_rule(res: dict, check: str) -> int:
    return sum(f["check"] == check and f["severity"] in ("block", "warn") for f in res["rule_findings"])


def _bad_claims(res: dict) -> set:
    """판정에 쓰인 '근거 없음·모순' 주장 문장 집합 (verdict.py와 같은 기준)."""
    llm = res.get("llm") or {}
    if not llm.get("available"):
        return set()
    claims = llm["claims"]
    if llm.get("grounding_ran"):
        claims = [c for c in claims if c.get("check") == "grounding"]
    return {re.sub(r"\s", "", str(c.get("claim", ""))) for c in claims if c["label"] in ("unsupported", "contradicted")}


def _n_bad_claims(res: dict) -> int:
    return len(_bad_claims(res))


def _llm_score(res: dict, key: str | None):
    llm = res.get("llm") or {}
    if not key or not llm.get("available"):
        return None
    return (llm["scores"].get(key) or {}).get("score")


def _keys(res: dict, check: str) -> set:
    # D-28: 길이 메시지에는 초 숫자가 들어가 길이가 조금만 바뀌어도 '새 지적'으로 잡혔다.
    # 이미 '짧음' 경고가 있는 원본을 더 줄인 변형은 새로 잡은 게 아니므로 숫자를 지우고 비교한다.
    def msg(f):
        return re.sub(r"[\d.]+초", "N초", f["message"]) if f["check"] == "duration" else f["message"]
    return {(f["check"], f["severity"], msg(f), f.get("evidence", "")) for f in res["rule_findings"]
            if f["check"] == check and f["severity"] in ("block", "warn")}


def _flagged(res: dict, base: dict, check: str) -> bool:
    """변형에서 '새로' 생긴 신호만 탐지로 센다.

    D-10: 처음엔 변형 결과에 해당 검사 경고가 있기만 하면 탐지로 셌다. 그러자 원본에 이미 있던
    경고 때문에 심지도 않은 결함까지 '잡았다'고 나와 탐지율이 100%로 부풀었다.
    원본 대비 경고 수가 늘었거나, LLM 점수가 1점 이상 떨어졌을 때만 탐지로 본다.
    """
    # D-26: 개수 비교 → '원본에 없던 지적(검사·메시지·근거가 새로운 것)이 생겼나'로 바꿈.
    # 장면을 합치면 긴 문장 경고 3개가 1개로 줄어 개수로는 놓쳤다(run_on).
    if _keys(res, check) - _keys(base, check):
        return True
    # D-40: 개수가 아니라 '원본에 없던 근거 없음 문장'이 생겼는지로 센다. 원본에 오탐 1개가 있으면
    # 거짓 문장을 잡아도 개수가 같아 놓친 것으로 셌다(s01).
    if check == "faithfulness" and _bad_claims(res) - _bad_claims(base):
        return True
    k = LLM_KEY.get(check)
    a, b = _llm_score(res, k), _llm_score(base, k)
    if a is not None and b is not None and a <= b - 1:
        return True
    return False


def _spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 3:
        return None
    def ranks(x):
        order = sorted(range(len(x)), key=lambda i: x[i])
        r = [0.0] * len(x)
        for pos, i in enumerate(order):
            r[i] = pos
        return r
    ra, rb = ranks(a), ranks(b)
    n = len(a)
    d2 = sum((ra[i] - rb[i]) ** 2 for i in range(n))
    return 1 - 6 * d2 / (n * (n * n - 1))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("paths", nargs="+")
    p.add_argument("--no-llm", action="store_true")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--mutations", default="", help="쉼표로 구분한 변형 이름만 실행 (로컬 LLM 시간 절약)")
    p.add_argument("--labels", default="data/labels/labels.csv")
    p.add_argument("--out", default="reports/eval_report.md")
    a = p.parse_args()
    use_llm = not a.no_llm

    originals = [Script.load(x) for x in a.paths]
    only = {x for x in a.mutations.split(",") if x}
    variants = [(s, m) for s in originals for m in mutate_all(s) if not only or m.meta["mutation"] in only]
    repeats = [s for s in originals for _ in range(a.repeat - 1)] if use_llm else []
    # LLM 호출은 1건에 20~30초라 병렬로 돌린다. 규칙만이면 순식간이라 상관없다.
    jobs = originals + [m for _, m in variants] + repeats
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers if use_llm else 1) as ex:
        n_first = len(originals) + len(variants)
        results = list(ex.map(lambda ix: evaluate(ix[1], use_llm=use_llm, cache=ix[0] < n_first), enumerate(jobs)))
    elapsed = time.time() - t0
    n0, n1 = len(originals), len(originals) + len(variants)
    base = {s.script_id: r for s, r in zip(originals, results[:n0])}
    var_res = results[n0:n1]
    rep_res = results[n1:]

    # 1) 결함 탐지
    det = defaultdict(lambda: [0, 0])          # mutation -> [잡음, 전체]
    worse = defaultdict(lambda: [0, 0])        # 판정이 원본보다 같거나 나빠졌는가
    misses = []
    for (s, m), r in zip(variants, var_res):
        if True:
            name = m.meta["mutation"]
            hit = _flagged(r, base[s.script_id], EXPECT[name][0])
            det[name][0] += hit
            det[name][1] += 1
            worse[name][0] += RANK[r["verdict"]] >= RANK[base[s.script_id]["verdict"]]
            worse[name][1] += 1
            if not hit:
                misses.append((m.script_id, name, r["verdict"]))

    # 2)·3) 사람 판정
    labels = {}
    lp = Path(a.labels)
    if lp.exists():
        with lp.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                labels[row["script_id"]] = row
    agree = n_lab = false_hold = human_pass = 0
    pairs = defaultdict(lambda: ([], []))
    for sid, row in labels.items():
        if sid not in base:
            continue
        n_lab += 1
        agree += row["verdict"].strip().upper() == base[sid]["verdict"]
        if row["verdict"].strip().upper() == "PASS":
            human_pass += 1
            false_hold += base[sid]["verdict"] == "HOLD"
        llm = base[sid]["llm"]
        if llm.get("available"):
            for k, v in llm["scores"].items():
                if row.get(k) and v["score"] is not None:
                    pairs[k][0].append(float(row[k]))
                    pairs[k][1].append(float(v["score"]))

    # 4) 안정성
    flips = None
    if use_llm and a.repeat > 1:
        f_n = 0
        by_id = defaultdict(set)
        score_spread = []
        for s, r in zip(repeats, rep_res):
            by_id[s.script_id].add(r["verdict"])
        for s in originals:
            vs = by_id[s.script_id] | {base[s.script_id]["verdict"]}
            f_n += len(vs) > 1
            sc = [r["score"] for x, r in zip(repeats, rep_res) if x.script_id == s.script_id] + [base[s.script_id]["score"]]
            score_spread.append(max(sc) - min(sc))
        flips = f_n / len(originals)

    lines = ["# 판정기 검증 리포트", "",
             f"- 원본 대본 {len(originals)}개, LLM 사용: {use_llm}", "",
             "## 1. 결함 탐지 (결함 1개씩 주입)", "",
             "| 결함 | 설명 | 탐지율 | 판정 유지·악화 |", "|---|---|---|---|"]
    for name, (hit, tot) in det.items():
        w = worse[name]
        lines.append(f"| {name} | {EXPECT[name][1]} | {hit}/{tot} ({hit/tot:.0%}) | {w[0]}/{w[1]} |")
    if misses:
        lines += ["", "놓친 변형:"] + [f"- {sid} ({name}) → {v}" for sid, name, v in misses]
    lines += ["", "## 2. 원본 판정 분포", ""]
    dist = defaultdict(int)
    for r in base.values():
        dist[r["verdict"]] += 1
    lines.append(", ".join(f"{k} {v}" for k, v in dist.items()))
    lines += ["", "## 3. 사람 판정과 일치", ""]
    if n_lab:
        lines.append(f"- 판정 일치: {agree}/{n_lab} ({agree/n_lab:.0%})")
        if human_pass:
            lines.append(f"- 사람이 통과로 본 대본을 보류한 비율(오탐): {false_hold}/{human_pass}")
        for k, (h, j) in pairs.items():
            rho = _spearman(h, j)
            lines.append(f"- {k} 점수 순위상관(Spearman): {rho:.2f} (n={len(h)})" if rho is not None else f"- {k}: 표본 부족")
    else:
        lines.append(f"- 라벨 파일 없음 ({a.labels})")
    if flips is not None:
        lines += ["", "## 4. 안정성", "", f"- {a.repeat}회 반복 시 판정이 바뀐 대본: {f_n}/{len(originals)} ({flips:.0%})",
                  f"- 같은 대본 점수 최대-최소 차: 평균 {sum(score_spread)/len(score_spread):.2f}, 최대 {max(score_spread):.2f}"]
    n_llm = sum(bool((r.get("llm") or {}).get("available")) for r in results)
    fails = defaultdict(int)
    for r in results:
        if use_llm and not (r.get("llm") or {}).get("available"):
            fails[(r.get("llm") or {}).get("reason")] += 1
    lines += ["", f"- 실행: 판정 {len(jobs)}건, {elapsed:.0f}초"]
    if use_llm:
        lines.append(f"- LLM 판정 성공 {n_llm}/{len(jobs)}건" + (" · 실패: " + ", ".join(f"{k} {v}건" for k, v in fails.items()) if fails else ""))

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out.with_suffix(".json")).write_text(json.dumps(list(base.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
