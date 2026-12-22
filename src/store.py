# -*- coding: utf-8 -*-
"""成绩与错题记录（本地 SQLite）。

3.0.0 起补上学生端库的两块地基（教师端 db.py 早就有了，这里补齐）：
- **WAL**：默认 rollback journal 下写会阻塞读；学生端判分后写库、界面同时读
  best_scores 刷新题目列表，WAL 让读写互不阻塞，列表刷新不再偶发卡一下。
- **索引 + 持久连接**：原来每次操作都新建连接、用完就关，且 best_scores 每次
  全表扫。现在按 qid 建索引，连接复用（学生端是单线程，一条连接足够），
  best_scores 直接用 SQL 聚合，不再 Python 里逐行比大小。
"""
import sqlite3
import json
import time
import threading
from datetime import datetime

from . import config

# 进程级单连接 + 锁：学生端是单线程 GUI，正常只有一个线程碰库；
# 锁是给"判分保存"与"界面刷新"可能交错的情况兜底，保证同一时刻只有一个写事务。
#
# ★ 4.0 起允许跨线程：core 的判分跑在任务线程池里，判完要写成绩库；而连接
#   可能在启动线程/主线程就已建立。SQLite 默认 check_same_thread=True 会在
#   任务线程里抛 "SQLite objects created in a thread..."，异常若被上层兜住，
#   表现就是"界面显示已评分、记录里却没有"（对拍时复现过）。
#   这里关掉线程检查，写入仍由下面的 _lock 串行化，行为与原来一致。
_conn = None
_lock = threading.Lock()


def _db():
    """返回复用的连接（惰性建立）；首次建立时初始化表、索引、PRAGMA。"""
    global _conn
    if _conn is None:
        con = sqlite3.connect(str(config.db_path()), timeout=10.0,
                              check_same_thread=False)
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL",
                       "temp_store=MEMORY"):
            try:
                con.execute("PRAGMA " + pragma)
            except Exception:
                pass
        con.execute("""CREATE TABLE IF NOT EXISTS records(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            qid INTEGER, subject TEXT, score REAL, total REAL,
            detail TEXT, ts INTEGER)""")
        # best_scores / history 都按 qid 查，索引把"点某题看历史"从全表扫降到点查
        con.execute("CREATE INDEX IF NOT EXISTS idx_records_qid ON records(qid)")
        # ★ 复合索引 (qid, ts)：history 那条查询是「WHERE qid=? ORDER BY ts DESC LIMIT ?」。
        #   只有单列 qid 索引时，SQLite 得先取该 qid 的全部行再排序；
        #   复合索引直接给出有序序列，LIMIT 走到哪取到哪（3.x 遗留建议）。
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_records_qid_ts ON records(qid, ts)")
        con.commit()
        _conn = con
    return _conn


def _close():
    """关闭复用连接（测试/退出时用；正常运行时不必关）。"""
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
            _conn = None


def save(qid, subject, score, total, detail=None):
    with _lock:
        con = _db()
        con.execute("INSERT INTO records(qid,subject,score,total,detail,ts) VALUES(?,?,?,?,?,?)",
                    (qid, subject, score, total, json.dumps(detail or {}, ensure_ascii=False),
                     int(time.time())))
        con.commit()


def history(qid=None, limit=50):
    with _lock:
        con = _db()
        if qid:
            rows = con.execute("SELECT qid,subject,score,total,ts FROM records WHERE qid=? "
                               "ORDER BY ts DESC LIMIT ?", (qid, limit)).fetchall()
        else:
            rows = con.execute("SELECT qid,subject,score,total,ts FROM records "
                               "ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return rows


def best_scores():
    """返回 {qid: 最高得分率}。

    3.0.0 起改用 SQL 聚合（``MAX(score*1.0/total)``），不再把全表拉进 Python
    逐行比大小——记录多了之后（几万条）内存与耗时都明显下降。
    """
    with _lock:
        con = _db()
        rows = con.execute(
            "SELECT qid, MAX(CASE WHEN total>0 THEN score*1.0/total ELSE 0 END)"
            " FROM records GROUP BY qid").fetchall()
    return {qid: r for qid, r in rows}


def wrong_book(limit=200):
    """错题本：**历史最高得分率 < 1** 的题，按最近一次作答时间倒序。

    离线版 2.0「基础闭环」需要它：学生在家自查"哪些题还没拿下"。
    ★ 口径：不是"错一次记一辈子"——只要后来做到过满分，就自动离开错题本；
      每道题只出现一行，带作答次数、最近一次得分、历史最高得分率。
    """
    with _lock:
        con = _db()
        rows = con.execute(
            "WITH agg AS ("
            "  SELECT qid, MAX(ts) AS last_ts, MAX(id) AS last_id, COUNT(*) AS tries,"
            "         MAX(CASE WHEN total>0 THEN score*1.0/total ELSE 0 END) AS best"
            "  FROM records GROUP BY qid)"
            " SELECT a.qid, a.last_ts, a.tries, a.best,"
            "        (SELECT subject FROM records r WHERE r.qid=a.qid"
            "           ORDER BY r.ts DESC, r.id DESC LIMIT 1),"
            "        (SELECT score FROM records r WHERE r.qid=a.qid"
            "           ORDER BY r.ts DESC, r.id DESC LIMIT 1),"
            "        (SELECT total FROM records r WHERE r.qid=a.qid"
            "           ORDER BY r.ts DESC, r.id DESC LIMIT 1)"
            " FROM agg a WHERE a.best < 1"
            " ORDER BY a.last_ts DESC, a.last_id DESC LIMIT ?",
            (int(limit),)).fetchall()
    return rows


def weak_points():
    """返回错误次数最多的判分算子（班级薄弱点）。"""
    with _lock:
        con = _db()
        rows = con.execute("SELECT detail FROM records").fetchall()
    cnt = {}
    for (d,) in rows:
        try:
            obj = json.loads(d)
        except Exception:
            continue
        for op in obj.get("failed_ops", []):
            cnt[op] = cnt.get(op, 0) + 1
    return sorted(cnt.items(), key=lambda x: -x[1])


def count():
    with _lock:
        con = _db()
        n = con.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    return n


def clear_question(qid):
    """删除某题的全部成绩记录（点"重做"时调用：该题从头计分）。"""
    with _lock:
        con = _db()
        n = con.execute("DELETE FROM records WHERE qid=?", (qid,)).rowcount
        con.commit()
    return n


def clear_all():
    """清空全部练习成绩记录（换学生 / 全部重做时调用）。返回删除的条数。"""
    with _lock:
        con = _db()
        n = con.execute("DELETE FROM records").rowcount
        con.commit()
    return n


# --------------------------------------------------------------------------
# 记录导出 / 导入（换机器、备份恢复）
# --------------------------------------------------------------------------
# ★ 导出范围（7.0.3）：离线版没有班级/轮次，记录只有 ts 和 subject，
#   所以范围只按「时间」和「学科」两种维度切，不做"第几次练习"这种库里没有的概念。
EXPORT_SCOPES = ("all", "today", "7d", "custom")
SCOPE_LABELS = {"all": "全部记录", "today": "今天", "7d": "最近 7 天",
                "custom": "自定义日期"}


def _day_start(day):
    """``"YYYY-MM-DD"`` → 当天本地 0 点的时间戳；空/坏值返回 None。"""
    if not day:
        return None
    try:
        d = datetime.strptime(str(day)[:10], "%Y-%m-%d")
    except Exception:
        return None
    return int(time.mktime(d.timetuple()))


def scope_range(scope="all", date_from=None, date_to=None):
    """把范围口径换算成 ``(since_ts, until_ts)``，None 表示该端不限。

    * ``all``    —— 全不限；
    * ``today``  —— 今天 0 点 ~ 明天 0 点（用本地时区，学生看的是本地日历）；
    * ``7d``     —— 今天 0 点往前 6 天 ~ 明天 0 点（含今天共 7 天）；
    * ``custom`` —— ``date_from`` 0 点 ~ ``date_to`` 次日 0 点，缺哪端就放开哪端。

    ★ 上界用「次日 0 点」而不是「当日 23:59:59」：ts 是整秒，两者等价，
      但次日 0 点在有亚秒数据时也不会漏最后一秒。
    """
    scope = (scope or "all").strip().lower()
    if scope not in EXPORT_SCOPES:
        scope = "all"
    today0 = _day_start(time.strftime("%Y-%m-%d"))
    if scope == "all":
        return (None, None)
    if scope == "today":
        return (today0, today0 + 86400)
    if scope == "7d":
        return (today0 - 6 * 86400, today0 + 86400)
    lo = _day_start(date_from)
    hi = _day_start(date_to)
    return (lo, hi + 86400 if hi is not None else None)


def _export_query(scope="all", date_from=None, date_to=None, subject=None):
    """拼导出用的 WHERE 子句与参数（导出和预览共用，避免两处口径走偏）。"""
    since, until = scope_range(scope, date_from, date_to)
    where, args = [], []
    if since is not None:
        where.append("ts >= ?")
        args.append(since)
    if until is not None:
        where.append("ts < ?")
        args.append(until)
    subj = (subject or "").strip()
    if subj and subj != "all":
        where.append("subject = ?")
        args.append(subj)
    return (" WHERE " + " AND ".join(where) if where else ""), args


def export_preview(scope="all", date_from=None, date_to=None, subject=None):
    """导出前预览：本机总数、按当前范围筛出的条数、库里有哪些学科可选。

    ★ 学科列表从库里真实取，不硬编码 —— 题库的 ``type`` 命名改动过
      （word/excel/ppt/net/choice…），写死就会漏。
    """
    where, args = _export_query(scope, date_from, date_to, subject)
    today0 = _day_start(time.strftime("%Y-%m-%d"))
    with _lock:
        con = _db()
        total = con.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        selected = con.execute("SELECT COUNT(*) FROM records" + where,
                               args).fetchone()[0]
        subs = con.execute(
            "SELECT subject, COUNT(*) FROM records GROUP BY subject"
            " ORDER BY COUNT(*) DESC").fetchall()
        rng = con.execute("SELECT MIN(ts), MAX(ts) FROM records" + where,
                          args).fetchone()
        # ★ 今天条数必须在同一个 with 块里查：_lock 是普通 Lock（非 RLock），
        #   包一层小函数再进锁就自己等自己。
        today_n = con.execute("SELECT COUNT(*) FROM records WHERE ts >= ?",
                              (today0,)).fetchone()[0]
    return {
        "total": int(total or 0),
        "selected": int(selected or 0),
        "subjects": [{"key": k or "", "count": int(c or 0)} for k, c in subs],
        "firstTs": int(rng[0]) if rng and rng[0] else None,
        "lastTs": int(rng[1]) if rng and rng[1] else None,
        "todayCount": int(today_n or 0),
    }


def export_data(scope="all", date_from=None, date_to=None, subject=None):
    """成绩包数据（dict，不落盘）—— 2026-11-13 离线版导出按钮用。

    结构与 export_records() 写出的文件完全一致，教师端
    ``POST /api/teacher/import`` 可以直接吃这份 JSON。

    文件结构::

        {"version": 1, "exported_at": <时间戳>,
         "scope": {"kind","label","from","to","subject"},
         "records": [{"qid", "subject", "score", "total", "detail", "ts"}]}

    ``detail`` 在库里是 JSON 字符串，导出时解析成对象，导入时再存回字符串，
    这样备份文件是可读的，也便于以后换库结构时做兼容处理。

    ★ 7.0.3 起支持按时间 / 学科筛范围：``scope`` 只写进包的元信息，
      教师端导入只读 ``records``，多这个键不影响互认。
    """
    where, args = _export_query(scope, date_from, date_to, subject)
    with _lock:
        con = _db()
        rows = con.execute(
            "SELECT qid,subject,score,total,detail,ts FROM records"
            + where + " ORDER BY ts", args).fetchall()
    kind = (scope or "all").strip().lower()
    if kind not in EXPORT_SCOPES:
        kind = "all"
    data = {"version": 1, "exported_at": int(time.time()),
            "scope": {"kind": kind, "label": SCOPE_LABELS[kind],
                      "from": (date_from or "") if kind == "custom" else "",
                      "to": (date_to or "") if kind == "custom" else "",
                      "subject": (subject or "") if subject != "all" else ""},
            "records": []}
    for qid, subj, sc, tt, detail, ts in rows:
        try:
            obj = json.loads(detail) if detail else {}
        except Exception:
            obj = {}
        data["records"].append({"qid": qid, "subject": subj, "score": sc,
                                "total": tt, "detail": obj, "ts": ts})
    return data


def export_records(path):
    """把全部成绩记录导出成 JSON 文件，返回导出的条数。"""
    data = export_data()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return len(data["records"])


def import_records(path, mode="merge"):
    """从 JSON 导入成绩记录，返回 ``(导入条数, 提示文本)``。

    ``mode``：

    * ``"merge"``   —— 追加到本机现有记录之后（默认，不丢本机数据）；
    * ``"replace"`` —— 先清空本机全部记录再导入（换机器恢复时用）。

    ★ 导入**不自动去重**：同一次判分重复导入会变成两条，因为学生确实可能
    交了两次同样分数，去重反而会丢真实的练习记录。
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    recs = data.get("records") if isinstance(data, dict) else None
    if not isinstance(recs, list):
        raise ValueError("文件格式不对：不是本软件导出的记录文件（缺少 records 列表）")
    with _lock:
        con = _db()
        if mode == "replace":
            con.execute("DELETE FROM records")
        n = 0
        for r in recs:
            if not isinstance(r, dict):
                continue
            try:
                con.execute(
                    "INSERT INTO records(qid,subject,score,total,detail,ts) "
                    "VALUES(?,?,?,?,?,?)",
                    (r.get("qid"), r.get("subject"), r.get("score"), r.get("total"),
                     json.dumps(r.get("detail") or {}, ensure_ascii=False),
                     r.get("ts") or int(time.time())))
                n += 1
            except Exception:
                continue
        con.commit()
    return n, ("已导入 %d 条记录（追加到本机现有记录之后）" % n
               if mode == "merge" else
               "已导入 %d 条记录（已覆盖本机原有记录）" % n)
