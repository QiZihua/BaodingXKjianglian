# -*- coding: utf-8 -*-
"""Excel(xlsx) 判分算子。

要点：
- 同时加载两份工作簿：data_only=False 读公式，data_only=True 读缓存值。
  学生写公式或直接填数都算对（与主流考试系统一致）；
- 目标列用"表头文字"定位，不依赖题目给出的单元格区域（题目经常不给区域）；
- 数值比较容差 0.01。
"""
import re
from openpyxl import load_workbook
from .common import (CheckResult, size_match, num_match,
                     ratio_ok, THEME_COLOR, color_from_theme_or_index)

KEY_WORDS = ["总计", "合计", "总分", "平均分", "平均得分", "平均降水量", "平均", "最高分",
             "最低气温", "最少天数", "总雾霾天数", "小计", "实发工资", "剩余数量",
             "总价", "不良率", "自然增长率"]

# 行标签列：这些表头下的数据是"标识"而不是"被统计的量"，行汇总时不参与
LABEL_HEADERS = ("学号", "序号", "编号", "姓名", "名称", "性别", "班级",
                 "日期", "时间", "单位", "项目", "科目", "排名")


# clrScheme 顺序即主题色索引：dk1 lt1 dk2 lt2 accent1..accent6 hlink folHlink
_THEME_ORDER = ["dk1", "lt1", "dk2", "lt2",
                "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
                "hlink", "folHlink"]


class ExcelCtx:
    def __init__(self, path, original_path=None):
        self.path = path
        self.wb = load_workbook(path, data_only=False)
        self.wbv = load_workbook(path, data_only=True)
        self.orig = load_workbook(original_path) if original_path else None
        self.theme_colors = self._load_theme_colors()

    def _load_theme_colors(self):
        """解析文档自带主题色板。

        同一主题索引在不同主题下颜色不同（Office 2007 的 accent2 是红 C0504D，
        Office 2013+ 的 accent2 是橙 ED7D31），必须按文档主题解析才不会判错。
        """
        try:
            data = getattr(self.wb, "loaded_theme", None)
            if data is None:
                return {}
            if isinstance(data, bytes):
                data = data.decode("utf-8", "ignore")
            m = re.search(r"<a:clrScheme.*?</a:clrScheme>", data, re.S)
            if not m:
                return {}
            frag = m.group(0)
            out = {}
            for i, key in enumerate(_THEME_ORDER):
                mm = re.search(
                    r'<a:%s>\s*<a:(?:srgbClr val="([0-9A-Fa-f]{6})"'
                    r'|sysClr[^>]*lastClr="([0-9A-Fa-f]{6})")' % key, frag)
                if mm:
                    out[i] = mm.group(1) or mm.group(2)
            return out
        except Exception:
            return {}

    def sheet(self, name=None):
        if name and name in self.wb.sheetnames:
            return self.wb[name]
        return self.wb[self.wb.sheetnames[0]]

    def sheetv(self, name=None):
        if name and name in self.wbv.sheetnames:
            return self.wbv[name]
        return self.wbv[self.wbv.sheetnames[0]]


def cell_color(cell, theme=None):
    """单元格底色。兼容 Office/WPS 的 rgb / 主题色 / 索引色三种写法。"""
    try:
        fill = cell.fill
        if fill is None or fill.fill_type is None:
            return None
        got = color_from_theme_or_index(getattr(fill, "fgColor", None), theme)
        if got:
            return got
        # 少数填充把颜色写在 bgColor（图案填充/兼容模式）
        return color_from_theme_or_index(getattr(fill, "bgColor", None), theme)
    except Exception:
        return None


def cell_font_color(cell, theme=None):
    try:
        c = cell.font.color
        if c is None:
            return None
        return color_from_theme_or_index(c, theme)
    except Exception:
        return None


def _header_candidates(text):
    out = [text]
    # 去掉末尾通用名词（雾霾天数/平均分/总分…），保留年份/科目等区分词，
    # 避免把"2013年雾霾天数"退化成"雾霾天数"而误命中结果列"六年雾霾减少天数"。
    for suf in ("雾霾天数", "天數", "平均分", "总分", "合计", "总计",
                "降水量", "增长率", "得分", "气温"):
        if text.endswith(suf) and len(text) > len(suf):
            t2 = text[: -len(suf)]
            if t2 not in out:
                out.append(t2)
    if "的" in text:
        s = text.split("的")[-1]
        if s not in out:
            out.append(s)
    for k in KEY_WORDS:
        if k in text and k not in out:
            out.append(k)
    seen, res = set(), []
    for o in out:
        o = o.strip()
        if o and o not in seen:
            seen.add(o)
            res.append(o)
    return res


def find_col(ws, col_header, max_header_row=6):
    """按表头文字找列，返回 (列索引1-based, 表头行号)。

    一个关键词可能同时命中标题行（如"…人口自然增长率统计表"含"自然增长率"）
    和真正的表头行。这里优先选"表头稠密行"（该行非空单元格最多的行），
    避开只有单个标题的标题行；同分则取行号最小者。
    """
    if not col_header:
        return None, None
    matches = []
    for cand in _header_candidates(col_header):
        for row in ws.iter_rows(min_row=1, max_row=min(max_header_row, ws.max_row)):
            for cell in row:
                v = cell.value
                if v is None:
                    continue
                if cand in str(v):
                    matches.append((cell.column, cell.row))
    if not matches:
        return None, None
    def _score(m):
        col, row = m
        density = sum(1 for c in ws[row] if c.value not in (None, ""))
        return (density, -row)          # 稠密行优先；并列取行号小
    return max(matches, key=_score)


def data_rows(ws, header_row):
    rows = []
    for r in range(header_row + 1, ws.max_row + 1):
        vals = [c.value for c in ws[r]]
        if all(v is None or str(v).strip() == "" for v in vals):
            break
        rows.append(r)
    return rows


def _apply(func, nums):
    if not nums:
        return None
    if func == "SUM":
        return sum(nums)
    if func == "AVERAGE":
        return sum(nums) / len(nums)
    if func == "MIN":
        return min(nums)
    if func == "MAX":
        return max(nums)
    return None


def check_rename_sheet(ctx, c):
    names = ctx.wb.sheetnames
    ok = c.get("to") in names and (c.get("from") is None or c["from"] not in names)
    return CheckResult(ok, "excel.rename_sheet", c.get("to"), "、".join(names))


def check_col_width(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    from openpyxl.utils import get_column_letter
    letter = get_column_letter(c.get("col", 1))
    dim = ws.column_dimensions.get(letter)
    actual = dim.width if dim else None
    ok = actual is not None and abs(actual - c.get("width", 0)) <= 0.6
    return CheckResult(ok, "excel.col_width", f"第{letter}列宽{c.get('width')}",
                       f"实际{actual}")


def _parse_expr(expr):
    """'剩余数量=进货数量- 卖出数量' → (目标列, [(op, 操作数)])。
    题面常使用全角符号：＝（赋值）、—/－/–（减号），这里先归一化再解析。"""
    if expr is None:
        return None, []
    expr = expr.replace("＝", "=")
    if "=" not in expr:
        return None, []
    target, right = expr.split("=", 1)
    right = right.replace("—", "-").replace("–", "-").replace("－", "-").replace("−", "-")
    tokens = [t.strip() for t in re.split(r"([+\-*/×÷])", right) if t.strip()]
    ops, operands = [], []
    for t in tokens:
        if t in "+-*/×÷":
            ops.append(t.replace("×", "*").replace("÷", "/"))
        else:
            operands.append(("const" if re.match(r"^[\d.]+$", t) else "col", t))
    return target.strip(), list(zip(ops, operands[1:])) if operands else []


def check_formula(ctx, c):
    ws, wsv = ctx.sheet(c.get("sheet")), ctx.sheetv(c.get("sheet"))
    target, steps = _parse_expr(c.get("expr", ""))
    col, hrow = find_col(ws, c.get("col_header") or target)
    if col is None:
        return CheckResult(False, "excel.formula", c.get("expr"), "未找到目标列")
    rows = data_rows(ws, hrow)
    if not rows:
        return CheckResult(False, "excel.formula", c.get("expr"), "无数据行")
    cols = {}
    for op, (kind, name) in steps:
        if kind == "col":
            cidx, _ = find_col(ws, name)
            cols[name] = cidx
    hit, total, sample = 0, 0, ""
    for r in rows:
        total += 1
        ok = False
        fcell = ws.cell(row=r, column=col)
        vcell = wsv.cell(row=r, column=col)
        # 1) 公式判定
        fv = fcell.value
        if isinstance(fv, str) and fv.startswith("="):
            refs = set(re.findall(r"([A-Z]{1,2})\d+", fv))
            want = set()
            for name, cidx in cols.items():
                if cidx:
                    from openpyxl.utils import get_column_letter
                    want.add(get_column_letter(cidx))
            if want and (refs & want) == want:
                ok = True
        # 2) 数值判定
        if not ok and isinstance(vcell.value, (int, float)):
            expect = None
            for i, (op, (kind, name)) in enumerate(steps):
                if kind == "const":
                    val = float(name)
                else:
                    cidx = cols.get(name)
                    val = ws.cell(row=r, column=cidx).value if cidx else None
                    try:
                        val = float(val)
                    except (TypeError, ValueError):
                        val = None
                if val is None:
                    expect = None
                    break
                if expect is None:
                    expect = val
                elif op == "+":
                    expect += val
                elif op == "-":
                    expect -= val
                elif op == "*":
                    expect *= val
                elif op == "/":
                    expect = expect / val if val else None
            if expect is not None and num_match(float(vcell.value), expect, 0.02):
                ok = True
        hit += 1 if ok else 0
        if not sample:
            sample = f"第{r}行={vcell.value}（公式 {fv}）"
    return CheckResult(ratio_ok(hit, total, 0.8), "excel.formula", c.get("expr"),
                       f"{hit}/{total} 行正确，样例 {sample}")


def _summary_col(ws, c):
    """该列表头（前 3 行）含汇总关键词（总分/平均/合计…）→ 视为汇总列，聚合时排除。"""
    for r in range(1, min(4, ws.max_row + 1)):
        v = ws.cell(row=r, column=c).value
        if v and any(k in str(v) for k in KEY_WORDS):
            return True
    return False


def _row_numbers_excl(ws, r, excl):
    out = []
    for cc in range(1, ws.max_column + 1):
        if cc in excl:
            continue
        v = ws.cell(row=r, column=cc).value
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(float(v))
    return out


def _formula_cols(fv):
    """从公式里提取引用的列（展开 B2:D2 这类区间）。"""
    from openpyxl.utils import column_index_from_string
    cols = set()
    for m in re.finditer(r"([A-Z]{1,2})(\d+):([A-Z]{1,2})(\d+)", fv):
        a, b = column_index_from_string(m.group(1)), column_index_from_string(m.group(3))
        for ci in range(min(a, b), max(a, b) + 1):
            cols.add(ci)
    for m in re.finditer(r"([A-Z]{1,2})\d+", fv):
        cols.add(column_index_from_string(m.group(1)))
    return cols


def _cell_refs(fv):
    """展开公式里的**单元格**引用（区间展开成逐个单元格），返回 [(row, col), ...]。

    与 _formula_cols 的区别：这里保留行号，因此既能判"按行横向聚合"（总分列），
    也能判"按列纵向聚合"（平均分行）。
    """
    from openpyxl.utils import column_index_from_string
    refs, spans = [], []
    for m in re.finditer(r"\$?([A-Z]{1,2})\$?(\d+)\s*:\s*\$?([A-Z]{1,2})\$?(\d+)", fv):
        c1, r1 = column_index_from_string(m.group(1)), int(m.group(2))
        c2, r2 = column_index_from_string(m.group(3)), int(m.group(4))
        spans.append(m.span())
        for cc in range(min(c1, c2), max(c1, c2) + 1):
            for rr in range(min(r1, r2), max(r1, r2) + 1):
                refs.append((rr, cc))
    # 去掉已被区间匹配的片段，避免区间内的单元格被重复计入
    rest = "".join(ch if not any(a <= i < b for a, b in spans) else " "
                   for i, ch in enumerate(fv))
    for m in re.finditer(r"\$?([A-Z]{1,2})\$?(\d+)", rest):
        refs.append((int(m.group(2)), column_index_from_string(m.group(1))))
    return refs


def _header_row_above(ws, r):
    """r 行上方"最像表头"的一行：非空单元格最多（≤r-1）；并列取行号最小。"""
    best, bestn = None, 0
    for rr in range(1, r):
        n = sum(1 for cc in range(1, ws.max_column + 1)
                if ws.cell(row=rr, column=cc).value not in (None, ""))
        if n >= 2 and n > bestn:
            best, bestn = rr, n
    return best


def _is_label_header(text):
    return any(k in (text or "") for k in LABEL_HEADERS)


def _data_cols_for_row(ws, r):
    """行汇总时参与统计的列：表头不是标识列，且上方存在数值数据。"""
    hrow = _header_row_above(ws, r)
    cols = []
    for cc in range(1, ws.max_column + 1):
        head = ws.cell(row=hrow, column=cc).value if hrow else None
        if _is_label_header(str(head) if head is not None else ""):
            continue
        has_num = any(isinstance(ws.cell(row=rr, column=cc).value, (int, float))
                      and not isinstance(ws.cell(row=rr, column=cc).value, bool)
                      for rr in range((hrow or 1) + 1, r))
        if has_num:
            cols.append(cc)
    return cols


def _func_cell_ok(ws, wsv, r, col, func, axis="col"):
    """某单元格是否命中 func 聚合。

    axis="col"：纵向汇总列（结果列在表右侧，聚合该行横向数据）；
    axis="row"：横向汇总行（结果行在表下方，聚合该列纵向数据）。

    两种情况：
    1) 写了公式：解析公式实际引用的单元格，只按这些单元格算期望值再与缓存值比对。
       这样即使行里还有"总分"等汇总列，也不会被误算进去。
    2) 只填了值：按 axis 方向聚合数值，并与填入值比对。
    """
    fcell = ws.cell(row=r, column=col)
    vcell = wsv.cell(row=r, column=col)
    fv = fcell.value
    if isinstance(fv, str) and fv.startswith("="):
        if func not in fv.upper():
            return False
        refs = [(rr, cc) for (rr, cc) in _cell_refs(fv) if not (rr == r and cc == col)]
        refs = [(rr, cc) for (rr, cc) in refs
                if 1 <= rr <= ws.max_row and 1 <= cc <= ws.max_column]
        nums = []
        for (rr, cc) in refs:
            v = ws.cell(row=rr, column=cc).value
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                nums.append(float(v))
        if not nums:
            return True  # 无法解析出数值引用（模板公式/极少见），信任公式
        expect = _apply(func, nums)
        if isinstance(vcell.value, (int, float)) and expect is not None:
            return num_match(float(vcell.value), expect, 0.02)
        return True  # 公式正确但缓存值缺失（未重算），信任公式
    # 值分支（学生直接填数）
    if isinstance(vcell.value, (int, float)) and not isinstance(vcell.value, bool):
        if axis == "row":
            nums = []
            for rr in range(1, r):
                v = ws.cell(row=rr, column=col).value
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    nums.append(float(v))
        else:
            excl = {col} | {c for c in range(1, ws.max_column + 1) if _summary_col(ws, c)}
            nums = _row_numbers_excl(ws, r, excl)
        expect = _apply(func, nums)
        if expect is not None and num_match(float(vcell.value), expect, 0.02):
            return True
    return False


def _candidate_cols(ws, c):
    """目标列候选：优先含 func 公式的列；其次 col_header 命中的列；最后整表扫描。"""
    func = (c.get("func") or "").upper()
    seen, cands = set(), []
    # 1) 含该函数公式的列（学生用公式的情况，置信度最高）
    for col in range(1, ws.max_column + 1):
        for r in range(1, min(ws.max_row, 200) + 1):
            v = ws.cell(row=r, column=col).value
            if isinstance(v, str) and v.startswith("=") and func in v.upper():
                cands.append(col); seen.add(col); break
    # 2) col_header 直接命中的列（模板里已存在该表头，如"总分"）
    hc, _ = find_col(ws, c.get("col_header")) if c.get("col_header") else (None, None)
    if hc and hc not in seen:
        cands.append(hc); seen.add(hc)
    # 3) 整表其余列兜底扫描（"每科平均分""平均得分"等学生新建列，模板无表头）
    for col in range(1, ws.max_column + 1):
        if col not in seen:
            cands.append(col); seen.add(col)
    return cands


def _candidate_rows(ws, c):
    """目标行候选：含 func 公式的行 → col_header（如"最高分"）命中的行 → 尾部有数值的行。

    题面写"计算每科平均分/每个项目最高分"时，汇总结果是**表下方的一整行**，
    而行标签（"每科平均分""最高分"）在首列/次列，不是列标题——旧实现只扫列，
    于是永远找不到目标（bug 收集：excel7/excel50）。
    """
    func = (c.get("func") or "").upper()
    seen, cands = set(), []
    for r in range(2, ws.max_row + 1):
        for cc in range(1, ws.max_column + 1):
            v = ws.cell(row=r, column=cc).value
            if isinstance(v, str) and v.startswith("=") and func in v.upper():
                cands.append(r); seen.add(r); break
    # col_header（或其去尾缀形式）出现在某行作为行标签
    if c.get("col_header"):
        for cand in _header_candidates(c["col_header"]):
            for r in range(2, ws.max_row + 1):
                for cc in range(1, ws.max_column + 1):
                    v = ws.cell(row=r, column=cc).value
                    if isinstance(v, str) and cand in v and r not in seen:
                        cands.append(r); seen.add(r)
    # 兜底：数据区下方（含数值、且上方有数据列）的行
    for r in range(2, ws.max_row + 1):
        if r in seen:
            continue
        if _data_cols_for_row(ws, r):
            cands.append(r); seen.add(r)
    return cands


def check_func(ctx, c):
    ws, wsv = ctx.sheet(c.get("sheet")), ctx.sheetv(c.get("sheet"))
    func = (c.get("func") or "").upper()
    best = None  # (score, kind, idx, cells, sample, hit, total)
    # 列向（结果列在表右侧）
    for col in _candidate_cols(ws, c):
        # 数据行 = 含数值的行（跳过纯文本表头行与空行）
        rows = [r for r in range(2, ws.max_row + 1)
                if any(isinstance(ws.cell(row=r, column=cc).value, (int, float))
                       for cc in range(1, ws.max_column + 1))]
        if not rows:
            continue
        hit, total, sample = 0, 0, ""
        for r in rows:
            total += 1
            ok = _func_cell_ok(ws, wsv, r, col, func, axis="col")
            hit += 1 if ok else 0
            if not sample:
                vcell = wsv.cell(row=r, column=col)
                fv = ws.cell(row=r, column=col).value
                sample = f"第{r}行={vcell.value}（{fv}）"
        score = hit / total if total else 0
        if best is None or score > best[0]:
            best = (score, "col", col, [(r, col) for r in rows], sample, hit, total)
    # 行向（结果行在表下方）
    for r in _candidate_rows(ws, c):
        cols = _data_cols_for_row(ws, r)
        if not cols:
            continue
        hit, total, sample = 0, 0, ""
        for cc in cols:
            total += 1
            ok = _func_cell_ok(ws, wsv, r, cc, func, axis="row")
            hit += 1 if ok else 0
            if not sample:
                vcell = wsv.cell(row=r, column=cc)
                fv = ws.cell(row=r, column=cc).value
                from openpyxl.utils import get_column_letter
                sample = f"{get_column_letter(cc)}{r}={vcell.value}（{fv}）"
        score = hit / total if total else 0
        if best is None or score > best[0]:
            best = (score, "row", r, [(r, cc) for cc in cols], sample, hit, total)
    if best is None or best[0] < 0.8:
        return CheckResult(False, "excel.func", f"{func}→{c.get('col_header')}",
                           "未找到含 func 聚合结果的列或行")
    where = f"列{best[2]}" if best[1] == "col" else f"行{best[2]}"
    res = CheckResult(ratio_ok(best[5], best[6], 0.8), "excel.func",
                      f"{func} {c.get('col_header')}",
                      f"{best[5]}/{best[6]} 格正确（{where}），样例 {best[4]}")
    if c.get("number_format") or c.get("decimals") is not None:
        nf_ok = _check_number_format(ws, best[3], c)
        res.ok = res.ok and nf_ok.ok
        res.actual += f"；格式 {nf_ok.actual}"
    return res


def _check_number_format(ws, cells, c):
    """cells 为 [(row, col), ...]。"""
    hit, total, sample = 0, 0, ""
    for r, col in cells:
        total += 1
        fmt = ws.cell(row=r, column=col).number_format or ""
        ok = True
        if c.get("number_format") == "percent" or c.get("kind") == "percent":
            ok = ok and "%" in fmt
        dec = c.get("decimals")
        if dec is not None:
            m = re.search(r"\.([0#]+)", fmt)
            got = len(m.group(1)) if m else 0
            ok = ok and got == dec
        hit += 1 if ok else 0
        if not sample:
            sample = fmt
    return CheckResult(ratio_ok(hit, total, 0.8), "excel.number_format",
                       f"{c.get('kind') or c.get('number_format')}/{c.get('decimals')}位",
                       f"{hit}/{total} 符合，样例 {sample}")


def check_number_format(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    if c.get("range"):
        cells, rows, col = list(ws[c["range"]]), None, None
        hit, total, sample = 0, 0, ""
        for row in cells:
            for cell in row:
                total += 1
                fmt = cell.number_format or ""
                ok = (("%" in fmt) if c.get("kind") == "percent" else True)
                if c.get("decimals") is not None:
                    m = re.search(r"\.([0#]+)", fmt)
                    ok = ok and (len(m.group(1)) if m else 0) == c["decimals"]
                hit += 1 if ok else 0
                sample = sample or fmt
        return CheckResult(ratio_ok(hit, total, 0.8), "excel.number_format", str(c), sample)
    return CheckResult(True, "excel.number_format", str(c), "跳过")


def _iter_range(ws, rng):
    try:
        if ":" not in rng:          # 单格 range（如 A1）→ 包成 1x1 二维列表
            return [[ws[rng]]]
        return list(ws[rng])
    except Exception:
        return []


def check_borders(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    rng = c.get("range")
    if not rng:
        return CheckResult(False, "excel.borders", str(c), "未指定区域")
    hit, total, sample = 0, 0, ""
    for row in _iter_range(ws, rng):
        for cell in row:
            total += 1
            b = cell.border
            ok = all(getattr(b, s) is not None and getattr(b, s).style
                     for s in ("left", "right", "top", "bottom"))
            hit += 1 if ok else 0
            sample = sample or ("全框线" if ok else "缺框线")
    return CheckResult(ratio_ok(hit, total, 0.9), "excel.borders", f"{rng} 所有框线",
                       f"{hit}/{total} 单元格有框线")


def check_fill(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    rng = c.get("range")
    cells = []
    if rng:
        cells = [cc for row in _iter_range(ws, rng) for cc in row]
    elif c.get("scope_text"):
        for row in ws.iter_rows():
            for cell in row:
                if cell.value and c["scope_text"] in str(cell.value):
                    cells.append(cell)
    if not cells:
        return CheckResult(False, "excel.fill", f"{rng}={c.get('color')}", "无单元格")
    hit, total, sample = 0, 0, ""
    for cell in cells:
        total += 1
        col = cell_color(cell, ctx.theme_colors)
        if col == c.get("color"):
            hit += 1
        sample = sample or str(col)
    return CheckResult(ratio_ok(hit, total, 0.8), "excel.fill", f"{rng}={c.get('color')}",
                       f"{hit}/{total} 符合，样例 {sample}")


def check_fill_cols(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    hit, total, sample = 0, 0, ""
    for name, color in zip(c.get("col_headers", []), c.get("colors", [])):
        col, hrow = find_col(ws, name)
        if col is None:
            continue
        for r in data_rows(ws, hrow):
            total += 1
            got = cell_color(ws.cell(row=r, column=col), ctx.theme_colors)
            if got == color:
                hit += 1
            sample = sample or f"{name}:{got}"
    return CheckResult(ratio_ok(hit, total, 0.8), "excel.fill_cols", str(c.get("colors")),
                       f"{hit}/{total} 符合，样例 {sample}")


def check_font(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    props = c.get("props", {})
    cells = []
    if c.get("range"):
        cells = [cc for row in _iter_range(ws, c["range"]) for cc in row]
    elif c.get("scope_text"):
        for row in ws.iter_rows():
            for cell in row:
                if cell.value and c["scope_text"] in str(cell.value):
                    cells.append(cell)
    if not cells:
        return CheckResult(False, "excel.font", str(props), "无单元格")
    hit, total, sample = 0, 0, ""
    for cell in cells:
        if cell.value is None:
            continue
        total += 1
        ok = True
        f = cell.font
        if props.get("name"):
            ok = ok and props["name"] in (f.name or "")
        if props.get("size_pt") is not None:
            ok = ok and size_match(f.size, props["size_pt"])
        if props.get("color"):
            ok = ok and cell_font_color(cell, ctx.theme_colors) == props["color"]
        if props.get("bold") is not None:
            ok = ok and bool(f.bold) == bool(props["bold"])
        if props.get("italic") is not None:
            ok = ok and bool(f.italic) == bool(props["italic"])
        if props.get("underline") is not None:
            ok = ok and (str(f.underline).lower() == "single") == bool(props["underline"])
        hit += 1 if ok else 0
        sample = sample or f"{f.name}/{f.size}"
    return CheckResult(ratio_ok(hit, total, 0.8), "excel.font", str(props),
                       f"{hit}/{total} 符合，样例 {sample}")


def check_align(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    if not c.get("range"):
        return CheckResult(False, "excel.align", "水平居中", "未指定区域")
    hit, total, sample = 0, 0, ""
    for row in _iter_range(ws, c["range"]):
        for cell in row:
            total += 1
            h = cell.alignment.horizontal
            if h == c.get("horizontal", "center"):
                hit += 1
            sample = sample or str(h)
    return CheckResult(ratio_ok(hit, total, 0.8), "excel.align",
                       c.get("horizontal", "center"), f"{hit}/{total} 符合，样例 {sample}")


def check_merge_center(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    rng = c.get("range")
    if not rng:
        return CheckResult(False, "excel.merge_center", str(c), "未指定区域")
    merged = any(str(r) == rng.upper() for r in ws.merged_cells.ranges)
    centered = False
    try:
        cell = ws[rng.split(":")[0].upper()]
        centered = cell.alignment.horizontal == "center"
    except Exception:
        pass
    return CheckResult(merged and centered, "excel.merge_center", f"{rng} 合并居中",
                       f"合并={merged} 居中={centered}")


def check_insert_title(ctx, c):
    ws = ctx.sheet(c.get("sheet"))
    text = c.get("text", "")
    found = None
    for cell in ws[1]:
        if cell.value and str(cell.value).strip() == text.strip():
            found = cell
            break
    if found is None:
        for row in ws.iter_rows(min_row=1, max_row=3):
            for cell in row:
                if cell.value and text.strip() in str(cell.value):
                    found = cell
                    break
            if found:
                break
    ok = found is not None
    res = CheckResult(ok, "excel.insert_title", text,
                      f"首行={[c.value for c in ws[1] if c.value]}")
    if ok and c.get("props"):
        f = found.font
        props = c["props"]
        ok2 = True
        if props.get("name"):
            ok2 = ok2 and props["name"] in (f.name or "")
        if props.get("size_pt") is not None:
            ok2 = ok2 and size_match(f.size, props["size_pt"])
        res.ok = ok2
        res.actual += f"，字体={f.name}/{f.size}"
    return res


OPS = {
    "excel.rename_sheet": check_rename_sheet,
    "excel.col_width": check_col_width,
    "excel.formula": check_formula,
    "excel.func": check_func,
    "excel.number_format": check_number_format,
    "excel.borders": check_borders,
    "excel.fill": check_fill,
    "excel.fill_cols": check_fill_cols,
    "excel.font": check_font,
    "excel.align": check_align,
    "excel.merge_center": check_merge_center,
    "excel.insert_title": check_insert_title,
}


def dispatch(ctx, c):
    fn = OPS.get(c.get("op"))
    if fn is None:
        return CheckResult(False, c.get("op", "?"), "", "未实现的算子")
    try:
        return fn(ctx, c)
    except Exception as e:
        return CheckResult(False, c.get("op", "?"), "", f"判分异常：{e}")
