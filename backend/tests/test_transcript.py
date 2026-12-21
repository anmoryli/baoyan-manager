"""成绩单按版面解析，不要求固定的文字写入顺序。"""
import io

import pymupdf

from byq.services.transcript import parse_transcript


def page(doc, rows):
    p = doc.new_page(width=800)
    for y,values in enumerate(rows):
        for x,text in reversed(list(enumerate(values))):
            p.insert_text((20+x*95,40+y*22),text,fontname="china-s",fontsize=10)


def test_columns_and_continuation(client):
    with pymupdf.open() as doc:
        page(doc, [
            ["课程名称","学分","成绩","绩点"]*2,
            ["第一学期","","","","第二学期"],
            ["高等数学","3","91","4","大学英语","2","85","3"],
        ])
        page(doc,[["概率论","2","88","3.5","体育","1","通过"]])
        result=client.post("/api/import/transcript",data={"file":(io.BytesIO(doc.tobytes()),"成绩.pdf")})
    rows=result.json["rows"]
    assert [(r["name"],r["term"],r["score"]) for r in rows]==[
        ("高等数学","第一学期","91"),("大学英语","第二学期","85"),
        ("概率论","第一学期","88"),("体育","第二学期","通过")]
    assert "第 2 页" in rows[2]["source"]
    assert all("review" not in r for r in rows)


def test_headerless():
    with pymupdf.open() as doc:
        page(doc,[["2025-2026学年第一学期"],["高等数学","3","90","4"],["大学英语","86","2"],["平均成绩","91","3"]])
        rows=parse_transcript("a.pdf",doc.tobytes())["rows"]
    assert len(rows)==2
    assert rows[0]["term"]=="2025-2026学年第一学期"
    assert rows[0]["gpa"]=="4"
    assert rows[1]["credit"]=="2"


def test_csv_review():
    raw="课程名称,学期,课程代码,学分,成绩,绩点\n数学,大一,MA,3,90,4\n英语,大一,EN,2,良好,\n美术,大一,AR,,81,3".encode()
    rows=parse_transcript("a.csv",raw)["rows"]
    assert rows[0]["code"]=="MA" and "review" not in rows[0]
    assert "成绩" in rows[1]["review"] and "缺学分" in rows[2]["review"]


def test_labeled_and_missing_score():
    raw = "课程名称:物理 绩点:3.5 成绩:90 学分:2\n课程名称:音乐 学分:1".encode()
    rows = parse_transcript("a.csv", raw)["rows"]
    assert rows[0]["credit"] == "2" and rows[0]["gpa"] == "3.5"
    assert "缺成绩" in rows[1]["review"]


def test_scan_pdf():
    # 用图片重新生成无文字层的成绩单，走完整 OCR 流程。
    with pymupdf.open() as src, pymupdf.open() as doc:
        page(src, [["第一学期"], ["课程名称","学分","成绩","绩点"],
                   ["高等数学","3","92","4"], ["大学英语","2","86","3"]])
        image = src[0].get_pixmap(clip=pymupdf.Rect(0,0,380,120), matrix=pymupdf.Matrix(4,4))
        target = doc.new_page(width=507, height=160)
        target.insert_image(target.rect, pixmap=image)
        rows = parse_transcript("扫描.pdf", doc.tobytes())["rows"]
    assert [(r["name"],r["score"],r["scanned"]) for r in rows] == [
        ("高等数学","92","1"), ("大学英语","86","1")]
