# -*- coding: utf-8 -*-
"""启动进度（5.10 内容同步）。

前端把开机动画那条装饰进度条画成真的，就靠这个接口。
**永远不能 500** —— 它挂了，界面要么只能显示假动画，要么白屏等超时。

语义
----
``ready`` = 现在可以进主界面了。判定分三种模式：

  · 教师端 / 讲题 / 离线：没有同步这回事，题库载入完成即 ready
  · 学生端：同步完成（或版本已是最新）且题库已载入才 ready
  · 学生端但教师端一直不在：``ready=false``，等前端出等待界面
    （按设计草案 §4.3，这里**不提供跳过**）
"""
from fastapi import APIRouter

from .. import state as kstate

router = APIRouter(tags=["boot"])


@router.get("/api/boot/progress")
def boot_progress() -> dict:
    s = kstate.STATE
    sync = getattr(s, "content_sync", None)
    content = None
    content_done = True
    if sync is not None:
        try:
            content = sync.status()
        except Exception:                      # noqa: BLE001
            content = {"phase": "error", "message": "同步状态读取失败"}
        phase = (content or {}).get("phase") or ""
        # ★ ``idle`` 不算完成：它表示"同步还没开始"，学生端这时候进主界面会
        #   用上旧题库、而且和教师端版本对不上。只有真的 done 才放行。
        content_done = bool((content or {}).get("done")) or phase == "done"

    bank_ok = bool(s.bank_loaded)
    ready = bank_ok and content_done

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
        },
        "content": content,
        "ready": ready,
    }