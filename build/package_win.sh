#!/bin/bash
# Windows 发布流水线：前端 → 后端（自带 Windows Python 运行时）→ Electron 打包 → NSIS 单文件 EXE。
# 用法：./build/package_win.sh [all|frontend|backend|electron|nsis]
set -u
export PATH="$HOME/.docker/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
STAGE="${1:-all}"
VERSION="1.0.0"

run_frontend() {
  echo "=== 前端"
  ./build/build_frontend.sh || return 1
}

run_backend() {
  echo "=== 后端（Windows：自带 Python 运行时 + 全部依赖）"
  ./build/make_win_backend.sh || return 1
}

run_electron() {
  echo "=== Electron（win32 x64）"
  rm -rf build/win/win-unpacked
  (cd electron && npx electron-builder --win dir --x64 --config builder.yml) || return 1
  # 随程序分发的构建信息（“关于与帮助”页面显示）
  local payload_size
  payload_size=$(du -sk build/win/win-unpacked | awk '{print $1 * 1024}')
  cat > build/win/win-unpacked/resources/build_info.json <<EOF
{
  "version": "$VERSION",
  "built_at": "$(date '+%Y-%m-%d %H:%M')",
  "payload_size": $payload_size,
  "tested_env": "macOS 27.2.1（Apple M2）上完成全部功能与界面测试；Windows x64 版本在 Wine 8.0（Linux 容器，x86 模拟）下验证了后端启动、PDF、DOCX、凭据存储、材料预览与导出，以及单文件启动器的解包与启动逻辑；OCR 与 AI 组件未能在该环境验证，尚未在真实 Windows 10/11 电脑上实测。"
}
EOF
  du -sh build/win/win-unpacked
}

run_nsis() {
  echo "=== NSIS 单文件 EXE"
  rm -rf dist && mkdir -p dist
  local info=build/win/win-unpacked/resources/build_info.json
  compile() {
    docker run --rm --platform linux/amd64 \
      -v "$ROOT/build/win/win-unpacked:/work/win-unpacked:ro" \
      -v "$ROOT/build/nsis:/work/nsis:ro" \
      -v "$ROOT/electron/build:/work/icons:ro" \
      -v "$ROOT/dist:/work/dist" \
      debian:bookworm-slim /work/nsis/linux/makensis -V2 /work/nsis/installer.nsi || return 1
    # makensis 在 POSIX 环境下无法创建中文文件名，生成后再改成交付名称
    mv -f "dist/byq-setup.exe" "dist/保研全流程管理.exe"
  }
  # 第一遍：得到包体大小，写进随程序分发的 build_info.json（“关于与帮助”页面显示），再编译第二遍
  compile || return 1
  local size
  size=$(stat -f "%z" "dist/保研全流程管理.exe")
  python3 - "$info" "$size" <<'PY'
import json, sys
p, size = sys.argv[1], int(sys.argv[2])
d = json.load(open(p, encoding="utf-8"))
d["exe_size"] = size
json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
  compile || return 1
  ls -la dist/
  shasum -a 256 "dist/保研全流程管理.exe" > build/win/SHA256.txt
  cat build/win/SHA256.txt
  stat -f "final size: %z bytes" "dist/保研全流程管理.exe"
}

case "$STAGE" in
  frontend) run_frontend ;;
  backend) run_backend ;;
  electron) run_electron ;;
  nsis) run_nsis ;;
  all) run_frontend && run_backend && run_electron && run_nsis ;;
  *) echo "未知阶段：$STAGE"; exit 2 ;;
esac
