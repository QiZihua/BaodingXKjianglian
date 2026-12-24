# -*- coding: utf-8 -*-
"""教师端路由 · 清理与备份（5.3.5 / 6.1 扩）

只读体检 + 备份 + 隔离区 + 审计 + 四类清理；不新增端口，全部走现有 API。
"""
from ..teacher import router, db as teacher_db


def _fail(code, message):
    from fastapi.responses import JSONResponse
    from ...schemas import ApiError, ApiFail
    return JSONResponse(status_code=400,
                        content=ApiFail(error=ApiError(code=code, message=message)).model_dump())


@router.get("/data/overview")
def data_overview():
    """清理页首屏：库、课堂、孤儿、备份、回收站一次给全。"""
    return {"ok": True, "data": teacher_db().data_overview()}


@router.get("/data/classroom")
def data_classroom():
    return {"ok": True, "data": teacher_db().data_classroom()}


@router.get("/data/orphans")
def data_orphans():
    return {"ok": True, "data": teacher_db().data_orphans()}


@router.get("/data/backups")
def data_backups():
    return {"ok": True, "data": teacher_db().data_backups()}


@router.post("/data/backups/prune")
def data_backup_prune(body: dict):
    d = body or {}
    keep = d.get("keep") or 10
    weekly = d.get("weekly") or 0
    try:
        keep = int(keep)
        weekly = int(weekly)
    except (TypeError, ValueError):
        return _fail("BAD_KEEP", "保留份数要是数字")
    return {"ok": True, "data": teacher_db().data_backup_prune(
        keep, str(d.get("operator") or "teacher"), weekly=weekly)}


@router.get("/data/health")
def data_health():
    """★ 7.2.2 数据防呆·启动自检：当前库是否明显比备份空（只读，不改数据）。"""
    return {"ok": True, "data": teacher_db().data_health()}


@router.post("/data/backups/restore")
def data_backup_restore(body: dict):
    """★ 7.2.2 从整库备份恢复。body: {name, confirm:"RESTORE"}"""
    d = body or {}
    result = teacher_db().data_backup_restore(
        d.get("name") or "", d.get("confirm") or "",
        str(d.get("operator") or "teacher"))
    if not result.get("ok"):
        code = str(result.get("error") or "RESTORE_FAILED")
        msg = {"BAD_NAME": "备份文件名不合法",
               "NEED_CONFIRM": "需要确认（confirm=RESTORE）",
               "IN_CLASS": "正在上课，请先下课再恢复",
               "NOT_FOUND": "备份文件不存在",
               "BAD_BACKUP": str(result.get("reason") or "这份备份打不开")}.get(
                   code, "恢复失败")
        return _fail(code, msg)
    return {"ok": True, "data": result}


@router.post("/data/clean")
def data_clean(body: dict):
    d = body or {}
    result = teacher_db().data_clean(
        d.get("items") or [], str(d.get("reason") or ""),
        str(d.get("operator") or "teacher"))
    if not result.get("ok"):
        code = str(result.get("error") or "CLEAN_FAILED")
        msg = "没有选中要清理的记录" if code == "EMPTY" else "不允许的清理类型"
        return _fail(code, msg)
    return {"ok": True, "data": result}


@router.get("/data/inventory")
def data_inventory():
    return {"ok": True, "data": teacher_db().data_inventory()}


@router.post("/data/scan")
def data_scan():
    return {"ok": True, "data": teacher_db().data_scan()}


@router.get("/data/rows")
def data_rows(kind: str = "", limit: int = 50, offset: int = 0):
    data = teacher_db().data_rows(kind, limit, offset)
    if data.get("error"):
        return _fail("BAD_KIND", "未知的体检类别")
    return {"ok": True, "data": data}


@router.post("/data/backup")
def data_backup():
    return {"ok": True, "data": teacher_db().data_backup()}


@router.post("/data/quarantine")
def data_quarantine(body: dict):
    d = body or {}
    result = teacher_db().data_quarantine(
        d.get("items") or [], str(d.get("reason") or ""),
        str(d.get("operator") or "teacher"))
    if not result.get("ok"):
        return _fail("QUARANTINE_FAILED", "没有可清理的记录")
    return {"ok": True, "data": result}


@router.get("/data/quarantine")
def data_quarantine_list(status: str = "active", limit: int = 100):
    return {"ok": True, "data": teacher_db().data_quarantine_list(status, limit)}


@router.post("/data/restore")
def data_restore(body: dict):
    d = body or {}
    return {"ok": True, "data": teacher_db().data_restore(
        d.get("ids") or [], str(d.get("operator") or "teacher"))}


@router.post("/data/purge")
def data_purge(body: dict):
    d = body or {}
    result = teacher_db().data_purge(
        d.get("ids") or [], str(d.get("confirm") or ""),
        str(d.get("operator") or "teacher"))
    if not result.get("ok"):
        return _fail(str(result.get("error") or "PURGE_FAILED"),
                     "请确认后再永久删除")
    return {"ok": True, "data": result}


@router.get("/data/log")
def data_log(limit: int = 100):
    return {"ok": True, "data": teacher_db().data_log(limit)}
