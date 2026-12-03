# -*- coding: utf-8 -*-
"""Word 判分算子：由官方 ``rule`` 表的属性驱动（7.0 第三批）。

官方 Word 的评分标准是**一串指令**：

* ``rule_pnt == 0`` —— **选定**：段落（按序号 / 按关键字）、整段文字块、
  段落中指定文本块、表格单元格（按行列 / 按文字 / 存在否）、边框线、图框对象、
  全文搜索。选定结果落在 ``eng.sel["cur"]`` 里，供紧随其后的断言读取；
* ``rule_pnt > 0`` —— **断言**：对当前选定做检查，命中得分。

因为"选定→断言"是跨调用的，本模块**先实现上下文选择器层**，断言再从
``eng.sel["cur"]`` 取目标；没有任何选定时一律退回"整篇文档"，与旧版一致。

本模块**不导入 ruleengine**（避免循环导入）：自己用同名装饰器把算子登记进
``SELECTORS`` / ``ASSERTS``，由 ``ruleengine`` 在导入时合并。
几何/字体/段落换算直接复用 ``checker/word.py`` 的既有实现，避免两套口径。
"""
import re

from docx.oxml.ns import qn

from . import word as W
from .common import (CheckResult, EMU_PER_CM, TWIPS_PER_CM, TWIPS_PER_PT,
                     ratio_ok, size_match)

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
# 官方"WORD 颜色代码对照表"用的 1~16 索引色（1 起算）。
# 注意这与 Excel 的 VBA ColorIndex、ECMA-376 索引色**都不是同一张表**，
# 不能互相套用；本表按官方 prop_para 给出的示例校准（2=蓝 6=红 7=黄 8=白
# 10=青绿 11=绿 15/16=灰）。
# 官方"WORD 颜色代码对照表"。**10 = 蓝色**（不是 MSDN 的 wdTeal 青色）：
# 全库 5 条 rule 用 code=10，题面无一例外写"颜色设置为蓝色"
# （0301007 / 030111020 / 030111025 / 0303004 / 030311012）。
# 旧表把 10 当青色 → 学生按题面设成蓝色反而判 0 分。
WD_INDEX = {
    1: "000000", 2: "0000FF", 3: "00FFFF", 4: "00FF00",
    5: "FF00FF", 6: "FF0000", 7: "FFFF00", 8: "FFFFFF",
    9: "000080", 10: "0000FF", 11: "008000", 12: "800080",
    13: "800000", 14: "808000", 15: "808080", 16: "C0C0C0",
}

# 对齐：官方 0-左 1-中 2-右 3-两端 4-分散
ALIGN = {0: "left", 1: "center", 2: "right", 3: "justify", 4: "distribute"}

# 对象绕排：0=四周 1=紧密 2=穿越 3=无 4=上下
WRAP = {0: "wrapSquare", 1: "wrapTight", 2: "wrapThrough",
        3: "wrapNone", 4: "wrapTopAndBottom"}

# 表格边框线序号：1=上 2=左 3=下 4=右 5=内部横线 6=内部竖线 7=斜线\ 8=斜线/
BORDER_SIDE = {1: "top", 2: "left", 3: "bottom", 4: "right",
               5: "insideH", 6: "insideV", 7: "tl2br", 8: "tr2bl"}

# 页面纸张类型：官方代码 → 标准尺寸（cm），按 (宽, 高) 排好序后匹配
PAPER = {6: (29.7, 42.0),    # A3
         7: (21.0, 29.7),    # A4
         9: (14.8, 21.0),    # A5
         10: (25.0, 35.3),   # B4
         11: (17.6, 25.0),   # B5
         12: (18.4, 26.0)}   # 16 开


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _ctx(eng):
    d = eng.doc()
    if d is None:
        raise RuntimeError(getattr(eng, "_doc_error", "") or "无法打开文档")
    return d


def _cur(eng):
    """当前选定（没有则新建一个空壳）。"""
    c = eng.sel.get("cur")
    if c is None:
        c = {}
        eng.sel["cur"] = c
    return c


def _reset(c, **kw):
    """换一个"族"的选定：清掉上一族遗留的键，避免跨步骤串味。"""
    for k in list(c.keys()):
        del c[k]
    c.update(kw)
    return c


def _int(v, default=None):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


def _num(v, default=None):
    try:
        return float(str(v).strip())
    except Exception:
        return default


def _truthy(v):
    return str(v).strip().upper() in ("YES", "Y", "TRUE", "1", "是")


# --------------------------------------------------------------------------
# 颜色
# --------------------------------------------------------------------------
def _hex6(v):
    """把各种写法归一成 6 位 RRGGBB；取不到返回 None。

    注意 python-docx 的 ``RGBColor`` 是 **tuple 子类**（不是 str），
    ``run.font.color.rgb`` 拿到的就是它 —— 必须先按三元组展开，
    否则既取不到颜色，还会在 ``"%s" % color`` 处直接抛 TypeError。
    """
    if v is None:
        return None
    if isinstance(v, (tuple, list)):
        if len(v) != 3:
            return None
        try:
            return "%02X%02X%02X" % tuple(int(x) for x in v)
        except Exception:
            return None
    s = str(v).strip().upper().lstrip("#")
    if not s or s in ("AUTO", "NONE"):
        return None
    if len(s) == 8:
        s = s[2:]
    if len(s) == 6 and all(ch in "0123456789ABCDEF" for ch in s):
        return s
    return None


def _any_hex(v):
    """颜色归一成 RRGGBB：支持 RGBColor/tuple、HEX、以及**色名**。

    为什么需要色名：``W._run_font`` 在"run 级没写颜色、颜色落在段落标记
    ``w:pPr/w:rPr``"时走的是 ``common.color_from_xml`` → ``norm_color``，
    它返回的是 **色名**（red/blue/…）而不是 HEX。学生"整段选中（含段落标记）
    改字体颜色"正是这种形态；若这里不认色名，就变成"做对判 0 分"。
    """
    h = _hex6(v)
    if h:
        return h
    if isinstance(v, str):
        return _COLOR_NAME_HEX.get(v.strip().lower())
    return None


# 色名 → 代表色（与 common._classify 的分档口径一致，仅供比较用）
_COLOR_NAME_HEX = {
    "white": "FFFFFF", "black": "000000", "red": "FF0000", "green": "00B050",
    "blue": "0000FF", "yellow": "FFFF00", "purple": "800080",
    "cyan": "00FFFF", "orange": "FFA500",
}


def _fmt_color(v):
    """颜色的可读串（用于判分明细；一定要走这里，别直接 "%s" % v）。"""
    h = _any_hex(v)
    return h if h else ("无" if v is None else str(v))


def _bgr_hex(v):
    """官方"对象/边框 RGB 参数"其实是 **BGR 整数**（255=红 16711680=蓝 32768=绿）。"""
    n = _int(v)
    if n is None or n < 0:
        return None
    b, g, r = (n >> 16) & 255, (n >> 8) & 255, n & 255
    return "%02X%02X%02X" % (r, g, b)


def _family(hex6):
    """粗分色族（Word 侧自己一套，含青绿/深色，比 common._classify 细）。"""
    h = _hex6(hex6)
    if not h:
        return None
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn <= 24:                      # 灰阶
        if mx >= 200:
            return "white"
        if mx <= 60:
            return "black"
        return "gray"
    if r >= 200 and g >= 200 and b < 120:
        return "yellow"
    if r >= 200 and b >= 200 and g < 120:
        return "magenta"
    if g >= 200 and b >= 200 and r < 120:
        return "cyan"
    if r >= g and r >= b:
        return "red" if r - max(g, b) > 40 else "yellow"
    if g >= r and g >= b:
        return "teal" if b >= 100 else "green"
    return "blue" if r < 100 else "purple"


def _same_color(actual_hex, expect_hex):
    """颜色一致：优先精确 RGB（Office 写的就是精确值），否则同色族也算。"""
    a, e = _any_hex(actual_hex), _any_hex(expect_hex)
    if a is None or e is None:
        return False
    if a == e:
        return True
    fa, fe = _family(a), _family(e)
    return fa is not None and fa == fe


def _wd_color_hex(code):
    """官方"颜色代码" → RRGGBB。

    * 1~16：判定色索引（见 WD_INDEX）；
    * 25 的整数倍（250/500/…）：灰度百分比×10（填充色里见过 500=50%灰、250=25%灰）。
    """
    n = _int(code)
    if n is None:
        return None
    if n in WD_INDEX:
        return WD_INDEX[n]
    # 灰度只认 25 的整数倍：否则 65535、16711680 这些 **BGR 整数**会被
    # 误当成"灰度百分比×10"（65535 → 100% 灰 → 黑），颜色永远对不上。
    if 100 <= n <= 1000 and n % 25 == 0:
        pct = min(100.0, n / 10.0)
        g = round(255 * (1 - pct / 100.0))
        return "%02X%02X%02X" % (g, g, g)
    return None


def _color_match(actual, code):
    """实际颜色（RRGGBB）与官方参数比。

    **两种参数形态二选一**，不能并列兜底：参数落在对照表内（1~16、灰度）时就是
    索引色；否则才按 BGR 整数解释。旧实现把两者 OR 起来，于是 code=10（蓝）会
    额外被读成 BGR 0x0A0000 ≈ 黑 —— 没做任何操作（文字本来就是黑灰 222222）
    反而"颜色正确"得分。
    """
    n = _int(code)
    if n is None:
        return False
    wd = _wd_color_hex(n)
    if wd:
        return _same_color(actual, wd)
    bgr = _bgr_hex(n)
    return bool(bgr) and _same_color(actual, bgr)


# --------------------------------------------------------------------------
# 段落 / 文本块
# --------------------------------------------------------------------------
def _para_groups(eng):
    """当前选定下的候选段落组（组间任一满足即通过）。

    没有任何选定时退回"整篇文档"，并沿用旧版"非空段落 + 剔除首段"两套基准
    —— 题面说"正文全部"时，学生一般不动标题，只按全文基准算会达不到比例。
    """
    ctx = _ctx(eng)
    scope = _cur(eng).get("scope")
    return W.resolve_paras(ctx, scope)


def _para_runs(eng, para):
    """段落里参与判定的 run（非空优先），并按"指定文本块"收窄。"""
    rs = [r for r in para.runs if r.text.strip()]
    txt = _cur(eng).get("runs_text")
    if txt:
        hit = [r for r in rs if r.text.strip() and (r.text.strip() in txt or txt in r.text.strip())]
        if hit:
            return hit
    return rs or list(para.runs)


def _size_pt(p):
    rs = [r for r in p.runs if r.text.strip()]
    if rs and rs[0].font.size:
        return rs[0].font.size.pt
    pPr = W._ppr(p)
    rPr = pPr.find(qn("w:rPr")) if pPr is not None else None
    if rPr is not None:
        sz = rPr.find(qn("w:sz"))
        if sz is not None and sz.get(qn("w:val")):
            try:
                return float(sz.get(qn("w:val"))) / 2.0
            except ValueError:
                return None
    return None


_IND_ATTR = {
    "first_line": ("w:firstLineChars", "w:firstLine"),
    "left": ("w:leftChars", "w:left"),
    "right": ("w:rightChars", "w:right"),
    "hanging": ("w:hangingChars", "w:hanging"),
}


def _indent(p, kind, size_pt):
    """读段落缩进，返回 ``(字符数, 厘米)``；未设置返回 (None, None)。"""
    pPr = W._ppr(p)
    if pPr is None:
        return None, None
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        return None, None
    ca, ta = _IND_ATTR[kind]
    chars = None
    cv = ind.get(qn(ca))
    if cv is not None:
        try:
            chars = int(cv) / 100.0
        except ValueError:
            chars = None
    tv = ind.get(qn(ta))
    tw = None
    if tv is not None:
        try:
            tw = float(tv)
        except ValueError:
            tw = None
    if chars is None and tw is not None:
        base = (size_pt or 10.5) * TWIPS_PER_PT
        chars = round(tw / base, 2)
    cm = round(tw / TWIPS_PER_CM, 2) if tw is not None else None
    return chars, cm


def _cmp_indent(p, kind, expect, size_pt):
    """按官方编码比对缩进：``<100`` 是厘米值，``>100`` 是字符数（减 100）。"""
    want = _num(expect)
    if want is None:
        return False, "参数缺失"
    chars, cm = _indent(p, kind, size_pt)
    if abs(want) <= 0.001:
        # 0 = 无特殊格式：只要没有相应缩进即可（兼容 0 字符 / 0 厘米两种写法）
        ok = (chars is None or abs(chars) <= 0.06) and (cm is None or abs(cm) <= 0.06)
        return ok, "缩进=%s字符/%scm" % (chars, cm)
    if abs(want) > 100:
        need = abs(want) - 100
        got = chars
    else:
        need = abs(want)
        got = cm
    if got is None:
        return False, "未设置缩进"
    return abs(got - need) <= 0.35, "%.2f（期望 %.2f）" % (got, need)


def _line_spacing(p):
    """返回 (行距类型, 值, 磅值)——自动行距给倍数，固定行距给磅。"""
    pPr = W._ppr(p)
    sp = pPr.find(qn("w:spacing")) if pPr is not None else None
    if sp is None:
        return None, None, None
    line = sp.get(qn("w:line"))
    rule = sp.get(qn("w:lineRule"))
    if line is None:
        return None, None, None
    try:
        n = float(line)
    except ValueError:
        return None, None, None
    if rule in (None, "auto"):
        return "auto", round(n / 240.0, 3), None
    return rule, None, round(n / TWIPS_PER_PT, 2)


# --------------------------------------------------------------------------
# 表格
# --------------------------------------------------------------------------
def _table(eng):
    ctx = _ctx(eng)
    cur = _cur(eng)
    tc = cur.get("tc")
    if tc is not None:
        # 从已选单元格反推所属表格
        node = tc
        while node is not None and node.tag != qn("w:tbl"):
            node = node.getparent()
        if node is not None:
            return node
    return ctx.doc.tables[0]._tbl if ctx.doc.tables else None


def _tc_at(t, row1, col1):
    """按"行内第几个单元格"取 tc（合并后序列，与官方行列编号一致）。"""
    try:
        trs = t.findall(qn("w:tr"))
    except Exception:
        return None, None
    if row1 < 1 or row1 > len(trs):
        return None, None
    lst = trs[row1 - 1].findall(qn("w:tc"))
    if col1 < 1 or col1 > len(lst):
        return None, None
    return trs[row1 - 1], lst[col1 - 1]


def _tc_alive(tc):
    """该 tc 是不是"一个真正存在的独立单元格"。

    官方"单元格存在否"是用来验证"把某色区域合并成一个单元格"的：合并后，
    区域左上角那一格保留，**其余位置的格就不复存在**。
    竖向合并（``w:vMerge``）在 OOXML 里靠"上方 restart + 下方 continue"表达，
    下方的 continue 格虽然仍在 ``w:tc`` 序列里，但它已经不是独立单元格 ——
    若按"tc 在就算存在"判，学生把区域竖着合并好反而会被判 0 分。
    """
    if tc is None:
        return False
    pr = tc.find(qn("w:tcPr"))
    vm = pr.find(qn("w:vMerge")) if pr is not None else None
    if vm is None:
        return True
    return (vm.get(qn("w:val")) or "continue") != "continue"


def _tc_text(tc):
    """单元格文字：按 w:p / w:t 逐级取（itertext 会重复吐字，见 word.py 注释）。"""
    out = []
    for p in tc.findall(qn("w:p")):
        out.append("".join(t.text or "" for t in p.iter(qn("w:t"))))
    return "".join(out).strip()


def _tc_by_text(t, text):
    """按文字找单元格（官方用它定位"要合并的那几格"）。"""
    want = (text or "").strip()
    for tr in t.findall(qn("w:tr")):
        for tc in tr.findall(qn("w:tc")):
            got = _tc_text(tc)
            if got and (want in got or got in want):
                return tc
    return None


def _tbl_borders(t):
    tblPr = t.find(qn("w:tblPr"))
    return tblPr.find(qn("w:tblBorders")) if tblPr is not None else None


_ENG_HOLDER = [None]      # 表格辅助函数用它回读当前 eng（避免层层传参）


def _border_of(t, side_name, tc=None):
    """取某条线的 w:*Border：**表格级优先，其次单元格级**。

    学生"给表格加边框"常落在 tblBorders（表格级），而"只给某格加框"落在
    tcBorders（单元格级）；两边都要看，漏一边就会"做对判 0 分"。
    """
    b = _tbl_borders(t)
    if b is not None:
        el = b.find(qn("w:" + side_name))
        if el is not None:
            return el
    if tc is None and _ENG_HOLDER[0] is not None:
        tc = _cur(_ENG_HOLDER[0]).get("tc")
    if tc is not None:
        tcPr = tc.find(qn("w:tcPr"))
        tb = tcPr.find(qn("w:tcBorders")) if tcPr is not None else None
        if tb is not None:
            el = tb.find(qn("w:" + side_name))
            if el is not None:
                return el
    return None


# --------------------------------------------------------------------------
# 图框对象
# --------------------------------------------------------------------------
_WPD = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"


_VML = "{urn:schemas-microsoft-com:vml}"


def _drawings(ctx):
    """文档里的图框对象：DrawingML（``wp:inline`` / ``wp:anchor``）+ 老式 VML（``w:pict``）。

    Office 2010 新插入的文本框/图片走 DrawingML，但从 .doc 转来的素材常是 VML；
    只认一种会"对象明明在、却一个也找不到"。
    """
    out = []
    body = ctx.doc.element.body
    for name in ("inline", "anchor"):
        out.extend(body.iter(_WPD + name))
    out.extend(body.iter(qn("w:pict")))
    return out


def _style_pt(style, key):
    """从 VML 的 ``style="width:120pt;height:60pt"`` 里取某个长度（返回磅）。"""
    m = re.search(r"(?:^|;)\s*%s\s*:\s*([0-9.]+)\s*(pt|cm|in|px)?\b" % key, style or "", re.I)
    if not m:
        return None
    try:
        v = float(m.group(1))
    except ValueError:
        return None
    unit = (m.group(2) or "pt").lower()
    return {"pt": v, "cm": v / 2.54 * 72, "in": v * 72, "px": v * 0.75}.get(unit, v)


def _obj_extent(el):
    ext = el.find(_WPD + "extent")
    if ext is not None:
        try:
            return int(ext.get("cx")) / EMU_PER_CM, int(ext.get("cy")) / EMU_PER_CM
        except Exception:
            pass
    for sh in el.iter(_VML + "shape"):
        style = sh.get("style") or ""
        w = _style_pt(style, "width")
        h = _style_pt(style, "height")
        if w or h:
            return ((w / 72.0 * 2.54) if w else None,
                    (h / 72.0 * 2.54) if h else None)
    return None, None


def _obj_text(el):
    """对象里的文字（文本框 / 图形中的文本）。"""
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _obj_wrap(el):
    for child in el:
        nm = child.tag.split("}")[-1]
        if nm.startswith("wrap"):
            return nm
    return None


def _obj_is_image(el):
    return el.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip") is not None


def _sppr_list(el):
    """对象里所有"形状属性"节点。

    Word 自己插入的文本框/图形是 ``wps:wsp`` 包着 ``wps:spPr``，**不是**
    DrawingML 常规的 ``a:sp`` / ``a:spPr``——只按 ``a:spPr`` 找会一个都找不到，
    "对象-边框颜色 / 填充色"就永远判 0 分。这里按**局部名**收，两种都覆盖。
    """
    out = []
    for e in el.iter():
        if e.tag.split("}")[-1] == "spPr":
            out.append(e)
    return out


def _obj_color(el, which):
    """对象边框色 / 填充色。

    取范围要**限定在该对象自己**的 spPr 里，不能扫整个文档；
    边框在 ``a:ln/a:solidFill``，填充在直接子 ``a:solidFill``。
    老式 VML 对象（``v:shape``）则从 ``style`` 里的 ``fillcolor`` /
    ``strokecolor`` 取。
    """
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for spPr in _sppr_list(el):
        if which == "line":
            ln = spPr.find(a + "ln")
            if ln is None:
                continue
            sf = ln.find(a + "solidFill")
            if sf is None:
                if ln.find(a + "noFill") is not None:
                    return None                      # 明确"无边框"
                continue
            got = _fill_hex(sf)
            if got:
                return got
        else:
            # 填充：直接子节点里的 solidFill（排除 a:ln 内部的）
            for sf in spPr.findall(a + "solidFill"):
                got = _fill_hex(sf)
                if got:
                    return got
    # 兜底：VML 老对象
    for sh in el.iter(_VML + "shape"):
        style = sh.get("style") or ""
        key = "strokecolor" if which == "line" else "fillcolor"
        m = re.search(r"(?:^|;)\s*%s\s*:\s*([^;]+)" % key, style, re.I)
        if m:
            return _hex6(m.group(1).strip().lstrip("#"))
    return None


def _fill_hex(solid_fill):
    if solid_fill is None:
        return None
    srgb = solid_fill.find("{http://schemas.openxmlformats.org/drawingml/2006/main}srgbClr")
    if srgb is not None:
        return _hex6(srgb.get("val"))
    scheme = solid_fill.find("{http://schemas.openxmlformats.org/drawingml/2006/main}schemeClr")
    if scheme is not None:
        return _SCHEME.get(scheme.get("val"))
    return None


# Office 2010 默认主题色（与 common.THEME_COLOR 同一口径，但给出精确 RGB）
_SCHEME = {
    "dk1": "000000", "lt1": "FFFFFF", "dk2": "1F497D", "lt2": "EEECE1",
    "accent1": "4F81BD", "accent2": "C0504D", "accent3": "9BBB59",
    "accent4": "8064A2", "accent5": "4BACC6", "accent6": "F79646",
    "hlink": "0000FF", "folHlink": "800080",
    "tx1": "000000", "bg1": "FFFFFF", "tx2": "1F497D", "bg2": "EEECE1",
}


# --------------------------------------------------------------------------
# 页眉页脚 / 分栏 / 页面
# --------------------------------------------------------------------------
def _hf_texts(ctx):
    """收集各节页眉页脚文字：{'header': {...}, 'footer': {...}}。"""
    out = {"header": {"all": [], "odd": [], "even": []},
           "footer": {"all": [], "odd": [], "even": []}}
    for s in ctx.doc.sections:
        for key, attr in (("all", "header"), ("odd", "header"),
                          ("even", "even_page_header")):
            try:
                part = getattr(s, attr)
                txt = "\n".join(p.text for p in part.paragraphs)
            except Exception:
                txt = ""
            if txt.strip():
                out["header"][key].append(txt)
        for key, attr in (("all", "footer"), ("odd", "footer"),
                          ("even", "even_page_footer")):
            try:
                part = getattr(s, attr)
                txt = "\n".join(p.text for p in part.paragraphs)
            except Exception:
                txt = ""
            if txt.strip():
                out["footer"][key].append(txt)
    return out


def _sect_prs(eng):
    """候选 sectPr：优先"选定段落自带的分节属性"，其次全文各节。"""
    ctx = _ctx(eng)
    out = []
    groups = _para_groups(eng)
    for cand in groups:
        for p in cand[:1]:
            pPr = W._ppr(p)
            sp = pPr.find(qn("w:sectPr")) if pPr is not None else None
            if sp is not None:
                out.append(sp)
    body = ctx.doc.element.body
    out.extend(list(body.iter(qn("w:sectPr"))))
    # 去重（保持顺序）
    seen, uniq = set(), []
    for sp in out:
        if id(sp) not in seen:
            seen.add(id(sp))
            uniq.append(sp)
    return uniq


# ==========================================================================
# 选定（rule_pnt == 0）
# ==========================================================================
@selector("段落-按序号选定段落")
def _sel_para_index(eng, rule, parts):
    """``起始段//段数``（与「整段文字块」同构）——**第一个数才是段号**，不是"方式"。

    铁证（都是 1 段之差就能看出来的题）：

    · 030111020 "正文第二段'清晨……'" → ``3//1``，41.docx 第 3 段正是"清晨…"；
    · 030111027 "正文第 4 段（红色文字）" → ``4//1``，53.docx 第 4 段正是"同学们学写传记…"；
    · 030111024/25/26 "正文全部" → ``2//7``、``2//5``、``2//5``，恰好等于各自
      文档"去掉标题后的正文段数"。

    旧实现取 ``parts[1]`` 当段号，于是"正文第 4 段"被判成第 1 段、"正文第二段"
    被判成标题段 —— 学生按题面做对却 0 分。
    """
    start = _int(parts[0] if parts else 0, 0) or 0
    n = _int(parts[1] if len(parts) > 1 else 1, 1) or 1
    c = _reset(_cur(eng), scope={"kind": "para", "index": [start if start > 0 else 1],
                                 "count": max(1, n)})
    eng.sel["cur"] = c
    return True


@selector("段落-按关键字选定段落")
def _sel_para_text(eng, rule, parts):
    """``方式//99//关键字``（方式只是计数基准，关键字在最后一段）。"""
    kw = parts[-1] if parts else ""
    eng.sel["cur"] = _reset(_cur(eng), scope={"kind": "text", "value": kw})
    return bool(kw)


@selector("文本块-选定整段文字文本块")
def _sel_block_whole(eng, rule, parts):
    """``起始段//段数``：把若干**连续整段**作为"整段文字块"选定。

    官方参数是 ``起始//段数`` 而不是"段号"：

    · 0301001 "正文第 3、4 段" → 前一条按关键字定位到第 3 段，本条 ``0//2``
      表示"从当前这段起 2 段"；
    · 0301003 / 030111023 "正文第 4、5 两段" 同样是 ``0//2``；
    · 030111027 "正文全部" 写作 ``1//4``（起始段 1、共 4 段）。

    ``起始`` 为 0（或省略）＝沿用上一条选定（通常是按关键字定位到的那段），
    **不能把上一条的锚点丢掉**——旧实现直接按段号覆盖，于是"正文第 3、4 段"
    被判成了第 2 段，学生做对了却 0 分。
    """
    start = _int(parts[0] if len(parts) > 1 else 0, 0) or 0
    n = _int(parts[-1] if parts else 1, 1) or 1
    n = max(1, n)
    c = _cur(eng)
    if start > 0:
        c = _reset(c, scope={"kind": "para", "index": [start], "count": n})
    else:
        sc = c.get("scope")
        if not sc:                      # 没有任何前置锚点：退回第 1 段
            c = _reset(c, scope={"kind": "para", "index": [1], "count": n})
        else:
            sc = dict(sc)
            sc["count"] = n
            c["scope"] = sc
    eng.sel["cur"] = c
    return True


@selector("文本块-选定段落中指定文本块")
def _sel_block_text(eng, rule, parts):
    """``0//文字``：在当前段落里按文字锁定那一截文本块。"""
    txt = parts[-1] if parts else ""
    c = eng.sel.setdefault("cur", {})
    c["runs_text"] = txt
    if not c.get("scope"):
        c["scope"] = {"kind": "text", "value": txt}
    return bool(txt)


@selector("WORD表格-根据行列选定单元格")
def _sel_cell(eng, rule, parts):
    row = _int(parts[0] if parts else 1, 1)
    col = _int(parts[1] if len(parts) > 1 else 1, 1)
    t = _table(eng)
    _ENG_HOLDER[0] = eng
    tr, tc = _tc_at(t, row, col) if t is not None else (None, None)
    eng.sel["cur"] = _reset(_cur(eng), cell=(row, col), tc=tc)
    return tc is not None


@selector("WORD表格-选定单元格中文字块")
def _sel_cell_block(eng, rule, parts):
    """在当前（已选）单元格里选定文字块——本质是保持单元格上下文。"""
    c = eng.sel.setdefault("cur", {})
    if c.get("tc") is None:
        row, col = c.get("cell") or (1, 1)
        t = _table(eng)
        _ENG_HOLDER[0] = eng
        _tr, tc = _tc_at(t, row, col) if t is not None else (None, None)
        c["tc"] = tc
    return c.get("tc") is not None


@selector("WORD表格-单元格存在否")
def _sel_cell_exists(eng, rule, parts):
    """选定表格（并记下"应存在/不存在"）——断言会带自己的行列，这里只切上下文。"""
    row = _int(parts[0] if parts else 1, 1)
    col = _int(parts[1] if len(parts) > 1 else 1, 1)
    t = _table(eng)
    _ENG_HOLDER[0] = eng
    tr, tc = _tc_at(t, row, col) if t is not None else (None, None)
    eng.sel["cur"] = _reset(_cur(eng), cell=(row, col), tc=tc)
    return t is not None


@selector("WORD表格-表格边框粗细", "WORD表格-表格边框颜色")
def _sel_border(eng, rule, parts):
    """选定表格 / 某条边框线（断言自带线序，故这里只切到"表格"上下文）。"""
    _ENG_HOLDER[0] = eng
    if _cur(eng).get("tc") is None:
        row, col = _cur(eng).get("cell") or (1, 1)
        t = _table(eng)
        _tr, tc = _tc_at(t, row, col) if t is not None else (None, None)
        _cur(eng)["tc"] = tc
    return True


@selector("WORD表格-单元格文字比较")
def _sel_cell_text(eng, rule, parts):
    """按文字选定单元格。"""
    want = parts[0] if parts else ""
    t = _table(eng)
    _ENG_HOLDER[0] = eng
    tc = _tc_by_text(t, want) if t is not None else None
    eng.sel["cur"] = _reset(_cur(eng), tc=tc, cell_text=want)
    return tc is not None


@selector("选定对象")
def _sel_object(eng, rule, parts):
    """``类型码//文字``。类型码：17 文本框 / 11 链接图片 / 13 非链接图片 / 图形 100+。"""
    code = _int(parts[0] if parts else 0, 0)
    txt = parts[1] if len(parts) > 1 else ""
    ctx = _ctx(eng)
    objs = []
    for el in _drawings(ctx):
        if _obj_matches(el, code, txt):
            objs.append(el)
    if not objs and code in (17,) and not txt:
        objs = _drawings(ctx)
    eng.sel["cur"] = _reset(_cur(eng), objs=objs, obj_code=code, obj_text=txt)
    return bool(objs)


def _obj_kind_label(el):
    """把图框对象说成人话（供"未找到"提示用）。"""
    if el.find(".//" + qn("w:txbxContent")) is not None:
        return "文本框"
    if _obj_is_image(el):
        return "图片"
    return "图形"


def _obj_note(ctx, code, txt, hits):
    """给"选定对象 / 对象是否存在"写一句**可诊断**的说明。

    "做对了却找到 0 个"最难排查——所以命中时给出样例文字；未命中时把文档里
    **同类对象**（不看文字）连文字一起列出来，让人一眼分清是"根本没做"、
    "做了但文字对不上"，还是"做成了别的形态"。
    """
    if hits:
        base = "找到 %d 个" % len(hits)
        if txt:
            base += "，样例文字：%s" % _obj_text(hits[0])[:16]
        return base
    same = [el for el in _drawings(ctx) if _obj_matches(el, code, "")] if code else []
    if same:
        texts = [(_obj_text(el).strip() or "(空)")[:12] for el in same[:4]]
        return "未找到含「%s」的；文档里有 %d 个同类对象，文字：%s" % (
            txt or "(不限)", len(same), "、".join(texts))
    all_objs = _drawings(ctx)
    if all_objs:
        kinds = "、".join(_obj_kind_label(el) for el in all_objs[:4])
        return "未找到；文档里有 %d 个其它图框（%s）" % (len(all_objs), kinds)
    return "未找到；文档里没有任何图框对象"


def _obj_matches(el, code, txt):
    """按官方对象类型代码判断某个图框是否属于该类型（并可选按文字过滤）。"""
    text = _obj_text(el)
    if txt and not W._text_hit(text, txt):
        return False
    if not code:
        return True
    if code == 17:                                  # 文本框
        return el.find(".//" + qn("w:txbxContent")) is not None
    if code in (11, 13, 7):                         # 图片 / 剪贴画
        return _obj_is_image(el)
    if code == 3:                                   # 图表
        return el.find(".//{http://schemas.openxmlformats.org/drawingml/2006/chart}chart") is not None
    if code == 6:                                   # 组合
        return el.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}grpSp") is not None
    if code >= 100:                                 # 图形 / 占位符 / 媒体：放宽为"有形状"
        return el.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}sp") is not None
    return True


# 竖排文字方向的取值：Word「绘制竖排文本框」写 ``vert="eaVert"``（东亚竖排），
# ``vert``/``wordArtVert`` 也是竖排/艺术字竖排；``horz``（横排）/``vert270``（整体旋转）
# 都不算竖排。**只认这几个精确值**，不能拿"含 vert 字样"当竖排（横排框的
# ``wps:bodyPr`` 常常也有别的属性名，靠 VERT 字样会误判成白送分）。
_VERT_OK = {"vert", "eavert", "wordartvert"}


def _obj_is_vertical(el):
    """该图框对象是否**竖排**（文本框文字自上而下）。

    题面"插入/转换成**竖排**文本框"是独立的得分点：学生若偷懒用默认的
    「绘制文本框」（横排），对象确实存在、文字也对得上，但方向不对——
    只按"存在"判分会白送分（这正是 0301001 / 030111020 的隐蔽 bug）。

    判定只在**该对象自身**里找，
    不上扫整篇（否则会把别的框的竖排算到自己头上）：
    - DrawingML（``wps:txbx`` / ``wps:wsp``）： ``wps:bodyPr`` 的 ``vert`` 属性；
    - 老式 VML（``v:shape``）： ``style`` 里的 ``layout-flow:vertical``。
    """
    for node in el.iter():
        if node.tag.split("}")[-1] == "bodyPr":
            v = (node.get("vert") or "").strip().lower()
            if v in _VERT_OK:
                return True
            # 显式写了 horz/vert270 的，是横排/旋转，不算竖排
    for node in el.iter():
        st = node.get("style") or ""
        if re.search(r"layout-flow(-alt)?\s*:\s*vertical", st, re.I):
            return True
    return False


def _wants_vertical(rule):
    """这条"选定对象"判分点是否要求**竖排**。

    官方竖排要求只写在 `rule_cmnt` 的自由文本里（"插入竖排文本框" /
    "转换为竖排文本框"），结构化字段（prop 22080）只描述"文本框+文字"，
    不带方向。所以只能从 cmnt 识别——这是这类题的权威信号。
    """
    return "竖排" in (rule.get("rule_cmnt") or "")


@selector("文档-在全文中搜索文本")
def _sel_search(eng, rule, parts):
    """选取"全文搜索"上下文（断言自带串与存在否，这里只需切上下文）。"""
    eng.sel["cur"] = _reset(_cur(eng), search=True)
    return True


# ==========================================================================
# 断言：段落族
# ==========================================================================
@assertion("段落-对齐方式")
def _chk_align(eng, rule, parts):
    want = ALIGN.get(_int(parts[0] if parts else 0, 0))
    best = None
    for cand in _para_groups(eng):
        if not cand:
            continue
        hit, total, sample = 0, 0, ""
        for p in cand:
            got = W.ALIGN_MAP.get(p.alignment)
            total += 1
            good = (got == want)
            hit += 1 if good else 0
            if not sample:
                sample = "%s（实测 %s）" % ((p.text or "").strip()[:12], got or "默认")
        best = W._best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, "段落-对齐方式", want, "未找到目标段落")
    return CheckResult(ratio_ok(best[0], best[1]), "段落-对齐方式", want,
                       "%d/%d 段符合；%s" % (best[0], best[1], best[2]))


@assertion("段落-特殊格式")
def _chk_first_line(eng, rule, parts):
    want = parts[0] if parts else "0"
    best = None
    for cand in _para_groups(eng):
        if not cand:
            continue
        hit, total, sample = 0, 0, ""
        for p in cand:
            ok, note = _cmp_indent(p, "first_line", want, _size_pt(p))
            total += 1
            hit += 1 if ok else 0
            if not sample:
                sample = "%s → %s" % ((p.text or "").strip()[:10], note)
        best = W._best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, "段落-特殊格式", want, "未找到目标段落")
    return CheckResult(ratio_ok(best[0], best[1]), "段落-特殊格式", want,
                       "%d/%d 段符合；%s" % (best[0], best[1], best[2]))


def _chk_indent(eng, rule, parts, kind, label):
    want = parts[0] if parts else "0"
    best = None
    for cand in _para_groups(eng):
        if not cand:
            continue
        hit, total, sample = 0, 0, ""
        for p in cand:
            ok, note = _cmp_indent(p, kind, want, _size_pt(p))
            total += 1
            hit += 1 if ok else 0
            if not sample:
                sample = "%s → %s" % ((p.text or "").strip()[:10], note)
        best = W._best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, label, want, "未找到目标段落")
    return CheckResult(ratio_ok(best[0], best[1]), label, want,
                       "%d/%d 段符合；%s" % (best[0], best[1], best[2]))


@assertion("段落-左缩进")
def _chk_indent_left(eng, rule, parts):
    return _chk_indent(eng, rule, parts, "left", "段落-左缩进")


@assertion("段落-右缩进")
def _chk_indent_right(eng, rule, parts):
    return _chk_indent(eng, rule, parts, "right", "段落-右缩进")


@assertion("段落-行间距类型")
def _chk_line(eng, rule, parts):
    want = _num(parts[0] if parts else 0, 0.0)
    best = None
    for cand in _para_groups(eng):
        if not cand:
            continue
        hit, total, sample = 0, 0, ""
        for p in cand:
            kind, mult, pt = _line_spacing(p)
            ok, note = _line_ok(kind, mult, pt, want)
            total += 1
            hit += 1 if ok else 0
            if not sample:
                sample = "%s → %s" % ((p.text or "").strip()[:10], note)
        best = W._best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, "段落-行间距类型", want, "未找到目标段落")
    return CheckResult(ratio_ok(best[0], best[1]), "段落-行间距类型", want,
                       "%d/%d 段符合；%s" % (best[0], best[1], best[2]))


def _line_ok(kind, mult, pt, want):
    if kind is None:
        return False, "未设置行距"
    w = int(round(want))
    if want in (0.0, 1.0, 2.0) and float(w) == want:
        need = {0: 1.0, 1: 1.5, 2: 2.0}[w]
        ok = kind == "auto" and mult is not None and abs(mult - need) <= 0.12
        return ok, "倍数=%s（期望 %s）" % (mult, need)
    if w == 3:
        return kind == "atLeast", "行距规则=%s（期望 最小值）" % kind
    if w == 5:
        return kind == "auto", "行距规则=%s（期望 多倍）" % kind
    # 其余按"固定磅值"
    if pt is None:
        return False, "非固定磅值（%s=%s）" % (kind, mult)
    return abs(pt - want) <= 0.6, "%.2f磅（期望 %.2f）" % (pt, want)


# ==========================================================================
# 断言：文本块族（字体 / 字号 / 粗斜下划线 / 颜色 / 字符间距）
# ==========================================================================
def _run_set(eng):
    """当前选定下的候选 run 组。"""
    groups = []
    for cand in _para_groups(eng):
        rs = [r for p in cand for r in _para_runs(eng, p)]
        groups.append(rs)
    return [g for g in groups if g] or [[]]


def _better_group(cur, new):
    """和 _best_group 同义，但元素是 run。"""
    if cur is None:
        return new
    rc = cur[0] / cur[1] if cur[1] else 0.0
    rn = new[0] / new[1] if new[1] else 0.0
    if rn > rc + 1e-9:
        return new
    if rn < rc - 1e-9:
        return cur
    return new if new[0] > cur[0] else cur


def _font_pred(eng, pred, label, expect):
    best = None
    for runs in _run_set(eng):
        if not runs:
            continue
        hit, total, sample = 0, 0, ""
        for r in runs:
            f = W._run_font(r)
            total += 1
            good, note = pred(f)
            hit += 1 if good else 0
            if not sample:
                sample = note
        best = _better_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, label, expect, "未找到目标文字")
    return CheckResult(ratio_ok(best[0], best[1]), label, str(expect),
                       "%d/%d 处符合；%s" % (best[0], best[1], best[2]))


@assertion("文本块-文本块字体名称")
def _chk_font_name(eng, rule, parts):
    want = (parts[0] if parts else "").strip()

    def pred(f):
        nms = f.get("names") or ([f["name"]] if f["name"] else [])
        good = any(want in (n or "") for n in nms)
        return good, "实测 %s" % (nms[:1] or "无")

    return _font_pred(eng, pred, "文本块-文本块字体名称", want)


@assertion("文本块-文本块字号大小")
def _chk_font_size(eng, rule, parts):
    want = _num(parts[0] if parts else None)

    def pred(f):
        # 字号读不出来（run 没显式设过、也没落在段落标记上）**不能算通过**：
        # size_match(None, want) 恒真，会让"没设字号"白送分。
        sz = f.get("size")
        return (sz is not None and want is not None
                and size_match(sz, want)), "实测 %spt" % sz

    return _font_pred(eng, pred, "文本块-文本块字号大小", want)


@assertion("文本块-文本块BOLD")
def _chk_bold(eng, rule, parts):
    want = _int(parts[0] if parts else 0, 0) != 0

    def pred(f):
        return bool(f["bold"]) == want, "实测 %s" % f["bold"]

    return _font_pred(eng, pred, "文本块-文本块BOLD", want)


@assertion("文本块-文本块ITALIC")
def _chk_italic(eng, rule, parts):
    want = _int(parts[0] if parts else 0, 0) != 0

    def pred(f):
        return bool(f["italic"]) == want, "实测 %s" % f["italic"]

    return _font_pred(eng, pred, "文本块-文本块ITALIC", want)


# 官方下划线代码：0 无 / 1 单线 / 3 双线 / 6 粗线 / 11 波纹线
_UL_CODE = {"none": 0, "single": 1, "double": 3, "thick": 6, "wave": 11,
            "dotted": 1, "dash": 1, "dotDash": 1, "dotDotDash": 1, "words": 1}


def _ul_code(run):
    """读 run 级（含段落标记）下划线**线型代码**。

    python-docx 的 ``font.underline`` 只是布尔/简单枚举，区分不了单线/双线/
    粗线/波纹线，而官方恰恰按线型代码判分（3=双线 6=粗线 11=波纹线），
    所以必须直接读 ``w:u/@w:val``。段落标记 rPr 同样要回退（整段设下划线时
    常落在段落标记上）。
    """
    r = getattr(run, "_r", None)
    if r is None:
        return 0
    p = r.getparent()
    pPr = p.find(qn("w:pPr")) if p is not None else None
    p_rPr = pPr.find(qn("w:rPr")) if pPr is not None else None
    for rpr in (r.find(qn("w:rPr")), p_rPr):
        if rpr is None:
            continue
        u = rpr.find(qn("w:u"))
        if u is None:
            continue
        val = (u.get(qn("w:val")) or "").strip()
        if not val or val == "none":
            return 0
        return _UL_CODE.get(val, 1)
    return 0


@assertion("文本块-文本块UNDERLINE")
def _chk_underline(eng, rule, parts):
    want = _int(parts[0] if parts else 1, 1)
    best = None
    for cand in _para_groups(eng):
        rs = [r for p in cand for r in _para_runs(eng, p)]
        if not rs:
            continue
        hit, total, sample = 0, 0, ""
        for r in rs:
            code = _ul_code(r)
            total += 1
            hit += 1 if code == want else 0
            if not sample:
                sample = "实测 下划线代码=%s" % code
        best = W._best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, "文本块-文本块UNDERLINE", want, "未找到目标文字")
    return CheckResult(ratio_ok(best[0], best[1]), "文本块-文本块UNDERLINE", want,
                       "%d/%d 处符合；%s" % (best[0], best[1], best[2]))


@assertion("文本块-文本块文字颜色")
def _chk_text_color(eng, rule, parts):
    code = parts[0] if parts else ""

    def pred(f):
        return _color_match(f["color"], code), "实测 %s" % _fmt_color(f["color"])

    return _font_pred(eng, pred, "文本块-文本块文字颜色", code)


@assertion("文本块-文本块字符间距")
def _chk_char_spacing(eng, rule, parts):
    want = _num(parts[0] if parts else None)

    def pred(f):
        sp = f["spacing"]
        good = sp is not None and want is not None and abs(sp - want) <= 0.3
        return good, "实测 %s磅" % sp

    return _font_pred(eng, pred, "文本块-文本块字符间距", want)


# ==========================================================================
# 断言：文档族
# ==========================================================================
@assertion("文档-在全文中搜索文本")
def _chk_search(eng, rule, parts):
    needle = parts[0] if parts else ""
    want = _truthy(parts[1] if len(parts) > 1 else "YES")
    txt = _ctx(eng).full_text
    got = bool(needle) and (needle in txt)
    return CheckResult(got == want, "文档-在全文中搜索文本", needle,
                       "存在" if got else "不存在")


@assertion("文档-页眉页脚文字比较")
def _chk_header(eng, rule, parts):
    typ = _int(parts[0] if parts else 1, 1)
    want = (parts[1] if len(parts) > 1 else "").strip()
    texts = _hf_texts(_ctx(eng))
    if typ > 0:
        pool = texts["header"]["odd"] + texts["header"]["all"]
        if typ == 3:
            pool = texts["header"]["even"]
        elif typ == 1:
            pool = texts["header"]["all"] + texts["header"]["odd"]
    else:
        t = -typ
        pool = texts["footer"]["odd"] + texts["footer"]["all"]
        if t == 3:
            pool = texts["footer"]["even"]
        elif t == 1:
            pool = texts["footer"]["all"] + texts["footer"]["odd"]
    joined = "\n".join(pool)
    ok = bool(want) and (want in joined)
    return CheckResult(ok, "文档-页眉页脚文字比较",
                       "类型%s=%s" % (typ, want),
                       (joined.strip()[:30] or "无内容"))


@assertion("文档-分栏格式")
def _chk_columns(eng, rule, parts):
    seq = _int(parts[0] if parts else 1, 1)
    typ = _int(parts[1] if len(parts) > 1 else 1, 1)
    val = _num(parts[2] if len(parts) > 2 else 0, 0.0)
    prs = _sect_prs(eng)
    got = []
    for sp in prs:
        cols = sp.find(qn("w:cols"))
        if cols is None:
            continue
        got.append(cols)
    if not got:
        return CheckResult(False, "文档-分栏格式", "%s/%s/%s" % (seq, typ, val),
                           "未设置分栏")
    for cols in got:
        if _col_ok(cols, typ, val):
            return CheckResult(True, "文档-分栏格式", "%s/%s/%s" % (seq, typ, val),
                               "已设置（%s）" % _col_desc(cols))
    return CheckResult(False, "文档-分栏格式", "%s/%s/%s" % (seq, typ, val),
                       "实测 " + "；".join(_col_desc(c) for c in got[:3]))


def _col_ok(cols, typ, val):
    if typ == 1:
        return _int(cols.get(qn("w:num")), 1) == int(round(val))
    if typ == 2:                                  # 栏宽（点）
        return _num_close(cols.get(qn("w:space")), val) or _num_close(cols.get(qn("w:w")), val)
    if typ == 3:                                  # 栏间距（点）
        return _num_close(cols.get(qn("w:space")), val)
    if typ == 4:                                  # 是否等宽（equalWidth=1 表示等宽）
        eq = str(cols.get(qn("w:equalWidth")) or "").lower() in ("1", "true", "on")
        return eq == (val != 0)
    if typ == 5:                                  # 是否有分割符
        sep = str(cols.get(qn("w:sep")) or "").lower() in ("1", "true", "on")
        return sep == (val != 0)
    return False


def _num_close(v, want):
    n = _num(v)
    return n is not None and abs(n - want) <= 2.0


def _col_desc(cols):
    return "栏数=%s 间距=%s 分隔=%s" % (cols.get(qn("w:num")),
                                    cols.get(qn("w:space")), cols.get(qn("w:sep")))


@assertion("文档-打印方向")
def _chk_orient(eng, rule, parts):
    want = _int(parts[0] if parts else 0, 0)
    s = _ctx(eng).doc.sections[0]
    landscape = s.page_width > s.page_height
    ok = landscape == (want == 1)
    return CheckResult(ok, "文档-打印方向", "横向" if want else "纵向",
                       "横向" if landscape else "纵向")


@assertion("文档-页面纸张类型")
def _chk_paper(eng, rule, parts):
    raw = (parts[0] if parts else "").strip()
    s = _ctx(eng).doc.sections[0]
    w, h = s.page_width / EMU_PER_CM, s.page_height / EMU_PER_CM
    ok, note = _paper_ok(raw, w, h)
    return CheckResult(ok, "文档-页面纸张类型", raw, note)


def _paper_ok(raw, w, h):
    note = "实测 %.1f×%.1fcm" % (w, h)
    if not raw:
        return False, note
    if raw[:1].upper() == "H":                    # H21.5 = 指定高度
        want = _num(raw[1:])
        return (want is not None and abs(h - want) <= 0.6), note
    if raw[:1].upper() == "W":                    # W19 = 指定宽度
        want = _num(raw[1:])
        return (want is not None and abs(w - want) <= 0.6), note
    code = _int(raw)
    if code is None:
        return False, note
    if code not in PAPER:
        return False, note
    pw, ph = PAPER[code]
    # 允许横竖互换（A4 横向也是 A4）
    a = sorted([w, h])
    b = sorted([pw, ph])
    ok = abs(a[0] - b[0]) <= 0.7 and abs(a[1] - b[1]) <= 0.7
    return ok, note + "（期望 %.1f×%.1f）" % (pw, ph)


def _chk_margin(eng, rule, parts, attr, label):
    want = _num(parts[0] if parts else None)
    s = _ctx(eng).doc.sections[0]
    got = getattr(s, attr) / EMU_PER_CM
    ok = want is not None and abs(got - want) <= 0.15
    return CheckResult(ok, label, "%scm" % want, "实测 %.2fcm" % got)


@assertion("文档-页面上边距")
def _chk_margin_top(eng, rule, parts):
    return _chk_margin(eng, rule, parts, "top_margin", "文档-页面上边距")


@assertion("文档-页面下边距")
def _chk_margin_bottom(eng, rule, parts):
    return _chk_margin(eng, rule, parts, "bottom_margin", "文档-页面下边距")


# ==========================================================================
# 断言：表格族
# ==========================================================================
@assertion("WORD表格-单元格存在否")
def _chk_cell_exists(eng, rule, parts):
    row = _int(parts[0] if parts else 1, 1)
    col = _int(parts[1] if len(parts) > 1 else 1, 1)
    want = _truthy(parts[2] if len(parts) > 2 else "YES")
    t = _table(eng)
    _ENG_HOLDER[0] = eng
    if t is None:
        return CheckResult(False, "WORD表格-单元格存在否", "存在" if want else "不存在",
                           "文档中没有表格")
    _tr, tc = _tc_at(t, row, col)
    exists = _tc_alive(tc)
    return CheckResult(exists == want, "WORD表格-单元格存在否",
                       "第%d行第%d列 %s" % (row, col, "存在" if want else "不存在"),
                       "存在" if exists else "不存在")


def _cell_ctx(eng):
    """断言用的单元格（python-docx Cell）：优先"已选中的"，否则第一格。

    单元格一律用 ``tc_lst`` 序号取（合并后序列），与官方"行号//列号"一致；
    再包成 python-docx 的 ``_Cell``，这样 ``paragraphs / runs / font`` 都能直接用。
    """
    from docx.table import _Cell
    ctx = _ctx(eng)
    c = _cur(eng)
    tbl_el = _table(eng)
    if tbl_el is None:
        return None
    tbl_obj = None
    for t in ctx.doc.tables:
        if t._tbl is tbl_el:
            tbl_obj = t
            break
    tc = c.get("tc")
    if tc is None:
        row, col = c.get("cell") or (1, 1)
        _tr, tc = _tc_at(tbl_el, row, col)
    if tc is None:
        trs = tbl_el.findall(qn("w:tr"))
        tcs = trs[0].findall(qn("w:tc")) if trs else []
        tc = tcs[0] if tcs else None
    if tc is None:
        return None
    return _Cell(tc, tbl_obj)


def _cell_runs(cell):
    out = []
    for p in cell.paragraphs:
        for r in p.runs:
            if r.text.strip():
                out.append(r)
    return out


def _cell_pred(eng, pred, label, expect):
    cell = _cell_ctx(eng)
    if cell is None:
        return CheckResult(False, label, str(expect), "文档中没有表格")
    runs = _cell_runs(cell)
    text = _tc_text(cell._tc)
    if not runs:
        return CheckResult(False, label, str(expect),
                           "单元格无文字（%s）" % (text[:12] or "空"))
    hit, total, sample = 0, 0, ""
    for r in runs:
        f = W._run_font(r)
        total += 1
        good, note = pred(f)
        hit += 1 if good else 0
        if not sample:
            sample = note
    return CheckResult(ratio_ok(hit, total), label, str(expect),
                       "%d/%d 处符合；%s（%s）" % (hit, total, sample, text[:10]))


@assertion("★WORD表格-单元格字体")
def _chk_cell_font(eng, rule, parts):
    want = (parts[0] if parts else "").strip()

    def pred(f):
        nms = f.get("names") or ([f["name"]] if f["name"] else [])
        return any(want in (n or "") for n in nms), "实测 %s" % (nms[:1] or "无")

    return _cell_pred(eng, pred, "WORD表格-单元格字体", want)


@assertion("★WORD表格-单元格字号")
def _chk_cell_size(eng, rule, parts):
    want = _num(parts[0] if parts else None)

    def pred(f):
        sz = f.get("size")          # 同上：读不出字号不算通过
        return (sz is not None and want is not None
                and size_match(sz, want)), "实测 %spt" % sz

    return _cell_pred(eng, pred, "WORD表格-单元格字号", want)


@assertion("★WORD表格-单元格BOLD")
def _chk_cell_bold(eng, rule, parts):
    want = _int(parts[0] if parts else 0, 0) != 0

    def pred(f):
        return bool(f["bold"]) == want, "实测 %s" % f["bold"]

    return _cell_pred(eng, pred, "WORD表格-单元格BOLD", want)


@assertion("★WORD表格-单元格文字颜色")
def _chk_cell_text_color(eng, rule, parts):
    code = parts[0] if parts else ""

    def pred(f):
        return _color_match(f["color"], code), "实测 %s" % _fmt_color(f["color"])

    return _cell_pred(eng, pred, "WORD表格-单元格文字颜色", code)


@assertion("WORD表格-单元格水平对齐方式")
def _chk_cell_align(eng, rule, parts):
    want = ALIGN.get(_int(parts[0] if parts else 0, 0))
    cell = _cell_ctx(eng)
    if cell is None:
        return CheckResult(False, "WORD表格-单元格水平对齐方式", want, "文档中没有表格")
    ps = cell._tc.findall(qn("w:p"))
    jc = None
    for p in ps:
        pPr = p.find(qn("w:pPr"))
        j = pPr.find(qn("w:jc")) if pPr is not None else None
        if j is not None and j.get(qn("w:val")):
            jc = j.get(qn("w:val"))
            break
    got = {"left": "left", "center": "center", "right": "right",
           "both": "justify", "distribute": "distribute"}.get(jc)
    return CheckResult(got == want, "WORD表格-单元格水平对齐方式", want or "?",
                       got or "默认（未设置）")


@assertion("WORD表格-单元格填充色")
def _chk_cell_fill(eng, rule, parts):
    code = parts[0] if parts else ""
    cell = _cell_ctx(eng)
    if cell is None:
        return CheckResult(False, "WORD表格-单元格填充色", code, "文档中没有表格")
    tcPr = cell._tc.find(qn("w:tcPr"))
    shd = tcPr.find(qn("w:shd")) if tcPr is not None else None
    got = _hex6(shd.get(qn("w:fill"))) if shd is not None else None
    ok = _color_match(got, code)
    return CheckResult(ok, "WORD表格-单元格填充色", code, "实测 %s" % (got or "无填充"))


@assertion("WORD表格-单元格文字比较")
def _chk_cell_text(eng, rule, parts):
    want = (parts[0] if parts else "").strip()
    cell = _cell_ctx(eng)
    tc = cell._tc if cell is not None else None
    if tc is None:
        t = _table(eng)
        if t is not None:
            tc = _tc_by_text(t, want)
    if tc is None:
        return CheckResult(False, "WORD表格-单元格文字比较", want, "未找到单元格")
    got = _tc_text(tc)
    ok = bool(want) and (got == want or want in got)
    return CheckResult(ok, "WORD表格-单元格文字比较", want, "实测=%s" % (got[:30] or "空"))


@assertion("WORD表格-表格边框粗细")
def _chk_border_w(eng, rule, parts):
    side = BORDER_SIDE.get(_int(parts[0] if parts else 0, 0))
    raw = _num(parts[1] if len(parts) > 1 else 0, 0.0)
    want_pt = raw * 0.125                       # 官方：磅值 / 0.125
    t = _table(eng)
    _ENG_HOLDER[0] = eng
    if t is None:
        return CheckResult(False, "WORD表格-表格边框粗细", "%s %s磅" % (side, want_pt), "无表格")
    el = _border_of(t, side, _cur(eng).get("tc"))
    if el is None:
        return CheckResult(False, "WORD表格-表格边框粗细", "%s %s磅" % (side, want_pt),
                           "该边框未设置")
    sz = _num(el.get(qn("w:sz")))
    got_pt = sz / 8.0 if sz else None                   # w:sz 单位是 1/8 磅
    if got_pt is None:
        return CheckResult(False, "WORD表格-表格边框粗细", "%s %s磅" % (side, want_pt), "无宽度")
    return CheckResult(abs(got_pt - want_pt) <= 0.5, "WORD表格-表格边框粗细",
                       "%s %s磅" % (side, want_pt), "实测 %.2f磅" % got_pt)


@assertion("WORD表格-表格边框颜色")
def _chk_border_color(eng, rule, parts):
    side = BORDER_SIDE.get(_int(parts[0] if parts else 0, 0))
    code = parts[1] if len(parts) > 1 else ""
    t = _table(eng)
    _ENG_HOLDER[0] = eng
    if t is None:
        return CheckResult(False, "WORD表格-表格边框颜色", "%s %s" % (side, code), "无表格")
    el = _border_of(t, side, _cur(eng).get("tc"))
    if el is None:
        return CheckResult(False, "WORD表格-表格边框颜色", "%s %s" % (side, code),
                           "该边框未设置")
    got = _hex6(el.get(qn("w:color")))
    ok = _color_match(got, code)
    return CheckResult(ok, "WORD表格-表格边框颜色", "%s %s" % (side, code),
                       "实测 %s" % (got or "自动"))


# ==========================================================================
# 断言：对象族
# ==========================================================================
@assertion("选定对象")
def _chk_object(eng, rule, parts):
    """作为**断言**时：文档里存在该类型的图框（可选按文字限定）。

    题面若要求**竖排**文本框（cmnt 含"竖排"），命中对象还必须真是竖排——
    默认「绘制文本框」是横排，不能让它白拿这分（0301001 / 030111020 实锤）。
    """
    code = _int(parts[0] if parts else 0, 0)
    txt = parts[1] if len(parts) > 1 else ""
    ctx = _ctx(eng)
    hits = [el for el in _drawings(ctx) if _obj_matches(el, code, txt)]
    if not hits and code == 0 and not txt:
        hits = _drawings(ctx)
    if not hits:
        return CheckResult(False, "选定对象", "类型%s 文字=%s" % (code, txt),
                           _obj_note(ctx, code, txt, hits))
    if _wants_vertical(rule):
        vhits = [el for el in hits if _obj_is_vertical(el)]
        if vhits:
            hits = vhits
        else:
            # 对象在、文字对，但方向是横排 —— 竖排要求没满足，判不过
            return CheckResult(
                False, "选定对象", "竖排 类型%s 文字=%s" % (code, txt),
                "找到 %d 个但均非竖排（用了默认横排文本框）" % len(hits))
    note = _obj_note(ctx, code, txt, hits)
    return CheckResult(bool(hits), "选定对象",
                       ("竖排 " if _wants_vertical(rule) else "")
                       + "类型%s 文字=%s" % (code, txt), note)


def _obj_ctx(eng):
    """对象断言的目标对象：优先"已选中的"，否则全文所有图框。"""
    ctx = _ctx(eng)
    cur = _cur(eng)
    objs = cur.get("objs")
    if objs:
        return objs
    code = cur.get("obj_code") or 0
    txt = cur.get("obj_text") or ""
    hits = [el for el in _drawings(ctx) if _obj_matches(el, code, txt)] if (code or txt) else []
    return hits or _drawings(ctx)


@assertion("对象-绕排方式")
def _chk_wrap(eng, rule, parts):
    want = WRAP.get(_int(parts[0] if parts else 0, 0))
    objs = _obj_ctx(eng)
    if not objs:
        return CheckResult(False, "对象-绕排方式", want, "文档中没有图框对象")
    got = [_obj_wrap(el) for el in objs]
    ok = want in got
    return CheckResult(ok, "对象-绕排方式", want, "实测 %s" % (got[:2] or ["嵌入型"]))


@assertion("对象-边框颜色")
def _chk_obj_line(eng, rule, parts):
    code = parts[0] if parts else ""
    objs = _obj_ctx(eng)
    if not objs:
        return CheckResult(False, "对象-边框颜色", code, "文档中没有图框对象")
    gots = [_obj_color(el, "line") for el in objs]
    ok = any(_color_match(g, code) for g in gots)
    return CheckResult(ok, "对象-边框颜色", code, "实测 %s" % (gots[:2] or ["无边框"]))


@assertion("对象-填充色")
def _chk_obj_fill(eng, rule, parts):
    code = parts[0] if parts else ""
    objs = _obj_ctx(eng)
    if not objs:
        return CheckResult(False, "对象-填充色", code, "文档中没有图框对象")
    gots = [_obj_color(el, "fill") for el in objs]
    ok = any(_color_match(g, code) for g in gots)
    return CheckResult(ok, "对象-填充色", code, "实测 %s" % (gots[:2] or ["无填充"]))


def _chk_obj_size(eng, rule, parts, which, label):
    want = _num(parts[0] if parts else None)
    objs = _obj_ctx(eng)
    if not objs:
        return CheckResult(False, label, want, "文档中没有图框对象")
    gots = []
    for el in objs:
        w, h = _obj_extent(el)
        got = w if which == "w" else h
        if got is not None:
            gots.append(round(got, 2))
    if not gots:
        return CheckResult(False, label, want, "对象没有尺寸信息")
    ok = want is not None and any(abs(g - want) <= 0.3 for g in gots)
    return CheckResult(ok, label, "%scm" % want, "实测 %s" % gots[:3])


@assertion("对象-高度")
def _chk_obj_h(eng, rule, parts):
    return _chk_obj_size(eng, rule, parts, "h", "对象-高度")


@assertion("对象-宽度")
def _chk_obj_w(eng, rule, parts):
    return _chk_obj_size(eng, rule, parts, "w", "对象-宽度")
