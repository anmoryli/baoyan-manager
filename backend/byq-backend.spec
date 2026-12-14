# -*- mode: python ; coding: utf-8 -*-
"""保研全流程管理 后端（Windows x64）的 PyInstaller 打包配置。

在 build/wine 的容器里用 Windows 版 Python 3.11 运行：
    wine64 C:\\Python311\\python.exe -m PyInstaller --noconfirm --clean byq-backend.spec
产物：dist/byq-backend/byq-backend.exe（one-dir），由 electron-builder 放进 resources/backend。
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve()

datas = [(str(ROOT / "byq" / "data"), "byq/data")]
binaries = []
hiddenimports = [
    "byq.api.core",
    "byq.api.notices_api",
    "byq.api.materials_api",
    "byq.api.applications_api",
    "byq.api.schedule_api",
    "byq.api.ai_api",
    "byq.api.privacy_api",
    "keyring.backends.Windows",
    "keyring.backends.chainer",
    "keyring.backends.fail",
    "pywin32_ctypes",
    "win32ctypes",
    "waitress",
    "engineio",
]

# 动态导入较多的包：整包收集，避免运行时缺模块
for pkg in (
    "deepagents",
    "langchain",
    "langchain_core",
    "langchain_openai",
    "langgraph",
    "langgraph_api",
    "langgraph_checkpoint",
    "langgraph_sdk",
    "langsmith",
    "pydantic",
    "pydantic_core",
    "keyring",
    "rapidocr_onnxruntime",
    "onnxruntime",
    "pymupdf",
    "docx",
    "openpyxl",
    "bs4",
    "lxml",
    "charset_normalizer",
    "cv2",
    "PIL",
    "numpy",
    "shapely",
    "pyclipper",
    "yaml",
    "requests",
    "flask",
    "werkzeug",
    "jinja2",
    "httpx",
    "openai",
):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as e:  # 某些包没有数据文件
        print("collect_all skipped", pkg, e)

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest", "IPython", "jupyter", "notebook", "playwright"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="byq-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="byq-backend",
)
