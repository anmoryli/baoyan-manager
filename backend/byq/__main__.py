"""后端入口：python -m byq [--port N] [--data-dir DIR] [--host 127.0.0.1] [--selftest]。

只监听本机回环地址。打包后由桌面外壳自动启动。
"""
from __future__ import annotations

import argparse
import os
import sys


def _selftest() -> int:
    """在打包后的可执行文件里自检：确认各依赖（PDF、OCR、DOCX、智能体、导出）都能工作。

    用法：byq-backend.exe --selftest --data-dir <临时目录>
    """
    import io
    import traceback
    from pathlib import Path

    from . import config
    from .app import create_app

    app = create_app(start_services=False, auto_backup=False)
    # 自检仅在进程内发请求，运行完直接退出。
    app.extensions["device_check"] = lambda: True
    c = app.test_client()
    results: list[tuple[str, str, str]] = []

    def check(name: str, fn, warn_only: bool = False) -> None:
        print(f"SELFTEST {name} ...", flush=True)
        try:
            fn()
            results.append((name, "OK", ""))
            print(f"SELFTEST {name} OK", flush=True)
        except Exception as e:  # noqa: BLE001
            results.append((name, "WARN" if warn_only else "FAIL", f"{type(e).__name__}: {e}"))
            print(f"SELFTEST {name} {'WARN' if warn_only else 'FAIL'} {type(e).__name__}: {e}", flush=True)
            if not warn_only:
                traceback.print_exc()

    tmp = config.TMP_DIR / "selftest"
    tmp.mkdir(parents=True, exist_ok=True)

    def t_health():
        r = c.get("/api/health")
        assert r.status_code == 200 and r.get_json()["ok"] is True

    def t_pdf():
        import pymupdf

        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_font(fontname="BYQCJK", fontfile=str(config.FONT_REGULAR))
        page.insert_textbox(pymupdf.Rect(60, 60, 500, 200), "保研自检 中文字体", fontname="BYQCJK", fontsize=16)
        p = tmp / "selftest.pdf"
        doc.save(str(p))
        doc.close()
        d2 = pymupdf.open(str(p))
        assert "保研自检" in d2[0].get_text()
        d2.close()

    def t_ocr():
        import pymupdf

        from .services import text_extract

        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_font(fontname="BYQCJK", fontfile=str(config.FONT_REGULAR))
        page.insert_textbox(pymupdf.Rect(60, 60, 500, 200), "成绩排名 5/120", fontname="BYQCJK", fontsize=22)
        pix = page.get_pixmap(dpi=150)
        doc.close()
        text = text_extract.ocr_image_bytes(pix.tobytes("png"))
        assert "5/120" in text.replace(" ", ""), text

    def t_docx():
        import docx

        from .services import convert

        d = docx.Document()
        d.add_paragraph("个人陈述自检")
        src = tmp / "selftest.docx"
        d.save(str(src))
        res = convert.convert_file(src, tmp / "selftest-docx.pdf")
        assert res["ok"], res
        assert (tmp / "selftest-docx.pdf").exists()

    def t_keyring():
        import keyring

        if sys.platform == "darwin":
            # macOS 的钥匙串会弹授权框，自检时改用内存后端；Windows 上测真实的凭据管理器
            from keyring.backend import KeyringBackend

            class _Mem(KeyringBackend):
                priority = 1

                def __init__(self):
                    super().__init__()
                    self.store = {}

                def get_password(self, service, username):
                    return self.store.get((service, username))

                def set_password(self, service, username, password):
                    self.store[(service, username)] = password

                def delete_password(self, service, username):
                    self.store.pop((service, username), None)

            keyring.set_keyring(_Mem())
        keyring.set_password(config.KEYRING_SERVICE, "selftest", "x")
        assert keyring.get_password(config.KEYRING_SERVICE, "selftest") == "x"
        keyring.delete_password(config.KEYRING_SERVICE, "selftest")

    def t_agent():
        import deepagents  # noqa: F401
        import langchain_openai  # noqa: F401

        from .services import agent

        tools = agent.tools()
        assert "read_profile" in tools and "verify_official_source" in tools
        from .services import llm

        st = llm.status()
        assert "configured" in st

    def t_flow():
        import json

        import pymupdf

        from .services import applications as app_svc

        # 文件名用 ASCII：Wine 的默认代码页无法处理中文路径（真实 Windows 使用 UTF-16，不受影响）
        pdf = tmp / "transcript.pdf"
        doc = pymupdf.open()
        for i in range(2):
            page = doc.new_page()
            page.insert_font(fontname="BYQCJK", fontfile=str(config.FONT_REGULAR))
            # 页面要有足够多的文字，避免触发扫描件 OCR
            page.insert_textbox(pymupdf.Rect(60, 60, 500, 200), f"transcript page {i + 1} of 2 成绩单", fontname="BYQCJK", fontsize=16)
        doc.save(str(pdf))
        doc.close()
        r = c.post(
            "/api/materials/import",
            data={"file": (io.BytesIO(pdf.read_bytes()), "transcript.pdf"), "name": "成绩单", "category": "成绩单", "scope_type": "general", "sync": "1"},
            content_type="multipart/form-data",
        )
        assert r.status_code == 200, r.get_json()
        mid = r.get_json()["materials"][0]["id"]
        sid = app_svc.ensure_school("自检大学")
        cid = app_svc.ensure_college(sid, "计算机学院")
        pid = app_svc.ensure_program(cid, "计算机科学与技术")
        a = app_svc.create_application({"school_id": sid, "college_id": cid, "program_id": pid, "batch": "夏令营", "profile": {"name": "自检"}})
        c.post(f"/api/applications/{a['id']}/items", json={"material_id": mid, "label": "成绩单"})
        pv = c.post(f"/api/applications/{a['id']}/preview").get_json()
        assert pv["page_count"] == 4, pv  # 封面 1 + 目录 1 + 成绩单 2
        ex = c.post(f"/api/applications/{a['id']}/export", json={"mode": "pdf"}).get_json()
        assert ex["valid"] and Path(app.config["BYQ_SELFTEST_EXPORT"]).exists() if False else ex["valid"]
        z = c.post(f"/api/applications/{a['id']}/export", json={"mode": "originals_zip"}).get_json()
        assert z["valid"] and len(z["files"]) == 1
        n = c.get("/api/notices").get_json()
        assert n["ok"] is True
        _ = json

    def t_notice_parse():
        from .services import notices

        p = notices.parse_notice(
            "自检大学2027年接收推免生通知",
            "报名时间：2027年9月5日至9月20日。申请条件：专业排名前20%。申请材料：成绩单、个人陈述。",
            [],
            {"school": "自检大学", "college": "", "region": "", "disciplines": [], "config": {}},
            "2026-12-01",
            "https://example.edu.cn/n",
        )
        assert p["apply_end"] == "2027-09-20" and p["deadline_time_note"] == "官网未注明" and p["relevant"] is True

    skip = {x.strip() for x in os.environ.get("BYQ_SELFTEST_SKIP", "").split(",") if x.strip()}
    for name, fn, warn_only in (
        ("health", t_health, False),
        ("pdf", t_pdf, False),
        ("ocr", t_ocr, False),
        ("docx", t_docx, False),
        ("keyring", t_keyring, True),
        ("agent", t_agent, False),
        ("flow", t_flow, False),
        ("notice_parse", t_notice_parse, False),
    ):
        if name in skip:
            results.append((name, "SKIP", ""))
            print(f"SELFTEST {name} SKIP", flush=True)
            continue
        check(name, fn, warn_only)

    for name, status, detail in results:
        print(f"SELFTEST {name} {status} {detail}".rstrip(), flush=True)
    failed = [r for r in results if r[1] == "FAIL"]
    print("SELFTEST DONE", "OK" if not failed else f"FAILED {len(failed)}", flush=True)
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="保研全流程管理 后端服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--resources-dir", default="")
    parser.add_argument("--no-services", action="store_true", help="不启动提醒与定时任务（测试用）")
    parser.add_argument("--selftest", action="store_true", help="在打包后的可执行文件里运行自检")
    args = parser.parse_args()

    if args.data_dir:
        os.environ["BYQ_DATA_DIR"] = args.data_dir
    if args.resources_dir:
        os.environ["BYQ_RESOURCES_DIR"] = args.resources_dir
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    from . import config

    config.ensure_dirs()
    if args.selftest:
        return _selftest()

    from .app import create_app

    app = create_app(start_services=not args.no_services)

    port = args.port
    if port == 0:
        import socket

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()

    host = args.host
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("出于安全考虑，只允许监听本机回环地址。", file=sys.stderr)
        return 2

    # 先完成绑定再对外宣告就绪，避免外壳在服务真正监听之前就发起请求
    from waitress import create_server

    server = create_server(app, host=host, port=port, threads=24, channel_timeout=300, connection_limit=200, ident="byq")
    print(f"BYQ_READY http://{host}:{port}", flush=True)
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
