#!/bin/bash
# 构建前端到 resources/static，并放入字体与 pdf.js 的 CMap / 标准字体。
set -euo pipefail
cd "$(dirname "$0")/.."
cd frontend
npx tsc --noEmit
npx vite build
cd ..
mkdir -p resources/static/fonts resources/static/cmaps resources/static/standard_fonts
cp resources/fonts/NotoSansSC-Regular.ttf resources/fonts/NotoSansSC-Bold.ttf resources/static/fonts/
cp -r frontend/node_modules/pdfjs-dist/cmaps/. resources/static/cmaps/
cp -r frontend/node_modules/pdfjs-dist/standard_fonts/. resources/static/standard_fonts/
du -sh resources/static
