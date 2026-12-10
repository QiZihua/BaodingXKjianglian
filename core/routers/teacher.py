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


@router.get("/diag")
def diag() -> dict:
    """运行诊断：库写锁 / 判分队列 / 内容服务存活。

    ★ 2026-12-10 恶性故障的教训：现场只有「不能评分」「结束下发失败」这种
      结果，看不到原因。这个接口把三条链路的活体状态一次摊开，
      老师截图就能定位，不用等拷日志。
    """
    out = {"db": {}, "grade": {}, "content": {}, "net": {}}
    try:
        from src.teacher import db as tdb
        out["db"] = tdb.shared_health()
    except Exception as e:  # noqa: BLE001
        out["db"] = {"error": "%s: %s" % (type(e).__name__, e)}
    try:
        from ..services import teacher_grade
        out["grade"] = teacher_grade.stats()
    except Exception as e:  # noqa: BLE001
        out["grade"] = {"error": "%s: %s" % (type(e).__name__, e)}
    try:
        from .. import content_service as cs
        st = cs.status()
        out["content"] = {
            "version": st.get("version") or "",
            "port": st.get("port"),
            "listening": bool(st.get("listening")),
            "error": st.get("error") or "",
            "selfcheck": dict(st.get("selfcheck") or {}),
            "question_count": st.get("question_count"),
        }
    except Exception as e:  # noqa: BLE001
        out["content"] = {"error": "%s: %s" % (type(e).__name__, e)}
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

    grade_queue,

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

