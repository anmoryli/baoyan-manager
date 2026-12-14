"""本地文档解析与 OCR：PDF / DOCX / TXT / 表格 / 图片 / 扫描件。

全部在本机完成，原件不离开用户电脑。
"""
from __future__ import annotations

import csv
import io
import re
import threading
from pathlib import Path
from typing import Any

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
TEXT_EXTS = {".txt", ".md", ".csv"}
DOC_EXTS = {".docx"}
TABLE_EXTS = {".xlsx", ".xlsm"}
PDF_EXTS = {".pdf"}
SUPPORTED_EXTS = IMAGE_EXTS | TEXT_EXTS | DOC_EXTS | TABLE_EXTS | PDF_EXTS

_ocr_lock = threading.RLock()  # 可重入：ocr_image_bytes 持有锁时会再次调用 get_ocr()
_ocr_engine: Any = None


def get_ocr():
    """RapidOCR（ONNXRuntime，CPU 推理，模型随包提供）。"""
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                from rapidocr_onnxruntime import RapidOCR

                _ocr_engine = RapidOCR()
    return _ocr_engine


def ocr_image_bytes(data: bytes) -> str:
    import numpy as np
    from PIL import Image

    with _ocr_lock:
        img = Image.open(io.BytesIO(data))
        img = img.convert("RGB")
        arr = np.array(img)
        result, _ = get_ocr()(arr)
    if not result:
        return ""
    # 按 y 坐标分行，再按 x 排序
    items = []
    for box, text, conf in result:
        try:
            ys = [p[1] for p in box]
            xs = [p[0] for p in box]
            items.append((sum(ys) / len(ys), min(xs), text, float(conf)))
        except Exception:
            items.append((0.0, 0.0, text, float(conf)))
    items.sort(key=lambda t: (round(t[0] / 12), t[1]))
    lines: list[str] = []
    cur_y = None
    cur: list[str] = []
    for y, _x, text, _c in items:
        if cur_y is None or abs(y - cur_y) <= 12:
            cur.append(text)
            cur_y = y if cur_y is None else cur_y
        else:
            lines.append(" ".join(cur))
            cur = [text]
            cur_y = y
    if cur:
        lines.append(" ".join(cur))
    return "\n".join(lines)


def _decode_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(data).best()
        if best is not None:
            return str(best)
    except Exception:
        pass
    return data.decode("utf-8", errors="ignore")


def _extract_pdf(path: Path) -> dict:
    import pymupdf

    doc = pymupdf.open(str(path))
    pages = []
    ocr_used = False
    try:
        for i, page in enumerate(doc):
            text = (page.get_text() or "").strip()
            used_ocr = False
            if len(re.sub(r"\s+", "", text)) < 12:
                # 扫描页：渲染后 OCR
                try:
                    pix = page.get_pixmap(dpi=170)
                    text = ocr_image_bytes(pix.tobytes("png")).strip()
                    used_ocr = bool(text)
                    ocr_used = ocr_used or used_ocr
                except Exception:
                    pass
            pages.append({"index": i + 1, "text": text, "ocr": used_ocr})
    finally:
        doc.close()
    return {
        "pages": pages,
        "text": "\n\n".join(p["text"] for p in pages if p["text"]),
        "page_count": len(pages),
        "ocr_used": ocr_used,
    }


def _extract_docx(path: Path) -> dict:
    import docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for row in t.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    text = "\n".join(parts)
    return {"pages": [{"index": 1, "text": text, "ocr": False}], "text": text, "page_count": None, "ocr_used": False}


def _extract_table(path: Path) -> dict:
    rows: list[str] = []
    if path.suffix.lower() == ".csv":
        data = _decode_bytes(path.read_bytes())
        for r in csv.reader(io.StringIO(data)):
            if any(c.strip() for c in r):
                rows.append(" | ".join(c.strip() for c in r))
    else:
        import openpyxl

        wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
        for ws in wb.worksheets:
            rows.append(f"【工作表】{ws.title}")
            for r in ws.iter_rows(values_only=True):
                cells = ["" if c is None else str(c).strip() for c in r]
                if any(cells):
                    rows.append(" | ".join(cells))
        wb.close()
    text = "\n".join(rows)
    return {"pages": [{"index": 1, "text": text, "ocr": False}], "text": text, "page_count": None, "ocr_used": False}


def _extract_image(path: Path) -> dict:
    from PIL import Image, ImageOps

    img = Image.open(str(path))
    img = ImageOps.exif_transpose(img)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    text = ocr_image_bytes(buf.getvalue())
    return {"pages": [{"index": 1, "text": text, "ocr": True}], "text": text, "page_count": 1, "ocr_used": True}


def extract_text(path: str | Path) -> dict:
    """返回 {text, pages, page_count, ocr_used, ext, error?}。"""
    p = Path(path)
    ext = p.suffix.lower()
    out: dict[str, Any] = {"ext": ext, "text": "", "pages": [], "page_count": None, "ocr_used": False}
    try:
        if ext in PDF_EXTS:
            out.update(_extract_pdf(p))
        elif ext in DOC_EXTS:
            out.update(_extract_docx(p))
        elif ext in TABLE_EXTS or ext == ".csv":
            out.update(_extract_table(p))
        elif ext in IMAGE_EXTS:
            out.update(_extract_image(p))
        elif ext in TEXT_EXTS:
            text = _decode_bytes(p.read_bytes())
            out.update({"pages": [{"index": 1, "text": text, "ocr": False}], "text": text})
        else:
            out["error"] = f"暂不支持的文件类型：{ext}"
    except Exception as e:  # noqa: BLE001
        out["error"] = f"解析失败：{type(e).__name__}: {e}"
    return out


def page_count(path: str | Path) -> int | None:
    p = Path(path)
    ext = p.suffix.lower()
    try:
        if ext in PDF_EXTS:
            import pymupdf

            d = pymupdf.open(str(p))
            n = d.page_count
            d.close()
            return n
        if ext in IMAGE_EXTS:
            return 1
    except Exception:
        return None
    return None


def file_sha256(path: str | Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
