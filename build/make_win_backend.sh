#!/bin/bash
# 组装 Windows 后端：自带 Windows 版 Python 3.11 + 全部依赖（Windows wheel）+ 应用代码。
# 不需要目标机器安装 Python；由桌面外壳直接启动 python.exe -m byq。
# （原计划用 PyInstaller 在 Wine 里打包，但该环境的 Wine 在模拟线程时崩溃，改用这种自带运行时的方式。）
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
OUT=build/win/backend
PYVER=3.11.9
UVX="uv pip install --python-platform x86_64-pc-windows-msvc --python-version 3.11"

rm -rf "$OUT" /tmp/pynuget /tmp/msvcrt
mkdir -p "$OUT/python" "$OUT/app"

echo "== Windows Python ${PYVER} (NuGet)"
curl -fsSL -o /tmp/python.nupkg "https://www.nuget.org/api/v2/package/python/$PYVER"
mkdir -p /tmp/pynuget && unzip -q /tmp/python.nupkg -d /tmp/pynuget
cp -r /tmp/pynuget/tools/. "$OUT/python/"

echo "== VC++ runtime DLLs"
$UVX --target /tmp/msvcrt msvc-runtime >/dev/null
cp /tmp/msvcrt/*.dll "$OUT/python/"

echo "== dependencies (Windows wheels)"
grep -v "^pyinstaller" backend/requirements-win.txt > build/win/requirements-bundle.txt
$UVX --target "$OUT/site-packages" -r build/win/requirements-bundle.txt >/dev/null
$UVX --target "$OUT/site-packages" --no-deps rapidocr-onnxruntime >/dev/null

echo "== application code"
cp -r backend/byq "$OUT/app/byq"
cp backend/main.py "$OUT/app/"
find "$OUT" -name "__pycache__" -type d -prune -exec rm -rf {} +
# 注意：不能删除 *.dist-info，Flask / pydantic 等在导入时会用 importlib.metadata 读取版本

rm -rf resources/backend
cp -r "$OUT" resources/backend
du -sh resources/backend resources/backend/python resources/backend/site-packages
ls resources/backend/python/python.exe resources/backend/site-packages | head -3
