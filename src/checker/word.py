# -*- coding: utf-8 -*-
"""Word(docx) 判分算子。

设计要点：
- 定位用"文本锚点 + 段落索引双基准"：段落索引有"含标题/不含标题"两种统计习惯，
  两种基准任一满足即判定通过，避免基准不一致导致误判；
- 颜色统一归一成色名再比较，兼容 Office 的 RGB 与 WPS 的 ARGB/主题色；
- 属性判定用"满足比例 ≥80%"而不是要求每一个 run 都命中，
  因为学生操作后残留的样式碎片会造成个别 run 属性缺失。
"""
import re
from docx import Document
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH
from .common import (CheckResult, norm_color, color_from_xml, color_hex_from_xml,
                     size_match,
                     ratio_ok, TWIPS_PER_PT, EMU_PER_CM)

ALIGN_MAP = {WD_ALIGN_PARAGRAPH.CENTER: "center", WD_ALIGN_PARAGRAPH.LEFT: "left",
             WD_ALIGN_PARAGRAPH.RIGHT: "right", WD_ALIGN_PARAGRAPH.JUSTIFY: "justify"}

PAPER_CM = {"A4": (21.0, 29.7), "A5": (14.8, 21.0), "B5": (17.6, 25.0),
            "B4": (25.0, 35.3), "A3": (29.7, 42.0)}

VERT_PAT = re.compile(r'vert="(vert|vert270|eaVert|wordArtVert)"|'
                      r'layout-flow\s*:\s*vertical|mso-layout-flow-alt\s*:\s*vertical|'
                      r'writing-mode\s*:\s*[tb]|vertOrient', re.I)


class WordCtx:
    def __init__(self, path, original_path=None, question=None):
        self.path = path
        self.doc = Document(path)
        self.orig = Document(original_path) if original_path else None
        self._full_text = None
        self.question = question or {}
        self._body_start = None

    @property
    def body_start(self):
        """正文起始下标：跳过开头被题面当作"标题"的段落。

        题面常说"正文第 N 段"，而文档第 1 段往往正是标题，两种计数基准差 1，
        若不剔除标题就会定位到错误段落（历史上多次"做对了却判错"的根因）。
        """
        if self._body_start is None:
            self._body_start = self._detect_body_start()
        return self._body_start

    def _detect_body_start(self):
        ps = self.doc.paragraphs
        if len(ps) < 2 or not ps[0].text.strip():
            return 0
        # 1) 题面里存在 title 步骤且命中首段 → 首段确为标题
        for step in self.question.get("steps", []):
            for c in step.get("checks", []):
                sc = c.get("scope") or {}
                if sc.get("kind") == "title" and sc.get("value"):
                    if _text_hit(ps[0].text, sc["value"]):
                        return 1
        # 2) 段落样式本身是标题样式
        try:
            name = (ps[0].style.name or "").lower()
        except Exception:
            name = ""
        if any(k in name for k in ("heading", "title", "标题")):
            return 1
        # 3) 版式启发式：首段短、无句末标点，且后面的段落明显是长正文。
        #    题面几乎总是"标题 + 若干正文段落"，而这类素材的标题段落样式就是正文(Normal)，
        #    既不写 title 判据也不套标题样式——漏判会让整道题的"正文第 N 段"错位一段
        #    （Word45/Word52 报"做对了却判 0 分"就是这个原因）。
        return 1 if _title_like(ps) else 0

    @property
    def full_text(self):
        if self._full_text is None:
            parts = [p.text for p in self.doc.paragraphs]
            for t in self.doc.tables:
                for row in t.rows:
                    for c in row.cells:
                        parts.append(c.text)
            self._full_text = "\n".join(parts)
        return self._full_text


def _non_empty(doc):
    return [p for p in doc.paragraphs if p.text.strip()]


# 句末标点：标题一般不带（"温暖的阳光"是标题，"…充满了各种…。"是正文）
_SENT_END = "。！？；.?!;"


def _title_like(ps, max_len=20):
    """判断首段是否为"标题段"（版式启发式）。

    依据：题面素材普遍是"短标题 + 若干长正文段落"，标题段往往只是普通段落样式，
    既没有 title 判据也没有标题样式，只能从版式推断：
      · 首段短（≤20 字）且不以句末标点结尾；
      · 紧随其后的段落是明显更长的正文（长于首段且达到正文长度量级）。
    两个条件同时满足才认定，避免把"短正文开篇"误当标题。
    """
    if len(ps) < 2:
        return False
    head = (ps[0].text or "").strip()
    if not head or len(head) > max_len or any(ch in head for ch in _SENT_END):
        return False
    for p in ps[1:4]:                      # 看后面 1~3 段，取最长的一段作证据
        body = (p.text or "").strip()
        if len(body) >= 30 and len(body) > len(head) * 2:
            return True
    return False


# 题面引用文字与正文常见标点差异（叹号/句号、逗号、省略号写法等），
# 定位段落时一律忽略，避免“第N段（红色文字）XXX”这类锚点因标点差 1 个字符而失配。
_PUNCT = r"[，。！？；：、…．﹐﹑﹐,.!?;:\u3000\t \r\n]"


def _text_hit(text, value):
    if not value:
        return True
    text = text or ""
    if value in text:
        return True
    # 按省略号切分（题面常写“XXX……YYY”），放宽到每个片段都命中即可；
    # 片段与正文都先去掉首尾标点，消除引用文字与正文标点不一致造成的误判。
    parts = [re.sub(_PUNCT, "", p) for p in re.split(r"[…]{1,}|\.{2,}", value)]
    parts = [p for p in parts if p]
    if not parts:
        return False
    tc = re.sub(_PUNCT, "", text)
    return all(p in tc for p in parts)


def _count_of(scope):
    """选定里的"连续段数"（官方「整段文字块」第二参数）。"""
    try:
        n = int(float(str(scope.get("count") or 1)))
    except Exception:
        n = 1
    return n if n >= 1 else 1


def _span_from(all_p, first, count):
    """从 ``first`` 所在位置起取连续 ``count`` 段（越界则返回空）。"""
    n = _count_of({"count": count})
    if n <= 1:
        return []
    idx = None
    for i, p in enumerate(all_p):
        if p._p is first._p:
            idx = i
            break
    if idx is None:
        return []
    # 越界（段数多于剩下的段落）按"截到文末"处理：官方参数里的段数偶尔偏大
    # （0301003 写 3//6 而文档只有 7 段），整组丢掉会变成"做对了也 0 分"。
    return all_p[idx:idx + n]


def resolve_paras(ctx, scope):
    """返回候选段落组（组间任一满足即通过）。"""
    doc = ctx.doc
    all_p = doc.paragraphs
    ne = _non_empty(doc)
    if not scope:
        # "正文全部/全文"：学生通常只改正文、不动标题，故同时给出"剔除标题"基准，
        # 避免因标题计入分母导致"做对却达不到比例阈值"（如 1052/1053）。
        out = [ne] if ne else [all_p]
        if len(ne) > 1:
            out.append(ne[1:])
        return out
    kind = scope.get("kind")
    if kind in ("text", "title"):
        hits = [p for p in all_p if _text_hit(p.text, scope.get("value", ""))]
        # 文本也可能落在文本框里，这里只管正文段落
        if not hits:
            return [[]]
        if kind == "title":
            return [[hits[0]]]
        seg = _span_from(all_p, hits[0], scope.get("count"))
        return [seg] if seg else [hits]
    if kind == "para":
        # 文本锚点优先：题面常附“（红色文字）XXX”，这是最可靠的定位依据。
        # 直接按引用文字定位，可修正“正文第N段”与文档首段为标题之间的序号错位，
        # 并避免把行距设在非目标段落（如含标题误算的第2段）也被算作通过。
        anc = scope.get("text")
        if anc:
            hits = [p for p in all_p if _text_hit(p.text, anc)]
            if hits:
                return [hits]
        idxs = scope.get("index", [])
        # 连续段数（官方「整段文字块」的第二参数）：1 = 单段，N = 从起始段起 N 段，
        # 对应题面"正文第 3、4 段"这类多段要求。缺省按单段处理。
        n = _count_of(scope)
        # 三种基准，按可靠度排序：正文基准（剔除标题）→ 全文基准 → 非空段落基准。
        # 题面"正文第 N 段"通常指剔除标题后的第 N 段，故正文基准优先。
        bs = getattr(ctx, "body_start", 0) or 0
        bases = [all_p[bs:], all_p, ne]
        out, seen = [], set()
        for base in bases:
            got, ok = [], True
            for i in idxs:
                # 越界按"截到文末"处理（见 _span_from），整组丢掉会误判成 0 分
                seg = base[i - 1:i - 1 + n] if 1 <= i else []
                if not seg:
                    ok = False
                    break
                got.extend(seg)
            if not ok:
                continue
            # 按底层 w:p 去重（doc.paragraphs 每次访问都新建包装对象，id(Paragraph)
            # 既不稳定还会被复用 → 可能把两个本不相同的候选组误判为重复而丢弃）。
            key = tuple(id(p._p) for p in got)
            if key in seen:
                continue
            seen.add(key)
            out.append(got)
        return out or [[]]
    if kind == "last_para":
        return [[ne[-1]]] if ne else [[]]
    if kind == "all_paras":
        out = [ne]
        if len(ne) > 1:
            out.append(ne[1:])       # 不含标题段的基准
        return out
    return [ne]


def _run_font(run):
    """取 run 的字体信息。

    兼容点：
    1. eastAsia 中文字体优先（WPS 设置中文字体时常只写 w:eastAsia）。
    2. 段落标记 rPr（w:pPr/w:rPr）兜底：学生"整段选中改字体"时字体常落在
       段落标记上，run 级并无显式 rPr。按 ECMA-376，段落标记 rPr 即为该段
       未显式设置 rPr 的 run 的默认属性，不回退会导致"做对却判 0 分"。
    """
    rPr = run._r.find(qn("w:rPr"))
    # 段落标记 rPr（段落级格式）
    p = run._r.getparent()
    pPr = p.find(qn("w:pPr")) if p is not None else None
    p_rPr = pPr.find(qn("w:rPr")) if pPr is not None else None

    def _rfonts(rpr):
        if rpr is None:
            return None
        return rpr.find(qn("w:rFonts"))

    # 字体名：run 级 eastAsia/ascii/hAnsi，否则段落级。
    # 同时保留全部候选（names）：WPS 设中文字体时可能只写 eastAsia，
    # 而设西文字体时 eastAsia 仍是原中文字体，只看单一值会误判。
    def _names(rpr):
        rf0 = _rfonts(rpr)
        if rf0 is None:
            return []
        return [v for v in (rf0.get(qn("w:eastAsia")), rf0.get(qn("w:ascii")),
                            rf0.get(qn("w:hAnsi"))) if v]

    name = run.font.name
    # 关键：run 级 rFonts 常见两种"没写字体名"的形态——
    #   ① 只有 <w:rFonts w:hint="eastAsia"/>（素材本身就这样）
    #   ② 只有 asciiTheme/eastAsiaTheme 主题引用，没有显式 typeface
    # 此时字体其实写在**段落标记** w:pPr/w:rPr 上（"整段选中改字体"就是这种形态）。
    # 旧实现只在 run 连 rFonts 元素都不存在时才回退段落标记，导致"做对判 0 分"。
    names = _names(rPr) if rPr is not None else []
    if not names and p_rPr is not None:
        names = _names(p_rPr)
    if names:
        name = names[0]
    elif name:
        names = [name]

    # 字号：run 级优先，否则段落级
    size = run.font.size.pt if run.font.size else None
    if size is None and p_rPr is not None:
        sz = p_rPr.find(qn("w:sz"))
        if sz is not None and sz.get(qn("w:val")) is not None:
            try:
                size = float(sz.get(qn("w:val"))) / 2.0  # w:sz 单位为半磅
            except ValueError:
                size = None

    # 颜色：run 级 w:color，没有再看段落标记（run 有 rPr 但没写颜色时同样要回退）
    color = None
    try:
        color = run.font.color.rgb
    except Exception:
        color = None
    if color is None:
        for src in (rPr, p_rPr):
            if src is None:
                continue
            el = src.find(qn("w:color"))
            if el is None:
                continue
            color = color_hex_from_xml(el) or color_from_xml(el)
            if color is not None:
                break

    # 加粗 / 斜体 / 下划线：run 级优先，否则段落级
    bold = run.font.bold
    if bold is None and p_rPr is not None:
        bold = p_rPr.find(qn("w:b")) is not None
    italic = run.font.italic
    if italic is None and p_rPr is not None:
        italic = p_rPr.find(qn("w:i")) is not None
    underline = run.font.underline
    if underline is None and p_rPr is not None:
        u = p_rPr.find(qn("w:u"))
        if u is not None:
            val = u.get(qn("w:val"))
            underline = False if val == "none" else True

    # 字符间距（注意：lxml 空元素布尔值为 False，必须用 is not None 判断，不能用 or）
    spacing = None
    sp = rPr.find(qn("w:spacing")) if rPr is not None else None
    if sp is None and p_rPr is not None:
        sp = p_rPr.find(qn("w:spacing"))
    if sp is not None and sp.get(qn("w:val")) is not None:
        try:
            spacing = float(sp.get(qn("w:val"))) / TWIPS_PER_PT
        except ValueError:
            spacing = None
    return {"name": name, "names": names, "size": size, "color": color,
            "bold": bold, "italic": italic, "underline": underline, "spacing": spacing}


def _best_group(cur, new):
    """候选组择优：先比满足比例，再比绝对命中数。

    只比命中数会偏向"段落更多的组"（如含标题的全文基准），
    导致学生只按要求改了正文却因分母偏大被判不达标。
    """
    if cur is None:
        return new
    rc = cur[0] / cur[1] if cur[1] else 0.0
    rn = new[0] / new[1] if new[1] else 0.0
    if rn > rc + 1e-9:
        return new
    if rn < rc - 1e-9:
        return cur
    return new if new[0] > cur[0] else cur


def _runs_of_para(p):
    """段落里非空 run；若整段没有任何有文字的 run，则退回全部 run。"""
    rs = [r for r in p.runs if r.text.strip()]
    return rs or list(p.runs)


def _strict_run_color(run):
    """只读 run 级 w:color（**不**回退段落标记）。

    用于"（红色文字）/（蓝色部分）"这类定位：段落标记的颜色属于段末那个符号，
    不代表这段文字是彩色的；若跟着回退，会把整段都当成彩色文字，
    于是同段另一截普通文字也被算进分母 → "做对判 0 分"（bug 收集：word21）。
    """
    rPr = run._r.find(qn("w:rPr"))
    if rPr is None:
        return None
    return color_from_xml(rPr.find(qn("w:color")))


def _orig_color_pos(ctx, color):
    """原始文档里该颜色的 run 位置集合 {(段落下标, run 下标)}。

    "（红色部分）/（蓝色部分）"这类判据要求改的是**原本那截彩色文字**；
    而有的步骤会把颜色改掉（红色→绿色），改完之后结果文档里已经没有该颜色了，
    只能按"原始文档中该颜色的位置"去结果文档里取对应的 run
    （bug 收集：word45 第1步）。
    """
    out = set()
    if ctx.orig is None:
        return out
    for pi, p in enumerate(ctx.orig.paragraphs):
        for ri, r in enumerate(p.runs):
            if _strict_run_color(r) == color:
                out.add((pi, ri))
    return out


def check_font(ctx, c):
    props = c.get("props", {})
    color_scope = c.get("color_scope")
    cands = resolve_paras(ctx, c.get("scope"))
    orig_pos = _orig_color_pos(ctx, color_scope) if color_scope else set()
    # 注意：python-docx 每次访问 doc.paragraphs 都会新建 Paragraph 包装对象，
    # 用 id(Paragraph) 建索引会失效（对象被回收后 id 还会复用）→ 必须按底层
    # XML 元素 w:p 建立索引。lxml 对同一 C 节点**只保留一个存活的 Python 代理**，
    # 所以这里必须把段落列表整个持有到函数结束（doc_paras）：否则代理被回收后
    # 重新访问会产生新代理、id 变化，映射查不到 → same_orig 恒为假 →
    # "改对了却判 0 分"（且时灵时不灵，极难复现）。
    doc_paras = list(ctx.doc.paragraphs) if color_scope else []
    para_idx = {id(p._p): i for i, p in enumerate(doc_paras)} if color_scope else {}
    if color_scope and orig_pos:
        # 追加"全文"候选：颜色本身就是最可靠的定位依据，即使段落序号基准有偏差
        # （文档有/无标题）也能凭原始颜色位置找到目标 run。
        cands = list(cands) + [doc_paras]
    # 全文里是否存在"该颜色的文字"（结果中仍是该色，或原始就是该色）
    color_found = False
    if color_scope:
        for pi, p in enumerate(doc_paras):
            for ri, r in enumerate(p.runs):
                if not r.text.strip():
                    continue
                if _strict_run_color(r) == color_scope or (pi, ri) in orig_pos:
                    color_found = True
                    break
            if color_found:
                break
    best = None
    for cand in cands:
        sel = []
        for p in cand:
            pi = para_idx.get(id(p._p))
            for ri, r in enumerate(p.runs):
                if not r.text.strip():
                    continue
                # 颜色限定：或结果里仍是该颜色，或原本就是该颜色（改色步骤）
                if color_scope:
                    same_now = _strict_run_color(r) == color_scope
                    same_orig = pi is not None and (pi, ri) in orig_pos
                    if not (same_now or same_orig):
                        continue
                sel.append(r)
        runs = sel
        if not runs:
            # 颜色完全筛不出来（题面描述的颜色在素材里根本不存在）→ 退回整段，
            # 避免"做对判 0 分"；但**只要全文里确实找得到该颜色的文字**，
            # 就说明这一组候选不是目标（例如段落序号基准错位），必须判不通过，
            # 否则"改到别的段落"会被误判满分。
            if color_scope and color_found:
                continue
            runs = [r for p in cand for r in _runs_of_para(p)]
        if not runs:
            continue
        fs = [_run_font(r) for r in runs]
        hit, total, sample = 0, 0, ""
        for f in fs:
            ok = True
            if props.get("name"):
                nms = f.get("names") or ([f["name"]] if f["name"] else [])
                ok = ok and any(props["name"] in (n or "") for n in nms)
            if props.get("size_pt") is not None:
                ok = ok and size_match(f["size"], props["size_pt"])
            if props.get("color"):
                ok = ok and norm_color(f["color"]) == props["color"]
            if props.get("bold") is not None:
                ok = ok and bool(f["bold"]) == bool(props["bold"])
            if props.get("italic") is not None:
                ok = ok and bool(f["italic"]) == bool(props["italic"])
            if props.get("underline") is not None:
                ok = ok and bool(f["underline"]) == bool(props["underline"])
            total += 1
            hit += 1 if ok else 0
            if not sample and f["name"]:
                sample = f"{f['name']}/{f['size']}pt"
        best = _best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, "word.font", str(props), "未找到目标文字")
    ok = ratio_ok(best[0], best[1])
    return CheckResult(ok, "word.font", str(props),
                       f"{best[0]}/{best[1]} 处符合，样例 {best[2]}")


def _ppr(p):
    return p._p.find(qn("w:pPr"))


def _ind_chars(p, attr, size_pt):
    pPr = _ppr(p)
    if pPr is None:
        return None
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        return None
    chars_attr = {"first_line": "w:firstLineChars", "left": "w:leftChars",
                  "right": "w:rightChars"}[attr]
    tw_attr = {"first_line": "w:firstLine", "left": "w:left", "right": "w:right"}[attr]
    v = ind.get(qn(chars_attr))
    if v is not None:
        try:
            return int(v) / 100.0
        except ValueError:
            pass
    v = ind.get(qn(tw_attr))
    if v is None:
        return None
    try:
        tw = float(v)
    except ValueError:
        return None
    base = (size_pt or 10.5) * TWIPS_PER_PT
    return round(tw / base, 2)


def _para_actual(p, props, size_pt):
    """把段落"实际测得"的属性值拼成可读串。

    老师看判分报告时最需要知道的是"到底哪一项没做/做成了什么值"，
    只回一个 "left" 之类的样例会让人无从判断（bug 收集里多条都只能靠猜）。
    """
    parts = []
    for key, attr, name in (("first_line_chars", "first_line", "首行缩进"),
                            ("left_chars", "left", "左缩进"),
                            ("right_chars", "right", "右缩进")):
        if props.get(key) is not None:
            parts.append(f"{name}{_ind_chars(p, attr, size_pt)}")
    pPr = _ppr(p)
    sp = pPr.find(qn("w:spacing")) if pPr is not None else None
    raw_line = sp.get(qn("w:line")) if sp is not None else None
    if props.get("line_rule") == "multiple":
        parts.append(f"行距{round(float(raw_line) / 240.0, 2)}倍" if raw_line else "行距未设置")
    if props.get("line_rule") == "exact":
        parts.append(f"行距{round(float(raw_line) / TWIPS_PER_PT, 2)}磅" if raw_line else "行距未设置")
    if props.get("align"):
        parts.append("对齐" + (ALIGN_MAP.get(p.alignment) or "默认"))
    if props.get("char_spacing_pt") is not None:
        rs = [r for r in p.runs if r.text.strip()]
        parts.append(f"字符间距{_run_font(rs[0])['spacing'] if rs else None}")
    return "、".join(parts)


def check_para(ctx, c):
    props = c.get("props", {})
    cands = resolve_paras(ctx, c.get("scope"))
    best = None
    for cand in cands:
        if not cand:
            continue
        hit, total, sample = 0, 0, ""
        for p in cand:
            ok = True
            if props.get("align"):
                ok = ok and ALIGN_MAP.get(p.alignment) == props["align"]
            size_pt = None
            runs = [r for r in p.runs if r.text.strip()]
            if runs:
                size_pt = runs[0].font.size.pt if runs[0].font.size else None
            for key, attr in (("first_line_chars", "first_line"),
                              ("left_chars", "left"), ("right_chars", "right")):
                if props.get(key) is not None:
                    got = _ind_chars(p, attr, size_pt)
                    ok = ok and got is not None and abs(got - props[key]) <= 0.35
            pPr = _ppr(p)
            sp = pPr.find(qn("w:spacing")) if pPr is not None else None
            if props.get("line_rule") == "exact":
                line = float(sp.get(qn("w:line"))) / TWIPS_PER_PT if sp is not None and sp.get(qn("w:line")) else None
                ok = ok and line is not None and abs(line - props["line_pt"]) <= 0.6
            if props.get("line_rule") == "multiple":
                if sp is None or sp.get(qn("w:line")) is None:
                    ok = False
                else:
                    mult = float(sp.get(qn("w:line"))) / 240.0
                    ok = ok and abs(mult - props["line_multiple"]) <= 0.15
            if props.get("char_spacing_pt") is not None:
                rs = [r for r in p.runs if r.text.strip()]
                if not rs:
                    ok = False
                else:
                    got = [_run_font(r)["spacing"] for r in rs]
                    good = [g for g in got if g is not None
                            and abs(g - props["char_spacing_pt"]) <= 0.3]
                    ok = ok and ratio_ok(len(good), len(rs))
            total += 1
            hit += 1 if ok else 0
            if not sample:
                # 优先给"实际值"，其次退回对齐/缩进，最后给该段文字开头便于定位
                sample = (_para_actual(p, props, size_pt)
                          or ALIGN_MAP.get(p.alignment, "")
                          or str(_ind_chars(p, "first_line", size_pt))
                          or (p.text or "").strip()[:10]
                          or f"第{total}段（空段）")
        best = _best_group(best, (hit, total, sample))
    if not best:
        return CheckResult(False, "word.para", str(props), "未找到目标段落")
    return CheckResult(ratio_ok(best[0], best[1]), "word.para", str(props),
                       f"{best[0]}/{best[1]} 段符合；首段实测 {best[2]}")


def check_columns(ctx, c):
    body = ctx.doc.element.body
    found = []
    for sect in body.iter(qn("w:sectPr")):
        cols = sect.find(qn("w:cols"))
        if cols is not None:
            found.append((cols.get(qn("w:num")), cols.get(qn("w:sep"))))
    expect_num = str(c.get("num", 2))
    ok = any(n == expect_num for n, _ in found)
    if ok and c.get("separator"):
        ok = any(n == expect_num and s in ("1", "true") for n, s in found)
    return CheckResult(ok, "word.columns", f"{expect_num}栏 分隔线={c.get('separator')}",
                       str(found))


def check_textbox(ctx, c):
    body = ctx.doc.element.body
    boxes = list(body.iter(qn("w:txbxContent")))
    if not boxes:
        return CheckResult(False, "word.textbox", "文本框", "文档中无文本框")
    value = None
    scope = c.get("scope") or {}
    if scope.get("kind") == "text":
        value = scope.get("value")
    hit = None
    for b in boxes:
        txt = "".join(t.text or "" for t in b.iter(qn("w:t")))
        if value and not _text_hit(txt, value):
            continue
        hit = b
        break
    if hit is None:
        return CheckResult(False, "word.textbox", f"含“{value}”的文本框" if value else "文本框",
                           "; ".join("".join(t.text or "" for t in b.iter(qn("w:t")))[:12] for b in boxes))
    vertical = False
    node = hit
    while node is not None:
        xml = node.xml.encode("utf-8") if hasattr(node, "xml") else b""
        from lxml import etree
        xml = etree.tostring(node)
        if VERT_PAT.search(xml.decode("utf-8", "ignore")):
            vertical = True
            break
        node = node.getparent()
    if c.get("vertical") and not vertical:
        return CheckResult(False, "word.textbox", "竖排文本框", "找到文本框但不是竖排")
    ok = True
    note = "竖排" if vertical else "横排"
    if c.get("fill") or c.get("border"):
        from lxml import etree
        node = hit
        xmls = ""
        while node is not None:
            xmls += etree.tostring(node).decode("utf-8", "ignore")
            node = node.getparent()
        cols = [norm_color(m) for m in re.findall(r'srgbClr val="([0-9A-Fa-f]{6})"', xmls)]
        cols = [x for x in cols if x]
        if c.get("fill") and c["fill"] not in cols:
            ok = False
            note += f" 填充色={cols}"
        if c.get("border") and c["border"] not in cols:
            ok = False
            note += f" 边框色={cols}"
    return CheckResult(ok, "word.textbox", "竖排文本框" if c.get("vertical") else "文本框", note)


def check_page(ctx, c):
    s = ctx.doc.sections[0]
    w_cm, h_cm = s.page_width / EMU_PER_CM, s.page_height / EMU_PER_CM
    got = (round(w_cm, 1), round(h_cm, 1))
    notes = [f"纸张 {got[0]}×{got[1]}cm"]
    ok = True
    if c.get("orient"):
        actual = "landscape" if w_cm > h_cm else "portrait"
        if actual != c["orient"]:
            ok = False
        notes.append(f"方向={actual}")
    if c.get("size"):
        exp = PAPER_CM.get(c["size"])
        if exp:
            a = sorted(got)
            b = sorted(exp)
            if abs(a[0] - b[0]) > 0.6 or abs(a[1] - b[1]) > 0.6:
                ok = False
            notes.append(f"期望{c['size']}{exp[0]}×{exp[1]}")
    for key, attr in (("top_cm", "top_margin"), ("bottom_cm", "bottom_margin"),
                      ("left_cm", "left_margin"), ("right_cm", "right_margin")):
        if c.get(key) is not None:
            actual = getattr(s, attr) / EMU_PER_CM
            if abs(actual - c[key]) > 0.15:
                ok = False
            notes.append(f"{attr}={round(actual,2)}cm")
    return CheckResult(ok, "word.page", str({k: v for k, v in c.items() if k != "op"}),
                       " ".join(notes))


def check_image(ctx, c):
    body = ctx.doc.element.body
    found = []
    for tag in ("wp:inline", "wp:anchor"):
        ns = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
        name = tag.split(":")[1]
        for el in body.iter(ns + name):
            info = {"type": "inline" if name == "inline" else "anchor"}
            ext = el.find("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent")
            if ext is not None:
                cx, cy = ext.get("cx"), ext.get("cy")
                if cx and cy:
                    info["w_cm"] = round(int(cx) / EMU_PER_CM, 2)
                    info["h_cm"] = round(int(cy) / EMU_PER_CM, 2)
            wrap = None
            for child in el:
                tag_name = child.tag.split("}")[-1]
                if tag_name.startswith("wrap"):
                    wrap = tag_name
            info["wrap"] = {"wrapTopAndBottom": "top_bottom", "wrapSquare": "square",
                            "wrapTight": "tight", "wrapThrough": "through",
                            "wrapNone": "in_front"}.get(wrap, wrap)
            found.append(info)
    if not found:
        return CheckResult(False, "word.image", str(c), "文档中无图片")
    ok = False
    note = str(found)
    for f in found:
        good = True
        if c.get("wrap") and f.get("wrap") not in (c["wrap"], "inline"):
            good = False
        if c.get("height_cm") and abs(f.get("h_cm", 0) - c["height_cm"]) > 0.3:
            good = False
        if c.get("width_cm") and abs(f.get("w_cm", 0) - c["width_cm"]) > 0.3:
            good = False
        if good:
            ok = True
            note = str(f)
            break
    return CheckResult(ok, "word.image", str({k: v for k, v in c.items() if k != "op"}), note)


def check_header(ctx, c):
    texts = []
    for s in ctx.doc.sections:
        try:
            texts.append("\n".join(p.text for p in s.header.paragraphs))
        except Exception:
            pass
    joined = "\n".join(texts)
    ok = c.get("text", "") in joined
    return CheckResult(ok, "word.header", c.get("text", ""), joined.strip()[:30] or "无页眉")


def check_replace(ctx, c):
    txt = ctx.full_text
    find, rep = c.get("find"), c.get("replace")
    left = txt.count(find) if find else 0
    got = txt.count(rep) if rep else 0
    ok = (left == 0 and got > 0)
    return CheckResult(ok, "word.replace", f"{find}→{rep}", f"残留{left}处，新词{got}处")


def _table(ctx):
    doc = ctx.doc
    return doc.tables[0] if doc.tables else None


def check_table_font(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.font", str(c.get("props")), "无表格")
    props = c.get("props", {})
    hit, total, sample = 0, 0, ""
    for row in t.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                for r in p.runs:
                    if not r.text.strip():
                        continue
                    f = _run_font(r)
                    ok = True
                    if props.get("name"):
                        nms = f.get("names") or ([f["name"]] if f["name"] else [])
                        ok = ok and any(props["name"] in (n or "") for n in nms)
                    if props.get("size_pt") is not None:
                        ok = ok and size_match(f["size"], props["size_pt"])
                    if props.get("color"):
                        ok = ok and norm_color(f["color"]) == props["color"]
                    if props.get("bold") is not None:
                        ok = ok and bool(f["bold"]) == bool(props["bold"])
                    if props.get("italic") is not None:
                        ok = ok and bool(f["italic"]) == bool(props["italic"])
                    if props.get("underline") is not None:
                        ok = ok and bool(f["underline"]) == bool(props["underline"])
                    total += 1
                    hit += 1 if ok else 0
                    if not sample:
                        sample = f"{f['name']}/{f['size']}pt"
    return CheckResult(ratio_ok(hit, total, 0.7), "word.table.font", str(props),
                       f"{hit}/{total} 处符合，样例 {sample}")


def check_table_font_rows(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.font_rows", str(c.get("props")), "无表格")
    props = c.get("props", {})
    rows = c.get("rows", [])
    hit, total, sample = 0, 0, ""
    for i in rows:
        if i > len(t.rows):
            continue
        for cell in t.rows[i - 1].cells:
            for p in cell.paragraphs:
                for r in p.runs:
                    if not r.text.strip():
                        continue
                    f = _run_font(r)
                    ok = True
                    if props.get("name"):
                        nms = f.get("names") or ([f["name"]] if f["name"] else [])
                        ok = ok and any(props["name"] in (n or "") for n in nms)
                    if props.get("size_pt") is not None:
                        ok = ok and size_match(f["size"], props["size_pt"])
                    if props.get("color"):
                        ok = ok and norm_color(f["color"]) == props["color"]
                    total += 1
                    hit += 1 if ok else 0
                    if not sample:
                        sample = f"{f['name']}/{f['size']}pt"
    return CheckResult(ratio_ok(hit, total, 0.7), "word.table.font_rows",
                       f"第{rows}行 {props}", f"{hit}/{total} 处符合，样例 {sample}")


def check_table_align(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.align", "水平居中", "无表格")
    hit, total = 0, 0
    for row in t.rows:
        for cell in row.cells:
            tcPr = cell._tc.find(qn("w:tcPr"))
            vcenter = tcPr is not None and tcPr.find(qn("w:vAlign")) is not None
            for p in cell.paragraphs:
                if not p.text.strip():
                    continue
                total += 1
                hcenter = ALIGN_MAP.get(p.alignment) == "center"
                if hcenter and (vcenter or not c.get("vertical")):
                    hit += 1
    return CheckResult(ratio_ok(hit, total, 0.7), "word.table.align", "水平居中",
                       f"{hit}/{total} 个单元格居中")


def check_table_delete_rows(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.delete_rows", str(c), "无表格")
    now = len(t.rows)
    if c.get("last") and ctx.orig is not None and ctx.orig.tables:
        base = len(ctx.orig.tables[0].rows)
        ok = now == base - c["last"]
        return CheckResult(ok, "word.table.delete_rows", f"删除最后{c['last']}行（原{base}行）",
                           f"现有{now}行")
    if c.get("first") and ctx.orig is not None and ctx.orig.tables:
        base = len(ctx.orig.tables[0].rows)
        ok = now == base - c["first"]
        return CheckResult(ok, "word.table.delete_rows", f"删除前{c['first']}行", f"现有{now}行")
    return CheckResult(False, "word.table.delete_rows", str(c),
                       f"现有{now}行（缺原始素材，无法比对）")


def check_table_borders(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.borders", str(c), "无表格")
    tblPr = t._tbl.find(qn("w:tblPr"))
    borders = tblPr.find(qn("w:tblBorders")) if tblPr is not None else None
    if borders is None:
        return CheckResult(False, "word.table.borders", str(c), "未设置边框")
    hit, total, sample = 0, 0, ""
    for side in borders:
        total += 1
        col = norm_color(side.get(qn("w:color")))
        sz = side.get(qn("w:sz"))
        pt = int(sz) / 8.0 if sz else None
        good = True
        if c.get("color") and col != c["color"]:
            good = False
        if c.get("width_pt") and (pt is None or abs(pt - c["width_pt"]) > 0.3):
            good = False
        hit += 1 if good else 0
        if not sample:
            sample = f"{col}/{pt}磅"
    return CheckResult(ratio_ok(hit, total, 0.8), "word.table.borders",
                       f"{c.get('color')} {c.get('width_pt')}磅", f"{hit}/{total} 边符合，样例 {sample}")


def check_table_fill(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.fill", str(c), "无表格")
    row_idx = c.get("row", 1)
    if row_idx > len(t.rows):
        return CheckResult(False, "word.table.fill", f"第{row_idx}行填充{c.get('color')}", "行数不足")
    hit, total, sample = 0, 0, ""
    for cell in t.rows[row_idx - 1].cells:
        tcPr = cell._tc.find(qn("w:tcPr"))
        shd = tcPr.find(qn("w:shd")) if tcPr is not None else None
        col = norm_color(shd.get(qn("w:fill"))) if shd is not None else None
        total += 1
        if col == c.get("color"):
            hit += 1
        if not sample:
            sample = str(col)
    return CheckResult(ratio_ok(hit, total, 0.7), "word.table.fill",
                       f"第{row_idx}行={c.get('color')}", f"{hit}/{total} 单元格符合，样例 {sample}")


def _tc_at(t, row1, col1):
    """按"行内第几个单元格"取 tc（1 起算）。

    注意这里用 tr.tc_lst 而不是 python-docx 的 row.cells：
    cells 会把横向合并的单元格重复展开，tc_lst 才是合并后的真实单元格序列，
    与官方"选定单元格(行号//列号)"的编号方式一致。
    """
    if row1 < 1 or row1 > len(t.rows):
        return None
    lst = t.rows[row1 - 1]._tr.tc_lst
    if col1 < 1 or col1 > len(lst):
        return None
    return lst[col1 - 1]


def _tc_text(tc):
    """取单元格文字。

    不能用 tc.itertext()：本项目的 docx 上它会把同一段文字重复吐 3 次
    （实测 5.docx 单元格 "普通用户" -> ['普通用户','普通用户','普通用户']），
    按 w:p / w:t 逐级取才稳。
    """
    out = []
    for p in tc.findall(qn("w:p")):
        out.append("".join(t.text or "" for t in p.iter(qn("w:t"))))
    return "".join(out).strip()


def check_table_text(ctx, c):
    """单元格文字比较（官方 22143）。

    官方大量用"合并后单元格里剩下什么字"来判定学生合并的区域对不对——
    因为合并后学生往往还要重新填充颜色，靠颜色已无法反推合并位置。
    """
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.text", str(c), "无表格")
    row1, col1 = c.get("row", 1), c.get("col", 1)
    tc = _tc_at(t, row1, col1)
    want = (c.get("text") or "").strip()
    if tc is None:
        ok = bool(c.get("not_exists"))
        return CheckResult(ok, "word.table.text", f"({row1},{col1})={want}",
                           "该单元格不存在" if ok else f"不存在第{col1}个单元格")
    got = _tc_text(tc)
    if c.get("not_exists"):
        return CheckResult(False, "word.table.text", f"({row1},{col1})不应存在",
                           f"实际存在：{got[:20]}")
    ok = (want in got) if c.get("contains") else (got == want)
    return CheckResult(ok, "word.table.text", f"({row1},{col1})={want}",
                       f"实际={got[:30]}")


def _grid_span(tc):
    """该 tc 覆盖的网格列数（横向合并后 = gridSpan）。"""
    tcPr = tc.find(qn("w:tcPr"))
    if tcPr is None:
        return 1
    gs = tcPr.find(qn("w:gridSpan"))
    if gs is None:
        return 1
    try:
        return max(1, int(gs.get(qn("w:val")) or 1))
    except (TypeError, ValueError):
        return 1


def _tc_fill(tc):
    tcPr = tc.find(qn("w:tcPr"))
    shd = tcPr.find(qn("w:shd")) if tcPr is not None else None
    return norm_color(shd.get(qn("w:fill"))) if shd is not None else None


def _color_regions(t, color):
    """找出表格里该颜色的"横向连续区域"：[(行号1起, 起始网格列0起, 结束列)]。

    只认覆盖 ≥2 个网格列的区域——单格本来就是"一个单元格"，不需要合并。
    """
    regions = []
    for ri, row in enumerate(t.rows, 1):
        cur = None                      # [起始列, 结束列]
        pos = 0
        for tc in row._tr.tc_lst:
            span = _grid_span(tc)
            if _tc_fill(tc) == color:
                if cur is not None and cur[1] == pos:
                    cur[1] = pos + span
                else:
                    if cur:
                        regions.append((ri, cur[0], cur[1]))
                    cur = [pos, pos + span]
            else:
                if cur:
                    regions.append((ri, cur[0], cur[1]))
                cur = None
            pos += span
        if cur:
            regions.append((ri, cur[0], cur[1]))
    return [(r, a, b) for r, a, b in regions if b - a >= 2]


def _covered_by_one_cell(t, row1, c0, c1):
    """结果表第 row1 行的网格列区间 [c0, c1) 是否被"单个" tc 覆盖（即已合并成一格）。"""
    if row1 < 1 or row1 > len(t.rows):
        return False
    pos = 0
    for tc in t.rows[row1 - 1]._tr.tc_lst:
        span = _grid_span(tc)
        if pos <= c0 and c1 <= pos + span:
            return True
        pos += span
    return False


def check_table_merge(ctx, c):
    t = _table(ctx)
    if t is None:
        return CheckResult(False, "word.table.merge", str(c.get("colors")), "无表格")
    colors = [x for x in (c.get("colors") or []) if x]

    # 精确判据（优先）：先在**原始素材**里定位"同色区域"，再要求结果里该区域已成单个单元格。
    # 旧实现只数"整表有几处合并"，而素材本身就带合并（如 50.docx 组员列的 gridSpan=5），
    # 于是这条判据恒真、完全反映不出学生到底合没合、合的是不是那块区域。
    if colors and ctx.orig is not None and ctx.orig.tables:
        ot = ctx.orig.tables[0]
        checked = 0
        for color in colors:
            for (ri, c0, c1) in _color_regions(ot, color):
                checked += 1
                if not _covered_by_one_cell(t, ri, c0, c1):
                    return CheckResult(
                        False, "word.table.merge",
                        f"第{ri}行第{c0 + 1}~{c1}列同色区域合并为一格",
                        f"未合并；该行仍是多个单元格（共 {len(t.rows[ri - 1]._tr.tc_lst)} 格）"
                        if ri <= len(t.rows) else "该行不存在（可能被误删）")
        if checked:
            return CheckResult(True, "word.table.merge",
                               f"{checked} 处同色区域各合并为一格", "通过")

    # 兜底：定位不到同色区域时，退回"结构上存在合并"的宽松判定
    merged = 0
    for row in t.rows:
        for tc in row._tr.tc_lst:
            if _grid_span(tc) > 1:
                merged += 1
            tcPr = tc.find(qn("w:tcPr"))
            vm = tcPr.find(qn("w:vMerge")) if tcPr is not None else None
            if vm is not None and vm.get(qn("w:val")) == "restart":
                merged += 1
    need = len(colors) or 1
    return CheckResult(merged >= need, "word.table.merge", f"至少{need}处合并",
                       f"检测到{merged}处合并")


OPS = {
    "word.font": check_font,
    "word.para": check_para,
    "word.columns": check_columns,
    "word.textbox": check_textbox,
    "word.page": check_page,
    "word.image": check_image,
    "word.header": check_header,
    "word.replace": check_replace,
    "word.table.font": check_table_font,
    "word.table.font_rows": check_table_font_rows,
    "word.table.align": check_table_align,
    "word.table.delete_rows": check_table_delete_rows,
    "word.table.borders": check_table_borders,
    "word.table.fill": check_table_fill,
    "word.table.merge": check_table_merge,
    "word.table.text": check_table_text,
}


def dispatch(ctx, c):
    fn = OPS.get(c.get("op"))
    if fn is None:
        return CheckResult(False, c.get("op", "?"), "", "未实现的算子")
    try:
        return fn(ctx, c)
    except Exception as e:
        return CheckResult(False, c.get("op", "?"), "", f"判分异常：{e}")
