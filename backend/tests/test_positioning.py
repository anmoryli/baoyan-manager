"""用相同报名条件验证投递优先级。"""
from byq.services import positioning as pos


def test_reach():
    n = dict(school="清华大学", college="计算机科学与技术系", program="计算机科学与技术")
    p = dict(major=n["program"], rank=2, rank_total=100, research="无论文")
    cmp = {"hard_conditions": [{"met": True}]}
    assert pos.assess(p, n, cmp)[0] == "低优先级"
    p["research"] = "第一作者已发表论文"
    assert pos.assess(p, n, cmp)[0] == "冲刺"
    assert pos.assess(p, dict(n, school="北京大学", program="数学", college="数学学院"), cmp)[0] == "低优先级"
    assert pos.assess(dict(p, rank=101), n, cmp)[0] == "低优先级"
    assert pos.assess(p, n, {"hard_conditions": [{"met": False}]})[0] == "暂缓"


def test_archive(monkeypatch):
    n = dict(school="北京大学", college="计算机学院", title="推免拟录取名单", year=2027)
    assert not pos.available(n)
    assert not pos.available(dict(n, title="推免通知", year=2020))
    monkeypatch.setattr(pos.db, "q", lambda *args: [
        dict(url="https://cs.pku.edu.cn/a", title="推免复试名单"),
        dict(url="https://fake.edu.cn.example.com/b", title="推免复试名单")])
    assert [s["url"] for s in pos.history(n)] == [
        "https://cs.pku.edu.cn/info/1022/3936.htm", "https://cs.pku.edu.cn/a"]


def test_school_gate_uses_exact_notice():
    from byq.services import conditions
    profile = dict(undergrad_school="西南民族大学", rank=1, rank_total=100, major="计算机")
    n = dict(school="测试大学", college="计算机学院", conditions=["专业排名前10%"],
             raw_text="申请人须来自“双一流”建设高校。")
    compared = conditions.compare(profile, n, verified=True)
    assert compared["status"] == "不满足硬性条件"
    assert pos.assess(profile, n, compared)[0] == "暂缓"
    assert conditions.compare(dict(profile,undergrad_school="武汉大学"), n, True)["status"] == "符合硬性条件"
    for text in ("双一流建设高校及学科的推免生优先考虑", "双一流高校学生优先", "须来自双一流高校或专业排名前5%"):
        cmp = conditions.compare(profile, dict(n,raw_text=text), True)
        assert cmp["status"] == "待核实"
    assert conditions.compare(profile, dict(n,raw_text="不限双一流高校"), True)["status"] == "符合硬性条件"
    assert conditions.compare(profile, dict(n,raw_text="",conditions=["学术素养良好"]),True)["status"] == "待核实"


def test_unverified_recommendation_never_becomes_card(clean_db, monkeypatch):
    from types import SimpleNamespace
    from byq.services import agent

    monkeypatch.setattr(agent.profile_extract, "profile", lambda: dict(
        major="计算机", rank="1", rank_total="100", undergrad_school="西南民族大学"))
    notice = dict(id=1, school="测试大学", college="计算机学院", program="计算机",
                  title="接收推免", conditions=["专业排名前20%"], year=2099,
                  apply_end="2099-09-30", stage="预推免", url="https://example.edu.cn/notice")
    run = SimpleNamespace(facts=dict(compared={1:{}}, notices={1:notice}, verified={}))
    assert not agent.build_recommendations(run, "模型声称符合条件")
    run.facts["verified"][1] = dict(verified=True)
    assert [x["school"] for x in agent.build_recommendations(run, "模型还提到另一所学校")] == ["测试大学"]
    notice.update(raw_text="申请人须就读于双一流建设高校")
    assert not agent.build_recommendations(run, "模型仍然推荐")
