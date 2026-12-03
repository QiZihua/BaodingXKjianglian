# -*- coding: utf-8 -*-
"""把题库转储（mdb → JSON）解析成程序内部结构。

官方题库里的东西一分为二：

* **素材**：``Exam/<题号>/<考场目录>/``（Office / Windows 题）、``Net/<站点>/``（因特网题）；
* **评分标准**：``rule`` 表里的一串指令 —— ``rule_pnt == 0`` 是"选定"（把光标
  移到某处），``rule_pnt > 0`` 是"断言"（对当前选定做检查，命中得分），
  ``rule_oper`` 决定与相邻规则的组合方式（``OR`` = 备选取最大值）。

参数不用猜：``prop_para`` 表逐条写明了每个属性的参数步骤（标签 / 输入类型 /
枚举表），``rule_para`` 就用 ``//`` 按步骤顺序填值。``property_x`` 是属性变体
（如"文档-页眉页脚文字比较"分"所有页眉 / 奇数页眉 / 偶数页眉"），rule 表用
``prop_no_x`` 引用。
"""
import re
from pathlib import Path

# 题型 → 科目代号 / 展示名（对应官方 qtype 表）
SUBJECTS = {
    21: ("win", "Windows"),
    22: ("word", "Word"),
    23: ("excel", "Excel"),
    25: ("net", "因特网"),
    27: ("ppt", "PowerPoint"),
}
# 反过来：科目代号 → 题型号
SUBJECT_TYPE = {v[0]: k for k, v in SUBJECTS.items()}
SUBJECT_TITLE = {k: v[1] for k, v in SUBJECTS.items()}

# 客观题题型
TYPE_SINGLE = 1     # 单项选择题（3 分）
TYPE_JUDGE = 5      # 判断题（2 分）


def _f(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default


def _s(v):
    return "" if v is None else str(v)


class Question:
    """一道题（操作题或客观题）。"""

    __slots__ = ("no", "qtype", "subject", "title", "stem", "pnt", "dir",
                 "options", "answer", "asset_dir", "exam_sub", "rules",
                 "index", "online")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))
        if self.rules is None:
            self.rules = []
        if self.options is None:
            self.options = []

    # ---- 展示 ----
    @property
    def kind(self):
        return SUBJECT_TITLE.get(self.qtype, "其他")

    @property
    def is_op(self):
        return self.qtype in SUBJECTS

    @property
    def is_choice(self):
        return self.qtype in (TYPE_SINGLE, TYPE_JUDGE)

    def label(self):
        """列表里显示的一行文字。"""
        if self.is_choice:
            t = "单选" if self.qtype == TYPE_SINGLE else "判断"
            return "[%s] %s" % (t, _first_line(self.stem, 40))
        d = self.exam_sub or self.no
        return "[%s] %s  %s" % (self.kind, self.no, d)

    def __repr__(self):
        return "<Q %s %s pnt=%s>" % (self.no, self.kind, self.pnt)


def _first_line(text, n):
    t = re.split(r"[\r\n]", _s(text))[0].strip()
    return t[:n] + ("…" if len(t) > n else "")


def parse_choice_stem(stem):
    """把客观题题面拆成 (题干, [选项…])。

    题面形如::

        因特网中计算机需要遵守的（   ）协议……
        A.NETBEUI
        B.IPX/SPX
        C.TCP/IP
        D.HTTP
    """
    lines = [x.rstrip() for x in _s(stem).split("\n")]
    stem_lines, options = [], []
    pat = re.compile(r"^\s*([A-Ha-h])\s*[.、．:：]\s*(.*)$")
    for ln in lines:
        m = pat.match(ln)
        if m:
            options.append((m.group(1).upper(), m.group(2).strip()))
        elif options:
            # 选项后续行并入最后一个选项
            if ln.strip():
                ch, txt = options[-1]
                options[-1] = (ch, (txt + " " + ln.strip()).strip())
        else:
            stem_lines.append(ln)
    title = "\n".join(stem_lines).strip()
    return title, options


class BankData:
    """一个题库的全部解析结果。"""

    def __init__(self, root, dump):
        self.root = Path(root)
        self.dump = dump
        self.stats = dict(dump.get("summary", {}))
        t = dump.get("tables", {})
        self.raw_questions = t.get("question", [])
        self.raw_rules = t.get("rule", [])
        self.raw_props = t.get("property", [])
        self.raw_para = t.get("prop_para", [])
        self.raw_variants = t.get("property_x", [])
        self.qtypes = {_s(r.get("type_id")): _s(r.get("type_name"))
                       for r in t.get("qtype", [])}
        self.groups = {_s(r.get("GRP_NO")): _s(r.get("GRP_NAME"))
                       for r in t.get("PROPERTY_GRP", [])}

        self.props = {}        # prop_no -> dict(name, qst_type, steps, ...)
        self.variants = {}     # prop_no_x -> dict(prop_no, name, prefix, template)
        self.questions = {}    # qst_no -> Question
        self.by_subject = {}   # subject -> [Question…]
        self.choice = []       # 客观题（单选+判断）
        # 未识别的题型代号：**不能静默跳过**——上游换题库若引入新题型，
        # 只在题数上"少了几道"是看不出来的，必须显式报出来。
        self.unknown_types = {}     # qst_type -> 题数
        self.unknown_samples = {}   # qst_type -> [qst_no…]（前几个，便于排查）
        self._build()

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def _build(self):
        # 1) 属性字典 + 参数规格
        for r in self.raw_props:
            pn = _s(r.get("prop_no"))
            if not pn:
                continue
            self.props[pn] = {
                "no": pn,
                "name": _s(r.get("prop_name")),
                "subno": _s(r.get("prop_subno")),
                "qst_type": r.get("qst_type"),
                "para_type": r.get("para_type"),
                "cmnt": _s(r.get("prop_cmnt")),
                "template": _s(r.get("rule_cmnt_template")),
                "steps": [],
            }
        steps = {}
        for r in self.raw_para:
            pn = _s(r.get("prop_no"))
            steps.setdefault(pn, []).append({
                "no": r.get("step_no"),
                "type": _s(r.get("fill_type")),
                "mode": r.get("fill_mode"),
                "label": _s(r.get("prop_label")),
                "list": _split_list(r.get("fill_list")),
                "default": r.get("fill_default"),
            })
        for pn, ss in steps.items():
            if pn in self.props:
                self.props[pn]["steps"] = sorted(
                    ss, key=lambda x: (x["no"] is None, x["no"]))
        for r in self.raw_variants:
            x = _s(r.get("prop_no_x"))
            if x:
                self.variants[x] = {
                    "no_x": x,
                    "prop_no": _s(r.get("prop_no")),
                    "name": _s(r.get("prop_name_x")),
                    "prefix": _s(r.get("para_prefix")),
                    "template": _s(r.get("rule_cmnt_template")),
                }

        # 2) 规则按题号归组（按 rule_no 排序，就是执行顺序）
        rules = {}
        for r in self.raw_rules:
            qn = _s(r.get("qst_no"))
            if not qn:
                continue
            rules.setdefault(qn, []).append(r)
        for qn in rules:
            rules[qn].sort(key=lambda r: (_f(r.get("rule_no"), 0), _f(r.get("rule_id"), 0)))
        self.rules = rules

        # 3) 题目
        for r in self.raw_questions:
            qn = _s(r.get("qst_no"))
            try:
                qtype = int(r.get("qst_type"))
            except Exception:
                self.unknown_types[-1] = self.unknown_types.get(-1, 0) + 1
                continue
            if not qn:
                continue
            if qtype not in SUBJECTS and qtype not in (TYPE_SINGLE, TYPE_JUDGE):
                self.unknown_types[qtype] = self.unknown_types.get(qtype, 0) + 1
                self.unknown_samples.setdefault(qtype, []).append(qn)
                continue
            stem = _s(r.get("qst_prm"))
            if qtype in (TYPE_SINGLE, TYPE_JUDGE):
                title, opts = parse_choice_stem(stem)
                q = Question(no=qn, qtype=qtype, subject=None, title=_s(r.get("qst_name")),
                             stem=title, pnt=_f(r.get("qst_pnt")), dir=_s(r.get("qst_dir")),
                             options=opts, answer=_s(r.get("qst_asw")).strip().upper(),
                             online=bool(r.get("qst_html") or ""))
                self.choice.append(q)
            else:
                sub = SUBJECTS[qtype][0]
                asset, exam_sub = self._resolve_asset(qn, qtype, stem)
                q = Question(no=qn, qtype=qtype, subject=sub, title=_s(r.get("qst_name")),
                             stem=stem, pnt=_f(r.get("qst_pnt")), dir=_s(r.get("qst_dir")),
                             asset_dir=asset, exam_sub=exam_sub,
                             rules=rules.get(qn, []))
                self.by_subject.setdefault(sub, []).append(q)
            self.questions[qn] = q

    def _resolve_asset(self, qno, qtype, stem):
        """定位题目的素材目录与考场目录名。

        Office / Windows：``Exam/<题号>/<考场目录>/``（恰好一层子目录）；
        因特网：题面里写"浏览网页 2601.html"，去 ``Net/`` 下找同名 html。

        因特网题的第二个返回值统一为 **None**：它没有"考场目录"这一层。
        官方 ``qst_asw`` 写的是 ``Net\\net2601\\2601.html``——网页连同 ``Net``
        这一级一起落在考生答题文件夹里，层级与 Office 题不同（Office 是
        ``Exam/<题号>`` 被整体替换成 ``Z:\\<题号>``，因特网则是原样保留 ``Net``）。
        若沿用站点目录名当考场目录，发卷后算出的路径会少一级
        （``Z:\\0801001\\net2601\\2601.html``），学生一打开就报"素材不存在"。
        """
        if qtype == 25:
            netdir = self.root / "Net"
            try:
                for d in sorted(netdir.iterdir()):
                    if not d.is_dir():
                        continue
                    for f in d.iterdir():
                        if f.suffix.lower() in (".html", ".htm") and f.name in stem:
                            return d, None
            except Exception:
                pass
            m = re.search(r"(\d{3,6})\.html", stem)
            if m and netdir.is_dir():
                for d in sorted(netdir.iterdir()):
                    if d.is_dir() and m.group(0) in [x.name for x in d.iterdir()]:
                        return d, None
            return None, None

        base = self.root / "Exam" / qno
        try:
            subs = [d for d in sorted(base.iterdir()) if d.is_dir()]
        except Exception:
            return None, None
        if len(subs) == 1:
            return subs[0], subs[0].name
        # 异常情况：有多层或多目录，取第一层作为素材根
        return (base, None) if subs else (base, None)

    # ------------------------------------------------------------------
    # 查询辅助
    # ------------------------------------------------------------------
    def subject_count(self, subject):
        return len(self.by_subject.get(subject, []))

    def counts(self):
        out = {k: len(v) for k, v in self.by_subject.items()}
        out["choice"] = len(self.choice)
        out["op"] = sum(len(v) for v in self.by_subject.values())
        out["total"] = out["op"] + out["choice"]
        return out

    def unknown_type_names(self):
        """未识别题型代号 → (展示名, 题数)。题库自带 qtype 字典优先取名。"""
        out = []
        for code, n in sorted(self.unknown_types.items()):
            name = self.qtypes.get(_s(code)) or ("未知题型(代号 %s)" % code)
            out.append((code, name, n))
        return out

    def unknown_note(self):
        """未识别题型的告警文本；没有则返回空串。"""
        rows = self.unknown_type_names()
        if not rows:
            return ""
        parts = ["%s %d 题" % (name, n) for _code, name, n in rows]
        return ("本题库有 %d 种题型当前版本不认识：%s。"
                % (len(rows), "、".join(parts)))

    def prop(self, prop_no):
        return self.props.get(_s(prop_no))

    def prop_name(self, prop_no, prop_no_x=None):
        """属性的展示名；有变体时用变体名。"""
        if prop_no_x and _s(prop_no_x) in self.variants:
            v = self.variants[_s(prop_no_x)]
            if v.get("name"):
                return v["name"]
        p = self.prop(prop_no)
        return p["name"] if p else "属性%s" % prop_no

    def steps_of(self, prop_no, prop_no_x=None):
        """参数步骤规格；变体属性可能改写前缀。"""
        p = self.prop(prop_no)
        return p["steps"] if p else []

    def split_para(self, rule):
        """把 rule_para 按 prop_para 的步骤切成参数列表。

        参数以 ``//`` 分隔；步骤数多于 1 时按顺序对齐，缺的补空串。
        """
        raw = _s(rule.get("rule_para"))
        parts = raw.split("//") if raw != "" else []
        n = len(self.steps_of(rule.get("prop_no"), rule.get("prop_no_x")))
        if n and len(parts) < n:
            parts = parts + [""] * (n - len(parts))
        return parts


def _fmt_pnt(v):
    return str(int(v)) if float(v) == int(v) else ("%.1f" % v)


def _split_list(s):
    """``fill_list`` 形如 ``YES//存在//NO//不存在`` → [(值, 标签), …]。"""
    s = _s(s)
    if not s:
        return []
    parts = [x.strip() for x in s.split("//")]
    out = []
    for i in range(0, len(parts) - 1, 2):
        out.append((parts[i], parts[i + 1]))
    if len(parts) % 2:
        out.append((parts[-1], parts[-1]))
    return out
