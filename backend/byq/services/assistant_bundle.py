"""综合助手的本机选材与合并。选材快照由服务器保存，导出前再核对授权和文件版本。"""
import asyncio
import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from .. import config, db
from . import convert, materials, text_extract

EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".docx", ".txt"}
# 按官网要求出现的次序匹配。同一句里的英语成绩单不重复计为本科成绩单。
KINDS = {
    "英语成绩": r"英语(?:水平|能力|等级|考试)?(?:成绩单?|证明|证书)?|外语(?:水平|能力|成绩|证明)|四级|六级|四六级|CET[- ]?[46]|雅思|托福|IELTS|TOEFL",
    "成绩单": r"成绩单|学业成绩|本科成绩|在校成绩|教务成绩|transcript",
    "排名证明": r"排名|成绩名次|专业名次",
    "简历": r"简历|履历|\bCV\b|resume",
    "个人陈述": r"个人陈述|自述|自荐信|个人介绍|personal statement",
    "推荐信": r"推荐信|推荐书|专家推荐表",
    "申请表": r"申请表|报名表|信息表|申请书|报名登记表",
    "获奖证书": r"获奖|奖项|奖励|竞赛|荣誉|奖学金|得奖",
    "科研证明": r"科研|论文|专利|学术成果|研究成果",
    "身份证": r"身份证(?!明)",
    "学生证": r"学生证",
    "学籍证明": r"学籍|学信网",
    "推免资格": r"推免资格|推免证明",
    "研究计划": r"研究计划|研修计划",
    "承诺书": r"承诺书",
}
_PATTERN = re.compile("|".join(f"(?P<{k}>{v})" for k,v in KINDS.items()), re.I)


def _kinds(text):
    return list(dict.fromkeys(m.lastgroup for m in _PATTERN.finditer(text)))


def _allowed(m, target):
    if m["scope_type"] == "general":
        return True
    return any(all(not scope.get(f"{field}_id") or scope.get(f"{field}_name") == target[field]
                   for field in ("school", "college", "program"))
               for scope in materials.scopes_of(m["id"]))


def _library(target):
    # 只读当前版本的索引，整份正文不进入助手上下文。
    for m in db.q("""SELECT m.id,m.name,m.category,m.scope_type,v.id AS version,v.original_name,
                      v.file_path,v.sha256,v.ext,substr(v.text_content,1,120) AS heading
                      FROM materials m JOIN material_versions v ON v.id=m.current_version_id
                      AND v.material_id=m.id ORDER BY m.id"""):
        if not _allowed(m, target):
            continue
        path = Path(m["file_path"])
        if m["ext"] not in EXTENSIONS or not path.is_file() or not path.resolve().is_relative_to(config.MATERIALS_DIR.resolve()):
            continue
        tags = [m["category"]] if m["category"] in KINDS else _kinds(m["name"]+" "+m["original_name"])
        if not tags:
            tags = _kinds((m["heading"] or "").split("\n")[0])
        yield tags, dict(name=m["original_name"], version=m["version"], sha256=m["sha256"],
                         priority=1 if m["scope_type"]=="dedicated" else 0)


def _limit(text):
    # 只采用明确针对合并文件或总大小的限制。
    sizes = []
    for line in re.split(r"[。；\n]", text):
        if re.search("单个|每份|每个",line) or not re.search(r"合并|总大小|总容量|一个文件|PDF",line,re.I):
            continue
        for n,unit in re.findall(r"(\d+(?:\.\d+)?)\s*(MB?|KB?|GB?)\b", line, re.I|re.ASCII):
            sizes.append(int(float(n)*1024**("KMG".index(unit.upper()[0])+1)))
    return min(sizes, default=None)


def plan(user, notice, extra_files=None):
    """按官网清单选材。单件同优先级重名时保留缺口，多项成果按原件哈希去重。"""
    target = {k:notice.get(k) or "" for k in ("school","college","program")}
    if not user or not target["school"]:
        raise ValueError("请先确定账号和申请学校")
    warnings, missing, items = [], [], []
    candidates = list(_library(target))
    for path in map(Path,extra_files or []):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            raise ValueError("请重新选择本次授权的 PDF、图片、DOCX 或 TXT 原件")
        tags = _kinds(path.stem)
        if not tags:
            warnings.append(f"{path.name} 的材料类别不明确，未选入")
        candidates.append((tags,dict(name=path.name,path=str(path.resolve()),priority=2,
                                     sha256=text_extract.file_sha256(path))))
    if not notice.get("verified"):
        warnings.append("材料要求尚未核实，合并件仅供核对")
    labels = notice.get("materials") or []
    if not labels:
        warnings.append("未找到官网材料清单，请补充要求")
    used = set()
    for label in labels:
        required = not re.search("可选|选交|选填|如有|自愿|非必需|非必须|非必交",label)
        matches = []
        tags = _kinds(label)
        if not tags and required:
            missing.append(label)
        for tag in tags:
            pool = {m["sha256"]:m for kinds,m in candidates if tag in kinds}
            options = list(pool.values())
            if options and tag not in ("获奖证书","科研证明"):
                priority = max(m["priority"] for m in options)
                options = [m for m in options if m["priority"]==priority]
                if len(options)>1 and tag!="推荐信":
                    warnings.append(f"{tag} 找到多个版本，请指定本次使用的文件")
                    options = []
            if tag=="推荐信" and re.search(r"[两二2]\s*[封份位名]",label) and len(options)!=2:
                warnings.append("请核对两封推荐信是否齐全")
                if len(options)>2:
                    options = []
                elif len(options)==1 and required:
                    missing.append("第二封推荐信")
            if not options and required:
                missing.append(tag)
            for m in options:
                if m["sha256"] in used:
                    continue
                if Path(m["name"]).suffix.lower() in {".docx",".txt"}:
                    warnings.append(f"{m['name']} 按文字排版，请核对签名、图片和版式")
                used.add(m["sha256"])
                matches.append(m)
        items.append(dict(label=label, required=required, matches=matches))
    return dict(owner=user,target=target,items=items,missing=list(dict.fromkeys(missing)),
                warnings=list(dict.fromkeys(warnings)), draft=bool(missing or warnings),
                max_bytes=_limit(notice.get("text") or ""))


def _source(m, target):
    if "version" in m:
        v = materials.version_file(m["version"])
        current = materials.get_material(v["material_id"]) if v else None
        if not current or current["current_version_id"]!=m["version"] or not _allowed(current,target):
            raise PermissionError("材料版本或使用范围已变更，请重新整理")
        path = Path(v["file_path"])
        if not path.resolve().is_relative_to(config.MATERIALS_DIR.resolve()):
            raise PermissionError("材料路径不在本机材料库")
    else:
        path = Path(m["path"])
    if path.is_symlink() or not path.is_file() or text_extract.file_sha256(path)!=m["sha256"]:
        raise ValueError(f"{m['name']} 已变更，请重新整理")
    return path


def export(user, plan, output, cancel=None):
    """逐份检查并合并。全部通过后独占创建文件，原件和已生成的文件都不改动。"""
    if not user or user!=plan["owner"]:
        raise PermissionError("只能导出当前账号的材料")

    def check():
        if cancel and cancel.is_set():
            raise asyncio.CancelledError

    count = 0
    with TemporaryDirectory() as folder, pymupdf.open() as combined:
        check()
        if plan["draft"]:
            page = combined.new_page()
            page.insert_text((42,70),"草稿 · 申请材料待核对",fontname="china-s",fontsize=20)
            page.insert_textbox((42,100,545,800),"\n".join(["缺少 "+v for v in plan["missing"]]+plan["warnings"])[:500],
                                fontname="china-s",fontsize=11)
        for item in plan["items"]:
            for m in item["matches"]:
                check()
                path = _source(m,plan["target"])
                if path.suffix.lower()!=".pdf":
                    converted = Path(folder)/f"{count}.pdf"
                    status = convert.convert_file(path,converted)
                    if not status["ok"]:
                        logging.warning("申请材料转换失败，格式 %s",path.suffix)
                        raise ValueError(f"{m['name']} 转换失败，请提供 PDF")
                    path = converted
                with pymupdf.open(path) as doc:
                    if not doc.is_pdf or doc.needs_pass or not len(doc):
                        raise ValueError(f"{m['name']} 请提供可读且未加密的 PDF")
                    combined.insert_pdf(doc,links=False)
                    count += 1
        if not count:
            raise ValueError("没有匹配到可合并的原件，请补充材料")
        data = combined.tobytes(garbage=3,deflate=True)
        pages = len(combined)
    if plan["max_bytes"] and len(data)>plan["max_bytes"]:
        raise ValueError(f"合并后文件超出官网限制 {plan['max_bytes']/1024**2:g} MB，请压缩原件")
    check()
    with Path(output).open("xb") as stream:
        stream.write(data)
    return pages
