"""文件解析工具。保留工作表、页码和空行，方便学生回查原件。"""
import csv
import io
import re
import zipfile
from pathlib import Path

from .text_extract import ocr_image_bytes


def parse_file(name: str, raw: bytes, text_mode=False):
    suffix = Path(name).suffix.lower()
    sheets = []
    remaining = 300000

    def add(label, rows, scanned=False):
        nonlocal remaining
        values = []
        for row in rows:
            remaining -= len(row)
            if remaining < 0:
                raise ValueError("单元格超过 30 万，请按工作表或页码拆分")
            values.append(["" if x is None else str(x).strip() for x in row])
        if any(any(row) for row in values):
            if text_mode:
                values = [["\n".join(" ".join(row) for row in values)]]
            sheets.append(dict(label=label, rows=values, scanned=scanned))

    def prose(label, text, scanned):
        add(label, ([line] if text_mode else re.split(r"\s+", line.strip())
                    for line in text.splitlines()), scanned)

    if suffix == ".csv":
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = raw.decode("gb18030")
        add("CSV", csv.reader(io.StringIO(content, newline="")))
    elif suffix == ".xlsx":
        import openpyxl
        # 先查解压总量，避免压缩包和超大合并区域耗尽内存。
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 48 * 1024**2:
                raise ValueError("解压后超过 48 MB，请拆分工作簿")
        book = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, keep_links=False)
        try:
            for sheet in book.worksheets:
                if sheet.max_row * sheet.max_column > remaining:
                    raise ValueError(f"{sheet.title} 范围太大，请清理多余空行和空列")
                rows = [list(row) for row in sheet.values]
                for region in sheet.merged_cells.ranges:
                    for r, c in region.cells:
                        rows[r-1][c-1] = rows[region.min_row-1][region.min_col-1]
                add(sheet.title, rows)
        finally:
            book.close()
    elif suffix == ".pdf":
        import pymupdf as fitz
        with fitz.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("请提供已解密的 PDF")
            if len(doc) > 100:
                raise ValueError("一次最多处理 100 页，请先拆分")
            for page in doc:
                label = f"第 {page.number+1} 页"
                text = page.get_text(sort=True).strip()
                tables = page.find_tables().tables if text and not text_mode else []
                if tables and any(any(any(r) for r in t.extract()) for t in tables):
                    for index, table in enumerate(tables, 1):
                        add(f"{label} 表 {index}", table.extract())
                elif text:
                    prose(label, text, False)
                else:
                    scale = min(2.0, 3200 / max(page.rect.width, page.rect.height))
                    image = page.get_pixmap(matrix=fitz.Matrix(scale, scale)).tobytes("png")
                    prose(label, ocr_image_bytes(image), True)
    elif suffix in (".jpg", ".jpeg", ".png", ".webp"):
        prose("图片", ocr_image_bytes(raw), True)
    else:
        raise ValueError("请选择 XLSX、CSV、PDF、PNG、JPG 或 WebP 文件")
    if not sheets:
        raise ValueError("未识别到内容，请检查原件清晰度或手动录入")
    return sheets

