"""原件转 PDF（本地）：图片、TXT、CSV/XLSX 表格由后端直接转换；DOCX 由桌面外壳
（Electron 的 docx-preview + printToPDF）转换，未提供外壳时退化为简化文本排版。

原件始终保留，转换结果缓存到材料目录下的 converted.pdf。
"""
from __future__ import annotations

import io
from pathlib import Path

from .. import config

A4_W, A4_H = 595.0, 842.0
MARGIN = 56.0


def _fonts(page) -> None:
    import pymupdf

    if config.FONT_REGULAR.exists():
        page.insert_font(fontname="BYQCJK", fontfile=str(config.FONT_REGULAR))
        page.insert_font(fontname="BYQCJKB", fontfile=str(config.FONT_BOLD if config.FONT_BOLD.exists() else config.FONT_REGULAR))
    else:  # 兜底：内置字体（中文可能显示为方框）
        page.insert_font(fontname="BYQCJK", fontfile=None)  # type: ignore[arg-type]
        page.insert_font(fontname="BYQCJKB", fontfile=None)  # type: ignore[arg-type]
    _ = pymupdf


def image_to_pdf(src: Path, dst: Path) -> None:
    import pymupdf
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(str(src))).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    doc = pymupdf.open()
    page = doc.new_page(width=A4_W, height=A4_H)
    iw, ih = img.size
    avail_w, avail_h = A4_W - 2 * MARGIN, A4_H - 2 * MARGIN
    scale = min(avail_w / iw, avail_h / ih)
    w, h = iw * scale, ih * scale
    x0 = (A4_W - w) / 2
    y0 = (A4_H - h) / 2
    page.insert_image(pymupdf.Rect(x0, y0, x0 + w, y0 + h), stream=buf.getvalue())
    doc.save(str(dst))
    doc.close()


def text_to_pdf(text: str, dst: Path, title: str = "") -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=A4_W, height=A4_H)
    _fonts(page)
    y = MARGIN
    if title:
        page.insert_textbox(pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + 30), title, fontname="BYQCJKB", fontsize=16)
        y += 44
    # 按行写入，避免长段落溢出
    line_h = 17
    for para in text.replace("\r\n", "\n").split("\n"):
        line = para.rstrip()
        if not line:
            y += line_h * 0.6
            continue
        while line:
            if y > A4_H - MARGIN - line_h:
                page = doc.new_page(width=A4_W, height=A4_H)
                _fonts(page)
                y = MARGIN
            # 估算每行可容纳的字符数（中文按 1 个字宽，ASCII 按 0.55）
            cap = int((A4_W - 2 * MARGIN) / 11)
            chunk, width = "", 0.0
            for ch in line:
                w = 11 if ord(ch) > 0x2E7F else 6.1
                if width + w > (A4_W - 2 * MARGIN):
                    break
                chunk += ch
                width += w
            page.insert_textbox(pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + line_h + 4), chunk, fontname="BYQCJK", fontsize=11)
            y += line_h
            line = line[len(chunk) :]
            _ = cap
    try:
        doc.subset_fonts()
    except Exception:
        pass
    doc.save(str(dst), garbage=4, deflate=True)
    doc.close()


def docx_to_pdf_simple(src: Path, dst: Path) -> None:
    """不依赖 Office 的简化转换：保留文字与表格内容，不保留原排版。"""
    import docx as docx_mod

    d = docx_mod.Document(str(src))
    parts: list[str] = []
    for p in d.paragraphs:
        if p.text.strip():
            parts.append(p.text)
    for t in d.tables:
        for row in t.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    text_to_pdf("\n".join(parts), dst, title=src.stem)


def convert_file(src: Path, dst: Path, method: str = "auto") -> dict:
    """转换单个原件为 PDF。返回 {ok, method, error}。"""
    ext = src.suffix.lower()
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if ext == ".pdf":
            return {"ok": False, "error": "已是 PDF，无需转换"}
        if ext in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}:
            image_to_pdf(src, dst)
            return {"ok": True, "method": "image"}
        if ext in {".txt", ".md", ".csv"}:
            from .text_extract import _decode_bytes

            text_to_pdf(_decode_bytes(src.read_bytes()), dst)
            return {"ok": True, "method": "text"}
        if ext in {".xlsx", ".xlsm"}:
            from .text_extract import _extract_table

            text_to_pdf(_extract_table(src)["text"], dst, title=src.stem)
            return {"ok": True, "method": "table"}
        if ext == ".docx":
            docx_to_pdf_simple(src, dst)
            return {"ok": True, "method": "simple"}
        return {"ok": False, "error": f"不支持转换 {ext}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
