# -*- coding: utf-8 -*-
"""教师端路由 · 分组 / 归档域。

由 core/routers/teacher.py 拆分而来；路径与行为保持不变。
"""
import json
import os
import re
import time
from pathlib import Path

from fastapi import Body
from fastapi.responses import JSONResponse

from ... import events as kevents
from ...schemas import (
    SessionActionBody,
    SessionPreflightOk,
    SessionStartOk,
    TeacherStudentsOk,
)
from ..teacher import _fail, _filter, _flag, db, router, server_state


@router.post("/group_race", response_model=None)
def set_group_race(body: dict) -> dict:
    """「开始 / 结束竞赛」（L2）：分组模式已开、且老师点「开始竞赛」后触发。

    ★ 这是**课堂可选功能**：关着的时候学生端界面和以前一模一样，
      老师打开后学生端右栏才会出现。状态通过 WS 实时推给学生端（带增量）。
    """
    on = bool(body.get("on"))
    d = db()
    d.set_group_race(on)
    try:
        kevents.emit({"type": "race", "on": on})
    except Exception:
        pass
    return {"ok": True, "data": {
        "on": on,
        "message": "已开启小组竞赛：学生端右栏显示本组名次与错题" if on
        else "已关闭小组竞赛：学生端恢复原样",
    }}


@router.get("/group_race", response_model=None)
def group_race_state() -> dict:
    return {"ok": True, "data": {"on": bool(db().group_race())}}


@router.post("/group_mode", response_model=None)
def set_group_mode(body: dict) -> dict:
    """「分组模式」总开关（L0/L1）。默认关；开着 = 分组布局可用。

    ★ 两级语义：分组模式开 ≠ 竞赛开打。老师先分好组、讲一会，
      再在分组页点「开始竞赛」学生端才进实时榜。
    """
    on = bool(body.get("on"))
    d = db()
    d.set_group_mode(on)
    try:
        kevents.emit({"type": "group_mode", "on": on})
    except Exception:
        pass
    return {"ok": True, "data": {
        "on": on,
        "message": "已开启分组模式：分组页可操作（分好组 / 评价 / 下发 / 扣分）" if on
        else "已关闭分组模式：分组页已收起",
    }}


@router.get("/group_mode", response_model=None)
def group_mode_state() -> dict:
    return {"ok": True, "data": {"on": bool(db().group_mode())}}


@router.get("/net", response_model=None)
def net() -> dict:
    """网络状态（顶栏的网络徽标 + 设置的网络页都用它）。"""
    return {"ok": True, "data": server_state()}


@router.post("/archive", response_model=None)
def archive(body: dict) -> dict:
    """一键归档（C02）。

    归档 = 把当前成绩/在线/呼叫记录打包存到 ``%LOCALAPPDATA%\\XKTeacher\\归档``，
    并**清空**当前库。归档后不再进统计 —— 这一点必须让老师在确认框里看到。
    """
    label = str(body.get("label") or "").strip()
    try:
        # archive_all 返回 (reports, seen, calls, 落盘文件路径)
        n_reports, n_seen, n_calls, saved = db().archive_all(label)
    except Exception as e:                       # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "ARCHIVE_FAILED",
                                   "message": "归档失败：%s" % e}})
    path = str(saved) if saved else ""
    where = path if path else "（只清库，没落文件）"
    return {"ok": True, "data": {
        "path": path,
        "counts": {"reports": n_reports, "seen": n_seen, "calls": n_calls},
        "message": "已归档 %d 条成绩 / %d 条在线 / %d 条呼叫到 %s"
                   "（归档后不再进统计）" % (n_reports, n_seen, n_calls, where),
    }}


@router.get("/archives", response_model=None)
def archives() -> dict:
    """归档区概览（设置页的「导入记录」用）。

    db.archive_history() 返回的是 ``(次数, 最近一次时间戳, 累计成绩条数)``
    —— 直接塞进 items 的话前端拿到的是 ``[14, 1793660747, 298]`` 这种没法用的
    东西。这里拆成有名字的字段，前端不用去记下标含义。
    """
    try:
        n, last_ts, total = db().archive_history()
    except Exception:
        n, last_ts, total = 0, 0, 0
    return {"ok": True, "data": {"items": [{
        "count": int(n or 0),
        "lastTs": int(last_ts or 0),
        "totalReports": int(total or 0),
    }]}}


@router.post("/import", response_model=None)
def import_records(body: dict) -> dict:
    """导入学生成绩包（C16）。

    mode=merge 追加（默认）；mode=replace 覆盖（会先清空当前库）。
    """
    path = str(body.get("path") or "").strip()
    mode = str(body.get("mode") or "merge").strip()
    if not path or not Path(path).exists():
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_FILE",
                                   "message": "找不到成绩包：%s" % (path or "（空）")}})
    try:
        n = db().import_records(path, mode)
    except Exception as e:                       # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "IMPORT_FAILED",
                                   "message": "导入失败：%s" % e}})
    return {"ok": True, "data": {"count": int(n or 0),
                                 "message": "已导入 %s 条记录" % (n or 0)}}


@router.post("/clear", response_model=None)
def clear() -> dict:
    """清空当前库（"全部重做"）。"""
    try:
        db().clear()
    except Exception as e:                       # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "CLEAR_FAILED",
                                   "message": "清空失败：%s" % e}})
    return {"ok": True, "data": {"message": "已清空本节课的成绩记录。"}}
