# -*- coding: utf-8 -*-
"""启动进度（开机动画那条进度条的真实来源）。

**永远不能 500** —— 它挂了，界面要么只能显示假动画，要么白屏等超时。

语义（7.0）
----------
题库随安装包自带，开机没有"从教师端同步内容"这一步了：

  · 题库读好了 → ``ready=true``，立刻进主界面；
  · 题库没读到（缺 ``question.mdb`` / 转储损坏）→ ``ready=false``，
    过场停在原地并提示，**不提供跳过**（用一份读不出来的题库上课没有意义）。
"""
from fastapi import APIRouter

from .. import state as kstate

router = APIRouter(tags=["boot"])


@router.get("/api/boot/progress")
def boot_progress() -> dict:
    s = kstate.STATE
    bank_ok = bool(s.bank_loaded)
    return {
        "ok": True,
        "mode": s.mode,
        "offline": bool(s.offline),
        "bank": {
            "loaded": bank_ok,
            "status": s.bank_status,
            "name": s.bank_name,
            "total": s.bank_total,
            "ms": s.bank_load_ms,
            "message": s.bank_message,
        },
        "ready": bank_ok,
    }
