# -*- coding: utf-8 -*-
"""教师端 API。

**数据源直接复用 3.x 的 ``src/teacher/db.py``**（TeacherDB）——
不重写统计逻辑，是这一段设计的核心原因：

    · 教师端的统计口径（认人不认机、排除演示、日期/班级筛选、
      难度榜、错题明细、排名……）在 3.x 里已经打磨了很多年，
      重写一遍必然对不上，老师的存档也会不兼容；
    · 3.x 的教师端还能**直接读 4.0 学生的成绩**（协议没变），
      两代混跑一个班完全没问题。

本模块只做三件事：
    1. 惰性打开 TeacherDB（%LOCALAPPDATA%\\XKTeacher\\teacher.db，
       与学生端的数据目录彻底隔离 —— 见 src/teacher/paths.py）；
    2. 把 TeacherDB 的元组/字典查询包成前端好用的 JSON；
    3. 提供老师对学生的**呼叫动作**（点名提问 / 发指导 / 回复 / 忽略 /
       标记已处理 / 结束呼叫），这些动作最终是往 calls 表里写一条，
       学生端下一次轮询就能取到（见 src/netproto.py 的协议说明）。

**教师端服务端的启动**在 ``core/main.py``（--mode teacher），
与本模块共用同一个 TeacherDB 实例（见 ``db()``）。
"""
import json
import os
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse

from .. import events as kevents

router = APIRouter(prefix="/api/teacher", tags=["teacher"])

# ---------------------------------------------------------------- TeacherDB 单例
_DB = None
_DB_LOCK = threading.Lock()
_SERVER = None          # 3.x 的 TeacherServer（接学生端上报的那条 TCP 服务）
_SERVER_ERROR = ""


def db():
    """教师端成绩库（惰性打开，进程内共用一个实例）。

    TeacherDB 自带线程局部只读连接 + 写锁，任意线程调用都安全。
    """
    global _DB
    with _DB_LOCK:
        if _DB is None:
            from src.teacher import db as tdb
            from src.teacher import paths as tpaths
            _DB = tdb.TeacherDB(str(tpaths.db_path()))
        return _DB


def start_server(port: int = 0) -> dict:
    """起教师端 TCP 服务端（学生端就是往这里上报成绩 / 取呼叫）。

    起不来（端口被占）**不能**让教师端整个起不来 —— 界面照常能用
    （只是收不到学生端的上报），所以这里只记错误，不抛。
    """
    global _SERVER, _SERVER_ERROR
    if _SERVER is not None:
        return {"ok": True, "port": getattr(_SERVER, "port", port)}
    try:
        from src.teacher import paths as tpaths
        from src.teacher import server as tserver
        from src import netproto
        # 端口优先级：显式参数 > 环境变量 > 协议默认（19100）。
        # ★ 学生端连的就是这个端口 —— 两边必须一致（教师端界面也会显示它，
        #   老师照着填到学生的"教师机 IP"里）。
        real_port = (port
                     or int(os.environ.get("XK_TEACHER_PORT") or 0)
                     or netproto.DEFAULT_PORT)
        # ★ 2026-11-12 加固：TCP 服务与 HTTP 路由共用同一个 TeacherDB 实例，
        #   消除「同库两条写连接、两把锁」在交卷高峰撞 database is locked。
        _SERVER = tserver.TeacherServer(str(tpaths.db_path()), port=real_port,
                                        name="教师机", db_obj=db())
        # ★ 允许回环来源（127.0.0.1）：教师机本机开学生端演示时，
        #   既能收成绩（标 demo，统计排除）也能收教室呼叫。
        #   3.x 原来把回环也一并丢弃，老师在自己机上点名演示学生端毫无反应。
        _SERVER.allow_loopback = True
        # ★ 把实际端口写进自己的设置文件（%LOCALAPPDATA%\XKTeacher\teacher.json）：
        #   讲题端是独立进程，它要下发就得知道教师端的 TCP 端口
        #   （见 core/routers/assign.py 的 _teacher_port）。教师端改了端口，
        #   讲题端这边也跟得上。
        try:
            from src.teacher import paths as _tpaths
            _tpaths.save_settings(port=real_port)
        except Exception:
            pass

        # ★ 有学生成绩 / 求助进来 → 立刻推给本机教师界面（E07）。
        #   以前教师界面只能等 5 秒自动刷新，60 人的班级看着"卡"。
        #   on_report 跑在教师端 TCP 服务**自己的 asyncio 线程**里，
        #   所以要走 notify_threadsafe 投递到 FastAPI 的事件循环。
        def _on_report(msg):
            try:
                from .. import events as kevents
                kevents.notify_threadsafe({
                    "type": "teacher_changed",
                    "kind": str((msg or {}).get("type") or ""),
                })
            except Exception:
                pass

        _SERVER.on_report = _on_report
        _SERVER.start()
        _SERVER_ERROR = ""
        return {"ok": True, "port": _SERVER.port}
    except Exception as e:                       # noqa: BLE001
        # ★ 原来 _SERVER 已经被赋值，启动失败后下面「if _SERVER is not None」
        #   会直接返回 ok，永远不会重试 —— 教师端就这样一整节课收不到成绩。
        #   失败必须把实例清掉，让下一次调用（含界面刷新）能重新起服务。
        _SERVER = None
        _SERVER_ERROR = str(e)
        try:
            from src import diaglog
            diaglog.log("teacher_server_start_failed", str(e))
        except Exception:
            pass
        return {"ok": False, "error": str(e)}


def server_state() -> dict:
    """教师端服务端的实况（顶栏的网络状态用）。"""
    from src import netproto
    running = _SERVER is not None and getattr(_SERVER, "running", False)
    stats = dict(getattr(_SERVER, "stats", {}) or {}) if _SERVER else {}
    # ★ 本堂实际收到的成绩条数（顶栏「收卷 / 在线」对账用）。
    #   在线人数来自 seen、成绩来自 reports，两者长期背离就是故障信号。
    session_reports = 0
    try:
        d = db()
        sk, since = d.classroom_scope()
        if since:
            sql = "SELECT COUNT(*) FROM reports WHERE COALESCE(demo,0)=0 AND ts>=?"
            args = [since]
            if sk:
                sql += " AND klass=?"
                args.append(sk)
            session_reports = int(d.q.execute(sql, args).fetchone()[0])
    except Exception:
        pass
    return {
        "running": bool(running),
        "port": int(getattr(_SERVER, "port", 0) or netproto.DEFAULT_PORT),
        "error": _SERVER_ERROR,
        "stats": stats,
        "session_reports": session_reports,
        "ips": _local_ips(),
    }


def _local_ips() -> list:
    """本机所有 IPv4（教师端界面上要显示"请让学生连这个地址"）。"""
    try:
        from src import netproto
        return netproto.local_ips_v4()
    except Exception:
        return []


def _fail(code: str, message: str, status: int = 400) -> JSONResponse:
    """统一错误信封（与 profile._fail 同形）。

    ★ 4.3.3 前这里一直没有定义：错误分支（缺姓名 / 下课 action 非法 …）
      只有真正走到才会抛 NameError，正常流程测不出来。补上后错误也能好好回。
    """
    return JSONResponse(status_code=status, content={
        "ok": False, "error": {"code": code, "message": message}})


def _flag(name: str, default: str = "") -> str:
    try:
        return db().get_flag(name) or default
    except Exception:
        return default


# ---------------------------------------------------------------- 筛选参数
def _filter(klass: str | None, day: str | None,
            demo: bool = False) -> dict:
    """把查询参数规整成 TeacherDB 认识的形状。

    空字符串当"不过滤"（前端的下拉默认值就是空串）。

    ``demo=True`` = 把**教师机自己的演示记录**也算进来（3.x 的 inc 开关）。
    默认 False：老师在自己机上演示的满分不能污染班级统计。

    ★ 4.3.1 课中由内核**强制**本堂范围：老师传来的班级 / 日期一律作废，
      统一换成上课时选的班级 + 上课之后的时间。下拉在课中已收起（前端），
      这里是真源，防止绕过界面直接调接口看到串堂数据。
    """
    try:
        sk, since = db().classroom_scope()
    except Exception:
        sk, since = None, 0
    if since:
        return {"klass": sk, "day": None, "demo": bool(demo)}
    return {
        "klass": (klass or "").strip() or None,
        "day": (day or "").strip() or None,
        "demo": bool(demo),
    }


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


@router.get("/grade/queue", response_model=None)
def grade_queue(limit: int = 12) -> dict:
    """★ 5.2.0 全量迁移：集中判分队列，概览页实时展示异步判分进度。"""
    return {"ok": True, "data": db().attempt_recent(limit)}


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


@router.get("/students", response_model=None)
def students(klass: str | None = None, day: str | None = None,
             within: int | None = None, demo: bool = False) -> dict:
    """学生网格 / 表格的数据。

    TeacherDB.students() 返回 12 元组，这里转成有名字的字典 ——
    前端不该去记"第 7 个下标是 rate"这种事。
    """
    f = _filter(klass, day, demo)
    rows = db().students(within, f["demo"], f["klass"], f["day"])
    now = time.time()
    online_window = 15 * 60      # 与 3.x 的 ONLINE_WINDOW 一致
    out = []
    for r in rows:
        (k, stu, host, ip, last_seen, cnt, rate, seconds,
         last_qid, last_score, last_total, last_seconds) = r
        out.append({
            "klass": k or "",
            "student": stu or "",
            "host": host or "",
            "ip": ip or "",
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


@router.get("/rank", response_model=None)
def rank(qid: int, klass: str | None = None, day: str | None = None,
         demo: bool = False) -> dict:
    """某题的得分/用时排名（点「按题排名」用）。"""
    f = _filter(klass, day, demo)
    items = db().ranking(int(qid), f["demo"], f["klass"], f["day"])
    return {"ok": True, "data": {"qid": int(qid), "items": items}}


@router.get("/questions", response_model=None)
def questions(klass: str | None = None, day: str | None = None,
              demo: bool = False) -> dict:
    """库里出现过的题目清单（排名页的题目下拉用）。"""
    f = _filter(klass, day, demo)
    rows = db().questions(f["demo"], f["klass"], f["day"])
    # db 返回的是紧凑元组：
    #   (题号, 科目, 标题, 作答人次, 平均得分率, 满分人次, 平均用时)
    # 展开成字典，前端不按下标猜含义（与 overview 的 hard/subjects 同理）。
    items = [{"qid": qid, "subject": subject, "qtitle": title,
              "n": n, "rate": rate, "full": full, "avgSeconds": avg}
             for (qid, subject, title, n, rate, full, avg) in rows]
    return {"ok": True, "data": {"items": items}}


@router.get("/wrong", response_model=None)
def wrong(klass: str | None = None, day: str | None = None,
          demo: bool = False, hotspot: str | None = None) -> dict:
    """错题明细（按题聚合：错的人数、错误率、涉及班级、名单）。

    ``hotspot``：按能力热点过滤；module → 原始 label 展开后只保留该热点的失分点。
    """
    f = _filter(klass, day, demo)
    d = db()
    rows = d.wrong_items(f["demo"], f["klass"], f["day"],
                         labels=_hotspot_labels(d, hotspot),
                         include_archive=bool(hotspot))
    last = d.last_attempt(f["demo"], f["klass"], f["day"],
                          include_archive=bool(hotspot))

    # 这题有多少人交过（分母）：last_attempt 是"每人每题的最后一次提交"，
    # 条目数就是人数。
    attempts_by_qid = {}
    for (kk, stu, qq) in last:
        attempts_by_qid[qq] = attempts_by_qid.get(qq, 0) + 1

    # 按题聚合
    by_qid = {}
    for (ts, k, stu, qid, subj, title, sub, sub_text, label,
         sc, tt, sec) in rows:
        g = by_qid.get(qid)
        if g is None:
            g = by_qid[qid] = {
                "qid": qid, "subject": subj or "", "title": title or "",
                "errors": 0, "students": {}, "klasses": {},
                "subs": {}, "fixed": set(),
            }
        g["errors"] += 1
        # ★ 认人不认机：同一题可能被不同班同名的人做过 → 用 (班级,姓名) 区分
        g["students"][(k, stu)] = g["students"].get((k, stu), 0) + 1
        g["klasses"][k] = g["klasses"].get(k, 0) + 1
        sk = g["subs"].setdefault(str(sub), {"sub": sub, "text": sub_text,
                                             "errors": 0, "label": label})
        sk["errors"] += 1
        # ★ 已经改对的人不算"还错着"（3.x：错题本上"还不会"和"已经改对了"
        #   必须分开看，否则老师会把早就改对的人再讲一遍）
        la = last.get((k, stu, qid))
        if la and la[1] and la[0] >= la[1] - 1e-6:
            g["fixed"].add((k, stu))

    out = []
    for qid, g in by_qid.items():
        attempts = attempts_by_qid.get(qid, 0)
        # 错误人数 = 有失分**且还没改对**的学生数
        wrong_students = [p for p in g["students"] if p not in g["fixed"]]
        names = sorted(g["students"].items(), key=lambda r: -r[1])
        out.append({
            "qid": qid,
            "subject": g["subject"],
            "title": g["title"],
            # 失分点总数（不是人数）
            "errors": g["errors"],
            # 错误人数（还没改对的）
            "students": len(wrong_students),
            # 已改对的人数
            "fixed": len(g["fixed"]),
            # 作答人次（分母）
            "attempts": attempts,
            "rate": (len(wrong_students) / attempts) if attempts else 0.0,
            "klasses": sorted(g["klasses"].items(), key=lambda r: -r[1]),
            "subs": sorted(g["subs"].values(), key=lambda r: -r["errors"]),
            "names": [{"klass": k, "student": n, "errors": c,
                       "fixed": (k, n) in g["fixed"]}
                      for (k, n), c in names],
        })
    # 排序：错的人多的排前面；一样多时看错误率
    out.sort(key=lambda r: (-r["students"], -r["rate"]))
    return {"ok": True, "data": {"items": out, "detail": len(rows)}}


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


# ===========================================================================
# 课堂扣分 / 上课下课（4.1.8）
# ===========================================================================
#
# 口径（老师定）：
#   · 每组课堂表现 10 分底，**一人扣分全组连坐**（组内扣分累加，最低 0 分）
#   · 表现百分制 = max(0, 10 - 组扣分) × 10；综合 = 正确率×50% + 表现×50%
#   · 扣分记录**只属于当前这堂课**：下课导出成按班级的 JSON 后即清空，
#     换班/重新分组都不会被上一堂课的账污染。


def _classroom_dir() -> Path:
    """课堂归档的**唯一固定文件夹**：教师端安装目录下的「课堂记录」。

    4.3.1 起下课归档的两项数据（课堂扣分 / 成绩归档）都落在这里，
    老师要交给班主任 / 德育处时，进安装目录一眼就能找到，不用记
    %LOCALAPPDATA% 那串路径。安装目录不可写时才退回教师数据目录。
    """
    import sys

    cands = []
    try:
        if getattr(sys, "frozen", False):
            cands.append(Path(sys.executable).parent / "课堂记录")
        else:
            cands.append(Path(__file__).resolve().parents[2] / "课堂记录")
    except Exception:
        pass
    try:
        from src.teacher import paths as tpaths
        cands.append(tpaths.user_dir() / "课堂记录")
    except Exception:
        pass
    for d in cands:
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".w"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return d
        except Exception:
            continue
    return Path(".")


def _safe_name(text: str) -> str:
    bad = '\\/:*?"<>|'
    out = "".join("_" if c in bad else c for c in str(text or ""))
    return (out.strip() or "未命名")[:40]


def _safe_file(name: str) -> str:
    """整文件名清洗：保留扩展名，不按 40 字截断（长班级名 + 机号会超）。"""
    bad = '\\/:*?"<>|'
    return ("".join("_" if c in bad else c for c in str(name or ""))
            .strip()[:120] or "错题清单.txt")


def _period_name(label: str) -> str:
    """节次 → 文件名里的一段。填「3」和「第3节」归一成同一个名字。"""
    s = str(label or "").strip()
    if not s:
        return "未填节次"
    if re.fullmatch(r"\d+", s):
        return "第%s节" % s
    return _safe_name(s)


def _classroom_stem(info: dict, klass: str, ts: int) -> str:
    """文件名主干：``时间_班级_节次``（时间取**上课当天**）。"""
    started = int(info.get("started_at") or ts)
    day = time.strftime("%Y%m%d", time.localtime(started))
    return "%s_%s_%s" % (day, _safe_name(klass or "未选班级"),
                         _period_name(info.get("label") or ""))


def _next_classroom_seq(folder: Path, stem: str) -> int:
    """同一天 / 同班 / 同节次再下课一次时的**序号**（不覆盖上一次）。

    直接看文件夹里已有文件的最大序号：不额外维护计数器，老师手工删掉
    某个文件也不会导致编号错乱或重复覆盖。
    """
    pat = re.compile(r"^%s_(\d+)_" % re.escape(stem))
    mx = 0
    try:
        # ★ 4.3.3 错题清单是 .txt：也要算进序号，否则「课中手动导过一次」
        #   和下课自动那份会拿到同一个序号、同名文件互相覆盖。
        for ext in ("*.json", "*.txt"):
            for p in folder.glob(ext):
                m = pat.match(p.name)
                if m:
                    mx = max(mx, int(m.group(1)))
    except Exception:
        pass
    return mx + 1


# ------------------------------------------------------------------ 错题清单 4.3.3
#
# 三处共用一份快照：错题页「按人」Tab、手动导出、下课自动归档。
# 口径：课中由 classroom_scope() 锁「本班 + 上课之后」；没上课时按当前筛选，
# 并在文件头明写「按当前筛选（未上课）」，绝不假装是本堂数据。
# 只出 .txt（UTF-8 带 BOM，记事本直接开不乱码），**任何文件都不写学生姓名**：
# 全班讲义不点名，每人一份按机号命名与抬头，学生凭机号认领。

def _hotspot_labels(d, hotspot):
    """能力热点 → 原始考点标签集合。

    学情的「热点」是 kpoint_map 里的 module；错题明细记的是官方 rule_cmnt
    （label）。必须先把 module 展开成它名下所有 label，否则按热点筛选会永远 0 条。
    没被映射过的热点，自己就是 label。
    """
    h = (hotspot or "").strip()
    if not h:
        return None
    try:
        rows = d.q.execute(
            "SELECT label FROM kpoint_map WHERE enabled=1 AND module=?",
            (h,)).fetchall()
        labels = {str(r[0]).strip() for r in rows if r and str(r[0]).strip()}
    except Exception:
        labels = set()
    labels.add(h)
    return labels


def _wrong_person_map(f, labels=None, include_archive=False):
    """``{(班级,姓名): {题号: {qid,subject,title,subs:{失分点:次数}}}}``。

    只保留**还没改对**的题；失分点按人聚合，供「每人一份」写出「你错在哪」。
    """
    d = db()
    out = {}
    try:
        rows = d.wrong_items(f["demo"], f["klass"], f["day"], labels=labels,
                             include_archive=include_archive)
        last = d.last_attempt(f["demo"], f["klass"], f["day"],
                              include_archive=include_archive)
    except Exception:
        return out
    for (ts, k, stu, qid, subj, title, sub, sub_text, label,
         sc, tt, sec) in rows:
        qs = out.setdefault((k or "", stu or ""), {})
        q = qs.setdefault(qid, {
            "qid": qid, "subject": subj or "", "title": title or "",
            "subs": {},
        })
        lab = str(label or sub_text or sub or "").strip()
        if lab:
            q["subs"][lab] = q["subs"].get(lab, 0) + 1
    for key, qs in out.items():
        for qid in list(qs):
            la = last.get((key[0], key[1], qid))
            if la and la[1] and la[0] >= la[1] - 1e-6:
                qs.pop(qid, None)      # 已经重做满分，不用再发给他复习
    return out


def _wrong_snapshot(f=None, hotspot=None):
    """一次算齐全班讲义 / 按人视图 / 未达标名单所需的数据。"""
    d = db()
    f = f or _filter(None, None, False)
    labels = _hotspot_labels(d, hotspot)
    sk, since = d.classroom_scope()
    try:
        items = wrong(klass=f["klass"], day=f["day"],
                      demo=f["demo"], hotspot=hotspot)["data"]["items"]
    except Exception:
        items = []
    pmap = _wrong_person_map(f, labels=labels,
                             include_archive=bool(hotspot))
    try:
        people = d.roster(sk, since, f["klass"], f["day"])
    except Exception:
        people = []
    g = d.goal_state()
    unsigned = d.unsigned_seats(sk, since) if since else []
    # 每人挂上他自己的错题（含失分点），并按未达标状况排序：零作答 > 未达标 > 达标
    by_qid = {it["qid"]: it for it in items}
    for p in people:
        qs = pmap.get((p["klass"], p["student"]), {})
        detail = []
        for qid, q in qs.items():
            it = by_qid.get(qid) or {}
            detail.append({
                "qid": qid, "subject": q["subject"], "title": q["title"],
                "rate": float(it.get("rate") or 0),
                "subs": sorted(q["subs"].items(), key=lambda r: -r[1])[:4],
            })
        detail.sort(key=lambda r: -r["rate"])
        p["wrongs"] = detail
        p["wrongCount"] = len(detail)
        p["lost"] = sum(len(d["subs"]) for d in detail)
    people.sort(key=lambda p: (
        0 if p["level"] == "zero" else 1 if p["level"] == "below" else 2,
        p["seat"] if p["seat"] is not None else 999))
    return {
        "items": items,
        "people": people,
        "scope": {
            "inClass": bool(since),
            "klass": sk or f["klass"] or "",
            "goal": g["goal"], "auto": g["auto"],
            "assignCount": g["assignCount"],
            "unsigned": unsigned,
            "below": d.below_goal_list(people) if since else [],
        },
    }


def _txt_class_handout(snap, klass, label, start_txt, scope_txt):
    """① 全班讲义：按题、不点名，可直接整份发班级群。"""
    items = snap["items"]
    L = [
        "%s · %s · %s错题清单" % (klass or "全部班级", label or "本节课", "本堂"),
        "上课时间：%s" % start_txt,
        "范围：%s　　共 %d 道题有失分" % (scope_txt, len(items)),
        "（按错的人数从多到少排，供课后复习）",
        "",
        "─" * 32,
    ]
    for i, it in enumerate(items, 1):
        L.append("%d. 题 %s　%s · %s" % (
            i, it["qid"], it["subject"] or "综合", it["title"] or "（无题面标题）"))
        L.append("   错误率 %d%%　%d 人错 / %d 人次" % (
            round(float(it["rate"]) * 100), it["students"], it["attempts"]))
        subs = it.get("subs") or []
        if subs:
            L.append("   高频失分点：" + "、".join(
                "%s（%d）" % (str(s.get("label") or s.get("text") or s.get("sub")),
                             int(s.get("errors") or 0)) for s in subs[:4]))
        L.append("   → 回学生端重做本题，做到满分再继续")
        L.append("")
    L.append("─" * 32)
    L.append("本清单不含姓名，可整份发班级群。")
    return "\r\n".join(L) + "\r\n"


def _txt_person(p, snap, klass, label, start_txt):
    """② 每人一份：按机号，只列他自己还没改对的题与失分点。"""
    seat = ("%02d" % p["seat"]) if p["seat"] else "未知"
    goal = p["goal"] or 0
    L = [
        "机号 %s · 本堂课后复习清单" % seat,
        "%s · %s　%s" % (klass or "全部班级", label or "本节课", start_txt),
        "你本堂有 %d 道题需要重做%s" % (
            p["wrongCount"], "（本堂共 %d 题）" % goal if goal else ""),
        "",
        "─" * 32,
    ]
    if not p["wrongs"]:
        # 一题没做 / 做得太少的学生也要拿到一张纸：上面没有错题可列，
        # 但「本堂做了几题、差多少」正是他课后最该知道的一句话。
        L.append("本堂没有留下错题记录。")
        L.append("")
    for i, q in enumerate(p["wrongs"], 1):
        L.append("%d. 题 %s　%s · %s" % (
            i, q["qid"], q["subject"] or "综合", q["title"] or "（无题面标题）"))
        if q["subs"]:
            L.append("   你错在：" + "、".join(s[0] for s in q["subs"]))
        L.append("   全班 %d%% 的同学也错在这道题" % round(q["rate"] * 100))
        L.append("")
    L.append("─" * 32)
    if goal:
        L.append("本堂作答 %d / %d 题，%s。" % (
            p["answered"], goal,
            "未达到本堂要求，请先把上面各题重做到满分"
            if p["level"] in ("zero", "below") else "已达到本堂要求"))
    L.append("文件不带姓名，按机号认领。")
    return "\r\n".join(L) + "\r\n"


def _write_wrong_txt(snap, mode="class", folder=None, stamp=None,
                     klass="", label="", start_txt="", scope_txt=""):
    """把快照写成 TXT。返回 (文件路径列表, 讲义份数, 每人份数)。

    ``mode``: class 全班讲义 / each 每人一份 / both 两份都要。
    **本堂一道错题都没有时全班讲义不写空文件**（每人一份更不会写）。
    """
    folder = Path(str(folder or _classroom_dir()))
    stamp = str(stamp or "错题清单")
    files = []
    n_class = n_each = 0
    items = snap["items"]
    if mode in ("class", "both") and items:
        f = folder / _safe_file("%s_错题清单.txt" % stamp)
        f.write_text(_txt_class_handout(snap, klass, label, start_txt, scope_txt),
                     encoding="utf-8-sig")
        files.append(str(f))
        n_class = 1
    if mode in ("each", "both"):
        for p in snap["people"]:
            # 达标且没错题的人不给空清单；**未达标但没错题的人一定要给** ——
            # 一题不做 / 做得太少正是这次要解决的问题，纸上要写明差多少。
            if not p["wrongs"] and p["level"] == "ok":
                continue
            seat = ("%02d" % p["seat"]) if p["seat"] else "未知"
            f = folder / _safe_file("%s_错题清单_机号%s.txt" % (stamp, seat))
            f.write_text(_txt_person(p, snap, klass, label, start_txt),
                         encoding="utf-8-sig")
            files.append(str(f))
            n_each += 1
    return files, n_class, n_each


@router.get("/wrong/by_student", response_model=None)
def wrong_by_student(klass: str | None = None, day: str | None = None,
                     demo: bool = False, hotspot: str | None = None) -> dict:
    """按人视图：在座名单 + 每人错题 + 本堂作答 / 达标线 / 未签到机位。

    分母来自 ``seen``（不评分也在），分子来自 ``reports``（只认自主评分）；
    零作答的人会排在最上面，不会被「没有错题」悄悄过滤掉。
    """
    try:
        snap = _wrong_snapshot(_filter(klass, day, demo), hotspot=hotspot)
    except Exception as e:                                   # noqa: BLE001
        return _fail("WRONG_BY_STUDENT", "读不到按人错题：%s" % e)
    return {"ok": True, "data": {
        "items": snap["items"], "people": snap["people"],
        "scope": snap["scope"],
    }}


@router.post("/wrong/export", response_model=None)
def wrong_export(body: dict) -> dict:
    """手动导出本堂错题（纯 TXT）。body: ``{mode: class|each|both}``。"""
    mode = str(body.get("mode") or "class").strip()
    if mode not in ("class", "each", "both"):
        return _fail("BAD_MODE", "mode 只能是 class / each / both。")
    hotspot = str(body.get("hotspot") or "").strip()
    d = db()
    info = d.session()
    sk, since = d.classroom_scope()
    ts = int(time.time())
    folder = _classroom_dir()
    if since:
        stem = _classroom_stem(info, sk or "未选班级", ts)
        session_klass = sk or ""
        label = info.get("label") or ""
        start_txt = time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(int(info.get("started_at") or ts)))
        scope_txt = "本班本堂课"
    else:
        stem = "%s_%s_按当前筛选" % (
            time.strftime("%Y%m%d", time.localtime(ts)),
            _safe_name(sk or "全部班级"))
        session_klass = sk or ""
        label = ""
        start_txt = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
        scope_txt = "按当前筛选（未上课）"
    seq = _next_classroom_seq(folder, stem)
    stamp = "%s_%02d" % (stem, seq)
    try:
        if hotspot:
            # 从学情页带热点来导出时，导出的内容必须和页面看到的筛选一致，
            # 不能悄悄退回「全班全部错题」。
            f = _filter(body.get("klass"), body.get("day"), bool(body.get("demo")))
            snap = _wrong_snapshot(f, hotspot=hotspot)
        else:
            snap = _wrong_snapshot(_filter(None, None, False))
        files, nc, ne = _write_wrong_txt(
            snap, mode, folder=folder, stamp=stamp,
            klass=session_klass, label=label,
            start_txt=start_txt, scope_txt=scope_txt)
    except Exception as e:                                   # noqa: BLE001
        return _fail("EXPORT_FAIL", "写错题清单失败：%s" % e)
    if not files:
        return {"ok": True, "data": {
            "files": [], "folder": str(folder), "stamp": stamp, "count": 0,
            "message": "本堂还没有错题，没有生成文件。",
        }}
    return {"ok": True, "data": {
        "files": files, "folder": str(folder), "stamp": stamp,
        "count": len(files), "classFiles": nc, "personFiles": ne,
        "message": "已导出 %d 份错题清单（%s）到「课堂记录」：%s" % (
            len(files), scope_txt, stamp),
    }}


@router.post("/goal", response_model=None)
def set_goal(body: dict) -> dict:
    """改本堂达标线；``{goal: "auto"}`` 回到「自动跟随下发题数」。"""
    st = db().set_goal(body.get("goal"))
    # ★ 交互层优化：达标线变了立刻推给两端（带增量，前端零延迟）
    try:
        kevents.emit({"type": "goal", "goal": int(st.get("goal") or 0)})
    except Exception:
        pass
    return {"ok": True, "data": st}


@router.post("/deduct", response_model=None)
def deduct(body: dict) -> dict:
    """记一条课堂扣分（一人扣分，全组连坐）。

    body: {klass, student, seat, reason, delta, group}
    """
    klass = str(body.get("klass") or "").strip()
    student = str(body.get("student") or "").strip()
    if not student:
        return _fail("EMPTY", "缺少学生姓名。")
    try:
        delta = int(body.get("delta") or 1)
    except Exception:
        delta = 1
    delta = max(1, min(10, delta))
    reason = str(body.get("reason") or "").strip() or "课堂违纪"
    d = db()
    rec = d.add_deduction(klass, student, body.get("seat") or "",
                          reason, delta, body.get("group") or "")
    panel = d.group_panel(klass, student)
    return {"ok": True, "data": {"rec": rec, "group": panel.get("group")}}


@router.get("/deductions", response_model=None)
def list_deductions(klass: str | None = None) -> dict:
    """当堂扣分记录（按下课前的活动记录，导出后即空）。"""
    d = db()
    items = d.deductions(klass=klass or None)
    items.sort(key=lambda r: -int(r.get("ts") or 0))
    return {"ok": True, "data": {"items": items, "count": len(items),
                                 "session": d.session()}}


@router.post("/session", response_model=None)
def session_action(body: dict) -> dict:
    """上课 / 下课。

    · 上课：开一堂新课，课堂表现分回到每组 10 分。
    · 下课：**三份归档** —— ① 课堂扣分 JSON ② 成绩归档 JSON（含未达标名单）
      ③ 错题清单 TXT，最后清空活动记录。
    """
    action = str(body.get("action") or "").strip()
    label = str(body.get("label") or "").strip()
    klass = str(body.get("klass") or "").strip()
    seats = str(body.get("seats") or "").strip()[:60]
    d = db()

    if action == "start":
        # ★ 5.0.5：上课**必须填班级**，而且只能填数字。
        #   原因：学生端登记时要把"我填的班级"和"这堂课上的班级"对账，
        #   老师不填或填「八年级(1)班」，学生就永远对不上（学生端只能敲数字）。
        from src import validate
        if not klass:
            return JSONResponse(status_code=400, content={
                "ok": False,
                "error": {"code": "NO_KLASS",
                          "message": "上课前必须先填班级 —— 就是学生端要填的那个数字，"
                                     "例如 3。学生填错班级将无法登记。"}})
        ok_k, k_msg = validate.check_class(klass)   # 返回 (ok, 规范值 或 提示语)
        if not ok_k:
            return JSONResponse(status_code=400, content={
                "ok": False,
                "error": {"code": "CLASS_INVALID",
                          "message": "%s。教师端和名单里都填这个数字，"
                                     "否则学生端对不上班级。" % (k_msg or "班级不合规")}})
        klass = k_msg

        # ★ 2026-11-12 加固：同一堂课重复点「开始上课」不再重置 started_at。
        #   重置会把 ts>=since 的门槛推后，前半堂成绩在课中被整批过滤，而
        #   poll/seen 照常刷新 —— 正是「两端都在线、成绩却不见了」的现场。
        #   要换班 / 真正重开，先下课，或显式传 force=true。
        prev = d.session() or {}
        started = int(prev.get("started_at") or 0)
        force = bool(body.get("force"))
        if started and (time.time() - started) < 6 * 3600 and not force:
            return {"ok": True, "data": {
                "on": True, "session": prev, "already": True,
                "message": "本堂课已开始，未重置上课时间（成绩不会丢）；要换班请先下课",
            }}
        info = d.session_start(klass, label, seats)
        # ★ 4.2.3 开新课堂时把上一堂残留的课堂态清干净：
        #   下发 / 小组竞赛 / 手动分组都不该带进新的一堂课。
        d.assign_clear()
        d.set_group_race(False)
        d.set_group_mode(False)
        msg = "已开始上课"
        if info.get("klass"):
            # 班级名可能自带「班」字（初二3班），别再补一个变成「初二3班 班」。
            k = str(info["klass"])
            msg += "（%s）" % (k if k.endswith(("班", "年级")) else k + " 班")
            msg += "：这一堂只处理本班，下发也只发给本班学生"
        else:
            msg += "：每组课堂表现 10 分，扣分实时计入小组排名"
        return {"ok": True, "data": {
            "on": True, "session": info, "message": msg,
        }}

    if action != "end":
        return _fail("BAD_ACTION", "action 只能是 start 或 end。")

    # ★ 4.3.3 先取本堂错题 / 未达标快照：**必须赶在 session_end() 和
    #   archive_all() 之前** —— 前者清掉 session 标记（classroom_scope 就
    #   不再是本堂了），后者 DELETE reports/seen（数据直接没了）。
    try:
        snap = _wrong_snapshot(_filter(None, None, False))
        below = d.below_goal_list(snap["people"])
        unsigned = list(snap["scope"].get("unsigned") or [])
        goal = int(snap["scope"].get("goal") or 0)
    except Exception:
        snap = {"items": [], "people": [], "scope": {}}
        below, unsigned, goal = [], [], 0

    info, arr = d.session_end()

    # ★ 5.2.1：下课是内容补丁的切换点 —— 待生效的新题库/评分规则在这里正式生效。
    #   放在 session_end() 之后：本节所有判分都已经用旧版本算完，不会串版本。
    switched = ""
    try:
        from .. import content_service as _cs
        r = _cs.apply_pending()
        if r.get("applied"):
            switched = str(r.get("version") or "")
    except Exception:  # noqa: BLE001
        switched = ""
    ts = int(time.time())
    started = int(info.get("started_at") or ts)
    session_klass = str(info.get("klass") or "").strip() or "未选班级"

    # ★ 4.3.1 两项归档数据统一落到安装目录下的固定文件夹「课堂记录」，
    #   共用一套 ``时间_班级_节次_序号`` 命名，成对好认、不会互相覆盖。
    folder = _classroom_dir()
    stem = _classroom_stem(info, session_klass, ts)
    seq = _next_classroom_seq(folder, stem)
    stamp = "%s_%02d" % (stem, seq)
    start_txt = time.strftime("%Y-%m-%d %H:%M", time.localtime(started))
    end_txt = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))

    # 下课可能发生在「还在下发」的时候：先把本轮已完成名单补齐，
    # 否则最后一轮的积分会漏记（清 assign 后就再也算不出来了）。
    try:
        a = d.assign_get()
        if a:
            d.mark_round_completions(a["ts"], a["ids"], a["ts"],
                                     a.get("klass") or None,
                                     a.get("base_id") or 0)
    except Exception:
        pass

    # ① 课堂扣分（一个班一份，方便直接发给班主任）
    files = []
    if arr:
        by_class: dict[str, list] = {}
        for r in arr:
            by_class.setdefault(
                str(r.get("klass") or session_klass), []).append(r)
        for klass, rows in by_class.items():
            rows.sort(key=lambda r: int(r.get("ts") or 0))
            payload = {
                "班级": klass,
                "节次": info.get("label") or "",
                "序号": seq,
                "上课时间": start_txt,
                "下课时间": end_txt,
                "扣分合计": sum(int(r.get("delta") or 0) for r in rows),
                "记录条数": len(rows),
                "记录": [
                    {
                        "时间": time.strftime("%H:%M", time.localtime(int(r.get("ts") or ts))),
                        "机号": r.get("seat") or "",
                        "姓名": r.get("student") or "",
                        "原因": r.get("reason") or "",
                        "扣分": int(r.get("delta") or 0),
                        "分组": r.get("group") or "",
                    }
                    for r in rows
                ],
            }
            fname = ("%s_课堂扣分.json" % stamp) if len(by_class) == 1 else (
                "%s_%s_课堂扣分.json" % (stamp, _safe_name(klass)))
            f = folder / fname
            try:
                f.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
                files.append(str(f))
            except Exception as e:                     # noqa: BLE001
                files.append("%s（写入失败：%s）" % (f, e))

    # ② 成绩归档（原「一键归档」的内容）+ 本堂摘要（积分 / 扣分条数）
    archived = None
    try:
        extra = {
            "班级": session_klass,
            "节次": info.get("label") or "",
            "序号": seq,
            "上课时间": start_txt,
            "下课时间": end_txt,
            "课堂摘要": {
                "本堂积分": d.points_summary(started),
                "扣分记录条数": len(arr),
                # ★ 4.3.3 未达标名单（带姓名机号，只在教师机本地，
                #   不进发学生的错题清单）：课后凭它找人补做。
                "本堂达标线": goal,
                "未达标名单": below,
                "未签到机位": ["%02d 号机" % n for n in unsigned],
            },
        }
        _n_reports, _n_seen, _n_calls, saved = d.archive_all(
            label, folder=folder, filename="%s_成绩归档.json" % stamp,
            extra=extra)
        archived = str(saved) if saved else None
        if archived:
            files.append(archived)
    except Exception:
        archived = None

    # ③ 错题清单 TXT（4.3.3 第三份）：只出全班讲义、不带姓名；
    #    本堂一道错题都没有就跳过，不产生空文件；不自动出 26 份按人文件。
    try:
        wf, _nc, _ne = _write_wrong_txt(
            snap, "class", folder=folder, stamp=stamp,
            klass=session_klass, label=info.get("label") or "",
            start_txt=start_txt, scope_txt="本班本堂课")
        files.extend(wf)
    except Exception:
        pass

    # ★ 课堂整周期收尾：下发 / 小组竞赛 / 手动分组 / 扣分 / 积分全部清掉，
    #   教师端回到"等下一次上课选班"的初始状态。
    d.assign_clear()
    d.set_group_race(False)
    d.set_group_mode(False)    # 分组模式随小组竞赛一起复位
    d.set_flag("students_layout", "{}")
    d.set_goal(None)            # 达标线回到自动，下一堂课重新跟随下发题数
    d.clear_deductions()
    d.clear_points()

    msg = ("已下课：%d 条扣分记录、成绩归档与错题清单已存入「课堂记录」（%s）"
           % (len(arr), stamp))
    if not snap["items"]:
        msg += "（本堂无错题，未生成错题清单）"
    msg += "。下发、小组竞赛、分组、积分已重置，可开始下一堂课。"
    if switched:
        msg += "题库已切换到待生效版本（%s）。" % switched
    return {"ok": True, "data": {"on": False, "count": len(arr),
                                 "files": files, "archive": archived,
                                 "folder": str(folder), "stamp": stamp,
                                 "content_switched": switched,
                                 "message": msg}}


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


# ---------------- 学生页布局（槽位顺序 / 分组，跨重启保留） ----------------
_LAYOUT_FLAG = "students_layout"
_LAYOUT_MAX = 400          # 顺序最多记 400 个键（一个班远小于这个数）
_LAYOUT_GROUPS_MAX = 200   # 组数上限（防前端异常把库撑爆）


def _clean_layout(raw) -> dict | None:
    """把前端交上来的布局洗成稳定形状，脏东西一律丢掉。

    ★ 只做**形状**校验，不重算业务口径：顺序和分组是老师的手工意志，
      内核不该替他改（重排会让"我刚拖好的一格又跳回去"）。
    """
    if not isinstance(raw, dict):
        return None
    order = [k[:120] for k in (raw.get("order") or []) if isinstance(k, str)][:_LAYOUT_MAX]
    groups = []
    for g in (raw.get("groups") or [])[:_LAYOUT_GROUPS_MAX]:
        if not isinstance(g, dict):
            continue
        members = [k[:120] for k in (g.get("members") or []) if isinstance(k, str)][:200]
        groups.append({
            "id": str(g.get("id") or ""),
            "members": members,
            "manual": bool(g.get("manual")),
        })
    try:
        group_size = int(raw.get("groupSize") or 6)
    except Exception:                            # noqa: BLE001
        group_size = 6
    group_size = max(1, min(50, group_size))
    return {
        "view": raw.get("view") if raw.get("view") in ("grid", "table", "group") else "grid",
        "order": order,
        "groupSize": group_size,
        "assignMode": "sequential" if raw.get("assignMode") == "sequential" else "snake",
        "groups": groups,
    }


@router.get("/layout", response_model=None)
def layout_get() -> dict:
    """学生页布局：卡片拖拽后的槽位顺序、分组参数、手动分好的组。

    存在 flags 表里（name=``students_layout``，与「禁止请教」同一张表），
    所以**跨重启、跨进程**都在 —— 老师按座位摆好的卡片、分好的组，
    第二天开机还认得；换一台教师机则是新的布局（本地存档，不上云）。
    """
    raw = ""
    try:
        raw = db().get_flag(_LAYOUT_FLAG)
    except Exception:                            # noqa: BLE001
        raw = ""
    data = None
    if raw:
        try:
            data = _clean_layout(json.loads(raw))
        except Exception:                        # noqa: BLE001
            data = None
    return {"ok": True, "data": {"layout": data}}


@router.post("/layout", response_model=None)
def layout_set(body: dict) -> dict:
    """保存学生页布局。``layout`` 传空 = 清除（回到全自动排序/分组）。"""
    if not isinstance(body, dict):
        body = {}
    # ★ 只有**根本没写 layout 这个键**时才当成"平铺写法"（直接传 order/groups）。
    #   不能写成 `layout is None`：显式清除传的正是 {"layout": null}，
    #   那样会被平铺兜底当成一份空布局，结果"点了清除却清不掉"。
    layout = body.get("layout") if "layout" in body else body
    if not layout:
        try:
            db().set_flag(_LAYOUT_FLAG, "")
        except Exception:                    # noqa: BLE001
            pass
        return {"ok": True, "data": {"layout": None}}

    clean = _clean_layout(layout)
    if clean is None:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "LAYOUT_INVALID",
                                   "message": "布局格式不对：需要 order / groups 这些字段。"}})
    try:
        db().set_flag(_LAYOUT_FLAG, json.dumps(clean, ensure_ascii=False))
    except Exception as e:                   # noqa: BLE001
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "LAYOUT_SAVE_FAILED",
                                   "message": "保存布局失败：%s" % e}})
    return {"ok": True, "data": {"layout": clean}}


@router.get("/settings", response_model=None)
def settings() -> dict:
    """教师端设置页要显示的内容（功能 / 网络 / 使用方法 / 致谢 / 免责）。

    文案真源是 ``src/teacher/version.py``（与 3.x 同一份），这里只补网络信息
    与归档目录。★ 2026-11 用户要求下线演示浮窗，原「键鼠浮窗」的默认值
    与保存接口一起删掉了。
    """
    # ★ 用**教师端**的文案（src/teacher/version.py），不是学生端的：
    #   学生端 version_info() 的 app 叫"信考讲练学生端"、使用方法里还写着
    #   学生端版本号 —— 摆到教师端界面上会让老师以为装错了软件。
    from src.teacher import version as tversion
    info = tversion.teacher_info()
    try:
        from src.teacher import paths as tpaths
        st = tpaths.load_settings()
    except Exception:
        st = {}
    try:
        archive_dir = str(tpaths.archive_dir())
    except Exception:
        archive_dir = ""
    return {"ok": True, "data": {
        "app": info["app"],
        "version": info["version"],
        # 配套的学生端版本号（老师据此确认全班都是同一版）
        "student": info.get("student") or "",
        "features": info["features"],
        "usage": info["usage"],
        "thanks": info["thanks"],
        "disclaimer": info["disclaimer"],
        "contact": info["contact"],
        "office": info["office"],
        "net": server_state(),
        "archiveDir": archive_dir,
    }}


# ===========================================================================
# 分组页：组信息下发 / 评价（4.1.7）
# ===========================================================================
#
# 为什么挂在 calls 表上而不是新开一条推送通道：
#   学生端已经有一个 2~3 秒轮询 + WS 触发的「老师的消息」窗（CallWindow），
#   组信息、评语本质上都是"老师给这个学生的一条消息"。复用这条通道，
#   学生端不用加接口、不用改轮询，只需要在 KIND_META 里补两个 kind 的样式。

REVIEW_FLAG = "reviews"


def _reviews() -> list:
    """读全部评价（flags 里存 JSON 数组，量级是"每班几十条"，够用）。"""
    raw = db().get_flag(REVIEW_FLAG) or "[]"
    try:
        arr = json.loads(raw)
        return arr if isinstance(arr, list) else []
    except Exception:
        return []


def _write_reviews(arr: list) -> None:
    db().set_flag(REVIEW_FLAG, json.dumps(arr, ensure_ascii=False))


@router.post("/group/push", response_model=None)
def group_push(body: dict) -> dict:
    """把「本组信息」发到组内每个学生的学生端。

    body: {name, count, rate, worst:{student, seat, wrong}, members:[{klass, student}]}

    文案口径（一句话说完老师想让学生知道的）：
        第 3 组 · 6 人 · 本组整体正确率 88% · 错题最多：12 号 张小明（3 题）
    """
    name = str(body.get("name") or "本组").strip()
    count = int(body.get("count") or 0)
    rate = body.get("rate")
    worst = body.get("worst") or {}
    members = body.get("members") or []
    if not members:
        return _fail("EMPTY", "这一组没有学生，发不出去。")

    parts = [name]
    if count:
        parts.append("%d 人" % count)
    if isinstance(rate, (int, float)):
        parts.append("本组整体正确率 %d%%" % round(float(rate) * 100))
    else:
        parts.append("本组暂无已交卷记录")
    if worst.get("student"):
        seat = str(worst.get("seat") or "").strip()
        who = ("%s 号 %s" % (seat, worst["student"])) if seat else str(worst["student"])
        parts.append("错题最多：%s（%d 题）" % (who, int(worst.get("wrong") or 0)))
    text = " · ".join(parts)

    d = db()
    sent = 0
    for m in members:
        k = str(m.get("klass") or "").strip()
        n = str(m.get("student") or "").strip()
        if not n:
            continue
        d.add_call(k, n, "", "group", text, "", "teacher", "pending")
        sent += 1
    return {"ok": True, "data": {"sent": sent, "text": text}}


# ===========================================================================
# 奖励礼包（5.2.x）：教师端发一份「先到先拆」的礼包，学生端拆开才显示内容
# ===========================================================================
#
# 仍然挂在 calls 表上：学生端已有 2.5 秒出站轮询 + 置顶消息窗 + 断网补发
# 回执，奖励只是新的一种 kind。text 里放 JSON（kind/title/content/scope），
# qid 放批次号 —— 同一个班、同一组、全班可以聚成一条发送记录。
# 学生「拆开礼包」时回执 done=true，教师端据此统计「已拆开」。

_REWARD_KINDS = ("url", "text")
_REWARD_SCOPES = ("students", "groups", "class")
_REWARD_MAX_TITLE = 120
_REWARD_MAX_CONTENT = 2000


def _reward_candidates(klass: str | None) -> dict:
    """当前可选学生（键 = klass\\0student → 姓名/班级/机号）。

    ★ 与 /api/teacher/students 同一套筛选：课中强制本班 + 本堂开始之后，
      所以老师不会把礼包发给上一堂课的人。
    """
    f = _filter(klass, None)
    rows = db().students(None, f["demo"], f["klass"], f["day"])
    out = {}
    for r in rows:
        k, stu, host = r[0] or "", r[1] or "", r[2] or ""
        if not stu:
            continue
        out["%s\u0000%s" % (k, stu)] = {
            "klass": k, "student": stu, "host": host,
        }
    return out


def _reward_batch_id() -> str:
    return "R%s%05d" % (time.strftime("%Y%m%d%H%M%S", time.localtime()),
                        int(time.time() * 1000) % 100000)


@router.post("/reward/send", response_model=None)
def reward_send(body: dict) -> dict:
    """给部分学生 / 部分小组 / 全班发一份奖励礼包。

    body:
        scope       students | groups | class
        scopeLabel  发送记录里的范围文案（如「第 2 组 · 7 人」）
        targets     [{klass, student}] —— 前端按已保存的分组结果算好；
                    scope=class 时可以留空，后端按当前筛选取全班
        kind        url | text
        title       礼包标题（可空，默认「老师送来的奖励」）
        content     网址或文字

    ★ 后端只认**当前名单里的人**：前端算错、旧页面缓存了转学生、有人手改
      请求包，都不会把礼包投到不存在的学生名下。
    """
    if not isinstance(body, dict):
        body = {}
    scope = str(body.get("scope") or "students").strip()
    kind = str(body.get("kind") or "").strip()
    title = str(body.get("title") or "").strip()[:_REWARD_MAX_TITLE]
    content = str(body.get("content") or "").strip()[:_REWARD_MAX_CONTENT]
    scope_label = str(body.get("scopeLabel") or "").strip()[:120]
    if scope not in _REWARD_SCOPES:
        return _fail("BAD_SCOPE", "不认识的接收范围：%s" % scope)
    if kind not in _REWARD_KINDS:
        return _fail("BAD_KIND", "奖励只能是网址或文字。")
    if not content:
        return _fail("NO_CONTENT", "奖励内容不能为空。")
    if kind == "url":
        low = content.lower()
        if not (low.startswith("http://") or low.startswith("https://")):
            return _fail("BAD_URL", "网址要以 http:// 或 https:// 开头。")
    title = title or "老师送来的奖励"

    candidates = _reward_candidates(str(body.get("klass") or "").strip() or None)
    wanted = []
    if scope == "class":
        wanted = list(candidates.keys())
    else:
        raw = body.get("targets") or []
        if not isinstance(raw, list):
            return _fail("BAD_TARGETS", "接收对象格式不对。")
        for t in raw:
            if not isinstance(t, dict):
                continue
            k = str(t.get("klass") or "").strip()
            n = str(t.get("student") or "").strip()
            key = "%s\u0000%s" % (k, n)
            if key in candidates and key not in wanted:
                wanted.append(key)
        if not wanted:
            return _fail("NO_TARGET", "没找到要接收礼包的学生，请重新选人。")

    batch = _reward_batch_id()
    payload = json.dumps({
        "kind": kind, "title": title, "content": content,
        "scope": scope, "scopeLabel": scope_label or {
            "students": "部分学生", "groups": "部分小组", "class": "全班",
        }[scope],
    }, ensure_ascii=False, separators=(",", ":"))
    d = db()
    for key in wanted:
        who = candidates[key]
        d.add_call(who["klass"], who["student"], who["host"],
                   "reward", payload, batch, "teacher", "pending")
    try:
        kevents.emit({"type": "reward", "batch": batch,
                      "count": len(wanted), "kind": kind})
    except Exception:
        pass
    return {"ok": True, "data": {
        "batch": batch, "sent": len(wanted), "title": title,
        "message": "已写入 %d 份礼包，学生端拆开后显示内容。" % len(wanted),
    }}


@router.get("/rewards", response_model=None)
def reward_history(limit: int = 20) -> dict:
    """按批次看发送记录：目标数 / 已送达 / 已拆开（来自学生回执）。"""
    try:
        n = max(1, min(100, int(limit)))
    except (TypeError, ValueError):
        n = 20
    rows = db().q.execute(
        "SELECT qid, MIN(text), MAX(ts), COUNT(*),"
        " SUM(CASE WHEN COALESCE(state,'')<>'pending' THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN state='done' THEN 1 ELSE 0 END)"
        " FROM calls WHERE kind='reward' AND COALESCE(qid,'')<>''"
        " GROUP BY qid ORDER BY MAX(ts) DESC LIMIT ?", (n,)).fetchall()
    items = []
    for qid, text, ts, total, delivered, opened in rows:
        try:
            p = json.loads(text or "{}")
        except Exception:                            # noqa: BLE001
            p = {}
        items.append({
            "batch": qid or "",
            "kind": p.get("kind") or "text",
            "title": p.get("title") or "老师送来的奖励",
            "content": p.get("content") or "",
            "scope": p.get("scope") or "",
            "scopeLabel": p.get("scopeLabel") or "",
            "ts": int(ts or 0),
            "targets": int(total or 0),
            "delivered": int(delivered or 0),
            "opened": int(opened or 0),
        })
    return {"ok": True, "data": {"items": items}}


@router.post("/review", response_model=None)
def save_review(body: dict) -> dict:
    """老师给学生写一条评价（等级 + 一句话），可同时下发到他的学生端。

    body: {klass, student, level, text, push}
      level：A / B / C / D（A 最好）；也可以传 1~5 的星级，前端自己定，这里只存字符串
    """
    klass = str(body.get("klass") or "").strip()
    student = str(body.get("student") or "").strip()
    level = str(body.get("level") or "").strip().upper()[:4]
    text = str(body.get("text") or "").strip()[:200]
    push = bool(body.get("push", True))
    if not student:
        return _fail("EMPTY", "缺少学生姓名。")
    if not level and not text:
        return _fail("EMPTY", "至少要选一个等级或写一句话。")

    ts = int(time.time())
    arr = _reviews()
    # 同一学生只保留最新一条（老师改评价就是覆盖，不留历史包袱）
    arr = [r for r in arr if not (r.get("klass") == klass and r.get("student") == student)]
    rec = {"klass": klass, "student": student, "level": level,
           "text": text, "ts": ts}
    arr.append(rec)
    _write_reviews(arr)

    sent = 0
    if push:
        line = "　".join(x for x in (level and ("评价 %s" % level),
                                    text) if x)
        db().add_call(klass, student, "", "review", line, "", "teacher", "pending")
        sent = 1
    return {"ok": True, "data": {"review": rec, "sent": sent}}


@router.get("/reviews", response_model=None)
def list_reviews(klass: str | None = None) -> dict:
    """读评价（分组页回显用）。"""
    k = (klass or "").strip()
    items = [r for r in _reviews() if not k or r.get("klass") == k]
    items.sort(key=lambda r: -int(r.get("ts") or 0))
    return {"ok": True, "data": {"items": items, "count": len(items)}}


# ===========================================================================
# 学情追踪诊断（4.3.4）
#   长期追踪语义：按 klass 全历史聚合，故意绕过课中 classroom_scope 本堂锁定。
#   数据源只读 reports；只在 kpoint_map / identity_map 两张新增表里写。
# ===========================================================================
def _diag_db():
    return db()


# ---------------------------------------------------------------- 学生名单（5.0.5）
# 名单 = 「这个班应该有谁」的事实表，学生端登记时对账用。
# 与身份核验（identity_map，事后合并自填名）分工不同：名单管"准入"，核验管"归并"。
# 名单只存本机，不上传；学生端只能在登记时逐条问"我在名单里吗"，拿不到全班名单。

@router.get("/roster", response_model=None)
def roster_list(klass: str = "") -> dict:
    """名单明细 + 每人是否已经登记过（seen/reports 里出现过）。"""
    d = db()
    k = (klass or "").strip()
    rows = d.roster_rows(k or None)
    # 已登记的人（本堂课活动表口径；下课归档后仍可从 lesson_reports 找）
    try:
        reg = {r[0] for r in d.q.execute(
            "SELECT DISTINCT student FROM seen WHERE COALESCE(klass,'')=? "
            "UNION SELECT DISTINCT student FROM reports WHERE COALESCE(klass,'')=?",
            (k, k)).fetchall()} if k else set()
    except Exception:
        reg = set()
    for r in rows:
        r["registered"] = r["student"] in reg
    return {"ok": True, "data": {"klass": k, "rows": rows,
                                  "strict": d.roster_strict(),
                                  "ver": d.roster_ver(),
                                  "counts": d.roster_counts(k or None)}}


@router.post("/roster/strict", response_model=None)
def roster_strict(body: dict) -> dict:
    """严格校验开关：开 = 不在名单就不让登记；关 = 只标记不拦。"""
    d = db()
    on = bool(body.get("on", True))
    d.roster_set_strict(on)
    return {"ok": True, "data": {"strict": d.roster_strict()}}


@router.post("/roster/add", response_model=None)
def roster_add(body: dict) -> dict:
    from src import validate
    d = db()
    ok, k, n, tip = validate.check_identity(body.get("klass"), body.get("student"))
    if not ok:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "INVALID", "message": tip}})
    r = d.roster_add(k, n, body.get("seat") or "", "manual")
    d.remember_klass(k)
    return {"ok": True, "data": {"result": r, "klass": k, "student": n}}


@router.post("/roster/update", response_model=None)
def roster_update(body: dict) -> dict:
    from src import validate
    d = db()
    try:
        rid = int(body.get("id") or 0)
    except Exception:
        rid = 0
    if not rid:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT", "message": "缺少 id"}})
    ok, k, n, tip = validate.check_identity(body.get("klass"), body.get("student"))
    if not ok:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "INVALID", "message": tip}})
    if not d.roster_update(rid, k, n, body.get("seat") or ""):
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "DUP",
                                   "message": "这个班已经有同名的人了，改不了"}})
    return {"ok": True, "data": {"klass": k, "student": n}}


@router.post("/roster/delete", response_model=None)
def roster_delete(body: dict) -> dict:
    d = db()
    try:
        rid = int(body.get("id") or 0)
    except Exception:
        rid = 0
    if not rid:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT", "message": "缺少 id"}})
    return {"ok": True, "data": {"removed": d.roster_delete(rid)}}


@router.post("/roster/import", response_model=None)
def roster_import(body: dict) -> dict:
    """批量导入。``rows`` 是 [[班级, 姓名, 机号?], ...]（已在前端切好行）。

    ★ 格式错的行不静默丢：逐条回 ``invalid``，界面标红让人改。
    """
    d = db()
    rows = body.get("rows") or []
    batch = str(body.get("batch") or "")
    if not batch:
        batch = "b%d" % int(time.time())
    clean = []
    for r in rows:
        if isinstance(r, (list, tuple)):
            clean.append((r[0] if len(r) > 0 else "",
                          r[1] if len(r) > 1 else "",
                          r[2] if len(r) > 2 else ""))
    res = d.roster_import(clean, body.get("source") or "paste", batch)
    for k in {str(x[0]).strip() for x in clean if str(x[0]).strip()}:
        try:
            from src import validate
            ok, kk = validate.check_class(k)
            if ok:
                d.remember_klass(kk)
        except Exception:
            pass
    res["batch"] = batch
    return {"ok": True, "data": res}


@router.post("/roster/undo", response_model=None)
def roster_undo(body: dict) -> dict:
    d = db()
    return {"ok": True, "data": {"removed": d.roster_undo(body.get("batch") or "")}}


@router.get("/roster/seat_plan", response_model=None)
def roster_seat_plan(klass: str = "") -> dict:
    """座位表（教师指定）：{座号: 人} + 未落座名单 + 最近调整记录。"""
    k = (klass or "").strip()
    if not k:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}})
    d = db()
    plan = d.seat_plan(k)
    return {"ok": True, "data": plan}


@router.post("/roster/seat", response_model=None)
def roster_seat_action(body: dict) -> dict:
    """座位表操作：``set`` / ``swap`` / ``clear`` / ``auto`` / ``from_online`` / ``clear_all``。

    ★ 改完立刻落库（roster.seat），**下节课默认沿用**；每次改动都写 seat_log 留痕。
    """
    import time as _t
    d = db()
    action = str(body.get("action") or "").strip()
    k = str(body.get("klass") or "").strip()
    if not k:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}})
    if action == "place":
        # 界面主用这条：把人放到某座，原占用者自动跟随交换
        d.seat_place(k, body.get("seat") or "", body.get("student") or "")
        msg = "%s 已排到 %s 号机" % (body.get("student") or "", d._seat_key(body.get("seat")))
    elif action == "set":
        ok = d.seat_set(k, body.get("student") or "", body.get("seat") or "")
        if not ok:
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "NOT_IN_ROSTER",
                                       "message": "这个人不在本班名单里"}})
        msg = "%s 已排到 %s 号机" % (body.get("student") or "", d._seat_key(body.get("seat")))
    elif action == "swap":
        if not d.seat_swap(k, body.get("a") or "", body.get("b") or ""):
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "BAD_INPUT",
                                       "message": "这两个座位都是空的，没法换"}})
        msg = "%s 号与 %s 号已互换" % (d._seat_key(body.get("a")), d._seat_key(body.get("b")))
    elif action == "clear":
        d.seat_clear(k, body.get("seat") or "")
        msg = "已清空 %s 号机" % d._seat_key(body.get("seat"))
    elif action == "auto":
        n = d.seat_auto(k, body.get("start") or 1)
        msg = "已按名单顺序排座（%d 人，从 %s 号起）" % (n, body.get("start") or 1)
    elif action == "from_online":
        n = d.seat_from_online(k)
        msg = "已按当前在线回填 %d 人的座位" % n
    elif action == "clear_all":
        n = d.seat_clear_all(k)
        msg = "已清空座位表（%d 人）" % n
    else:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_ACTION", "message": "未知操作"}})
    plan = d.seat_plan(k)
    plan["message"] = msg
    plan["ts"] = int(_t.time())
    return {"ok": True, "data": plan}


@router.get("/roster/orphans", response_model=None)
def roster_orphans(klass: str = "") -> dict:
    """已经上报过、却不在名单里的人（老师一键收编）。"""
    return {"ok": True, "data": {"rows": db().roster_orphans((klass or "").strip() or None)}}


@router.get("/roster/history", response_model=None)
def roster_history(klass: str = "") -> dict:
    """历史上出现过的 (班级,姓名)：第一次上新版时用它一键生成初稿。"""
    return {"ok": True, "data": {"rows": db().roster_history((klass or "").strip() or None)}}


def _roster_cell_class(v: str):
    """班级单元格 → 纯数字串（拿不到返回空串）。

    · ``25``（哪怕 Excel 里存的是文本）→ ``25``
    · ``八年级(1)班`` / ``1班`` / ``初二3班`` → 取「班」前面那个数字
      —— 老师手上现成的花名册大多是这种写法，直接判错等于逼人先改表。
    """
    s = str(v or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{1,6}", s):
        return s
    m = re.search(r"(\d{1,6})\s*[)）]?\s*班", s)
    if m:
        return m.group(1)
    return ""


def _roster_rows_from_grid(grid):
    """一张表 → [(班级, 姓名, 机号)]，顺带返回 (跳过行数, 被归一的班级数)。

    列是**自动认的**：逐列统计"像班级（纯数字）"与"像姓名（纯汉字）"的比例，
    取比例最高的两列。所以「姓名在前、班级在后」这种常见排法也能认。
    认不出来才退回"第一列班级、第二列姓名"。
    """
    data = [r for r in grid if any(str(c).strip() for c in r)]
    if not data:
        return [], 0, 0
    ncol = max(len(r) for r in data)
    sample = data[:60]
    class_col, name_col = 0, 1
    best_c = best_n = 0.0
    for c in range(ncol):
        vals = [str(r[c]).strip() for r in sample if c < len(r) and str(r[c]).strip()]
        if len(vals) < 2:
            continue
        digit = sum(1 for v in vals if re.fullmatch(r"\d{1,6}", v)) / len(vals)
        cjk = sum(1 for v in vals if re.fullmatch(r"[\u4e00-\u9fff·]{2,12}", v)) / len(vals)
        if digit > best_c:
            best_c, class_col = digit, c
        if cjk > best_n:
            best_n, name_col = cjk, c
    if best_c < 0.5 or best_n < 0.5 or class_col == name_col:
        class_col, name_col = 0, 1          # 认不出来 → 按约定顺序

    out, skipped, normalized = [], 0, 0
    for r in data:
        raw_k = str(r[class_col]).strip() if class_col < len(r) else ""
        nm = str(r[name_col]).strip() if name_col < len(r) else ""
        k = _roster_cell_class(raw_k)
        # 姓名只留汉字（去空格/全角空格），带字母数字的交给后面的格式校验去报
        nm = nm.replace("\u3000", " ").replace(" ", "")
        if not k or not re.fullmatch(r"[\u4e00-\u9fff·]{1,12}", nm):
            skipped += 1
            continue
        if raw_k != k:
            normalized += 1
        seat = ""
        for c, v in enumerate(r):
            if c in (class_col, name_col):
                continue
            if re.fullmatch(r"\d{1,3}", str(v).strip()):
                seat = str(v).strip()
                break
        out.append([k, nm, seat])
    return out, skipped, normalized


@router.post("/roster/parse-xlsx", response_model=None)
def roster_parse_xlsx(body: dict) -> dict:
    """解析 Excel/CSV（前端把文件读成 base64 传上来）。

    ★ 5.0.6：**扫描全部工作表**（一本花名册常见是"一个班一张表"，
      实测用户给的《八年级花名册》有 10 张表 / 523 人），并能**自动认列** ——
      按列内容判断哪列像班级（纯数字）、哪列像姓名（纯汉字），
      所以「姓名在前、班级在后」这种排法也能认（旧版死认前两列，会导反）。
    班级单元格写成「八年级(1)班」「1班」时自动取出数字（回 ``normalized`` 计数）。

    返回 ``rows``（[班级, 姓名, 机号]）、``skipped``（表头 / 空行 / 认不出的行）、
    ``sheets``（每张表读到多少行，界面用来确认没漏表）。
    """
    import base64
    import io as _io
    name = str(body.get("name") or "")
    b64 = body.get("b64") or ""
    if not b64:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT", "message": "没有文件内容"}})
    try:
        raw = base64.b64decode(b64.split(",")[-1])
    except Exception as e:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_FILE", "message": "文件读不出来：%s" % e}})

    rows, skipped, sheets, normalized = [], 0, [], 0
    try:
        if name.lower().endswith((".csv", ".txt")):
            text = raw.decode("utf-8-sig", errors="replace")
            import csv
            grid = [[str(c).strip() for c in r] for r in csv.reader(_io.StringIO(text))]
            got, sk, nz = _roster_rows_from_grid(grid)
            rows.extend(got)
            skipped += sk
            normalized += nz
            sheets.append({"name": "(CSV)", "rows": len(got)})
        else:
            from openpyxl import load_workbook
            wb = load_workbook(_io.BytesIO(raw), read_only=True, data_only=True)
            for ws in wb.worksheets:
                try:
                    grid = [["" if c is None else str(c).strip() for c in r]
                            for r in ws.iter_rows(values_only=True)]
                except Exception:
                    continue
                got, sk, nz = _roster_rows_from_grid(grid)
                skipped += sk
                normalized += nz
                if got:
                    rows.extend(got)
                    sheets.append({"name": ws.title, "rows": len(got)})
            wb.close()
    except Exception as e:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "PARSE_FAILED",
                                   "message": "解析失败：%s" % e}})

    return {"ok": True, "data": {"rows": rows, "skipped": skipped,
                                 "total": len(rows), "sheets": sheets,
                                 "normalized": normalized}}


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


@router.get("/diagnosis/overview", response_model=None)
def diagnosis_overview(klass: str | None = None) -> dict:
    """班级 × 模块 掌握度矩阵 + 学生分层（方案 A 热力图数据源）。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.overview(_diag_db(), k)}


@router.get("/diagnosis/student", response_model=None)
def diagnosis_student(klass: str | None = None, student: str | None = None) -> dict:
    """学生个人纵向报告（时间轴 + 模块掌握度 + 顽固点 + 成长）。"""
    k = (klass or "").strip()
    s = (student or "").strip()
    if not k or not s:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "班级与学生名必填"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.student_report(_diag_db(), k, s)}


@router.get("/diagnosis/laggards", response_model=None)
def diagnosis_laggards(klass: str | None = None) -> dict:
    """后进生分层（红 / 黄 / 绿 多信号融合）。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.laggards(_diag_db(), k)}


@router.get("/diagnosis/kpoints", response_model=None)
def diagnosis_kpoints(klass: str | None = None) -> dict:
    """库里出现过的考点 + 当前模块映射（映射维护界面用）。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.class_kpoints(_diag_db(), k)}


@router.get("/diagnosis/identity", response_model=None)
def diagnosis_identity() -> dict:
    """待核验（尚未 verified）的学生名清单（按班分组）。

    ★ 2026-11-13 修「教师端点学情白屏卡死」：以前这里多包了一层
      ``{"items": [...]}``，而前端 teacherApi 声明/使用为数组，
      LearnPage 的 ``identity.find(...)`` 在渲染期抛 TypeError，
      全项目无 ErrorBoundary → React 整棵树被卸载 → 白屏且点什么都没反应。
      现在与 overview / laggards / kpoints 保持一致，**直接返回数组**。
    """
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.identity_pending(_diag_db())}


@router.post("/diagnosis/kpoint", response_model=None)
def diagnosis_kpoint_set(label: str = "", module: str = "",
                         standard: str = "", enabled: int = 1,
                         body: dict | None = Body(default=None)) -> dict:
    """更新一个考点的模块映射。

    ★ 2026-11-13：前端 ``post()`` 发的是 JSON body，而这里原本只声明标量
      query 参数 → 四个值永远取默认值、保存必失败（"label 与 module 必填"）。
      现在同时兼容 body 与 query（旧的 query 调用不受影响）。
    """
    b = body or {}
    label = str(b.get("label") or label or "")
    module = str(b.get("module") or module or "")
    standard = str(b.get("standard") or standard or "")
    enabled = int(b.get("enabled", enabled) or 1)
    if not label or not module:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "label 与 module 必填"}}
    from src.teacher import diagnosis as diag
    diag.kpoint_map_set(_diag_db(), label, module, standard or None, enabled)
    return {"ok": True, "data": {"label": label, "module": module}}


@router.post("/diagnosis/identity_merge", response_model=None)
def diagnosis_identity_merge(klass: str = "", raw_name: str = "",
                            canonical_name: str = "",
                            body: dict | None = Body(default=None)) -> dict:
    """把 raw_name 合并到 canonical_name 并标记 verified（跨名归并立即生效）。

    ★ 2026-11-13：同 kpoint，兼容前端 JSON body 与旧 query 两种调用。
    """
    b = body or {}
    klass = str(b.get("klass") or klass or "")
    raw_name = str(b.get("raw_name") or raw_name or "")
    canonical_name = str(b.get("canonical_name") or canonical_name or "")
    if not klass or not raw_name:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "klass 与 raw_name 必填"}}
    from src.teacher import diagnosis as diag
    canon = canonical_name or raw_name
    diag.identity_merge(_diag_db(), klass, raw_name, canon)
    return {"ok": True, "data": {"klass": klass, "raw_name": raw_name,
                                 "canonical_name": canon}}
