"""把学生核对过的简历正文按原顺序排成 PDF。"""
from flask import Response
import pymupdf as fitz

from .. import config
from .common import body, handle_errors, make_blueprint

bp = make_blueprint("projects", "/api/projects")


def render_resume(title: str, content: str) -> bytes:
    if not title or not content or len(title) > 80 or len(content) > 30000:
        raise ValueError("请填写标题和简历正文，标题最多 80 字，正文最多 30000 字")
    font = fitz.Font(fontfile=str(config.FONT_REGULAR))
    with fitz.open() as doc:
        # 逐字符量宽，避免中文和长英文单词溢出页面。
        page = None
        y = 800
        for line_index, line in enumerate([title, *content.splitlines()]):
            size = 18 if line_index == 0 else 11
            parts = []
            current = ""
            width = 0
            for ch in line:
                delta = font.text_length(ch, fontsize=size)
                if width + delta > 485:
                    parts.append(current)
                    current, width = "", 0
                current += ch
                width += delta
            parts.append(current)
            for part in parts:
                if y > 782:
                    page = doc.new_page(width=595, height=842)
                    page.draw_line((54, 43), (541, 43), color=(.16, .31, .57), width=2)
                    page.insert_text((520, 809), str(len(doc)), fontsize=9)
                    y = 80
                page.insert_text((54, y), part, fontsize=size, color=(.1, .16, .27),
                                 fontname="NotoSC", fontfile=str(config.FONT_REGULAR))
                y += 32 if line_index == 0 else 20
        doc.subset_fonts()
        return doc.tobytes(garbage=4, deflate=True)


@bp.post("/resume")
@handle_errors
def resume():
    data = body()
    pdf = render_resume(str(data.get("title") or "").strip(), str(data.get("content") or "").strip())
    return Response(pdf, mimetype="application/pdf", headers={"Cache-Control": "no-store"})
