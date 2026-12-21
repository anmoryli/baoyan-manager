"""检索只用公开入口，按年份、学院和推荐方向核对正文。"""
import asyncio
from threading import Event

import pytest
from byq.services import official_lookup as lookup


def test_hub(monkeypatch):
    monkeypatch.setattr(lookup.notices,"search",lambda _:{"items":[]})
    title = "华东师范大学计算机科学与技术学院2027年接收推免生实施细则"
    hub = "华东师范大学2027年各院系接收推免生实施细则汇总"
    def fetch(school,url,cancel):
        if url.endswith("list.htm"):
            return url,"学校首页","",[(hub,"https://yjszs.ecnu.edu.cn/hub")]
        if url.endswith("hub"):
            return url,hub,"", [("135 计算机科学与技术学院","https://cs.ecnu.edu.cn/detail")]
        return url,title,"申请条件：申请人应当获得所在学校的推免资格，成绩排名前20%。\n申请材料：\n（1）个人简历\n（2）本科成绩单\n（3）获奖证书",[]
    monkeypatch.setattr(lookup,"_fetch",fetch)
    row, = lookup.search("华东师范大学","计算机学院","2027")
    assert row["verified"] and row["college"]=="计算机科学与技术学院"
    assert row["materials"] == ["个人简历","本科成绩单","获奖证书"]
    assert not lookup.verify(dict(row,year=2026))["verified"]
    assert not lookup.verify(dict(row,college="外国语学院"))["verified"]


def test_policy_and_untrusted_sources(monkeypatch):
    school = "西南民族大学"
    assert lookup._matches("2027届本科生推免工作实施细则","policy")
    assert not lookup._matches("2027届接收推免生实施细则","policy")
    for url in ("https://cs.ecnu.edu.cn/", "https://swun.edu.cn.example.org/", "https://swun.edu.cn@localhost/",
                "http://swun.edu.cn/", "https://jkxy.swun.edu.cn:444/"):
        assert not lookup.verify(dict(school=school,url=url,title="推免细则"))["verified"]
    flag = Event()
    flag.set()
    with pytest.raises(asyncio.CancelledError):
        lookup.search(school,cancel=flag)


def test_review_paragraph_is_not_an_ordered_list():
    assert not lookup._materials("学院对申请材料进行审核。\n成绩单须盖章。\n面试时间另行通知。")
