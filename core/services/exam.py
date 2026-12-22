# -*- coding: utf-8 -*-
"""发卷 / 打开 / 重置 / 判分 的服务层。

原则：**不重写行为，只搬运**。每一步都对着 `src/practice/panel.py` 里的原实现
抄语义，包括那些看起来"多余"的细节：

    · 判分前检查 Office 锁文件（否则读到半截文件会判出错分）；
    · 判分后写本机成绩库，detail 结构与 3.x 完全一致（互认、可导出）；
    · 上报教师端失败**必须静默**——学生端不能因为老师没开而卡住（红线）。

这些细节一旦在 API 层丢掉，界面看着一样，成绩却会少存/错存。
"""
import time

from .. import state as _state

# ★ 操作用时（2026-11 机房反馈："排名按用时全是并列第一""学生端评分后不显示用时、
#   2 分钟满分彩蛋也没了"）。
#   根因：4.0 的判分链路把 3.x 的 ``src.timer`` 整个漏掉了 —— detail 里没有
#   ``seconds``，教师端 reports.seconds 一直是 NULL，排名只能并列；
#   界面也没有用时文案和彩蛋。
#   计时口径与 3.x 完全一致：**点「打开本题」成功那一刻开始**，判分时取 elapsed；
#   重置本题才清零（判完可以反复判分，用时继续累加，3.x 同款）。
_TIMER = None


def _timer():
    global _TIMER
    if _TIMER is None:
        from src import timer as _t
        _TIMER = _t.Timer()
    return _TIMER


def _q(qid: int) -> dict:
    from src import bank
    q = bank.get_question(qid)
    if not q:
        raise LookupError("题目不存在：%s" % qid)
    return q


def _is_choice(q: dict) -> bool:
    return q.get("type") in ("choice", "single", "judge")


# ---------------------------------------------------------------- 报告序列化
# 5.2.0：抽到纯函数模块，教师端集中判分与学生端本地判分共用同一份契约。
from .report import report_dict  # noqa: E402


# ---------------------------------------------------------------- 动作
def open_question(qid: int, task=None) -> dict:
    from src import deploy
    q = _q(qid)
    if _is_choice(q):
        return {"qid": qid, "opened": False,
                "message": "选择题不需要打开素材，直接在题面里作答。"}

    if task is not None:
        task.stage = "正在发卷（把素材拷到练习盘）"
    path = deploy.ensure_deployed(q)

    # ★ 素材缺失要**说清楚**：题库里这题的素材目录没了（拷贝时丢的、或题库本身
    #   不全），打开只会是个空文件夹、判分必然 0 分，学生完全看不出原因。
    #   注意：Windows 题的考场目录**故意是空的**（学生要自己建文件），
    #   所以只判"整个目录在不在"，不判"空不空"。
    try:
        tp = deploy.target_path(q)
    except Exception:
        tp = None
    if tp is not None and not tp.exists():
        return {"qid": qid, "opened": False,
                "message": "素材缺失：题库里找不到这道题的素材（%s）。"
                           "请重新拷贝一份完整题库再做题。"
                           % (q.get("asset_dir") or "未知目录"),
                "target": None,
                "examDir": str(deploy.exam_root(q))}

    if task is not None:
        task.stage = "正在打开素材"
    ok, msg = deploy.open_target(q)
    if ok:
        # ★ 计时从"素材真的打开了"开始（与 3.x panel._open 同口径）。
        #   ★ 2026-11-13：重复点「打开本题」**不重置计时**（start 已改幂等）。
        #     这里只是把素材再用默认程序打开一遍，不是重新发卷；以前会把起点
        #     重置成当前时间，学生「评分 → 再打开 → 关掉 → 再评分」就能上报
        #     2 秒满分，教师端排名/统计全是假数据。重做请走「重置本题」
        #     （reset_question 里 clear(qid) 会同时清作答、成绩与计时）。
        try:
            _timer().start(qid)
        except Exception:
            pass
    return {
        "qid": qid,
        "opened": bool(ok),
        # ★ 成功时不回显完整路径：这一行只有约 300px 宽，路径一长就把底部
        #   三个按钮挤到折行（截图里「打开本题」变成两行）。路径单独放在
        #   target 字段里，前端放进 title 悬停可查。
        "message": msg if not ok else "已用系统默认程序打开本题",
        "target": str(path) if path else None,
        "examDir": str(deploy.exam_root(q)),
    }


def reset_question(qid: int) -> dict:
    from src import deploy, store
    q = _q(qid)
    deploy.reset(q)
    n = store.clear_question(qid)
    # 重置 = 重新做 → 计时清零（3.x：重置后重新点「打开本题」才开始计时）
    try:
        _timer().clear(qid)
    except Exception:
        pass
    return {"qid": qid, "cleared": int(n or 0),
            "message": "已重置本题作答与成绩，可重新作答。"
                       + ("（清除 %d 条记录）" % n if n else "")}


def _opt_key(o) -> str:
    if isinstance(o, (tuple, list)):
        return str(o[0] if o else "")
    if isinstance(o, dict):
        return str(o.get("key", ""))
    return str(o)


def _opt_text(o) -> str:
    if isinstance(o, (tuple, list)):
        return str(o[1]) if len(o) > 1 else ""
    if isinstance(o, dict):
        return str(o.get("text", ""))
    return str(o)


def _grade_choice(q: dict, answer: str) -> dict:
    """单选 / 判断题判分（与 3.x panel._submit_choice 同口径）。

    与实操题的区别：没有"打开素材"这一步，答案由前端提交（选项代号），
    判完当场给对错 + 你的答案 / 正确答案，并记一次成绩。
    """
    from src import store
    from src.checker import grade_question

    sel = (answer or "").strip()
    if not sel:
        return {
            "qid": int(q.get("id") or 0),
            "subject": q.get("type"),
            "total": float(q.get("pnt") or 0),
            "got": 0.0,
            "percent": 0.0,
            "steps": [],
            "unimplemented": [],
            "error": "请先选择一个答案，再点「提交并判分」。",
            "errorCode": "NO_ANSWER",
        }

    rep = grade_question(q, selected=sel)
    # choice 字段由 report_dict 统一产出（与教师端集中判分同一份口径）
    out = report_dict(rep, q, sel)
    # 记分：detail 与 3.x ChoiceDialog 一致（answer / correct），导出记录可互认
    try:
        store.save(q["id"], q.get("type"), rep.got, rep.total,
                   {"answer": sel.upper(), "correct": out["choice"]["right"]})
    except Exception:
        pass
    return out


def run_grade(qid: int, task=None, answer: str = "", used_hint: bool = False) -> dict:
    """执行判分（在任务线程里跑）。

    返回值就是前端要的报告；`task` 只用来更新阶段文案。
    ``used_hint``：学生本题是否打开过提示卡；用过则不触发彩蛋、不计彩蛋星。
    """
    from src import deploy, store
    from src.checker import grade_question
    from src import report_view

    q = _q(qid)

    # 选择题 / 判断题：没有素材、答案由前端提交，直接判（3.x panel._submit_choice）
    if _is_choice(q):
        if task is not None:
            task.stage = "正在判定答案"
        return _grade_choice(q, answer)

    if task is not None:
        task.stage = "检查文档是否已关闭"

    # ★ 与 panel.judge 一致：文档还开着就别判，否则读到半截文件
    if deploy.is_locked(q):
        return {
            "qid": qid,
            "error": "检测到 Office 锁文件，文档可能仍在编辑中。\n"
                     "请在 Office/WPS 中保存并关闭文档后再判分。",
            "errorCode": "DOC_LOCKED",
            "subject": q.get("type"),
            "total": float(q.get("pnt") or 0),
            "got": 0.0,
            "percent": 0.0,
            "steps": [],
            "unimplemented": [],
        }

    if task is not None:
        task.stage = "准备素材与判定环境"
    deploy.ensure_deployed(q)
    tp = deploy.target_path(q)
    op = deploy.original_path(q)
    root = str(deploy.judge_root(q)) if q.get("type") in ("win", "net") else None

    if task is not None:
        task.stage = "正在逐条判定评分点"
    rep = grade_question(
        q,
        str(tp) if tp else None,
        str(op) if op and op.exists() else None,
        root=root,
    )

    out = report_dict(rep, q)

    # ★ 用时（与 3.x panel._do_judge 同口径）：detail["seconds"] 进本机成绩库与
    #   教师端 reports.seconds（排名「用时」维度就靠它）；同时把文案/彩蛋带给界面。
    sec = None
    try:
        sec = _timer().elapsed(qid)
    except Exception:
        sec = None
    if sec is not None:
        from src import timer as _tmod
        full = rep.total > 0 and rep.got >= rep.total - 1e-6
        out["seconds"] = int(round(sec))
        out["timeText"] = _tmod.fmt(sec)
        try:
            # 2026-11-12：结构化 {title,text,kind}；前端按 kind 判彩蛋，
            # 不再靠标题字符串，也不再丢弃「满分超时 / 没满分」两态文案。
            # 用过提示卡（used_hint）不触发彩蛋：allow_egg=False，降级 full。
            r = _tmod.result_text(sec, full, allow_egg=not used_hint)
        except Exception:
            r = None
        if r:
            out["result"] = r

    # 写本机成绩库：detail 结构与 3.x 一致，保证记录可互认、可导出
    try:
        failed, failed_items = report_view.failed_of(rep)
        detail = {
            "failed_ops": failed,
            "failed_items": failed_items,
            "qtitle": report_view.qtitle(q),
            "used_hint": bool(used_hint),
        }
        if sec is not None:
            detail["seconds"] = int(round(sec))
        store.save(qid, q.get("type"), rep.got, rep.total, detail)
    except Exception:
        import traceback
        traceback.print_exc()

    # 上报教师端：后台线程 + 失败留痕（学生端不能因老师没开而卡住）
    # 2026-11-12 加固：reporter 自己会落盘待发并等 ack；这里只在连
    # reporter 都失败时补一条日志，避免「判分成功但成绩无影无踪」无从查起。
    # ★ 2026-11-13 离线版：成绩只进本机库，不写 pending_reports.json、
    #   也不向任何教师机发包。store.save() 在上面已经独立完成，判分不受影响。
    if not _state.STATE.offline:
        try:
            from src import reporter
            reporter.report(qid, q.get("type"), rep.got, rep.total, detail)
        except Exception as e:
            try:
                from src import diaglog
                diaglog.log("report_call_failed", "qid=%s err=%r" % (qid, e))
            except Exception:
                pass

    return out


def recent_records(limit: int = 8) -> dict:
    from src import store
    rows = store.history(limit=limit)
    best = store.best_scores()
    # ★ store.history 返回的是整行元组 (qid, subject, score, total, ts)，
    #   不是 dict —— 用 .get 会抛 AttributeError，接口静默返回空列表。
    items = []
    for r in rows or []:
        try:
            qid, subject, score, total, ts = r[0], r[1], r[2], r[3], r[4]
        except Exception:
            qid, subject, score, total, ts = 0, "", 0, 0, 0
        items.append({
            "qid": int(qid or 0),
            "subject": subject or "",
            "score": float(score or 0),
            "total": float(total or 0),
            "ts": int(ts or 0),
        })
    return {
        "count": int(store.count() or 0),
        "items": items,
        "best": {str(k): round(float(v) * 100) for k, v in (best or {}).items()},
    }


def wrong_book(limit: int = 200) -> dict:
    """离线版 2.0：错题本（历史最高得分率 < 100% 的题）。

    数据层在 `src/store.py:wrong_book`，这里只把元组翻译成前端字段，
    口径与「最近记录」一致：score/total 是**最近一次**，best 是历史最高得分率。
    """
    from src import store
    rows = store.wrong_book(limit=limit)
    items = []
    for r in rows or []:
        try:
            qid, last_ts, tries, best, subject, score, total = r[0], r[1], r[2], r[3], r[4], r[5], r[6]
        except Exception:
            continue
        items.append({
            "qid": int(qid or 0),
            "subject": subject or "",
            "tries": int(tries or 0),
            "best": round(float(best or 0) * 100),
            "score": float(score or 0),
            "total": float(total or 0),
            "ts": int(last_ts or 0),
        })
    return {"count": len(items), "items": items}
