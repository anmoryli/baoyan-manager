"""核对明细和校方汇总之间的差异。"""
from byq.services.transcript_audit import audit


ROWS = [dict(credit="1", score="80", gpa="3"), dict(credit="3", score="100", gpa="4")]


def test_repeated_summary():
    lines = ["毕业设计(论文)题目 历年平均成绩 历年平均学分绩点", "90 3.75",
             "毕业应取得总学分 已获得总学分 其中 通识必修课", "166 4 包括 4"]
    assert not audit(ROWS, lines * 2)
    assert len(audit(ROWS[:1], lines * 2)) == 3


def test_inline_and_ambiguous():
    assert not audit(ROWS, ["平均成绩：95 总学分：4", "Cumulative GPA: 3.75"])
    assert len(audit(ROWS, ["加权平均成绩：90 总学分：3 CGPA: 3.1"])) == 3
    assert not audit(ROWS, ["学期平均成绩：55", "毕业应取得总学分：166", "总学分:1", "总学分:2"])
    assert not audit([dict(credit="3", score="合格")], ["平均成绩:90 平均绩点:3.75"])
