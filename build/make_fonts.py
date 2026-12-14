"""从 Noto Sans SC 可变字体（OFL）生成静态 Regular / Bold 两个 TrueType 文件。

PyMuPDF 写入 CFF(OTF) 字体时字形会错位，TrueType 没有这个问题；可变字体直接使用会落到最细字重，
所以在构建时固化成 400 / 700 两个字重，并裁剪到界面与 PDF 需要的字符范围。

用法：python build/make_fonts.py <可变字体.ttf> <输出目录>
"""
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

src = Path(sys.argv[1])
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)

RANGES = [
    (0x0020, 0x007E),  # ASCII
    (0x00A0, 0x00FF),  # Latin-1
    (0x2010, 0x2027),  # 破折号、引号、省略号
    (0x2030, 0x203B),
    (0x20AC, 0x20AC),
    (0x2190, 0x2193),  # 箭头
    (0x2460, 0x2473),  # ①-⑳
    (0x25A0, 0x25EF),
    (0x3000, 0x303F),  # CJK 标点
    (0x3040, 0x30FF),  # 假名（个别姓名用字）
    (0x3400, 0x4DBF),  # 扩展 A
    (0x4E00, 0x9FFF),  # CJK 基本区
    (0xF900, 0xFAFF),
    (0xFE30, 0xFE4F),
    (0xFF00, 0xFFEF),  # 全角
    (0xFFF0, 0xFFFD),
]

for weight, name in ((400, "NotoSansSC-Regular.ttf"), (700, "NotoSansSC-Bold.ttf")):
    font = TTFont(str(src))
    inst = instancer.instantiateVariableFont(font, {"wght": weight}, inplace=True, updateFontNames=True)
    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.recalc_bounds = True
    opts.drop_tables += ["DSIG"]
    sub = subset.Subsetter(options=opts)
    unicodes = []
    for a, b in RANGES:
        unicodes.extend(range(a, b + 1))
    sub.populate(unicodes=unicodes)
    sub.subset(inst)
    target = out / name
    inst.save(str(target))
    cmap = inst.getBestCmap()
    probe = "保研全流程管理林知夏计算机科学与技术学院曌堃喆淼龑龘靐"
    missing = [c for c in probe if ord(c) not in cmap]
    print(name, round(target.stat().st_size / 1048576, 2), "MB", "glyphs", len(inst.getGlyphOrder()), "missing", "".join(missing) or "无")
