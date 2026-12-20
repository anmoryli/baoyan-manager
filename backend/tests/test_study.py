"""按说明书核对学业、认定和推免资格。"""
import unittest
from byq.services.study import calculate


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.p = dict(rule=dict(mapping="90=4,80=3", remaining=5, target=3.9, caps="竞赛=6"),
                      course=[dict(code="m", credit=3, score=90), dict(code="e", credit=2, score=80),
                              dict(credit=1, score="通过")])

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
