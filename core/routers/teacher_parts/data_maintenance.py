# -*- coding: utf-8 -*-
"""教师端路由 · 数据源维护（5.3.5）。

只读体检 + 备份 + 隔离区 + 审计；不新增端口，全部走教师端现有 API。
"""
from ..teacher import router, db as teacher_db


def _fail(code, message):
    from fastapi.responses import JSONResponse
    from ...schemas import ApiError, ApiFail
    return JSONResponse(status_code=400,
                        content=ApiFail(error=ApiError(code=code, message=message)).model_dump())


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
