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
from ..schemas import (
    SessionActionBody,
    SessionPreflightOk,
    SessionStartOk,
    TeacherStudentsOk,
)

router = APIRouter(prefix="/api/teacher", tags=["teacher"])

# ---------------------------------------------------------------- TeacherDB 单例
_DB = None
_DB_LOCK = threading.Lock()
_SERVER = None          # 3.x 的 TeacherServer（接学生端上报的那条 TCP 服务）
_SERVER_ERROR = ""


def db():
    """教师端成绩库（进程内**全共享**一个实例）。

    ★ 2026-12-10：从「本模块自己缓存一个」改成 ``tdb.shared()``。
      内容服务、集中判分、TCP 服务必须拿到**同一个** TeacherDB，
      否则同一个 teacher.db 上有几条写连接，一条漏提交就把整库写锁钉死。
    """
    global _DB
    with _DB_LOCK:
        if _DB is None:
            from src.teacher import db as tdb
            _DB = tdb.shared()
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
        # ★ 5.10：把"本堂课钉住的题库版本"接到 TCP 服务上。
        #   惰性取值：内容服务在 lifespan 里比 TCP 服务晚起，直接用实例会拿到 None。
        def _cver():
            from .. import state as kstate
            s = kstate.STATE.content_service
            return s.version_cached() if s is not None else ""
        _SERVER.content_version_fn = _cver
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


@router.get("/content")
def teacher_content() -> dict:
    """本堂课的内容版本 + 各机同步情况（5.10 开机整包同步的看板数据）。

    ``expected`` = 本堂课钉住的版本；``mismatch`` = 还跑着旧题库的机号数。
    这两个数对不上，就说明有学生机的题和老师不是同一份 —— 判分会莫名其妙。
    ``pkg`` 是「内容分发」卡片用的包信息（大小 / 文件数 / 生成时间 / 混淆状态）。
    """
    from .. import state as kstate
    out = {"expected": "", "items": [], "mismatch": 0, "unknown": 0,
           "synced": 0, "pinned": False, "service": False, "error": "",
           "pkg": {"version": "", "name": "", "size": 0, "count": 0, "at": 0,
                   "enc": "", "pinned": False, "port": 0, "running": False,
                   "error": ""}}
    svc = kstate.STATE.content_service
    if svc is not None:
        out["service"] = True
        try:
            out["expected"] = svc.version_cached()
            out["pkg"] = svc.info()
        except Exception as e:  # noqa: BLE001
            out["error"] = "%s: %s" % (type(e).__name__, e)
    srv = _SERVER
    if srv is not None:
        try:
            data = srv.content_versions()
            out.update({k: data[k] for k in
                        ("items", "mismatch", "unknown", "synced", "pinned")})
            out["expected"] = data.get("expected") or out["expected"]
        except Exception as e:  # noqa: BLE001
            out["error"] = "%s: %s" % (type(e).__name__, e)
    return {"ok": True, "data": out}


@router.post("/content/unlock")
def teacher_content_unlock() -> dict:
    """下课放开版本锁：题库改动从下一台开机同步的学生机开始生效。"""
    from .. import state as kstate
    svc = kstate.STATE.content_service
    if svc is None:
        return {"ok": False, "error": "当前不是教师端"}
    try:
        return {"ok": True, "data": {"version": svc.unpin()}}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


@router.post("/content/rebuild")
def teacher_content_rebuild() -> dict:
    """改完题库点「重新生成内容包」：重算指纹、重打包，新内容立刻可发。

    只影响**还没开机**的学生机；已经在课上的机器本堂仍用旧题（版本锁的意义）。
    课中不让点 —— 设置页整页已置灰，这里再兜一道。
    """
    from .. import state as kstate
    svc = kstate.STATE.content_service
    if svc is None:
        return {"ok": False, "error": "当前不是教师端"}
    try:
        db_obj = db()
        flag = db_obj.get_flag("session") if db_obj else None
        if flag:
            return {"ok": False, "error": "正在上课，下课后才能重新生成内容包"}
    except Exception:  # noqa: BLE001  读不到上课状态就不拦
        pass
    try:
        r = svc.rebuild()
        if not r.get("ok"):
            return {"ok": False, "error": str(r.get("reason") or "打包失败")}
        return {"ok": True, "data": {"info": r.get("info") or svc.info(),
                                     "diff": r.get("diff") or {}}}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


@router.get("/content/bank/backups")
def teacher_bank_backups() -> dict:
    """换题库时留档的旧版（老师想退回去就从这里挑）。"""
    from src.teacher import bank_import
    try:
        return _ok_data({"items": bank_import.backups()})
    except Exception as e:  # noqa: BLE001
        return _fail("BANK_BACKUP_FAILED", "读取留档失败：%s" % e)


@router.post("/content/bank/precheck")
def teacher_bank_precheck(body: dict = Body(...)):
    """导入新内容包之前先看清楚：题数、题型、评分模块能不能用，都不动正式位置。"""
    from src.teacher import bank_import
    path = str((body or {}).get("path") or "").strip()
    if not path:
        return _fail("BAD_PATH", "请先选择要导入的包（zip 或文件夹）。")
    try:
        r = bank_import.precheck(path)
    except Exception as e:  # noqa: BLE001
        return _fail("BANK_PRECHECK_FAILED", "预检失败：%s" % e)
    if not r.get("ok"):
        return _fail("BANK_PRECHECK_FAILED", str(r.get("error") or "预检没通过"))
    return _ok_data(r["data"])


@router.post("/content/bank/import")
def teacher_bank_import(body: dict = Body(...)):
    """真导入：旧题库留档 → 新题库补位 → 重载题目与评分 → 重出内容包。"""
    from src.teacher import bank_import
    d = body or {}
    path = str(d.get("path") or "").strip()
    if not path:
        return _fail("BAD_PATH", "请先选择要导入的包（zip 或文件夹）。")
    try:
        r = bank_import.apply(path, str(d.get("name") or "").strip())
    except Exception as e:  # noqa: BLE001
        return _fail("BANK_IMPORT_FAILED", "导入失败：%s" % e)
    if not r.get("ok"):
        return _fail("BANK_IMPORT_FAILED", str(r.get("error") or "导入没成功"))
    return _ok_data(r["data"])


@router.get("/diag")
def diag() -> dict:
    """运行诊断：成绩库写锁 / TCP 服务存活。

    ★ 2026-12-10 恶性故障的教训：现场只有「不能评分」「结束下发失败」这种
      结果，看不到原因。这个接口把教师端两条写库链路的活体状态摊开，
      老师截图就能定位，不用等拷日志。
    ★ 5.4.0 起判分已回到学生端本机，教师端不再有判分队列与内容服务，
      本条诊断只报告成绩库与 TCP 服务。
    """
    # ★ 5.4.0：集中判分与内容服务已下线，诊断只留「教师端写库」与「TCP 服务」。
    #   判分已经回到学生端本机，教师端这边只有成绩上报/下发/下课会写库。
    out = {"db": {}, "net": {}}
    try:
        from src.teacher import db as tdb
        out["db"] = tdb.shared_health()
    except Exception as e:  # noqa: BLE001
        out["db"] = {"error": "%s: %s" % (type(e).__name__, e)}
    try:
        ns = server_state()
        ns.pop("ips", None)
        out["net"] = ns
    except Exception as e:  # noqa: BLE001
        out["net"] = {"error": "%s: %s" % (type(e).__name__, e)}
    return {"ok": True, "data": out}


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

    ★ 4.3.1 课中由内核**强制**本堂范围。
    ★ 6.2.2 改成「课中默认本堂、但老师可以自己切」：
      - ``day="session"``  → 本堂（上课以来；没说班级时单班锁上课班）；
      - ``day`` 不传/空     → 课中默认按本堂（概览、学生网格、奖励候选等
                              不带时间筛选的老调用方口径不变）；
      - ``day="all"`` 或其他日期 → 老师显式选了时间，照办，不再强套本堂；
      - ``klass`` 传了就按那个班查（上课中也能切到别班看）。
    """
    k = (klass or "").strip() or None
    d = (day or "").strip()
    if d == "session":
        return {"klass": k, "day": "session", "demo": bool(demo)}
    if not d:
        try:
            _sk, _since = db().classroom_scope()
        except Exception:
            _since = 0
        if _since:
            return {"klass": k, "day": "session", "demo": bool(demo)}
        return {"klass": k, "day": None, "demo": bool(demo)}
    if d == "all":
        return {"klass": k, "day": None, "demo": bool(demo)}
    return {"klass": k, "day": d, "demo": bool(demo)}



# ---------------------------------------------------------------- 分域路由装配

from .teacher_parts import overview as _overview_part  # noqa: F401

from .teacher_parts import diagnosis as _diagnosis_part  # noqa: F401

from .teacher_parts import session as _session_part  # noqa: F401

from .teacher_parts import group as _group_part  # noqa: F401

from .teacher_parts import assign as _assign_part  # noqa: F401

from .teacher_parts import layout as _layout_part  # noqa: F401

from .teacher_parts import reward as _reward_part  # noqa: F401

from .teacher_parts import roster as _roster_part  # noqa: F401

from .teacher_parts import progress as _progress_part  # noqa: F401

from .teacher_parts import diagnosis_analytics as _diagnosis_analytics_part  # noqa: F401

from .teacher_parts import dashboard as _dashboard_part  # noqa: F401


# 兼容旧入口：路由函数仍可从 core.routers.teacher 直接导入。

from .teacher_parts.overview import (  # noqa: F401

    classes,

    klass_book_action,

    days,

    overview_session,

    overview_lesson_last,

    overview,

    _dedupe_same_host,

    students,

    calls,

    call_action,

    student_detail,

    rename,

    ban_help,

    ban_help_state,

)

from .teacher_parts.diagnosis import (  # noqa: F401

    rank,

    questions,

    wrong,

    _classroom_dir,

    _safe_name,

    _safe_file,

    _period_name,

    _classroom_stem,

    _next_classroom_seq,

    _hotspot_labels,

    _wrong_person_map,

    _wrong_snapshot,

    _txt_class_handout,

    _txt_person,

    _write_wrong_txt,

    wrong_by_student,

    wrong_export,

)

from .teacher_parts.session import (  # noqa: F401

    set_goal,

    deduct,

    list_deductions,

    _session_conflicts,

    session_preflight,

    session_action,

)

from .teacher_parts.group import (  # noqa: F401

    set_group_race,

    group_race_state,

    set_group_mode,

    group_mode_state,

    net,

    archive,

    archives,

    import_records,

    clear,

)

from .teacher_parts.assign import (  # noqa: F401

    assign_get,

    assign_set,

    timer_presets,

    assign_extend,

)

from .teacher_parts.layout import (  # noqa: F401

    _clean_layout,

    layout_get,

    layout_set,

    settings,

)

from .teacher_parts.reward import (  # noqa: F401

    _reviews,

    _write_reviews,

    group_push,

    _reward_candidates,

    _reward_batch_id,

    reward_send,

    reward_history,

    save_review,

    list_reviews,

)

from .teacher_parts.roster import (  # noqa: F401

    _diag_db,

    roster_list,

    roster_strict,

    roster_add,

    roster_update,

    roster_delete,

    roster_import,

    roster_undo,

    roster_seat_plan,

    roster_seat_action,

    roster_orphans,

    roster_history,

    _roster_cell_class,

    _roster_rows_from_grid,

    roster_parse_xlsx,

)

from .teacher_parts.progress import (  # noqa: F401

    teach_progress,

    teach_progress_all,

    teach_progress_history,

    teach_progress_overview,

    teach_progress_cancel,

    teach_progress_set,

)

from .teacher_parts.diagnosis_analytics import (  # noqa: F401

    diagnosis_overview,

    diagnosis_student,

    diagnosis_laggards,

    diagnosis_kpoints,

    diagnosis_identity,

    diagnosis_kpoint_set,

    diagnosis_identity_merge,

)

from .teacher_parts.dashboard import dashboard  # noqa: F401
from .teacher_parts.data_maintenance import (  # noqa: F401
    data_inventory, data_scan, data_rows, data_backup, data_quarantine,
    data_quarantine_list, data_restore, data_purge, data_log,
)


# ---------------------------------------------------------------------------
# 5.6.0：课堂任务 / 碎片商店 / 宠物羁绊
#
# 数据层在 src/teacher/db_parts/features.py，由 TeacherDB 统一注入；这里只做
# HTTP 信封转换。列表接口的返回形状固定为 {"items": [...]}，教师端不再自己
# 猜 data / rows / items 三种写法。
# ---------------------------------------------------------------------------
def _items_of(value) -> list:
    """把数据层的 list / {items} / {data:{items}} 统一成 list。"""
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("items", "data", "rules", "rows"):
            inner = value.get(key)
            if isinstance(inner, list):
                return inner
            if isinstance(inner, dict) and isinstance(inner.get("items"), list):
                return inner["items"]
    return []


def _task_id_of(result) -> str:
    if isinstance(result, dict):
        for key in ("taskId", "task_id", "id"):
            if result.get(key) not in (None, ""):
                return str(result[key])
        task = result.get("task")
        if isinstance(task, dict):
            for key in ("taskId", "task_id", "id"):
                if task.get(key) not in (None, ""):
                    return str(task[key])
    return ""


def _ok_data(payload: dict) -> dict:
    """兼容两种读法：{ok,data:{...}}（前端）与 {...}（直调）。"""
    out = {"ok": True}
    out.update(payload)
    out["data"] = payload
    return out


@router.get("/tasks")
def teacher_tasks(klass: str = ""):
    """本堂课任务清单（下课自动结束，未上课时按传入班级取最近一组）。"""
    try:
        return _ok_data({"items": _items_of(db().task_list(klass or None, True))})
    except Exception as e:  # noqa: BLE001
        return _fail("TASK_LIST_FAILED", "任务读取失败：%s" % e)


@router.post("/tasks")
def teacher_task_create(body: dict = Body(...)):
    """布置任务。目标由内核在交卷时判定，奖励走 pet_grant 同一发放通道。"""
    d = body or {}
    klass = str(d.get("klass") or "").strip()
    # ★ 6.2.2 发放弹窗带过来的是空班级：按当前课堂补 ——
    #   混班练习 → '*'（跨班任务，所有班都命中）；单班授课 → 本堂班。
    if not klass:
        try:
            _sess = db().session() or {}
            if int(_sess.get("started_at") or 0):
                klass = "*" if _sess.get("mixed") else str(_sess.get("klass") or "").strip()
        except Exception:      # noqa: BLE001
            pass
    template = str(d.get("template") or "").strip()
    # 前端历史别名 → 数据层模板名（features._TEMPLATES）
    template = {"correct": "correct_n", "qids": "question"}.get(template, template)
    name = str(d.get("name") or "").strip()
    if not klass or not template or not name:
        return _fail("BAD_TASK", "班级、模板和任务名称都不能为空。")
    try:
        target = int(d.get("target") or 0)
    except (TypeError, ValueError):
        return _fail("BAD_TARGET", "目标必须是正整数。")
    # ★ 5.6.0 修复：question 模板的 target 是**题号**（6~7 位，如 301001），
    #   旧的上限 10000 会把题号截断成 10000，导致「完成指定题」永远达不成。
    #   计数类模板（答对N题/连续答对/正确率）仍限制在合理范围。
    if template == "question":
        if not (1 <= target <= 9_999_999):
            return _fail("BAD_TARGET", "题号超出范围（1~9999999）。")
    else:
        if not (1 <= target <= 10000):
            return _fail("BAD_TARGET", "目标需在 1~10000 之间。")
    # 数据层 audience 只认 "all" 或 JSON 字符串数组。
    audience_value = d.get("audience")
    if isinstance(audience_value, dict):
        names = audience_value.get("students") or audience_value.get("names") or []
        kind = str(audience_value.get("type") or "").strip()
        audience = ("all" if kind == "all" or not names
                    else json.dumps([str(x) for x in names], ensure_ascii=False))
    elif isinstance(audience_value, list):
        audience = json.dumps([str(x) for x in audience_value], ensure_ascii=False) \
            if audience_value else "all"
    else:
        audience = "all" if not audience_value else str(audience_value)
    try:
        # ★ 5.6.0：奖励字段同时兼容下划线（前端 TaskDrawer）与驼峰（设计稿/其他调用方）
        # ★ 5.8.7：只发星。没显式指定批次时，自动绑「当前这一批下发」——
        #   下发弹窗只填总星数 S（target=T 题、reward_points=S），批次快照由
        #   这里补齐，结算（截止后）才不依赖 assign 表还在不在。
        ats = float(d.get("assign_ts") or d.get("assignTs") or 0)
        qids = d.get("qids")
        base_id = int(d.get("base_id") or d.get("baseId") or 0)
        deadline_ts = float(d.get("deadline_ts") or d.get("deadlineTs") or 0)
        if not qids:
            try:
                a = db().assign_get() or {}
            except Exception:      # noqa: BLE001
                a = {}
            if a.get("ids"):
                qids = a.get("ids")
                ats = ats or float(a.get("ts") or 0)
                base_id = base_id or int(a.get("base_id") or 0)
                deadline_ts = deadline_ts or float(a.get("deadline_ts") or 0)
        result = db().task_create(
            klass, template, name, target,
            int(d.get("reward_points") or d.get("rewardPoints") or 0),
            int(d.get("reward_shards") or d.get("rewardShards") or 0),
            int(d.get("reward_eggs") or d.get("rewardEggs") or 0),
            audience,
            assign_ts=ats,
            qids=qids if isinstance(qids, list) else None,
            base_id=base_id,
            deadline_ts=deadline_ts,
        )
    except (TypeError, ValueError):
        return _fail("BAD_REWARD", "奖励数量必须是整数。")
    except Exception as e:  # noqa: BLE001
        return _fail("TASK_CREATE_FAILED", "任务没建成功：%s" % e)
    if isinstance(result, dict) and result.get("ok") is False:
        return _fail(str(result.get("error") or "TASK_CREATE_FAILED"),
                     "任务没建成功，请检查参数。")
    return _ok_data({"taskId": _task_id_of(result)})


@router.get("/tasks/progress")
def teacher_task_progress(klass: str = ""):
    """任务完成明细（每人一条），用于抽屉右侧的进度条。"""
    try:
        return _ok_data({"items": _items_of(db().task_progress(klass or None))})
    except Exception as e:  # noqa: BLE001
        return _fail("TASK_PROGRESS_FAILED", "进度读取失败：%s" % e)


@router.post("/tasks/end")
def teacher_task_end(body: dict = Body(...)):
    """提前结束本班当前任务（下课也会由 session 路由自动调用）。"""
    klass = str((body or {}).get("klass") or "").strip()
    if not klass:
        # ★ 6.2.2 混班练习：结束的是跨班任务（klass='*'）
        try:
            _sess = db().session() or {}
            if _sess.get("mixed") and int(_sess.get("started_at") or 0):
                klass = "*"
        except Exception:      # noqa: BLE001
            pass
    if not klass:
        return _fail("BAD_CLASS", "请先选择班级。")
    try:
        result = db().task_end_class(klass)
    except Exception as e:  # noqa: BLE001
        return _fail("TASK_END_FAILED", "结束任务失败：%s" % e)
    ended = result.get("ended", []) if isinstance(result, dict) else []
    return _ok_data({"ended": _items_of(ended)})


@router.get("/shop")
def teacher_shop():
    """碎片商店商品列表（默认含下架项，老师要能看见自己关掉的东西）。"""
    try:
        return _ok_data({"items": _items_of(db().shop_list(False))})
    except Exception as e:  # noqa: BLE001
        return _fail("SHOP_LIST_FAILED", "商品读取失败：%s" % e)


@router.put("/shop")
def teacher_shop_set(body: dict = Body(...)):
    """★ 5.8.8：商品已内置（`src/pet_rules.py`），教师端只读。"""
    return _fail("LOCKED", "商品已内置，教师端仅展示；如需调整请更新版本")


@router.get("/bonds")
def teacher_bonds():
    """宠物羁绊规则列表。"""
    try:
        return _ok_data({"items": _items_of(db().bond_list(False))})
    except Exception as e:  # noqa: BLE001
        return _fail("BOND_LIST_FAILED", "羁绊读取失败：%s" % e)


@router.put("/bonds")
def teacher_bonds_set(body: dict = Body(...)):
    """★ 5.8.8：羁绊已内置（`src/pet_rules.py`），教师端只读。"""
    return _fail("LOCKED", "羁绊已内置，教师端仅展示；如需调整请更新版本")

