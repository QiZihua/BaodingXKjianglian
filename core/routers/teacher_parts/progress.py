# -*- coding: utf-8 -*-
"""教师端路由 · 授课进度域。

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


# ---------------------------------------------------------------- 授课进度（5.0.1）
@router.get("/teach_progress", response_model=None)
def teach_progress(klass: str | None = None) -> dict:
    """某班当前进度；未手动标记时按学生作答自动推断并标注 source=auto。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    return {"ok": True, "data": db().teach_progress_current(k)}


@router.get("/teach_progress/all", response_model=None)
def teach_progress_all() -> dict:
    """按班总览（进度页卡片数据源）。"""
    return {"ok": True, "data": db().teach_progress_all()}


@router.get("/teach_progress/history", response_model=None)
def teach_progress_history(klass: str | None = None, limit: int = 200) -> dict:
    """某班的授课时间轴。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    return {"ok": True, "data": db().teach_progress_history(k, limit)}


@router.get("/teach_progress/overview", response_model=None)
def teach_progress_overview() -> dict:
    """全部班级概览：每班已讲题号 + 最近记录时间（分母由前端按题库算）。"""
    return {"ok": True, "data": {"items": db().teach_progress_overview()}}


@router.post("/teach_progress/cancel", response_model=None)
def teach_progress_cancel(body: dict) -> dict:
    """取消某题「已讲」——记错了的兜底（写一条 undo，不改历史）。"""
    k = str(body.get("klass") or "").strip()
    qid = body.get("qid")
    if not k or not qid:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT",
                                   "message": "缺少班级或题号"}})
    ok = db().teach_progress_cancel(k, qid)
    return {"ok": True, "data": {"cancelled": bool(ok), "klass": k,
                                 "qid": int(qid)}}


@router.post("/teach_progress", response_model=None)
def teach_progress_set(body: dict) -> dict:
    """标记讲到此处：qids 是本次一组题，qid 是当前题，note 选填。"""
    k = str(body.get("klass") or "").strip()
    qid = int(body.get("qid") or 0)
    if not k or not qid:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "班级与题号必填"}}
    qids = body.get("qids") or []
    if not isinstance(qids, list):
        qids = []
    db().teach_progress_set(
        k, qid, qids=qids,
        qtitle=str(body.get("qtitle") or "")[:120],
        subject=str(body.get("subject") or "")[:40],
        note=str(body.get("note") or "")[:200])
    return {"ok": True, "data": db().teach_progress_current(k)}
