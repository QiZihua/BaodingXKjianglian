# -*- coding: utf-8 -*-
"""题库加载（7.0：官方题库形态）。

一个题库 = 官方下发的那个文件夹（``question.mdb`` + ``Exam/`` + ``Net/``）。
软件启动时：

1. 找到当前题库目录（见 config.current_bank）；
2. 用 32 位读取器把 ``question.mdb`` 转成 JSON（按内容哈希缓存）；
3. 解析成题目 / 规则 / 属性（bankdata.BankData）；
4. 再翻译成界面与判分共用的题目字典（保持 3.x 以来的字段形状，
   UI / 发卷 / 成绩记录都不必改动）。

**判分模型**（官方 rule 表的指令流）：``rule_pnt == 0`` 的规则是"选定"
（把光标移到某处），``rule_pnt > 0`` 的是"断言"（对当前选定检查，命中得分）；
``rule_oper == 'OR'`` 表示与下一条互为备选，取两者较大值。
"""
import json
import re
import zipfile
from pathlib import Path

from . import bankdata, config, mdbload
from . import rule_patch  # noqa: E402  # 评分规则修正（内置兜底，题库带 .rules 时用包里那份）

SUBJECT_NAME = {"word": "Word", "excel": "Excel", "ppt": "PPT", "win": "Windows",
                "net": "因特网", "choice": "选择题",
                "single": "单选题", "judge": "判断题"}

# 科目展示顺序（左侧树的顺序）
SUBJECT_ORDER = ["word", "excel", "ppt", "win", "net", "single", "judge"]

_CACHE = None
_BD = None          # 当前 BankData
_HINTS = None       # 当前题库的操作提示卡：{题号 code: [{target, pnt, path_hint}]}


class BankError(Exception):
    pass


# --------------------------------------------------------------------------
# 提示卡（hints.json，随题库整包热更新；不进 mdb）
# --------------------------------------------------------------------------
HINTS_FILE = "hints.json"


def _load_hints(path: Path) -> dict:
    """读取题库根目录的 ``hints.json``；缺文件 / 解析失败都降级为空，不阻断做题。

    结构：``{"version": 1, "questions": {<code>: {"points": [...]}}}``；
    每条 point 取 ``target``（操作目标）/ ``pnt``（分值）/ ``path_hint``（菜单路径）/
    ``sub``（这句要求对应的题面原句，7.0.7 起用于区分同名评分点）/
    ``rid`` + ``prop``（7.1.0 起该点对应的评分规则主键与算子号，全链路用它对齐）/
    ``merge_prev``（7.1.1 起：并入上一条显示，见下方注释）。
    """
    global _HINTS
    out: dict = {}
    try:
        f = path / HINTS_FILE
        if not f.exists():
            _HINTS = out
            return out
        data = json.loads(f.read_text(encoding="utf-8"))
        qs = data.get("questions") or {}
        if not isinstance(qs, dict):
            _HINTS = out
            return out
        for code, block in qs.items():
            if not isinstance(block, dict):
                continue
            points = []
            for pt in block.get("points") or []:
                if not isinstance(pt, dict):
                    continue
                path_hint = str(pt.get("path_hint") or "").strip()
                if not path_hint:
                    continue
                try:
                    pnt = float(pt.get("pnt") or 0)
                except (TypeError, ValueError):
                    pnt = 0.0
                try:
                    rid = int(pt.get("rid") or 0)
                except (TypeError, ValueError):
                    rid = 0
                item = {
                    "target": str(pt.get("target") or "").strip(),
                    "pnt": pnt,
                    "path_hint": path_hint,
                    # 题面原句（可空）：同名评分点只有靠它才分得清"要做的是哪一件事"
                    "sub": str(pt.get("sub") or "").strip(),
                    # 7.1.0：评分规则主键（负数 = rule_patch 补的规则）与算子号
                    "rid": rid,
                    "prop": str(pt.get("prop") or "").strip(),
                }
                # 7.1.1：``merge_prev`` = 这一点不是独立操作，只是上一条路径的后半段
                # （0301002：「分为两栏」与「添加分隔线」都在同一个「分栏」对话框里）。
                # 合并成一条显示：路径接上、分值相加；被并入的考点名/规则号留在
                # merged_targets / merged_rids 里，错题→提示仍能按考点名找回来。
                # ``merge_silent`` = 只并入分值、不追加路径：上一句已经把这一步
                # 说完了（0303001「内外边框粗细」那句里已经写了颜色和宽度，
                # 再把「内外边框颜色」那条接上去只会重复）。
                if pt.get("merge_prev") and points:
                    prev = points[-1]
                    steps = [s.strip() for s in path_hint.split("→") if s.strip()]
                    if not pt.get("merge_silent") and steps and not all(s in prev["path_hint"] for s in steps):
                        prev["path_hint"] = prev["path_hint"] + " → " + path_hint
                    prev["pnt"] = round(float(prev["pnt"]) + pnt, 2)
                    if item["target"]:
                        prev.setdefault("merged_targets", []).append(item["target"])
                    if rid:
                        prev.setdefault("merged_rids", []).append(rid)
                    continue
                points.append(item)
            if points:
                out[str(code).strip()] = points
    except Exception:
        # 解析损坏：本题提示为空，判分与做题不受影响
        out = {}
    _HINTS = out
    return out


def hints_of(code: str) -> list:
    """按题号取本题提示点；题库未装载或无提示时返回空列表。"""
    if _HINTS is None:
        return []
    return _HINTS.get(str(code or "").strip()) or []


# --------------------------------------------------------------------------
# 载入
# --------------------------------------------------------------------------
def _subject_of(qd):
    return qd.subject or ("choice" if qd.is_choice else None)


def _pick_target(exam_dir):
    """考场目录里学生要打开的那个文档（跳过 Office 临时锁文件）。"""
    if exam_dir is None:
        return None
    try:
        files = [f for f in exam_dir.iterdir()
                 if f.is_file() and not f.name.startswith("~$")]
    except Exception:
        return None
    if not files:
        return None
    prefer = (".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".mdb", ".html")
    files.sort(key=lambda f: (prefer.index(f.suffix.lower())
                              if f.suffix.lower() in prefer else 99, f.name))
    return files[0].name


# 题面里的"保存到考生答题文件夹下的 NET001 文件夹"→ NET001
_NET_DIR_RE = re.compile(r"考生答题文件夹[下中]的?\s*([A-Za-z]{2,}\d{1,4})")


def _net_answer_dir(qd):
    """因特网题的"答卷文件夹"名（每题不同：NET001…NET012）。

    题面写"保存到**考生答题文件夹下的 NET001 文件夹**中"，官方判分规则也用
    ``NET001\\小花.jpg`` 这个前缀，基准是考生答题文件夹（``Z:\\<题号>``）。
    考试时这一层是考场预置的空目录；我们发卷必须先造出来，否则学生无处存答案、
    判分必然 0 分（规则里的文件永远不存在）。

    取值优先级：判分规则首个路径段（最权威，且与判分器同源）→ 题面正则兜底。
    """
    for r in qd.rules or []:
        para = str(r.get("rule_para") or "").strip()
        m = re.match(r"([^\\/\s]+)[\\/]", para)
        if m and "." not in m.group(1):     # 含点的是文件名（小花.jpg），不是目录
            return m.group(1)
    m = _NET_DIR_RE.search(qd.stem or "")
    return m.group(1) if m else None


# 题面里的"小题"行首：1、…／1.…／（1）…（后面不能紧跟数字，免得把"1.5磅"当小题）
_SUB_LINE_RE = re.compile(r"^\s*[（(]?\s*(\d{1,2})\s*[、.．)）]\s*(?!\d)")
_QUOTE_RE = re.compile(r"[\"“”‘’《]([^\"“”‘’《》\s]{1,40})[\"“”‘’《》]")
_ASCII_TOK_RE = re.compile(r"[A-Za-z][A-Za-z0-9_\-.]*|\d+(?:\.\d+)?")


def _st(v):
    return "" if v is None else str(v)


def _stem_subs(stem):
    """把题面拆成**小题**列表（题面里 "1、…" / "1. …" / "（1）…" 各是一条）。

    这是"评分详情按小题分条显示"的依据：官方 rule 表并没有小题字段，
    只有逐"考点"的指令流，所以只能靠题面来定小题边界。

    编号必须**从 1 开始且连续**，否则认为题面结构不认识，返回空列表
    （调用方退回"按选定边界切分"的老展示方式）。
    """
    lines = [ln.strip() for ln in re.split(r"[\r\n]", _st(stem))]
    subs = []
    for ln in lines:
        if not ln:
            continue
        m = _SUB_LINE_RE.match(ln)
        if m:
            n = int(m.group(1))
            if n == len(subs) + 1:
                subs.append(_SUB_LINE_RE.sub("", ln).strip())
                continue
            if n <= len(subs):
                subs[-1] = (subs[-1] + ln).strip()      # 句中被换行，算续写
                continue
            return []                                   # 跳号：结构不认识
        if subs:
            subs[-1] = (subs[-1] + ln).strip()          # 小题的续行
    return subs if len(subs) >= 2 else []


def _tokens_of(text):
    """取出"有辨识度"的记号：引号内文字 + 英文/数字串。"""
    t = _st(text)
    return set(_QUOTE_RE.findall(t)), set(x.lower() for x in _ASCII_TOK_RE.findall(t))


def _bigrams(text):
    t = re.sub(r"[\s\u3000]", "", _st(text))
    return set(t[i:i + 2] for i in range(len(t) - 1)) or set(t)


def _chars(text):
    return set(re.sub(r"[\s\u3000]", "", _st(text)))


def _sim(group_text, sub_text):
    """计分点描述与题面小题的贴近度（越大越像）。

    引号里的词（文件名/对象名）最可靠，其次是英文数字记号，再看字面重合
    （二元组 + 单字）：官方考点说明常常是题面文字的缩写（"行间距类型" ↔
    "设置行距为固定值25磅"），单字重合是唯一还剩下的信号。
    """
    gq, ga = _tokens_of(group_text)
    sq, sa = _tokens_of(sub_text)
    s = 12.0 * len(gq & sq) + 6.0 * len(ga & sa)
    gb, sb = _bigrams(group_text), _bigrams(sub_text)
    if gb and sb:
        s += 5.0 * (2.0 * len(gb & sb) / (len(gb) + len(sb)))
    gc, sc = _chars(group_text), _chars(sub_text)
    if gc and sc:
        s += 1.5 * (2.0 * len(gc & sc) / (len(gc) + len(sc)))
    return s


def _assign_subs(texts, subs, hints=None):
    """把按顺序排列的计分点归到小题上（顺序单调不减，总分最大）。

    官方指令流与题面小题都是"从前往后"的，所以用一条单调对齐的动态规划：
    即使个别描述字面不像，也不会把后面的计分点归到前面的小题去。
    返回每个计分点的 1 基小题号。

    ``hints[i]`` = 第 i 个计分点的"题面说法"关键词（见 :func:`_group_hints`）：
    该小题文字里出现任何一个，就给这一格加权。词表是**人工整理的**，比字面
    重合可靠，用来纠正"考点名与题面说法对不上"造成的归错。
    """
    def _score(i, j):
        s = _sim(texts[i], subs[j])
        if hints:
            hs = hints[i] if i < len(hints) else None
            if hs and any(w and w in subs[j] for w in hs):
                s += _SUB_HINT_BONUS
        return s

    n, m = len(texts), len(subs)
    if not n or m < 2:
        return [1] * n
    NEG = -1e18
    dp = [[NEG] * m for _ in range(n + 1)]
    back = [[0] * m for _ in range(n + 1)]
    for j in range(m):
        dp[0][j] = 0.0
    for i in range(1, n + 1):
        for j in range(m):
            best, bj = NEG, j
            for k in range(j + 1):
                if dp[i - 1][k] > best:
                    best, bj = dp[i - 1][k], k
            if best <= NEG / 2:
                continue
            dp[i][j] = best + _score(i - 1, j)
            back[i][j] = bj
    j = max(range(m), key=lambda x: dp[n][x])
    out = [1] * n
    for i in range(n, 0, -1):
        out[i - 1] = j + 1
        j = back[i][j]
    return out


def _groups_of(asserts):
    """把断言序列按 ``rule_oper='OR'`` 切成"计分点"（一个计分点=一次得分机会）。"""
    out, i = [], 0
    while i < len(asserts):
        grp = [asserts[i]]
        while (str(asserts[i + len(grp) - 1].get("rule_oper") or "").strip().upper() == "OR"
               and i + len(grp) < len(asserts)):
            grp.append(asserts[i + len(grp)])
        out.append(grp)
        i += len(grp)
    return out


# 公式模板里的函数名（"=MIN(C?:H?)" → "MIN"）：题面几乎总会点名"使用 MIN 函数…"，
# 比"单元格计算公式"这种通用考点名可靠得多，是很好的"小题指纹"。
_FN_IN_PARA_RE = re.compile(r"=\s*([A-Za-z][A-Za-z0-9_.]*)\s*\(")

# 考点名片段 → 题面里通常的说法（命中小题即加权）。官方考点名（"单元格填充色"）与
# 题面（"分别填充为红色、黄色、蓝色"）常常对不上字面，只靠字面重合会把计分点归到
# 错误的小题（0502004 的三个"填充色"就曾被判给第 2 小题），这里把归属"掰"回来。
# 键是算子基础名里的子串，键之间**不要互相包含**，避免一条规则命中多组词。
_SUB_HINTS = (
    ("填充色",         ("填充", "底纹", "底色")),
    ("对象文字块颜色",  ("字体颜色", "文字颜色", "文字", "颜色")),
    ("单元格文字颜色",  ("字体颜色", "文字颜色", "文字", "颜色")),
    ("文本块文字颜色",  ("字体颜色", "文字颜色", "文字", "颜色")),
    ("单元格颜色",      ("字体颜色", "文字颜色", "颜色")),
    ("合并否",         ("合并",)),
    ("字体",           ("字体",)),
    ("字号",           ("字号", "大小")),
    ("切换",           ("切换",)),
    ("动画",           ("动画", "进入方式", "进入效果", "飞入", "退出", "强调")),
)
# PPT「选定对象」的对象代码 → 中文名（13 图片 / 17 文本框 / 19 表格，已由官方考点说明确认）
_PPT_OBJ_WORD = {"13": "图片", "17": "文本框", "19": "表格"}
_SUB_HINT_BONUS = 6.0          # 命中一个提示词的加权（量级≈一个英文记号，但低于引号词）
_OP_STAR_RE = re.compile(r"^\*+")


def _op_base(bd, rule):
    """算子基础名：去掉 ★/* 前缀与 ``(参数说明)``，与 ruleengine.base_name 同口径。"""
    n = bd.prop_name(rule.get("prop_no"), rule.get("prop_no_x")) or ""
    return _OP_STAR_RE.sub("", n.strip()).split("(")[0].strip()


def _group_text(grp, bd):
    """计分点的"字面指纹"：考点说明 + 公式模板里的函数名。"""
    parts = []
    for r in grp:
        parts.append((r.get("rule_cmnt") or "").strip()
                     or bd.prop_name(r.get("prop_no"), r.get("prop_no_x")) or "")
        parts.extend(_FN_IN_PARA_RE.findall(r.get("rule_para") or ""))
    return " ".join(parts)


def _group_hints(grp, bd):
    """该计分点在题面里"可能长什么样"的关键词（小题归并时加权用）。

    官方 rule 只有考点、没有小题，归并只能靠题面文字；而考点名常与题面说法对不上
    字面，所以补一层**人工整理的**对照词（以及 PPT 对象代码→中文名），只做加权，
    不改变判分。
    """
    out = set()
    for r in grp:
        base = _op_base(bd, r)
        for key, words in _SUB_HINTS:
            if key in base:
                out.update(words)
        if "选定对象" in base:
            code = (bd.split_para(r) or [""])[0].strip()
            w = _PPT_OBJ_WORD.get(code)
            if w:
                out.add(w)
    return out


def _group_steps(qd, bd):
    """把规则指令流切成"步骤"，并给每个计分点标上**题面小题号**。

    每一步 = 一串"选定" + 随后的"断言"，这是**判分的执行单元**：引擎先跑选定、
    再跑断言，同一步内的断言共用同一份选定上下文。所以这里**只切不并**——
    跨选定合并会让前面的断言读到后面的选定，判分直接算错。

    官方 rule 表只有"考点"、没有"小题"，一个执行步里常常混着两个小题的考点
    （Windows 题尤其明显：两个小题之间没有选定分隔）。于是用题面把每个计分断言
    归到"第几小题"（写在规则上：``_sub`` / ``_sub_text``），界面据此把评分详情
    **按小题分条**显示，而判分本身仍按原来的执行单元跑。
    """
    raw = []
    cur = {"select": [], "asserts": []}
    for r in qd.rules:
        pnt = float(r.get("rule_pnt") or 0)
        if pnt == 0:
            if cur["asserts"]:
                raw.append(cur)
                cur = {"select": [], "asserts": []}
            cur["select"].append(r)
        else:
            cur["asserts"].append(r)
    if cur["select"] or cur["asserts"]:
        raw.append(cur)

    # 全题的计分点（按执行顺序），逐个归到题面小题
    groups = []
    for st in raw:
        groups.extend(_groups_of(st["asserts"]))
    subs = _stem_subs(qd.stem)
    if subs and groups:
        idx = _assign_subs([_group_text(g, bd) for g in groups], subs,
                           [_group_hints(g, bd) for g in groups])
        for gi, grp in enumerate(groups):
            sub = idx[gi] if gi < len(idx) else None
            for r in grp:
                r["_sub"] = sub
                r["_sub_text"] = subs[sub - 1] if sub else ""

    # 分值：同一计分点内 OR 串起来的取 max，其余相加
    out = []
    for st in raw:
        gs = _groups_of(st["asserts"])
        score = sum(max(float(x.get("rule_pnt") or 0) for x in g) for g in gs)
        alts = sum(len(g) for g in gs if len(g) > 1)
        first = st["asserts"][0] if st["asserts"] else None
        out.append({
            "desc": _step_desc(st, bd),
            "score": round(score, 2),
            "select": st["select"],
            "asserts": st["asserts"],
            "alternatives": alts,
            "sub": (first or {}).get("_sub"),
            "sub_text": (first or {}).get("_sub_text") or "",
        })
    return out


def _is_placeholder(text):
    """官方有些步骤名是 `文件-?` 这类占位符，不能直接展示给学生。"""
    t = (text or "").strip()
    return (not t) or t.endswith("?") or t.endswith("-") or len(t) <= 2


def _step_desc(st, bd):
    """步骤名：优先用**计分点**的官方描述，占位符则退回属性名。"""
    names = []
    for r in st["asserts"]:
        c = (r.get("rule_cmnt") or "").strip()
        if c and not _is_placeholder(c) and c not in names:
            names.append(c)
    if not names:
        for r in st["select"]:
            c = (r.get("rule_cmnt") or "").strip()
            if c and not _is_placeholder(c) and c not in names:
                names.append(c)
    if not names:
        pool = st["asserts"] or st["select"]
        for r in pool:
            n = bd.prop_name(r.get("prop_no"), r.get("prop_no_x"))
            if n and n not in names:
                names.append(n)
            break
    desc = "；".join(names) if names else "（未命名步骤）"
    # 上限放宽到 60：一个小题常由 3 个考点拼成（如 0621001"练习文件夹/资料/图片"），
    # 42 会把最后一个考点截成"新建一个名为"图…"，看不出到底要建什么。
    return desc if len(desc) <= 60 else desc[:59] + "…"


def step_rows(steps, bd):
    """把"执行步"按**题面小题**拆成展示行（只给界面用，不参与判分）。

    判分的执行单元（``_group_steps`` 出来的 ``steps``）只按"选定"切分、**只切不并**，
    所以一个执行步里常常混着两个小题的考点——0502011 的"合并居中 / 字体 / 字号"
    与"MIN 公式"就在同一步里，界面直接展示会把两个小题拼成一行、分值并成 10 分。

    这里按每个断言的 ``_sub`` 切成**连续段**：``_sub`` 全题单调不减，同一小题的断言
    必然相邻；段边界只会落在 OR 备选组之间，不会把一组备选拆开（同组共享一个 ``_sub``）。
    返回项与 ``_group_steps`` 的步同结构（desc/score/asserts/sub…），界面沿用原渲染即可。
    题面小题识别不出来时（``_sub`` 全是 None）原样返回，展示行为与改动前完全一致。
    """
    out = []
    for st in steps:
        asserts = st.get("asserts") or []
        if asserts:
            runs = []                       # [(小题号, [断言…])]，同小题的断言必相邻
            for r in asserts:
                sub = r.get("_sub")
                if runs and runs[-1][0] == sub:
                    runs[-1][1].append(r)
                else:
                    runs.append((sub, [r]))
        else:
            runs = []
        if len(runs) < 2:                   # 单段（或没断言）：原样保留
            out.append(st)
            continue
        sel = st.get("select") or []
        for sub, rs in runs:
            gs = _groups_of(rs)
            score = sum(max(float(x.get("rule_pnt") or 0) for x in g) for g in gs)
            out.append({
                "desc": _step_desc({"select": sel, "asserts": rs}, bd),
                "score": round(score, 2),
                "select": sel,
                "asserts": rs,
                "alternatives": sum(len(g) for g in gs if len(g) > 1),
                "sub": sub,
                "sub_text": (rs[0].get("_sub_text") or "") if rs else "",
            })
    return out


def _question_dict(qd, bd):
    """BankData.Question → 界面/判分共用的题目字典。"""
    subj = _subject_of(qd)
    try:
        qid = int(qd.no)
    except Exception:
        qid = abs(hash(qd.no)) % (10 ** 9)
    asset = None
    exam_dir_name = qd.exam_sub
    target = None
    answer_dir = None
    if qd.is_op and qd.asset_dir is not None:
        ad = Path(qd.asset_dir)
        # asset_dir 是"要整份复制到练习盘的素材目录"：
        #   Office / Windows → Exam/<题号>/<考场目录>（含目标文档的那层）；
        #   因特网           → Net/<站点>（题库里就这个形态）。
        # 卷面层级两者不同：Office 把 Exam/<题号> 换成 Z:\<题号>，所以素材根要
        # 上提一级（取父级 Exam/<题号>），学生看到才是 Z:\0301001\WORD01\1.docx；
        # 因特网则原样保留 Net 这一级（官方 qst_asw = Net\net2601\2601.html），
        # 于是卷面是 Z:\0801001\Net\net2601\2601.html。
        root_dir = ad if (subj == "net" or not exam_dir_name) else ad.parent
        try:
            asset = str(root_dir.relative_to(bd.root)).replace("\\", "/")
        except Exception:
            asset = str(root_dir).replace("\\", "/")
        target = _pick_target(ad)
        if subj == "net":
            # 学生要把答卷存进的文件夹（NET001…），考试时由考场预置、我们发卷时建
            answer_dir = _net_answer_dir(qd)
    if qd.is_choice:
        qtype = "single" if qd.qtype == bankdata.TYPE_SINGLE else "judge"
        opts = [(c, t) for c, t in qd.options]
    else:
        qtype = None
        opts = []
    # 操作提示卡：选择/判断题不出提示；操作题按题号从 hints.json 取（没有则空）
    hints = [] if qd.is_choice else hints_of(qd.no)
    d = {
        "id": qid,
        "code": qd.no,
        "no": qd.no,
        "type": subj,
        "qtype": qtype,
        "stem": (qd.stem or "").strip(),
        "desc": "",
        "pnt": float(qd.pnt or 0),
        "asset_dir": asset,
        "exam_dir": exam_dir_name,
        "answer_dir": answer_dir,
        "target": target,
        "judge_rel": None,
        "options": opts,
        "answer": qd.answer or "",
        "steps": _group_steps(qd, bd) if qd.is_op else [],
        "hints": hints,
    }
    return d


def _translate(bd):
    """BankData → {科目: [题目字典…]}（含 choice 桶 single/judge）。"""
    bank = {k: [] for k in SUBJECT_ORDER}
    for qd in bd.questions.values():
        subj = _subject_of(qd)
        if subj is None:
            continue
        d = _question_dict(qd, bd)
        if qd.is_choice:
            bank["single" if qd.qtype == bankdata.TYPE_SINGLE else "judge"].append(d)
        else:
            bank[subj].append(d)
    for k in bank:
        bank[k].sort(key=lambda q: (len(q.get("code") or ""), q.get("code") or ""))
    return bank


def _load_current(b):
    """载入指定题库目录；返回 (status, message, stats)。"""
    global _CACHE, _BD
    path = Path(b)
    if not config.is_bank(path):
        return "error", (f"该目录不是有效题库：{path}\n"
                         f"题库目录里必须有 {config.BANK_MDB_NAME}。"), {}
    try:
        dump = mdbload.load(path)
    except mdbload.MdbError as e:
        return "error", str(e), {}
    except Exception as e:
        return "error", "读取题库失败：%s: %s" % (type(e).__name__, e), {}

    bd = bankdata.BankData(path, dump)
    # ★ 7.0：评分规则修正固定走内置 rule_patch（5.11/6.4 的题库 `.rules/`
    #   热更已下线）—— 题库换了也要重装，规则必须和程序同批。
    from . import rule_patch as _rp
    _rp.patch_bankdata(bd)     # 评分规则修正（0502023/026/11042/11047/011）
    _BD = bd
    _load_hints(path)                      # 操作提示卡（hints.json，可缺省）
    _CACHE = _translate(bd)
    c = bd.counts()
    op = sum(bd.subject_count(s) for s in ("word", "excel", "ppt", "win", "net"))
    stats = {
        "questions": op,
        "choice": c.get("choice", 0),
        "total": c.get("total", 0),
        "by_subject": {s: bd.subject_count(s) for s in ("word", "excel", "ppt", "win", "net")},
        "steps": sum(len(q["steps"]) for q in all_questions() if q.get("steps")),
        "rules": len(bd.raw_rules),
        # 未识别的题型代号：上游换题库后如果出现，必须让老师看见（否则只是"少了几题"）
        "unknown_types": dict(bd.unknown_types),
    }
    msg = ("题库「%s」：操作题 %d 题（Word %d / Excel %d / PPT %d / Windows %d / 因特网 %d）"
           "，选择判断 %d 题" % (
               config.bank_name(path), op,
               bd.subject_count("word"), bd.subject_count("excel"),
               bd.subject_count("ppt"), bd.subject_count("win"),
               bd.subject_count("net"), c.get("choice", 0)))
    note = bd.unknown_note()
    if note:
        msg += "　⚠ " + note + "请联系开发者更新程序后再使用这批题。"
    return "ok", msg, stats


def bankdata_obj():
    """当前题库的解析对象（判分引擎用）。"""
    return _BD


def ensure_default_bank():
    """首次运行时把随包附带的默认题库解压到「题库」目录。

    随包用的是 **zip**（PyInstaller / NSIS 都不复制空目录，而题库里的空目录
    正是学生要往里放东西的位置）；解压后题库就是普通文件夹，之后老师随时
    可以用新题库替换或追加。
    """
    try:
        if config.list_bank_dirs():
            return None
        z = config.find_data("default_bank.zip")
        if not z.exists():
            return None
        root = config.banks_root()
        root.mkdir(parents=True, exist_ok=True)
        tmp = root.parent / (root.name + "_tmp_extract")
        if tmp.exists():
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(tmp)
        # 解压到临时目录再整体搬过去：中途失败不会在题库目录留下半个题库
        import shutil
        for item in tmp.iterdir():
            dst = root / item.name
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True) if dst.is_dir() else dst.unlink()
            shutil.move(str(item), str(dst))
        shutil.rmtree(tmp, ignore_errors=True)
        config.reset_cache()
        return z
    except Exception:
        return None


def autoload():
    """启动时调用：载入当前题库。返回 (status, message, stats)。"""
    ensure_default_bank()
    b = config.current_bank()
    if b is None:
        return ("empty",
                "未找到题库。请把题库文件夹（含 %s）复制到「题库」目录后重启，"
                "或点『题库…』选择题库。" % config.BANK_MDB_NAME, {})
    return _load_current(b)


def load_bank(path):
    """切换/载入指定题库目录。"""
    p = Path(path)
    if not config.is_bank(p):
        return False, (f"该目录不是有效题库：{path}\n"
                       f"题库目录里必须有 {config.BANK_MDB_NAME}。")
    status, msg, _ = _load_current(p)
    if status != "ok":
        return False, msg
    config.set_current_bank(p)
    return True, msg


def reload():
    """清缓存后重载当前题库（题库文件被替换后调用）。"""
    global _CACHE, _BD, _HINTS
    _CACHE = None
    _BD = None
    _HINTS = None
    b = config.current_bank()
    if b is None:
        return "empty", "未找到题库。", {}
    return _load_current(b)


def load_all(force=False):
    """返回 {科目: [题目字典…]}；未载入时自动载入当前题库。"""
    global _CACHE
    if _CACHE is None or force:
        if force:
            reload()
        if _CACHE is None:
            st, msg, _ = autoload()
            if st != "ok" and _CACHE is None:
                _CACHE = {k: [] for k in SUBJECT_ORDER}
    return _CACHE


# --------------------------------------------------------------------------
# 查询
# --------------------------------------------------------------------------
def bucket(q):
    """左侧题目树的归类键：操作题按科目，选择题按单选/判断分组。"""
    t = q.get("type")
    if t == "choice":
        return "single" if q.get("qtype") == "single" else "judge"
    if t in ("single", "judge"):
        return t
    return t


def subject_label(q):
    """题目所属题型的展示名（单选/判断/Word…）。"""
    t = q.get("type")
    if t == "choice":
        return "单选题" if q.get("qtype") == "single" else "判断题"
    return SUBJECT_NAME.get(t, t or "")


def all_questions():
    bank = load_all()
    out = []
    for subj in SUBJECT_ORDER:
        out.extend(bank.get(subj) or [])
    return out


def get_question(qid):
    for q in all_questions():
        if q.get("id") == qid:
            return q
    return None


def qid_labels():
    """题库每题的**断言考点全集**（与判分 ``failed_items.label`` 同口径）。

    返回 ``{qid_int: [label, ...]}``；题库未载入时返回 ``{}``。学情诊断据此把
    「交过这道题」纳入模块覆盖，避免满分题（无错点记录）在模块掌握度里缺失。
    选定类规则（``rule_pnt == 0``）只定位、不计分，不计入全集。
    """
    out = {}
    bd = _BD
    if bd is None:
        return out
    for qno, q in getattr(bd, "questions", {}).items():
        try:
            qid = int(qno)
        except Exception:
            continue
        labels, seen = [], set()
        for r in getattr(q, "rules", []) or []:
            try:
                pnt = float(r.get("rule_pnt") or 0)
            except Exception:
                pnt = 0
            if pnt <= 0:
                continue
            lab = (r.get("rule_cmnt") or "").strip()
            if not lab:
                raw = bd.prop_name(r.get("prop_no"), r.get("prop_no_x")) or ""
                lab = re.sub(r"^\*+", "", raw.strip()).split("(")[0].strip()
            lab = (lab or "").strip()
            if lab and lab not in seen:
                seen.add(lab)
                labels.append(lab)
        if labels:
            out[qid] = labels
    return out


def stats():
    bank = load_all()
    return {k: len(v) for k, v in bank.items() if v}


def missing_assets():
    """返回素材缺失的题（存在则判分一定失败，需要提前暴露）。"""
    b = config.current_bank()
    miss = []
    if not b:
        return miss
    root = Path(b)
    for q in all_questions():
        d = q.get("asset_dir")
        if not d:
            continue
        p = root / d
        if not p.exists():
            miss.append((q.get("code") or q.get("id"), q.get("type"), d + "/"))
            continue
        if q.get("type") == "win":
            if not any(x.is_dir() for x in p.iterdir()):
                miss.append((q.get("code") or q.get("id"), "win",
                             d + "/（初始文件夹缺失）"))
    return miss


def counts():
    """给界面用的题数汇总。"""
    bank = load_all()
    op = sum(len(bank.get(s) or []) for s in ("word", "excel", "ppt", "win", "net"))
    ch = sum(len(bank.get(s) or []) for s in ("single", "judge"))
    return {"op": op, "choice": ch, "total": op + ch,
            "by_subject": {s: len(bank.get(s) or []) for s in SUBJECT_ORDER}}



# ---------------------------------------------------------------- 下发计时（5.1.1）
# 题型 → 单题预设时长。口径来自教研：操作题 3 分钟、选择判断 2 分钟；
# 具体秒数由教师端 flags 提供（timer.op_sec / timer.choice_sec），这里只负责分类。
CHOICE_KEYS = ("single", "judge")


def time_plan(qids, presets=None):
    """按题型算本轮自动时长。

    返回 ``(总秒数, 操作题数, 选择判断题数)``。同一个 qid 重复勾选只算一次。
    认不出题型的题按操作题算（宁可多给时间，也别让学生做不完）。
    """
    presets = presets or {"op": 180, "choice": 120}
    want = {int(x) for x in (qids or []) if str(x).strip().isdigit()}
    if not want:
        return 0, 0, 0
    try:
        data = load_all()
    except Exception:
        data = {}
    op_n = choice_n = 0
    seen = set()
    for key, qs in (data or {}).items():
        for q in qs or []:
            try:
                qid = int(q.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if qid not in want or qid in seen:
                continue
            seen.add(qid)
            if key in CHOICE_KEYS:
                choice_n += 1
            else:
                op_n += 1
    rest = len(want) - op_n - choice_n       # 题库里找不到的，按操作题兜底
    if rest > 0:
        op_n += rest
    return (op_n * int(presets["op"]) + choice_n * int(presets["choice"]),
            op_n, choice_n)
