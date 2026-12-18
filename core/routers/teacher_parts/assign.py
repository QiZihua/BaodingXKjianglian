# -*- coding: utf-8 -*-
"""教师端路由 · 下发 / 计时域。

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


@router.get("/assign", response_model=None)
def assign_get() -> dict:
    """当前下发给全班的题目（老师点"下发题目"后学生端会看到）。"""
    try:
        a = db().assign_get()
    except Exception:
        a = None
    # ★ 5.1.1：带上教师机当前时间，前端拿它算时钟偏移（倒计时对得上）
    return {"ok": True, "data": {"assign": a, "server_now": time.time()}}


@router.post("/assign", response_model=None)
def assign_set(body: dict) -> dict:
    """下发题目 / 清除下发。

    ★ 5.1.1 计时：``duration``（秒，选填）不传 = 按题型自动算
      （操作题 180s / 选择判断 120s，预设在 flags）。
      ``on_expire`` = none（默认，只提示）/ lock / collect，留给后续版本。
    """
    ids = body.get("ids") or []
    ids = [int(i) for i in ids if str(i).strip().isdigit()]
    klass = str(body.get("klass") or "").strip()
    auto_sec = 0
    duration = None
    on_expire = str(body.get("on_expire") or "none").strip() or "none"
    try:
        if not ids:
            db().assign_clear()
            msg = "已清除下发。"
        else:
            d = db()
            # ★ 6.2.2 下发门禁：必须先「上课」并选定模式（单班授课 / 混班练习）
            _s = d.session() or {}
            if not int(_s.get("started_at") or 0):
                return JSONResponse(status_code=400, content={
                    "ok": False, "error": {
                        "code": "NO_SESSION",
                        "message": "还没开始上课：请先在顶栏点「上课」，"
                                   "选择「单班授课」或「混班练习」，再下发题目。"}})
            # 自动时长：按勾选题型累加；老师手改（duration）优先
            try:
                from src import bank
                auto_sec, _op, _ch = bank.time_plan(ids, d.timer_presets())
            except Exception:
                auto_sec = 0
            # 语义：字段缺省/空串 = 按题型自动；显式传 0 = 不计时（老行为）
            raw = body.get("duration")
            if raw is None or str(raw).strip() == "":
                duration = None
            else:
                try:
                    duration = max(0, int(float(raw)))
                except (TypeError, ValueError):
                    duration = None
            d.assign_set(ids, klass, duration if duration is not None else auto_sec,
                         auto_sec=auto_sec, on_expire=on_expire)
            msg = "已下发 %d 道题，全班学生端都能看到。" % len(ids)
            # ★ 5.0.9：**下发即记进度**。老师上完一节顺手下发过题，
            #   就不用再跑讲题页点一次「记录本班进度」了。
            #   只记还没算过已讲的题（差集），重复下发不会堆垃圾。
            try:
                k_prog = (klass or "").strip() or str(
                    (d.session() or {}).get("klass") or "").strip()
                if k_prog:
                    taught = d.teach_progress_taught(k_prog)
                    fresh = [i for i in ids if i not in taught]
                    if fresh:
                        d.teach_progress_set(k_prog, fresh[0], fresh,
                                             qtitle="", subject="", source="auto")
            except Exception:
                pass
    except Exception as e:                       # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "ASSIGN_FAILED",
                                   "message": "下发失败：%s" % e}})
    cur = None
    try:
        cur = db().assign_get()
    except Exception:
        cur = None
    timer = {"duration_sec": int((cur or {}).get("duration_sec") or 0),
             "deadline_ts": float((cur or {}).get("deadline_ts") or 0),
             "auto_sec": int((cur or {}).get("auto_sec") or 0),
             "on_expire": (cur or {}).get("on_expire") or "none",
             # ★ 5.7.0：下发批次时刻，任务据此绑定这批题（0=没下发/已清除）
             "assign_ts": float((cur or {}).get("ts") or 0),
             "server_now": time.time()}
    # ★ 5.0.8：下发/结束下发立刻推一条事件。
    #   原来只靠教师端 5 秒轮询，老师从讲题页回到分组/学生页时，
    #   「达标线」和「只看未达标 N 人」还是上一轮的数字 —— 看着像没生效。
    try:
        kevents.emit({"type": "assign", "ids": ids, "klass": klass, **timer})
    except Exception:
        pass
    return {"ok": True, "data": {"ids": ids, "message": msg, **timer}}


@router.get("/timer", response_model=None)
def timer_presets() -> dict:
    """单题时长预设（秒）。前端算"本轮自动多少分钟"要用同一份口径。"""
    p = db().timer_presets()
    return {"ok": True, "data": {"op_sec": p["op"], "choice_sec": p["choice"],
                                  "choice_keys": ["single", "judge"]}}


@router.post("/assign/extend", response_model=None)
def assign_extend(body: dict) -> dict:
    """「+1 分钟」：把本轮截止时间往后推。

    ★ 必须走这个接口而不是前端本地改 —— 学生端只认服务端的 deadline，
      本地改只对老师自己那块钟有效。
    """
    try:
        sec = int(body.get("sec") or 60)
    except (TypeError, ValueError):
        sec = 60
    d = db()
    dl = d.assign_extend(sec)
    if dl is None:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_TIMER",
                                   "message": "本轮没有在计时（或没有下发）"}})
    cur = d.assign_get() or {}
    timer = {"duration_sec": int(cur.get("duration_sec") or 0),
             "deadline_ts": float(cur.get("deadline_ts") or 0),
             "auto_sec": int(cur.get("auto_sec") or 0),
             "on_expire": cur.get("on_expire") or "none",
             "server_now": time.time()}
    try:
        kevents.emit({"type": "assign", "ids": cur.get("ids") or [],
                      "klass": cur.get("klass") or "", **timer})
    except Exception:
        pass
    return {"ok": True, "data": {"message": "已延长 %d 秒" % sec, **timer}}
