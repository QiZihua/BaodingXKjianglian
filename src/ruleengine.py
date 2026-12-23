# -*- coding: utf-8 -*-
"""官方评分标准（rule 表指令流）的解释器。

官方题库的评分标准是一串**指令**：

* ``rule_pnt == 0`` —— **选定**：把"当前上下文"移到某个位置
  （段落 / 文本块 / 表格单元格 / 幻灯片 / 对象 / 文件）；
* ``rule_pnt > 0`` —— **断言**：对当前上下文做检查，命中得分；
* ``rule_oper == 'OR'`` —— 与下一条互为**备选**，取两者较大值。

本模块负责跑这串指令，把结果整理成 checker.common.Report。每条指令由
"属性"决定怎么执行；属性名（去掉 ``(...)`` 参数说明与 ``★`` 前缀）就是
算子键，算子按科目族注册（见文件末尾的 selector / assertion 装饰器）。

未实现的属性不会静默算错：会记进 ``report.unimplemented``，界面上能看见
"哪些考点还没做"，而不是莫名其妙 0 分。
"""
import os
import re
from pathlib import Path

from .checker.common import CheckResult, Report, StepResult

# 科目 → 官方 qst_type
SUBJECT_TYPE = {"win": 21, "word": 22, "excel": 23, "net": 25, "ppt": 27}

_STAR = re.compile(r"^\*+")


def base_name(name):
    """``***Ppt2003-自定义动画-选定动画(动画序号)`` → ``Ppt2003-自定义动画-选定动画``。"""
    n = _STAR.sub("", (name or "").strip())
    return n.split("(")[0].strip()


def _truthy(v):
    return str(v).strip().upper() in ("YES", "Y", "TRUE", "1", "是")


def _int(v, default=0):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


# 官方 Windows 题把「移动 / 重命名」拆成一条不计分的源位置选定（//NO）
# 和一条计分的目标位置断言（//YES）。只跑断言会把「复制」也算对，
# 所以下面几个小工具在判定前把这类选定还原成必要条件。
_FS_EXIST_NAMES = ("文件是否存在", "文件夹是否存在")


def _fs_rule_info(eng, rule):
    """文件系统存在性规则 → 归一化信息；其它规则返回 None。"""
    name = eng.base(rule)
    if name not in _FS_EXIST_NAMES:
        return None
    parts = eng.parts(rule)
    if len(parts) < 2:
        return None
    p = eng.sub(parts[0])
    if p is None:
        return None
    return {
        "rule": rule,
        "kind": "file" if name == "文件是否存在" else "dir",
        "want": _truthy(parts[1]),
        "path": p,
        "rel": parts[0],
        "name": os.path.normcase(p.name),
        "parent": os.path.normcase(str(p.parent)),
    }


def _fs_exists(info):
    try:
        return (info["path"].is_file() if info["kind"] == "file"
                else info["path"].is_dir())
    except Exception:
        return False


def _same_move_object(a, b):
    """a / b 是否像同一个对象的「源位置 → 目标位置」。

    * 同名（移动 / 复制路径不同名不变）；
    * 同类且同一父目录（重命名）。
    """
    if a["kind"] != b["kind"]:
        return False
    return a["name"] == b["name"] or a["parent"] == b["parent"]


# --------------------------------------------------------------------------
# 算子注册表
# --------------------------------------------------------------------------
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


class Engine:
    """一次判分的执行上下文。"""

    def __init__(self, question, bd, root=None, target=None, original=None):
        self.q = question
        self.bd = bd
        self.root = Path(root) if root else None
        self.target = Path(target) if target else None
        self.original = Path(original) if original else None
        self.sel = {}            # 当前选定
        self._step_sel_paths = []  # 当前步 select 定位的候选路径（供"存在"型断言宽匹配）
        self._grp = -1           # 当前所在的"备选组"编号（同组只算一个）
        self._grp_n = 0          # 备选组计数器（全题唯一，界面按它归并）
        self.missing = {}        # 属性名 -> 涉及分值
        self._step_move_gates = {}  # 当前步骤的「移动/重命名」必要条件
        self._doc = None
        self._doc_ready = False

    # ---------------- 通用工具 ----------------
    def parts(self, rule):
        return self.bd.split_para(rule)

    def base(self, rule):
        return base_name(self.bd.prop_name(rule.get("prop_no"), rule.get("prop_no_x")))

    def prop_label(self, rule):
        return self.bd.prop_name(rule.get("prop_no"), rule.get("prop_no_x"))

    def sub(self, rel):
        """把规则里的相对路径解析到考生答题文件夹下。"""
        rel = str(rel or "").replace("\\", "/").strip().strip("/")
        base = self.root
        if base is None:
            base = Path(".")
        # 防御：题库里的相对路径不应逃出答题文件夹
        p = (base / rel)
        try:
            p.resolve().relative_to(Path(base).resolve())
        except Exception:
            return None
        return p

    def doc(self):
        """Office 文档上下文（按需创建）。

        ★ 三科必须**分开导入**：
          以前是一句 `from .checker import excel, ppt, word`，一次导入三科。
          只要有一科缺依赖（4.0 的 sidecar 排除了 PIL，而 python-pptx 顶层
          就 import PIL）→ 整句抛异常 → 连 Word/Excel 的文档也读不到 →
          学生明明做了题，却判 0 分、且每条"期望/实际"都是空的。
          分开导入，一科坏只坏一科；真坏时错误也说得清是哪科。
        """
        if self._doc_ready:
            return self._doc
        self._doc_ready = True
        subj = self.q.get("type")
        try:
            if subj == "word":
                from .checker import word
                self._doc = word.WordCtx(str(self.target), str(self.original or ""),
                                         question=self.q)
            elif subj == "excel":
                from .checker import excel
                self._doc = excel.ExcelCtx(str(self.target), str(self.original or ""))
            elif subj == "ppt":
                from .checker import ppt
                self._doc = ppt.PptCtx(str(self.target), str(self.original or ""))
        except Exception as e:
            self._doc = None
            self._doc_error = "%s: %s" % (type(e).__name__, e)
        return self._doc

    def note_missing(self, rule, why=""):
        name = self.base(rule)
        pnt = float(rule.get("rule_pnt") or 0)
        self.missing[name] = self.missing.get(name, 0.0) + pnt

    def _move_gates(self, step):
        """把本步的「移动/重命名」选定补齐成断言的必要条件。

        官方 Windows 题常把源位置写成 ``pnt=0`` 的选定（``//NO``），
        只给目标位置（``//YES``）计分。旧版只跑计分断言，于是学生
        「复制」过去、源文件仍留在原处，照样满分（607001 等）。
        反过来 061134001 把目标位置写成选定、源位置不存在写成计分断言，
        学生直接删掉源文件、目标里没有文件也会白拿这一分。

        这里按**同一步、同类对象**把两者配对，给对应断言挂上前置条件：
        * 源 //NO + 目标 //YES：目标得分前，源必须已消失；
        * 源 //NO（计分）+ 目标 //YES（选定）：源得分前，目标必须已到位。

        0611001 第 1 步的源 //NO 与另一条目标 //YES 是官方给的**备选**
        （先新建、后移动两种中间状态都要认），不是硬前置，故同类 YES
        选定存在时跳过；第 2 步只有源 //NO，则正常约束。
        """
        if (self.q.get("type") or "") != "win":
            return {}
        sels = [x for x in (_fs_rule_info(self, r) for r in step.get("select") or [])
                if x]
        if not sels:
            return {}
        asserts = step.get("asserts") or []
        no_sels = [s for s in sels if not s["want"]]
        yes_sels = [s for s in sels if s["want"]]
        gates = {}

        # 源应消失 + 目标应存在：只给「像同一个对象」的目标断言加闸，
        # 同一步里另一个小题（如 607001 的删除 example.txt）不受影响。
        for src in no_sels:
            if any(y["kind"] == src["kind"] for y in yes_sels):
                continue
            for r in asserts:
                dst = _fs_rule_info(self, r)
                if not dst or not dst["want"] or not _same_move_object(src, dst):
                    continue
                if _fs_exists(src):
                    gates[id(r)] = "源对象仍在原位置，属于复制不是移动/重命名"

        # 目标应存在（选定）+ 源应不存在（计分）：防止「只删不搬」。
        for dst in yes_sels:
            for r in asserts:
                src = _fs_rule_info(self, r)
                if not src or src["want"] or not _same_move_object(src, dst):
                    continue
                if not _fs_exists(dst):
                    gates[id(r)] = "目标位置没有该对象，不能只删除源文件"

        return gates

    # ---------------- 执行 ----------------
    def do_select(self, rule) -> CheckResult:
        parts = self.parts(rule)
        fn = SELECTORS.get(self.base(rule))
        if fn is None:
            self.note_missing(rule)
            return CheckResult(False, self.base(rule), "", "",
                               "选定方式未实现：%s" % self.prop_label(rule))
        try:
            ok = fn(self, rule, parts)
        except Exception as e:
            return CheckResult(False, self.base(rule), "", "",
                               "选定出错：%s: %s" % (type(e).__name__, e))
        # kind="sel"：这条只是"把光标移到某处"，不计分，界面不必展示
        sp = self.sel.get("path")
        ex = self.sel.get("expect_exist")
        if sp is not None:
            self._step_sel_paths.append((sp, ex))   # (路径, 期望存在 YES/NO)，供宽匹配
        return CheckResult(bool(ok), self.base(rule), "", "",
                           "" if ok else "未定位到目标", "sel")

    def do_assert(self, rule) -> CheckResult:
        parts = self.parts(rule)
        fn = ASSERTS.get(self.base(rule))
        if fn is None:
            self.note_missing(rule)
            res = CheckResult(False, self.base(rule), "", "",
                              "判分项未实现：%s" % self.prop_label(rule))
        else:
            try:
                r = fn(self, rule, parts)
            except Exception as e:
                res = CheckResult(False, self.base(rule), "", "",
                                  "判分出错：%s: %s" % (type(e).__name__, e))
            else:
                if isinstance(r, CheckResult):
                    res = r
                else:
                    ok, expect, actual = ((r + ("", "", ""))[:3] if isinstance(r, tuple)
                                          else (bool(r), "", ""))
                    res = CheckResult(bool(ok), self.base(rule), expect, actual,
                                      "" if ok else "不符合要求")
        # 移动/重命名的必要条件（见 _move_gates）：官方 pnt=0 的源位置选定
        # 不直接计分，但目标得分必须建立在「源已消失」之上。
        why = self._step_move_gates.get(id(rule))
        if why:
            res = CheckResult(False, res.op, res.expect, res.actual, why,
                              label=res.label)
        # 展示名优先用官方考点说明（rule_cmnt）：界面上"移动"我的作文.docx""比
        # 算子名"文件是否存在"好懂得多。op 保持算子名不变（回归脚本按它取数）。
        if not res.label:
            res.label = (rule.get("rule_cmnt") or "").strip()
        # 分值 / 备选组 / 题面小题：界面"按小题分条 + 各小题得分"要用
        res.pnt = float(rule.get("rule_pnt") or 0)
        res.group = self._grp
        # ★ 7.1.0：评分点身份（rule_id + 算子号）。判分明细、错题、学情热点、
        #   操作提示四层都按它对齐。在这一个出口统一注入，避免改 200 多处
        #   CheckResult 构造点（checker 里都是按算子返回，拿不到 rule）。
        try:
            res.rule_id = int(rule.get("rule_id") or 0)
        except (TypeError, ValueError):
            res.rule_id = 0
        res.prop_no = str(rule.get("prop_no") or "").strip()
        if res.sub is None:
            res.sub = rule.get("_sub")
            res.sub_text = rule.get("_sub_text") or ""
        return res

    def grade(self) -> Report:
        rep = Report(qid=self.q.get("id", 0), subject=self.q.get("type", ""),
                     total=0.0, got=0.0)
        steps = self.q.get("steps") or []
        if not steps:
            rep.error = "该题没有判分规则（题库里 rule 表没有对应记录）"
            return rep

        # ★ 文档上下文建不起来（依赖缺失 / 文件不在 / 文件损坏）→ 立刻说清楚。
        #   不能返回一个"全 0 分 + 每条期望实际都空"的报告：学生明明做了题，
        #   会以为自己做错了，实际上是软件没读到他的文件。
        if self.q.get("type") in ("word", "excel", "ppt"):
            if self.doc() is None:
                rep.error = (
                    "读不到你保存的文件：%s\n%s\n"
                    "请确认是在本软件「打开本题」打开的那份文件上作答并保存"
                    "（不要「另存为」到别处），保存并关闭文档后再点「评分上报」。"
                    % (self.target, getattr(self, "_doc_error", "未知原因")))
                return rep

        for st in steps:
            sc = float(st.get("score") or 0)
            rep.total += sc
            results = []

            self._grp = -1
            self._step_sel_paths = []   # 每步重置候选路径
            self._step_move_gates = self._move_gates(st)
            for r in st.get("select") or []:
                results.append(self.do_select(r))

            asserts = st.get("asserts") or []
            got = 0.0
            i = 0
            while i < len(asserts):
                grp = [asserts[i]]
                while (str(asserts[i + len(grp) - 1].get("rule_oper") or "").strip().upper() == "OR"
                       and i + len(grp) < len(asserts)):
                    grp.append(asserts[i + len(grp)])
                best = 0.0
                self._grp = self._grp_n     # 备选组编号（界面按组取一个算分）
                self._grp_n += 1
                for r in grp:
                    res = self.do_assert(r)
                    results.append(res)
                    if res.ok:
                        best = max(best, float(r.get("rule_pnt") or 0))
                got += best
                i += len(grp)

            if not st.get("asserts") and st.get("select"):
                # 只有选定没有断言的组不入分（理论上不该出现）
                pass
            got = min(got, sc) if sc else got
            rep.got += got
            rep.steps.append(StepResult(st.get("desc") or "", sc, got, results,
                                        st.get("sub"), st.get("sub_text") or ""))

        rep.got = round(rep.got, 2)
        rep.total = round(rep.total, 2)
        rep.unimplemented = sorted(self.missing.items(), key=lambda x: -x[1])
        return rep


# --------------------------------------------------------------------------
# 文件系统族：Windows 题 + 因特网题（官方评分标准是纯文件系统断言）
# --------------------------------------------------------------------------
def _qp_decode(text):
    """官方某些参数是 quoted-printable 编码的 UTF-8（如 mhtml 里搜 `<h1>春之序</h1>`）。"""
    if not text or "=" not in text:
        return text
    if not re.search(r"=[0-9A-Fa-f]{2}", text):
        return text
    try:
        import quopri
        raw = quopri.decodestring(text.encode("latin-1", "strict"))
        return raw.decode("utf-8")
    except Exception:
        return text


def _read_text(path):
    raw = path.read_bytes()
    for enc in ("utf-8", "gbk", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("latin-1", "replace")


@selector("文件是否存在", "文件夹是否存在", "文件大小", "文本文件搜索")
def _sel_file(eng, rule, parts):
    """文件系统类的"选定"就是选定一个路径。

    官方把 ``prop 21001`` 同时用作选定与断言：``rule_pnt == 0`` 时它只是把
    上下文指到某个文件上（例如"考试要求删除的文件"），随后由别的属性断言。
    """
    rel = parts[0] if parts else ""
    eng.sel["path"] = eng.sub(rel)
    eng.sel["path_rel"] = rel
    eng.sel["expect_exist"] = parts[1] if len(parts) > 1 else ""
    return eng.sel["path"] is not None


@assertion("文件是否存在")
def _chk_file_exists(eng, rule, parts):
    rel = parts[0] if parts else ""
    want = _truthy(parts[1] if len(parts) > 1 else "YES")
    p = eng.sub(rel)
    lab = "文件 %s" % rel          # 界面要看得出指的是哪个文件
    if p is None:
        return CheckResult(False, "文件是否存在", "存在" if want else "不存在",
                           "路径非法", label=lab)
    exists = p.is_file()
    if exists == want:
        return CheckResult(
            exists == want, "文件是否存在",
            "存在" if want else "不存在",
            "存在" if exists else "不存在",
            "" if exists == want else ("要求%s，实际%s" % ("存在" if want else "不存在",
                                                      "存在" if exists else "不存在")),
            label=lab)
    m = _fs_widematch(eng, want, False, p)
    if m is not None:
        return CheckResult(True, "文件是否存在", "存在",
                           "存在（已移至%s）" % m.name, label=lab)
    return CheckResult(
        exists == want, "文件是否存在",
        "存在" if want else "不存在",
        "存在" if exists else "不存在",
        "" if exists == want else ("要求%s，实际%s" % ("存在" if want else "不存在",
                                                  "存在" if exists else "不存在")),
        label=lab)


def _fs_widematch(eng, want, is_dir, target=None):
    """要求"存在"但规则路径不存在时，若本步 select 中"期望存在(YES)"的候选路径里
    存在同名对象，视为该对象已被移动/复制到预期位置（如"新建文件夹并移动"题）。
    只读 expect_exist=YES 的选定（官方标记的"目标位置应存在"），避免把素材里
    恰好存在的无关对象或"原位置应不存在(NO)"的探测路径误判为得分；
    want=False（删除/不存在类）完全不经过。

    ★ 候选必须是**学生造出来的**——素材原件里若已有同一对象，说明它本来就
    在那儿（没动过），不能当成"已移到目标位置"：
      - 0620001：断言目标是 ``EXAM19-2\\example1.txt``，而 select 指向的是
        **源** ``EXAM19-1\\example1.txt``；不加这条限制时"源文件还在"会被当成
        复制成功，**什么都不做也白得 5 分**。
      - 0611001（该放行的）："新建'我的文档'再移到 EXAM10-2"，做对后原位置
        ``EXAM10-1\\我的文档`` 已不存在，靠候选 ``EXAM10-2\\我的文档`` 放行；
        它是学生新建的，素材里没有，所以不受影响。
      - 0610001（该放行的）：复制后又被重命名为"统计.xlsx"，候选
        ``EXAM9-2\\统计.xlsx`` 同样是学生造出来的。

    ★ 4.1.3 修复：候选还必须是**同一个对象的另一种落点**。官方一个执行步
      常混着几个小题，因特网题尤其明显——只有一条 select（第 1 小题的图片 /
      下载文件），后面却跟着「新建文本文档」的断言。旧版只要本步存在任意
      "学生造出来的文件"就放行：学生存了图片却没建 txt，被判成
      "存在（已移至溪流.jpg）"白得 3 分（0801002…0801012 共 8 题）。
      现在加**科目闸门**（只对 Windows 题启用）+ **同名/同扩展名**约束。
    """
    if not want:
        return None
    # ★ 科目闸门：这套宽匹配只为 Windows 题的「移动 / 重命名」兜底。
    #   因特网题的答卷目录里每个文件都是独立小题的产物，题面从不要求移动或
    #   重命名；一旦放行就是跨小题白送分。其它科目也不做文件系统断言。
    if (eng.q.get("type") or "") != "win":
        return None
    for item in getattr(eng, "_step_sel_paths", []):
        cand, ex = item if isinstance(item, tuple) else (item, None)
        if not _truthy(ex):
            continue
        if cand is None or not (cand.is_dir() if is_dir else cand.is_file()):
            continue
        # 候选必须是同一个对象的另一种落点，不能是同一步里别的小题的产物
        if not _same_object_kind(target, cand):
            continue
        if _in_original(eng, cand):
            continue
        return cand
    return None


def _same_object_kind(target, cand):
    """候选与断言目标是否为「同一个对象的另一种落点」。

    * 同名（含移动 / 复制 / 不改名的重命名）→ 放行；
    * 都有扩展名时必须**同扩展名** → 放行「复制后重命名」：数据.xlsx
      被改名成 统计.xlsx 仍应算复制成功（0610001）；
    * 其余（花的盛宴.txt 对 溪流.jpg、无扩展名的文件夹改了名）→ 不放行。

    ★ 5.1.4 修复：同一目录下文件名完全不同 → 不是「另一种落点」，而是两个
      独立对象。防止「只复制不重命名」时，原文件被错误当成重命名后的目标
      白得分（610001 等复制+重命名题）。

    大小写不敏感（Windows 文件系统语义）。
    """
    if target is None or cand is None:
        return False
    a = os.path.normcase(Path(target).name)
    b = os.path.normcase(Path(cand).name)
    if a == b:
        return True
    # 同一目录下不同文件名 → 不是同一个对象（610001 只复制不重命名修复）
    dir_a = os.path.normcase(str(Path(target).parent))
    dir_b = os.path.normcase(str(Path(cand).parent))
    if dir_a == dir_b:
        return False
    sa = Path(a).suffix
    sb = Path(b).suffix
    return bool(sa and sb and sa == sb)


def _in_original(eng, cand):
    """候选对象在"发卷时的原始素材"里是否已存在。

    ``eng.root`` 是考生答题文件夹（规则里 ``WINKT\\...`` 的起点），
    ``eng.original`` 是题库里的原件；后者已指向考场目录那一层，所以换算时要
    先剥掉相对路径的第一段（= ``exam_dir``，如 ``WINKT``；因特网题为空则不剥）。
    因特网题的 ``original_path`` 指向网页入口（**文件**）而不是目录，此时按它
    所在的站点目录换算（虽然 net 已不走宽匹配，这里仍保持语义正确）。
    拿不到原件时保守返回 False（不额外拦截，保持与旧版一致的行为）。
    """
    orig = getattr(eng, "original", None)
    root = getattr(eng, "root", None)
    if not orig or not root:
        return False
    orig = Path(orig)
    if orig.is_file():
        orig = orig.parent
    try:
        rel = Path(os.path.normcase(os.path.abspath(str(cand)))).relative_to(
            Path(os.path.normcase(os.path.abspath(str(root)))))
    except Exception:
        return False
    parts = rel.parts
    ex = (eng.q.get("exam_dir") or "").strip() if isinstance(eng.q, dict) else ""
    if ex and parts and parts[0].lower() == ex.lower():
        parts = parts[1:]
    if not parts:
        return False
    try:
        return (orig / Path(*parts)).exists()
    except Exception:
        return False


@assertion("文件夹是否存在")
def _chk_dir_exists(eng, rule, parts):
    rel = parts[0] if parts else ""
    want = _truthy(parts[1] if len(parts) > 1 else "YES")
    p = eng.sub(rel)
    lab = "文件夹 %s" % rel        # 界面要看得出指的是哪个文件夹
    if p is None:
        return CheckResult(False, "文件夹是否存在", "存在" if want else "不存在",
                           "路径非法", label=lab)
    exists = p.is_dir()
    if exists == want:
        return CheckResult(exists == want, "文件夹是否存在",
                           "存在" if want else "不存在",
                           "存在" if exists else "不存在", label=lab)
    m = _fs_widematch(eng, want, True, p)
    if m is not None:
        return CheckResult(True, "文件夹是否存在", "存在",
                           "存在（已移至%s）" % m.name, label=lab)
    return CheckResult(False, "文件夹是否存在",
                       "存在" if want else "不存在",
                       "存在" if exists else "不存在", label=lab)


@assertion("文件大小")
def _chk_file_size(eng, rule, parts):
    rel = parts[0] if parts else ""
    want = _int(parts[1] if len(parts) > 1 else 0, -1)
    p = eng.sub(rel)
    if p is None or not p.is_file():
        return CheckResult(False, "文件大小", "%d 字节" % want, "文件不存在")
    got = p.stat().st_size
    return CheckResult(got == want, "文件大小", "%d 字节" % want, "%d 字节" % got)


@assertion("文本文件搜索")
def _chk_text_search(eng, rule, parts):
    rel = parts[0] if parts else ""
    needle = _qp_decode(parts[1] if len(parts) > 1 else "")
    p = eng.sub(rel)
    if p is None or not p.is_file():
        return CheckResult(False, "文本文件搜索", needle, "文件不存在")
    content = _read_text(p)
    if needle and needle in content:
        return CheckResult(True, "文本文件搜索", needle, "已找到")
    # mhtml 之类是 quoted-printable 存的，需要解码后再搜
    dec = _qp_decode(content)
    if needle and needle in dec:
        return CheckResult(True, "文本文件搜索", needle, "已找到（QP 解码后）")
    return CheckResult(False, "文本文件搜索", needle, "未找到")


# --------------------------------------------------------------------------
# 判分入口
# --------------------------------------------------------------------------
def grade_question(question, bd, root=None, target=None, original=None):
    """对一道操作题判分，返回 Report。"""
    eng = Engine(question, bd, root=root, target=target, original=original)
    return eng.grade()


def used_properties(bd=None):
    """本库用到的全部**计分属性**（含是否已实现），按分值降序。

    每条 = ``{prop, pnt, subjects, implemented}``。工作单、覆盖率、体检
    都从这一个函数取数，避免三处各算一遍导致口径不一致。
    """
    from . import bank
    bd = bd or bank.bankdata_obj()
    if bd is None:
        return []
    agg = {}
    subject_of = {}
    for qn, q in bd.questions.items():
        if not q.is_op:
            continue
        for r in q.rules:
            pnt = float(r.get("rule_pnt") or 0)
            if pnt <= 0:
                continue
            nm = base_name(bd.prop_name(r.get("prop_no"), r.get("prop_no_x")))
            agg[nm] = agg.get(nm, 0.0) + pnt
            subject_of.setdefault(nm, set()).add(q.subject)
    out = [{"prop": k, "pnt": round(v, 1),
            "subjects": sorted(subject_of.get(k, [])),
            "implemented": k in ASSERTS}
           for k, v in agg.items()]
    out.sort(key=lambda x: -x["pnt"])
    return out


def unimplemented_properties(bd=None):
    """全库统计：官方用到的属性里，还有哪些没实现（及涉及的分值）。"""
    return [{"prop": e["prop"], "pnt": e["pnt"], "subjects": e["subjects"]}
            for e in used_properties(bd) if not e["implemented"]]


def implemented_properties(bd=None):
    """本库用到、且当前版本已实现的属性。"""
    return [{"prop": e["prop"], "pnt": e["pnt"], "subjects": e["subjects"]}
            for e in used_properties(bd) if e["implemented"]]


def coverage(bd=None):
    """实现覆盖率：已实现分值的占比（按全部操作题满分合计）。"""
    props = used_properties(bd)
    if not props:
        return {"total": 0, "ok": 0, "miss": 0, "percent": 100.0}
    total = sum(e["pnt"] for e in props)
    ok = sum(e["pnt"] for e in props if e["implemented"])
    return {"total": round(total, 1), "ok": round(ok, 1),
            "miss": round(total - ok, 1),
            "percent": round(ok / total * 100, 1) if total else 100.0}


# --------------------------------------------------------------------------
# 算子模块的静态导入锚点（**勿删**）
# --------------------------------------------------------------------------
# PyInstaller 只做**静态**分析：`importlib.import_module(".checker." + name)`
# 这种"名字拼出来"的导入它看不见，模块不会被打进包；而运行时抛的 ImportError
# 又被下面的 try/except 静默吞掉 —— 结果就是 **Word/Excel/PPT 三科的算子全体
# 缺失，所有 Office 题一律 0 分，界面上却毫无线索**（Windows / 因特网的算子就
# 写在本文件里，所以它们照常工作，更容易让人误判成"Office 判分坏了"）。
#
# v7.0.3 真机实锤：冻结包里 src.checker.ops_word/ops_excel/ops_ppt 一个都没有。
# 下面这行永假，只为让打包器的静态分析"看得见"这三个模块。
if False:  # pragma: no cover - 仅供打包器静态分析，运行时永不执行
    from .checker import ops_excel, ops_word, ops_ppt  # noqa: F401

# 模块名 -> 载入失败原因（供体检/界面把"算子没载入"这级别的问题喊出来）
LOAD_ERRORS = {}


def _load_ops():
    """把各科算子模块登记进来。

    算子模块**不反向依赖本模块**（各自定义同名装饰器填自己的字典），
    所以在这里合并、而不是让各模块 import ruleengine —— 既避免循环导入，
    也保证「只要 import 了 ruleengine，算子是齐的」：否则覆盖率/体检在
    首次判分之前会把已实现的属性误报成"待实现"。
    """
    import importlib
    for name in ("ops_excel", "ops_word", "ops_ppt"):
        try:
            m = importlib.import_module(".checker." + name, __package__)
        except Exception as e:
            # **不能只吞 ImportError**：吞掉之后整科算子静默消失，所有该科题目
            # 一律 0 分且没有任何提示。这里记下来，体检与"关于"里会喊出来。
            LOAD_ERRORS[name] = "%s: %s" % (type(e).__name__, e)
            continue
        for k, v in getattr(m, "SELECTORS", {}).items():
            SELECTORS.setdefault(k, v)
        for k, v in getattr(m, "ASSERTS", {}).items():
            ASSERTS.setdefault(k, v)


_load_ops()



def coverage_by_subject(bd=None):
    """按科目分的实现覆盖率，另带「已实现/待实现属性个数」。"""
    from . import bank
    bd = bd or bank.bankdata_obj()
    if bd is None:
        return {}
    acc = {}
    for qn, q in bd.questions.items():
        if not q.is_op:
            continue
        a = acc.setdefault(q.subject, {"total": 0.0, "ok": 0.0,
                                       "props": set(), "miss_props": set()})
        for r in q.rules:
            pnt = float(r.get("rule_pnt") or 0)
            if pnt <= 0:
                continue
            nm = base_name(bd.prop_name(r.get("prop_no"), r.get("prop_no_x")))
            a["total"] += pnt
            if nm in ASSERTS:
                a["ok"] += pnt
                a["props"].add(nm)
            else:
                a["miss_props"].add(nm)
    out = {}
    for subj, a in acc.items():
        total = a["total"]
        out[subj] = {"total": round(total, 1), "ok": round(a["ok"], 1),
                     "miss": round(total - a["ok"], 1),
                     "percent": round(a["ok"] / total * 100, 1) if total else 100.0,
                     "props": len(a["props"]), "miss_props": len(a["miss_props"])}
    return out


def report_text(bd=None, top=6):
    """题库体检用的"判分实现情况"文本块（供界面直接显示）。"""
    from . import bank as _bank
    bd = bd or _bank.bankdata_obj()
    if bd is None:
        return ""
    cov = coverage(bd)
    subs = coverage_by_subject(bd)
    label = {"word": "Word", "excel": "Excel", "ppt": "PPT",
             "win": "Windows", "net": "因特网"}
    lines = ["判分实现：%.1f%%（已实现 %.0f / 共 %.0f 分）"
             % (cov["percent"], cov["ok"], cov["total"])]
    if LOAD_ERRORS:
        # 算子整块没载入 = 整科题目一律 0 分（且不报错）。这必须喊到最前面，
        # 否则用户只会看到"所有 Office 题都判 0 分"，根本猜不到是打包漏模块。
        lines.insert(0, "！！判分算子未能载入：%s —— 该科目所有题都会判 0 分，"
                        "请把这一行截图反馈。"
                     % "；".join("%s（%s）" % (k, v) for k, v in LOAD_ERRORS.items()))
    per = "　".join("%s %.0f%%（%.0f/%.0f）" % (label.get(s, s), v["percent"],
                                             v["ok"], v["total"])
                    for s, v in sorted(subs.items(), key=lambda kv: -kv[1]["total"]))
    if per:
        lines.append("　　　按科目：" + per)
    done = implemented_properties(bd)
    miss = unimplemented_properties(bd)
    lines.append("　　　算子：已实现 %d 个 / 待实现 %d 个%s"
                 % (len(done), len(miss),
                    ("（%s…）" % "、".join(e["prop"] for e in done[:3])
                     if done else "")))
    if miss:
        top_txt = "、".join("%s %.0f分" % (e["prop"], e["pnt"]) for e in miss[:top])
        lines.append("　　　待实现 TOP：%s%s"
                     % (top_txt, " 等" if len(miss) > top else ""))
    return "\n".join(lines)
