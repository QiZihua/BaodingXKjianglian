# -*- coding: utf-8 -*-
"""教师端路由 · 课堂生命周期域。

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
from .layout import keep_pref

from .diagnosis import (
    _classroom_dir, _classroom_stem, _next_classroom_seq, _safe_name,
    _write_wrong_txt, _wrong_snapshot,
)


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


def _session_conflicts(d, klass: str = "") -> dict:
    """开课前残留检查的唯一口径：preflight 展示与 session/start 拦截共用。

    只读，不改任何表。当前已开课时的重复 start 由调用方先做幂等判断，
    不应把“本堂课自己的在座/作答”误判成上一堂残留。
    """
    def _count(table: str, only_class: bool) -> int:
        sql = "SELECT COUNT(*) FROM " + table
        args: tuple = ()
        if only_class and klass:
            sql += " WHERE COALESCE(klass,'')=?"
            args = (klass,)
        try:
            return int(d.q.execute(sql, args).fetchone()[0] or 0)
        except Exception:
            return 0

    try:
        assign = d.assign_get()
    except Exception:
        assign = None
    try:
        deductions = len(d.deductions(klass or None))
    except Exception:
        deductions = 0
    seen = _count("seen", True)
    reports = _count("reports", True)
    seen_all = _count("seen", False)
    reports_all = _count("reports", False)

    messages = []
    if assign and assign.get("ids"):
        messages.append("还有下发中的题（会被结束）")
    if d.group_mode():
        messages.append("分组模式已开启（会被关闭）")
    if d.group_race():
        messages.append("小组竞赛已开启（会被关闭）")
    if deductions:
        messages.append("%d 条课堂扣分未归档（会被清空）" % deductions)
    if seen_all or reports_all:
        messages.append(
            "上一堂残留 %d 条在座 / %d 条作答未归档（不会归档，会串进新课堂）"
            % (seen_all, reports_all)
        )
    return {
        "assign": bool(assign and assign.get("ids")),
        "groupMode": d.group_mode(),
        "groupRace": d.group_race(),
        "deductions": deductions,
        "seen": seen,
        "reports": reports,
        "seenAll": seen_all,
        "reportsAll": reports_all,
        "messages": messages,
        "any": bool(messages),
    }


@router.get("/session", response_model=None)
def session_state() -> dict:
    """当前是否在上课（只读）。

    ★ 5.10：题库/数据源这些入口要在课堂期间锁住 —— 课中改题库会让"先开机的
      学生拿旧题、后开机的拿新题"，同一堂课两套题两套判分规则。前端据此置灰。

    返回的 ``on`` 只看"有没有还没结束的课次"，与有没有下发无关：
    老师上了课但还没下发题目时，题库照样不能改。
    ★ 6.2.2：``mixed`` = 混班练习（klass 为空，不锁班级）。
    """
    d = db()
    s = d.session() or {}
    started = int(s.get("started_at") or 0)
    return {"ok": True, "data": {
        "on": bool(started),
        "startedAt": started,
        "klass": str(s.get("klass") or ""),
        "label": str(s.get("label") or ""),
        "mixed": bool(s.get("mixed")) and bool(started),
        "mode": ("mixed" if (s.get("mixed") and started) else
                 ("single" if started else "")),
    }}


@router.get("/session/preflight", response_model=SessionPreflightOk)
def session_preflight(klass: str = "", seats: str = "") -> dict:
    """上课弹窗的「开课前检查」：只读，不改任何课堂数据。

    前端把班级 / 机号范围草稿传进来，这里按内核同一套口径返回：
      · 名单是否就绪（人数、已排座人数、严格校验开关）；
      · 机号范围解析结果（个数、最大机号）；
      · 上一堂残留的下发 / 分组 / 扣分 / 作答数据。

    前端据此显示影响预览和冲突确认，避免老师点「开始上课」后才发现
    本该下课归档的数据被新课堂覆盖。
    """
    d = db()
    k = str(klass or "").strip()
    if k:
        from src import validate
        ok_k, clean_k = validate.check_class(k)
        k = clean_k if ok_k else k
    spec = str(seats or "").strip()[:60]
    parsed = d.parse_seats(spec)

    rows = d.roster_rows(k or None)
    seated = sum(1 for r in rows if str(r.get("seat") or "").strip())
    conflicts = _session_conflicts(d, k)
    return {"ok": True, "data": {
        "klass": k,
        "seats": {"count": len(parsed), "max": max(parsed, default=0)},
        "roster": {
            "count": len(rows),
            "withSeat": seated,
            "strict": d.roster_strict(),
        },
        "conflicts": conflicts,
        "session": d.session(),
    }}


@router.post("/session", response_model=None)
def session_action(model: SessionActionBody) -> dict:
    """上课 / 下课。

    · 上课：开一堂新课，课堂表现分回到每组 10 分。
    · 下课：**三份归档** —— ① 课堂扣分 JSON ② 成绩归档 JSON（含未达标名单）
      ③ 错题清单 TXT，最后清空活动记录。
    """
    body = model.model_dump()
    action = str(body.get("action") or "").strip()
    label = str(body.get("label") or "").strip()
    klass = str(body.get("klass") or "").strip()
    seats = str(body.get("seats") or "").strip()[:60]
    d = db()

    if action == "start":
        # ★ 6.2.2 两种授课模式：单班授课（single）/ 混班练习（mixed）。
        #   混班练习不锁定班级：来自任何班的学生都能登记，成绩按各自班级 + 姓名记录，
        #   本堂口径 = 所有班 + 上课之后（classroom_scope 对空 klass 返回 (None, since)）。
        #   老调用不带 mode 时按 klass 兼容：有 klass = 单班。
        from src import validate
        mode = str(body.get("mode") or "").strip().lower()
        if mode and mode not in ("single", "mixed"):
            return _fail("BAD_MODE", "上课模式只能是单班授课（single）或混班练习（mixed）。")
        mixed = mode == "mixed"
        if mixed:
            klass = ""           # 混班不锁定班级；误传的班级也一律忽略
        else:
            # ★ 5.0.5：单班授课**必须填班级**，而且只能填数字。
            #   原因：学生端登记时要把"我填的班级"和"这堂课上的班级"对账，
            #   老师不填或填「八年级(1)班」，学生就永远对不上（学生端只能敲数字）。
            if not klass:
                return JSONResponse(status_code=400, content={
                    "ok": False,
                    "error": {"code": "NO_KLASS",
                              "message": "单班授课前必须先填班级 —— 就是学生端要填的那个数字，"
                                         "例如 3。学生填错班级将无法登记；"
                                         "如果这堂是多个班一起练，请选「混班练习」。"}})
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
        # ★ 5.2.1 服务端硬闸：前端 preflight 只是预览，真正开课时再查一次。
        #   没带 force=true 又有残留 → 409，不让未归档数据被静默覆盖。
        if not force:
            conflicts = _session_conflicts(d, klass)
            if conflicts["any"]:
                return JSONResponse(status_code=409, content={
                    "ok": False,
                    "error": {
                        "code": "SESSION_CONFLICT",
                        "message": "上一堂还有课堂数据未归档：%s。请先下课归档，或确认后强制开课。"
                                   % "；".join(conflicts["messages"]),
                        "detail": str(conflicts),
                    },
                    "data": conflicts,
                })
        info = d.session_start(klass, label, seats, mixed=mixed)
        # ★ 4.2.3 开新课堂时把上一堂残留的课堂态清干净：下发 / 手动分组不带进新课堂。
        d.assign_clear()
        # ★ 5.5.0：竞赛不强制关，按老师的课堂偏好恢复（设一次就一直保持）。
        #   偏好存在 students_layout.autoRace 里，不随下课清 —— 见 layout.keep_pref。
        _pref = keep_pref()
        d.set_group_race(_pref["autoRace"])
        d.set_group_mode(_pref["autoRace"])
        msg = "已开始上课"
        if mixed:
            msg = ("已开始混班练习（不锁定班级）：任何班的学生都能登记，"
                   "成绩按各自班级 + 姓名记录，下发全体可见")
        elif info.get("klass"):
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
    mixed = bool(info.get("mixed"))

    # ★ 6.2.2 混班练习：错题清单按班各出一份 —— 趁「会话已清、表还没删」这一刻
    #   用明确的 klass 再算几份按班快照（此时 classroom_scope 已失效，_filter
    #   会把 klass 原样放行）；archive_all() 之后 reports 就空了，算不出来。
    mixed_snaps: list[tuple[str, dict]] = []
    if mixed:
        try:
            ks = {str(p.get("klass") or "").strip() for p in (snap.get("people") or [])}
            for it in (snap.get("items") or []):
                for nm in (it.get("names") or []):
                    ks.add(str(nm.get("klass") or "").strip())
            for _k in sorted(x for x in ks if x):
                try:
                    mixed_snaps.append((_k, _wrong_snapshot(
                        {"klass": _k, "day": None, "demo": False})))
                except Exception:              # noqa: BLE001
                    continue
        except Exception:                      # noqa: BLE001
            mixed_snaps = []

    # ★ 5.10：下课自动放开内容版本锁。
    #   5.4.0 内容服务下线时这里留了空壳（switched = ""），5.10 冷启动整包同步
    #   回来之后必须接上：不接的话，改完题库不重启教师端，学生永远拿旧版。
    #   放开的时机只影响**下一次开机同步**，本堂已经开机的机器不受影响。
    switched = ""
    try:
        from ... import state as kstate
        svc = kstate.STATE.content_service
        if svc is not None:
            switched = svc.unpin()
    except Exception:  # noqa: BLE001  解锁失败不影响下课流程
        switched = ""
    ts = int(time.time())
    started = int(info.get("started_at") or ts)
    session_klass = str(info.get("klass") or "").strip() or (
        "混班" if mixed else "未选班级")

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
            "授课模式": "混班练习" if mixed else "单班授课",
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
            extra=extra, klass=str(info.get("klass") or "").strip())
        archived = str(saved) if saved else None
        if archived:
            files.append(archived)
    except Exception:
        archived = None

    # ③ 错题清单 TXT（4.3.3 第三份）：只出全班讲义、不带姓名；
    #    本堂一道错题都没有就跳过，不产生空文件；不自动出 26 份按人文件。
    #    ★ 6.2.2 混班练习：按班各出一份（一份里混着几个班没法直接发班群）。
    try:
        if mixed:
            for _k, _sk_snap in mixed_snaps:
                wf, _nc, _ne = _write_wrong_txt(
                    _sk_snap, "class", folder=folder,
                    stamp="%s_%s班" % (stamp, _k),
                    klass="%s班" % _k, label=info.get("label") or "",
                    start_txt=start_txt, scope_txt="本班本堂课（混班练习）")
                files.extend(wf)
        else:
            wf, _nc, _ne = _write_wrong_txt(
                snap, "class", folder=folder, stamp=stamp,
                klass=session_klass, label=info.get("label") or "",
                start_txt=start_txt, scope_txt="本班本堂课")
            files.extend(wf)
    except Exception:
        pass

    # ★ 课堂整周期收尾：下发 / 扣分 / 积分全部清掉，教师端回到"等下一次上课选班"。
    #
    # ★ 5.5.0 改了这里的两件事（课改需求："老师设置一次就每次打开保持状态"）：
    #   ① 原来 `set_flag("students_layout","{}")` 把**整份**布局清空，连
    #      "上次看的视图"都没了，老师每堂课都要重新点一次「分组」；
    #      现在由 keep_pref() 清掉本堂的分组与卡片顺序，**保留 view / 自动竞赛**。
    #   ② 原来强制 `set_group_race(False)`；现在按偏好恢复，竞赛开关跟着老师走。
    #      榜数据仍由下面的 clear_points() 清空 —— 开关在、数据空，
    #      学生端显示"竞赛进行中（等待作答）"，不会看到上一堂的排名。
    d.assign_clear()
    _pref = keep_pref()
    d.set_group_race(_pref["autoRace"])
    d.set_group_mode(_pref["autoRace"])
    d.set_goal(None)            # 达标线回到自动，下一堂课重新跟随下发题数
    d.clear_deductions()
    d.clear_points()

    msg = ("已下课：%d 条扣分记录、成绩归档与错题清单已存入「课堂记录」（%s）"
           % (len(arr), stamp))
    if not snap["items"]:
        msg += "（本堂无错题，未生成错题清单）"
    msg += ("。下发、小组竞赛、分组、本堂轮次积分已重置，可开始下一堂课；"
            "学生宠物星/积分、已获得宠物与本机成绩长期保留，不会因下课归档清零。")
    if switched:
        msg += "题库已切换到待生效版本（%s）。" % switched
    return {"ok": True, "data": {"on": False, "count": len(arr),
                                 "files": files, "archive": archived,
                                 "folder": str(folder), "stamp": stamp,
                                 "content_switched": switched,
                                 "message": msg}}
