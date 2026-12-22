# -*- coding: utf-8 -*-
"""教师端路由 · 概览 / 学生 / 呼叫域。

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


@router.get("/classes", response_model=None)
def classes() -> dict:
    """班级清单 = 老师用过的班级簿 + 成绩库里出现过的班级。

    ★ 4.3.2：上课前库是空的也要能选班 —— 班级簿存在 flags 里，下课归档
      只清 reports/seen/calls，不会把它一起删掉。
    """
    return {"ok": True, "data": {"items": db().classes()}}


@router.post("/klass_book", response_model=None)
def klass_book_action(body: dict) -> dict:
    """记住 / 移除一个常用班级（老师手输过的班级名，跨下课保留）。"""
    d = db()
    name = str(body.get("klass") or "").strip()
    if str(body.get("action") or "add").strip() == "forget":
        items = d.forget_klass(name)
    else:
        items = d.remember_klass(name)
    return {"ok": True, "data": {"items": items}}


@router.get("/days", response_model=None)
def days(klass: str | None = None) -> dict:
    """有成绩的日期（新的在前）；传 klass 时只列这个班有课的日子。"""
    return {"ok": True, "data": {
        "items": db().days((klass or "").strip() or None)}}


@router.get("/overview/session", response_model=None)
def overview_session(klass: str | None = None) -> dict:
    """本堂（本轮下发之后）的逐题进度 + 计数，给概览页「堂课驾驶舱」用。

    与 ``/overview`` 的区别：那个按「班级 / 日期」口径、含历史；这个只认
    ``assign.base_id`` 水位线，是纯"这一堂课"的数据。没下发时返回空题目列表，
    前端据此显示「本堂还没下发」而不是一片 0。
    """
    d = db()
    g = d.goal_state()
    return {"ok": True, "data": d.session_view(klass, g.get("goal") or 0)}


@router.get("/overview/lesson_last", response_model=None)
def overview_lesson_last(klass: str | None = None) -> dict:
    """最近一堂已归档课的成绩摘要（「与上一堂比」）。没归档过就是 None。"""
    return {"ok": True, "data": db().lesson_last(klass or None)}


@router.get("/overview", response_model=None)
def overview(klass: str | None = None, day: str | None = None,
              demo: bool = False) -> dict:
    """概览页四块内容（KPI / 得分分布 / 科目正确率 / 难题榜）一次给全。

    3.x 的 ``overview_bundle`` 把这四块合并成一次表扫描 —— 概览是首屏
    且每 5 秒被动刷新一次，这个性能差别直接决定"跟不跟手"。
    """
    f = _filter(klass, day, demo)
    b = db().overview_bundle(f["demo"], f["klass"], f["day"])
    # ★ db 返回的是紧凑元组，这里展开成有名字的字段（见模块说明）：
    #   hard    = [(qid, subject, qtitle, 人次, 得分率), ...]
    #   subjects = [(subject, 人次, 得分率), ...]
    #   前端按下标读很容易错位（4.0 初版把 subjects 当对象读，界面全是 NaN%）。
    hard = [{"qid": qid, "subject": subject, "qtitle": title,
             "n": n, "rate": rate}
            for (qid, subject, title, n, rate) in b["hard"]]
    subjects = [{"subject": subject, "n": n, "rate": rate}
                for (subject, n, rate) in b["subjects"]]
    return {"ok": True, "data": {
        "kpi": b["ov"],
        "dist": b["dist"],
        "subjects": subjects,
        "hard": hard,
    }}


def _dedupe_same_host(items: list) -> list:
    """同一台机器**同时只算一个人在座**（3.x ``ui6._dedup_same_host`` 的 4.0 版）。

    机房里一台机器一节课换好几个人；学生端一开机就上报时还没登记，
    会留下一条以 Windows 用户名（如 ``hpp``）为姓名的记录，登记后又多一条
    「22 张三」——两张卡都显示"在线"，老师以为多了一台机器。

    4.0 已从源头修（未登记不连教师端，见 src/reporter.has_identity），
    这里是**兜底**：老数据、老师本机的演示记录、升级前留下的记录都可能撞车。
    规则：同 host（没有 host 用 ip）里，只有 last_seen 最新的那位保持在线，
    其余降级为离线 —— 不删数据（历史成绩还要看），只是不假装"同时在线"。
    """
    newest = {}
    for it in items:
        if not it.get("online"):
            continue
        key = (it.get("host") or it.get("ip") or "").strip().lower()
        if not key:
            continue
        cur = newest.get(key)
        if cur is None or (it.get("lastSeen") or 0) > (cur.get("lastSeen") or 0):
            newest[key] = it
    for it in items:
        if not it.get("online"):
            continue
        key = (it.get("host") or it.get("ip") or "").strip().lower()
        if key and newest.get(key) is not it:
            it["online"] = False
            # 前端据此给一句说明（"该机位已由 张三 登记"），不显示成因不明的离线
            it["sameHostAs"] = newest[key].get("student") or ""
    return items


@router.get("/students", response_model=TeacherStudentsOk)
def students(klass: str | None = None, day: str | None = None,
             within: int | None = None, demo: bool = False) -> dict:
    """学生网格 / 表格的数据。

    TeacherDB.students() 返回 12 元组，这里转成有名字的字典 ——
    前端不该去记"第 7 个下标是 rate"这种事。
    """
    f = _filter(klass, day, demo)
    d = db()
    rows = d.students(within, f["demo"], f["klass"], f["day"])
    # ★ 7.0.1 课堂 Beta：每人本轮"看过操作提示"的题数（与 reports.used_hint 同口径）。
    #   单独聚合而不是塞进 students() 的 12 元组，理由见 db_parts/students.py。
    try:
        hints = d.hint_used_map(f["demo"], f["klass"], f["day"])
    except Exception:                         # noqa: BLE001
        hints = {}
    now = time.time()
    online_window = 15 * 60      # 与 3.x 的 ONLINE_WINDOW 一致
    out = []
    for r in rows:
        (k, stu, host, ip, last_seen, cnt, rate, seconds,
         last_qid, last_score, last_total, last_seconds) = r
        seat_no, seat_src = d.seat_of_student(k, stu, ip)
        out.append({
            "klass": k or "",
            "student": stu or "",
            "host": host or "",
            "ip": ip or "",
            "seatNo": seat_no,
            "seatSource": seat_src,
            "lastSeen": int(last_seen or 0),
            # ★ 在线判定用同一套窗口，否则网格里的"在线"会和顶栏对不上
            "online": bool(last_seen and now - last_seen <= online_window),
            "count": int(cnt or 0),
            "rate": float(rate or 0.0),
            "seconds": int(seconds or 0),
            "lastQid": last_qid,
            "lastScore": float(last_score or 0.0),
            "lastTotal": float(last_total or 0.0),
            "lastSeconds": int(last_seconds or 0),
        })
    # ★ 正常退出的学生立刻判离线：学生端关软件/关机时会发一包 ``bye``，
    #   教师端记下"下线时间"。这里只有当**下线时间晚于最后活动时间**才算
    #   （之后再有任何 ping/轮询/交卷，last_seen 就会超过它，自动恢复在线）。
    #   崩溃/被强杀没有 bye，仍按 ONLINE_WINDOW（15 分钟）兜底 —— 这是有意的：
    #   网络抖一下就判离线，卡片会一直闪。
    try:
        off = db().offline_map()
    except Exception:
        off = {}
    if off:
        for it in out:
            mark = off.get((it["student"], it["host"]))
            if mark and mark >= (it["lastSeen"] or 0):
                it["online"] = False
    _dedupe_same_host(out)

    # ★ 4.3.1 学生卡三状态 + 本堂积分，随本页**一次**返回：
    #   · assignDone / assignTotal = 本轮「全对题数 / 下发题数」（下发中蓝色）
    #   · roundDone               = 本轮已全部满分（完成态绿边 ✓）
    #   · points                  = 本堂累计满分完成轮数（粉色星标）
    #   完成名单与积分都取自 assign_points，重启不丢；下课归档后自动清零。
    try:
        d = db()
        a = d.assign_get()
        sk, since = d.classroom_scope()
        pts = d.points_map(since, sk)
        # 全班做完时 assign 会被自动清掉，此时读积分表里「刚结束那一轮」
        # 的完成名单，绿边 / ✓ 才不会随着下发结束一起消失。
        comp = d.completed_map(a["ts"] if a else None)
        # ★ 5.1.3：since 传**本堂开始时间**，让"下发前已满分"的题也算进本轮完成
        #   （学生端 16/17、卡片第二行 16/17 同源，这里不一起改就会两边不一致）
        prog = (d.assign_round_progress(a["ids"], since, sk,
                                        a.get("base_id") or 0) if a else {})
        ansr = (d.assign_round_answered(a["ids"], since, sk,
                                        a.get("base_id") or 0) if a else {})
    except Exception:
        a, pts, comp, prog, ansr = None, {}, set(), {}, {}
    total = len(a["ids"]) if a else 0
    for it in out:
        key = "%s\u0000%s" % (it["klass"], it["student"])
        done = int(prog.get((it["klass"], it["student"])) or 0) if a else 0
        attempted = int(ansr.get((it["klass"], it["student"])) or 0) if a else 0
        it["points"] = int(pts.get(key) or 0)
        it["hintUsed"] = int(hints.get((it["klass"], it["student"]), 0))
        it["assignDone"] = done if a else None
        it["assignFull"] = done if a else None
        it["assignAnswered"] = attempted if a else None
        it["assignTotal"] = total if a else None
        # 下发已结束（全班完成自动清 / 老师手动结束）也要保住已完成者的
        # 绿边 ✓；新一轮下发时 comp 只认新 ts，历史完成态自然退掉。
        round_done = bool(key in comp or (a and done >= total))
        it["roundDone"] = round_done
        deadline = float(a.get("deadline_ts") or 0) if a else 0
        it["assignDeadline"] = deadline
        if not a:
            it["assignState"] = "full" if round_done else "none"
        elif done >= total:
            it["assignState"] = "full"
        elif deadline and now > deadline:
            it["assignState"] = "expired"
        elif attempted >= total:
            it["assignState"] = "all_submitted"
        elif attempted > 0:
            it["assignState"] = "working"
        else:
            it["assignState"] = "not_started"

    # ★ 4.3.3 未达标识别：分子 = 本堂去重作答题数（reports），分母 = 在座名单
    #   （seen，一题不做的人也在里面）。课中才启用；未上课不显示达标线，
    #   免得把历史成绩当成「这堂课」来评判。
    seat_max = 0
    try:
        d2 = db()
        g = d2.goal_state()
        sk, since = d2.classroom_scope()
        ans = d2.answered_map(sk, since) if since else {}
        goal = g["goal"] if since else 0
        unsigned = d2.unsigned_seats(sk, since) if since else []
        seat_max = max(d2.parse_seats(d2.seats_spec()), default=0)
        # P2-2：名单座位与实际上线机号也纳入 seatMax，避免「名单排到 60 号、
        # 本堂范围只写到 1-50」时网格少画后面 10 个固定槽。
        by_seat, _ = d2.seat_map(sk) if sk else ({}, {})
        roster_nos = [int(k) for k in by_seat if str(k).isdigit()]
        if roster_nos:
            seat_max = max(seat_max, max(roster_nos))
        seen_nos = [int(it["seatNo"]) for it in out if it.get("seatNo")]
        if seen_nos:
            seat_max = max(seat_max, max(seen_nos))
    except Exception:
        g, ans, goal, unsigned = {"auto": True, "assignCount": 0}, {}, 0, []
    for it in out:
        n = int(ans.get((it["klass"], it["student"]), 0))
        it["answered"] = n
        it["goal"] = goal
        it["level"] = ("ok" if not goal or n >= goal
                       else ("zero" if n == 0 else "below"))
        it["signed"] = True
    return {"ok": True, "data": {
        "items": out, "count": len(out),
        "assignTs": (a["ts"] if a else 0),
        "roundDoneCount": len(comp),
        "goal": goal,
        "autoGoal": bool(g.get("auto", True)),
        "assignCount": int(g.get("assignCount") or 0),
        "unsignedSeats": unsigned,
        "seatMax": seat_max,
    }}


@router.get("/calls", response_model=None)
def calls(klass: str | None = None) -> dict:
    """每个学生当前的呼叫状态（点名 / 指导 / 求助）。

    ★ 这一份数据同时喂给三处：学生网格的铃铛（C10）、详情抽屉的红条、
      以及呼叫按钮的显隐（C09）—— 界面不该自己算时序。
    """
    f = _filter(klass, None)
    st = db().call_states(f["klass"])
    out = []
    for (k, stu), v in st.items():
        d = dict(v)
        d["online"] = True
        out.append(d)
    # 有求助（src=student、kind=help、state=open）的排前面 —— 老师在等回复
    out.sort(key=lambda r: (0 if (r.get("src") == "student"
                                  and r.get("kind") == "help"
                                  and r.get("state") == "open") else 1,
                            -(r.get("ts") or 0)))
    return {"ok": True, "data": {"items": out}}


@router.post("/call", response_model=None)
def call_action(body: dict) -> dict:
    """老师的呼叫动作（抽屉里的那排按钮）。

    kind 的取值与 3.x 的 ``teacher/ui6.py`` 完全一致：

        ask    点名提问（学生端弹**必答**窗）；再点一次 = 结束这次提问
        note   发一句指导（同样必看）
        reply  打字回复学生的求助（学生端看完点「知道了」就能关）
        done   标记已处理（收掉学生的求助）
        ignore 忽略（收掉学生的求助，不回复）
        close  结束呼叫（学生端清空卡片并关窗）

    ★ 这里只是往 calls 表写一条 —— 学生端每 2.5 秒轮询一次来取，
      不需要教师端能反向连学生机（见 src/netproto.py 的模块注释）。
    """
    kind = str(body.get("kind") or "").strip()
    klass = str(body.get("klass") or "").strip()
    student = str(body.get("student") or "").strip()
    text = str(body.get("text") or "").strip()
    host = str(body.get("host") or "").strip()
    if kind not in ("ask", "note", "reply", "done", "ignore", "close"):
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_KIND",
                                   "message": "不认识的呼叫动作：%s" % kind}})
    if not student:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_STUDENT",
                                   "message": "没指定学生。"}})

    d = db()
    cur = d.call_states(klass or None).get((klass, student))
    message = ""

    if kind == "ask":
        # 已有活跃提问 → 再点是「结束提问」（3.x 同款）
        if cur and cur.get("kind") == "ask" and cur.get("state") in ("pending", "seen"):
            d.add_call(klass, student, host, "close", src="teacher")
            if cur.get("id"):
                d.set_call_state(cur["id"], "closed")
            message = "已结束 %s %s 的提问（学生端弹窗会退出）。" % (klass, student)
        else:
            d.add_call(klass, student, host, "ask",
                       text=text or "请回答老师的问题", src="teacher")
            message = "已向 %s %s 发出提问（学生端会弹出必答弹窗）。" % (klass, student)

    elif kind == "note":
        if cur and cur.get("kind") == "note" and cur.get("state") in ("pending", "seen"):
            d.add_call(klass, student, host, "close", src="teacher")
            if cur.get("id"):
                d.set_call_state(cur["id"], "closed")
            message = "已结束 %s %s 的指导（学生端弹窗会退出）。" % (klass, student)
        else:
            if not text:
                return JSONResponse(status_code=400, content={
                    "ok": False, "error": {"code": "NO_TEXT",
                                           "message": "指导内容不能为空。"}})
            d.add_call(klass, student, host, "note", text=text, src="teacher")
            message = "已给 %s %s 发出指导（学生端会弹出必看弹窗）。" % (klass, student)

    elif kind == "reply":
        if not (cur and cur.get("kind") == "help" and cur.get("state") == "open"):
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "NO_HELP",
                                       "message": "这个人当前没有待处理的求助。"}})
        if not text:
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "NO_TEXT",
                                       "message": "回复内容不能为空。"}})
        d.add_call(klass, student, host, "reply", text=text, src="teacher")
        d.close_help(klass, student, "handled")
        message = "已回复 %s %s，回复已送达学生端。" % (klass, student)

    elif kind == "done":
        if not cur:
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "NO_CALL",
                                       "message": "这个人当前没有呼叫。"}})
        if cur.get("src") == "student":
            d.close_help(klass, student, "handled")
        else:
            if cur.get("id"):
                d.set_call_state(cur["id"], "closed")
        message = "已把 %s %s 的求助标记为已处理。" % (klass, student)

    elif kind == "ignore":
        if not (cur and cur.get("kind") == "help" and cur.get("state") == "open"):
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "NO_HELP",
                                       "message": "这个人当前没有待处理的求助。"}})
        d.close_help(klass, student, "handled")
        message = "已忽略 %s %s 的求助。" % (klass, student)

    elif kind == "close":
        d.add_call(klass, student, host, "close", src="teacher")
        if cur and cur.get("id"):
            d.set_call_state(cur["id"], "closed")
        message = "已结束 %s %s 的呼叫。" % (klass, student)

    return {"ok": True, "data": {"kind": kind, "message": message}}


@router.get("/student", response_model=None)
def student_detail(name: str, klass: str | None = None,
                   day: str | None = None, demo: bool = False) -> dict:
    """某个学生的详情抽屉：逐条记录 + 薄弱考点。"""
    f = _filter(klass, day, demo)
    d = db()
    rows = d.student_detail(name, "", f["klass"], f["day"])
    records = [{
        "qid": r[0], "subject": r[1], "score": r[2] or 0.0,
        "total": r[3] or 0.0, "seconds": r[4] or 0, "ts": r[5] or 0,
        # ★ 7.0.1：这一条作答是否看过操作提示（抽屉里标「提示」）
        "hintUsed": bool(r[6]) if len(r) > 6 else False,
    } for r in rows]
    weak = d.student_weak(name, "", f["klass"], f["demo"], f["day"])
    return {"ok": True, "data": {"name": name, "records": records,
                                  "weak": weak}}


@router.post("/rename", response_model=None)
def rename(body: dict) -> dict:
    """改学生的班级/姓名（抽屉里的基础信息可改）。

    ★ 教师端全靠 (班级, 姓名) 认人，所以改名要把三张表一起改
      （reports / seen / calls）—— 3.x 的 db.rename_student 已经做对了。
    """
    old_k = str(body.get("oldKlass") or "").strip()
    old_n = str(body.get("oldName") or "").strip()
    new_k = str(body.get("klass") or "").strip()
    new_n = str(body.get("student") or "").strip()
    if not old_n or not new_n:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT",
                                   "message": "姓名不能为空。"}})
    try:
        from src import validate
        ok, k, n, tip = validate.check_identity(new_k, new_n)
        if not ok:
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "INVALID",
                                       "message": tip or "班级/姓名不合规"}})
    except Exception:
        pass
    try:
        n = db().rename_student(old_k, old_n, new_k, new_n)
    except Exception as e:                       # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "RENAME_FAILED",
                                   "message": "改名失败：%s" % e}})
    return {"ok": True, "data": {"klass": new_k, "student": new_n,
                                 "changed": n,
                                 "message": "已改名为 %s %s" % (new_k, new_n)}}


@router.post("/ban_help", response_model=None)
def ban_help(body: dict) -> dict:
    """「禁止请教」开关（C17）。

    ★ 学生端每 2.5 秒轮询一次就会拿到这个状态，所以开关**立即生效**，
      而且状态入库（flags 表），教师端重启后保持。
    """
    on = bool(body.get("on"))
    db().set_ban_help(on)
    return {"ok": True, "data": {"on": on,
                                 "message": "已禁止学生请教" if on
                                 else "已恢复学生请教"}}


@router.get("/ban_help", response_model=None)
def ban_help_state() -> dict:
    """「禁止请教」当前状态。"""
    return {"ok": True, "data": {"on": bool(db().ban_help())}}
