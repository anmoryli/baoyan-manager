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
    assert rows[1]["score"] == "良好" and "review" not in rows[1]
    assert "缺学分" in rows[2]["review"]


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


def test_rotated_ruled_transcript():
    # 三栏共用一张横向纸。表头分两行，第二栏和下一页都接着上一栏的学期。
    with pymupdf.open() as doc:
        for n in range(2):
            p = doc.new_page(width=180, height=720)
            p.set_rotation(90)
            matrix = p.derotation_matrix
            for side in range(3):
                x = 10 + side*230
                for i, cells in enumerate([
                    ["课 程\n名 称", "性\n质", "学\n分", "成\n绩", "绩\n点"],
                    ["2024-2025学年 第1学期"] if not n and not side else [],
                    [["数学", "英语", "物理"][side] if not n else "实践", "必修", "1.5", "92.5", "4.0"],
                    ["历年平均成绩", "", "20", "90", "3.8"],
                ]):
                    if n and side and i == 2:
                        cells = []
                    y = 10 + i*32
                    edges = [0, 100, 130, 160, 195, 220]
                    for j, text in enumerate(cells):
                        left = x + edges[j]
                        right = x + (220 if len(cells) == 1 else edges[j+1])
                        p.draw_rect(pymupdf.Rect(left, y, right, y+32)*matrix)
                        p.insert_text(pymupdf.Point(left+3, y+12)*matrix, text,
                                      fontsize=8, fontname="china-s", rotate=90)
        rows = parse_transcript("横向.pdf", doc.tobytes())["rows"]
    assert [r["name"] for r in rows] == ["数学", "英语", "物理", "实践"]
    for row in rows:
        assert row["term"] == "2024-2025学年第1学期"
        assert [row[k] for k in ("category", "credit", "score", "gpa")] == ["必修", "1.5", "92.5", "4.0"]


def test_english_grade_and_quarter_layout():
    raw = "Term,Course Code,Course Title,Units,Final Grade\nFall 2025,CS1,Data Science,.5,A-".encode()
    row, = parse_transcript("sample.csv",raw)["rows"]
    assert (row["term"],row["name"],row["credit"],row["score"]) == ("Fall 2025","Data Science","0.5","A-")
    with pymupdf.open() as doc:
        page(doc,[["SPRING 2025"],["MATH 123 CALCULUS 4.0 3.7"],["QTR ATTEMPTED: 4.0 GPA: 3.7"]])
        row, = parse_transcript("sample.pdf",doc.tobytes())["rows"]
    assert row["gpa"]=="3.7" and row["score"]=="绩点制" and row["name"]=="CALCULUS"


def test_semesters_share_course_name():
    raw = ",第一学期,,第二学期,\n课程名称,学分,成绩,学分,成绩\n算法,2,85,3,90".encode()
    rows = parse_transcript("split.csv",raw)["rows"]
    assert [(x["term"],x["score"]) for x in rows]==[("第一学期","85"),("第二学期","90")]


def test_local_model_only_sees_header(clean_db, monkeypatch):
    from byq.services import assistant_stream, model_profiles
    owner = "local-transcript"
    item = model_profiles.save(owner, dict(name="本机", model="demo", base_url="http://127.0.0.1:8888"))
    model_profiles.select(owner, item["id"])
    seen = []

    async def complete(cfg, messages, tools, receive):
        seen.append(messages[-1]["content"])
        receive('["term","name","score","credit"]')

    monkeypatch.setattr(assistant_stream, "complete", complete)
    raw = "学期,课程名称,综合考评,学分\n大一,数据结构,92,3".encode()
    row, = parse_transcript("test.csv", raw, owner=owner)["rows"]
    assert row["credit"]=="3" and row["score"]=="92"
    assert len(seen)==1 and "综合考评" in seen[0] and "数据结构" not in seen[0]
    model_profiles.select(owner, "default")
    parse_transcript("test.csv", raw, owner=owner)
    assert len(seen)==1
