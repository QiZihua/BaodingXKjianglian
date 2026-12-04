# -*- coding: utf-8 -*-
"""评分报告序列化（本地判分与教师端集中判分共用）。

学生端展示层 `ReportDialog` 只认这里产出的字段：
    qid / subject / total / got / percent / error / unimplemented / steps / at
结构不能随意改，否则远程判分回来学生端"有分但没明细"。
"""
import time

# 选择题 / 判断题的三种"科目"写法。题库里实际用的是 ``choice``，
# 老数据里也有 single / judge —— 两处判断必须同一口径。
CHOICE_TYPES = ("choice", "single", "judge")


def _opt_key(o) -> str:
    if isinstance(o, (list, tuple)) and o:
        return str(o[0])
    return ""


def _opt_text(o) -> str:
    if isinstance(o, (list, tuple)) and len(o) > 1:
        return str(o[1])
    return ""


def answer_text(q: dict, key: str) -> str:
    """选项代号 → 可读文案（判断题显示"正确/错误"）。

    ★ 不能 import src.practice.choice：那个模块顶部 import 了 PySide6，
      sidecar 打包时排除了 Qt，一引就 ImportError。这里只保留纯函数。
    """
    key = (key or "").upper()
    if q.get("qtype") == "judge":
        return {"YES": "正确", "NO": "错误"}.get(key, key)
    for o in (q.get("options") or []):
        if _opt_key(o).upper() == key:
            return "%s. %s" % (_opt_key(o), _opt_text(o))
    return key


def choice_dict(q: dict, rep, selected: str) -> dict:
    """选择题的「你的答案 / 正确答案 / 对错」。

    ★ 5.2.1 修正：这段原来只在学生端**本地判分**（exam._grade_choice）里补，
      教师端**集中判分**（teacher_grade.grade_now）没补 —— 于是远程模式下
      报告里没有 choice 字段，学生端 `choice?.right` 恒为 undefined，
      界面显示「回答错误、正确答案 —」：看起来就是"没设答案、选什么都错"。
      现在下沉到这里，两条链路共用。
    """
    ans = str(q.get("answer") or "")
    sel = (selected or "").strip().upper()
    return {
        "selected": sel,
        "answer": ans.upper(),
        "selectedText": answer_text(q, sel),
        "answerText": answer_text(q, ans),
        "right": bool(getattr(rep, "got", 0) > 0),
    }


def _check_dict(c) -> dict:
    return {
        "ok": bool(getattr(c, "ok", False)),
        "op": getattr(c, "op", "") or "",
        "label": getattr(c, "label", "") or "",
        "expect": getattr(c, "expect", "") or "",
        "actual": getattr(c, "actual", "") or "",
        "note": getattr(c, "note", "") or "",
        "pnt": float(getattr(c, "pnt", 0) or 0),
        "sub": getattr(c, "sub", None),
        "group": getattr(c, "group", -1),
        "subText": getattr(c, "sub_text", "") or "",
    }


def report_dict(rep, q: dict, selected: str = "") -> dict:
    """Report → 前端 JSON。字段名与 core/schemas.py 对应。

    ``selected``：选择题的学生所选代号。Report 对象本身不带它（3.x 的
    choice.grade 只算分），所以由调用方传进来，供界面显示「你的答案」。
    """
    steps = []
    for st in getattr(rep, "steps", []) or []:
        checks = []
        for c in getattr(st, "checks", []) or []:
            if getattr(c, "kind", "") == "sel":
                continue
            checks.append(_check_dict(c))
        steps.append({
            "desc": getattr(st, "desc", "") or "",
            "score": float(getattr(st, "score", 0) or 0),
            "got": float(getattr(st, "got", 0) or 0),
            "sub": getattr(st, "sub", None),
            "subText": getattr(st, "sub_text", "") or "",
            "checks": checks,
        })
    unimpl = [{"op": str(name), "count": int(n)}
              for name, n in (getattr(rep, "unimplemented", []) or [])]
    total = float(getattr(rep, "total", 0) or 0)
    got = float(getattr(rep, "got", 0) or 0)
    out = {
        "qid": int(getattr(rep, "qid", q.get("id") or 0)),
        "subject": getattr(rep, "subject", q.get("type") or ""),
        "total": total,
        "got": got,
        "percent": round(got / total * 100, 1) if total else 0.0,
        "error": getattr(rep, "error", "") or "",
        "unimplemented": unimpl,
        "steps": steps,
        "at": time.time(),
    }
    # ★ 选择题把对错/答案一起带出来：本地判分与教师端集中判分必须同构，
    #   否则远程模式下界面只能显示"错"，正确答案永远是"—"。
    if q.get("type") in CHOICE_TYPES:
        out["choice"] = choice_dict(q, rep, selected)
    return out
