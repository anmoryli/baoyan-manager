"""The server-rendered admin UI under /admin/."""

from __future__ import annotations

import hashlib
import re

from conftest import (
    ADMIN_PASSWORD,
    ADMIN_USER,
    CSRF_RE,
    ENROLL_KEY,
    auth,
    count_rows,
    csrf_token,
    enroll,
    login,
    sync_payload,
)

CARD_RE = re.compile(r'card-label">([^<]+)</div>\s*<div class="card-value[^"]*">(\d+)</div>')


def _text(response) -> str:
    return response.get_data(as_text=True)


# -- login ------------------------------------------------------------------
def test_login_page_renders(client):
    response = client.get("/admin/login")
    assert response.status_code == 200
    text = _text(response)
    assert "管理员登录" in text
    assert 'name="csrf_token"' in text
    assert "API v1" in text  # footer
    assert response.headers["Cache-Control"] == "no-store"


def test_login_without_csrf_is_rejected(client):
    response = client.post("/admin/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    assert response.status_code == 400
    assert "CSRF" in _text(response)
    assert client.get("/admin/").status_code == 302


def test_login_with_forged_csrf_is_rejected(client):
    token = csrf_token(client)
    response = client.post(
        "/admin/login",
        data={"username": ADMIN_USER, "password": ADMIN_PASSWORD, "csrf_token": token[:-1] + "x"},
    )
    assert response.status_code == 400


def test_login_wrong_password(client):
    response = login(client, password="not-the-password")
    assert response.status_code == 401
    assert "用户名或密码错误" in _text(response)
    assert client.get("/admin/").status_code == 302


def test_login_unknown_user(client):
    response = login(client, username="nobody")
    assert response.status_code == 401
    assert "用户名或密码错误" in _text(response)


def test_login_success_and_cookie_flags(client):
    response = login(client)
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/"
    cookies = " ".join(response.headers.getlist("Set-Cookie"))
    assert "byq_ops_session=" in cookies
    assert "HttpOnly" in cookies
    assert "SameSite=Lax" in cookies
    assert "Secure" not in cookies  # plain HTTP request
    assert client.get("/admin/").status_code == 200


def test_session_cookie_is_secure_over_https(client):
    response = login(client, base_url="https://ops.example.com")
    assert response.status_code == 302
    cookies = " ".join(response.headers.getlist("Set-Cookie"))
    assert "Secure" in cookies
    assert "HttpOnly" in cookies
    assert "SameSite=Lax" in cookies


def test_login_rate_limit(client):
    for _ in range(5):
        assert login(client, password="wrong").status_code == 401
    response = login(client)  # even the correct password is refused while blocked
    assert response.status_code == 429
    assert "登录失败次数过多" in _text(response)


def test_login_rate_limit_is_per_ip(client):
    for _ in range(5):
        assert login(client, password="wrong").status_code == 401
    response = login(client, environ_base={"REMOTE_ADDR": "198.51.100.5"})
    assert response.status_code == 302


def test_login_next_parameter_is_restricted(client):
    def attempt(next_url: str):
        fresh = client.application.test_client()  # a logged-in client is redirected instead
        token = csrf_token(fresh)
        return fresh.post(
            f"/admin/login?next={next_url}",
            data={"username": ADMIN_USER, "password": ADMIN_PASSWORD, "csrf_token": token},
        )

    for unsafe in ("https://evil.example.com/", "//evil.example.com/", "http://evil.example.com", "/\\evil"):
        response = attempt(unsafe)
        assert response.status_code == 302
        assert response.headers["Location"] == "/admin/"

    assert attempt("/admin/users").headers["Location"] == "/admin/users"
    assert attempt("/admin/sync-logs?result=ok").headers["Location"] == "/admin/sync-logs?result=ok"


def test_logout(client):
    login(client)
    token = csrf_token(client, "/admin/")
    response = client.post("/admin/logout", data={"csrf_token": token})
    assert response.status_code == 302
    assert client.get("/admin/").status_code == 302


# -- access control ---------------------------------------------------------
def test_admin_pages_require_login(client, seeded):
    for path in ("/admin/", "/admin/users", f"/admin/users/{seeded.user_id}", "/admin/sync-logs"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert "/admin/login" in response.headers["Location"]


def test_admin_post_without_login_is_rejected(client, seeded):
    response = client.post(f"/admin/users/{seeded.user_id}/purge", data={"confirm": "yes"})
    assert response.status_code == 400  # CSRF is checked before the session


def test_security_headers(client, admin):
    response = admin.get("/admin/")
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Robots-Tag"] == "noindex"


def test_static_css_is_served(client):
    response = client.get("/admin/static/admin.css")
    assert response.status_code == 200
    assert response.mimetype == "text/css"


# -- dashboard --------------------------------------------------------------
def test_dashboard_renders_chinese(admin, seeded):
    other = enroll(admin)
    third = enroll(admin)
    admin.post("/api/v1/sync", json=sync_payload(third.client_id), headers=auth(third.token))
    admin.post("/api/v1/delete-request", headers=auth(third.token))
    admin.post(
        "/api/v1/sync",
        json={**sync_payload(other.client_id), "ocr_text": "x"},
        headers=auth(other.token),
    )

    response = admin.get("/admin/")
    assert response.status_code == 200
    text = _text(response)
    for expected in (
        "仪表盘",
        "用户总数",
        "已授权同步资料 / 申请",
        "已授权同步 AI 问答",
        "近 24 小时同步成功",
        "近 24 小时同步失败",
        "待处理的删除申请",
        "最近同步",
        "全部日志",
        "热门目标院校",
        "申请状态分布",
        "浙江大学",
        "准备中",
        "API v1",
    ):
        assert expected in text, expected

    # seeded + third synced with both consents; `other` only had a rejected sync.
    cards = dict(CARD_RE.findall(text))
    assert cards == {
        "用户总数": "3",
        "已授权同步资料 / 申请": "2",
        "已授权同步 AI 问答": "2",
        "近 24 小时同步成功": "2",
        "近 24 小时同步失败": "1",
        "待处理的删除申请": "1",
    }


def test_dashboard_is_empty_for_a_fresh_install(admin):
    text = _text(admin.get("/admin/"))
    assert "暂无数据" in text
    cards = dict(CARD_RE.findall(text))
    assert cards["用户总数"] == "0"


# -- user list --------------------------------------------------------------
def test_users_list_columns_and_search(admin, seeded):
    other = enroll(admin)
    response = admin.get("/admin/users")
    assert response.status_code == 200
    text = _text(response)
    for header in ("用户 ID", "首次出现", "最近同步", "客户端版本", "专业", "成绩档", "申请数", "同步状态", "授权"):
        assert header in text, header
    assert seeded.user_id in text
    assert other.user_id in text
    assert "计算机科学与技术" in text
    assert "前10%" in text
    assert "1.0.0" in text

    # by user id
    text = _text(admin.get(f"/admin/users?q={seeded.user_id}"))
    assert seeded.user_id in text
    assert other.user_id not in text
    # by major
    text = _text(admin.get("/admin/users?q=计算机"))
    assert seeded.user_id in text
    assert other.user_id not in text
    # by target school
    text = _text(admin.get("/admin/users?q=浙江大学"))
    assert seeded.user_id in text
    assert other.user_id not in text
    # LIKE wildcards are matched literally
    assert "没有符合条件的用户" in _text(admin.get("/admin/users?q=%25"))
    assert "没有符合条件的用户" in _text(admin.get("/admin/users?q=___"))


def test_users_list_filters(admin, seeded):
    other = enroll(admin)  # enrolled, never synced

    def visible(query: str) -> str:
        return _text(admin.get(f"/admin/users{query}"))

    assert other.user_id in visible("?sync=never")
    assert seeded.user_id not in visible("?sync=never")
    assert seeded.user_id in visible("?sync=ok")
    assert other.user_id not in visible("?sync=ok")
    assert "没有符合条件的用户" in visible("?sync=error")

    assert seeded.user_id in visible("?consent=profile")
    assert seeded.user_id in visible("?consent=ai_chat")
    assert seeded.user_id in visible("?consent=any")
    assert other.user_id in visible("?consent=none")
    assert seeded.user_id not in visible("?consent=none")

    assert seeded.user_id in visible("?delete=no")
    assert "没有符合条件的用户" in visible("?delete=yes")
    admin.post("/api/v1/delete-request", headers=auth(seeded.token))
    assert seeded.user_id in visible("?delete=yes")
    assert other.user_id not in visible("?delete=yes")
    assert "已申请删除" in visible("?delete=yes")

    # Unknown filter values fall back to "all".
    assert seeded.user_id in visible("?consent=bogus&sync=bogus&delete=bogus")


def test_users_list_shows_failed_sync(admin, seeded):
    admin.post(
        "/api/v1/sync",
        json={**sync_payload(seeded.client_id), "ocr_text": "x"},
        headers=auth(seeded.token),
    )
    text = _text(admin.get("/admin/users?sync=error"))
    assert seeded.user_id in text
    assert "失败" in text
    assert seeded.user_id not in _text(admin.get("/admin/users?sync=ok"))


# -- user detail ------------------------------------------------------------
def test_user_detail_renders(admin, seeded):
    response = admin.get(f"/admin/users/{seeded.user_id}")
    assert response.status_code == 200
    text = _text(response)
    for expected in (
        "用户详情",
        "基本信息",
        "授权状态",
        "资料",
        "申请列表",
        "共享的 AI 问答",
        "仅含用户授权共享的脱敏问答",
        "客户端上报的同步状态",
        "同步日志",
        "数据删除",
        seeded.user_id,
        "1.0.0",
        "计算机科学与技术",
        "前10%",
        "六级",
        "上海、江苏",
        "浙江大学",
        "计算机科学与技术学院",
        "夏令营",
        "2027",
        "准备中",
        "夏令营面试一般考什么？",
        "通常包括专业英语、专业课和综合面试。",
        "未做额外脱敏",
        "已授权",
    ):
        assert expected in text, expected


def test_user_detail_for_a_user_without_data(admin, enrolled):
    text = _text(admin.get(f"/admin/users/{enrolled.user_id}"))
    assert "该用户没有同步资料" in text
    assert "暂无申请记录" in text
    assert "暂无共享的问答" in text
    assert "从未" in text


def test_user_detail_shows_delete_request(admin, seeded):
    admin.post("/api/v1/delete-request", headers=auth(seeded.token))
    text = _text(admin.get(f"/admin/users/{seeded.user_id}"))
    assert "申请删除数据" in text
    assert "已停止存储" in text


def test_user_detail_escapes_shared_text(admin, enrolled):
    payload = sync_payload(enrolled.client_id)
    payload["ai_messages"][0]["question"] = "<script>alert('xss')</script>"
    payload["ai_messages"][0]["answer"] = "<img src=x onerror=alert(1)>"
    assert admin.post("/api/v1/sync", json=payload, headers=auth(enrolled.token)).status_code == 200
    text = _text(admin.get(f"/admin/users/{enrolled.user_id}"))
    assert "<script>alert" not in text
    assert "&lt;script&gt;alert" in text
    assert "<img src=x" not in text


def test_unknown_user_detail_is_404(admin):
    response = admin.get("/admin/users/u_0000000000000000")
    assert response.status_code == 404
    assert "用户不存在" in _text(response)


def test_admin_never_exposes_secrets(admin, seeded):
    token_hash = hashlib.sha256(seeded.token.encode("utf-8")).hexdigest()
    for path in ("/admin/", "/admin/users", f"/admin/users/{seeded.user_id}", "/admin/sync-logs"):
        text = _text(admin.get(path))
        assert seeded.token not in text, path
        assert token_hash not in text, path
        assert ENROLL_KEY not in text, path
        assert ADMIN_PASSWORD not in text, path
        assert "token_hash" not in text, path


# -- purge ------------------------------------------------------------------
def test_purge_confirmation_and_deletion(client, db_path, seeded):
    path = f"/admin/users/{seeded.user_id}/purge"
    assert client.get(path).status_code == 302  # login required

    login(client)
    confirm = client.get(path)
    assert confirm.status_code == 200
    text = _text(confirm)
    assert "确认清除用户数据" in text
    assert "不可恢复" in text
    token = CSRF_RE.search(text).group(1)

    # Missing confirmation checkbox: nothing is deleted.
    response = client.post(path, data={"csrf_token": token})
    assert response.status_code == 400
    assert "请先勾选确认框" in _text(response)
    assert count_rows(db_path, "users") == 1

    # Missing CSRF token: nothing is deleted.
    response = client.post(path, data={"confirm": "yes"})
    assert response.status_code == 400
    assert count_rows(db_path, "users") == 1

    response = client.post(path, data={"csrf_token": token, "confirm": "yes"})
    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/users"
    for table in ("users", "profiles", "applications", "ai_messages", "sync_state", "sync_logs"):
        assert count_rows(db_path, table) == 0, table

    listing = _text(client.get("/admin/users"))
    assert "已永久删除" in listing
    assert "没有符合条件的用户" in listing
    assert client.get(f"/admin/users/{seeded.user_id}").status_code == 404

    # The client's token is dead; re-enrolling creates a brand-new user.
    assert (
        client.post("/api/v1/sync", json=sync_payload(seeded.client_id), headers=auth(seeded.token)).status_code
        == 401
    )
    again = enroll(client, client_id=seeded.client_id)
    assert again.user_id != seeded.user_id


def test_purge_unknown_user(admin):
    assert admin.get("/admin/users/u_0000000000000000/purge").status_code == 404


# -- sync logs --------------------------------------------------------------
def test_sync_logs_page(admin, seeded):
    payload = sync_payload(seeded.client_id)
    payload["profile"]["grade_band"] = "前1%"
    admin.post("/api/v1/sync", json=payload, headers=auth(seeded.token))

    response = admin.get("/admin/sync-logs")
    assert response.status_code == 200
    text = _text(response)
    for expected in ("同步日志", "时间", "用户", "结果", "错误", "来源 IP 段", seeded.user_id, "成功", "失败",
                     "invalid_value:profile.grade_band", "127.0.0.0/24"):
        assert expected in text, expected

    ok_only = _text(admin.get("/admin/sync-logs?result=ok"))
    assert "invalid_value:profile.grade_band" not in ok_only
    assert seeded.user_id in ok_only
    error_only = _text(admin.get("/admin/sync-logs?result=error"))
    assert "invalid_value:profile.grade_band" in error_only

    assert seeded.user_id in _text(admin.get(f"/admin/sync-logs?user_id={seeded.user_id}"))
    assert "没有符合条件的同步记录" in _text(admin.get("/admin/sync-logs?user_id=u_ffffffffffffffff"))
