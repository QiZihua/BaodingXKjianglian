# -*- coding: utf-8 -*-
"""TeacherDB · roster 域。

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


__all__ = ("roster", "klass_book", "remember_klass", "forget_klass", "classes", "roster_strict", "roster_set_strict", "roster_rows", "roster_counts", "roster_has", "roster_check", "seat_of_student", "canonical_student", "poll_identity", "_roster_next_seq", "roster_add", "roster_update", "roster_delete", "roster_import", "roster_undo", "roster_clear", "roster_orphans", "roster_history", "_roster_touch", "roster_ver")


def roster(_db, sk=None, since=0, klass=None, day=None):
    """本堂在座名单 ``[{klass, student, host, ip, seat, answered, level}]``。

    课中强制「本班 + 上课之后」；未上课时退回 students() 按当前筛选的名单
    （前端会明确标注「按当前筛选」，不会假装是本堂数据）。
    """
    if since:
        sql = ("SELECT COALESCE(klass,''), student, COALESCE(host,''), "
               "COALESCE(ip,''), MAX(last_seen) FROM seen WHERE 1=1")
        args = []
        if sk:
            sql += " AND klass=?"
            args.append(sk)
        sql += " AND last_seen>=?"
        args.append(int(since))
        sql += " GROUP BY 1,2"
        try:
            rows = _db.q.execute(sql, args).fetchall()
        except Exception:
            rows = []
    else:
        rows = [(r[0], r[1], r[2], r[3], r[4])
                for r in _db.students(None, False, klass, day)]
    g = _db.goal_state()["goal"] if since else 0
    ans = _db.answered_map(sk, since)
    out = []
    for (k, stu, host, ip, _ts) in rows:
        if not stu:
            continue
        n = int(ans.get((k, stu), 0))
        level = "ok" if not g or n >= g else ("zero" if n == 0 else "below")
        seat, _seat_src = _db.seat_of_student(k, stu, ip)
        out.append({"klass": k, "student": stu, "host": host or "",
                    "ip": ip or "", "seat": seat,
                    "answered": n, "goal": g, "level": level})
    out.sort(key=lambda r: (r["seat"] if r["seat"] is not None else 999,
                            r["student"]))
    return out


def klass_book(_db):
    """老师用过的班级名（最近用排最前）。

    ★ 为什么必须有这份名单：:meth:`classes` 原本只读 reports / seen 里
      「出现过的班级」，可下课归档会 ``DELETE FROM reports/seen/calls``
      —— 于是**每堂课上课前**（恰恰是要点「上课」选班的时候）班级下拉
      必然是空的。班级名单属于老师的**配置**，不属于成绩数据，必须独立
      保存，且不受下课归档 / 清空数据影响。
    """
    try:
        v = json.loads(_db.get_flag(_db.KLASS_BOOK_KEY) or "[]")
        if not isinstance(v, list):
            return []
        return [str(x).strip() for x in v if str(x).strip()][:40]
    except Exception:
        return []


def remember_klass(_db, name):
    """记住一次上课用的班级名：去重、最近用排最前、最多留 40 个。"""
    s = str(name or "").strip()[:40]
    book = _db.klass_book()
    if s:
        book = [x for x in book if x != s]
        book.insert(0, s)
        book = book[:40]
        _db.set_flag(_db.KLASS_BOOK_KEY,
                      json.dumps(book, ensure_ascii=False))
    # classes() 有 900 秒缓存，可能还存着「空名单」—— 必须立即作废，
    # 否则老师刚上完课，下一次打开弹窗还是没有候选班级。
    with _db._cache_lock:
        for k in [k for k in _db._cache if k and k[0] == "classes"]:
            _db._cache.pop(k, None)
        _db._known["classes"] = set(book)
    return book


def forget_klass(_db, name):
    """从班级簿移除（输错名字时用）；不影响成绩表里已有的班级。"""
    s = str(name or "").strip()
    book = [x for x in _db.klass_book() if x != s]
    _db.set_flag(_db.KLASS_BOOK_KEY,
                  json.dumps(book, ensure_ascii=False))
    with _db._cache_lock:
        for k in [k for k in _db._cache if k and k[0] == "classes"]:
            _db._cache.pop(k, None)
        _db._known["classes"] = None
    return book


def classes(_db):
    """班级清单：老师用过的班级簿 + 成绩库里出现过的班级。

    ★ 4.3.2：班级簿排在前面（最近用优先），成绩库里的新班级追加在后。
      这样上课前即使库是空的，下拉也有老师上次用过的班级可选。
    """
    key = ("classes",)
    hit = _db._cache_get(key)
    if hit is not None:
        return list(hit)
    # ★ 7.2.1 并源：v_reports = 活动表 ∪ 历史明细。只查 reports 的话，
    #   下课后归档清空活动表，班级下拉就只剩班级簿里手记的那几个。
    rows = _db.q.execute(
        "SELECT DISTINCT klass FROM seen WHERE COALESCE(klass,'')<>''"
        " UNION SELECT DISTINCT klass FROM v_reports"
        " WHERE COALESCE(klass,'')<>'' ORDER BY 1").fetchall()
    from_data = [r[0] for r in rows if r[0]]
    out = _db.klass_book()
    seen = set(out)
    out += [k for k in from_data if k not in seen]
    with _db._cache_lock:
        _db._known["classes"] = set(out)
    _db._cache_set(key, out, 900.0)
    return list(out)


def roster_strict(_db) -> bool:
    """「不在名单就不让登记」是否开启（默认开）。

    ★ 关掉的场景：借班上课、临时听课、名单还没整理好。关掉后学生端一律放行，
      教师端仍然会标「未在名单」，只是不拦人。
    """
    return (_db.get_flag(_db.ROSTER_STRICT_KEY) or "1") != "0"


def roster_set_strict(_db, on: bool):
    _db.set_flag(_db.ROSTER_STRICT_KEY, "1" if on else "0")


def roster_rows(_db, klass=None):
    """名单明细（按班级、姓名排序；含 seq 与状态）。"""
    sql = ("SELECT id, klass, student, seq, seat, source, batch, updated_at "
           "FROM roster")
    args = []
    if klass:
        sql += " WHERE klass=?"
        args.append(klass)
    sql += " ORDER BY klass, student, seq"
    return [{"id": r[0], "klass": r[1], "student": r[2], "seq": r[3],
             "seat": r[4] or "", "source": r[5] or "", "batch": r[6] or "",
             "updated_at": r[7] or 0}
            for r in _db.q.execute(sql, args).fetchall()]


def roster_counts(_db, klass=None):
    """{班级: 人数}，给班级下拉显示用。"""
    sql = "SELECT klass, COUNT(*) FROM roster"
    args = []
    if klass:
        sql += " WHERE klass=?"
        args.append(klass)
    sql += " GROUP BY klass ORDER BY klass"
    return {r[0]: r[1] for r in _db.q.execute(sql, args).fetchall()}


def roster_has(_db, klass, student) -> bool:
    r = _db.q.execute(
        "SELECT 1 FROM roster WHERE klass=? AND student=? LIMIT 1",
        (klass, student)).fetchone()
    return bool(r)


def roster_check(_db, klass, student) -> str:
    """学生端登记校验：``ok`` / ``unknown`` / ``no_roster``。

    ★ ``no_roster``（该班一个人都没录）与 ``unknown``（有这个班、但没这个人）
      必须分开：前者是"老师还没导入"，学生端应**降级放行**；后者才是"名字错了"。
    """
    k = str(klass or "").strip()
    n = str(student or "").strip()
    if not k or not n:
        return "unknown"
    try:
        cnt = _db.q.execute(
            "SELECT COUNT(*) FROM roster WHERE klass=?", (k,)).fetchone()[0]
    except Exception:
        return "no_roster"
    if not cnt:
        return "no_roster"
    return "ok" if _db.roster_has(k, n) else "unknown"


def _roster_next_seq(_db, klass, student) -> int:
    """同班同名已存在几个 → 下一个 seq。"""
    r = _db.q.execute(
        "SELECT COUNT(*) FROM roster WHERE klass=? AND student=?",
        (klass, student)).fetchone()
    return int(r[0] or 0)


def roster_add(_db, klass, student, seat="", source="manual",
               batch=None) -> str:
    """加一个人；已存在（同班同名）就返回 ``exists``，不重复占位。"""
    k = str(klass or "").strip()
    n = str(student or "").strip()
    if not k or not n:
        return "invalid"
    if _db.roster_has(k, n):
        return "exists"
    seq = _db._roster_next_seq(k, n)
    _db.con.execute(
        "INSERT OR IGNORE INTO roster"
        "(klass, student, seq, seat, source, batch, updated_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (k, n, seq, str(seat or "").strip(), source, batch or "",
         int(time.time())))
    _db.con.commit()
    _db._roster_touch()
    return "added"


def roster_update(_db, rid, klass, student, seat="") -> bool:
    """按 id 改一行（改名 / 换班 / 改机号）。改重了（同班同名）则拒绝。"""
    k = str(klass or "").strip()
    n = str(student or "").strip()
    if not k or not n:
        return False
    dup = _db.q.execute(
        "SELECT id FROM roster WHERE klass=? AND student=? AND id<>? LIMIT 1",
        (k, n, int(rid))).fetchone()
    if dup:
        return False
    _db.con.execute(
        "UPDATE roster SET klass=?, student=?, seat=?, updated_at=? WHERE id=?",
        (k, n, str(seat or "").strip(), int(time.time()), int(rid)))
    _db.con.commit()
    _db._roster_touch()
    return True


def roster_delete(_db, rid) -> bool:
    cur = _db.con.execute("DELETE FROM roster WHERE id=?", (int(rid),))
    _db.con.commit()
    _db._roster_touch()
    return bool(cur.rowcount)


def roster_import(_db, rows, source="paste", batch=None):
    """批量导入：``rows`` = [(班级, 姓名, 机号)] 原始文本。

    返回 ``{"added": n, "exists": n, "invalid": [{"klass","student","why"}]}``。
    格式校验走 ``src/validate.py``（与学生端同一套规则），
    **不合格的行不静默丢弃**，逐条回给界面标红。
    """
    # ★ 7.2.0：这是 db_parts 包的子模块，validate 在 src/ 下，要三层点。
    #   原来写成 `from .. import validate`（= src.teacher），导入名单必炸
    #   ImportError → 路由 500 → 前端显示"内核未连接"，7.1.0 课堂就是这么坏的。
    from ... import validate
    added = exists = 0
    invalid = []
    for raw_k, raw_n, raw_seat in rows:
        ok, k, n, tip = validate.check_identity(raw_k, raw_n)
        if not ok:
            invalid.append({"klass": str(raw_k or "").strip(),
                            "student": str(raw_n or "").strip(),
                            "why": tip or "格式不合规"})
            continue
        r = _db.roster_add(k, n, raw_seat or "", source, batch)
        if r == "added":
            added += 1
        elif r == "exists":
            exists += 1
    return {"added": added, "exists": exists, "invalid": invalid}


def roster_undo(_db, batch) -> int:
    """撤销一次导入（按批次号删除）。返回删除行数。"""
    if not batch:
        return 0
    cur = _db.con.execute("DELETE FROM roster WHERE batch=?", (str(batch),))
    _db.con.commit()
    _db._roster_touch()
    return int(cur.rowcount or 0)


def roster_clear(_db, klass=None, expect=None, operator="teacher",
                 backup=True) -> dict:
    """一键清空名单（下学期换学生用）。``klass`` 为空＝清空全部班级。

    ★ 防误触的三重保险（2026-12-23 用户明确要求「记住上操作保险，
      别误触生效全删了」）：
      1. **数量对账**：调用方必须把"我现在看到几个人"作为 ``expect`` 传进来。
         和库里实际条数不一致就整单拒绝，一个人都不删 ——
         避免"界面显示 A 班 53 人、库里其实是 A+B 两个班"这种清错。
      2. **先备份再删**：要删的行原样导出成 JSON，落在数据目录的
         ``名单备份/roster-时间[-班级].json``，删错了能照着回填。
         备份失败就**不删**（宁可这次清不掉，也不能删了没退路）。
      3. **留审计**：写一条 ``roster_clear_last`` 标记（谁/何时/哪个班/几条/
         备份在哪），数据维护页和诊断包里都查得到。

    返回 ``{"ok", "removed", "backup", "klass", "actual", "reason"}``；
    ``reason`` 非空表示没清（COUNT_MISMATCH / BACKUP_FAILED）。
    """
    k = str(klass or "").strip()
    where = " WHERE klass=?" if k else ""
    args = (k,) if k else ()
    rows = _db.con.execute(
        "SELECT id,klass,student,seq,seat,source,batch,updated_at FROM roster"
        + where + " ORDER BY klass, seq, student", args).fetchall()
    n = len(rows)
    try:
        exp = int(expect) if expect is not None else None
    except (TypeError, ValueError):
        exp = None
    if exp is not None and exp != n:
        return {"ok": False, "removed": 0, "backup": "", "klass": k,
                "actual": n, "reason": "COUNT_MISMATCH"}
    if n == 0:
        return {"ok": True, "removed": 0, "backup": "", "klass": k,
                "actual": 0, "reason": ""}

    path = ""
    if backup:
        try:
            from .. import paths as _paths
            # ★ 备份目录跟着库走（与 data_maintenance._backup_dir 同一口径）：
            #   以前写死 user_dir()，测试拿临时库跑时备份会落进老师的真实目录。
            base = None
            p = getattr(_db, "path", None)
            if p:
                try:
                    base = Path(str(p)).resolve().parent
                except Exception:  # noqa: BLE001
                    base = None
            d = (base or _paths.user_dir()) / "名单备份"
            d.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            f = d / ("roster-%s%s.json" % (stamp, ("-" + k) if k else ""))
            obj = {"ts": int(time.time()), "klass": k, "operator": operator,
                   "columns": ["id", "klass", "student", "seq", "seat",
                               "source", "batch", "updated_at"],
                   "rows": [list(r) for r in rows]}
            f.write_text(json.dumps(obj, ensure_ascii=False, indent=1),
                         encoding="utf-8")
            path = str(f)
        except Exception as e:  # noqa: BLE001
            logging.getLogger("xk.core").warning("清空名单：备份失败 %r", e)
            return {"ok": False, "removed": 0, "backup": "", "klass": k,
                    "actual": n, "reason": "BACKUP_FAILED"}

    with _db._lock:
        cur = _db.con.execute("DELETE FROM roster" + where, args)
        removed = int(cur.rowcount or 0)
        audit = {"ts": int(time.time()), "klass": k, "removed": removed,
                 "backup": path, "operator": operator}
        try:
            _db.con.execute(
                "INSERT OR REPLACE INTO flags(name,value) VALUES(?,?)",
                ("roster_clear_last", json.dumps(audit, ensure_ascii=False)))
        except Exception:  # noqa: BLE001
            pass
        _db.con.commit()
    _db._roster_touch()
    return {"ok": True, "removed": removed, "backup": path, "klass": k,
            "actual": n, "reason": ""}


def roster_orphans(_db, klass=None, limit=200):
    """「已经上报过、但不在名单里」的人（教师端一键收编用）。

    数据来自 reports ∪ seen —— 这两张表是下课后会清的活动表，
    所以孤儿只在**本堂课/未归档**范围内可见，属于"边上课边补名单"的用法。
    """
    sql = ("SELECT klass, student, COUNT(*) c, MAX(ts) t FROM ("
           "  SELECT klass, student, ts FROM reports"
           "  UNION ALL SELECT klass, student, last_seen FROM seen"
           ") WHERE COALESCE(klass,'')<>'' AND COALESCE(student,'')<>''")
    args = []
    if klass:
        sql += " AND klass=?"
        args.append(klass)
    sql += " GROUP BY klass, student ORDER BY t DESC LIMIT ?"
    args.append(int(limit))
    out = []
    for k, n, c, t in _db.q.execute(sql, args).fetchall():
        if not _db.roster_has(k, n):
            # 该班有名单才叫"未在名单"；整班没名单时这是"还没导入"，不催人
            cnt = _db.q.execute(
                "SELECT COUNT(*) FROM roster WHERE klass=?", (k,)).fetchone()[0]
            out.append({"klass": k, "student": n, "count": c,
                        "ts": t or 0, "hasRoster": bool(cnt)})
    return out


def roster_history(_db, klass=None, limit=300):
    """历史上出现过的 (班级,姓名) —— "从已有成绩生成名单"的原料。"""
    sql = ("SELECT klass, student, COUNT(*) c, MAX(ts) t FROM ("
           "  SELECT klass, student, ts FROM reports"
           "  UNION ALL SELECT klass, student, last_seen FROM seen"
           "  UNION ALL SELECT klass, student, ts FROM lesson_reports"
           ") WHERE COALESCE(klass,'')<>'' AND COALESCE(student,'')<>''")
    args = []
    if klass:
        sql += " AND klass=?"
        args.append(klass)
    sql += " GROUP BY klass, student ORDER BY klass, student LIMIT ?"
    args.append(int(limit))
    return [{"klass": r[0], "student": r[1], "count": r[2], "ts": r[3] or 0}
            for r in _db.q.execute(sql, args).fetchall()]


def _roster_touch(_db):
    """名单变了 → 让学生端缓存里的 ver 变（用时间戳当版本号）。"""
    try:
        _db.set_flag("roster_ver", str(int(time.time() * 1000)))
    except Exception:
        pass


def roster_ver(_db) -> str:
    return _db.get_flag("roster_ver") or "0"


def seat_of_student(_db, klass, student, ip=""):
    """机号口径（P2-2）：名单座位优先，IP 末段后两位只作兜底。

    老师排过的座位才是教室事实；没排座的老班沿用 IP 推导，升级不会让
    现存机位突然错位。返回 ``(机号, 来源)``，来源为 ``roster`` / ``ip`` / ``""``。
    """
    k = str(klass or "").strip()
    n = str(student or "").strip()
    if k and n:
        try:
            rows = _db.q.execute(
                "SELECT seat FROM roster WHERE klass=? AND student=? ORDER BY seq",
                (k, n)).fetchall()
            for (raw,) in rows:
                key = _db._seat_key(raw)
                if key.isdigit():
                    no = int(key)
                    if 1 <= no <= 99:
                        return no, "roster"
        except Exception:
            pass
    no = _db.seat_no(ip)
    return (no, "ip") if no else (None, "")


def canonical_student(_db, klass, student, ip=""):
    """服务端认人：上课班级 + 名单机号优先，客户端自报姓名只作兜底。

    机房里 IP 末段后两位就是机号；只要当前班级名单里有机号匹配的学生，
    就以名单姓名为准，学生改本机姓名冒名也改不到别人名下。名单没排座位、
    或该机号不在名单里时，沿用自报值，保证老机房仍能正常上课。
    """
    k = str(klass or "").strip()
    n = str(student or "").strip()
    mixed = False
    try:
        session = json.loads(_db.get_flag("session") or "{}") or {}
        if session.get("mixed") and int(session.get("started_at") or 0):
            mixed = True
        if str(session.get("klass") or "").strip():
            k = str(session["klass"]).strip()
    except Exception:
        pass
    # ★ 6.2.2 混班练习：不按座位表改名。座位表是每班一张，同一机号在两个班的
    #   表里是两个人，混班下按它认人必然串名 —— 混班按学生自报的「班级+姓名」记。
    if mixed:
        return k, n
    no = _db.seat_no(ip)
    if not k or not no:
        return k, n
    try:
        rows = _db.q.execute(
            "SELECT student,seat FROM roster WHERE klass=? ORDER BY seq", (k,)).fetchall()
        matches = []
        for who, raw in rows:
            key = _db._seat_key(raw)
            if key.isdigit() and int(key) == no:
                matches.append(str(who or "").strip())
        if matches:
            return k, (n if n in matches else matches[0])
    except Exception:
        pass
    return k, n


def poll_identity(_db, klass, student, ip=""):
    """轮询认人：让「查」和「记」用同一个身份（5.8.6）。

    上报走 ``canonical_student``，成绩和星都记在「上课班级 + 名单姓名」名下；
    轮询却把学生自报的班级名/姓名原样拿去查，两边差一个字（``99`` 与
    ``99班``、姓名末尾多个空格）就读不到 —— 学生端 0 星、图鉴空、券用不了，
    老师那边一切正常，最难查。

    口径分两级，都是只读、不改任何数据：

    1. 本班名单里这台机（IP 末段后两位=机号）有人 → 用名单姓名；
    2. 本班查不到这个人的钱包，且上课班级的同一机号上有人 → 认到上课班级去
       （机房里一台机一个人，与上报归账的口径一致）。

    返回 ``(klass, student, how)``；``how`` 为 ``as-is`` / ``roster`` / ``seat``，
    供日志与前端提示区分，不参与业务判断。
    """
    k = str(klass or "").strip()
    n = str(student or "").strip()
    if not n:
        return k, n, "as-is"
    no = _db.seat_no(ip) if ip else None

    try:
        session = json.loads(_db.get_flag("session") or "{}") or {}
    except Exception:  # noqa: BLE001
        session = {}
    # ★ 6.2.2 混班练习：既不改名也不把人认到"上课班"去（本堂不锁班级，
    #   座位表跨班会打架）—— 与 canonical_student 同一口径：原样认自报的班级+姓名。
    if session.get("mixed") and int(session.get("started_at") or 0):
        return k, n, "as-is"

    def _name_at(klass_name):
        """某个班里这个机号的学生姓名；没有就空串。"""
        if not klass_name or not no:
            return ""
        try:
            rows = _db.q.execute(
                "SELECT student,seat FROM roster WHERE klass=? ORDER BY seq",
                (klass_name,)).fetchall()
        except Exception:  # noqa: BLE001
            return ""
        for who, raw in rows:
            key = _db._seat_key(raw)
            if key.isdigit() and int(key) == no:
                return str(who or "").strip()
        return ""

    if k:
        hit = _name_at(k)
        if hit:
            return k, hit, ("roster" if hit != n else "as-is")

    sk = str(session.get("klass") or "").strip()
    if sk and sk != k and no:
        try:
            w = _db.pet_wallet(k, n)
        except Exception:  # noqa: BLE001
            w = {}
        if not int(w.get("updatedAt") or 0):
            hit = _name_at(sk)
            if hit:
                return sk, hit, "seat"
    return k, n, "as-is"


