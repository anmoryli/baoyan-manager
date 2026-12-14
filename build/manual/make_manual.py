"""把手册截图加上编号、高亮框和箭头，并生成内置手册 manual.json。

输入：build/manual/steps.json 与 build/manual/raw/*.png（由 manual_capture.js 生成）
输出：resources/manual/img/*.png 与 resources/manual/manual.json
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "build" / "manual"
OUT = ROOT / "resources" / "manual"
FONT = ROOT / "resources" / "fonts" / "NotoSansSC-Bold.ttf"

ACCENT = (217, 119, 87)
WHITE = (255, 255, 255)


def annotate(src: Path, dst: Path, targets: list[dict]) -> None:
    img = Image.open(src).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    font = ImageFont.truetype(str(FONT), 17)
    W, H = img.size
    for t in targets:
        x, y, w, h = t["x"], t["y"], t["w"], t["h"]
        pad = 4
        box = (max(0, x - pad), max(0, y - pad), min(W - 1, x + w + pad), min(H - 1, y + h + pad))
        # 目标在视口之外或没有尺寸时无法标注，跳过
        if box[2] - box[0] < 6 or box[3] - box[1] < 6:
            continue
        d.rounded_rectangle(box, radius=9, fill=(*ACCENT, 16), outline=(*ACCENT, 255), width=3)
        r = 14
        # 编号圆点放在高亮框左上角外侧；贴边时放到框内
        cx = box[0] - 4 if box[0] - 4 - r >= 2 else box[0] + r + 2
        cy = box[1] - 4 if box[1] - 4 - r >= 2 else box[1] + r + 2
        # 小控件（按钮、输入框）画一条短箭头指向它
        if w < 260 and h < 90:
            ax, ay = cx + r - 2, cy + r - 2
            bx, by = box[0] + 10, box[1] + 8
            if cx < box[0] and cy < box[1]:
                d.line((ax, ay, bx, by), fill=(*ACCENT, 255), width=3)
                d.polygon([(bx + 5, by + 1), (bx - 4, by + 1), (bx + 1, by - 5)], fill=(*ACCENT, 255))
        d.ellipse((cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2), fill=(255, 255, 255, 235))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*ACCENT, 255))
        label = str(t["n"])
        tb = d.textbbox((0, 0), label, font=font)
        d.text((cx - (tb[2] - tb[0]) / 2 - tb[0], cy - (tb[3] - tb[1]) / 2 - tb[1]), label, font=font, fill=WHITE)
    out = Image.alpha_composite(img, overlay).convert("RGB")
    dst.parent.mkdir(parents=True, exist_ok=True)
    out.save(dst, optimize=True)


def main() -> int:
    data = json.loads((SRC / "steps.json").read_text(encoding="utf-8"))
    sections = data["sections"]
    steps = data["steps"]
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "img").mkdir(parents=True)
    by_sec: dict[str, list[dict]] = {}
    for s in steps:
        by_sec.setdefault(s["sec"], []).append(s)

    cn = "一二三四五六七八九十"
    out_sections = []
    fig_no = 0
    for idx, sec in enumerate(sections, 1):
        items = by_sec.get(sec["key"], [])
        if not items:
            continue
        html = [f"<p>{sec['intro']}</p>"]
        if sec["key"] == "ai":
            html.append(
                "<div class=\"callout warn\" style=\"margin:12px 0\"><div class=\"grow\">"
                "说明：手册截图里的 AI 回答来自本地演示用的模型接口，用来展示界面和工具过程；"
                "实际使用时请在「关于与帮助 → AI 接口」填写你自己的接口。"
                "</div></div>"
            )
        for n, st in enumerate(items, 1):
            fig_no += 1
            annotate(SRC / "raw" / st["shot"], OUT / "img" / f"{st['id']}.png", st["targets"])
            nums = "".join(f"<b>{t['n']}</b> " for t in st["targets"])
            legend = f"<div class=\"small muted\" style=\"margin-top:6px\">图中标注：{nums.strip()}</div>" if st["targets"] else ""
            html.append(
                f"<h3 id=\"step-{st['id']}\">{idx}.{n} {st['title']}</h3>"
                f"<div class=\"step\">{st['body']}"
                f"<div class=\"you-will-see\"><b>完成这一步后会看到：</b>{st['see']}</div>{legend}</div>"
                f"<figure><img class=\"zoomable\" src=\"/api/manual/img/{st['id']}.png\" alt=\"{st['title']}\">"
                f"<figcaption>图 {fig_no}　{st['title']}</figcaption></figure>"
            )
        out_sections.append({"id": f"sec-{sec['key']}", "title": sec["title"], "html": "\n".join(html)})

    manual = {
        "title": "保研全流程管理 · 使用手册",
        "updated_at": "2026-12-11",
        "intro": (
            "<p>本手册用一名虚构学生“林知夏”的完整案例，带你从建立个人档案开始，走完发现通知、创建申请、"
            "复用材料、设置提醒、AI 定位、导出和归档。每一张截图都来自最终运行的版本，图中的编号、箭头和高亮框标出了要点击的位置，"
            "每一步后面都写明了完成这一步后会看到什么。点击图片可以放大。</p>"
            "<p class=\"small muted\">截图在 macOS 上截取，只包含程序界面，不含窗口边框；"
            "Windows 上的窗口边框和字体渲染可能略有不同。手册随程序内置，断网也能查看。</p>"
        ),
        "sections": out_sections,
    }
    (OUT / "manual.json").write_text(json.dumps(manual, ensure_ascii=False, indent=1), encoding="utf-8")
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(json.dumps({"steps": len(steps), "sections": len(out_sections), "size_mb": round(size / 1048576, 2)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
