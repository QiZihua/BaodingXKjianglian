# -*- coding: utf-8 -*-
"""题库只读接口：目录树 + 题目详情。

数据直接来自 `src.bank`（3.x 的同一份实现），这里只做**序列化**：
    · 不在后端拼 UI 文案（题干原样返回，换行保留）；
    · 列表标题用题干首行截断，与 3.x 树里的一行信息口径一致；
    · 分组只返回非空科目，顺序按**题号首位**排（1 单选 / 2 判断 / 3 Word /
      4 PPT / 5 Excel / 6 Windows / 8 因特网）—— 这是老师找题的自然顺序，
      见 `_lead_digit`；题号相同段时退回 3.x 的 SUBJECT_ORDER 相对位置。
"""
from fastapi import APIRouter, HTTPException

from ..schemas import ApiOk, BankTree, QuestionBrief, QuestionDetail, StepItem, SubjectGroup

router = APIRouter(prefix="/api/bank", tags=["bank"])

_MAX_TITLE = 40


def _first_line(text: str, n: int = _MAX_TITLE) -> str:
    """题干首行（用于列表）。与 src/bankdata._first_line 同口径。"""
    t = (text or "").replace("\r\n", "\n").split("\n")[0].strip()
    return t[:n] + ("…" if len(t) > n else "")


def _brief(q: dict, best: float | None = None) -> QuestionBrief:
    from src import bank
    return QuestionBrief(
        id=int(q.get("id") or 0),
        code=str(q.get("code") or q.get("no") or ""),
        type=str(q.get("type") or ""),
        kind=bank.subject_label(q),
        title=_first_line(q.get("stem") or ""),
        pnt=float(q.get("pnt") or 0),
        is_choice=bool(q.get("qtype") in ("single", "judge")),
        # 成绩列：3.x 题库树右列显示的就是这个百分比（做过才有）
        best=best,
    )


def _lead_digit(qs: list) -> int:
    """分组排序用：该组题号的首位数字（3=Word、5=Excel …）。

    ★ 题库的题号按科目分段编码：1 单选 / 2 判断 / 3 Word / 4 PPT / 5 Excel /
      6 Windows / 8 因特网。老师找题是按这个顺序的（"第三项是 Word"），
      所以左侧科目顺序**跟题号走**，而不是 3.x 那个写死的 SUBJECT_ORDER。
      取组内最小值：万一某组混进了别的段，也不会让整组挪位置。
    """
    best = 99
    for q in qs:
        s = str(q.get("id") or "")
        if s.isdigit():
            best = min(best, int(s[0]))
    return best


def _tail_key(q):
    """组内排序键：题号**从后往前的数字后缀**，逐位扩展（2026-11 用户要求）。

    规则：
      1. 先按**后两位**的数值升序（学生找题习惯看"题号后两位"）；
      2. 后两位相同 → 再向前扩一位（后三位）比较；
      3. 还相同继续扩，直到能分出先后（题库里最多 8 位，不会无限扩）。

    实现成元组 (后2位, 后3位, 后4位, …)：元组比较天然就是"先比后两位，
    相同再比后三位…"，比自己维护"扩展到第几位"简单，也不会因为不同题
    后缀长度不同而错位。
    ★ 为什么不用"整串 id 排序"：0301004 → 030111020 → 030111023 会把长题号
      全挤到一起，学生看着像乱序；而尾号相同的（如 PPT 全是 01）用整串 id
      兜底反而正好。
    """
    s = "".join(ch for ch in str(q.get("id") or "") if ch.isdigit())
    if len(s) < 2:
        return (999,)
    return tuple(int(s[-n:]) for n in range(2, len(s) + 1))


from .. import remote_bank as rb


def _remote_brief(q: dict, best: float | None = None) -> QuestionBrief:
    """从远程索引条目构建 QuestionBrief。"""
    from src import bank
    raw_type = str(q.get("type") or "")
    qtype = str(q.get("qtype") or raw_type or "")
    # choice → single/judge 按 qtype 映射
    display_type = qtype if raw_type == "choice" else raw_type
    return QuestionBrief(
        id=int(q.get("qid") or 0),
        code=str(q.get("code") or q.get("no") or ""),
        type=display_type,
        kind=bank.SUBJECT_NAME.get(display_type, qtype),
        title=_first_line(q.get("title") or q.get("stem") or ""),
        pnt=float(q.get("pnt") or 0),
        is_choice=bool(qtype in ("single", "judge")),
        best=best,
    )


def _remote_tree() -> dict:
    """从远程索引构建 BankTree。"""
    from src import bank
    index = rb.index()
    if not index:
        return {"ok": True, "data": BankTree(bank_name="", total=0, groups=[]).model_dump()}

    # 按 type 分组（choice 按 qtype 拆成 single/judge）
    grouped = {k: [] for k in bank.SUBJECT_ORDER}
    for q in index:
        raw_type = str(q.get("type") or "")
        qtype = str(q.get("qtype") or "")
        if raw_type == "choice" and qtype in ("single", "judge"):
            grouped[qtype].append(q)
        elif raw_type in grouped:
            grouped[raw_type].append(q)

    try:
        from src import store
        best = store.best_scores()
    except Exception:
        best = {}

    ordered = []
    for idx, key in enumerate(bank.SUBJECT_ORDER):
        qs = grouped.get(key) or []
        if qs:
            ordered.append((_lead_digit(qs), idx, key, qs))
    ordered.sort(key=lambda t: (t[0], t[1]))

    groups = []
    for _, _, key, qs in ordered:
        briefs = [
            _remote_brief(q, best.get(int(q.get("qid") or 0)))
            for q in sorted(qs, key=lambda x: (_tail_key(x), str(x.get("qid"))))
        ]
        groups.append(SubjectGroup(
            key=key,
            name=bank.SUBJECT_NAME.get(key, key),
            count=len(briefs),
            questions=briefs,
        ))

    version = index[0].get("bank_version", "") if index else ""
    out = BankTree(
        bank_name=version,
        total=sum(g.count for g in groups),
        groups=groups,
    )
    return {"ok": True, "data": out.model_dump()}


def _remote_question(qid: int) -> dict:
    """从远程题面构建 QuestionDetail。"""
    from src import bank
    q = rb.question(qid)
    if not q:
        return None
    qtype = str(q.get("qtype") or q.get("type") or "")
    opts = [list(o) for o in (q.get("options") or [])]
    if qtype == "judge" and not opts:
        opts = [["YES", "正确"], ["NO", "错误"]]
    detail = QuestionDetail(
        id=int(q.get("qid") or 0),
        code=str(q.get("code") or ""),
        type=str(q.get("type") or ""),
        kind=bank.SUBJECT_NAME.get(str(q.get("type") or ""), qtype),
        title=_first_line(q.get("title") or q.get("stem") or ""),
        stem=q.get("stem") or q.get("desc") or "",
        pnt=float(q.get("pnt") or 0),
        is_choice=bool(qtype in ("single", "judge")),
        qtype=qtype,
        options=opts,
        steps=[],
        asset_dir=q.get("exam_dir") or None,
        target=q.get("target") or None,
    )
    return {"ok": True, "data": detail.model_dump()}


@router.get("/tree", response_model=ApiOk)
def tree() -> dict:
    # 5.2.0：优先使用远程题库
    if rb.status().get("enabled"):
        return _remote_tree()

    from src import bank, config
    data = bank.load_all()

    # 先按题号首位排序，同段冲突时退回 SUBJECT_ORDER 里的相对位置（稳定）
    ordered = []
    for idx, key in enumerate(bank.SUBJECT_ORDER):
        qs = data.get(key) or []
        if qs:
            ordered.append((_lead_digit(qs), idx, key, qs))
    ordered.sort(key=lambda t: (t[0], t[1]))

    groups = []
    # 成绩列（3.x 题库树右列那个百分比）：做过才有
    try:
        from src import store
        best = store.best_scores()
    except Exception:
        best = {}
    for _, _, key, qs in ordered:
        briefs = [
            _brief(q, best.get(int(q.get("id") or 0)))
            # ★ 组内顺序：题号后两位升序，重复则逐位向前扩展（见 _tail_key）
            for q in sorted(qs, key=lambda x: (_tail_key(x), str(x.get("id"))))
        ]
        groups.append(SubjectGroup(
            key=key,
            name=bank.SUBJECT_NAME.get(key, key),
            count=len(briefs),
            questions=briefs,
        ))
    b = config.current_bank()
    out = BankTree(
        bank_name=(config.bank_meta(b).get("name") if b else "") or (b.name if b else ""),
        total=sum(g.count for g in groups),
        groups=groups,
    )
    return {"ok": True, "data": out.model_dump()}


@router.get("/question/{qid}", response_model=ApiOk)
def question(qid: int) -> dict:
    # 5.2.0：优先使用远程题库
    if rb.status().get("enabled"):
        result = _remote_question(qid)
        if result:
            return result

    from src import bank
    q = bank.get_question(qid)
    if not q:
        raise HTTPException(status_code=404, detail="题目不存在：%s" % qid)

    steps = []
    for st in q.get("steps") or []:
        desc = (st.get("desc") or "").strip()
        if not desc:
            continue
        steps.append(StepItem(desc=desc, pnt=float(st.get("score") or 0)))

    # 判断题题库只给 answer（YES/NO），不给 options —— 这里补上「正确/错误」，
    # 否则前端拿到空列表，学生没得选（3.x panel 也是在这个位置补的）。
    opts = [list(o) for o in (q.get("options") or [])]
    if q.get("qtype") == "judge" and not opts:
        opts = [["YES", "正确"], ["NO", "错误"]]

    detail = QuestionDetail(
        id=int(q.get("id") or 0),
        code=str(q.get("code") or ""),
        type=str(q.get("type") or ""),
        kind=bank.subject_label(q),
        title=_first_line(q.get("stem") or ""),
        stem=q.get("stem") or "",
        pnt=float(q.get("pnt") or 0),
        is_choice=bool(q.get("qtype") in ("single", "judge")),
        qtype=str(q.get("qtype") or ""),
        options=opts,
        steps=steps,
        asset_dir=q.get("asset_dir"),
        target=q.get("target"),
    )
    return {"ok": True, "data": detail.model_dump()}
