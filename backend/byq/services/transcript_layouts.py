"""把同一课程横跨多个学期、按季度分栏的表格转换成单门课程。"""
import re

# 同一行的学分、成绩反复出现时，按表头横坐标归到对应学期。
_CREDIT = re.compile(r"[学學举单]分[数數]?")
_SUBJECT = re.compile(r"科[目日]|課程|课程")
_VALUE = re.compile(r"\d{1,3}(?:\.\d+)?|[A-F][+-]?|及格|合格|良好|优秀|通过")


def semester_matrix(grid):
    for i, cells in enumerate(grid[:30]):
        credits = [(a+b)/2 for a,b,v,_ in cells if _CREDIT.match(v)]
        if len(credits)<2:
            continue
        titles = [(a,v) for row in grid[max(i-3,0):i+1] for a,_,v,_ in row if _SUBJECT.match(v)]
        if not titles or len(credits)<=len(titles):
            continue
        # 每一栏以课程名称为起点。有多组学分的栏，按各自表头分开。
        terms = [(a,v) for row in grid[max(0,i-3):i+1] for a,_,v,_ in row
                 if re.fullmatch(r"第?[一二三四1234][学學]期|暑期|春季|秋季",v)]
        for left, (x, _) in enumerate(titles):
            edge = titles[left+1][0] if left+1<len(titles) else float("inf")
            cols = [c for c in credits if x < c < edge]
            if len(cols)<2:
                continue
            # 课程名称通常比表头靠左，栏间数字靠右，取最后一个数字列和下一栏标题的中间位置。
            gap = min(b-a for a,b in zip(cols,cols[1:]))
            start = 0 if not left else (max(c for c in credits if c<x)+gap*.6+x)/2
            end = (cols[-1]+gap*.6+edge)/2
            for n, line in enumerate(grid[i+1:],i+2):
                name = "".join(v for a,b,v,_ in line if start<=a<cols[0]-gap*.3 and not _VALUE.fullmatch(v))
                if not name or re.search("空白|平均|合计|總計|總分|总分|学分|學分|TRANSCRIPT",name):
                    continue
                for j,c in enumerate(cols):
                    values = [v for a,b,v,_ in line if c-gap*.32 <= (a+b)/2 < min(end,c+gap*.8)
                              and _VALUE.fullmatch(v)]
                    if len(values)!=2 or not values[0].replace(".","").isdigit():
                        continue
                    term = next((v for a,v in terms if abs(a-c)<gap*.45),"")
                    yield n, dict(name=name, term=term, credit=values[0], score=values[1],
                                  review="请核对分学期的课程和分数" if not term or len(titles)>1 else "")
        break


_QUARTER = re.compile(r"^(AUTUMN|FALL|WINTER|SPRING|SUMMER)\s+(\d{4})\b")
_COURSE = re.compile(r"^([A-Z& ]{1,12}\s+\d[0-9X]{2})\s+(?:(.+?)\s+)?(\d{1,2}\.\d+)\s+(\d\.\d+|CR|NC|X|W|I)(?:\s+/\w+)?$")


def quarter_records(grid):
    # 季度制原件用绩点记分。只在有季度汇总和绩点栏的版面上采用此读法。
    text = " ".join(c[2] for line in grid for c in line)
    if not re.search(r"QTR\s+ATTEMPTED",text) or "GPA" not in text:
        return
    breaks = [0,.5,1] if any(x>.5 and _QUARTER.match(" ".join(c[2] for c in row[i:]))
                              for row in grid for i,(x,_,_,_) in enumerate(row)) else [0,1]
    for start, end in zip(breaks,breaks[1:]):
        term = ""
        for n,line in enumerate(grid,1):
            raw = " ".join(v for x,_,v,_ in line if start<=x<end)
            period = _QUARTER.match(raw)
            if period and not re.search(r"\(\d+/",raw):
                term = period[0]
                continue
            match = _COURSE.fullmatch(raw)
            if not match:
                continue
            code, title, credit, grade = match.groups()
            row = dict(name=title or code, code=code, term=term, credit=credit, score=grade)
            if grade[0].isdigit():
                row.update(gpa=grade, score="绩点制")
            elif grade != "CR":
                row["review"] = "特殊修读状态，请核对是否计入"
            if "/" in raw or not title or grade=="0.0":
                row["review"] = "请核对修读状态及绩点"
            yield n,row
