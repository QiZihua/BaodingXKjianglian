# -*- coding: utf-8 -*-
"""PPT 判分算子：由官方 ``rule`` 表的属性驱动（7.0 第四批）。

与 Word/Excel 同构：官方 PPT 的评分标准也是一串**指令**：

* ``rule_pnt == 0`` —— **选定**：选定幻灯片、选定对象（图框 / 占位符 / 图片 /
  表格）、选定对象中的文字块、选定动画、选定切换动作。结果落在
  ``eng.sel["cur"]``，供紧随其后的断言读取；
* ``rule_pnt > 0`` —— **断言**：对当前上下文检查，命中得分。

本模块**不导入 ruleengine**（避免循环导入），自己用同名装饰器把算子登记进
``SELECTORS`` / ``ASSERTS``；读值/换算直接复用 ``checker/ppt.py``，避免两套口径。

几个关键认知（都是本批踩出来的，改代码前请先读）：

1. **``Ppt-选定幻灯片`` 既是选定也是断言**：作为断言时表示"该页应当存在
   （刚插入的页）"，必须**严格按页数**判定（``PptCtx.slide`` 有"前移一页"的
   回退，是给删页用的），否则"没插入第 4 页"也会被判通过。
2. **断言要顺带把上下文挪过去**：官方把"选定幻灯片 4 / 选定对象 ['17',''] /
   选定动画"等写成断言，后续断言就挂在这份上下文上，所以断言命中后必须
   更新 ``cur``（本模块所有 ``_chk_slide/_chk_object`` 都会更新）。
3. **对象代码就是官方枚举**：数字即 ``MSO_SHAPE_TYPE``（13 图片 / 17 文本框 /
   19 表格 / 6 组合 / 3 图表），``501~516`` 是 ``500 + 占位符类型``。
   官方还会把"标题"一律写成 501（哪怕实际是 503 居中标题），
   所以**只要给了文字就按文字认对象**，代码只作参考。
4. **动画"动作代码"混用两套枚举**：既有 ``MsoAnimEffect``（1 出现 / 2 飞入 /
   22 擦除 / 23 缩放…），也有 ``PpEntryEffect``（3332 自底部飞入 / 3330 自顶部
   飞入…）。两套都映射到"效果族"再比较，否则 0407001（3332）与 0414001（2）
   同为"飞入"却只有一个能判对。
5. **切换动作代码就是 ``PpEntryEffect``**：1537 溶解 / 2305 随机线条(水平) /
   3853 向左推进 / 769,770 百叶窗 / 3073,3074 盒状(缩放)。OOXML 里
   ``p:push dir="l"`` 对应界面上的"推进-自右侧"（**dir 指内容移动方向**）。
6. **切换的适用范围**：官方在"应用到全部幻灯片"时，会在断言前先插一条
   ``pnt=0`` 的 ``Ppt-幻灯片切换动作`` 选定（题面写"所有幻灯片"）；没有这条
   就只判当前页。
"""
import re

from pptx.enum.shapes import MSO_SHAPE_TYPE

from . import ppt as P
from .common import CheckResult, ratio_ok, size_match

PNS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
ANS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

SELECTORS = {}
ASSERTS = {}


def selector(*names):
    def deco(fn):
        for n in names:
            SELECTORS[n] = fn
        return fn
    return deco


def assertion(*names):
    def deco(fn):
        for n in names:
            ASSERTS[n] = fn
        return fn
    return deco


# --------------------------------------------------------------------------
# 常量表
# --------------------------------------------------------------------------
# 官方对象代码：占位符 = 500 + PowerPoint 占位符类型号
PH_BASE = 500
TITLE_PH = {1, 3, 5}          # 标题 / 居中标题 / 竖排标题
TEXT_PH = {2, 6, 7}           # 正文 / 竖排正文 / 内容(对象)

# 动画：官方"动作代码" → 效果族。表里同时收 MsoAnimEffect 与 PpEntryEffect。
ANIM_FAMILY = {
    # MsoAnimEffect
    1: "appear", 2: "fly", 9: "dissolve", 10: "fade", 14: "randomBars",
    16: "split", 21: "wheel", 22: "wipe", 23: "zoom", 24: "random",
    26: "bounce",
    # PpEntryEffect（飞入/擦除/出现 的 2003 代号）
    3332: "fly", 3330: "fly", 3329: "fly", 3331: "fly",
    3335: "fly", 3336: "fly", 3333: "fly", 3334: "fly",
    3844: "appear", 3845: "circleOut", 3846: "diamond", 3851: "plus",
    3856: "wedge",
}
# 部分 PpEntryEffect 动作代码自带方向（3332=自底部飞入）
ANIM_FIXED_DIR = {
    3332: "bottom", 3330: "top", 3329: "left", 3331: "right",
    3335: "bottom", 3336: "bottom", 3333: "top", 3334: "top",
}

# 动画类型：presetClass → 官方编号（0 不限 1 进入 2 强调 3 退出 4 动作路径）
ANIM_CLASS = {"entr": 1, "emph": 2, "exit": 3, "path": 4}

# 官方"动画方向"编号（题面里出现的：1 自顶部 3 自底部）→ 规范方向
ANIM_DIR = {1: "top", 2: "left", 3: "bottom", 4: "right"}

# 动画方向：presetSubtype 用**位标志**（[MS-PPT] TimeEffectID，OOXML 沿用）
#   1=上 2=右 4=下 8=左，可位或：3=右上 6=右下 9=左上 12=左下
# ⚠️ 别再按"顺序枚举"猜：真机实测"自底部飞入/擦除"presetSubtype=4、
#   "自顶部擦除"=1，旧表把 4 当成 right/horzOut、1 当成 vert，做对了也判错。
_DIR_BITS = ((1, "top"), (2, "right"), (4, "bottom"), (8, "left"))
# 方向属于"上下左右"的效果族（有斜向组合，故按位拆）
_BIT_FAMILIES = {"fly", "wipe", "split", "cover", "uncover", "strips", "peek"}

# presetSubtype → 规范方向（位标志拆不出来时才查表；两套编号都收，命中即可）
_SUB_DIR = {
    "fly": {16: "bottom", 12: "top", 13: "bottom", 10: "left", 11: "right"},
    "blinds": {5: "vert", 10: "horz"},
    "randomBars": {5: "vert", 10: "horz"},
    "wheel": {1: "in", 2: "out"},
    "*": {12: "top", 13: "bottom", 10: "left", 11: "right",
          1: "vert", 2: "vertOut", 3: "horz", 4: "horzOut", 5: "horz",
          6: "vert", 7: "in", 8: "out", 23: "left", 24: "right",
          25: "down", 26: "up"},
}

# 官方切换动作代码（PpEntryEffect）→ (规范效果, 规范方向)
TRANS_CODE = {
    0: ("none", None),
    257: ("cut", None), 258: ("cut", "black"),
    513: ("random", None),
    769: ("blinds", "horz"), 770: ("blinds", "vert"),
    1025: ("checker", "horz"), 1026: ("checker", "vert"),
    1281: ("cover", "left"), 1282: ("cover", "up"),
    1283: ("cover", "right"), 1284: ("cover", "down"),
    1537: ("dissolve", None),
    1793: ("fade", None), 1794: ("fade", "black"),
    2049: ("uncover", "left"), 2050: ("uncover", "up"),
    2051: ("uncover", "right"), 2052: ("uncover", "down"),
    2305: ("randomBar", "horz"), 2306: ("randomBar", "vert"),
    2817: ("wipe", "left"), 2818: ("wipe", "up"),
    2819: ("wipe", "right"), 2820: ("wipe", "down"),
    3073: ("zoom", "out"), 3074: ("zoom", "in"),
    3329: ("fly", "left"), 3330: ("fly", "top"),
    3331: ("fly", "right"), 3332: ("fly", "bottom"),
    3345: ("zoom", "in"), 3347: ("zoom", "out"),
    3844: ("appear", None), 3845: ("circle", None), 3846: ("diamond", None),
    3847: ("comb", "horz"), 3848: ("comb", "vert"),
    3849: ("fade", "smoothly"), 3850: ("newsflash", None),
    3851: ("plus", None),
    3852: ("push", "down"), 3853: ("push", "left"),
    3854: ("push", "right"), 3855: ("push", "up"),
    3856: ("wedge", None),
    3857: ("wheel", "1"), 3858: ("wheel", "2"), 3859: ("wheel", "3"),
    3860: ("wheel", "4"), 3861: ("wheel", "8"),
    3884: ("doors", "vert"), 3885: ("doors", "horz"),
    3886: ("window", "vert"), 3887: ("window", "horz"),
    3888: ("warp", "in"), 3889: ("warp", "out"),
    3910: ("shred", "in"), 3911: ("shred", "out"),
    3912: ("shredRect", "in"), 3913: ("shredRect", "out"),
}

# OOXML 切换元素名 → 规范效果（读真实文件用）
_TAG_EFFECT = {
    "blinds": "blinds", "checker": "checker", "circle": "circle",
    "comb": "comb", "cover": "cover", "cut": "cut", "diamond": "diamond",
    "dissolve": "dissolve", "fade": "fade", "newsflash": "newsflash",
    "plus": "plus", "pull": "uncover", "push": "push",
    "random": "random", "randomBar": "randomBar", "split": "split",
    "strips": "strips", "wedge": "wedge", "wheel": "wheel",
    "wipe": "wipe", "zoom": "zoom", "prism": "prism", "warp": "warp",
    "doors": "doors", "window": "window", "shred": "shred",
    "flash": "flash", "flythrough": "fly", "reveal": "reveal",
    "pan": "pan", "ferris": "ferris", "gallery": "gallery",
    "conveyor": "conveyor", "ripple": "ripple", "honeycomb": "honeycomb",
    "glitter": "glitter", "vortex": "vortex", "switch": "switch",
    "flip": "flip", "cube": "cube", "orbit": "orbit", "rotate": "rotate",
    "box": "box",
}

_TAG_DIR = {"l": "left", "r": "right", "u": "up", "d": "down",
            "horz": "horz", "vert": "vert", "in": "in", "out": "out",
            "smoothly": "smoothly",
            "lu": "left", "ld": "left", "ru": "right", "rd": "right",
            "ldown": "left", "lup": "left", "rdown": "right", "rup": "right"}

# 切换元素**省略 dir 属性**时 = 该效果的默认方向（OOXML 的 @default）。
# ⚠️ PowerPoint 2010 在"方向恰为默认值"时就不写 dir，只读 @dir 会把
#   做对的（随机线条=水平 / 推进=自右侧）判成 0 分。
_TAG_DEFAULT_DIR = {
    "randomBar": "horz", "comb": "horz", "blinds": "horz", "split": "horz",
    "push": "left", "wipe": "left", "cover": "left", "uncover": "left",
    "pull": "left", "strips": "left",
}

# 版式代码（官方 1~12）→ 中文版式名。现代模板的版式名与 2003 不同，
# 只把能确定的写上；判不准时用"有无内容占位符"兜底（无 = 12 空白）。
LAYOUT_BY_NAME = {
    "标题幻灯片": 1, "title slide": 1,
    "标题和内容": 2, "项目清单": 2, "节标题": 2,
    "两栏内容": 3, "两栏文本": 3, "比较": 3,
    "表格": 4, "文本与图表": 5, "内容": 5,
    "仅标题": 6,
    "组织结构图": 7, "图表": 8,
    "文本与剪贴画": 9, "图片与标题": 9,
    "垂直排列标题与文本": 10, "标题和竖排文字": 10,
    "垂直排列文本": 11, "垂直排列标题且文本在图表之上": 6,
    "空白": 12, "blank": 12,
}

_PUNCT = re.compile(r"[\s，。、；：！？“”‘’（）《》【】,.!?;:\"'()<>\[\]]+")


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _local(tag):
    return tag.split("}")[-1]


def _ctx(eng):
    d = eng.doc()
    if d is None:
        raise RuntimeError(getattr(eng, "_doc_error", "") or "无法打开演示文稿")
    return d


def _cur(eng):
    c = eng.sel.get("cur")
    if c is None:
        c = {}
        eng.sel["cur"] = c
    return c


def _int(v, default=None):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


def _is_int(v):
    return _int(v) is not None


def _truthy(v):
    return str(v).strip().upper() in ("YES", "Y", "TRUE", "1", "是")


def _text_hit(text, value):
    """文字匹配：直接包含，或按省略号切片后每片都命中（题面写法不统一）。"""
    if not value:
        return True
    text = text or ""
    if value in text:
        return True
    parts = [re.sub(_PUNCT, "", p) for p in re.split(r"[…]{1,}|\.{2,}", value)]
    parts = [p for p in parts if p]
    if not parts:
        return False
    tc = re.sub(_PUNCT, "", text)
    return all(p in tc for p in parts)


def _bgr_hex(v):
    """官方对象/背景/文字颜色参数是 **BGR 整数**（255=红 32768=绿 16711680=蓝）。"""
    n = _int(v)
    if n is None or n < 0:
        return None
    b, g, r = (n >> 16) & 255, (n >> 8) & 255, n & 255
    return "%02X%02X%02X" % (r, g, b)


def pick_color_arg(parts):
    """从参数串里挑出"颜色值"那一项。

    官方把"序号 / 类型 / RGB"塞在同一串里（如 ``['1','12611584','','']``），
    空位靠 ``split_para`` 补成空串；颜色值一定是那个 >2 的数
    （0=黑 1/2 是序号或类型，不会是真颜色）。
    """
    for p in parts:
        n = _int(p)
        if n is not None and n > 2:
            return p
    if len(parts) > 1:
        return parts[1]
    return parts[0] if parts else ""


def _family(hex6):
    """色族粗分（只用于"颜色明显不对"的兜底判断）。"""
    if not hex6 or len(hex6) != 6:
        return None
    r, g, b = int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16)
    if r > 200 and g > 200 and b > 200:
        return "white"
    if r < 70 and g < 70 and b < 70:
        return "black"
    if r > 130 and g < 110 and b < 110:
        return "red"
    if g > 90 and r < 130 and b < 130 and g >= r and g >= b:
        return "green"
    if b > 130 and r < 120 and g < 140:
        return "blue"
    if r > 190 and g > 150 and b < 130:
        return "yellow"
    if r > 120 and b > 120 and g < 110:
        return "purple"
    if g > 140 and b > 140 and r < 130:
        return "cyan"
    if r > 190 and g > 100 and b < 110:
        return "orange"
    return None


def _same_color(actual_hex, expect_hex):
    """颜色比较：先比精确值，再退回色族（同一色号不同深浅也算过）。"""
    if not actual_hex or not expect_hex:
        return False
    a, e = actual_hex.upper().lstrip("#"), expect_hex.upper().lstrip("#")
    if len(a) == 8:
        a = a[2:]
    if a == e:
        return True
    fa, fe = _family(a), _family(e)
    return bool(fa and fa == fe)


def _all_shapes(slide):
    """递归遍历形状（含组合内部）。"""
    if slide is None:
        return []
    return list(P._iter_text_shapes(slide.shapes))


def _slide(eng, num=None):
    ctx = _ctx(eng)
    n = num if num is not None else _cur(eng).get("slide") or 1
    return ctx.slide(n)


def _shapes(eng):
    return _cur(eng).get("shapes") or []


def _move_slide(eng, n):
    c = _cur(eng)
    if c.get("slide") != n:
        for k in ("shapes", "obj_code", "obj_text", "para", "block_text"):
            c.pop(k, None)
    c["slide"] = n


# --------------------------------------------------------------------------
# 对象识别
# --------------------------------------------------------------------------
def _ph_type(sh):
    try:
        if not sh.is_placeholder:
            return None
        t = sh.placeholder_format.type
        return int(t) if t is not None else None
    except Exception:
        return None


def _shape_code(sh):
    """形状对应的官方对象代码（单值）。"""
    ph = _ph_type(sh)
    if ph is not None:
        return PH_BASE + ph
    try:
        if getattr(sh, "has_table", False):
            return 19
    except Exception:
        pass
    try:
        return int(sh.shape_type)
    except Exception:
        return None


def _is_picture(sh):
    try:
        if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            return True
    except Exception:
        pass
    try:
        return sh.image is not None
    except Exception:
        return False


def _code_ok(sh, code):
    """只看**对象代码**是否匹配（不管文字）。"""
    if not code:
        return True
    got = _shape_code(sh)
    if got is None:
        return False
    if code >= PH_BASE:                      # 占位符
        want = code - PH_BASE
        if got - PH_BASE == want:
            return True
        # 官方常把"标题"统写成 501
        return want == 1 and (got - PH_BASE) in TITLE_PH
    if code == 19:                           # 表格
        return got == 19
    if code in (11, 13, 7):                  # 图片 / 剪贴画
        return _is_picture(sh)
    if code == 3:                            # 图表
        return got == 3
    if code == 6:                            # 组合
        return got == 6
    if code == 17:                           # 文本框
        return got == 17 or (got >= PH_BASE and (got - PH_BASE) in TEXT_PH)
    if code >= 100:                          # 图形 / 媒体等：放宽
        return got >= 100
    return got == code


def _obj_matches(sh, code, txt):
    """对象是否符合"官方代码 + 文字"。给了文字就按文字认（见模块注释 3）。

    ⚠️ 只做**单形状**的宽松判定，"文字误命中"由 :func:`_pick_objects` 剔除。
    """
    text = P._shape_text(sh)
    if txt:
        return _text_hit(text, txt)
    return _code_ok(sh, code)


def _pick_objects(slide, code, txt):
    """在一页里挑出符合"对象代码 + 文字"的形状。

    两阶段，顺序很关键：
    ① 先按**文字**命中——官方代码常不可靠（把标题一律写成 501），只信代码会漏；
    ② 再用**代码**把文字的误命中剔掉——副标题文字可能整段包含标题文字
       （0423001："…以下是PPT培训教程的相关内容"），只按文字认会把副标题
       也算成标题，于是字体/字号/颜色变成"整页一起判"（2/6 个文字符合）。
    代码在文字命中集里挑不出、但全页有符合的，就退回全页里符合代码的。
    """
    shapes = _all_shapes(slide)
    if not txt:
        return [sh for sh in shapes if _code_ok(sh, code)] if code else shapes
    hit = [sh for sh in shapes if _text_hit(P._shape_text(sh), txt)]
    if not code:
        return hit
    by_code = [sh for sh in hit if _code_ok(sh, code)]
    if by_code:
        return by_code
    return [sh for sh in shapes if _code_ok(sh, code)] or hit


def _shape_desc(sh):
    try:
        code = _shape_code(sh)
    except Exception:
        code = "?"
    return "%s·%r" % (code, (P._shape_text(sh) or "")[:12])


def _obj_title(code, txt):
    if txt:
        return "含“%s”的对象" % txt[:16]
    return "对象代码 %s" % code


# --------------------------------------------------------------------------
# 动画 / 切换 读取
# --------------------------------------------------------------------------
def _anim_dir_from(subtype, filters, family):
    cands = set()
    for f in filters:
        s = (f or "").lower()
        m = re.search(r"from\s*(top|bottom|left|right)", s)
        if m:
            cands.add(m.group(1))
        else:
            for k in ("bottom", "top", "left", "right"):
                if k in s:
                    cands.add(k)
    st = _int(subtype)
    if st is None:
        return cands
    # 位标志优先（上下左右类效果，含斜向组合）
    if family in _BIT_FAMILIES or not _SUB_DIR.get(family):
        bits = {name for bit, name in _DIR_BITS if st & bit}
        if bits:
            return cands | bits
    table = _SUB_DIR.get(family) or _SUB_DIR["*"]
    if st in table:
        cands.add(table[st])
    elif st in _SUB_DIR["*"]:
        cands.add(_SUB_DIR["*"][st])
    return cands


def _anims(slide):
    """该页所有预设动画：``{preset, class, subtype, dirs, spids}``。"""
    out = []
    if slide is None:
        return out
    for ctn in slide._element.iter(PNS + "cTn"):
        pid = ctn.get("presetID")
        if pid is None:
            continue
        family = ANIM_FAMILY.get(_int(pid, -1))
        spids, filters = set(), []
        for d in ctn.iter():
            tg = _local(d.tag)
            if tg == "spTgt" and d.get("spid"):
                spids.add(str(d.get("spid")))
            elif tg == "animEffect" and d.get("filter"):
                filters.append(d.get("filter"))
        out.append({
            "preset": _int(pid, 0),
            "class": (ctn.get("presetClass") or "").lower(),
            "subtype": ctn.get("presetSubtype"),
            "family": family,
            "dirs": _anim_dir_from(ctn.get("presetSubtype"), filters, family),
            "spids": spids,
        })
    return out


def _anims_on_cur(eng):
    sl = _slide(eng)
    anims = _anims(sl)
    ids = {str(sh.shape_id) for sh in _shapes(eng)}
    if ids:
        hit = [a for a in anims if a["spids"] & ids]
        if hit:
            return hit, sl
    return anims, sl


def _effect_ok(want, got):
    if not want:
        return True
    if want == got:
        return True
    fw, fg = ANIM_FAMILY.get(want), ANIM_FAMILY.get(got)
    return bool(fw and fg and fw == fg)


def _transition_of(slide):
    """读该页切换：返回 (规范效果, 规范方向, 元素名)。"""
    el = P._transition_el(slide)
    if el is None:
        return None, None, None
    for ch in el:
        tag = _local(ch.tag)
        if tag in ("sndAc", "extLst", "cTn"):
            continue
        eff = _TAG_EFFECT.get(tag, tag)
        raw = (ch.get("dir") or "").lower()
        d = _TAG_DIR.get(raw, raw or None) or _TAG_DEFAULT_DIR.get(tag)
        return eff, d, tag
    return None, None, None


def _code_effect(code):
    if code in TRANS_CODE:
        return TRANS_CODE[code]
    eid, var = divmod(code, 256)
    fam = {3: "blinds", 5: "cover", 6: "dissolve", 7: "fade", 8: "uncover",
           9: "randomBar", 10: "checker", 11: "strips", 12: "zoom",
           13: "wipe", 14: "split", 15: "push"}.get(eid)
    if not fam:
        return None, None
    dirs = {1: "horz", 2: "vert", 3: "right", 4: "left",
            5: "left", 6: "up", 7: "right", 8: "down"}
    if fam == "push":
        dirs = {12: "down", 13: "left", 14: "right", 15: "up"}
    if fam == "zoom":
        dirs = {1: "out", 2: "in"}
    return fam, dirs.get(var)


# --------------------------------------------------------------------------
# 版式 / 背景 / 超链接
# --------------------------------------------------------------------------
def _layout_code(slide):
    lay = getattr(slide, "slide_layout", None)
    if lay is None:
        return None
    nm = (getattr(lay, "name", "") or "").strip()
    if nm in LAYOUT_BY_NAME:
        return LAYOUT_BY_NAME[nm]
    types = set()
    try:
        for ph in lay.placeholders:
            try:
                types.add(int(ph.placeholder_format.type))
            except Exception:
                continue
    except Exception:
        return None
    content = types & {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12}
    if not content:
        return 12                       # 没有内容占位符 = 空白
    if {3, 4} <= content:
        return 1
    if content == {1}:
        return 6                        # 仅标题
    return None


def _bg_colors(slide):
    """该页背景里出现的所有颜色（solidFill / 渐变停止点）。"""
    out = []
    cSld = slide._element.find(PNS + "cSld")
    if cSld is None:
        return out
    bg = cSld.find(PNS + "bg")
    if bg is None:
        return out
    for c in bg.iter(ANS + "srgbClr"):
        v = (c.get("val") or "").upper()
        if v:
            out.append(v)
    return out


def _bg_has_gradient(slide):
    cSld = slide._element.find(PNS + "cSld")
    if cSld is None:
        return False
    bg = cSld.find(PNS + "bg")
    if bg is None:
        return False
    return any(True for _ in bg.iter(ANS + "gradFill"))


def _rid_slide_no(slide, rid):
    rels = slide.part.rels
    rel = rels[rid] if rid in rels else None
    if rel is None:
        return None
    part = getattr(rel, "target_part", None)
    cand = str(part.partname) if part is not None else \
        str(getattr(rel, "target_ref", "") or "")
    m = re.search(r"slide(\d+)\.xml", cand)
    return int(m.group(1)) if m else None


def _jump_target_slide(eng, action, cur_idx):
    """把 Office 内部跳转动作解析成目标页码。

    PowerPoint / WPS 的"链接到本文档中的位置"会写成
    ``ppaction://hlinkshowjump?jump=firstslide`` 或 ``hlinksldjump?jump=...``，
    ``jump=`` 取值为 firstslide / lastslide / nextslide / prevslide / 数字 N。
    之前算子只匹配 ``hlinksldjump`` 前缀，对 ``hlinkshowjump?jump=...``（Office 2010
    常见写法，尤其"放映/悬停时"跳转）完全读不到，于是把做对的也判 0 分。
    这里直接按 ``jump=`` 解出确切页码，能与 rule 的 want 精确比对。
    """
    if not action:
        return None
    a = (action or "").lower()
    if "hlinksldjump" not in a and "hlinkshowjump" not in a:
        return None
    m = re.search(r"jump=([a-z]+|\d+)", a)
    key = (m.group(1) if m else "") or ""
    ctx = _ctx(eng)
    total = len(list(ctx.prs.slides))
    if key in ("firstslide", "first"):
        return 1
    if key in ("lastslide", "last"):
        return total
    if key == "nextslide":
        return cur_idx + 1 if cur_idx else None
    if key == "prevslide":
        return cur_idx - 1 if cur_idx and cur_idx > 1 else None
    if key.isdigit():
        return int(key)
    return None


# "本文档中的位置"跳转：确实设了，但页号读不出来（见 :func:`_hyperlink_target`）
JUMP_UNKNOWN = -1


def _hyperlink_target(eng, sh):
    """当前对象的单击/悬停超链接指向第几页（没有返回 None）。

    Office 的"链接到本文档中的位置"有三种真实写法，都必须覆盖：
      ① 形状级 ``click_action``（python-pptx 能直接读出 target_slide）；
      ② ``<a:hlinkClick r:id="rIdN">`` → r:id 解析到 slideN.xml（单击跳转标准写法）；
      ③ ``<a:hlinkClick action="ppaction://hlinkshowjump?jump=firstslide"/>``
         等"放映/悬停跳转"写法（Office 2010 常见，且常把 r:id 写成空串）。
    之前算子只认 ① 和 ②，且 ③ 只匹配 ``hlinksldjump`` 前缀；对 ③ 的
    ``hlinkshowjump?jump=...`` 完全漏判，导致学生做对了却显示 0 分。
    """
    ctx = _ctx(eng)
    prs = ctx.prs
    # ① 形状级 click_action
    try:
        ca = sh.click_action
        ts = getattr(ca, "target_slide", None)
        if ts is not None:
            for i, s in enumerate(prs.slides, 1):
                if s is ts:
                    return i
    except Exception:
        pass
    sl = _slide(eng)
    if sl is None:
        return None
    cur_idx = _cur(eng).get("slide") or 1
    for hl in sh._element.iter(ANS + "hlinkClick"):
        rid = hl.get(RNS + "id")
        if rid:                       # ② r:id → 具体页
            n = _rid_slide_no(sl, rid)
            if n:
                return n
        action = hl.get("action") or ""
        if action:                    # ③ 内部跳转动作，解出确切页码
            n = _jump_target_slide(eng, action, cur_idx)
            if n is not None:
                return n
            if "hlinksldjump" in action.lower() or "hlinkshowjump" in action.lower():
                return JUMP_UNKNOWN   # 认出是内部跳转但页号读不出来，从宽
    return None


# --------------------------------------------------------------------------
# 文字块 / 字体
# --------------------------------------------------------------------------
def _block_params(parts):
    """返回 (段落序号, 文字块)。官方两种打包都兼容：['文字',''] / [0,'文字']。"""
    a = parts[0] if parts else ""
    b = parts[1] if len(parts) > 1 else ""
    if _is_int(a):
        return _int(a, 0), b
    return 0, (a or b)


def _runs_of(sh, para=None):
    runs = []
    try:
        if sh.has_text_frame:
            paras = list(sh.text_frame.paragraphs)
            if para:
                paras = [p for i, p in enumerate(paras, 1) if i == para]
            for p in paras:
                runs.extend([r for r in p.runs if r.text.strip()])
    except Exception:
        pass
    if not runs:
        try:
            if getattr(sh, "has_table", False):
                for row in sh.table.rows:
                    for cell in row.cells:
                        for p in cell.text_frame.paragraphs:
                            runs.extend([r for r in p.runs if r.text.strip()])
        except Exception:
            pass
    return runs


def _run_color_hex(run):
    try:
        rPr = run._r.find(ANS + "rPr")
    except Exception:
        rPr = None
    if rPr is not None:
        sf = rPr.find(ANS + "solidFill")
        if sf is not None:
            c = sf.find(ANS + "srgbClr")
            if c is not None and c.get("val"):
                return c.get("val").upper()
    try:
        rgb = run.font.color.rgb
        if rgb is not None:
            return str(rgb).upper()
    except Exception:
        pass
    return None


def _run_size_pt(run):
    """run 的字号（磅）。run 级没写就回落到 `a:defRPr@sz`。

    为什么需要回落：占位符/文本框的"默认字体"常写在 `p:txBody/a:lstStyle/*/a:defRPr`
    或 `a:defRPr` 上；只读 run 级会把"设了字号"读成 None —— 而
    ``size_match(None, 48)`` 会返回 True 变成**恒真**，等于这一分白送。
    """
    try:
        if run.font.size is not None:
            return run.font.size.pt
    except Exception:
        pass
    node = run._r.getparent()
    for _ in range(2):
        if node is None:
            break
        for el in node.iter(ANS + "defRPr"):
            v = el.get("sz")
            if v:
                try:
                    return int(v) / 100.0
                except (TypeError, ValueError):
                    pass
        node = node.getparent()
    return None


def _run_flag(run, attr):
    """run 的 b / i 开关：run 级没写就回落到 `a:defRPr@b|@i`（同 :func:`_run_size_pt`）。"""
    try:
        v = getattr(run.font, attr)
    except Exception:
        v = None
    if v is not None:
        return bool(v)
    key = "b" if attr == "bold" else "i"
    node = run._r.getparent()
    for _ in range(2):
        if node is None:
            break
        for el in node.iter(ANS + "defRPr"):
            raw = el.get(key)
            if raw is not None:
                return str(raw).strip().lower() in ("1", "true")
        node = node.getparent()
    return None


def _prop_check(eng, rule, kind, want):
    """对当前对象（或选定文字块）的文字 run 做属性检查。"""
    label = eng.base(rule)
    shs = _shapes(eng)
    if not shs:
        sl = _slide(eng)
        shs = _all_shapes(sl)
    para = _cur(eng).get("para") or 0
    hit, total, sample = 0, 0, ""
    for sh in shs:
        for r in _runs_of(sh, para):
            total += 1
            ok = True
            if kind == "name":
                names = P._font_names(r)
                ok = any(want in (n or "") for n in names)
                if not sample:
                    sample = "/".join(names) or "无"
            elif kind == "size":
                sz = _run_size_pt(r)
                ok = sz is not None and size_match(sz, float(want), 1.0)
                if not sample:
                    sample = "%s 磅" % sz
            elif kind == "bold":
                got = _run_flag(r, "bold")
                ok = bool(got) == _truthy(want)
                if not sample:
                    sample = "加粗" if got else "未加粗"
            elif kind == "italic":
                got = _run_flag(r, "italic")
                ok = bool(got) == _truthy(want)
                if not sample:
                    sample = "倾斜" if got else "未倾斜"
            elif kind == "color":
                exp = _bgr_hex(want)
                got = _run_color_hex(r)
                ok = _same_color(got, exp)
                if not sample:
                    sample = got or "无"
            hit += 1 if ok else 0
    if not total:
        return CheckResult(False, label, str(want), "未找到可检查的文字")
    return CheckResult(ratio_ok(hit, total, 0.8), label, str(want),
                       "%d/%d 个文字符合；实测 %s" % (hit, total, sample or "无"))


# ==========================================================================
# 选定
# ==========================================================================
@selector("Ppt-选定幻灯片")
def _sel_slide(eng, rule, parts):
    n = _int(parts[0] if parts else 1, 1)
    # 用 PptCtx.slide：题里若含"删除第一张"，被删页之后的序号会前移一位
    if _ctx(eng).slide(n) is None:
        return False
    _move_slide(eng, n)
    return True


@selector("Ppt-选定对象")
def _sel_object(eng, rule, parts):
    code = _int(parts[0] if parts else 0, 0)
    txt = parts[1] if len(parts) > 1 else ""
    sl = _slide(eng)
    objs = _pick_objects(sl, code, txt)
    c = _cur(eng)
    c["shapes"] = objs
    c["obj_code"] = code
    c["obj_text"] = txt
    return bool(objs)


@selector("Ppt-对象中选定文字块")
def _sel_block(eng, rule, parts):
    para, txt = _block_params(parts)
    c = _cur(eng)
    c["para"] = para
    c["block_text"] = txt
    return True


@selector("Ppt-幻灯片切换动作")
def _sel_transition(eng, rule, parts):
    """选定切换动作。官方"应用到全部幻灯片"时会先来这一条选定 →
    断言按"全部页"判（见模块注释 6）。"""
    c = _cur(eng)
    c["trans_prop"] = parts[0] if parts else ""
    c["trans_val"] = parts[1] if len(parts) > 1 else ""
    c["trans_all"] = True
    return True


@selector("Ppt-幻灯片版式")
def _sel_layout(eng, rule, parts):
    c = _cur(eng)
    c["layout_code"] = _int(parts[0] if parts else 0, 0)
    return True


@selector("Ppt2003-自定义动画-选定动画")
def _sel_anim(eng, rule, parts):
    """选定动画上下文（断言自带序号/类型/代码，这里只切上下文）。"""
    c = _cur(eng)
    c["anim_sel"] = list(parts)
    return True


# ==========================================================================
# 断言
# ==========================================================================
@assertion("Ppt-选定幻灯片")
def _chk_slide(eng, rule, parts):
    """该页应当存在——官方用它判"新插入的幻灯片"。

    必须**严格按页数**判：PptCtx.slide() 会在页码越界时回退到前一页
    （那是给"删过页"的场景用的），套在这里会把"没插入第 4 页"判成通过。
    """
    n = _int(parts[0] if parts else 1, 1)
    total = len(list(_ctx(eng).prs.slides))
    ok = 1 <= n <= total
    if ok:
        _move_slide(eng, n)
    return CheckResult(ok, "Ppt-选定幻灯片", "第 %d 页存在" % n,
                       "共 %d 页" % total)


@assertion("Ppt-选定对象")
def _chk_object(eng, rule, parts):
    """当前页是否有该对象（插入图片 / 插入文本框 / 插入表格 / 插入新页的版式检查）。"""
    code = _int(parts[0] if parts else 0, 0)
    txt = parts[1] if len(parts) > 1 else ""
    sl = _slide(eng)
    if sl is None:
        return CheckResult(False, "Ppt-选定对象", _obj_title(code, txt), "无该幻灯片")
    objs = _pick_objects(sl, code, txt)
    c = _cur(eng)
    c["shapes"] = objs
    c["obj_code"] = code
    c["obj_text"] = txt
    got = "、".join(_shape_desc(sh) for sh in objs[:2]) or "该页没有"
    return CheckResult(bool(objs), "Ppt-选定对象", _obj_title(code, txt), got)


@assertion("Ppt-对象中选定文字块")
def _chk_block(eng, rule, parts):
    """当前对象的文字块：给了文字就要求文字出现，否则只要求对象有文字。"""
    _para, want = _block_params(parts)
    shs = _shapes(eng)
    if not shs:
        _chk_object(eng, rule, [str(_cur(eng).get("obj_code") or 0),
                                _cur(eng).get("obj_text") or ""])
        shs = _shapes(eng)
    texts = [(P._shape_text(sh) or "") for sh in shs]
    if not texts:
        return CheckResult(False, "Ppt-对象中选定文字块", want, "该页没有文字对象")
    if want:
        ok = any(_text_hit(t, want) for t in texts)
        got = "；".join(t.strip()[:20] for t in texts[:2])
    else:
        ok = any(t.strip() for t in texts)
        got = "；".join(t.strip()[:20] for t in texts[:2]) or "空"
    return CheckResult(ok, "Ppt-对象中选定文字块", want or "非空文字", got)


@assertion("Ppt2003-自定义动画-选定动画")
def _chk_anim(eng, rule, parts):
    """``动画序号 // 动画类型 1-4 // 动作代码``。"""
    cls_want = _int(parts[1] if len(parts) > 1 else 0, 0)
    code_want = _int(parts[2] if len(parts) > 2 else 0, 0)
    anims, sl = _anims_on_cur(eng)
    if sl is None:
        return CheckResult(False, "Ppt2003-自定义动画-选定动画", str(code_want), "无该幻灯片")
    if not anims:
        return CheckResult(False, "Ppt2003-自定义动画-选定动画", str(code_want),
                           "该页没有动画")
    for a in anims:
        if cls_want and ANIM_CLASS.get(a["class"]) != cls_want:
            continue
        if not _effect_ok(code_want, a["preset"]):
            continue
        return CheckResult(True, "Ppt2003-自定义动画-选定动画", str(code_want),
                           "动画 presetID=%s（%s/%s）"
                           % (a["preset"], a["class"] or "-", a["family"] or "-"))
    got = "、".join("%s(%s)" % (a["preset"], a["class"] or "-") for a in anims[:3])
    return CheckResult(False, "Ppt2003-自定义动画-选定动画", str(code_want), "实际：" + got)


@assertion("Ppt2003-自定义动画-动画参数（属性类型//属性值）")
def _chk_anim_param(eng, rule, parts):
    """``属性类型 // 属性值``。0=动作代码 1=动作方向（本库只用到这两种）。"""
    kind = _int(parts[0] if parts else 0, 0)
    val = parts[1] if len(parts) > 1 else ""
    name = "Ppt2003-自定义动画-动画参数（属性类型//属性值）"
    anims, sl = _anims_on_cur(eng)
    if sl is None:
        return CheckResult(False, name, val, "无该幻灯片")
    if not anims:
        return CheckResult(False, name, val, "该页没有动画")
    if kind == 0:                                  # 动作代码
        want = _int(val, 0)
        for a in anims:
            if _effect_ok(want, a["preset"]):
                return CheckResult(True, name, val,
                                   "实际 presetID=%s（%s）" % (a["preset"], a["family"]))
        return CheckResult(False, name, val,
                           "实际：" + "、".join(str(a["preset"]) for a in anims[:3]))
    if kind == 1:                                  # 动作方向
        want = ANIM_DIR.get(_int(val, 0))
        withdir = [a for a in anims if a["dirs"]]
        if not withdir:
            # 文件里读不到方向标注（真机写入形态可能不认识）→ 不作否决，
            # 宁可放过也不误杀；定向回归里方向是明确写着的，仍能判出改坏。
            return CheckResult(True, name, str(want), "（读不到方向标注，按存在判定）")
        for a in withdir:
            if (want in a["dirs"]
                    or (want == "top" and "up" in a["dirs"])
                    or (want == "bottom" and "down" in a["dirs"])):
                return CheckResult(True, name, str(want),
                                   "实际方向 " + "/".join(sorted(a["dirs"])))
        got = ";".join("/".join(sorted(a["dirs"])) for a in withdir[:3])
        return CheckResult(False, name, str(want), "实际方向 " + got)
    return CheckResult(True, name, val, "（属性类型 %s 未做细分，按存在判定）" % kind)


@assertion("Ppt-幻灯片切换动作")
def _assert_transition(eng, rule, parts):
    """``项目索引 // 项目值``：1=动作（本库只用到动作）。"""
    prop = _int(parts[0] if parts else 1, 1)
    val = parts[1] if len(parts) > 1 else ""
    name = "Ppt-幻灯片切换动作"
    ctx = _ctx(eng)
    slides = list(ctx.prs.slides)
    if not slides:
        return CheckResult(False, name, val, "演示文稿没有幻灯片")
    if prop != 1:
        return CheckResult(True, name, "%s//%s" % (prop, val),
                           "（项目 %s 未做细分，按存在判定）" % prop)
    code = _int(val, -1)
    want_eff, want_dir = _code_effect(code) if code >= 0 else (None, None)
    if want_eff is None:
        eff0 = _transition_of(slides[0])[0]
        return CheckResult(eff0 is not None, name, str(val),
                           "（切换代码 %s 未收录，按有切换判定）" % val if eff0
                           else "未设置切换")
    all_scope = bool(_cur(eng).get("trans_all"))
    targets = slides if all_scope else [_slide(eng)]
    targets = [s for s in targets if s is not None]
    if not targets:
        return CheckResult(False, name, val, "无该幻灯片")
    hit, sample = 0, ""
    for sl in targets:
        eff, d, tag = _transition_of(sl)
        ok = eff == want_eff and (want_dir is None or d == want_dir)
        hit += 1 if ok else 0
        if not sample:
            sample = "%s/%s" % (tag or "无", d or "-")
    return CheckResult(hit == len(targets), name,
                       "%s/%s%s" % (want_eff, want_dir or "-",
                                    "（全部 %d 页）" % len(targets) if all_scope else ""),
                       "%d/%d 页符合，实测 %s" % (hit, len(targets), sample))


@assertion("Ppt-对象单击动作-超链接")
def _assert_hyperlink(eng, rule, parts):
    want = _int(parts[0] if parts else 0, None) if parts else None
    shs = _shapes(eng)
    if not shs:
        return CheckResult(False, "Ppt-对象单击动作-超链接", str(want), "未选定对象")
    got = None
    for sh in shs:
        got = _hyperlink_target(eng, sh)
        if got is not None:
            break
    ok = got is not None and (want is None or got == want or got == JUMP_UNKNOWN)
    if got == JUMP_UNKNOWN:
        actual = "已设“本文档中的位置”跳转（页号未能解析）"
    elif got:
        actual = "实际指向第 %s 页" % got
    else:
        actual = "未设置超链接"
    return CheckResult(ok, "Ppt-对象单击动作-超链接", "第 %s 页" % want, actual)


@assertion("Ppt-幻灯片版式")
def _assert_layout(eng, rule, parts):
    want = _int(parts[0] if parts else 0, 0)
    sl = _slide(eng)
    if sl is None:
        return CheckResult(False, "Ppt-幻灯片版式", str(want), "无该幻灯片")
    got = _layout_code(sl)
    return CheckResult(got == want, "Ppt-幻灯片版式", "版式代码 %s" % want,
                       "实际 %s（%s）" % (got, getattr(sl.slide_layout, "name", "?")))


@assertion("Ppt-幻灯片背景颜色-预设")
def _assert_bg_preset(eng, rule, parts):
    """预设渐变背景（官方给的是"预设颜色在列表框中的序号"）。

    ⚠️ PowerPoint 只把预设**展开成渐变停止点**，不保存预设序号，所以这里
    只能判"背景确实是渐变填充"（有多少个停止点不追究）。属于**已知从宽**，
    真机校准后若要收紧，需要内置"预设序号 → 停止点颜色表"。
    """
    want = parts[0] if parts else ""
    sl = _slide(eng)
    if sl is None:
        return CheckResult(False, "Ppt-幻灯片背景颜色-预设", want, "无该幻灯片")
    ok = _bg_has_gradient(sl)
    return CheckResult(ok, "Ppt-幻灯片背景颜色-预设", "预设 %s" % want,
                       "检测到渐变背景" if ok else "该页背景不是渐变填充")


@assertion("Ppt-幻灯片背景颜色")
def _assert_bg_color(eng, rule, parts):
    """``颜色序号 // 颜色RGB``（RGB 是 BGR 整数）。"""
    raw = pick_color_arg(parts)
    exp = _bgr_hex(raw)
    sl = _slide(eng)
    if sl is None:
        return CheckResult(False, "Ppt-幻灯片背景颜色", str(exp), "无该幻灯片")
    colors = _bg_colors(sl)
    ok = any(_same_color(c, exp) for c in colors) if colors else False
    return CheckResult(ok, "Ppt-幻灯片背景颜色", exp or str(raw),
                       "实测 " + ("、".join(colors[:3]) if colors else "未设置背景色"))


@assertion("Ppt-对象文字块字体名称")
def _prop_name(eng, rule, parts):
    return _prop_check(eng, rule, "name", parts[0] if parts else "")


@assertion("Ppt-对象文字块字号")
def _prop_size(eng, rule, parts):
    want = _int(parts[0] if parts else 0, 0)
    return _prop_check(eng, rule, "size", want)


@assertion("Ppt-对象文字块BOLD否")
def _prop_bold(eng, rule, parts):
    return _prop_check(eng, rule, "bold", parts[0] if parts else "NO")


@assertion("Ppt-对象文字块ITALIC否")
def _prop_italic(eng, rule, parts):
    return _prop_check(eng, rule, "italic", parts[0] if parts else "NO")


@assertion("Ppt-对象文字块颜色")
def _prop_color(eng, rule, parts):
    return _prop_check(eng, rule, "color", parts[0] if parts else "")
