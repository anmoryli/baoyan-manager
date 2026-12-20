"""测试公共夹具：每个测试会话使用独立的临时数据目录。"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="byq-test-")
os.environ["BYQ_DATA_DIR"] = _TMP
os.environ.pop("BYQ_TOKEN", None)
os.environ.pop("BYQ_AI_BASE_URL", None)
os.environ.pop("BYQ_AI_API_KEY", None)
os.environ.pop("BYQ_AI_MODEL", None)

import pymupdf  # noqa: E402

from byq import config, db  # noqa: E402
from byq.app import create_app  # noqa: E402


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return Path(_TMP)


@pytest.fixture(scope="session")
def app():
    application = create_app(start_services=False, auto_backup=False)
    application.config["TESTING"] = True
    # 老业务测试使用已授权设备，设备门禁测试单独走真实验签。
    application.extensions["device_check"] = lambda: True
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture(scope="session")
def sample_dir(data_dir: Path) -> Path:
    d = data_dir / "samples"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_pdf(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        if config.FONT_REGULAR.exists():
            page.insert_font(fontname="cjk", fontfile=str(config.FONT_REGULAR))
        page.insert_textbox(pymupdf.Rect(60, 60, 535, 780), text, fontname="cjk", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture(scope="session")
def samples(sample_dir: Path) -> dict:
    return {
        "transcript": make_pdf(sample_dir / "成绩单.pdf", ["TRANSCRIPT-PAGE-1 成绩单 第一页", "TRANSCRIPT-PAGE-2 成绩单 第二页"]),
        "stmt_a": make_pdf(sample_dir / "个人陈述-甲校.pdf", ["STATEMENT-A 甲校专用个人陈述"]),
        "stmt_b": make_pdf(sample_dir / "个人陈述-乙校.pdf", ["STATEMENT-B 乙校专用个人陈述"]),
        "form": make_pdf(sample_dir / "申请表.pdf", ["FORM-PAGE-1 申请表", "FORM-PAGE-2 申请表附页"]),
    }


@pytest.fixture()
def clean_db(app):
    """清空业务数据（保留数据源）。"""
    for t in (
        "ai_events", "ai_runs", "ai_messages", "ai_recommendations", "application_exports", "application_items", "application_fields",
        "applications", "material_scopes", "material_versions", "materials", "events", "reminder_logs", "tasks", "profile_fields",
        "sync_queue", "sync_log", "notice_revisions", "growth_records",
    ):
        db.execute(f"DELETE FROM {t}")
    db.execute("DELETE FROM programs")
    db.execute("DELETE FROM colleges")
    db.execute("DELETE FROM schools")
    db.execute("DELETE FROM notices")
    db.execute("UPDATE consents SET granted=0")
    for k in list(db.q("SELECT key FROM settings WHERE key LIKE 'preview_state:%' OR key LIKE 'ops_%' OR key LIKE 'sync_%'")):
        db.execute("DELETE FROM settings WHERE key=?", (k["key"],))
    shutil.rmtree(config.MATERIALS_DIR, ignore_errors=True)
    shutil.rmtree(config.EXPORTS_DIR, ignore_errors=True)
    config.ensure_dirs()
    yield
