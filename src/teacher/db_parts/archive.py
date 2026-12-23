# -*- coding: utf-8 -*-
"""TeacherDB · archive 域。

由 src/teacher/db.py 拆分而来；首个参数 _db 是 TeacherDB 实例。
"""
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

from .base import CALL_KEEP, INDEXES, SCHEMA, UNSORTED_SUB, _DAY, _day_range


__all__ = ("_archive_lessons_locked", "_migrate_v500", "archive_all", "archive_history", "export_records", "import_records")


def _archive_lessons_locked(_db, reps, ts, label, source_archive_id=None):
    """5.0.0：把本堂 reports 复制进 lessons + lesson_reports。

    调用方必须持有 _db._lock 且处于写事务中；同一节课的 goal 从 flags 取。
    姓名按 identity_map(verified=1) 落 canonical，模块按 kpoint_map 落快照，
    rid 唯一索引保证补发重复上报不会在长期表里翻倍。
    """
    idm = {}
    for raw, canon in _db.con.execute(
            "SELECT raw_name, canonical_name FROM identity_map "
            "WHERE verified=1"):
        idm[raw] = canon or raw
    mm = {}
    for lbl, subj, mod in _db.con.execute(
            "SELECT label, COALESCE(subject,''), module FROM kpoint_map WHERE enabled=1"):
        mm[(lbl, (subj or "").strip().lower())] = mod or lbl
    from src.kpoint_seed import resolve_module
    klass = ""
    for r in reps:
        k = str(r.get("klass") or "").strip()
        if k:
            klass = k
            break
    try:
        row = _db.con.execute(
            "SELECT value FROM flags WHERE name='goal'").fetchone()
        goal = int(row[0]) if row and (row[0] or "").strip() else 0
    except Exception:
        goal = 0
    # ★ 7.2.0：课堂起止时间按明细的真实 ts 推导，不再一律 ended=started=归档时刻。
    #   7.1.0 课堂里老师没点「开始上课」就下课，于是每条课堂记录都显示 0 秒、
    #   明细时间（13:55–14:40）反而早于课堂开始时间（14:41），学情时间轴全乱。
    try:
        tss = [int(r.get("ts") or 0) for r in reps if int(r.get("ts") or 0) > 0]
    except Exception:                                        # noqa: BLE001
        tss = []
    started = min(tss) if tss else ts
    if started > ts:            # 明细时间戳比归档还晚（时钟回拨），以归档为准
        started = ts
    lid = _db.con.execute(
        "INSERT INTO lessons(klass,label,started_at,ended_at,goal,"
        "source_archive_id,created_at) VALUES(?,?,?,?,?,?,?)",
        (klass, label or "", started, ts, goal, source_archive_id, ts)).lastrowid
    for r in reps:
        raw = str(r.get("student") or "").strip()
        if not raw:
            continue
        mods = []
        subj = r.get("subject") or ""
        try:
            for d in json.loads(r.get("failed_items") or "[]"):
                if isinstance(d, dict):
                    lb = (d.get("label") or d.get("op") or "").strip()
                    if lb:
                        mods.append(resolve_module(mm, lb, subj) or lb)
        except Exception:
            pass
        hint = json.dumps(sorted(set(mods)), ensure_ascii=False) if mods else ""
        _db.con.execute(
            "INSERT OR IGNORE INTO lesson_reports("
            "lesson_id,klass,student_raw,student,qid,subject,score,total,"
            "seconds,ts,client_ts,failed_items,failed_ops,module_hint,rid,used_hint,"
            "qtitle) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (lid, str(r.get("klass") or klass), raw, idm.get(raw, raw),
             int(r.get("qid") or 0), r.get("subject") or "",
             r.get("score") or 0, r.get("total") or 0,
             r.get("seconds") or 0, int(r.get("ts") or ts),
             r.get("client_ts") or 0, r.get("failed_items") or "",
             r.get("failed_ops") or "", hint, r.get("rid") or None,
             1 if r.get("used_hint") else 0, r.get("qtitle") or ""))
    return lid


def _migrate_v500(_db):
    """5.0.0 首次启动：把老 archives.data 里的历史明细展开到长期表。

    幂等：按 archive id 与 lessons.source_archive_id 比对，只处理未迁的。
    ★ 不能靠 flags("migration_v500")=done 提前 return —— 首次建库时
    archives 还是空的，若那时写了 done，之后从备份恢复进来的旧归档
    就永远不会迁。done 只作为可观测标记，不参与跳过判断。
    失败只记日志、不阻断启动，下次启动会重试。
    """
    try:
        migrated = {r[0] for r in _db.con.execute(
            "SELECT source_archive_id FROM lessons "
            "WHERE source_archive_id IS NOT NULL")}
        archives = _db.con.execute(
            "SELECT id, ts, label, data FROM archives ORDER BY ts ASC"
        ).fetchall()
        pending = [a for a in archives if a[0] not in migrated]
        if not pending:
            return
        n_lesson = n_row = 0
        for aid, ats, alabel, blob in pending:
            try:
                obj = json.loads(blob or "{}")
                reps = obj.get("reports") or []
                if not isinstance(reps, list) or not reps:
                    # 空归档也记一条 lesson，避免下次重跑
                    _db.con.execute(
                        "INSERT OR IGNORE INTO lessons("
                        "klass,label,started_at,ended_at,source_archive_id,created_at) "
                        "VALUES('',?,?,?,?,?)",
                        (alabel or "", ats, ats, aid, ats))
                    n_lesson += 1
                    continue
                reps = [r for r in reps if isinstance(r, dict)]
                _db._archive_lessons_locked(
                    reps, int(ats or 0), alabel or "", source_archive_id=aid)
                n_lesson += 1
                n_row += len(reps)
            except Exception as e:
                logging.getLogger("xk.core").warning(
                    "5.0.0 迁移 archive#%s 失败：%r", aid, e)
        _db.con.execute(
            "INSERT OR REPLACE INTO flags(name,value) VALUES('migration_v500','done')")
        _db.con.commit()
        if n_lesson:
            logging.getLogger("xk.core").info(
                "5.0.0 学情历史迁移完成：%d 堂课 / %d 条明细", n_lesson, n_row)
    except Exception as e:
        logging.getLogger("xk.core").warning("5.0.0 学情历史迁移未执行：%r", e)


def archive_all(_db, label="", folder=None, filename=None, extra=None,
                klass=""):
    """归档当前全部数据：成绩(reports) + 在线(seen) + 呼叫(calls) 一并封存。

    返回 ``(reports, seen, calls, 落盘文件 或 None)``。

    ``label`` 是老师给这次归档起的名字（会写进库、也用作文件名）；
    ``folder`` 是老师选的存放位置，不给就用 :func:`paths.archive_dir`；
    ``filename`` 由调用方指定（4.3.1 下课归档要求「时间_班级_节次_序号」
    统一命名，与扣分 JSON 成对放进安装目录下的固定文件夹）；
    ``extra`` 是额外写进 JSON 的元数据（上课/下课时间、课堂摘要等）；
    ``klass`` 只封存并清空这个班的 ``seen`` 行，留空＝整表（老行为）。

    ★ 为什么 ``seen`` 要按班过滤：``seen`` 是"学生机上报在线"写的，课前开机、
      课间乱点、上节课留下的机位都会在表里；整表封存会让这份归档的
      "签到人次"虚高，也会把别班的机位算进本堂。成绩 ``reports`` 由作答产生、
      只可能是本堂的，仍整表封存。

    做法：先把三张表的行原样序列化成 JSON，存进 ``archives`` 表，并额外写一个
    带时间戳的 JSON 文件到成绩库同目录的 ``归档/`` 下（便于老师拷贝/打印）；
    再从活动表 DELETE。活动表一清空，所有汇总查询天然返回空 ——
    界面立刻干净，无需在每个视图里逐个加"排除归档"的过滤，杜绝漏网。
    """
    k = str(klass or "").strip()
    with _db._lock:
        rc = [d[0] for d in _db.con.execute("SELECT * FROM reports").description]
        sc = [d[0] for d in _db.con.execute("SELECT * FROM seen").description]
        cc = [d[0] for d in _db.con.execute("SELECT * FROM calls").description]
        reps = [dict(zip(rc, r)) for r in
                _db.con.execute("SELECT * FROM reports").fetchall()]
        # ★ 演示记录（教师机本机演示，demo=1）不进长期学情、归档 JSON 与错题榜：
        #   与活动表默认查询 COALESCE(demo,0)=0 口径一致；缺 demo 列的老库按 0 处理。
        reps = [r for r in reps if not int(r.get("demo") or 0)]
        seens_raw = [dict(zip(sc, r)) for r in
                     _db.con.execute("SELECT * FROM seen").fetchall()]
        # 只收本班：别班的在线行不进这份归档，也不删（留着给它们自己的课堂）
        seens = [r for r in seens_raw
                 if not k or str(r.get("klass") or "").strip() == k]
        call_rows = [dict(zip(cc, r)) for r in
                     _db.con.execute("SELECT * FROM calls").fetchall()]
        # ★ 7.2.1：归档**带上名单与座位**。
        #   2026-12-23 事故里 roster/seat_log 一整张表没了（AppData 被还原），
        #   版档案里却只有成绩，谁在这个班、坐哪都还原不出来。
        #   名单是配置，每节课一份会让 JSON 大约多 30KB —— 换的正是"整库丢了
        #   还能从归档里把名单抄回来"。
        rcol = [d[0] for d in _db.con.execute("SELECT * FROM roster").description]
        roster_rows = [dict(zip(rcol, r)) for r in
                       _db.con.execute("SELECT * FROM roster").fetchall()]
        roster_rows = [r for r in roster_rows
                       if not k or str(r.get("klass") or "").strip() == k]
        scol = [d[0] for d in _db.con.execute("SELECT * FROM seat_log").description]
        seat_rows = [dict(zip(scol, r)) for r in
                     _db.con.execute("SELECT * FROM seat_log").fetchall()]
        seat_rows = [r for r in seat_rows
                     if not k or str(r.get("klass") or "").strip() == k]
        blob = json.dumps(
            {"reports": reps, "seen": seens, "calls": call_rows,
             "roster": roster_rows, "seat_log": seat_rows},
            ensure_ascii=False)
        ts = int(time.time())
        # ★ 5.0.0：先把本堂明细复制进长期表（lessons + lesson_reports），
        #   与 archives 写在同一个事务里 —— 任何一步失败整体回滚，
        #   绝不出现「归档写了但长期明细没写」的断链。
        # ★ 7.2.0：次序反过来 —— 先落 archives 拿到 id，再带着 source_archive_id
        #   建 lesson。原来先建 lesson（source=None）再插 archives，于是下次启动
        #   _migrate_v500 认为这条归档"还没迁过"，又建一条 lesson（source=1、0 条明细），
        #   一次下课出现两条课堂记录，明细还挂在没出处的那一条上。
        aid = _db.con.execute(
            "INSERT INTO archives(ts,label,reports,seen,calls,data) "
            "VALUES(?,?,?,?,?,?)",
            (ts, label or "", len(reps), len(seens), len(call_rows), blob)).lastrowid
        _db._archive_lessons_locked(reps, ts, label or "", source_archive_id=aid)
        _db.con.commit()
    # 文件落地：写到老师选的文件夹，文件名带他起的名字。失败不阻断归档。
    saved = None
    try:
        # ★ 2026-12-18 修：db.py 拆成 db_parts 后这里还写着 `from . import paths`，
        #   而 paths.py 在上一层（src/teacher/paths.py）—— 每份归档都走进
        #   ImportError，再被下面的 except 吞掉，于是"库里有归档、文件夹里没有文件"。
        from .. import paths
        d = Path(str(folder)) if folder else paths.archive_dir()
        d = Path(d)
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(ts))
        fname = filename or (
            "%s-%s.json" % (paths.safe_name(label) or "归档", stamp))
        f = d / paths.safe_name(fname)
        payload = {"ts": ts, "label": label or "", "reports": reps,
                   "seen": seens, "calls": call_rows,
                   "roster": roster_rows, "seat_log": seat_rows}
        if isinstance(extra, dict):
            payload.update(extra)
        f.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8")
        saved = f
    except Exception:                                        # noqa: BLE001
        # 落盘失败不阻断归档（库内 archives 才是权威），但必须留痕，
        # 否则"没有文件"会像功能缺失一样无声无息。
        logging.getLogger("xk.archive").exception(
            "归档 %s 写文件失败（folder=%r）", label or "-", folder)
    with _db._lock:
        _db.con.execute("DELETE FROM reports")
        if k:
            _db.con.execute("DELETE FROM seen WHERE klass=?", (k,))
        else:
            _db.con.execute("DELETE FROM seen")
        _db.con.execute("DELETE FROM calls")
        _db.con.commit()
    _db._cache_drop()      # 活动表清空 → 班级/日期/题号清单全要重算
    return (len(reps), len(seens), len(call_rows), saved)


def archive_history(_db):
    """归档区概览：``(次数, 最近一次时间戳, 累计成绩条数)``。界面据此提示。"""
    try:
        row = _db.q.execute(
            "SELECT COUNT(*), MAX(ts), COALESCE(SUM(reports),0) "
            "FROM archives").fetchone()
        return (row[0] or 0, row[1] or 0, row[2] or 0)
    except Exception:
        return (0, 0, 0)


def export_records(_db, path):
    """把当前全部成绩记录（reports）导出为 JSON 备份，返回导出的条数。

    备份是**可读 JSON**（不是二进制），老师能用记事本打开核对，
    也能只取其中一部分另存。
    """
    cur = _db.q.execute("SELECT * FROM reports")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    obj = {"kind": "xkteacher-records", "version": 1,
           "exported_at": int(time.time()),
           "columns": cols, "records": rows}
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return len(rows)


def import_records(_db, path, mode="merge"):
    """从 JSON 备份导入成绩记录，返回 ``(导入条数, 说明)``。

    mode：

    · ``merge``   追加（保留本机现有记录）—— 换机 / 重装恢复用这个；
    · ``replace`` 先清空 reports 再导入 —— 想让库与备份完全一致时用。

    **刻意不去重**：同一名学生同一道题可能真的交了两次（重做后再判一次），
    去重会把真实记录抹掉；代价是重复导入会翻倍，所以界面上明确提示。

    兼容性：老库的列可能比新库少（例如 ``demo`` 列是后来 ALTER 加上的），
    这里按**目标库实际存在的列**取交集，两边缺的列自动跳过，不会报错。
    """
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("这不是教师端记录备份文件")
    # ★ 两种格式都要认：
    #   · 导出备份：{"columns":[...], "records":[[值…], …]}  行是**列表**
    #   · 归档文件：{"ts":…, "label":…, "reports":[{…}, …]}  行是**字典**
    #   归档后要能把历史数据导回来（老师就是这么用的），不认归档格式的话
    #   导回来会直接报"不是备份文件"。
    cols = obj.get("columns")
    if isinstance(obj.get("records"), list):
        rows = obj["records"]
    elif isinstance(obj.get("reports"), list):
        rows = obj["reports"]
        cols = None            # 字典行自己带列名
    else:
        raise ValueError("这不是教师端记录备份文件（里面没有记录）")
    if not rows:
        return (0, "这个文件里没有记录")
    # 目标库现在的列；排除自增主键 id，让它重新分配，避免撞已有的 id
    here = [r[1] for r in
            _db.con.execute("PRAGMA table_info(reports)").fetchall()]
    here = [c for c in here if c != "id"]
    with _db._lock:
        if mode == "replace":
            _db.con.execute("DELETE FROM reports")
        cols = [c for c in (obj.get("columns") or list(rows[0].keys()))
                if c in here]
        if not cols:
            raise ValueError("备份里的列与本库对不上，无法导入")
        sql = ("INSERT INTO reports(%s) VALUES(%s)"
               % (",".join(cols), ",".join("?" * len(cols))))
        n = 0
        for r in rows:
            _db.con.execute(sql, [r.get(c) for c in cols])
            n += 1
        _db.con.commit()
    _db._cache_drop()      # 导进来的可能是别的班/别的日期
    if mode == "replace":
        return (n, "已覆盖导入 %d 条记录（原有记录已清空）" % n)
    return (n, "已导入 %d 条记录" % n)
