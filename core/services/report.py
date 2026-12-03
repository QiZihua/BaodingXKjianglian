# -*- coding: utf-8 -*-
"""评分报告序列化（本地判分与教师端集中判分共用）。

学生端展示层 `ReportDialog` 只认这里产出的字段：
    qid / subject / total / got / percent / error / unimplemented / steps / at
结构不能随意改，否则远程判分回来学生端"有分但没明细"。
"""
import time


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


def report_dict(rep, q: dict) -> dict:
    """Report → 前端 JSON。字段名与 core/schemas.py 对应。"""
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
    return {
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
