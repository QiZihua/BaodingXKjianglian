# -*- coding: utf-8 -*-
"""选择题 / 判断题 判分。

与操作题共用 common.Report / StepResult / CheckResult，因此主界面的
show_report、成绩存储（store）、左侧成绩树都能直接复用，无需改动。

计分规则：每题满分 = 官方分值（单选 3 分 / 判断 2 分）；
学生所选答案与官方答案一致得满分，否则 0 分。
"""
from .common import Report, StepResult, CheckResult


def _display_answer(q, ans):
    """把官方答案转成给人看的文本（单选带选项正文，判断为 正确/错误）。"""
    if q.get("qtype") == "judge":
        return "正确" if str(ans).upper() == "YES" else "错误"
    # 单选：优先用 options 里的正文
    for o in (q.get("options") or []):
        if isinstance(o, (tuple, list)) and len(o) >= 2:
            if str(o[0]).upper() == str(ans).upper():
                return "%s（%s）" % (ans, o[1])
        elif isinstance(o, dict) and o.get("key") == str(ans).upper():
            return "%s（%s）" % (ans, o.get("text", ""))
    return str(ans)


def grade(q, selected):
    """selected: 学生所选答案（单选 'A'… / 判断 'YES'·'NO'）；未答为 None/''。"""
    correct = str(q.get("answer") or "").upper().strip()
    total = float(q.get("pnt") or 0)
    sel = (selected or "").strip().upper()
    ok = bool(sel) and sel == correct
    got = total if ok else 0.0

    rep = Report(qid=q.get("id", 0), subject=q.get("type", "choice"),
                 total=total, got=got)
    if not sel:
        ok_flag = False
        note = "未作答"
        actual = "（未作答）"
    else:
        ok_flag = ok
        note = "回答正确" if ok else "回答错误"
        actual = _display_answer(q, sel)
    expect = _display_answer(q, correct)
    rep.steps.append(StepResult(
        desc="选择题作答",
        score=total,
        got=got,
        checks=[CheckResult(
            ok=ok_flag,
            op="choice",
            label="选择判断",   # 6.3.1：failed_items.label 落中文考点名，学情热点不再显示英文 choice
            expect=f"正确答案：{expect}",
            actual=f"你的答案：{actual}",
            note=note,
        )],
    ))
    return rep
