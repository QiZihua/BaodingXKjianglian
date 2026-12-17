# -*- coding: utf-8 -*-
"""判分入口：把题目交给官方评分标准解释器（ruleengine）。

7.0 起判分完全由题库自带的评分标准驱动（``question.mdb`` 的 ``rule`` 表），
不再有"从题面推导判据"的逻辑。这里只做三件事：

1. 客观题 → 直接比对答案（checker.choice）；
2. 操作题 → 检查文档是否还被 Office 占着（读到的会是旧内容）；
3. 其余 → 交给 ruleengine 跑指令流。
"""
import os

from .common import CheckResult, Report, StepResult  # noqa: F401  （对外导出）


def _locked(path):
    """Office 打开文档时会生成 ~$ 锁文件，此时判分读到的是旧内容。"""
    if not path:
        return None
    d = os.path.dirname(path) or "."
    name = os.path.basename(path)
    if not os.path.isdir(d):
        return None
    for f in os.listdir(d):
        if f.startswith("~$") and name.startswith(f[2:]):
            return f
    return None


def grade_question(q, target_path=None, original_path=None, root=None, selected=None):
    subj = q.get("type")
    if subj in ("choice", "single", "judge"):
        from . import choice
        return choice.grade(q, selected)

    if target_path and os.path.exists(target_path):
        lock = _locked(target_path)
        if lock:
            rep = Report(qid=q.get("id", 0), subject=subj, total=0.0, got=0.0)
            rep.error = ("文档仍在编辑中（发现 %s），"
                         "请先保存并关闭 Office 文档后再判分" % lock)
            return rep

    from .. import bank as _bank
    from .. import judge_pkg
    bd = _bank.bankdata_obj()
    rep = Report(qid=q.get("id", 0), subject=subj, total=0.0, got=0.0)
    if bd is None:
        rep.error = "题库未载入，无法判分。"
        return rep
    # 5.11：题库若自带评分模块（.judge/）就用它，否则用内置那份；
    #       运行期出任何问题都由 judge_pkg 回退内置重判，见该模块说明。
    return judge_pkg.grade(q, bd, root=root,
                           target=target_path, original=original_path)
