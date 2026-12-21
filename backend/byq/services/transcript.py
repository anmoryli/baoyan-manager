"""成绩单只在本机解析。优先按文字位置复原列，缺少表头时按分数和学分的取值辨认。"""
import io
import re
import unicodedata
from pathlib import Path
from statistics import median

from .growth_import import parse_file
from .text_extract import get_ocr, _ocr_lock


ALIASES = {
    "name": "课程名称|课程名|课程中文名称|课程|科目名称|科目|Course Name|Course Title|Subject",
    "term": "学年学期|开课学期|修读学期|学期|学期名称|Semester|Term",
    "year": "学年|开课学年|学年度",
    "code": "课程代码|课号|课程号|课程编号|编号|Course Code",
    "credit": "课程学分|学分|获得学分|学分数|Credits|Credit",
    "score": "考试成绩|课程成绩|总评成绩|最终成绩|总成绩|总评|分数|成绩|成绩分数|Score|Grade",
    "gpa": "课程绩点|成绩绩点|绩点|学分绩点数|GPA|Grade Point",
    "category": "课程类别|课程属性|课程性质|课程类型|课程分类|性质|类别|属性",
    "exam": "考试性质|考试类型|考核方式|考核类型|考试方式|修读性质",
    "attempt": "修读次数|修读次序",
    "_": "学时|总学时|序号|排名|备注|学分绩点|绩点积|平时成绩|期末成绩",
}
TERM = re.compile(r"(?:19|20)\d{2}(?:\s*[-~至—–/]\s*\d{4})?\s*(?:学年度?|年)?\s*[-/ ]?\s*第?\s*(?:[一二三四1234]|春季?|秋季?|夏季?)\s*(?:学期)?(?!\d)|第[一二三四五六七八九十\d]+学期")
NUMBER = re.compile(r"\d{1,3}(?:\.\d+)?")
LEVEL = re.compile(r"通过|不通过|合格|不合格|优秀?|良好?|中等?|及格|不及格|免修|缺考|缓考|[A-FP][+-]?")
IGNORE = re.compile(r"^(\d+页|第\d+页|注[:：]|说明|打印|姓名|学号|学院|班级|专业[:：]|学校|共计|总计|合计|小计|平均|总学分|已修学分|累计|应修学分|加权|必修学分|选修学分|以下空白|成绩单|教务处|毕业学分)")


def clean(text):
    return unicodedata.normalize("NFKC", str(text)).strip()


def compact(text):
    return re.sub(r"\s+", "", text).casefold()


HEADERS = {compact(alias): k for k, group in ALIASES.items() for alias in group.split("|")}
LABEL = re.compile("(" + "|".join(sorted(map(re.escape, HEADERS), key=len, reverse=True)) + r")\s*:", re.I)


def lines(words):
    """PDF 对象的写入顺序可能先右后左，按字框中心线重排，坐标换算到页面宽度的比例。"""
    if not words:
        return
    height = median(w[1] for w in words)
    group = []
    for y, h, x, right, text, conf in sorted(words):
        if group and y - first > height * .54:
            yield sorted(group)
            group = []
        if not group:
            first = y
        group.append((x, right, text, conf))
    yield sorted(group)


def scan(image):
    from PIL import Image
    import numpy as np

    with Image.open(io.BytesIO(image)) as im:
        if im.width * im.height > 40_000_000:
            raise ValueError("图片过大，请缩小到 4000 万像素以内")
        im.thumbnail((3200, 3200))
        with _ocr_lock:
            result, _ = get_ocr()(np.asarray(im.convert("RGB")))
        for box, text, confidence in result or []:
            xx, yy = zip(*box)
            yield (sum(yy)/4, max(yy)-min(yy), min(xx)/im.width, max(xx)/im.width, clean(text), float(confidence))


def ruled_courses(page):
    """教务处常把一张长表折成几栏。先沿边框还原单元格，再从左到右逐栏读。"""
    grid = []
    has_course = False
    for table in page.find_tables().tables:
        rows = table.extract()
        if not rows:
            continue
        # 页底汇总会增加额外的分隔线。合并单元格留下的空位要保留原下标。
        fields = [(i, HEADERS.get(compact(v))) for i, v in enumerate(rows[0]) if v]
        starts = [i for i, (_, key) in enumerate(fields) if key == "name"]
        if not starts or starts[0] != 0:
            continue
        for start, end in zip(starts, starts[1:] + [len(fields)]):
            columns = fields[start:end]
            if not {"credit", "score"} <= {key for _, key in columns}:
                continue
            # 统一成单栏坐标，跨栏和续页沿用上一门课的学期。
            grid.append([(j, j+.8, compact(rows[0][i]), 1) for j, (i, _) in enumerate(columns)])
            for row in rows[1:]:
                cells = [(j, j+.8, row[i].replace("\n", "").strip(), 1)
                         for j, (i, _) in enumerate(columns) if row[i] and row[i].strip()]
                if not cells:
                    continue
                title = compact(cells[0][2])
                if re.match(r"以下空白|毕业设计.*题目|毕业应取得|历年平均|已获得总学分", title):
                    break
                if cells[0][0] == 0:
                    grid.append(cells)
                    if any(columns[c[0]][1] in ("credit", "score") for c in cells):
                        has_course = True
    # 只有表头带文字层的扫描件继续走原来的识别流程。
    return grid if has_course else []


def pages(name, raw):
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        import pymupdf
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or len(doc)>100:
                raise ValueError("请上传已解密的 PDF，一次最多 100 页")
            for page in doc:
                if page.get_drawings() and (grid := ruled_courses(page)):
                    yield f"第 {page.number+1} 页", False, grid
                    continue
                # 文字坐标以未旋转页面为准，先转到阅读方向再按行排序。
                width = page.rect.width
                words = []
                for x,y,a,b,t,*_ in page.get_text("words"):
                    if t.strip() and "�" not in t:
                        box = pymupdf.Rect(x,y,a,b) * page.rotation_matrix
                        words.append(((box.y0+box.y1)/2, box.height, box.x0/width, box.x1/width, clean(t), 1))
                # 扫描页也可能带有电子页码、水印或标题。
                scanned = not any(NUMBER.fullmatch(w[4]) for w in words) or len(words)<4
                if any(len(LABEL.findall(w[4])) >= 2 for w in words):
                    scanned = False
                if scanned:
                    scale = min(3, 3200/max(page.rect.width,page.rect.height))
                    detected = list(scan(page.get_pixmap(matrix=pymupdf.Matrix(scale,scale)).tobytes("png")))
                    words = detected or words
                yield f"第 {page.number+1} 页", scanned, lines(words)
    elif ext in (".png",".jpg",".jpeg",".webp"):
        yield "图片", True, lines(list(scan(raw)))
    else:
        for sheet in parse_file(name,raw):
            grid = [[(i, i+.8, clean(v), 1) for i,v in enumerate(row) if v] for row in sheet["rows"]]
            yield sheet["label"], False, grid


def headers(cells):
    # 兼容「课 程 名 称」和混排的英文表头。
    columns = []
    i = 0
    while i<len(cells):
        for j in range(min(len(cells),i+6),i,-1):
            if j>i+1 and all(compact(c[2]) in HEADERS for c in cells[i:j]):
                continue
            key = HEADERS.get(compact("".join(c[2] for c in cells[i:j])))
            if key:
                columns.append(((cells[i][0]+cells[j-1][1])/2, key))
                i = j
                break
        else:
            i += 1
    return columns if {"name","credit","score"} <= {k for _,k in columns} else []


def split_columns(columns):
    # 同一行重复出现课程名称通常是左右两份成绩。以重复的首字段分块。
    starts = [i for i,(_,k) in enumerate(columns) if k==columns[0][1]]
    if len(starts)<2 or columns[0][1]=="_":
        starts = [0]
        for i,(_,key) in enumerate(columns):
            if key=="name" and any(k=="name" for _,k in columns[starts[-1]:i]):
                starts.append(i)
    for i,start in enumerate(starts):
        end = starts[i+1] if i+1<len(starts) else len(columns)
        boundary = (columns[end-1][0]+columns[end][0])/2 if end<len(columns) else float("inf")
        yield boundary, columns[start:end]


def extract(cells, columns):
    row = {}
    for left,right,text,_ in cells:
        x = (left+right)/2
        _,key = min(columns,key=lambda c:abs(c[0]-x))
        if key != "_":
            sep = " " if key=="name" and text.isascii() else ""
            row[key] = (row.get(key,"")+sep+text).strip()
    return row


def infer(raw):
    """无表头的简明成绩单，先去学期、课程号和性质，再辨认分值与学分。"""
    # 教务系统导出的明细有时每行都写了字段名，按标签读能保留任意次序。
    parts = LABEL.split(raw)
    labeled = {HEADERS[compact(k)]:v.strip(" ,;|、") for k,v in zip(parts[1::2],parts[2::2])}
    if "name" in labeled and ("score" in labeled or "credit" in labeled):
        return labeled
    text = TERM.sub(" ",raw)
    text = re.sub(r"(?:课程名称|课程名|课程代码|成绩|学分|绩点|总评)\s*[:：]?\s*", " ", text)
    text = re.sub(r"[,;|，；]+"," ",text)
    row = {}
    for key,pattern in [("category",r"必修|选修|限选|任选|公选|必选"),("exam",r"考试|考查|重修|补考")]:
        match = re.search(pattern,text)
        if match:
            row[key] = match[0]
            text = text[:match.start()]+" "+text[match.end():]
    code = re.match(r"\s*([A-Za-z]{0,8}\d{3,}[A-Za-z0-9-]*)\s+",text)
    if code:
        row["code"] = code[1]
        text = text[code.end():]
    tokens = text.split()
    values = []
    while tokens and (NUMBER.fullmatch(tokens[-1]) or LEVEL.fullmatch(tokens[-1])) and len(values)<3:
        values.insert(0,tokens.pop())
    if not tokens or len(values)<2:
        return {}
    row["name"] = " ".join(tokens)
    scores = [i for i,v in enumerate(values) if LEVEL.fullmatch(v) or float(v)>12]
    if len(scores)!=1:
        row["review"] = "无表头，分数与学分位置需要核对"
        return row
    row["score"] = values.pop(scores[0])
    row["credit"] = values[0]
    if len(values)>1:
        row["gpa"] = values[1]
        if scores[0] != 1:
            row["review"] = "无表头，学分和绩点位置需要核对"
    return row


def check(row, confidence):
    problems = [row.get("review","")]
    for k,label in [("term","学期"),("name","课程名"),("credit","学分"),("score","成绩")]:
        if not row.get(k):
            problems.append("缺"+label)
    for k,label,limit in [("score","成绩",100),("credit","学分",40),("gpa","绩点",10)]:
        v = row.get(k)
        if v and not (k=="score" and v in ("合格","P","通过")):
            if not NUMBER.fullmatch(v) or float(v)>limit:
                problems.append(label+"需核对")
    if confidence<.88:
        problems.append("扫描识别置信度偏低")
    if any(problems):
        row["review"] = "，".join(filter(bool,problems))
    return row


def parse_transcript(name, raw):
    rows, warnings = [], []
    layout = []
    terms = {}
    for page, scanned, grid in pages(name,raw):
        before = len(rows)
        if Path(name).suffix.lower() in (".csv",".xlsx"):
            layout = []
            terms = {}
        for line_no,cells in enumerate(grid,1):
            if not cells:
                continue
            cols = headers(cells)
            if cols:
                layout = list(split_columns(cols))
                continue
            pending = cells
            for side,(limit,columns) in enumerate(layout or [(float("inf"),[])]):
                group = [c for c in pending if c[0]<limit]
                pending = pending[len(group):]
                if not group:
                    continue
                original = " ".join(c[2] for c in group)
                if IGNORE.match(original.replace(" ","")):
                    continue
                match = TERM.search(original)
                if match and not TERM.sub("",original).strip(" :-·年"):
                    terms[side] = compact(match[0])
                    continue
                row = extract(group,columns) if columns else {}
                if not row or not row.get("name") or not (row.get("credit") or row.get("score")):
                    row = infer(original)
                if not row or not row.get("name") or IGNORE.match(row["name"]):
                    continue
                if not any(NUMBER.fullmatch(c[2]) or LEVEL.fullmatch(c[2]) for c in group) and not row.get("credit") and not LABEL.search(original):
                    continue
                if row.get("term") and row.get("year"):
                    row["term"] = row.pop("year")+"-"+row["term"]
                if not row.get("term"):
                    row["term"] = compact(match[0]) if match else terms.get(side,terms.get(0,""))
                if row.get("term"):
                    terms[side] = row["term"]
                row.update(raw=original, source=f"{name} · {page} · 第 {line_no} 行")
                if scanned:
                    row["scanned"] = "1"
                rows.append(check(row,min(c[3] for c in group)))
        if len(rows)==before:
            warnings.append(f"{page} 没有读到课程，请检查原件清晰度")
    if not rows:
        raise ValueError("没有读到课程，请上传清晰的完整成绩单")
    return {"rows":rows,"warnings":warnings}
