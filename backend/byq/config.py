"""运行期配置：路径、版本、平台判断。

所有可变数据都放在稳定的用户数据目录（Windows: %APPDATA%\\保研全流程管理），
与 EXE 所在位置无关，升级或移动 EXE 后仍可访问。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "保研全流程管理"
APP_VERSION = "1.0.0"
API_VERSION = "1"


def _default_data_dir() -> Path:
    env = os.environ.get("BYQ_DATA_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def _resources_dir() -> Path:
    env = os.environ.get("BYQ_RESOURCES_DIR")
    if env:
        return Path(env)
    # PyInstaller: sys._MEIPASS；开发时：仓库的 resources/
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parents[2] / "resources"


DATA_DIR = _default_data_dir()
RESOURCES_DIR = _resources_dir()

DB_PATH = DATA_DIR / "data.db"
MATERIALS_DIR = DATA_DIR / "materials"
EXPORTS_DIR = DATA_DIR / "exports"
BACKUPS_DIR = DATA_DIR / "backups"
LOGS_DIR = DATA_DIR / "logs"
CACHE_DIR = DATA_DIR / "cache"
TMP_DIR = DATA_DIR / "tmp"

FONT_REGULAR = RESOURCES_DIR / "fonts" / "NotoSansSC-Regular.ttf"
FONT_BOLD = RESOURCES_DIR / "fonts" / "NotoSansSC-Bold.ttf"
SOURCES_FILE = Path(__file__).resolve().parent / "data" / "sources.json"
MANUAL_DIR = RESOURCES_DIR / "manual"
STATIC_DIR = RESOURCES_DIR / "static"

KEYRING_SERVICE = "baoyan-quanliucheng"


def ensure_dirs() -> None:
    for d in (DATA_DIR, MATERIALS_DIR, EXPORTS_DIR, BACKUPS_DIR, LOGS_DIR, CACHE_DIR, TMP_DIR):
        d.mkdir(parents=True, exist_ok=True)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
