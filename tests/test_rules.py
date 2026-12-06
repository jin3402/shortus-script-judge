import unittest
from pathlib import Path

from eval.mutate import mutate_all
from judge import rules
from judge.schema import Scene, Script
from judge.verdict import evaluate

FIX = Path(__file__).parent / "fixtures" / "handmade_01.json"


def mk(narrs, source="", lo=30, hi=45):
    return Script("t", source, [Scene(i, n) for i, n in enumerate(narrs)], target_min_sec=lo, target_max_sec=hi)


class RuleTests(unittest.TestCase):
    def test_syllables_count_hangul_digits_latin(self):
        self.assertEqual(rules.count_syllables("가나다"), 3)
        self.assertEqual(rules.count_syllables("AI"), 2)
        self.assertEqual(rules.count_syllables("2026"), 6)

    def test_weak_hook_detected(self):
        f = rules.check_hook(mk(["안녕하세요 여러분, 오늘은 날씨 이야기입니다."]))
        self.assertTrue(any(x.check == "hook" for x in f))

    def test_strong_hook_not_flagged(self):
        self.assertEqual(rules.check_hook(mk(["지하철 민원 10건 중 7건이 이것 때문입니다."])), [])

    def test_reworded_ratio_is_not_fabrication(self):
        s = mk(["민원 10건 중 7건이 냉방이었습니다."], source="냉방 민원이 전체의 70%를 차지했다.")
        self.assertEqual(rules.check_numbers_against_source(s), [])

    def test_unknown_number_flagged(self):
        s = mk(["민원이 37만 건이었습니다."], source="냉방 민원은 12만 건이었다.")
        self.assertEqual(len(rules.check_numbers_against_source(s)), 1)

    def test_duration_too_short_reviews(self):
        # D-28: 짧은 대본은 보류가 아니라 검토(warn)
        f, _ = rules.check_duration(mk(["짧다."]))
        self.assertEqual(f[0].severity, "warn")

    def test_duration_too_long_blocks(self):
        s = mk(["가" * 100] * 4)  # 400음절 ≈ 80초
        f, _ = rules.check_duration(s)
        self.assertEqual(f[0].severity, "block")

    def test_cta_role_without_cta_flagged(self):
        s = mk(["첫 문장입니다.", "그래서 매출이 늘었습니다."])
        s.scenes[1].role = "cta"
        self.assertTrue(any(f.check == "roles" for f in rules.check_roles(s)))

    def test_takeaway_dropped_flagged(self):
        src = "카페를 열었다. 손님이 늘었다. 하고 싶은 말은 하나다. 메뉴는 적을수록 좋다."
        s = mk(["카페를 열었습니다.", "손님이 늘었습니다."], source=src)
        self.assertTrue(rules.check_takeaway(s))

    def test_takeaway_kept_ok(self):
        src = "카페를 열었다. 손님이 늘었다. 하고 싶은 말은 하나다. 메뉴는 적을수록 좋다."
        s = mk(["카페를 열었습니다.", "메뉴는 적을수록 좋다는 겁니다."], source=src)
        self.assertEqual(rules.check_takeaway(s), [])

    def test_repetition(self):
        f = rules.check_repetition(mk(["약냉방칸은 일반 칸보다 따뜻합니다.", "다른 이야기.", "약냉방칸은 일반 칸보다 따뜻합니다."]))
        self.assertTrue(f)


class FixtureTests(unittest.TestCase):
    def test_fixture_not_held(self):
        r = evaluate(Script.load(FIX), use_llm=False)
        self.assertNotEqual(r["verdict"], "HOLD")

    def test_every_mutation_changes_script(self):
        s = Script.load(FIX)
        for m in mutate_all(s):
            self.assertNotEqual(m.full_narration, s.full_narration, m.meta["mutation"])


class GroundingTests(unittest.TestCase):
    def setUp(self):
        from judge import grounding
        self.g = grounding

    def test_fabricated_sentence_is_candidate(self):
        s = mk(["카페 손님이 하루 35명이었습니다.", "업계에서는 이번 일이 사상 처음이라고 평가합니다."],
               source="처음 석 달은 하루 손님이 평균 35명이었다.")
        sents = [c["sentence"] for c in self.g.candidates(s)]
        self.assertIn("업계에서는 이번 일이 사상 처음이라고 평가합니다.", sents)
        self.assertNotIn("카페 손님이 하루 35명이었습니다.", sents)

    def test_non_claims_skipped_by_code(self):
        s = mk(["오늘 소식이 도움이 되셨다면 구독과 좋아요 부탁드립니다.", "여러분의 가게 메뉴는 몇 개인가요?"],
               source="전혀 다른 원문입니다.")
        self.assertEqual(self.g.candidates(s), [])

    def test_supported_without_real_quote_downgraded(self):
        cands = [{"scene": 0, "sentence": "가짜 문장입니다", "overlap": 0.0, "excerpts": []}]
        raw = '{"items": [{"id": 1, "label": "supported", "quote": "원문에 없는 인용"}]}'
        out = self.g.parse(raw, cands, "원문문장", lambda t: t.replace(" ", ""))
        self.assertEqual(out[0]["label"], "unsupported")
        self.assertTrue(out[0]["downgraded"])


if __name__ == "__main__":
    unittest.main()
