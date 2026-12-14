"""申请材料的排版、合成与导出。

核心约定：
- 预览与导出走同一条合成路径；导出时若输入与最近一次预览一致，直接复制预览文件，
  保证“导出的 PDF 就是用户最后预览的版本”。
- 页码按物理页计算（封面、目录都占页），陈述从成绩单后拖到成绩单前，
  起始页会从第 5 页变为第 3 页，目录与导出同步变化。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import threading
import zipfile
from pathlib import Path
from typing import Any

from .. import config, db
from . import convert

A4_W, A4_H = 595.0, 842.0
MARGIN = 56.0
TOC_LINES_PER_PAGE = 36
# 叠加文字（页眉、页脚、页码、封面、目录）使用的字体名。合成前会避开源文件里已有的字体名，
# 否则与源页资源重名时文字会指向错误的字体对象（提取出来是乱码）。
BASE_FONT_BODY = "BYQCJK"
BASE_FONT_BOLD = "BYQCJKB"
_tls = threading.local()


def font_names() -> tuple[str, str]:
    return getattr(_tls, "font_names", (BASE_FONT_BODY, BASE_FONT_BOLD))

COVER_FIELDS = [
    ("name", "姓名"),
    ("undergrad_school", "本科院校"),
    ("target_school", "目标学校"),
    ("college", "学院"),
    ("program", "方向"),
    ("advisor", "导师"),
    ("date", "日期"),
]


def default_layout() -> dict:
    return {
        "cover": {
            "enabled": True,
            "title": "推免生申请材料",
            "fields": {
                "name": True,
                "undergrad_school": True,
                "target_school": True,
                "college": True,
                "program": True,
                "advisor": False,
                "date": True,
            },
            "custom": [],
            "logo_path": "",
        },
        "toc": {"enabled": True, "title": "目录"},
        "header": {"enabled": True, "text": ""},
        "footer": {"enabled": True, "text": ""},
        "page_number": {
            "enabled": True,
            "start": 1,
            "position": "bottom-center",
            "cover_counted": True,
            "show_on_cover": False,
        },
        "naming_rule": "{序号}_{材料名}_{姓名}_{学校}",
        "limit_scope": "all",
    }


def merge_layout(layout: dict | None) -> dict:
    base = default_layout()
    if not layout:
        return base
    for k, v in layout.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            base[k].update(v)
        else:
            base[k] = v
    return base


# ---------------------------------------------------------------- 文本与绘制


def est_width(text: str, size: float) -> float:
    return sum(size if ord(c) > 0x2E7F else size * 0.55 for c in text)


def fit_text(text: str, size: float, max_w: float) -> str:
    if est_width(text, size) <= max_w:
        return text
    out = ""
    for ch in text:
        if est_width(out + ch + "…", size) > max_w:
            break
        out += ch
    return out + "…"


def _setup_fonts(page) -> None:
    body, bold = font_names()
    if config.FONT_REGULAR.exists():
        page.insert_font(fontname=body, fontfile=str(config.FONT_REGULAR))
    if config.FONT_BOLD.exists():
        page.insert_font(fontname=bold, fontfile=str(config.FONT_BOLD))
    elif config.FONT_REGULAR.exists():
        page.insert_font(fontname=bold, fontfile=str(config.FONT_REGULAR))


def _text(page, rect, text: str, size: float, bold: bool = False, align: int = 0, color=(0.16, 0.16, 0.15)) -> None:
    """在 rect 顶部写入一行文字。

    中文字体的行高约为字号的 1.75 倍，文本框太矮时 insert_textbox 会整段放弃（返回负值），
    所以这里按字号保证最小高度；文字仍从 rect 顶部开始，版面位置不变。
    """
    import pymupdf

    if not text:
        return
    if rect.height < size * 1.8 + 2:
        rect = pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + size * 1.8 + 2)
    body, bold_name = font_names()
    page.insert_textbox(rect, text, fontname=bold_name if bold else body, fontsize=size, color=color, align=align)


def _pick_font_names(resolved: list[dict]) -> tuple[str, str]:
    """选出不与任何源页字体资源重名的字体名。"""
    import pymupdf

    used: set[str] = set()
    for r in resolved:
        if r["status"] != "ok" or not r.get("pdf_path"):
            continue
        try:
            src = pymupdf.open(str(r["pdf_path"]))
            for pno in r["pages"]:
                for f in src.get_page_fonts(pno):
                    used.add(str(f[3]))
                    used.add(str(f[4]))
            src.close()
        except Exception:
            continue
    body, bold = BASE_FONT_BODY, BASE_FONT_BOLD
    while body in used:
        body += "X"
    while bold in used or bold == body:
        bold += "X"
    return body, bold


def parse_page_range(spec: str, total: int) -> list[int]:
    """'1-3,5' -> [0,1,2,4]；空串表示全部。"""
    spec = (spec or "").strip()
    if not spec:
        return list(range(total))
    pages: list[int] = []
    for part in re.split(r"[,，;；\s]+", spec):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-–~至]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b or a < 1 or b > total:
                raise ValueError(f"页码范围 {part} 超出文件页数（共 {total} 页）")
            pages.extend(range(a - 1, b))
        elif part.isdigit():
            n = int(part)
            if n < 1 or n > total:
                raise ValueError(f"页码 {n} 超出文件页数（共 {total} 页）")
            pages.append(n - 1)
        else:
            raise ValueError(f"页码范围格式不正确：{part}")
    if not pages:
        raise ValueError("页码范围为空")
    return pages


# ---------------------------------------------------------------- 上下文


def profile_map() -> dict:
    rows = db.q("SELECT key, value FROM profile_fields")
    return {r["key"]: r["value"] for r in rows}


def load_context(app_id: int) -> dict:
    app = db.q1(
        """SELECT a.*, p.name AS program_name, p.discipline AS discipline, c.name AS college_name,
                  s.name AS school_name, s.region AS school_region
           FROM applications a
           JOIN programs p ON p.id = a.program_id
           JOIN colleges c ON c.id = p.college_id
           JOIN schools s ON s.id = c.school_id
           WHERE a.id=?""",
        (app_id,),
    )
    if not app:
        raise LookupError("申请不存在")
    items = db.q(
        """SELECT i.*, m.name AS material_name, m.category AS material_category, m.scope_type AS scope_type,
                  v.file_path, v.original_name, v.ext, v.size, v.page_count AS version_pages,
                  v.converted_path, v.version_no, v.converted_at
           FROM application_items i
           LEFT JOIN materials m ON m.id = i.material_id
           LEFT JOIN material_versions v ON v.id = i.version_id
           WHERE i.application_id=?
           ORDER BY i.sort_order ASC, i.id ASC""",
        (app_id,),
    )
    fields = db.q("SELECT * FROM application_fields WHERE application_id=? ORDER BY sort_order, id", (app_id,))
    layout = merge_layout(db.jloads(app.get("layout"), {}))
    prof = profile_map()
    advisor = ""
    for f in fields:
        if f["label"].strip() in ("导师", "意向导师", "报考导师"):
            advisor = f["value"]
            break
    if not advisor:
        advisor = prof.get("advisor", "")
    cover_values = {
        "name": prof.get("name", ""),
        "undergrad_school": prof.get("undergrad_school", ""),
        "target_school": app["school_name"],
        "college": app["college_name"],
        "program": app["program_name"],
        "advisor": advisor,
        "date": db.now_iso()[:10],
    }
    return {
        "app": app,
        "items": items,
        "fields": fields,
        "layout": layout,
        "profile": prof,
        "cover_values": cover_values,
    }


# ---------------------------------------------------------------- 校验与解析


def _fmt_size(n: int) -> str:
    return f"{n / 1048576:.1f} MB"


def resolve_items(ctx: dict) -> tuple[list[dict], list[dict]]:
    """解析每个清单项对应的 PDF 与页码，返回 (resolved, issues)。"""
    import pymupdf

    resolved: list[dict] = []
    issues: list[dict] = []
    for it in ctx["items"]:
        r = {
            "item_id": it["id"],
            "label": it["label"],
            "required": bool(it["required"]),
            "material_id": it.get("material_id"),
            "version_id": it.get("version_id"),
            "original_name": it.get("original_name") or "",
            "ext": (it.get("ext") or "").lower(),
            "size": it.get("size") or 0,
            "format_req": (it.get("format_req") or "").upper(),
            "naming_rule": it.get("naming_rule") or "",
            "max_size_mb": it.get("max_size_mb"),
            "max_pages": it.get("max_pages"),
            "locked": bool(it.get("locked")),
            "status": "ok",
            "error": "",
            "pdf_path": None,
            "pages": [],
            "page_count": 0,
            "converted": False,
            "convert_hint": "",
        }
        if not it.get("version_id") or not it.get("file_path"):
            r["status"] = "missing"
            r["error"] = "尚未选择文件"
            if r["required"]:
                issues.append(
                    {
                        "level": "error",
                        "code": "missing",
                        "message": f"缺少必交材料：{r['label']}",
                        "item_id": r["item_id"],
                        "fix": {"type": "picker", "item_id": r["item_id"], "label": "去选择材料"},
                    }
                )
            else:
                issues.append(
                    {
                        "level": "warn",
                        "code": "missing_optional",
                        "message": f"选交材料未提供：{r['label']}",
                        "item_id": r["item_id"],
                        "fix": {"type": "picker", "item_id": r["item_id"], "label": "去选择材料"},
                    }
                )
            resolved.append(r)
            continue

        src = Path(it["file_path"])
        if not src.exists():
            r["status"] = "convert_failed"
            r["error"] = "原件在磁盘上找不到（可能已被移动或删除）"
            issues.append(
                {
                    "level": "error",
                    "code": "file_missing",
                    "message": f"文件丢失：{r['original_name']}",
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "替换文件"},
                }
            )
            resolved.append(r)
            continue

        pdf_path: Path | None = None
        if r["ext"] == ".pdf":
            pdf_path = src
        else:
            conv = Path(it["converted_path"]) if it.get("converted_path") else src.parent / "converted.pdf"
            if not conv.exists():
                res = convert.convert_file(src, conv)
                if res.get("ok"):
                    db.execute(
                        "UPDATE material_versions SET converted_path=?, converted_at=? WHERE id=?",
                        (str(conv), db.now_iso(), it["version_id"]),
                    )
                    r["convert_hint"] = res.get("method", "")
                else:
                    r["status"] = "convert_failed"
                    r["error"] = res.get("error", "转换失败")
            if r["status"] == "ok":
                pdf_path = conv
                r["converted"] = True
                if r["convert_hint"] == "simple":
                    r["convert_hint"] = "simplified"
        if r["status"] != "ok":
            issues.append(
                {
                    "level": "error",
                    "code": "convert_failed",
                    "message": f"转换失败：{r['original_name']}（{r['error']}）",
                    "item_id": r["item_id"],
                    "fix": {"type": "convert", "item_id": r["item_id"], "label": "重试转换"},
                }
            )
            resolved.append(r)
            continue

        try:
            doc = pymupdf.open(str(pdf_path))
            total = doc.page_count
            try:
                pages = parse_page_range(it.get("page_range") or "", total)
            except ValueError as e:
                doc.close()
                r["status"] = "range_error"
                r["error"] = str(e)
                issues.append(
                    {
                        "level": "error",
                        "code": "range_error",
                        "message": f"{r['label']}：{e}",
                        "item_id": r["item_id"],
                        "fix": {"type": "item", "item_id": r["item_id"], "label": "修改页码范围"},
                    }
                )
                resolved.append(r)
                continue
            r["pages"] = pages
            r["page_count"] = len(pages)
            r["total_pages"] = total
            doc.close()
        except Exception as e:  # noqa: BLE001
            r["status"] = "convert_failed"
            r["error"] = f"无法打开 PDF：{e}"
            issues.append(
                {
                    "level": "error",
                    "code": "open_failed",
                    "message": f"文件损坏或无法读取：{r['original_name']}",
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "替换文件"},
                }
            )
            resolved.append(r)
            continue

        r["pdf_path"] = pdf_path
        # 规则校验
        if r["max_pages"] and r["page_count"] > int(r["max_pages"]):
            issues.append(
                {
                    "level": "error",
                    "code": "over_pages",
                    "message": f"{r['label']}限 {int(r['max_pages'])} 页，当前 {r['page_count']} 页",
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "调整页码范围或替换"},
                }
            )
        if r["max_size_mb"] and r["size"] > float(r["max_size_mb"]) * 1048576:
            issues.append(
                {
                    "level": "error",
                    "code": "over_size",
                    "message": f"{r['label']}限 {float(r['max_size_mb']):g} MB，当前 {_fmt_size(r['size'])}",
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "压缩或替换"},
                }
            )
        if r["format_req"] and r["ext"] != "." + r["format_req"].lower().lstrip("."):
            issues.append(
                {
                    "level": "warn",
                    "code": "format",
                    "message": f"{r['label']}院方要求 {r['format_req']} 格式，原件为 {r['ext'].lstrip('.').upper()}"
                    + ("（合成时已自动转 PDF）" if r["converted"] else ""),
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "查看"},
                }
            )
        if r["convert_hint"] == "simplified":
            issues.append(
                {
                    "level": "warn",
                    "code": "simplified",
                    "message": f"{r['original_name']} 使用了简化转换（仅保留文字，未保留原排版）",
                    "item_id": r["item_id"],
                    "fix": {"type": "convert", "item_id": r["item_id"], "label": "重新转换"},
                }
            )
        resolved.append(r)
    return resolved, issues


# ---------------------------------------------------------------- 命名


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    return name[:120] or "未命名"


def render_name(rule: str, ctx: dict, item: dict, idx: int, ext: str) -> tuple[str, bool]:
    app = ctx["app"]
    prof = ctx["profile"]
    values = {
        "序号": f"{idx:02d}",
        "材料名": item["label"],
        "姓名": prof.get("name", ""),
        "学校": app["school_name"],
        "学院": app["college_name"],
        "方向": app["program_name"],
        "批次": app["batch"],
        "年度": str(app.get("year") or ""),
        "本科院校": prof.get("undergrad_school", ""),
    }
    name = rule or ctx["layout"].get("naming_rule") or "{序号}_{材料名}"

    def repl(m: re.Match) -> str:
        return values.get(m.group(1), m.group(0))

    rendered = re.sub(r"\{([^{}]+)\}", repl, name)
    rendered = re.sub(r"_{2,}", "_", rendered).strip("_ ")
    clean = sanitize_filename(rendered)
    return clean + ext, clean != rendered


def export_base_name(ctx: dict) -> str:
    app = ctx["app"]
    prof = ctx["profile"]
    parts = [app["school_name"], app["college_name"], app["program_name"], app["batch"], prof.get("name", "")]
    return sanitize_filename("-".join(p for p in parts if p)) or "申请材料"


# ---------------------------------------------------------------- 合成


def input_hash(ctx: dict, resolved: list[dict]) -> str:
    payload = {
        "app": {k: ctx["app"].get(k) for k in ("id", "batch", "year", "max_total_pages")},
        "layout": ctx["layout"],
        "cover_values": ctx["cover_values"],
        "items": [
            {
                "id": r["item_id"],
                "label": r["label"],
                "version_id": r["version_id"],
                "pages": r["pages"],
                "locked": r["locked"],
                "pdf": str(r["pdf_path"]) if r["pdf_path"] else None,
                "mtime": (r["pdf_path"].stat().st_mtime if r["pdf_path"] and r["pdf_path"].exists() else None),
            }
            for r in resolved
        ],
        "logo": ctx["layout"]["cover"].get("logo_path"),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _draw_cover(doc, ctx: dict) -> None:
    import pymupdf

    layout = ctx["layout"]
    cover = layout["cover"]
    page = doc.new_page(width=A4_W, height=A4_H)
    _setup_fonts(page)
    y = 96.0
    logo = cover.get("logo_path") or ""
    if logo and Path(logo).exists():
        try:
            from PIL import Image

            with Image.open(logo) as im:
                iw, ih = im.size
            max_w, max_h = 170.0, 84.0
            scale = min(max_w / iw, max_h / ih)
            w, h = iw * scale, ih * scale
            x0 = (A4_W - w) / 2
            page.insert_image(pymupdf.Rect(x0, y, x0 + w, y + h), filename=logo)
            y += h + 40
        except Exception:
            pass
    title = cover.get("title") or "推免生申请材料"
    _text(page, pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + 44), title, 26, bold=True, align=pymupdf.TEXT_ALIGN_CENTER)
    y += 58
    app = ctx["app"]
    sub = f"{app['school_name']} · {app['college_name']}"
    _text(page, pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + 26), fit_text(sub, 15, A4_W - 2 * MARGIN), 15, align=pymupdf.TEXT_ALIGN_CENTER, color=(0.35, 0.35, 0.33))
    y += 44
    page.draw_line((MARGIN + 150, y), (A4_W - MARGIN - 150, y), color=(0.85, 0.47, 0.34), width=1.0)
    y += 36

    rows: list[tuple[str, str]] = []
    fields = cover.get("fields") or {}
    for key, label in COVER_FIELDS:
        if fields.get(key):
            val = ctx["cover_values"].get(key, "")
            if key == "date" and val:
                val = val.replace("-", "年", 1).replace("-", "月") + "日" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val) else val
            if val:
                rows.append((label, val))
    for c in cover.get("custom") or []:
        if str(c.get("label", "")).strip():
            rows.append((str(c["label"]).strip(), str(c.get("value", "")).strip()))
    label_w = 110.0
    block_w = 360.0
    x0 = (A4_W - block_w) / 2
    for label, val in rows:
        _text(page, pymupdf.Rect(x0, y, x0 + label_w, y + 26), label, 12.5, color=(0.45, 0.45, 0.43), align=pymupdf.TEXT_ALIGN_RIGHT)
        _text(page, pymupdf.Rect(x0 + label_w + 18, y, x0 + block_w, y + 26), fit_text(val, 13, block_w - label_w - 18), 13)
        y += 30
    if not rows:
        _text(page, pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + 24), "（未选择封面字段）", 11, align=pymupdf.TEXT_ALIGN_CENTER, color=(0.6, 0.6, 0.58))


def _draw_toc(doc, ctx: dict, entries: list[dict], pages: int, display) -> list[int]:
    import pymupdf

    toc = ctx["layout"]["toc"]
    created: list[int] = []
    line_h = 19.0
    for pno in range(pages):
        page = doc.new_page(width=A4_W, height=A4_H)
        _setup_fonts(page)
        created.append(page.number)
        y = 84.0 if pno == 0 else MARGIN
        if pno == 0:
            _text(page, pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + 30), toc.get("title") or "目录", 19, bold=True, align=pymupdf.TEXT_ALIGN_CENTER)
            y += 54
            page.draw_line((MARGIN, y - 14), (A4_W - MARGIN, y - 14), color=(0.88, 0.87, 0.84), width=0.6)
        chunk = entries[pno * TOC_LINES_PER_PAGE : (pno + 1) * TOC_LINES_PER_PAGE]
        for idx, e in enumerate(chunk):
            n = pno * TOC_LINES_PER_PAGE + idx + 1
            label = fit_text(e["label"], 11.5, A4_W - 2 * MARGIN - 90)
            _text(page, pymupdf.Rect(MARGIN, y, MARGIN + 26, y + 20), f"{n:02d}", 10.5, color=(0.6, 0.6, 0.58))
            _text(page, pymupdf.Rect(MARGIN + 30, y, A4_W - MARGIN - 60, y + 20), label, 11.5)
            num = str(display(e["start_page"]))
            _text(page, pymupdf.Rect(A4_W - MARGIN - 50, y, A4_W - MARGIN, y + 20), num, 11.5, align=pymupdf.TEXT_ALIGN_RIGHT)
            lw = est_width(label, 11.5)
            x1 = MARGIN + 30 + lw + 8
            x2 = A4_W - MARGIN - 50 - est_width(num, 11.5) - 8
            if x2 > x1:
                page.draw_line((x1, y + 13), (x2, y + 13), color=(0.75, 0.74, 0.71), width=0.6, dashes="[1 3] 0")
            y += line_h
        if not entries and pno == 0:
            _text(page, pymupdf.Rect(MARGIN, y, A4_W - MARGIN, y + 24), "（清单为空）", 11, align=pymupdf.TEXT_ALIGN_CENTER, color=(0.6, 0.6, 0.58))
    return created


def _draw_running(page, ctx: dict, shown_number: int | None) -> None:
    import pymupdf

    layout = ctx["layout"]
    w, h = page.rect.width, page.rect.height
    _setup_fonts(page)
    app = ctx["app"]
    prof = ctx["profile"]
    header = layout["header"]
    footer = layout["footer"]
    pn = layout["page_number"]
    if header.get("enabled"):
        text = header.get("text") or f"{app['school_name']} {app['college_name']} {app['batch']}申请材料 · {prof.get('name', '')}"
        text = fit_text(text.strip(), 9, w - 2 * MARGIN)
        _text(page, pymupdf.Rect(MARGIN, 24, w - MARGIN, 42), text, 9, color=(0.45, 0.45, 0.43))
        page.draw_line((MARGIN, 44), (w - MARGIN, 44), color=(0.85, 0.84, 0.81), width=0.5)
    if footer.get("enabled"):
        text = footer.get("text") or f"{prof.get('undergrad_school', '')} {prof.get('major', '')} {prof.get('name', '')}"
        text = fit_text(" ".join(text.split()), 9, w - 2 * MARGIN - 120)
        _text(page, pymupdf.Rect(MARGIN, h - 42, w - MARGIN - 120, h - 24), text, 9, color=(0.45, 0.45, 0.43))
        page.draw_line((MARGIN, h - 46), (w - MARGIN, h - 46), color=(0.85, 0.84, 0.81), width=0.5)
    if pn.get("enabled") and shown_number is not None:
        pos = pn.get("position") or "bottom-center"
        num = str(shown_number)
        if pos == "bottom-right":
            rect = pymupdf.Rect(w - MARGIN - 80, h - 42, w - MARGIN, h - 24)
            align = pymupdf.TEXT_ALIGN_RIGHT
        elif pos == "bottom-left":
            rect = pymupdf.Rect(MARGIN, h - 42, MARGIN + 80, h - 24)
            align = pymupdf.TEXT_ALIGN_LEFT
        elif pos == "top-right":
            rect = pymupdf.Rect(w - MARGIN - 80, 24, w - MARGIN, 42)
            align = pymupdf.TEXT_ALIGN_RIGHT
        else:
            rect = pymupdf.Rect(w / 2 - 40, h - 42, w / 2 + 40, h - 24)
            align = pymupdf.TEXT_ALIGN_CENTER
        _text(page, rect, num, 9.5, align=align, color=(0.3, 0.3, 0.29))


def assemble(ctx: dict, resolved: list[dict], out_path: Path) -> dict:
    """按布局合成 PDF，返回页码映射。"""
    import pymupdf

    layout = ctx["layout"]
    cover_on = bool(layout["cover"].get("enabled"))
    toc_on = bool(layout["toc"].get("enabled"))
    pn = layout["page_number"]
    ok_items = [r for r in resolved if r["status"] == "ok"]
    cover_pages = 1 if cover_on else 0
    toc_pages = 0
    if toc_on:
        toc_pages = max(1, math.ceil(len(ok_items) / TOC_LINES_PER_PAGE))
    start = int(pn.get("start") or 1)
    skip = 1 if (cover_on and not pn.get("cover_counted", True)) else 0

    def display(physical: int) -> int:
        return physical - skip + start - 1

    cursor = cover_pages + toc_pages + 1
    entries = []
    for r in ok_items:
        entries.append({"label": r["label"], "start_page": cursor, "page_count": r["page_count"], "item_id": r["item_id"]})
        cursor += r["page_count"]
    total_pages = cursor - 1

    _tls.font_names = _pick_font_names(resolved)
    doc = pymupdf.open()
    try:
        if cover_on:
            _draw_cover(doc, ctx)
        if toc_on:
            _draw_toc(doc, ctx, entries, toc_pages, display)
        for r in ok_items:
            src = pymupdf.open(str(r["pdf_path"]))
            try:
                for pno in r["pages"]:
                    sp = src[pno]
                    page = doc.new_page(width=sp.rect.width, height=sp.rect.height)
                    page.show_pdf_page(page.rect, src, pno)
                    phys = page.number + 1
                    _draw_running(page, ctx, display(phys))
            finally:
                src.close()
        if cover_on and pn.get("enabled") and pn.get("show_on_cover"):
            _draw_running(doc[0], ctx, display(1))
        meta = {
            "title": f"{ctx['app']['school_name']}{ctx['app']['batch']}申请材料",
            "author": ctx["profile"].get("name", ""),
            "subject": f"{ctx['app']['college_name']} {ctx['app']['program_name']}",
            "creator": "保研全流程管理",
            "producer": "保研全流程管理",
            "creationDate": "D:20260101000000+08'00'",
            "modDate": "D:20260101000000+08'00'",
        }
        doc.set_metadata(meta)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # 合并重复对象，并对嵌入字体做子集化：封面、目录、页眉页脚用到的中文字体只保留实际用到的字形
        try:
            doc.subset_fonts()
        except Exception:
            pass
        doc.save(str(out_path), garbage=4, deflate=True)
    finally:
        doc.close()
    return {
        "page_count": total_pages,
        "cover_pages": cover_pages,
        "toc_pages": toc_pages,
        "entries": entries,
        "items": [
            {
                "item_id": r["item_id"],
                "label": r["label"],
                "status": r["status"],
                "start_page": next((e["start_page"] for e in entries if e["item_id"] == r["item_id"]), None),
                "page_count": r["page_count"] if r["status"] == "ok" else 0,
            }
            for r in resolved
        ],
        "numbering": {"start": start, "cover_counted": bool(pn.get("cover_counted", True)), "skip": skip},
    }


def _total_limit_issues(ctx: dict, page_count: int, content_pages: int) -> list[dict]:
    limit = ctx["app"].get("max_total_pages")
    if not limit:
        return []
    scope = ctx["layout"].get("limit_scope") or "all"
    current = page_count if scope == "all" else content_pages
    if current > int(limit):
        return [
            {
                "level": "error",
                "code": "over_pages_total",
                "message": f"本申请限 {int(limit)} 页，当前 {current} 页",
                "item_id": None,
                "fix": {"type": "layout", "label": "调整清单或页码范围"},
            }
        ]
    return []


def _lock_issues(resolved: list[dict]) -> list[dict]:
    issues = []
    ok = [r for r in resolved if r["status"] == "ok"]
    for i, r in enumerate(ok):
        if r["locked"] and i != 0:
            issues.append(
                {
                    "level": "error",
                    "code": "locked",
                    "message": f"已锁定为首页的「{r['label']}」不在第一位",
                    "item_id": r["item_id"],
                    "fix": {"type": "order", "item_id": r["item_id"], "label": "恢复顺序"},
                }
            )
    return issues


def preview(app_id: int) -> dict:
    ctx = load_context(app_id)
    resolved, issues = resolve_items(ctx)
    h = input_hash(ctx, resolved)
    out = config.TMP_DIR / "preview" / f"app-{app_id}.pdf"
    info = assemble(ctx, resolved, out)
    issues = issues + _lock_issues(resolved)
    content_pages = sum(r["page_count"] for r in resolved if r["status"] == "ok")
    issues += _total_limit_issues(ctx, info["page_count"], content_pages)
    db.set_setting(
        f"preview_state:{app_id}",
        {"hash": h, "path": str(out), "built_at": db.now_iso(), "page_count": info["page_count"]},
    )
    return {
        "valid": not any(i["level"] == "error" for i in issues),
        "hash": h,
        "file": f"/api/applications/{app_id}/preview.pdf?v={h[:12]}",
        "built_at": db.now_iso(),
        "validation": issues,
        **info,
    }


# ---------------------------------------------------------------- 导出


def export_plan(ctx: dict, resolved: list[dict], mode: str) -> tuple[list[dict], list[dict]]:
    """返回 (文件清单, 问题)。文件项：{path, size, item_id, label, original_name}。"""
    files: list[dict] = []
    issues: list[dict] = []
    folder = export_base_name(ctx) + "-申请材料"
    seen: dict[str, int] = {}
    idx = 0
    for r in resolved:
        if r["status"] != "ok":
            continue
        idx += 1
        ext = Path(r["original_name"]).suffix.lower() if mode == "originals_zip" else ".pdf"
        if mode == "originals_zip":
            src = Path(ctx["_src_map"][r["item_id"]])
            if r["format_req"] and r["ext"] != "." + r["format_req"].lower().lstrip("."):
                issues.append(
                    {
                        "level": "warn",
                        "code": "format_original",
                        "message": f"{r['label']}院方要求 {r['format_req']} 格式，ZIP 中将放入 {r['ext'].lstrip('.').upper()} 原件",
                        "item_id": r["item_id"],
                        "fix": {"type": "item", "item_id": r["item_id"], "label": "查看"},
                    }
                )
        else:
            src = r["pdf_path"]
        name, changed = render_name(r["naming_rule"], ctx, r, idx, ext)
        rel = f"{folder}/{name}"
        if changed:
            issues.append(
                {
                    "level": "info",
                    "code": "name_sanitized",
                    "message": f"文件名含非法字符，已自动替换：{name}",
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "修改命名规则"},
                }
            )
        key = rel.lower()
        if key in seen:
            issues.append(
                {
                    "level": "error",
                    "code": "duplicate_name",
                    "message": f"文件重名：{name}（与「{seen[key]}」重复）",
                    "item_id": r["item_id"],
                    "fix": {"type": "item", "item_id": r["item_id"], "label": "修改命名规则"},
                }
            )
        else:
            seen[key] = r["label"]
        files.append(
            {
                "path": rel,
                "name": name,
                "size": src.stat().st_size if src and src.exists() else 0,
                "item_id": r["item_id"],
                "label": r["label"],
                "original_name": r["original_name"],
                "src": str(src) if src else "",
            }
        )
    return files, issues


def export(app_id: int, mode: str, check_only: bool = False, force: bool = False) -> dict:
    if mode not in ("pdf", "originals_zip", "pdf_zip"):
        raise ValueError("未知的导出方式")
    ctx = load_context(app_id)
    resolved, issues = resolve_items(ctx)
    ctx["_src_map"] = {}
    for it in ctx["items"]:
        if it.get("file_path"):
            ctx["_src_map"][it["id"]] = it["file_path"]
    issues = issues + _lock_issues(resolved)
    content_pages = sum(r["page_count"] for r in resolved if r["status"] == "ok")

    plan: list[dict] = []
    pdf_info: dict = {}
    if mode in ("pdf", "pdf_zip"):
        h = input_hash(ctx, resolved)
        state = db.get_setting(f"preview_state:{app_id}", {}) or {}
        prev = Path(state.get("path", "")) if state.get("path") else None
        reused = bool(prev and prev.exists() and state.get("hash") == h)
        if reused:
            pdf_info = {"page_count": state.get("page_count"), "entries": [], "items": [], "reused_preview": True}
            # 重新计算页码映射（不重写文件）
            pdf_info.update(_page_map_only(ctx, resolved))
            pdf_path = prev
        else:
            pdf_path = config.TMP_DIR / "preview" / f"app-{app_id}-export.pdf"
            pdf_info = assemble(ctx, resolved, pdf_path)
            pdf_info["reused_preview"] = False
            db.set_setting(
                f"preview_state:{app_id}",
                {"hash": h, "path": str(pdf_path), "built_at": db.now_iso(), "page_count": pdf_info["page_count"]},
            )
        issues += _total_limit_issues(ctx, pdf_info["page_count"], content_pages)
        base = export_base_name(ctx)
        plan = [
            {
                "path": f"{base}-申请材料/{base}.pdf" if mode == "pdf_zip" else f"{base}.pdf",
                "name": f"{base}.pdf",
                "size": pdf_path.stat().st_size,
                "item_id": None,
                "label": "合成 PDF",
                "original_name": "",
                "src": str(pdf_path),
            }
        ]
    else:
        plan, plan_issues = export_plan(ctx, resolved, mode)
        issues += plan_issues

    errors = [i for i in issues if i["level"] == "error"]
    result = {
        "valid": not errors,
        "mode": mode,
        "check_only": check_only,
        "validation": issues,
        "files": [{k: v for k, v in f.items() if k != "src"} for f in plan],
        "page_count": pdf_info.get("page_count"),
        "entries": pdf_info.get("entries", []),
        "reused_preview": pdf_info.get("reused_preview"),
        "content_pages": content_pages,
    }
    if check_only or errors:
        return result

    stamp = db.now_iso().replace(":", "").replace("-", "")[:15]
    out_dir = config.EXPORTS_DIR / f"app-{app_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = export_base_name(ctx)
    if mode == "pdf":
        target = out_dir / f"{base}-{stamp}.pdf"
        shutil.copyfile(plan[0]["src"], target)
    else:
        target = out_dir / f"{base}-{stamp}.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            for f in plan:
                z.write(f["src"], f["path"])
    rec_id = db.execute(
        "INSERT INTO application_exports(application_id, mode, file_path, file_name, page_count, item_count, created_at, meta)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (
            app_id,
            mode,
            str(target),
            target.name,
            pdf_info.get("page_count"),
            len([r for r in resolved if r["status"] == "ok"]),
            db.now_iso(),
            db.jdumps({"files": result["files"], "reused_preview": result["reused_preview"]}),
        ),
    )
    result.update({"export_id": rec_id, "file_name": target.name, "download": f"/api/exports/{rec_id}/download"})
    return result


def _page_map_only(ctx: dict, resolved: list[dict]) -> dict:
    layout = ctx["layout"]
    cover_on = bool(layout["cover"].get("enabled"))
    toc_on = bool(layout["toc"].get("enabled"))
    ok_items = [r for r in resolved if r["status"] == "ok"]
    cover_pages = 1 if cover_on else 0
    toc_pages = max(1, math.ceil(len(ok_items) / TOC_LINES_PER_PAGE)) if toc_on else 0
    cursor = cover_pages + toc_pages + 1
    entries = []
    for r in ok_items:
        entries.append({"label": r["label"], "start_page": cursor, "page_count": r["page_count"], "item_id": r["item_id"]})
        cursor += r["page_count"]
    return {"entries": entries, "items": [{"item_id": e["item_id"], "label": e["label"], "start_page": e["start_page"], "page_count": e["page_count"]} for e in entries]}
