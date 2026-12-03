# -*- coding: utf-8 -*-
"""Excel 判分算子：由官方 ``rule`` 表的属性驱动（7.0 第二批）。

每个算子接收 ``(eng, rule, parts)``：``parts`` 是 ``rule_para`` 按 ``prop_para``
规格切好的参数列表。算子只读文档状态，不修改任何文件。

本模块**不导入 ruleengine**（避免循环导入）：自己用同名装饰器把算子登记进
``SELECTORS`` / ``ASSERTS`` 两个字典，由 ``ruleengine`` 在导入时合并。
"""
import re

from openpyxl.utils import get_column_letter, range_boundaries

from . import xlpalette
from .common import CheckResult, norm_color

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
# 通用工具
# --------------------------------------------------------------------------
def _ctx(eng):
    d = eng.doc()
    if d is None:
        raise RuntimeError(getattr(eng, "_doc_error", "") or "无法打开工作簿")
    return d


def _find_sheet(wb, name):
    """按 Excel 的规则找表：**名称不区分大小写**。

    官方参数里就出现过 ``'sheet1'`` 而实际表名是 ``Sheet1`` 的情况；
    若按 Python 的区分大小写去比，会退化成"第一张表"，
    万一目标不是第一张就会判错整道题。
    """
    if not name:
        return None
    want = str(name).strip().strip("'").strip('"')
    if not want:
        return None
    if want in wb.sheetnames:
        return want
    low = want.lower()
    for s in wb.sheetnames:
        if s.lower() == low:
            return s
    return None


def _sheetpair(eng, sname=None):
    """返回 (ctx, ws, wsv)。工作表名：参数 → 当前选定 → 第一张。"""
    ctx = _ctx(eng)
    nm = _find_sheet(ctx.wb, sname or eng.sel.get("sheet"))
    if not nm:
        nm = ctx.wb.sheetnames[0]
    return ctx, ctx.wb[nm], ctx.wbv[nm]


def _split_sheet(text):
    """``收费表!A2:G11`` → ("收费表", "A2:G11")；顺带归一化全角标点。"""
    t = (text or "").strip()
    for a, b in (("！", "!"), ("：", ":"), ("，", ","), ("（", "("), ("）", ")")):
        t = t.replace(a, b)
    if "!" in t:
        s, r = t.split("!", 1)
        return s.strip().strip("'").strip('"'), r.strip()
    return None, t


def _bounds(rng):
    """``A2:G11`` → (r1, c1, r2, c2)，行列都已归一（1 起）。"""
    try:
        c1, r1, c2, r2 = range_boundaries(rng)
    except Exception:
        return None
    if None in (c1, r1, c2, r2):
        return None
    return (min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))


def _int(v, default=None):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


# --------------------------------------------------------------------------
# 颜色
# --------------------------------------------------------------------------
def _hex_of(color, theme=None, auto_none=True):
    """把 openpyxl 的 Color 统一取成 RRGGBB（不做色名归类）。

    读取文件时必须用 OOXML/ECMA 的索引表（``common.INDEXED_COLORS``），
    不能沿用官方参数的 VBA 索引——两者编号不同。

    ``auto_none``：``00000000`` 既可能是"自动/无颜色"，也可能是**纯黑**。
    字体色按"自动"处理（返回 None）；填充色传 False，交给调用方先看
    ``fill_type`` 再判断是否真的没有填充。
    """
    from .common import INDEXED_COLORS, THEME_INDEX_COLORS
    if color is None:
        return None
    t = getattr(color, "type", None)
    rgb = getattr(color, "rgb", None)
    if t == "rgb" or (t is None and isinstance(rgb, str) and rgb):
        raw = str(rgb or "").upper().lstrip("#")
        if not raw:
            return None
        if len(raw) == 8:
            if raw == "00000000":
                return None if auto_none else "000000"
            raw = raw[2:]
        return raw if len(raw) == 6 else None
    if t == "theme":
        idx = _int(getattr(color, "theme", None))
        h = (theme or {}).get(idx) or THEME_INDEX_COLORS.get(idx)
        return str(h).upper() if h else None
    if t == "indexed":
        idx = _int(getattr(color, "indexed", None))
        h = INDEXED_COLORS.get(idx)
        return str(h).upper() if h else None
    return None


def _fill_hex(ctx, cell):
    try:
        fill = cell.fill
        if fill is None or fill.fill_type is None:
            return None
        h = _hex_of(getattr(fill, "fgColor", None), ctx.theme_colors, auto_none=False)
        if h:
            return h
        return _hex_of(getattr(fill, "bgColor", None), ctx.theme_colors, auto_none=False)
    except Exception:
        return None


def _font_hex(ctx, cell):
    try:
        return _hex_of(getattr(cell.font, "color", None), ctx.theme_colors)
    except Exception:
        return None


def _color_hit(actual_hex, want_text):
    """颜色是否命中官方参数。

    官方参数是 VBA ``ColorIndex``（见 xlpalette 的说明），而文件里可能是
    RGB / 主题色 / ECMA 索引色，所以先把实际颜色化成 RGB 再比：
    ① RGB 完全一致；② 色名族一致（同色系不同深浅也算，避免"做对判错"）。
    """
    kind, val = xlpalette.parse_want(want_text)
    if kind is None:
        return False, "颜色参数无法解析：%r" % (want_text,)
    if kind == "rgb":
        return (actual_hex == val.upper()), "应为 #%s" % val
    exp = xlpalette.index_rgb(val)
    name = xlpalette.INDEX_NAMES.get(val)
    label = "#%s%s" % (exp or "?", ("（%s）" % name) if name else "")
    if not actual_hex:
        return False, "应为 %s，实际无填充/无色" % label
    if exp and actual_hex.upper() == exp:
        return True, label
    ne, na = norm_color(exp), norm_color(actual_hex)
    if ne and na and ne == na:
        return True, "%s（同色系 %s）" % (label, actual_hex)
    return False, "应为 %s，实际 #%s" % (label, actual_hex)


# --------------------------------------------------------------------------
# 公式：规范化 / 实例化 / 求值 / 等价判定
# --------------------------------------------------------------------------
def _clean(f):
    s = str(f if f is not None else "").upper()
    for a, b in (("（", "("), ("）", ")"), ("，", ","), ("：", ":")):
        s = s.replace(a, b)
    s = s.replace("$", "")
    return re.sub(r"\s+", "", s)


def _strip_eq(s):
    return s[1:] if s.startswith("=") else s


def _instantiate(tpl, mode, row, col):
    """把模板里的 ``?`` 换成行号（mode=row）或列字母（mode=col）。"""
    clean = _clean(tpl)
    if mode == "row":
        return re.sub(r"\?", str(row), clean)
    return re.sub(r"\?", get_column_letter(col), clean)


_REF = re.compile(r"([A-Z]{1,3})([0-9]{1,7})(?::([A-Z]{1,3})([0-9]{1,7}))?")


def _cell_num(ws, wsv, ref):
    try:
        v = _num(ws[ref].value)
        if v is None:
            v = _num(wsv[ref].value)
        return v
    except Exception:
        return None


def _range_nums(ws, wsv, a, b):
    try:
        c1, r1, c2, r2 = range_boundaries("%s:%s" % (a, b))
    except Exception:
        return []
    out = []
    for r in range(min(r1, r2), max(r1, r2) + 1):
        for c in range(min(c1, c2), max(c1, c2) + 1):
            v = _num(ws.cell(row=r, column=c).value)
            if v is None:
                v = _num(wsv.cell(row=r, column=c).value)
            out.append(v)
    return out


def _flat(args):
    out = []
    for a in args:
        if isinstance(a, (list, tuple)):
            out.extend(_flat(a))
        elif a is not None:
            out.append(a)
    return out


def _sum(*a):
    v = _flat(a)
    return sum(v) if v else None


def _avg(*a):
    v = _flat(a)
    return (sum(v) / len(v)) if v else None


def _min(*a):
    v = _flat(a)
    return min(v) if v else None


def _max(*a):
    v = _flat(a)
    return max(v) if v else None


def _count(*a):
    return len(_flat(a))


_FUNCS = {"SUM": _sum, "AVERAGE": _avg, "MIN": _min, "MAX": _max,
          "COUNT": _count, "ABS": abs, "ROUND": round, "INT": int}
_FN_NAMES = sorted(_FUNCS, key=len, reverse=True)


def _safe_expr(s):
    """求值前把关：去掉已知函数名后，只允许数字与运算符。"""
    for fn in _FN_NAMES:
        s = s.replace(fn, "")
    s = s.replace("None", "")
    return re.match(r"^[0-9\.\+\-\*\/\(\),\[\] ]*$", s) is not None


def _eval(formula, ws, wsv):
    """尽力求值：单元格/区域引用 + 四则运算 + SUM/AVERAGE/MIN/MAX/COUNT/ABS/ROUND。

    求不出来返回 None（不抛异常）——求不出来只影响"等价判定"的兜底路径。
    """
    expr = _strip_eq(_clean(formula))

    def rep(m):
        a, b, c, d = m.group(1) + m.group(2), None, m.group(3), m.group(4)
        if m.group(3):
            vals = _range_nums(ws, wsv, a, c + d)
            return "[" + ",".join("None" if v is None else repr(v) for v in vals) + "]"
        v = _cell_num(ws, wsv, a)
        return "None" if v is None else repr(v)

    try:
        s = _REF.sub(rep, expr)
    except Exception:
        return None
    if not _safe_expr(s):
        return None
    try:
        r = eval(s, {"__builtins__": {}, "None": None, **_FUNCS})  # noqa: S307
        return None if r is None else float(r)
    except Exception:
        return None


def _equivalent(student, expect, ws, wsv):
    """学生公式与标准公式是否等价。"""
    s, e = _strip_eq(_clean(student)), _strip_eq(_clean(expect))
    if s == e:
        return True, "公式一致"
    v1, v2 = _eval(s, ws, wsv), _eval(e, ws, wsv)
    if v1 is not None and v2 is not None and abs(v1 - v2) <= 0.02:
        return True, "公式等价（结果 %.6g 相同）" % v1
    return False, ""


# --------------------------------------------------------------------------
# 工作表
# --------------------------------------------------------------------------
@selector("EXCEL表格-选择SHEET")
def _sel_sheet(eng, rule, parts):
    """选定工作表（``rule_pnt == 0`` 时它只是把上下文指到某张表）。"""
    nm = (parts[0] if parts else "").strip()
    eng.sel["sheet"] = nm
    try:
        return _find_sheet(_ctx(eng).wb, nm) is not None
    except Exception:
        return False


@assertion("EXCEL表格-选择SHEET")
def _chk_sheet(eng, rule, parts):
    """计分形态：工作簿里**存在**这张工作表。

    题面多为"将 Sheet1 重命名为 XX"，官方 hence 用"存在名为 XX 的表"作为
    重命名成功的判据。
    """
    nm = (parts[0] if parts else "").strip()
    ctx = _ctx(eng)
    names = ctx.wb.sheetnames
    real = _find_sheet(ctx.wb, nm)
    ok = real is not None
    if ok:
        eng.sel["sheet"] = real          # 后续规则跟着这张表走（用规范名）
    return CheckResult(ok, "选择SHEET", nm, "、".join(names),
                       "" if ok else "工作簿里没有名为「%s」的工作表"
                       "（题面多半要求把某张表重命名成它）" % nm)


# --------------------------------------------------------------------------
# 公式题
# --------------------------------------------------------------------------
def _formula_run(eng, parts, mode):
    """公式题的公共流程：一段连续的单元格（同列向下 / 同行向右）。

    参数：``基准行 // 基准列 // 公式模板 // 待检查单元格数 // 源数据起始行(列)号``
    """
    if len(parts) < 3:
        return CheckResult(False, "公式", "", "", "参数不足：%r" % (parts,))
    row, col = _int(parts[0]), _int(parts[1])
    if not row or not col:
        return CheckResult(False, "公式", "", "", "行列号无法解析：%r" % (parts[:2],))
    tpl = parts[2]
    count = _int(parts[3], 1) if len(parts) > 3 and str(parts[3]).strip() else 1
    start = _int(parts[4], 0) if len(parts) > 4 and str(parts[4]).strip() else 0
    count = max(count or 1, 1)

    _, ws, wsv = _sheetpair(eng, None)
    hits, lines = 0, []
    first_bad = ""
    for i in range(count):
        if mode == "row":
            r, c = row + i, col
            src = (start + i) if start else r
        else:
            r, c = row, col + i
            src = (start + i) if start else c
        cell, vcell = ws.cell(row=r, column=c), wsv.cell(row=r, column=c)
        expect = _instantiate(tpl, mode, src, src)
        addr = "%s%d" % (get_column_letter(c), r)
        got = cell.value
        if got is None or (isinstance(got, str) and not got.strip()):
            ok, why = False, "未填公式"
        elif isinstance(got, str) and got.startswith("="):
            ok, why = _equivalent(got, expect, ws, wsv)
        else:
            # 学生直接算了数值填进去：与标准公式的结果比对
            want, val = _eval(expect, ws, wsv), _num(vcell.value)
            ok = (want is not None and val is not None and abs(want - val) <= 0.02)
            why = "直接填值，与公式结果一致" if ok else ""
        hits += 1 if ok else 0
        if not ok and not first_bad:
            first_bad = "%s=%r（应为 %s）" % (addr, got, expect)
        if ok and why and len(lines) < 1:
            lines.append("%s %s" % (addr, why))
    ok = hits == count
    detail = "%d/%d 个单元格正确" % (hits, count)
    if first_bad:
        detail += "；首个不符：" + first_bad
    elif lines:
        detail += "；" + lines[0]
    return CheckResult(ok, "公式计算", "标准公式 %s（%d 个单元格）" % (tpl, count), detail)


@assertion("EXCEL表格-单元格计算公式-等价比较")
def _chk_cell_formula(eng, rule, parts):
    return _formula_run(eng, parts, "row")


@assertion("EXCEL表格-行计算公式计算")
def _chk_row_formula(eng, rule, parts):
    return _formula_run(eng, parts, "col")


# --------------------------------------------------------------------------
# 区域格式
# --------------------------------------------------------------------------
# 官方边框序号 → openpyxl 属性名
_BORDER_SIDE = {7: "left", 8: "top", 9: "bottom", 10: "right"}
# 官方线型 → 可接受的 openpyxl 样式集合（同一族的粗细都认，避免"做对判错"）
_LINE_STYLES = {
    1: {"thin", "hair", "medium"},          # 单线
    -4119: {"double"},                      # 双线
    -4142: {None},                          # 无边线
    -4115: {"dashed", "mediumDashed", "dashDot"},   # 虚线
    -4118: {"dotted"},                      # 点线
    2: {"thick"},
    13: {"slantDashDot"},
}
_LINE_NAME = {1: "单线", -4119: "双线", -4142: "无边线", -4115: "虚线",
              -4118: "点线", 2: "粗线", 13: "斜点划线"}


def _side_style(cell, side):
    try:
        bd = cell.border
        if side in ("diagonalDown", "diagonalUp"):
            flag = getattr(bd, side, None)
            if not flag:
                return None
            return getattr(getattr(bd, "diagonal", None), "style", None)
        return getattr(getattr(bd, side, None), "style", None)
    except Exception:
        return None


def _border_checks(ws, b, idx):
    """返回 [(说明, [(cell, 属性名)…])…]；每组内任一命中即算该处通过。"""
    r1, c1, r2, c2 = b
    out = []
    if idx in _BORDER_SIDE:
        side = _BORDER_SIDE[idx]
        if idx == 7:
            for r in range(r1, r2 + 1):
                out.append(("第%d行左边线" % r, [(ws.cell(row=r, column=c1), "left")]))
        elif idx == 10:
            for r in range(r1, r2 + 1):
                out.append(("第%d行右边线" % r, [(ws.cell(row=r, column=c2), "right")]))
        elif idx == 8:
            for c in range(c1, c2 + 1):
                out.append(("%s列上边线" % get_column_letter(c),
                            [(ws.cell(row=r1, column=c), "top")]))
        else:
            for c in range(c1, c2 + 1):
                out.append(("%s列下边线" % get_column_letter(c),
                            [(ws.cell(row=r2, column=c), "bottom")]))
    elif idx == 11:                      # 内部垂直线：两侧写哪边都算
        for r in range(r1, r2 + 1):
            for c in range(c1 + 1, c2 + 1):
                out.append(("第%d行 %s|%s 之间的竖线" % (
                    r, get_column_letter(c - 1), get_column_letter(c)),
                    [(ws.cell(row=r, column=c), "left"),
                     (ws.cell(row=r, column=c - 1), "right")]))
    elif idx == 12:                      # 内部水平线
        for c in range(c1, c2 + 1):
            for r in range(r1 + 1, r2 + 1):
                out.append(("第%d|%d 行 %s列之间的横线" % (
                    r - 1, r, get_column_letter(c)),
                    [(ws.cell(row=r, column=c), "top"),
                     (ws.cell(row=r - 1, column=c), "bottom")]))
    elif idx in (5, 6):
        side = "diagonalDown" if idx == 5 else "diagonalUp"
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                out.append(("%s%d 斜线" % (get_column_letter(c), r),
                            [(ws.cell(row=r, column=c), side)]))
    return out


@assertion("EXCEL表格-区域-边框线型")
def _chk_border(eng, rule, parts):
    if len(parts) < 3:
        return CheckResult(False, "区域边框", "", "", "参数不足：%r" % (parts,))
    sname, rng = _split_sheet(parts[0])
    idx, style = _int(parts[1]), _int(parts[2])
    if idx is None or style is None:
        return CheckResult(False, "区域边框", "", "", "参数无法解析：%r" % (parts[1:3],))
    b = _bounds(rng)
    if b is None:
        return CheckResult(False, "区域边框", rng, "", "区域无法解析")
    _, ws, _ = _sheetpair(eng, sname)
    checks = _border_checks(ws, b, idx)
    if not checks:
        return CheckResult(False, "区域边框", rng, "",
                           "未实现的边框序号 %s（支持 5-12）" % idx)
    want = _LINE_STYLES.get(style, {str(style)})
    hits, bad = 0, []
    for label, cands in checks:
        ok = False
        for cell, side in cands:
            st = _side_style(cell, side)
            if st is None and want == {None}:
                ok = True
            elif st in want:
                ok = True
            if ok:
                break
        if ok:
            hits += 1
        elif len(bad) < 2:
            got = _side_style(cands[0][0], cands[0][1])
            bad.append("%s 实际 %s" % (label, got or "无边线"))
    ok = hits == len(checks)
    return CheckResult(
        ok, "区域边框",
        "%s 的 %s 为%s" % (rng, {7: "左边线", 8: "上边线", 9: "下边线", 10: "右边线",
                              11: "内部垂直线", 12: "内部水平线", 5: "下斜线",
                              6: "上斜线"}.get(idx, idx),
                           _LINE_NAME.get(style, style)),
        "%d/%d 处正确%s" % (hits, len(checks),
                          ("；" + "；".join(bad)) if bad else ""))


_ALIGN = {-4131: {"left"}, -4108: {"center"}, -4152: {"right"}, 5: {"fill"},
          -4130: {"justify", "distributed"}, 7: {"centerContinuous"}}
_ALIGN_NAME = {-4131: "居左", -4108: "居中", -4152: "靠右", 5: "填充",
               -4130: "两端对齐", 7: "跨列置中"}


@assertion("EXCEL表格-区域-水平对齐方式")
def _chk_align(eng, rule, parts):
    if len(parts) < 2:
        return CheckResult(False, "水平对齐", "", "", "参数不足：%r" % (parts,))
    sname, rng = _split_sheet(parts[0])
    code = _int(parts[1])
    b = _bounds(rng)
    if b is None:
        return CheckResult(False, "水平对齐", rng, "", "区域无法解析")
    _, ws, _ = _sheetpair(eng, sname)
    r1, c1, r2, c2 = b
    total = hits = 0
    got = set()
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            total += 1
            st = getattr(ws.cell(row=r, column=c).alignment, "horizontal", None)
            got.add(st)
            if st in _ALIGN.get(code, {str(code)}):
                hits += 1
    ok = total > 0 and hits == total
    return CheckResult(ok, "区域水平对齐",
                       "%s 为%s" % (rng, _ALIGN_NAME.get(code, code)),
                       "%d/%d 个单元格正确；实际 %s"
                       % (hits, total, "、".join(str(x) for x in sorted(
                           got, key=lambda v: str(v)))))


def _merged_cover(ws, b):
    """覆盖该区域（或与之相交）的合并区域。"""
    r1, c1, r2, c2 = b
    covered, intersect = "", ""
    for mr in ws.merged_cells.ranges:
        if mr.min_row <= r2 and mr.max_row >= r1 and mr.min_col <= c2 and mr.max_col >= c1:
            if not intersect:
                intersect = str(mr)
            if (mr.min_row <= r1 and mr.min_col <= c1
                    and mr.max_row >= r2 and mr.max_col >= c2):
                covered = str(mr)
    return covered, intersect


@assertion("EXCEL表格-区域-合并否")
def _chk_merge(eng, rule, parts):
    if len(parts) < 2:
        return CheckResult(False, "区域合并", "", "", "参数不足：%r" % (parts,))
    sname, rng = _split_sheet(parts[0])
    want = str(parts[1]).strip().upper() in ("YES", "Y", "TRUE", "1", "是")
    b = _bounds(rng)
    if b is None:
        return CheckResult(False, "区域合并", rng, "", "区域无法解析")
    _, ws, _ = _sheetpair(eng, sname)
    covered, intersect = _merged_cover(ws, b)
    if want:
        ok = bool(covered)
        detail = ("已合并为 %s" % covered) if ok else (
            "未合并（相交的合并区域：%s）" % intersect if intersect else "未合并")
    else:
        ok = not intersect
        detail = "未合并" if ok else "已合并为 %s" % intersect
    return CheckResult(ok, "区域合并", "%s 应%s合并" % (rng, "" if want else "不"),
                       detail)


# --------------------------------------------------------------------------
# 单元格 / 区域 颜色与字体
# --------------------------------------------------------------------------
@assertion("EXCEL表格-单元格填充色")
def _chk_cell_fill(eng, rule, parts):
    row, col, want = _int(parts[0] if parts else None), _int(
        parts[1] if len(parts) > 1 else None), (parts[2] if len(parts) > 2 else "")
    if not row or not col:
        return CheckResult(False, "单元格填充色", "", "", "参数不足：%r" % (parts,))
    ctx, ws, _ = _sheetpair(eng, None)
    cell = ws.cell(row=row, column=col)
    h = _fill_hex(ctx, cell)
    ok, note = _color_hit(h, want)
    addr = "%s%d" % (get_column_letter(col), row)
    return CheckResult(ok, "单元格填充色", "%s 填充 %s" % (addr, note),
                       "#%s" % h if h else "无填充")


@assertion("EXCEL表格-区域填充色")
def _chk_range_fill(eng, rule, parts):
    if len(parts) < 2:
        return CheckResult(False, "区域填充色", "", "", "参数不足：%r" % (parts,))
    sname, rng = _split_sheet(parts[0])
    want = parts[1]
    b = _bounds(rng)
    if b is None:
        return CheckResult(False, "区域填充色", rng, "", "区域无法解析")
    ctx, ws, _ = _sheetpair(eng, sname)
    r1, c1, r2, c2 = b
    total = hits = 0
    note, sample = "", None
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            total += 1
            h = _fill_hex(ctx, ws.cell(row=r, column=c))
            ok, note = _color_hit(h, want)
            if ok:
                hits += 1
            elif sample is None:
                sample = "%s%d=#%s" % (get_column_letter(c), r, h or "无填充")
    ok = total > 0 and hits == total
    detail = "%d/%d 个单元格正确" % (hits, total)
    if sample:
        detail += "；不符示例 %s" % sample
    return CheckResult(ok, "区域填充色", "%s 填充 %s" % (rng, note), detail)


@assertion("EXCEL表格-单元格颜色")
def _chk_cell_font_color(eng, rule, parts):
    row, col, want = _int(parts[0] if parts else None), _int(
        parts[1] if len(parts) > 1 else None), (parts[2] if len(parts) > 2 else "")
    if not row or not col:
        return CheckResult(False, "单元格颜色", "", "", "参数不足：%r" % (parts,))
    ctx, ws, _ = _sheetpair(eng, None)
    h = _font_hex(ctx, ws.cell(row=row, column=col))
    ok, note = _color_hit(h, want)
    addr = "%s%d" % (get_column_letter(col), row)
    return CheckResult(ok, "单元格文字颜色", "%s 文字 %s" % (addr, note),
                       "#%s" % h if h else "默认色")


_FONT_ALIAS = {"simsun": "宋体", "nsimsun": "新宋体", "simhei": "黑体",
               "simkai": "楷体", "kaiti": "楷体", "fangsong": "仿宋",
               "microsoftyahei": "微软雅黑", "msyh": "微软雅黑",
               "microsoftyaheiui": "微软雅黑", "simfang": "仿宋",
               "timesnewroman": "times new roman", "arial": "arial"}


def _norm_font(name):
    n = re.sub(r"[\s'\"]+", "", str(name or "")).lower()
    return _FONT_ALIAS.get(n, n)


@assertion("EXCEL表格-单元格字号")
def _chk_cell_size(eng, rule, parts):
    row, col = _int(parts[0] if parts else None), _int(
        parts[1] if len(parts) > 1 else None)
    want = None
    try:
        want = float(str(parts[2]).strip())
    except Exception:
        pass
    if not row or not col or want is None:
        return CheckResult(False, "单元格字号", "", "", "参数不足：%r" % (parts,))
    _, ws, _ = _sheetpair(eng, None)
    sz = getattr(ws.cell(row=row, column=col).font, "size", None)
    addr = "%s%d" % (get_column_letter(col), row)
    try:
        ok = sz is not None and abs(float(sz) - want) <= 0.6
    except Exception:
        ok = False
    return CheckResult(ok, "单元格字号", "%s 为 %g 磅" % (addr, want),
                       ("%g 磅" % float(sz)) if sz is not None else "未设置")


@assertion("EXCEL表格-单元格字体")
def _chk_cell_font(eng, rule, parts):
    row, col = _int(parts[0] if parts else None), _int(
        parts[1] if len(parts) > 1 else None)
    want = (parts[2] if len(parts) > 2 else "").strip()
    if not row or not col or not want:
        return CheckResult(False, "单元格字体", "", "", "参数不足：%r" % (parts,))
    _, ws, _ = _sheetpair(eng, None)
    got = getattr(ws.cell(row=row, column=col).font, "name", None)
    addr = "%s%d" % (get_column_letter(col), row)
    ok = bool(got) and _norm_font(got) == _norm_font(want)
    return CheckResult(ok, "单元格字体", "%s 字体 %s" % (addr, want),
                       str(got) if got else "未设置")


@assertion("EXCEL表格-单元格文字")
def _chk_cell_text(eng, rule, parts):
    row, col = _int(parts[0] if parts else None), _int(
        parts[1] if len(parts) > 1 else None)
    want = (parts[2] if len(parts) > 2 else "")
    if not row or not col or want == "":
        return CheckResult(False, "单元格文字", "", "", "参数不足：%r" % (parts,))
    _, ws, _ = _sheetpair(eng, None)
    v = ws.cell(row=row, column=col).value
    got = "" if v is None else str(v)
    addr = "%s%d" % (get_column_letter(col), row)
    ok = got.strip() == want.strip()
    if not ok:                      # 全角/半角空格差异不该扣分
        ok = re.sub(r"\s+", "", got) == re.sub(r"\s+", "", want)
    return CheckResult(ok, "单元格文字", "%s = %r" % (addr, want), repr(got))
