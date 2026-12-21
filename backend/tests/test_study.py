"""按说明书核对学业、认定和推免资格。"""
import unittest
from byq.services.study import calculate


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(rule=dict(mapping="90=4,80=3", remaining=5, target=3.9, caps="竞赛=6"),
                      course=[dict(code="m", credit=3, score=90), dict(code="e", credit=2, score=80),
                              dict(credit=1, score="通过")])

    def test_grade_levels(self):
        self.p["rule"]["mapping"] += ",A=4,良好=3"
        self.p["course"].extend([dict(score="A", credit=1, gpa=3.8), dict(score="良好", credit=2),
                                 dict(score="B+", credit=2), dict(score="不合格", credit=1)])
        result = calculate(self.p)["base"]
        self.assertEqual((result["earned"], result["credits"], result["scoreCredits"]), (11, 8, 5))
        self.assertEqual((result["avg"], result["gpa"]), (86, 3.48))
        self.assertTrue(result["details"][-2]["missing"])

    def test_repeat_and_simulation(self):
        self.p["candidate"] = [dict(code="e", credit=2, score=92, attempt=2)]
        out = calculate(self.p)
        self.assertEqual(out["goal"], dict(ceiling=3.8, over=True, required=4.2))
        self.assertEqual(out["base"]["avg"], 86)
        self.assertEqual([s["metrics"]["绩点"] for s in out["scenarios"]], [3.6, 3.6, 4])
        self.assertEqual([s["metrics"]["学分"] for s in out["scenarios"]], [6]*3)

    def test_approval_and_caps(self):
        self.p["claim"] = [dict(category="竞赛", work=w, state="核准", value=v)
                           for w, v in [("a", 2), ("a", 4), ("b", 3)]]
        self.p["claim"].append(dict(state="提交", value=2, role=".5"))
        self.assertEqual([s["metrics"]["综合分"] for s in calculate(self.p)["scenarios"]], [83.4, 84.4, 84.4])
        for c in self.p["claim"]:
            c["certificate"] = "same"
        with self.assertRaisesRegex(ValueError, "重复"):
            calculate(self.p)

    def test_ranking_and_thresholds(self):
        self.p["threshold"] = [dict(metric="排名比例", op="至多", target=10)]
        self.p["rank"] = [dict(scope="班级", total=10, place=3)]
        def state():
            return calculate(self.p)["scenarios"][0]["check"]["state"]
        self.assertEqual(state(), "待核对")
        self.p["rank"].append(dict(scope="专业", total=100, place=10))
        self.assertEqual(state(), "全部满足")
        self.p["rank"][-1]["place"] = 11
        self.assertEqual(state(), "未达标")

    def test_missing_grade(self):
        self.assertIsNone(calculate({})["base"]["avg"])
        self.p["course"][0]["score"] = 65
        with self.assertRaisesRegex(ValueError, "换算区间"):
            calculate(self.p)

    def test_cross_term_repeat(self):
        self.p["course"][1]["term"] = "2025秋"
        self.p["course"].append(dict(code="e", term="2026春", credit=2, score=92, attempt=2))
        self.p["rule"]["repeat"] = "最新"
        out = calculate(self.p)
        self.assertEqual(out["base"]["credits"], 5)
        self.assertEqual(out["base"]["earned"], 6)
        self.assertEqual(out["base"]["gpa"], 4)
        self.assertEqual([term["gpa"] for term in out["terms"] if term["name"]], [3, 4])
        self.p["rule"]["repeat"] = "全部"
        self.assertEqual(calculate(self.p)["base"]["credits"], 7)
        self.assertEqual(calculate(self.p)["base"]["earned"], 6)

    def test_normalized_score_and_tied_rank(self):
        self.p["rule"].update(basis="绩点折百分制", bonusWeight=50)
        self.p["claim"] = [dict(state="核准", value=5)]
        self.p["rank"] = [dict(scope="专业", place=10, total=100, tie="待核对")]
        metrics = calculate(self.p)["scenarios"][0]["metrics"]
        self.assertEqual(metrics["综合分"], 83.5)
        self.assertEqual(metrics["均分"], 86)
        self.assertIsNone(metrics["排名比例"])
