# -*- coding: utf-8 -*-
"""健康检查与版本。

前端启动第一件事就是打 /health：拿到内核状态、题库是否可用、练习盘是否挂上。
**这个接口永远不能 500**——它挂了，界面只会白屏，用户什么信息都得不到。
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
        rules=_rules_status(),
        kernel_source=os.environ.get("XK_KERNEL_SOURCE", ""),
        update=_update_status(),
    )
    return {"ok": True, "data": data.model_dump()}


def _rules_status() -> dict:
    """规则包状态。**永远不能抛**：/health 挂了界面只会白屏。

    ★ 620：题库自带 ``.rules/`` 时，经济参数与题目级判分补丁由它提供；
      这里只报状态，不触发重载（重载在 starter 的 warm_up 与换包后调）。
    """
    try:
        from src import rules_pkg
        st = rules_pkg.status()
        return {k: st.get(k) for k in
                ("present", "ready", "engine", "version", "files", "msg")}
    except Exception as exc:  # noqa: BLE001
        return {"present": False, "ready": False, "engine": "builtin",
                "version": "", "files": 0, "msg": "规则包状态不可用：%s" % exc}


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

def _update_status() -> dict:
    """程序热更状态（6.4.1）：已装外置内核 / 是否待重启 / 界面是否外置 / 同步进度。

    ★ 同样**永远不能抛**：这里任何异常都只让界面少显示一行，不能让 /health 挂。
    """
    out = {"external": "", "running": "", "pending": False, "web": False,
           "sync": {}}
    try:
        out["running"] = kstate.STATE.kernel_version
    except Exception:  # noqa: BLE001
        pass
    try:
        from core.update import kernel_dir
        entry = os.environ.get("XK_ENTRY", "") or (
            "teacher" if kstate.STATE.mode == "teacher" else
            ("teach" if kstate.STATE.mode == "teach" else "student"))
        kd = kernel_dir(entry)
        meta = kd / "current.json"
        if meta.is_file():
            import json as _json
            out["external"] = str(_json.loads(meta.read_text(encoding="utf-8"))
                                   .get("version") or "")
        out["web"] = (kd / "web" / "index.html").is_file()
    except Exception:  # noqa: BLE001
        pass
    out["pending"] = bool(out["external"] and out["external"] != out["running"])
    try:
        ups = getattr(kstate.STATE, "app_update", None)
        if ups is not None:
            st = ups.status()
            out["sync"] = {k: st.get(k) for k in
                            ("phase", "message", "remote", "local", "applied")}
    except Exception:  # noqa: BLE001
        pass
    return out
