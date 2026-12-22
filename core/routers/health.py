# -*- coding: utf-8 -*-
"""健康检查与版本。

前端启动第一件事就是打 /health：拿到内核状态、题库是否可用、练习盘是否挂上。
**这个接口永远不能 500**——它挂了，界面只会白屏，用户什么信息都得不到。

★ 7.0：``rules`` / ``update`` / ``kernel_source`` 三个字段已删 —— 评分规则与
   程序都随安装包自带，运行期没有"外置规则包 / 外置内核 / 待生效更新"这回事。
"""
import os
from datetime import datetime

from fastapi import APIRouter

from .. import state as kstate
from ..schemas import ApiOk, BankInfo, BankStats, DriveInfo, HealthData

router = APIRouter(tags=["health"])


@router.get("/health", response_model=ApiOk)
def health() -> dict:
    s = kstate.STATE
    bank = BankInfo(
        loaded=s.bank_loaded,
        status=s.bank_status,
        name=s.bank_name,
        path=s.bank_path,
        total=s.bank_total,
        stats=BankStats(**{k: int(s.bank_stats.get(k, 0))
                           for k in BankStats.model_fields}),
        load_ms=s.bank_load_ms,
        message=s.bank_message,
    )
    data = HealthData(
        app="信考讲练内核",
        api_version=kstate.API_VERSION,
        kernel_version=s.kernel_version,
        mode=s.mode if s.mode in ("student", "teach", "teacher") else "student",
        pid=os.getpid(),
        started_at=s.started_at,
        bank=bank,
        drive=DriveInfo(**kstate.drive_info()),
    )
    return {"ok": True, "data": data.model_dump()}


@router.post("/api/bank/reload", response_model=ApiOk)
def reload_bank() -> dict:
    """重载题库（题库文件被替换后用）。学生端设置页"重新加载题库"按钮走这里。"""
    kstate.load_bank()
    s = kstate.STATE
    return {"ok": True, "data": {
        "status": s.bank_status,
        "message": s.bank_message,
        "total": s.bank_total,
        "load_ms": s.bank_load_ms,
        "at": datetime.now().isoformat(timespec="seconds"),
    }}
