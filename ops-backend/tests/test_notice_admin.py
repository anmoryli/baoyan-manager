"""采集报告仅供管理员查看，按学校统计来源覆盖范围。"""
import json
from pathlib import Path

from conftest import login


def _report(app, rows):
    path = Path(app.config["OPS_DB_PATH"]).parent / "collector" / "coverage.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        "updated_at": "2026-12-15T03:00:00+00:00",
        "schools": rows,
        "sources": [{"name": "甲大学研究生院", "last_status": "error", "last_error": "请求超时",
                     "last_checked_at": "2026-12-15T02:59:00+00:00"}],
    }), encoding="utf-8")
    return path


def _school(name, **values):
    row = dict(school=name, region="北京", level="本科", code="10000", direct=0, ok=0,
               official=0, national=0, aggregated=0)
    return {**row, **values}


def test_notice_access_and_missing_report(client, app):
    assert client.get("/admin/notices").status_code == 302
    login(client)
    assert "等待采集服务" in client.get("/admin/notices").text
    _report(app, []).write_text("{", encoding="utf-8")
    assert client.get("/admin/notices").status_code == 503


def test_notice_coverage(client, app):
    login(client)
    _report(app, [_school("甲大学", direct=2, official=10), _school("乙大学", national=2, catalog_status="已检查"),
                  _school("丙大学", aggregated=3), _school("丁大学", region="四川"),
                  _school("戊大学", direct=2, ok=1), _school("己大学", direct=1, ok=1)])
    page = client.get("/admin/notices").text
    assert "已检查" in page and "待检查" in page
    response = client.get("/admin/notices?status=missing").text
    assert "丁大学" in response and "乙大学" not in response and "丙大学" not in response
    assert "请求超时" in response and "2026-12-15 11:00:00" in response
    assert "共 2 条" in client.get("/admin/notices?status=indirect").text
    assert "共 1 条" in client.get("/admin/notices?status=pending&q=甲").text
    assert "戊大学" in client.get("/admin/notices?status=partial").text
    assert "己大学" in client.get("/admin/notices?status=ok").text
    assert "没有符合条件" in client.get("/admin/notices?q=四川&status=ok").text


def test_notice_pagination(client, app):
    login(client)
    _report(app, [_school(f"第{i}学校") for i in range(51)] + [_school("排除学校", region="广东")])
    first = client.get("/admin/notices?status=missing&q=北京").text
    assert "第 1 / 2 页" in first and "下一页" in first and "第50学校" not in first
    last = client.get("/admin/notices?status=missing&q=北京&page=99").text
    assert "第50学校" in last and "第0学校" not in last and "排除学校" not in last
