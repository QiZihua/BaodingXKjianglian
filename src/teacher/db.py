# -*- coding: utf-8 -*-
"""教师机本地成绩库（收到的判分结果存这里，供界面汇总）。

刻意与学生端 store.py 分开：学生端那库会被"全部重做/换学生"清空，
且机房还原卡可能直接抹掉；教师机这库才是**唯一可信的历史**。
"""
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

# 本地日期（学生机上报的是 epoch 秒，按**教师机本地时区**归到某一天）。
# ★ 只在 days() 里做**输出分组**用；筛选条件一律走 _day_range() 的 ts 区间 ——
#   把 date(ts,...) 写进 WHERE 等于在列上套函数，索引全废（实测 10 万行 30ms → 2ms）。
_DAY = "date(ts,'unixepoch','localtime')"


def _day_range(day):
    """``'YYYY-MM-DD'`` → 该日在**教师机本地时区**的时间戳区间 ``[lo, hi)``。

    老师说的"今天这节课"是本地日历上的一天，而学生上报的是 epoch 秒。
    换算放在 Python 里算成区间，SQL 侧就只剩 ``ts>=? AND ts<?``，
    可以吃到 ``(klass, ts)`` 索引 —— 这是教师端最常走的查询路径。
    """
    t = time.strptime(day, "%Y-%m-%d")
    lo = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday,
                          0, 0, 0, 0, 0, -1)))
    # 次日的 00:00 再算一次，而不是简单 lo+86400：换时区/夏令时那天不是 24 小时
    n = time.localtime(lo + 86400)
    hi = int(time.mktime((n.tm_year, n.tm_mon, n.tm_mday, 0, 0, 0, 0, 0, -1)))
    return lo, (hi if hi > lo else lo + 86400)

# wrong_students() 的 sub 参数哨兵：None = 不过滤，UNSORTED_SUB = 只要"未分小题"
# 那组（旧版学生端上报、sub 本身就是 None 的记录）。
UNSORTED_SUB = "__unsorted__"

# 呼叫状态在界面上保留多久（秒）。
# 老师的痛点是"**现在**谁在举手"，不是"上节课谁举过手"；保留期太长会让新一节课
# 一打开就满屏旧状态，老师只能一条条手动关。3 小时 ≈ 一节课 + 课间，够用且自净。
CALL_KEEP = 3 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    klass TEXT, student TEXT, host TEXT, qid INTEGER, subject TEXT,
    score REAL, total REAL, seconds INTEGER,
    failed_ops TEXT, ts INTEGER, ip TEXT,
    qtitle TEXT, failed_items TEXT,
    -- 2026-11-12 加固：ts 改用教师端时钟，学生端原始时间留在 client_ts 供诊断；
    -- rid 是学生端补发用的幂等键（旧学生端不带该字段，行为不变）。
    client_ts INTEGER, rid TEXT);
CREATE TABLE IF NOT EXISTS seen(
    klass TEXT, student TEXT, host TEXT, ip TEXT, last_seen INTEGER,
    PRIMARY KEY(student, host));
-- ★ 学生**正常退出**（关软件 / 关机）时打的招呼。
--   在线判据本来是 last_seen 在 15 分钟内，那个窗口是为了扛网络抖动；
--   但正常关机也挂 15 分钟就变成"学生走了老师还以为在线"。
--   有这条记录、且时间晚于 last_seen → 立刻判离线。
--   （学生端崩溃/被强杀时没有这条，仍按 15 分钟窗口，这是有意的。）
CREATE TABLE IF NOT EXISTS offline(
    student TEXT, host TEXT, klass TEXT, ts INTEGER,
    PRIMARY KEY(student, host));
CREATE TABLE IF NOT EXISTS calls(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    klass TEXT, student TEXT, host TEXT,
    src TEXT, kind TEXT, text TEXT, qid TEXT,
    state TEXT, ts INTEGER, ack_ts INTEGER);
CREATE TABLE IF NOT EXISTS archives(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER, label TEXT,
    reports INTEGER, seen INTEGER, calls INTEGER,
    data TEXT);
-- 老师「下发」给全班当堂做的题（讲题窗口下发，学生端轮询来取）。
-- 只留**当前这一次**：再下发就是替换，结束/清空就是删掉这一行。
CREATE TABLE IF NOT EXISTS assign(
    id INTEGER PRIMARY KEY CHECK(id=1),
    ts REAL, qids TEXT, klass TEXT,
    base_id INTEGER DEFAULT 0,
    -- ★ 5.1.1 下发计时：duration_sec=0 表示不计时（老行为）；
    --   deadline_ts 是**唯一权威**的截止时刻，两端都向它倒数（不是各自数 duration）。
    duration_sec INTEGER DEFAULT 0,
    deadline_ts  REAL DEFAULT 0,
    auto_sec     INTEGER DEFAULT 0,
    on_expire    TEXT DEFAULT 'none');
-- base_id = 下发那一刻 reports 表最后一条的 id。4.3.1 起用它切分
-- 「这一轮」的成绩：学生端上报的 ts 只有整秒精度，教师端下发时刻是
-- 浮点秒，靠 ts>=下发时刻 在同一秒里连发两轮时无法区分，上一轮满分会
-- 被算进新轮（学生端瞬间「做完」、积分虚增、下发被误判为全班完成）。
-- ★ 4.3.1「本堂积分」：每轮下发**全部满分**的学生记一行。
--   唯一键 = (下发轮次 ts, 班级, 姓名) —— 学生轮询会重复回来，
--   INSERT OR IGNORE 保证一人一轮只 +1（幂等）。
--   这张表同时就是「本轮完成名单」：全班做完会自动清 assign 表，
--   题目号一没就再也算不出谁完成过，所以必须在清 assign 之前落库。
CREATE TABLE IF NOT EXISTS assign_points(
    ts REAL, klass TEXT, student TEXT,
    done INTEGER, total INTEGER, finished_at INTEGER,
    PRIMARY KEY(ts, klass, student));
-- 课堂开关类状态（如「禁止请教」）：单行 key-value，随库走、重启不丢。
CREATE TABLE IF NOT EXISTS flags(
    name TEXT PRIMARY KEY,
    value TEXT);
-- ★ 4.3.4 学情追踪诊断：考点 → 能力模块映射（label 直接吃 failed_items.label，
--   module 是归并后的教研口径；未映射的 label 在诊断里暂落自身，不丢数据）。
CREATE TABLE IF NOT EXISTS kpoint_map(
    label TEXT PRIMARY KEY,
    module TEXT NOT NULL,
    standard TEXT,
    enabled INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS idx_kpoint_module ON kpoint_map(module);
-- ★ 4.3.4 姓名校正 / 合并：学生端自填名不可靠，教师把同一人的不同自填名
--   合并到 canonical_name 并 verified=1；诊断聚合时 raw_name 一律走这个映射，
--   reports 表本身不改动（零侵入，跨名归并只在查询时发生）。
CREATE TABLE IF NOT EXISTS identity_map(
    klass TEXT,
    raw_name TEXT,
    canonical_name TEXT,
    verified INTEGER DEFAULT 0,
    PRIMARY KEY(klass, raw_name));
CREATE INDEX IF NOT EXISTS idx_identity_canonical
    ON identity_map(klass, canonical_name);
-- ★ 5.0.5 学生名单（花名册）：教师端导入/维护，学生端登记时对账。
--   与 identity_map 的分工：**名单是"应该有哪些人"的事实表**（事前拦截），
--   identity_map 是"自填名 → 规范名"的映射（事后合并）。两者互不覆盖。
--   seq：同班同名的第几个人（0=唯一）。真实班级里有两个张伟不稀奇，
--   所以不能用 (klass,student) 做唯一键，否则第二个人导不进来。
CREATE TABLE IF NOT EXISTS roster(
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    klass      TEXT NOT NULL,
    student    TEXT NOT NULL,
    seq        INTEGER NOT NULL DEFAULT 0,
    seat       TEXT,
    source     TEXT DEFAULT 'manual',
    batch      TEXT,
    updated_at INTEGER NOT NULL,
    UNIQUE(klass, student, seq));
CREATE INDEX IF NOT EXISTS idx_roster_klass ON roster(klass);
-- ★ 5.0.7 座位调整留痕：老师改座位这件事本身要能查（谁、从几号、到几号、什么时候）。
--   座位表本身存在 roster.seat（下节课默认沿用），这张表只做"变更流水"，
--   不参与任何判定，清理它不影响上课。
CREATE TABLE IF NOT EXISTS seat_log(
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    klass     TEXT NOT NULL,
    student   TEXT,
    from_seat TEXT,
    to_seat   TEXT,
    kind      TEXT,
    ts        INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_seat_log ON seat_log(klass, ts);
-- ★ 5.0.0 学情追踪长期底座：课堂周期 + 跨课成绩明细。
--   reports 仍是「本堂课活动表」（下课照旧清空，其它页面语义不变）；
--   归档时把明细复制一份到这里，学情引擎读这两张表，才能跨课堂积累。
CREATE TABLE IF NOT EXISTS lessons(
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    klass             TEXT NOT NULL,
    label             TEXT,
    started_at        INTEGER NOT NULL,
    ended_at          INTEGER,
    goal              INTEGER DEFAULT 0,
    seat_range        TEXT,
    source_archive_id INTEGER,
    created_at        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lessons_klass_ts ON lessons(klass, started_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_lessons_source
    ON lessons(source_archive_id) WHERE source_archive_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS lesson_reports(
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    lesson_id     INTEGER NOT NULL,
    klass         TEXT NOT NULL,
    student_raw   TEXT NOT NULL,
    student       TEXT NOT NULL,
    qid           INTEGER NOT NULL,
    subject       TEXT,
    score         REAL,
    total         REAL,
    seconds       INTEGER,
    ts            INTEGER NOT NULL,
    client_ts     INTEGER,
    failed_items  TEXT,
    failed_ops    TEXT,
    module_hint   TEXT,
    rid           TEXT
);
CREATE INDEX IF NOT EXISTS idx_lr_klass_stu_ts
    ON lesson_reports(klass, student, ts);
CREATE INDEX IF NOT EXISTS idx_lr_stu_qid_ts
    ON lesson_reports(student, qid, ts);
CREATE INDEX IF NOT EXISTS idx_lr_lesson
    ON lesson_reports(lesson_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_lr_rid
    ON lesson_reports(rid) WHERE rid IS NOT NULL AND rid <> '';
-- ★ 5.0.1 授课进度：老师主动确认「每个班讲到哪」，与下课归档解耦。
--   每班最新一条即当前进度，历史全留供时间轴回溯。
CREATE TABLE IF NOT EXISTS teach_progress(
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    klass       TEXT NOT NULL,
    lesson_id   INTEGER,
    qids        TEXT,            -- JSON 数组：本次下发/讲到的一组题
    qid         INTEGER NOT NULL,-- 当前题，供「跳到这题」
    qtitle      TEXT,
    subject     TEXT,
    note        TEXT,            -- 老师备注（选填）
    source      TEXT NOT NULL,   -- manual 手动标记 / auto 自动推断
    updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tp_klass_ts ON teach_progress(klass, updated_at);
-- ★ 5.2.0 集中判分：学生端上传快照后，教师端后台判分的任务队列
CREATE TABLE IF NOT EXISTS attempts(
    attempt_id      TEXT PRIMARY KEY,
    qid             INTEGER NOT NULL,
    klass           TEXT,
    student         TEXT,
    bank_version    TEXT,
    state           TEXT DEFAULT 'pending',  -- pending / running / done / failed
    got             REAL,
    total           REAL,
    error           TEXT,
    grader_version  TEXT,
    report_json     TEXT,                     -- 完整评分报告 JSON
    failed_ops      TEXT,
    failed_items    TEXT,
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_state ON attempts(state);
CREATE INDEX IF NOT EXISTS idx_attempts_qid ON attempts(qid);
"""

# ★ 索引**单独一段、在补完老库缺列之后**再建。
#   原因：idx_reports_aggv2 用到 demo 列，而 demo 是老库升级时才 ALTER 补上的；
#   若和建表混在一段 executescript 里，老库（没有 demo 列）一打开就报
#   "no such column: demo"，老师的成绩库直接打不开。
INDEXES = """
CREATE INDEX IF NOT EXISTS idx_student ON reports(student);
-- ★ 5.1.3：本轮完成度要"每题取本堂最新一次成绩"，按 (班级,学生,题号) 走索引
CREATE INDEX IF NOT EXISTS idx_reports_ksq ON reports(klass, student, qid);
CREATE INDEX IF NOT EXISTS idx_qid ON reports(qid);
-- ★ 复合 (qid, ts)：错题/排名按题聚合时按 qid 过滤、按 ts 取序，
--   单列 qid 索引还得额外排一次序（3.x 遗留建议）。
CREATE INDEX IF NOT EXISTS idx_reports_qid_ts ON reports(qid, ts);
-- ★ 教师端 99% 的查询都带"哪个班 / 哪一天"，且都要按时间倒序取最近一条。
--   这两条索引是"用久了也不变慢"的关键：没有它们，每次刷新都是全表扫 +
--   TEMP B-TREE 排序（实测 10 万行时排序开销占总查询时间一半以上）。
CREATE INDEX IF NOT EXISTS idx_reports_klass_ts ON reports(klass, ts);
CREATE INDEX IF NOT EXISTS idx_reports_ts ON reports(ts);
CREATE INDEX IF NOT EXISTS idx_reports_student_ts ON reports(student, ts);
CREATE INDEX IF NOT EXISTS idx_reports_student_qid
    ON reports(student, qid, ts);
-- ★ 覆盖索引：学生页的"累计得分/人次/总用时"是 GROUP BY (klass, student) 的
--   聚合，没有它就要为每一行回表取 score/total/seconds。
--   demo 也必须在里面：默认查询都带 COALESCE(demo,0)=0，缺这一列就退化成
--   "每行回表一次"——实测 6.5 万行 34.8ms，带上 demo 后 8.1ms（4 倍）。
--   代价是每条 INSERT 多维护一个索引（~0.05ms），交卷高峰每秒几条，可忽略。
DROP INDEX IF EXISTS idx_reports_agg;
CREATE INDEX IF NOT EXISTS idx_reports_aggv2
    ON reports(klass, student, score, total, seconds, demo);
-- 成绩补发幂等：同一 rid 只入一次库（旧数据 rid 为 NULL，不进部分索引）。
CREATE UNIQUE INDEX IF NOT EXISTS idx_reports_rid
    ON reports(rid) WHERE rid IS NOT NULL AND rid <> '';
CREATE INDEX IF NOT EXISTS idx_seen_klass ON seen(klass);
CREATE INDEX IF NOT EXISTS idx_calls_who ON calls(klass, student);
CREATE INDEX IF NOT EXISTS idx_calls_ts ON calls(ts);
"""


class TeacherDB:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.path), check_same_thread=False,
                                   timeout=10.0)
        # ★★ WAL 是教师端并发的地基。默认的 rollback journal 模式下**写事务会阻塞
        #    读**：60 台学生机同时交卷 = 每秒几十个短事务，界面每轮刷新那十几条
        #    汇总查询就得排队等磁盘 —— 这正是"偶发未响应"的一半来源。
        #    WAL 下读写互不阻塞；synchronous=NORMAL 在 WAL 上只在 checkpoint 时
        #    fsync，既保住"库不会损坏"，又不会每条上报都磨一次盘。
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL",
                       "temp_store=MEMORY", "cache_size=-8000",
                       "busy_timeout=5000"):
            try:
                self.con.execute("PRAGMA " + pragma)
            except Exception:
                pass
        self.con.executescript(SCHEMA)
        # 老库升级：这些列都是后加的（教师端独立演进，库是老师攒了几节课的资产，
        # 绝不能因为加功能就让老师丢数据 —— 一律 ALTER 平滑升级，失败即说明已有）。
        for col, ddl in (("demo", "INTEGER DEFAULT 0"),
                         ("qtitle", "TEXT"),
                         ("failed_items", "TEXT"),
                         ("client_ts", "INTEGER"),
                         ("rid", "TEXT")):
            try:
                self.con.execute(
                    "ALTER TABLE reports ADD COLUMN %s %s" % (col, ddl))
            except Exception:
                pass
        # 4.3.1 下发轮次水位线 / 5.1.1 计时字段（老库平滑升级，失败即说明已有这列）。
        for _sql in (
            "ALTER TABLE assign ADD COLUMN base_id INTEGER DEFAULT 0",
            "ALTER TABLE assign ADD COLUMN duration_sec INTEGER DEFAULT 0",
            "ALTER TABLE assign ADD COLUMN deadline_ts REAL DEFAULT 0",
            "ALTER TABLE assign ADD COLUMN auto_sec INTEGER DEFAULT 0",
            "ALTER TABLE assign ADD COLUMN on_expire TEXT DEFAULT 'none'",
        ):
            try:
                self.con.execute(_sql)
            except Exception:
                pass
        self.con.commit()
        # ★ 索引必须在补完缺列之后再建（见 INDEXES 上的说明）。
        #   首次升级老库时这一句要建 6 条索引、扫一遍全表，10 万行约 1 秒 ——
        #   一次性成本，之后 IF NOT EXISTS 都是空转。
        self.con.executescript(INDEXES)
        # ★ 5.0.0：老库首次打开时把 archives 里的历史明细展开到长期表，
        #   幂等且失败不阻断启动（见 _migrate_v500）。
        self._migrate_v500()
        self._lock = threading.Lock()
        # ★ 只读连接**按线程各一条**（见 q 属性）：界面线程、后台预计算线程、
        #   网络线程会同时读，共用一条连接时底层 mutex 会把它们串行化，
        #   等于白开 WAL。
        self._tls = threading.local()
        self._readers = []
        self._readers_lock = threading.Lock()
        # 变化极慢的查询（日期清单、班级清单、题号清单）按秒缓存。
        # 它们每轮刷新都要全表扫一遍，加起来比真正要算的数据还贵。
        self._cache = {}
        self._cache_lock = threading.Lock()
        # 这三类清单"已知有哪些取值"：新值第一次出现时才作废缓存（见 _note_new）。
        # None = 还没从库里读过，无从判断 → 保守作废。
        self._known = {"classes": None, "days": None, "qlist": None}

    # ---------------- 小结果缓存 ----------------
    def _cache_get(self, key):
        with self._cache_lock:
            val, exp = self._cache.get(key, (None, 0.0))
        if exp > time.time():
            return val
        return None

    def _cache_set(self, key, val, ttl):
        with self._cache_lock:
            if len(self._cache) > 64:
                now = time.time()
                self._cache = {k: v for k, v in self._cache.items()
                               if v[1] > now}
            self._cache[key] = (val, time.time() + ttl)

    def _cache_drop(self):
        with self._cache_lock:
            self._cache = {}
            for k in self._known:
                self._known[k] = None

    def _note_new(self, kind, val):
        """写入带来一个可能影响"清单类查询"的新取值时，按需作废对应缓存。

        ★ 为什么不按"写入次数"作废：上课时每秒都有上报，按次数作废等于缓存永
          不命中；而这三个清单（班级 / 日期 / 题号）实际上**一天才变一次**。
          只有真的冒出新班级 / 新日期 / 新题号才让它失效 —— 其余情况一律复用。
        """
        if val is None or val == "":
            return
        with self._cache_lock:
            known = self._known.get(kind)
            if known is not None and val in known:
                return
            if known is not None:
                known.add(val)
            # 缓存里同族的键（("days","初二3班") 与 ("days","") 都要失效）
            for k in [k for k in self._cache if k and k[0] == kind]:
                self._cache.pop(k, None)

    @property
    def q(self):
        """当前线程的只读查询连接（首次访问时建立，之后复用）。

        只读 + 独立连接 = 任意线程随便查，不会挡住别人写、也不会互相排队。
        """
        con = getattr(self._tls, "con", None)
        if con is None:
            con = self._open_reader()
            self._tls.con = con
        return con

    def _open_reader(self):
        """开一条只读查询连接；失败就退回写连接（功能不受影响，只是慢一点）。"""
        try:
            con = sqlite3.connect(str(self.path), check_same_thread=False,
                                  timeout=10.0)
            con.execute("PRAGMA query_only=1")     # 物理上不可能写坏库
            con.execute("PRAGMA temp_store=MEMORY")
            con.execute("PRAGMA cache_size=-8000")
            con.execute("PRAGMA busy_timeout=5000")
            with self._readers_lock:
                self._readers.append(con)
            return con
        except Exception:
            return self.con

    # ---------------- 写入 ----------------
    def add(self, msg, ip=""):
        """存一条上报；同时刷新"最近在线"。

        ★ 2026-11-12 机房故障加固（成绩"已入库却整批看不见"的根治）：
          · ts 一律用**教师端时钟**。课中 classroom_scope() 的 since 也是教师端
            时钟，两边同钟才不会拿学生机时间做跨机比较（学生机慢几十秒就会让
            全班成绩被 ts>=since 过滤掉，下课后又"集体复活"）。
          · 学生端原始 ts 存进 client_ts，诊断脚本可直接算两机时钟偏差。
          · rid 幂等：学生端补发时同一条不会重复入库。
        返回 True = 真写入；False = 重复上报（已入库，无需再写）。
        """
        ops = msg.get("failed_ops") or []
        items = msg.get("failed_items") or []
        klass = msg.get("klass") or ""
        client_ts = int(msg.get("ts") or 0)   # 学生端时钟，仅用于诊断
        ts = int(time.time())                  # 教师端时钟，参与所有统计口径
        rid = str(msg.get("rid") or "").strip()[:80]
        with self._lock:
            if rid:
                hit = self.con.execute(
                    "SELECT 1 FROM reports WHERE rid=? LIMIT 1", (rid,)).fetchone()
                if hit:
                    return False
            try:
                self.con.execute(
                    "INSERT INTO reports(klass,student,host,qid,subject,score,total,"
                    "seconds,failed_ops,ts,ip,demo,qtitle,failed_items,client_ts,rid)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (msg.get("klass") or "", msg.get("student") or "未知",
                     msg.get("host") or "",
                     msg.get("qid"), msg.get("subject") or "",
                     msg.get("score") or 0, msg.get("total") or 0,
                     msg.get("seconds"), json.dumps(ops, ensure_ascii=False),
                     ts, ip,
                     1 if msg.get("demo") else 0,
                     (msg.get("qtitle") or "").strip(),
                     json.dumps(items, ensure_ascii=False) if items else "",
                     client_ts or None, rid or None))
                self.con.execute(
                    "INSERT OR REPLACE INTO seen(klass,student,host,ip,last_seen)"
                    " VALUES(?,?,?,?,?)",
                    (msg.get("klass") or "", msg.get("student") or "未知",
                     msg.get("host") or "", ip, int(time.time())))
                self.con.commit()
            except sqlite3.IntegrityError:
                # 并发下同一 rid 撞唯一索引：视作重复，不当成写库失败
                return False
        # 清单缓存失效放在锁外（_note_new 要拿 _cache_lock，避免锁套锁）
        self._note_new("classes", klass)
        self._note_new("days", time.strftime("%Y-%m-%d", time.localtime(ts)))
        return True
        self._note_new("qlist", msg.get("qid"))

    def mark_offline(self, msg):
        """学生端正常退出（``bye``）：记一笔"这个人这一秒下线了"。

        返回 1 = 记下了；0 = 报文里没姓名（裸探活包，不是签到）。
        """
        student = (msg.get("student") or "").strip()
        if not student:
            return 0
        with self._lock:
            self.con.execute(
                "INSERT OR REPLACE INTO offline(student,host,klass,ts)"
                " VALUES(?,?,?,?)",
                (student, msg.get("host") or "", msg.get("klass") or "",
                 int(time.time())))
            self.con.commit()
        self._note_new("classes", msg.get("klass"))
        return 1

    def offline_map(self):
        """{(姓名, 机名): 下线时间戳}，供「在线」判定核对。"""
        with self._lock:
            rows = self.con.execute("SELECT student, host, ts FROM offline").fetchall()
        return {(r[0] or "", r[1] or ""): int(r[2] or 0) for r in rows}

    def touch(self, msg, ip=""):
        """只刷新在线状态（ping），不记成绩。

        ★ 没有姓名/班级的报文**直接忽略**：
          学生端探测教师机是否在线时发的是**裸 ping**（``netproto.probe``
          只带 magic，没有 klass/student）。它只是"探活"，不是签到 ——
          如果照收，名单里会多出一个叫「未知」的幽灵学生（3.x 就有这毛病）。
        """
        student = (msg.get("student") or "").strip()
        if not student:
            return
        with self._lock:
            self.con.execute(
                "INSERT OR REPLACE INTO seen(klass,student,host,ip,last_seen)"
                " VALUES(?,?,?,?,?)",
                (msg.get("klass") or "", student,
                 msg.get("host") or "", ip, int(time.time())))
            self.con.commit()
        # 新班级可能第一次只出现在 ping 里（还没交卷），班级下拉也要跟着更新
        self._note_new("classes", msg.get("klass"))

    def touch_throttled(self, msg, ip="", gap=20):
        """保活写库的**降频版**：同一台机器 gap 秒内只写一次。

        ★ 为什么需要：教室呼叫的学生端每 2.5 秒轮询一次，一个班 60 台就是
          **每秒 24 次写库**（每次一个事务 + 一次落盘）；而"在线"的判据是
          `ONLINE_WINDOW`（15 分钟）—— 写这么勤毫无意义，只会让教师机的磁盘
          一直转。20 秒写一次完全够用（界面 5 秒刷一次，状态照样是准的）。
        返回值只表示"这次写没写"，调用方不必关心。
        """
        student = (msg.get("student") or "").strip()
        if not student:
            # 裸报文（探活 ping）不是签到，见 touch() 的说明
            return False
        host = msg.get("host") or ""
        now = int(time.time())
        with self._lock:
            row = self.con.execute(
                "SELECT last_seen FROM seen WHERE student=? AND host=?",
                (student, host)).fetchone()
            if row and now - int(row[0] or 0) < gap:
                return False
            self.con.execute(
                "INSERT OR REPLACE INTO seen(klass,student,host,ip,last_seen)"
                " VALUES(?,?,?,?,?)",
                (msg.get("klass") or "", student, host, ip, now))
            self.con.commit()
            return True

    # ---------------- 教室呼叫 ----------------
    #
    # 一张表管两个方向：
    #   src='teacher' 老师发起的（ask 点名提问 / note 指导 / close 结束呼叫）
    #   src='student' 学生发起的（help 求指教）
    # state 语义：
    #   pending  老师发了、学生还没来取（学生端没开或断网时留在这里等）
    #   seen     学生端已取走并弹了窗（老师看到"已送达"就知道他屏幕上有了）
    #   done     学生点了「我已完成」
    #   open     学生正在求指教（老师待处理）
    #   handled  老师处理过了 / 撤回
    #   cancel   学生自己撤回了求助
    #   closed   老师结束了这次呼叫
    def add_call(self, klass, student, host, kind, text="", qid="",
                 src="teacher", state="pending"):
        """记一条呼叫/求助，返回它的 id。"""
        now = int(time.time())
        with self._lock:
            cur = self.con.execute(
                "INSERT INTO calls(klass,student,host,src,kind,text,qid,"
                "state,ts,ack_ts) VALUES(?,?,?,?,?,?,?,?,?,0)",
                (klass or "", student or "", host or "", src, kind,
                 text or "", str(qid or ""), state, now))
            self.con.commit()
            return cur.lastrowid

    def rename_student(self, klass, student, new_klass, new_student):
        """把某个学生（班级 + 姓名）的历史记录整体改名。

        返回 ``(成绩条数, 在线行数, 呼叫行数)``。

        ★ 为什么三张表一起改：教师端全靠 **(班级, 姓名)** 认人。
          只改 reports 会出现"成绩挂在新名字上、在线状态还留在旧名字里"，
          学生页立刻多出一个幽灵行，老师点名时会以为来了两个人。
          ``seen`` 主键是 ``(student, host)``，改名还可能撞上"新身份已有的同机位
          行"，所以先把会撞的旧行删掉（新身份那行才是当前状态）。

        ★ 归档区（archives）**不动**：那是当时的快照，改了反而失真 ——
          老师要的是"那节课当时是谁"，不是"后来改成了谁"。
        """
        new_klass = str(new_klass or "").strip()
        new_student = str(new_student or "").strip()
        if not new_student:
            raise ValueError("新姓名不能为空")
        if new_klass == klass and new_student == student:
            return (0, 0, 0)
        with self._lock:
            try:
                self.con.execute(
                    "DELETE FROM seen WHERE klass=? AND student=?"
                    " AND host IN (SELECT host FROM seen WHERE student=?)",
                    (klass, student, new_student))
                n_seen = self.con.execute(
                    "UPDATE seen SET klass=?, student=?"
                    " WHERE COALESCE(klass,'')=? AND student=?",
                    (new_klass, new_student, klass, student)).rowcount
                n_rep = self.con.execute(
                    "UPDATE reports SET klass=?, student=?"
                    " WHERE COALESCE(klass,'')=? AND student=?",
                    (new_klass, new_student, klass, student)).rowcount
                n_call = self.con.execute(
                    "UPDATE calls SET klass=?, student=?"
                    " WHERE COALESCE(klass,'')=? AND student=?",
                    (new_klass, new_student, klass, student)).rowcount
                self.con.commit()
            except Exception:
                self.con.rollback()
                raise
        self._cache_drop()      # 可能改出了一个新班级，班级下拉要重算
        return (n_rep, n_seen, n_call)

    def set_call_state(self, cid, state):
        """改一条呼叫的状态（学生端回执 / 老师手动处理）。"""
        try:
            cid = int(cid)
        except Exception:
            return 0
        with self._lock:
            cur = self.con.execute(
                "UPDATE calls SET state=?, ack_ts=? WHERE id=?",
                (state, 0 if state == "pending" else int(time.time()), cid))
            self.con.commit()
            return cur.rowcount

    def take_calls(self, klass, student, limit=8):
        """学生端来取"发给我的、还没送达的"呼叫：``[{id,kind,text,qid,ts}]``。

        ★ 在**取走的那一刻**就标 seen，而不是等学生端回 call_ack：
          取走 = 这条 JSON 已经写进 TCP 连接（局域网基本不会丢），
          若等 ack 才标，学生端崩一次就会反复弹同一个窗。
          学生点「我已完成」再推 done，老师那边照样看得见"他确认了"。

        ``limit`` 防止一次塞一屏（正常也就一两条）。
        """
        if not student:
            return []
        now = int(time.time())
        with self._lock:
            rows = self.con.execute(
                "SELECT id,kind,text,qid,ts FROM calls WHERE src='teacher'"
                " AND COALESCE(klass,'')=? AND COALESCE(student,'')=?"
                " AND state='pending' AND ts>=? ORDER BY id LIMIT ?",
                (klass or "", student, now - CALL_KEEP, limit)).fetchall()
            if rows:
                self.con.executemany(
                    "UPDATE calls SET state='seen', ack_ts=? WHERE id=?",
                    [(now, r[0]) for r in rows])
                self.con.commit()
        return [{"id": r[0], "kind": r[1], "text": r[2] or "",
                 "qid": r[3] or "", "ts": r[4] or 0} for r in rows]

    def call_owner(self, cid):
        """某条呼叫是发给谁的：``(klass, student)``；不存在返回 None。

        用途：学生端回执时**核对这条呼叫确实是发给他的**。教室里谁都能连教师端，
        不能让学生 A 随手把发给学生 B 的呼叫标成"已完成"。
        """
        try:
            cid = int(cid)
        except Exception:
            return None
        row = self.q.execute(
            "SELECT COALESCE(klass,''), COALESCE(student,'') FROM calls"
            " WHERE id=?", (cid,)).fetchone()
        return (row[0], row[1]) if row else None

    def help_state(self, klass, student):
        """这个学生当前的求助状态：``open`` / ``handled`` / ``cancel`` / ``""``。

        学生端每次轮询都会拿到它 —— 老师在教师端点了「已处理」，
        学生那边的「求指教」按钮才能自己复原，不用学生再点一次。
        """
        if not student:
            return ""
        row = self.q.execute(
            "SELECT state FROM calls WHERE src='student' AND kind='help'"
            " AND COALESCE(klass,'')=? AND COALESCE(student,'')=?"
            " AND ts>=? ORDER BY id DESC LIMIT 1",
            (klass or "", student, int(time.time()) - CALL_KEEP)).fetchone()
        return (row[0] if row else "") or ""

    def close_help(self, klass, student, state="handled"):
        """把该生**尚未处理**的求助收掉（老师点了已处理 / 学生自己撤回）。"""
        with self._lock:
            cur = self.con.execute(
                "UPDATE calls SET state=?, ack_ts=? WHERE src='student'"
                " AND kind='help' AND state='open'"
                " AND COALESCE(klass,'')=? AND COALESCE(student,'')=?",
                (state, int(time.time()), klass or "", student or ""))
            self.con.commit()
            return cur.rowcount

    def call_states(self, klass=None):
        """每个学生**当前**的呼叫状态：``{(班级, 姓名): {...}}``。

        只取最近 :data:`CALL_KEEP` 内的记录，同一人取**最后一条**（后来的覆盖
        先前的）—— "老师点名 → 学生确认 → 老师结束"这条链自然收敛到最新状态，
        界面不用自己算时序。

        返回项的字段：``id/klass/student/host/src/kind/text/qid/state/ts``。
        """
        # ★ 5.1.3：`kind='close'` 只是"叫学生端关窗"的一次性指令，
        #   不是一种状态。它默认 state='pending'，排在最后一条时会盖住
        #   真正的"已结束"状态 —— 老师点「结束呼叫」后卡片反而还在黄铃。
        #   这里把它排除，状态永远取最近一条**真实**呼叫。
        sql = ("SELECT id,klass,student,host,src,kind,text,qid,state,ts"
               " FROM calls WHERE ts>=? AND COALESCE(kind,'')<>'close'")
        args = [int(time.time()) - CALL_KEEP]
        if klass:
            sql += " AND klass=?"
            args.append(klass)
        sql += " ORDER BY id"
        out = {}
        for (cid, k, stu, host, src, kind, text, qid, state, ts) in \
                self.q.execute(sql, args).fetchall():
            out[(k or "", stu or "")] = {
                "id": cid, "klass": k or "", "student": stu or "",
                "host": host or "", "src": src or "", "kind": kind or "",
                "text": text or "", "qid": qid or "", "state": state or "",
                "ts": ts or 0}
        return out

    # ---------------- 查询 ----------------
    def students(self, within=None, include_demo=False, klass=None, day=None):
        """按**人**（班级 + 姓名）汇总：[(班级, 姓名, 机名, IP, 最近时间, 答题次数, 得分率, 总用时)]

        ★ 聚合维度是 **(班级, 姓名)，不是机位也不是 IP**。
        机房同一台机器一节课换一个人：机位/IP 不变但人换了，按机位聚合会把
        上一位和新一位混在一起、也没法判断谁还在。
        按姓名聚合后，"上一位"的 last_seen 停留在本节课开始之前 → 界面判离线、沉底。

        机位/IP 只作展示，取**这个人最近一次活动**的那台（换过机位就显示最新的）。

        ``include_demo=False``（默认）排除**教师机自己的演示记录**：
        教师在教师机上开学生端讲题，那些满分演示不该算进班级统计。

        ``day='YYYY-MM-DD'`` 只看那一天（同一个班不同日期是不同一节课）。

        ★ 一条 SQL 出全部字段。旧实现是"先 GROUP BY 拿名单，再对**每个学生**
          各跑 3 条 SQL"——一个班 60 人就是 181 条语句，是刷新耗时的主要来源之一。
          现在用窗口函数在库里一次算完（``ROW_NUMBER`` 取每人最近一条），
          60 人的查询从 18ms 降到 1~2ms，且**不随人数线性增长**。
        """
        if day:
            return self._students_of_day(day, include_demo, klass)
        w, wargs = self._cond(include_demo, klass, day)
        # 名单来自 seen：课中同样只认「本班 + 上课之后还在活动的人」，
        # 否则上节课坐过这台机器的学生会变成一张张灰色空卡。
        sk, since = self.classroom_scope()
        if since and sk:
            sw = " WHERE klass=? AND last_seen>=?"
            sargs = [sk, since]
        elif since:
            sw = " WHERE last_seen>=?"
            sargs = [since]
        else:
            sw = " WHERE klass=?" if klass else ""
            sargs = [klass] if klass else []
        sql = self._STU_SQL.format(
            # 名单来自 seen（不限日期时"谁在线"就是 seen 的事）
            act=("SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
                 " MAX(last_seen) AS last_seen FROM seen" + sw
                 + " GROUP BY nk, ns"),
            spot=("SELECT nk, ns, host, ip FROM ("
                  "SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
                  " COALESCE(host,'') AS host, COALESCE(ip,'') AS ip,"
                  " ROW_NUMBER() OVER (PARTITION BY COALESCE(klass,''),"
                  "   COALESCE(student,'') ORDER BY last_seen DESC) AS rn"
                  " FROM seen) WHERE rn=1"),
            src="reports", cond=w,
            cond2=(w.replace(" WHERE ", " AND ") if w else ""))
        rows = self.q.execute(sql, sargs + wargs * 2).fetchall()
        out = []
        now = time.time()
        for r in rows:
            if within and now - (r[4] or 0) > within:
                continue
            t = r[7] or 0
            out.append((r[0], r[1], r[2], r[3], r[4] or 0, r[5] or 0,
                        (r[6] / t) if t else 0.0, int(r[8] or 0),
                        r[9], r[10], r[11], r[12]))
        # 班级升序、同班内**最近活动时间降序**（在线的人自然浮到前面）；
        # 姓名兜底，保证并列时行序稳定（卡片/表格不会每轮刷新就换位置）
        out.sort(key=lambda r: (r[0], -(r[4] or 0), r[1]))
        return out

    # students() / _students_of_day() 共用的聚合骨架。
    # act   = 名单（谁算"这个班的学生"）
    # spot  = 该生最近一次活动所在的机位/IP（只用于展示）
    # g/lq  = reports 上的累计与"最近一题"
    # {cond} 是 reports 的 WHERE（含演示/班级/日期），{src} 是名单来源表。
    _STU_SQL = """
WITH act AS ({act}),
spot AS ({spot}),
agg AS (
    -- 累计分数只能全表聚合一次（这是语义要求）。GROUP BY 用**原列**而不是
    -- COALESCE(klass,'')，这样能吃到 idx_reports_klass_ts 的流式分组、免排序。
    SELECT klass AS nk, student AS ns, COUNT(*) AS n,
           COALESCE(SUM(score),0) AS s, COALESCE(SUM(total),0) AS t,
           COALESCE(SUM(COALESCE(seconds,0)),0) AS sec
      FROM {src} {cond} GROUP BY klass, student),
lastq AS (
    -- "最近一题"绝不能用 ROW_NUMBER 全表排序（10 万行要多花 100ms+）。
    -- 每人一次主键定位：靠 idx_reports_student_ts 反向取第一行，几十微秒。
    SELECT a.nk AS nk, a.ns AS ns, r.qid, r.score, r.total,
           COALESCE(r.seconds,0) AS sec
      FROM act a JOIN {src} r
        ON r.id = (SELECT r2.id FROM {src} r2
                    WHERE r2.student = a.ns
                      AND COALESCE(r2.klass,'') = a.nk {cond2}
                    ORDER BY r2.ts DESC, r2.id DESC LIMIT 1))
SELECT a.nk, a.ns, COALESCE(sp.host,''), COALESCE(sp.ip,''), a.last_seen,
       COALESCE(g.n,0), COALESCE(g.s,0), COALESCE(g.t,0), COALESCE(g.sec,0),
       lq.qid, COALESCE(lq.score,0), COALESCE(lq.total,0), COALESCE(lq.sec,0)
  FROM act a
  LEFT JOIN spot  sp ON sp.nk=a.nk AND sp.ns=a.ns
  LEFT JOIN agg   g  ON g.nk=a.nk  AND g.ns=a.ns
  LEFT JOIN lastq lq ON lq.nk=a.nk AND lq.ns=a.ns
"""

    def _students_of_day(self, day, include_demo=False, klass=None):
        """某一天的学生名单。

        ★ 不能拿 ``seen`` 表判断"那天谁在"：它只存**最近一次**活动，
        一个学生这节课还在用（last_seen=今天），查昨天那节课时就会把他漏掉。
        所以带日期筛选时，名单直接从**当天的 reports** 里出。
        """
        w, args0 = self._cond(include_demo, klass, day)
        # {cond} 在模板里出现两次（agg / lastq），{act} 一次、{spot} 一次 → 参数共 4 组
        sql = self._STU_SQL.format(
            act=("SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
                 " MAX(ts) AS last_seen FROM reports" + w + " GROUP BY nk, ns"),
            spot=("SELECT nk, ns, host, ip FROM ("
                  "SELECT COALESCE(klass,'') AS nk, COALESCE(student,'') AS ns,"
                  " COALESCE(host,'') AS host, COALESCE(ip,'') AS ip,"
                  " ROW_NUMBER() OVER (PARTITION BY COALESCE(klass,''),"
                  "   COALESCE(student,'') ORDER BY ts DESC, id DESC) AS rn"
                  " FROM reports" + w + ") WHERE rn=1"),
            src="reports", cond=w,
            cond2=(w.replace(" WHERE ", " AND ") if w else ""))
        rows = self.q.execute(sql, args0 * 4).fetchall()  # act+spot+agg+lastq
        out = []
        for r in rows:
            t = r[7] or 0
            out.append((r[0], r[1], r[2], r[3], r[4] or 0, r[5] or 0,
                        (r[6] / t) if t else 0.0, int(r[8] or 0),
                        r[9], r[10], r[11], r[12]))
        out.sort(key=lambda r: (r[0], -(r[4] or 0), r[1]))
        return out

    # -------------------------------- 本堂达标线 / 未达标识别（4.3.3） --------
    # 这两项都放在 flags 表里：下课归档会 DELETE reports/seen/calls，
    # 但 flags 不会被清 —— 达标线是「这一堂课的设置」，不是成绩数据。
    GOAL_KEY = "classroom_goal"      # 空 = 自动跟随本轮下发题数；数字 = 老师手改
    SEATS_KEY = "classroom_seats"    # 本堂机号范围（如 "1-56"），空 = 不检查未签到

    @staticmethod
    def seat_no(ip):
        """IP 最后一段的后两位 → 机号（与前端 StuCard.seatOf 同口径）。"""
        last = str(ip or "").strip().split(".")[-1]
        digits = re.sub(r"\D", "", last)[-2:]
        return int(digits) if digits else None

    @staticmethod
    def parse_seats(spec):
        """``"1-56" / "01,03,05-12"`` → 去重排序的机号列表（1~99）。

        机房按静态 IP 的机号排座位，老师只要写「1-56」就能覆盖整间教室；
        留空表示不检查未签到（第一次上课、或教室座位不固定时）。
        """
        out = set()
        for part in re.split(r"[,，;；\s]+", str(spec or "").strip()):
            if not part:
                continue
            m = re.fullmatch(r"(\d{1,2})(?:[-~–至](\d{1,2}))?", part)
            if not m:
                continue
            a = int(m.group(1))
            b = int(m.group(2) or a)
            if b < a:
                a, b = b, a
            for n in range(max(1, a), min(99, b) + 1):
                out.add(n)
        return sorted(out)

    def goal_state(self):
        """本堂达标线 ``{goal, manual, auto, assignCount}``。

        默认跟随本轮下发题数（没下发时至少 1 题）；老师手改过就以手改值为准，
        直到点「自动」或下一堂课重新上课为止。
        """
        raw = (self.get_flag(self.GOAL_KEY) or "").strip()
        try:
            manual = int(raw)
        except (TypeError, ValueError):
            manual = 0
        if not 1 <= manual <= 30:
            manual = 0
        try:
            a = self.assign_get()
            n = len(a["ids"]) if a else 0
        except Exception:
            n = 0
        return {"goal": manual or max(1, n), "manual": manual,
                "auto": manual == 0, "assignCount": n}

    def set_goal(self, n=None):
        """设达标线；``None / 0 / "auto"`` = 回到自动跟随下发题数。"""
        if n is None or str(n).strip().lower() in ("", "0", "auto"):
            self.set_flag(self.GOAL_KEY, "")
        else:
            try:
                v = max(1, min(30, int(n)))
            except (TypeError, ValueError):
                v = 1
            self.set_flag(self.GOAL_KEY, str(v))
        return self.goal_state()

    def seats_spec(self):
        return (self.get_flag(self.SEATS_KEY) or "").strip()

    def set_seats(self, spec):
        self.set_flag(self.SEATS_KEY, str(spec or "").strip()[:60])

    def unsigned_seats(self, sk=None, since=0):
        """机号范围里**本堂没有签到**的机位（学生端没开 / 没登记 / 断网）。

        这些机位连 seen 都没有，靠成绩表永远发现不了 —— 座位表是唯一分母。
        """
        spec = self.seats_spec()
        seats = self.parse_seats(spec)
        if not seats:
            return []
        if sk is None and not since:
            sk, since = self.classroom_scope()
        sql = "SELECT ip FROM seen WHERE 1=1"
        args = []
        if sk:
            sql += " AND klass=?"
            args.append(sk)
        if since:
            sql += " AND last_seen>=?"
            args.append(int(since))
        try:
            rows = self.q.execute(sql, args).fetchall()
        except Exception:
            rows = []
        taken = {n for n in (self.seat_no(r[0]) for r in rows) if n}
        return [n for n in seats if n not in taken]

    def answered_map(self, sk=None, since=0):
        """``{(班级, 姓名): 本堂去重作答题数}``。

        分子只认 ``reports``（自主评分产生的成绩）；分母在 :meth:`roster` 里
        来自 ``seen``。两者相减就是「谁没做 / 做少了」，不需要新增任何采集。
        """
        parts = ["COALESCE(demo,0)=0"]
        args = []
        if sk:
            parts.append("klass=?")
            args.append(sk)
        if since:
            parts.append("ts>=?")
            args.append(int(since))
        try:
            rows = self.q.execute(
                "SELECT COALESCE(klass,''), student, COUNT(DISTINCT qid) "
                "FROM reports WHERE " + " AND ".join(parts) +
                " GROUP BY 1,2", args).fetchall()
        except Exception:
            return {}
        return {(r[0] or "", r[1] or ""): int(r[2] or 0) for r in rows}

    def roster(self, sk=None, since=0, klass=None, day=None):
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
                rows = self.q.execute(sql, args).fetchall()
            except Exception:
                rows = []
        else:
            rows = [(r[0], r[1], r[2], r[3], r[4])
                    for r in self.students(None, False, klass, day)]
        g = self.goal_state()["goal"] if since else 0
        ans = self.answered_map(sk, since)
        out = []
        for (k, stu, host, ip, _ts) in rows:
            if not stu:
                continue
            n = int(ans.get((k, stu), 0))
            level = "ok" if not g or n >= g else ("zero" if n == 0 else "below")
            out.append({"klass": k, "student": stu, "host": host or "",
                        "ip": ip or "", "seat": self.seat_no(ip),
                        "answered": n, "goal": g, "level": level})
        out.sort(key=lambda r: (r["seat"] if r["seat"] is not None else 999,
                                r["student"]))
        return out

    def below_goal_list(self, people=None):
        """未达标名单（带姓名机号，**只写进教师机本地的成绩归档**）。"""
        rows = people if people is not None else self.roster()
        out = []
        for r in rows:
            if r["level"] not in ("zero", "below"):
                continue
            seat = r.get("seat")
            out.append({
                "机号": ("%02d" % seat) if seat else "",
                "姓名": r["student"],
                "作答": r["answered"],
                "达标线": r["goal"],
                "状态": "零作答" if r["level"] == "zero" else "未达标",
            })
        return out

    # ------------------------------------------------ 班级簿（不随下课清空）
    KLASS_BOOK_KEY = "klass_book"

    def klass_book(self):
        """老师用过的班级名（最近用排最前）。

        ★ 为什么必须有这份名单：:meth:`classes` 原本只读 reports / seen 里
          「出现过的班级」，可下课归档会 ``DELETE FROM reports/seen/calls``
          —— 于是**每堂课上课前**（恰恰是要点「上课」选班的时候）班级下拉
          必然是空的。班级名单属于老师的**配置**，不属于成绩数据，必须独立
          保存，且不受下课归档 / 清空数据影响。
        """
        try:
            v = json.loads(self.get_flag(self.KLASS_BOOK_KEY) or "[]")
            if not isinstance(v, list):
                return []
            return [str(x).strip() for x in v if str(x).strip()][:40]
        except Exception:
            return []

    def remember_klass(self, name):
        """记住一次上课用的班级名：去重、最近用排最前、最多留 40 个。"""
        s = str(name or "").strip()[:40]
        book = self.klass_book()
        if s:
            book = [x for x in book if x != s]
            book.insert(0, s)
            book = book[:40]
            self.set_flag(self.KLASS_BOOK_KEY,
                          json.dumps(book, ensure_ascii=False))
        # classes() 有 900 秒缓存，可能还存着「空名单」—— 必须立即作废，
        # 否则老师刚上完课，下一次打开弹窗还是没有候选班级。
        with self._cache_lock:
            for k in [k for k in self._cache if k and k[0] == "classes"]:
                self._cache.pop(k, None)
            self._known["classes"] = set(book)
        return book

    def forget_klass(self, name):
        """从班级簿移除（输错名字时用）；不影响成绩表里已有的班级。"""
        s = str(name or "").strip()
        book = [x for x in self.klass_book() if x != s]
        self.set_flag(self.KLASS_BOOK_KEY,
                      json.dumps(book, ensure_ascii=False))
        with self._cache_lock:
            for k in [k for k in self._cache if k and k[0] == "classes"]:
                self._cache.pop(k, None)
            self._known["classes"] = None
        return book

    def classes(self):
        """班级清单：老师用过的班级簿 + 成绩库里出现过的班级。

        ★ 4.3.2：班级簿排在前面（最近用优先），成绩库里的新班级追加在后。
          这样上课前即使库是空的，下拉也有老师上次用过的班级可选。
        """
        key = ("classes",)
        hit = self._cache_get(key)
        if hit is not None:
            return list(hit)
        rows = self.q.execute(
            "SELECT DISTINCT klass FROM seen WHERE COALESCE(klass,'')<>''"
            " UNION SELECT DISTINCT klass FROM reports"
            " WHERE COALESCE(klass,'')<>'' ORDER BY 1").fetchall()
        from_data = [r[0] for r in rows if r[0]]
        out = self.klass_book()
        seen = set(out)
        out += [k for k in from_data if k not in seen]
        with self._cache_lock:
            self._known["classes"] = set(out)
        self._cache_set(key, out, 900.0)
        return list(out)

    # ------------------------------------------------ 学生名单（5.0.5 花名册）
    ROSTER_STRICT_KEY = "roster_strict"

    def roster_strict(self) -> bool:
        """「不在名单就不让登记」是否开启（默认开）。

        ★ 关掉的场景：借班上课、临时听课、名单还没整理好。关掉后学生端一律放行，
          教师端仍然会标「未在名单」，只是不拦人。
        """
        return (self.get_flag(self.ROSTER_STRICT_KEY) or "1") != "0"

    def roster_set_strict(self, on: bool):
        self.set_flag(self.ROSTER_STRICT_KEY, "1" if on else "0")

    def roster_rows(self, klass=None):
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
                for r in self.q.execute(sql, args).fetchall()]

    def roster_counts(self, klass=None):
        """{班级: 人数}，给班级下拉显示用。"""
        sql = "SELECT klass, COUNT(*) FROM roster"
        args = []
        if klass:
            sql += " WHERE klass=?"
            args.append(klass)
        sql += " GROUP BY klass ORDER BY klass"
        return {r[0]: r[1] for r in self.q.execute(sql, args).fetchall()}

    def roster_has(self, klass, student) -> bool:
        r = self.q.execute(
            "SELECT 1 FROM roster WHERE klass=? AND student=? LIMIT 1",
            (klass, student)).fetchone()
        return bool(r)

    def roster_check(self, klass, student) -> str:
        """学生端登记校验：``ok`` / ``unknown`` / ``no_roster``。

        ★ ``no_roster``（该班一个人都没录）与 ``unknown``（有这个班、但没这个人）
          必须分开：前者是"老师还没导入"，学生端应**降级放行**；后者才是"名字错了"。
        """
        k = str(klass or "").strip()
        n = str(student or "").strip()
        if not k or not n:
            return "unknown"
        try:
            cnt = self.q.execute(
                "SELECT COUNT(*) FROM roster WHERE klass=?", (k,)).fetchone()[0]
        except Exception:
            return "no_roster"
        if not cnt:
            return "no_roster"
        return "ok" if self.roster_has(k, n) else "unknown"

    def _roster_next_seq(self, klass, student) -> int:
        """同班同名已存在几个 → 下一个 seq。"""
        r = self.q.execute(
            "SELECT COUNT(*) FROM roster WHERE klass=? AND student=?",
            (klass, student)).fetchone()
        return int(r[0] or 0)

    def roster_add(self, klass, student, seat="", source="manual",
                   batch=None) -> str:
        """加一个人；已存在（同班同名）就返回 ``exists``，不重复占位。"""
        k = str(klass or "").strip()
        n = str(student or "").strip()
        if not k or not n:
            return "invalid"
        if self.roster_has(k, n):
            return "exists"
        seq = self._roster_next_seq(k, n)
        self.con.execute(
            "INSERT OR IGNORE INTO roster"
            "(klass, student, seq, seat, source, batch, updated_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (k, n, seq, str(seat or "").strip(), source, batch or "",
             int(time.time())))
        self.con.commit()
        self._roster_touch()
        return "added"

    def roster_update(self, rid, klass, student, seat="") -> bool:
        """按 id 改一行（改名 / 换班 / 改机号）。改重了（同班同名）则拒绝。"""
        k = str(klass or "").strip()
        n = str(student or "").strip()
        if not k or not n:
            return False
        dup = self.q.execute(
            "SELECT id FROM roster WHERE klass=? AND student=? AND id<>? LIMIT 1",
            (k, n, int(rid))).fetchone()
        if dup:
            return False
        self.con.execute(
            "UPDATE roster SET klass=?, student=?, seat=?, updated_at=? WHERE id=?",
            (k, n, str(seat or "").strip(), int(time.time()), int(rid)))
        self.con.commit()
        self._roster_touch()
        return True

    def roster_delete(self, rid) -> bool:
        cur = self.con.execute("DELETE FROM roster WHERE id=?", (int(rid),))
        self.con.commit()
        self._roster_touch()
        return bool(cur.rowcount)

    def roster_import(self, rows, source="paste", batch=None):
        """批量导入：``rows`` = [(班级, 姓名, 机号)] 原始文本。

        返回 ``{"added": n, "exists": n, "invalid": [{"klass","student","why"}]}``。
        格式校验走 ``src/validate.py``（与学生端同一套规则），
        **不合格的行不静默丢弃**，逐条回给界面标红。
        """
        from .. import validate
        added = exists = 0
        invalid = []
        for raw_k, raw_n, raw_seat in rows:
            ok, k, n, tip = validate.check_identity(raw_k, raw_n)
            if not ok:
                invalid.append({"klass": str(raw_k or "").strip(),
                                "student": str(raw_n or "").strip(),
                                "why": tip or "格式不合规"})
                continue
            r = self.roster_add(k, n, raw_seat or "", source, batch)
            if r == "added":
                added += 1
            elif r == "exists":
                exists += 1
        return {"added": added, "exists": exists, "invalid": invalid}

    def roster_undo(self, batch) -> int:
        """撤销一次导入（按批次号删除）。返回删除行数。"""
        if not batch:
            return 0
        cur = self.con.execute("DELETE FROM roster WHERE batch=?", (str(batch),))
        self.con.commit()
        self._roster_touch()
        return int(cur.rowcount or 0)

    def roster_orphans(self, klass=None, limit=200):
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
        for k, n, c, t in self.q.execute(sql, args).fetchall():
            if not self.roster_has(k, n):
                # 该班有名单才叫"未在名单"；整班没名单时这是"还没导入"，不催人
                cnt = self.q.execute(
                    "SELECT COUNT(*) FROM roster WHERE klass=?", (k,)).fetchone()[0]
                out.append({"klass": k, "student": n, "count": c,
                            "ts": t or 0, "hasRoster": bool(cnt)})
        return out

    def roster_history(self, klass=None, limit=300):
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
                for r in self.q.execute(sql, args).fetchall()]

    def _roster_touch(self):
        """名单变了 → 让学生端缓存里的 ver 变（用时间戳当版本号）。"""
        try:
            self.set_flag("roster_ver", str(int(time.time() * 1000)))
        except Exception:
            pass

    # ------------------------------------------------ 座位表（5.0.7）
    # 口径（用户拍板）：**座位由老师指定**，不是学生自己挑；改完就记下来，
    # 下节课默认沿用（座位存在 roster.seat，随名单一起持久化）。
    # 机号来源维持 IP 末两位（机房每台机器固定 IP，够稳）。

    @staticmethod
    def _seat_key(v) -> str:
        """座位号统一成两位字符串（"7"→"07"），空值→空串。"""
        s = str(v or "").strip()
        if not s:
            return ""
        digits = "".join(ch for ch in s if ch.isdigit())
        if not digits:
            return ""
        try:
            n = int(digits)
        except Exception:
            return ""
        return ("%02d" % n) if 0 < n < 100 else ""

    def seat_map(self, klass):
        """该班座位表：``{座号: {"id","student"}}`` + ``{学生: 座号}``。"""
        rows = self.roster_rows(klass or None) if klass else []
        by_seat, by_name = {}, {}
        for r in rows:
            sk = self._seat_key(r.get("seat"))
            if not sk:
                continue
            by_seat[sk] = {"id": r["id"], "student": r["student"]}
            by_name.setdefault(r["student"], sk)
        return by_seat, by_name

    def seat_plan(self, klass):
        """给界面用：名单 + 座位 + 最近调整。"""
        k = str(klass or "").strip()
        by_seat, by_name = self.seat_map(k)
        rows = self.roster_rows(k)
        unseated = [{"id": r["id"], "student": r["student"]}
                    for r in rows if not self._seat_key(r.get("seat"))]
        return {"rows": rows, "bySeat": by_seat, "byName": by_name,
                "unseated": unseated,
                "log": self.seat_history(k, 12),
                "count": len(rows), "seated": len(by_seat)}

    def _seat_log(self, klass, student, frm, to, kind=""):
        try:
            self.con.execute(
                "INSERT INTO seat_log(klass, student, from_seat, to_seat, kind, ts)"
                " VALUES(?,?,?,?,?,?)",
                (klass, student, frm, to, kind, int(time.time())))
            self.con.commit()
        except Exception:
            pass

    def seat_history(self, klass, limit=12):
        sql = ("SELECT student, from_seat, to_seat, kind, ts FROM seat_log"
               + (" WHERE klass=?" if klass else "")
               + " ORDER BY ts DESC LIMIT ?")
        args = ([klass] if klass else []) + [int(limit)]
        return [{"student": r[0], "from": r[1] or "", "to": r[2] or "",
                 "kind": r[3] or "", "ts": r[4] or 0}
                for r in self.q.execute(sql, args).fetchall()]

    def seat_set(self, klass, student, seat, kind="manual", quiet=False):
        """把某人放到某个座位；该座位原来的人**不自动挪走**，由调用方决定。"""
        k = str(klass or "").strip()
        n = str(student or "").strip()
        sk = self._seat_key(seat)
        if not (k and n):
            return False
        row = self.q.execute(
            "SELECT id, seat FROM roster WHERE klass=? AND student=? LIMIT 1",
            (k, n)).fetchone()
        if not row:
            return False
        old = self._seat_key(row[1])
        self.con.execute(
            "UPDATE roster SET seat=?, updated_at=? WHERE id=?",
            (sk, int(time.time()), row[0]))
        self.con.commit()
        if not quiet and old != sk:
            self._seat_log(k, n, old, sk, kind)
        return True

    def seat_swap(self, klass, seat_a, seat_b):
        """两个座位互换（任一边为空就是"搬过去"）。"""
        k = str(klass or "").strip()
        a, b = self._seat_key(seat_a), self._seat_key(seat_b)
        if not (k and a and b) or a == b:
            return False
        by_seat, _ = self.seat_map(k)
        pa, pb = by_seat.get(a), by_seat.get(b)
        if not pa and not pb:
            return False
        if pa:
            self.seat_set(k, pa["student"], b, "swap", quiet=True)
        if pb:
            self.seat_set(k, pb["student"], a, "swap", quiet=True)
        names = " ↔ ".join([x for x in [(pa or {}).get("student", ""),
                                        (pb or {}).get("student", "")] if x])
        self._seat_log(k, names, a, b, "swap")
        return True

    def seat_clear(self, klass, seat):
        k = str(klass or "").strip()
        sk = self._seat_key(seat)
        by_seat, _ = self.seat_map(k)
        occ = by_seat.get(sk)
        if not occ:
            return False
        self.con.execute(
            "UPDATE roster SET seat='', updated_at=? WHERE id=?",
            (int(time.time()), occ["id"]))
        self.con.commit()
        self._seat_log(k, occ["student"], sk, "", "clear")
        return True

    def seat_place(self, klass, seat, student):
        """把某人安排到某座：该座原来的人 → 如果这人原来有座就跟他换，否则清出来。"""
        k = str(klass or "").strip()
        n = str(student or "").strip()
        sk = self._seat_key(seat)
        if not (k and n and sk):
            return False
        by_seat, by_name = self.seat_map(k)
        occ = (by_seat.get(sk) or {}).get("student", "")
        mine = by_name.get(n, "")
        if occ == n:
            return True
        if occ:
            if mine:
                self.seat_set(k, occ, mine, "swap", quiet=True)
            else:
                self.seat_clear(k, sk)
        return self.seat_set(k, n, sk, "place")

    def seat_auto(self, klass, start=1):
        """按名单顺序（姓名排序）从 start 号起依次排座 —— 第一次用的"一键排座"。"""
        k = str(klass or "").strip()
        if not k:
            return 0
        rows = self.roster_rows(k)
        n = 0
        for i, r in enumerate(rows):
            self.seat_set(k, r["student"], str(int(start) + i), "auto", quiet=True)
            n += 1
        if n:
            self._seat_log(k, "", "", "%d 号起共 %d 人" % (int(start), n), "auto")
        return n

    def seat_from_online(self, klass):
        """按**当前在线机器**回填座位：学生已经坐好了，老师点一下即可成表。

        取 seen 里最近一次心跳的 ip → 机号；只处理本班、且能解析出机号的记录。
        """
        k = str(klass or "").strip()
        if not k:
            return 0
        rows = self.q.execute(
            "SELECT student, ip, MAX(last_seen) FROM seen"
            " WHERE klass=? GROUP BY student", (k,)).fetchall()
        n = 0
        for student, ip, _ts in rows:
            sk = self._seat_key(self.seat_no(ip))
            if not sk:
                continue
            if self.seat_set(k, student, sk, "from_online", quiet=True):
                n += 1
        if n:
            self._seat_log(k, "", "", "按当前在线回填 %d 人" % n, "from_online")
        return n

    def seat_clear_all(self, klass):
        k = str(klass or "").strip()
        if not k:
            return 0
        cur = self.con.execute(
            "UPDATE roster SET seat='', updated_at=? WHERE klass=? AND COALESCE(seat,'')<>''",
            (int(time.time()), k))
        self.con.commit()
        self._seat_log(k, "", "", "清空座位表", "clear_all")
        return int(cur.rowcount or 0)

    def check_seat(self, klass, student, seat_no):
        """座位判定：``ok`` / ``wrong_seat``（附带 occupant / mine）。

        规则（老师指定座位 → 就该按座位坐）：
          · 该班没排座位表        → 不校验座位（老师还没排，别耽误上课）
          · 取不到机号            → 不校验（IP 异常不是学生的错）
          · 这台机器就是他自己    → 过
          · 这台机器是别人        → wrong_seat（带 occupant 与 mine）
          · 这台机器空着、但他有指定座位 → wrong_seat（带 mine，让他回自己座位）
          · 这台机器空着、他也没指定座位 → 过（允许自由入座）
        """
        k = str(klass or "").strip()
        n = str(student or "").strip()
        sk = self._seat_key(seat_no)
        if not (k and n and sk):
            return {"status": "ok"}
        try:
            by_seat, by_name = self.seat_map(k)
        except Exception:
            return {"status": "ok"}
        if not by_seat:
            return {"status": "ok"}
        mine = by_name.get(n, "")
        occ = (by_seat.get(sk) or {}).get("student", "")
        if occ == n:
            return {"status": "ok", "seat": sk, "mine": mine}
        if occ:
            return {"status": "wrong_seat", "seat": sk, "occupant": occ, "mine": mine}
        if mine and mine != sk:
            return {"status": "wrong_seat", "seat": sk, "occupant": "", "mine": mine}
        return {"status": "ok", "seat": sk, "mine": mine}

    def roster_ver(self) -> str:
        return self.get_flag("roster_ver") or "0"

    def days(self, klass=None):
        """库里有成绩的**日期**（'YYYY-MM-DD'，新的在前），供界面下拉。
        同一个班不同日期是不同一节课 —— 班级筛选之上还要能按"哪节课"看。
        传 ``klass`` 时只列这个班有课的日子（换个班下拉跟着变，不会选到空课）。

        ★ 缓存：``date(ts,...)`` 套在列上，索引帮不上忙，每次都要全表扫
          （6.5 万行 18ms、10 万行 30ms）。而日期清单一天才多一条，
          只有真的跨天（或换班）才需要重算。
        """
        key = ("days", klass or "")
        hit = self._cache_get(key)
        if hit is not None:
            return list(hit)
        sql = ("SELECT DISTINCT " + _DAY + " FROM reports WHERE "
               + _DAY + " IS NOT NULL")
        args = []
        if klass:
            sql += " AND klass=?"
            args.append(klass)
        sql += " ORDER BY 1 DESC"
        out = [r[0] for r in self.q.execute(sql, args).fetchall() if r[0]]
        # ★ 按班查到的日期是这个班的子集，但仍可以拿来登记"已知日期"：
        #   登记偏少只会让某天真出现时多算一次（无害），绝不会算错。
        #   反过来（只在查全量时登记）会害死缓存——老师选了班级后永远命中不了。
        with self._cache_lock:
            self._known["days"] = set(out)
        self._cache_set(key, out, 900.0)
        return list(out)

    def classroom_scope(self):
        """课中范围 ``(klass, since)``；未上课返回 ``(None, 0)``。

        ★ 4.3.1「顶栏筛选治本」：上课就是一次**课堂周期的开始**。从这一刻
          起教师端只看「本班 + 上课之后上报的成绩」，调用方传来的班级 / 日期
          筛选在课中一律作废 —— 那两个下拉是历史遗留，课中留着只会让人误以为
          换一下就能翻到别的班 / 上节课。下课把 session 清空，界面自动回到
          可以翻历史的常态。

          所有统计查询都走 :meth:`_parts`，所以这里改一处，学生页 / 概览 /
          排名 / 错题 / 题号清单的口径**必然一致**，不会某页漏掉。
        """
        try:
            s = self.session() or {}
        except Exception:
            return None, 0
        since = int(s.get("started_at") or 0)
        if not since:
            return None, 0
        return (str(s.get("klass") or "").strip() or None, since)

    def _cond(self, include_demo, klass=None, day=None):
        """拼 WHERE 子句：排除演示 + 课堂周期 / 班级 / 日期。返回 ``(sql, args)``。

        ★ 参数顺序必须与 parts 的 append 顺序一致（演示无参数、班级、日期）。
        """
        parts, args = self._parts(include_demo, klass, day)
        return (" WHERE " + " AND ".join(parts) if parts else ""), args

    def _parts(self, include_demo, klass=None, day=None):
        """筛选条件零件 ``(parts, args)``，供还要再追加条件的查询复用。"""
        parts, args = [], []
        if not include_demo:
            parts.append("COALESCE(demo,0)=0")
        sk, since = self.classroom_scope()
        if since:
            # 课中：强制本堂口径（本班 + 上课之后），忽略外部 klass / day
            if sk:
                parts.append("klass=?")
                args.append(sk)
            parts.append("ts>=?")
            args.append(since)
            return parts, args
        if klass:
            parts.append("klass=?")
            args.append(klass)
        if day:
            # ★ 用 ts 区间，不写 date(ts,...)=?：后者在列上套函数，索引全废。
            lo, hi = _day_range(day)
            parts.append("ts>=? AND ts<?")
            args.extend((lo, hi))
        return parts, args

    @staticmethod
    def _where(include_demo):
        """是否排除"教师机本机演示"记录（默认排除）。"""
        return "" if include_demo else " WHERE COALESCE(demo,0)=0"

    def overview(self, include_demo=False, klass=None, day=None):
        """概览卡片用的几个总数。"""
        w, args = self._cond(include_demo, klass, day)
        row = self.q.execute(
            # ★ 认人不认机：按 (班级, 姓名) 去重，与学生页口径一致
            "SELECT COUNT(*), COUNT(DISTINCT COALESCE(klass,'')||'@'||student),"
            " COALESCE(SUM(score),0), COALESCE(SUM(total),0),"
            " SUM(CASE WHEN total>0 AND score>=total-0.0001 THEN 1 ELSE 0 END),"
            " COUNT(DISTINCT qid), COALESCE(SUM(COALESCE(seconds,0)),0)"
            " FROM reports" + w, args).fetchone()
        n, stu, s, t, full, nq, sec = row or (0, 0, 0, 0, 0, 0, 0)
        return {
            "reports": n or 0,
            "students": stu or 0,
            "rate": (s / t) if t else 0.0,
            "full": full or 0,
            "full_rate": (full / n) if n else 0.0,
            "questions": nq or 0,
            "seconds": int(sec or 0),
            "avg_seconds": int(sec / n) if n else 0,
        }

    def overview_bundle(self, include_demo=False, klass=None, day=None,
                        bins=10, hard_limit=8):
        """概览页四块内容**一次扫描**全算出来。

        返回 ``{"ov": overview(), "dist": score_dist(), "subjects":
        subject_rates(), "hard": hard_questions()}`` —— 与那四个方法逐字段等价。

        ★ 为什么合并：这四项的过滤条件完全相同，分开查就是**把同一张表扫四遍**。
          实测 6.5 万条时四趟 210ms，合并成一趟扫描 + 一遍 Python 汇总约 70ms。
          概览是首屏、且每 5 秒被动刷新一次，这 140ms 直接决定"跟不跟手"。
        """
        w, args = self._cond(include_demo, klass, day)
        cur = self.q.execute(
            "SELECT score, total, COALESCE(seconds,0), COALESCE(klass,''),"
            " student, COALESCE(subject,''), qid, COALESCE(qtitle,'')"
            " FROM reports" + w, args)
        n = 0
        s = t = sec = 0.0
        full = 0
        people, qids = set(), set()
        step = 100.0 / bins
        cnt = [0] * bins
        subs, qs = {}, {}
        for sc, tt, se, kl, stu, subj, qid, title in cur:
            sc = sc or 0.0
            tt = tt or 0.0
            n += 1
            s += sc
            t += tt
            sec += se or 0
            if tt > 0 and sc >= tt - 0.0001:
                full += 1
            if stu:                     # 与 SQL 的 ||student 语义对齐：NULL 不计
                people.add(kl + "@" + stu)
            if qid is not None:
                qids.add(qid)
            if tt > 0:
                i = int((sc / tt * 100.0) // step)
                cnt[min(bins - 1, max(0, i))] += 1
            a = subs.get(subj)
            if a is None:
                a = subs[subj] = [0, 0.0, 0.0]
            a[0] += 1
            a[1] += sc
            a[2] += tt
            q = qs.get(qid)
            if q is None:
                # [人次, 分数和, 满分和, 题面, 科目]；科目取首次出现的那一行，
                # 与 hard_questions 的 "GROUP BY qid 里取任意一行" 口径一致
                q = qs[qid] = [0, 0.0, 0.0, "", subj]
            q[0] += 1
            q[1] += sc
            q[2] += tt
            if title and not q[3]:
                q[3] = title
        # 人次太少的不算"难"（可能只是个别人做错），至少 2 人次才进榜
        hard = [(k, v[4], v[3], v[0], (v[1] / v[2]) if v[2] else 0.0)
                for k, v in qs.items() if v[0] >= 2]
        hard.sort(key=lambda r: (r[4], str(r[0])))
        return {
            "ov": {"reports": n, "students": len(people),
                   "rate": (s / t) if t else 0.0, "full": full,
                   "full_rate": (full / n) if n else 0.0,
                   "questions": len(qids), "seconds": int(sec),
                   "avg_seconds": int(sec / n) if n else 0},
            "dist": [(str(int(i * step)), cnt[i]) for i in range(bins)],
            "subjects": sorted(
                [(k, v[0], (v[1] / v[2]) if v[2] else 0.0)
                 for k, v in subs.items()], key=lambda r: -r[1]),
            "hard": hard[:hard_limit],
        }

    def session_view(self, klass=None, goal=0, bins=10):
        """本堂（本轮下发之后）的逐题进度 + 计数 —— 概览页「堂课驾驶舱」数据源。

        ★ 为什么单独一个方法：``overview_bundle`` 是"按班级/日期"的口径，一堂课
          里老师可能上午下午各一班，按天算会把两堂课混在一起；而本堂的权威切分
          是 ``assign.base_id``（下发那一刻的报告 id 水位线，见 4.3.1）。
          这里只扫 ``id > base_id``，课中/课后（下课前的这一瞬间）都准确。

        返回 ``{"questions": [...], "submitted", "rate", "full", "dist",
        "subjects", "reports", "base_id"}``；逐题含 ``n / rate / full``。
        """
        a = self.assign_get() or {}
        base = int(a.get("base_id") or 0)
        ids = [int(x) for x in (a.get("ids") or [])]
        kk = a.get("klass") or klass or ""
        since = int((self.session() or {}).get("started_at") or 0)
        if not a and not since:
            return {"assign": None, "klass": kk, "base_id": 0,
                    "goal": int(goal or 0), "questions": [], "reports": 0,
                    "submitted": 0, "full": 0, "rate": 0.0,
                    "dist": [(str(int(i * 100.0 / bins)), 0)
                             for i in range(bins)],
                    "subjects": [], "on": False}
        # 「本堂」= 上课之后 **且** 本轮下发之后。两个条件都要：
        #   · 只有 base_id 时，上一堂遗留的、上课前就存在的行会被算进来；
        #   · 只有 started_at 时，同一堂课连发两轮会串（见 4.3.1 的水位线）。
        parts = []
        args = []
        if a:
            parts.append("id>?")
            args.append(base)
        if since:
            parts.append("ts>=?")
            args.append(since)
        parts.append("COALESCE(demo,0)=0")
        if kk:
            parts.append("klass=?")
            args.append(kk)
        try:
            cur = self.q.execute(
                "SELECT qid, COALESCE(qtitle,''), COALESCE(subject,''),"
                " COALESCE(score,0), COALESCE(total,0), COALESCE(student,'')"
                " FROM reports WHERE " + " AND ".join(parts) + " ORDER BY id",
                args)
            rows = cur.fetchall()
        except Exception:
            rows = []
        step = 100.0 / bins
        # ★ 同一学生对同一题可能反复提交（重做 / 补发），逐题统计要**按人取最后一次**，
        #   否则 n 会随着重做次数虚涨、满分人数也会重复计。
        last1 = {}
        for qid, title, subj, sc, tt, stu in rows:
            last1[(stu, qid)] = (qid, title or "", subj or "",
                                 sc or 0.0, tt or 0.0)
        per = {}          # qid -> [人次, 分和, 满分和, 满分人次, 题面, 科目]
        subs = {}
        people = set()
        cnt = [0] * bins
        s = t = 0.0
        full = 0
        for (stu, qid), (qid2, title, subj, sc, tt) in last1.items():
            ok = tt > 0 and sc >= tt - 0.0001
            if stu:
                people.add(stu)
            s += sc
            t += tt
            if ok:
                full += 1
            if tt > 0:
                cnt[min(bins - 1, max(0, int((sc / tt * 100.0) // step)))] += 1
            v = per.get(qid)
            if v is None:
                v = per[qid] = [0, 0.0, 0.0, 0, title, subj]
            v[0] += 1
            v[1] += sc
            v[2] += tt
            if ok:
                v[3] += 1
            a2 = subs.get(subj)
            if a2 is None:
                a2 = subs[subj] = [0, 0.0, 0.0]
            a2[0] += 1
            a2[1] += sc
            a2[2] += tt
        questions = []

        def _one(qid, v):
            return {"qid": qid, "title": v[4], "subject": v[5], "n": v[0],
                    "rate": round(v[1] / v[2], 3) if v[2] else 0.0,
                    "full": v[3]}

        for qid in ids:
            v = per.get(qid)
            questions.append(_one(qid, v) if v else
                             {"qid": qid, "title": "", "subject": "", "n": 0,
                              "rate": 0.0, "full": 0})
        # 下发列表里没有、但本轮真交上来的题也带上（老师可能口头让学生做了别的题）
        for qid, v in per.items():
            if qid not in ids:
                questions.append(_one(qid, v))
        return {
            "assign": a or None,
            "klass": kk,
            "base_id": base,
            "on": True,
            "goal": int(goal or 0),
            "questions": questions,
            "reports": len(rows),
            "submitted": len(people),
            "full": full,
            "rate": round(s / t, 3) if t else 0.0,
            "dist": [(str(int(i * step)), cnt[i]) for i in range(bins)],
            # ★ 展开成字典：前端按 s.subject / s.rate 读，裸数组会渲染成 NaN%
            #   （/overview 也是这么展开的，两处保持一致）
            "subjects": sorted(
                [{"subject": k, "n": v[0],
                  "rate": round(v[1] / v[2], 3) if v[2] else 0.0}
                 for k, v in subs.items()], key=lambda r: -r["n"]),
        }

    def lesson_last(self, klass=None):
        """最近一堂**已归档**课的成绩摘要 —— 概览页「与上一堂比」用。"""
        sql = ("SELECT id, COALESCE(klass,''), COALESCE(label,''),"
               " COALESCE(started_at,0), COALESCE(ended_at,0) FROM lessons")
        args = []
        if klass:
            sql += " WHERE klass=?"
            args.append(klass)
        sql += " ORDER BY id DESC LIMIT 1"
        try:
            r = self.q.execute(sql, args).fetchone()
        except Exception:
            return None
        if not r:
            return None
        lid, k, label, st, en = r
        try:
            rows = self.q.execute(
                "SELECT COALESCE(score,0), COALESCE(total,0), COALESCE(student,'')"
                " FROM lesson_reports WHERE lesson_id=?", (lid,)).fetchall()
        except Exception:
            rows = []
        n = len(rows)
        s = sum(x[0] for x in rows)
        t = sum(x[1] for x in rows)
        full = sum(1 for sc, tt, _ in rows if tt > 0 and sc >= tt - 0.0001)
        return {"lesson_id": lid, "klass": k, "label": label,
                "started_at": st, "ended_at": en, "reports": n,
                "people": len({x[2] for x in rows if x[2]}),
                "rate": round(s / t, 3) if t else 0.0, "full": full}

    def score_dist(self, include_demo=False, bins=10, klass=None, day=None):
        """得分率分布：[(档位标签, 人次)]，用于直方图。
        按**每条记录**的得分率分档（不是按人），这样能看出"多数提交落在哪档"。
        """
        w, args = self._cond(include_demo, klass, day)
        rows = self.q.execute(
            "SELECT score, total FROM reports"
            + (w or " WHERE 1=1") + " AND total>0", args).fetchall()
        step = 100.0 / bins
        cnt = [0] * bins
        for sc, tt in rows:
            try:
                r = float(sc) / float(tt) * 100.0
            except Exception:
                continue
            i = int(r // step)
            cnt[min(bins - 1, max(0, i))] += 1
        # 标签只写下界数字：写成 "0-10%" 在窄窗口下 10 个标签会挤成一团
        return [(str(int(i * step)), cnt[i]) for i in range(bins)]

    def subject_rates(self, include_demo=False, klass=None, day=None):
        """各科目得分率：[(科目, 作答人次, 平均得分率)]"""
        w, args = self._cond(include_demo, klass, day)
        rows = self.q.execute(
            "SELECT subject, COUNT(*), COALESCE(SUM(score),0),"
            " COALESCE(SUM(total),0) FROM reports"
            + w + " GROUP BY subject", args).fetchall()
        out = [(s or "", n, (sc / tt) if tt else 0.0) for s, n, sc, tt in rows]
        out.sort(key=lambda r: -r[1])
        return out

    def hard_questions(self, limit=10, include_demo=False, klass=None,
                     day=None):
        """得分率最低的题（最该讲的题）：[(题号, 科目, 标题, 人次, 得分率)]"""
        w, args = self._cond(include_demo, klass, day)
        rows = self.q.execute(
            "SELECT qid, subject, MAX(COALESCE(qtitle,'')), COUNT(*),"
            " COALESCE(SUM(score),0), COALESCE(SUM(total),0) FROM reports"
            + w + " GROUP BY qid", args).fetchall()
        out = []
        for qid, subj, title, n, sc, tt in rows:
            out.append((qid, subj or "", title or "", n, (sc / tt) if tt else 0.0))
        # 人次太少的不算"难"（可能只是个别人做错），至少 2 人次才进榜
        out = [r for r in out if r[3] >= 2]
        out.sort(key=lambda r: r[4])
        return out[:limit]

    def question_list(self, include_demo=False, klass=None, day=None):
        """本作用域内有上报的题号清单，供「按题排名」下拉：``[(qid, 标题)]``，按 qid 升序。

        只列学生真正交过的题，老师选起来不会落到空题上。

        ★ 缓存：``GROUP BY qid`` 要扫一遍全表（6.5 万行 79ms），而题号清单
          就是题库里那几十道题，一学期都不会变。只有新题号第一次出现才作废。
        """
        key = ("qlist", bool(include_demo), klass or "", day or "")
        hit = self._cache_get(key)
        if hit is not None:
            return list(hit)
        w, args = self._cond(include_demo, klass, day)
        rows = self.q.execute(
            "SELECT qid, MAX(COALESCE(qtitle,'')) FROM reports" + w +
            " GROUP BY qid ORDER BY qid", args).fetchall()
        out = [(r[0], r[1] or "") for r in rows]
        # 与 days() 同理：窄范围查到的是子集，登记偏少只会多算一次，不会算错
        with self._cache_lock:
            self._known["qlist"] = set(q for q, _t in out)
        self._cache_set(key, out, 900.0)
        return list(out)

    def ranking(self, qid, include_demo=False, klass=None, day=None):
        """某题的得分 / 用时排名。

        每人取该题**最新一次**提交（按 ``ts`` 最大），再按：

        - 得分降序（得分高者在前）；
        - 同分则用时升序（用时短者靠前）。

        返回列表（已排序）每项::

            {"klass", "student", "host", "score", "total", "seconds", "ts"}

        ★ 口径与全班其它页一致：默认排除演示（``include_demo=False``）、
        可叠加班级 / 日期筛选。
        """
        parts, args = self._parts(include_demo, klass, day)
        parts.append("qid=?")
        args.append(qid)
        where = (" WHERE " + " AND ".join(parts)) if parts else ""
        # ★ 每人取最新一次交给 SQL 的 ROW_NUMBER，不再把整题的所有提交拉回来
        #   在 Python 里比 ts（一道题做 5 遍 × 60 人就是 300 行白读）。
        rows = self.q.execute(
            "SELECT COALESCE(klass,''), COALESCE(student,''),"
            " COALESCE(host,''), score, total, COALESCE(seconds,0),"
            " COALESCE(ip,''), COALESCE(ts,0) FROM ("
            " SELECT klass, student, host, score, total, seconds, ip, ts,"
            " ROW_NUMBER() OVER (PARTITION BY COALESCE(klass,''),"
            "   COALESCE(student,'') ORDER BY ts DESC, id DESC) AS rn"
            " FROM reports" + where + ") WHERE rn=1", args).fetchall()
        out = []
        for kl, stu, host, sc, tt, sec, ip, ts in rows:
            out.append({"klass": kl, "student": stu or "", "host": host,
                        "ip": ip, "score": sc or 0.0, "total": tt or 0.0,
                        "seconds": int(sec or 0), "ts": ts})
        # 得分降序；同分用时升序
        out.sort(key=lambda r: (-(r["score"] or 0), r["seconds"] or 0))
        return out

    def weak_tree(self, include_demo=False, klass=None, day=None):
        """薄弱考点三级树：**题目 → 小题 → 考点**。

        返回列表（按该题错误总数降序），每项::

            {"qid", "subject", "title", "attempts", "errors",
             "subs": [{"sub", "text", "errors",
                       "ops": [{"op", "label", "cnt", "students"}]}]}

        ``failed_items`` 是新版学生端上报的结构化错误（带小题号与考点中文名）。
        **旧版本只有 failed_ops**（一串算子名，没有题号也没有小题）——
        这些记录归到 ``sub=None`` 的「未分小题」组，保证老数据不丢、界面不空。
        """
        w, args = self._cond(include_demo, klass, day)
        rows = self.q.execute(
            "SELECT qid, subject, COALESCE(qtitle,''), COALESCE(failed_ops,''),"
            " COALESCE(failed_items,''), student, COALESCE(host,'') FROM reports"
            + w, args).fetchall()
        qs = {}
        for qid, subj, title, fops, fitems, stu, host in rows:
            q = qs.get(qid)
            if q is None:
                q = qs[qid] = {"qid": qid, "subject": subj or "", "title": "",
                               "attempts": 0, "errors": 0, "subs": {}}
            q["attempts"] += 1
            if title and not q["title"]:
                q["title"] = title
            for it in self._items_of(fops, fitems):
                skey = (it["sub"] if it["sub"] is not None else -1,
                        it["sub_text"] or "")
                sub = q["subs"].get(skey)
                if sub is None:
                    sub = q["subs"][skey] = {"sub": it["sub"], "text": it["sub_text"],
                                             "errors": 0, "ops": {}}
                sub["errors"] += 1
                q["errors"] += 1
                okey = (it["op"], it["label"])
                op = sub["ops"].get(okey)
                if op is None:
                    op = sub["ops"][okey] = {"op": it["op"], "label": it["label"],
                                             "cnt": 0, "students": set()}
                op["cnt"] += 1
                op["students"].add((stu or "", host))
        out = []
        for q in qs.values():
            subs = []
            for sub in q["subs"].values():
                ops = sorted(sub["ops"].values(), key=lambda o: -o["cnt"])
                for o in ops:
                    o["students"] = len(o["students"])
                sub["ops"] = ops
                subs.append(sub)
            subs.sort(key=lambda s: ((s["sub"] if s["sub"] is not None else 999),))
            q["subs"] = subs
            out.append(q)
        # 并列时按题号兜底排序：否则每次刷新的行序可能不同，界面会"跳"
        out.sort(key=lambda q: (-q["errors"], str(q["qid"])))
        return out

    @staticmethod
    def _items_of(failed_ops, failed_items):
        """把一条记录的失败项解析成统一结构 [{"op","label","sub","sub_text"}]。"""
        items = []
        if failed_items:
            try:
                for d in json.loads(failed_items):
                    if not isinstance(d, dict):
                        continue
                    op = (d.get("op") or "").strip()
                    if not op:
                        continue
                    sub = d.get("sub")
                    try:
                        sub = int(sub) if sub is not None else None
                    except Exception:
                        sub = None
                    items.append({"op": op,
                                  "label": (d.get("label") or "").strip() or op,
                                  "sub": sub,
                                  "sub_text": (d.get("sub_text") or "").strip()})
            except Exception:
                items = []
        if items:
            return items
        # 旧版学生端：只有扁平算子名，没有小题信息
        try:
            for op in json.loads(failed_ops or "[]"):
                op = str(op).strip()
                if op:
                    items.append({"op": op, "label": op,
                                  "sub": None, "sub_text": ""})
        except Exception:
            pass
        return items

    # ------------------------------------------------------------------
    # 错题（班级 + 日期筛选最终就是为它服务的）
    # ------------------------------------------------------------------
    def wrong_items(self, include_demo=False, klass=None, day=None,
                    limit=3000, labels=None, include_archive=False):
        """**错题明细**：一条提交里的每个错误点展开成一行。

        返回 ``[(ts, 班级, 姓名, 题号, 科目, 题面, 小题, 小题题面,
                 考点, 得分, 满分, 用时)]``，按时间倒序。

        ``labels``：只保留这些考点标签（能力热点过滤用）。None = 不过滤。
        ``include_archive``：按热点从学情页跳错题时也要能看到已归档课堂；只对
        指定班级生效，避免跨班串数据。

        ★ 满分提交没有 ``failed_items``，自然不产生行 —— 这是**纯错题口径**，
        不需要额外"只要错题"的开关。
        """
        w, args = self._cond(include_demo, klass, day)
        # ★ 只取"有错点"的提交（SQL 侧过滤）：满分提交不产生错题行，
        #   以前是把整表拉回 Python 再逐条跳过，等于白搬几百兆 JSON。
        base = (
            "SELECT ts, klass, student, qid, subject, COALESCE(qtitle,''),"
            " COALESCE(failed_ops,''), COALESCE(failed_items,''),"
            " score, total, COALESCE(seconds,0) FROM reports"
            + (w or " WHERE 1=1")
            + " AND (COALESCE(failed_items,'')<>'' OR COALESCE(failed_ops,'')<>'')"
        )
        args = list(args)
        if include_archive and str(klass or "").strip():
            # 学情是跨课堂的；已归档课堂的成绩只在 lesson_reports 里。
            # 热点过滤必须把两边都带上，否则老师从学情点「看错题」会看到空页。
            base += (
                " UNION ALL SELECT ts, klass, student, qid, subject, '',"
                " COALESCE(failed_ops,''), COALESCE(failed_items,''),"
                " score, total, COALESCE(seconds,0) FROM lesson_reports"
                " WHERE klass=? AND"
                " (COALESCE(failed_items,'')<>'' OR COALESCE(failed_ops,'')<>'')"
            )
            args.append(str(klass).strip())
        rows = self.q.execute("SELECT * FROM (" + base + ") ORDER BY ts DESC", args)
        out = []
        # 用游标迭代而不是 fetchall：够 limit 行就停，后面的行连读都不读
        for (ts, k, stu, qid, subj, title, fops, fitems, sc, tt, sec) in rows:
            for it in self._items_of(fops, fitems):
                if labels is not None and it["label"] not in labels:
                    continue
                out.append((ts or 0, k or "", stu or "", qid, subj or "",
                            title or "", it["sub"], it["sub_text"],
                            it["label"], sc or 0, tt or 0, sec or 0))
                if len(out) >= limit:
                    return out
        return out

    def last_attempt(self, include_demo=False, klass=None, day=None,
                     include_archive=False):
        """每个学生每道题的**最后一次**提交：``{(班级,姓名,题号): (score,total,ts,seconds)}``。

        错题本上"还不会"和"已经改对了"必须分开看 —— 否则老师会把早就改对的人
        再讲一遍。这个表就是给错题行补"后来改对没有"的判据。
        """
        w, args = self._cond(include_demo, klass, day)
        inner = (
            "SELECT klass, student, qid, score, total, ts,"
            " COALESCE(seconds,0) AS seconds, id FROM reports" + w
        )
        args = list(args)
        if include_archive and str(klass or "").strip():
            inner += (
                " UNION ALL SELECT klass, student, qid, score, total, ts,"
                " COALESCE(seconds,0) AS seconds, id FROM lesson_reports"
                " WHERE klass=?"
            )
            args.append(str(klass).strip())
        # ★ 每人每题的"最后一次"交给 SQL 的 ROW_NUMBER：原来拉全表再按 ts 覆盖，
        #   10 万行时要搬 10 万个元组（实测 138ms）；现在只回 1000 多行。
        rows = self.q.execute(
            "SELECT COALESCE(klass,''), COALESCE(student,''), qid, score,"
            " total, COALESCE(ts,0), seconds FROM ("
            " SELECT klass, student, qid, score, total, ts, seconds,"
            # ★ klass 必须进 PARTITION：不同班有同名学生会串（原实现 key 是
            #   (班,人,题) 三元组，这里不能退化成 (人,题)）。
            " ROW_NUMBER() OVER (PARTITION BY klass, student, qid"
            "   ORDER BY ts DESC, id DESC) AS rn"
            " FROM (" + inner + ")) WHERE rn=1", args).fetchall()
        out = {}
        for k, stu, qid, sc, tt, ts, sec in rows:
            out[(k or "", stu or "", qid)] = (sc or 0, tt or 0, ts or 0,
                                              sec or 0)
        return out

    def wrong_students(self, include_demo=False, klass=None, day=None,
                       qid=None, sub=None, op=None, label=None):
        """错在某个点上的**学生名单**（讲评点名用）。

        ``qid`` 必填（树上点到的总是某道题）。``sub`` / ``op`` / ``label`` 可选：
        * ``sub`` 传 ``None`` = 不按小题过滤（点的是题目行）
        * ``sub`` 传 ``UNSORTED_SUB`` = 只要"未分小题"那组（旧版上报）

        返回 ``[{"klass","student","host","cnt","score","total","seconds","last"}]``，
        按错误次数降序；``score/total`` 是该生在这道题上的**累计**得分（看得出
        是整题不会还是只错了一点）。
        """
        parts, args = self._parts(include_demo, klass, day)
        if qid is not None:
            parts.append("qid=?")
            args.append(qid)
        w = (" WHERE " + " AND ".join(parts) if parts else "")
        rows = self.q.execute(
            "SELECT klass, student, COALESCE(host,''), score, total,"
            " COALESCE(seconds,0), COALESCE(failed_ops,''),"
            " COALESCE(failed_items,''), ts FROM reports" + w, args).fetchall()
        want_sub = None if sub == UNSORTED_SUB else sub
        agg = {}
        for k, stu, host, sc, tt, sec, fops, fitems, ts in rows:
            key = (k or "", stu or "")
            a = agg.get(key)
            if a is None:
                a = agg[key] = {"klass": k or "", "student": stu or "",
                                "host": host, "cnt": 0, "score": 0.0,
                                "total": 0.0, "seconds": 0, "last": 0}
            a["score"] += sc or 0
            a["total"] += tt or 0
            a["seconds"] += sec or 0
            a["last"] = max(a["last"], ts or 0)
            a["host"] = host or a["host"]
            # ★ 过滤条件一个都不给时也要累加（点的是题目行 = 这道题上所有的错）
            for it in self._items_of(fops, fitems):
                if sub is not None and it["sub"] != want_sub:
                    continue
                if op and it["op"] != op:
                    continue
                if label and it["label"] != label:
                    continue
                a["cnt"] += 1
        out = [a for a in agg.values() if a["cnt"] > 0]
        out.sort(key=lambda a: (-a["cnt"], a["klass"], a["student"]))
        return out

    def student_weak(self, name, host="", klass=None, include_demo=False,
                     day=None):
        """单个学生的薄弱考点（明细窗里"他到底错在哪"）。

        ★ 认人不认机：只按 (班级,) 姓名匹配，``host`` 仅作兜底
        （老数据可能没记班级）。换过机位也不会丢掉他的记录。
        """
        sql = ("SELECT qid, COALESCE(failed_ops,''), COALESCE(failed_items,'')"
               " FROM reports WHERE student=?")
        args = [name]
        if klass:
            sql += " AND klass=?"
            args.append(klass)
        elif host:
            sql += " AND COALESCE(host,'')=?"
            args.append(host or "")
        if not include_demo:
            sql += " AND COALESCE(demo,0)=0"
        if day:
            sql += " AND " + _DAY + "=?"
            args.append(day)
        rows = self.q.execute(sql, args).fetchall()
        agg = {}
        for qid, fops, fitems in rows:
            for it in self._items_of(fops, fitems):
                k = (qid, it["sub"], it["op"], it["label"])
                a = agg.get(k)
                if a is None:
                    a = agg[k] = {"qid": qid, "sub": it["sub"], "op": it["op"],
                                  "label": it["label"], "cnt": 0}
                a["cnt"] += 1
        out = sorted(agg.values(), key=lambda a: -a["cnt"])
        return out

    def questions(self, include_demo=False, klass=None, day=None):
        """按题汇总：[(题号, 科目, 标题, 作答人次, 平均得分率, 满分人次, 平均用时)]"""
        w, args = self._cond(include_demo, klass, day)
        rows = self.q.execute(
            "SELECT qid, subject, MAX(COALESCE(qtitle,'')), COUNT(*),"
            " SUM(score), SUM(total),"
            " SUM(COALESCE(seconds,0)),"
            " SUM(CASE WHEN total>0 AND score>=total-0.0001 THEN 1 ELSE 0 END)"
            " FROM reports" + w + " GROUP BY qid, subject", args).fetchall()
        out = []
        for qid, subj, title, n, s, t, sec, full in rows:
            rate = (s / t) if t else 0.0
            avg = int(sec / n) if n else 0
            out.append((qid, subj, title, n, rate, full, avg))
        out.sort(key=lambda r: (str(r[1]), r[0] or 0))
        return out

    def weak_ops(self, limit=15, include_demo=False):
        """全班最常错的判分算子（薄弱考点排行）。"""
        parts, args = self._parts(include_demo)
        w = (" WHERE " + " AND ".join(parts)) if parts else ""
        rows = self.q.execute(
            "SELECT failed_ops FROM reports" + w, args).fetchall()
        cnt = {}
        for (d,) in rows:
            try:
                for op in json.loads(d or "[]"):
                    cnt[op] = cnt.get(op, 0) + 1
            except Exception:
                continue
        return sorted(cnt.items(), key=lambda x: -x[1])[:limit]

    def student_detail(self, name, host="", klass=None, day=None):
        """某个学生的逐条记录（双击查看用）。

        ★ 认人不认机：只按 (班级,) 姓名匹配，换过机位也能看到他全部记录。
        """
        sk, since = self.classroom_scope()
        if since:
            # 课中详情抽屉同样只看本堂（别把上节课这人的旧记录混进来）
            klass = sk or klass
            day = None
        sql = ("SELECT qid, subject, score, total, seconds, ts FROM reports"
               " WHERE student=?")
        args = [name]
        if klass:
            sql += " AND klass=?"
            args.append(klass)
        elif host:
            sql += " AND COALESCE(host,'')=?"
            args.append(host or "")
        if since:
            sql += " AND ts>=?"
            args.append(since)
        if day:
            sql += " AND " + _DAY + "=?"
            args.append(day)
        sql += " ORDER BY ts DESC LIMIT 200"
        return self.q.execute(sql, args).fetchall()

    def clear(self):
        with self._lock:
            self.con.execute("DELETE FROM reports")
            self.con.execute("DELETE FROM seen")
            self.con.commit()
        self._cache_drop()

    # ------------------------------------------------------------------
    # 一键归档：把当前全部活动数据"封存"起来，移出教师端界面，但保留可查。
    # 下一节课新上报的数据自动重新累积在活动表里，互不干扰。
    # ------------------------------------------------------------------
    def _archive_lessons_locked(self, reps, ts, label, source_archive_id=None):
        """5.0.0：把本堂 reports 复制进 lessons + lesson_reports。

        调用方必须持有 self._lock 且处于写事务中；同一节课的 goal 从 flags 取。
        姓名按 identity_map(verified=1) 落 canonical，模块按 kpoint_map 落快照，
        rid 唯一索引保证补发重复上报不会在长期表里翻倍。
        """
        idm = {}
        for raw, canon in self.con.execute(
                "SELECT raw_name, canonical_name FROM identity_map "
                "WHERE verified=1"):
            idm[raw] = canon or raw
        mm = {}
        for lbl, mod in self.con.execute(
                "SELECT label, module FROM kpoint_map WHERE enabled=1"):
            mm[lbl] = mod or lbl
        klass = ""
        for r in reps:
            k = str(r.get("klass") or "").strip()
            if k:
                klass = k
                break
        try:
            row = self.con.execute(
                "SELECT value FROM flags WHERE name='goal'").fetchone()
            goal = int(row[0]) if row and (row[0] or "").strip() else 0
        except Exception:
            goal = 0
        lid = self.con.execute(
            "INSERT INTO lessons(klass,label,started_at,ended_at,goal,"
            "source_archive_id,created_at) VALUES(?,?,?,?,?,?,?)",
            (klass, label or "", ts, ts, goal, source_archive_id, ts)).lastrowid
        for r in reps:
            raw = str(r.get("student") or "").strip()
            if not raw:
                continue
            mods = []
            try:
                for d in json.loads(r.get("failed_items") or "[]"):
                    if isinstance(d, dict):
                        lb = (d.get("label") or d.get("op") or "").strip()
                        if lb:
                            mods.append(mm.get(lb, lb))
            except Exception:
                pass
            hint = json.dumps(sorted(set(mods)), ensure_ascii=False) if mods else ""
            self.con.execute(
                "INSERT OR IGNORE INTO lesson_reports("
                "lesson_id,klass,student_raw,student,qid,subject,score,total,"
                "seconds,ts,client_ts,failed_items,failed_ops,module_hint,rid) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (lid, str(r.get("klass") or klass), raw, idm.get(raw, raw),
                 int(r.get("qid") or 0), r.get("subject") or "",
                 r.get("score") or 0, r.get("total") or 0,
                 r.get("seconds") or 0, int(r.get("ts") or ts),
                 r.get("client_ts") or 0, r.get("failed_items") or "",
                 r.get("failed_ops") or "", hint, r.get("rid") or None))
        return lid

    def _migrate_v500(self):
        """5.0.0 首次启动：把老 archives.data 里的历史明细展开到长期表。

        幂等：按 archive id 与 lessons.source_archive_id 比对，只处理未迁的。
        ★ 不能靠 flags("migration_v500")=done 提前 return —— 首次建库时
        archives 还是空的，若那时写了 done，之后从备份恢复进来的旧归档
        就永远不会迁。done 只作为可观测标记，不参与跳过判断。
        失败只记日志、不阻断启动，下次启动会重试。
        """
        try:
            migrated = {r[0] for r in self.con.execute(
                "SELECT source_archive_id FROM lessons "
                "WHERE source_archive_id IS NOT NULL")}
            archives = self.con.execute(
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
                        self.con.execute(
                            "INSERT OR IGNORE INTO lessons("
                            "klass,label,started_at,ended_at,source_archive_id,created_at) "
                            "VALUES('',?,?,?,?,?)",
                            (alabel or "", ats, ats, aid, ats))
                        n_lesson += 1
                        continue
                    reps = [r for r in reps if isinstance(r, dict)]
                    self._archive_lessons_locked(
                        reps, int(ats or 0), alabel or "", source_archive_id=aid)
                    n_lesson += 1
                    n_row += len(reps)
                except Exception as e:
                    logging.getLogger("xk.core").warning(
                        "5.0.0 迁移 archive#%s 失败：%r", aid, e)
            self.con.execute(
                "INSERT OR REPLACE INTO flags(name,value) VALUES('migration_v500','done')")
            self.con.commit()
            if n_lesson:
                logging.getLogger("xk.core").info(
                    "5.0.0 学情历史迁移完成：%d 堂课 / %d 条明细", n_lesson, n_row)
        except Exception as e:
            logging.getLogger("xk.core").warning("5.0.0 学情历史迁移未执行：%r", e)

    def archive_all(self, label="", folder=None, filename=None, extra=None):
        """归档当前全部数据：成绩(reports) + 在线(seen) + 呼叫(calls) 一并封存。

        返回 ``(reports, seen, calls, 落盘文件路径 或 None)``。

        ``label`` 是老师给这次归档起的名字（会写进库、也用作文件名）；
        ``folder`` 是老师选的存放位置，不给就用 :func:`paths.archive_dir`；
        ``filename`` 由调用方指定（4.3.1 下课归档要求「时间_班级_节次_序号」
        统一命名，与扣分 JSON 成对放进安装目录下的固定文件夹）；
        ``extra`` 是额外写进 JSON 的元数据（上课/下课时间、课堂摘要等）。

        做法：先把三张表的行原样序列化成 JSON，存进 ``archives`` 表，并额外写一个
        带时间戳的 JSON 文件到成绩库同目录的 ``归档/`` 下（便于老师拷贝/打印）；
        再从活动表 DELETE。活动表一清空，所有汇总查询天然返回空 ——
        界面立刻干净，无需在每个视图里逐个加"排除归档"的过滤，杜绝漏网。
        """
        with self._lock:
            rc = [d[0] for d in self.con.execute("SELECT * FROM reports").description]
            sc = [d[0] for d in self.con.execute("SELECT * FROM seen").description]
            cc = [d[0] for d in self.con.execute("SELECT * FROM calls").description]
            reps = [dict(zip(rc, r)) for r in
                    self.con.execute("SELECT * FROM reports").fetchall()]
            seens = [dict(zip(sc, r)) for r in
                     self.con.execute("SELECT * FROM seen").fetchall()]
            call_rows = [dict(zip(cc, r)) for r in
                         self.con.execute("SELECT * FROM calls").fetchall()]
            blob = json.dumps(
                {"reports": reps, "seen": seens, "calls": call_rows},
                ensure_ascii=False)
            ts = int(time.time())
            # ★ 5.0.0：先把本堂明细复制进长期表（lessons + lesson_reports），
            #   与 archives 写在同一个事务里 —— 任何一步失败整体回滚，
            #   绝不出现「归档写了但长期明细没写」的断链。
            self._archive_lessons_locked(reps, ts, label or "")
            self.con.execute(
                "INSERT INTO archives(ts,label,reports,seen,calls,data) "
                "VALUES(?,?,?,?,?,?)",
                (ts, label or "", len(reps), len(seens), len(call_rows), blob))
            self.con.commit()
        # 文件落地：写到老师选的文件夹，文件名带他起的名字。失败不阻断归档。
        saved = None
        try:
            from . import paths
            d = Path(str(folder)) if folder else paths.archive_dir()
            d = Path(d)
            d.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(ts))
            fname = filename or (
                "%s-%s.json" % (paths.safe_name(label) or "归档", stamp))
            f = d / paths.safe_name(fname)
            payload = {"ts": ts, "label": label or "", "reports": reps,
                       "seen": seens, "calls": call_rows}
            if isinstance(extra, dict):
                payload.update(extra)
            f.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8")
            saved = f
        except Exception:
            pass
        with self._lock:
            self.con.execute("DELETE FROM reports")
            self.con.execute("DELETE FROM seen")
            self.con.execute("DELETE FROM calls")
            self.con.commit()
        self._cache_drop()      # 活动表清空 → 班级/日期/题号清单全要重算
        return (len(reps), len(seens), len(call_rows), saved)

    # ---------------- 下发题目（讲题窗口 → 学生端） ----------------
    def assign_set(self, qids, klass="", duration=None, auto_sec=0,
                   on_expire="none"):
        """老师下发这批题（替换上一次的下发）。

        ★ 4.3.1 同时记下 ``base_id`` = 下发那一刻 reports 表最后一行的 id。
          本轮进度一律只认 ``id > base_id`` 的成绩：学生端上报的 ts 只有
          整秒精度，教师端下发时刻是浮点秒，靠 ts>=下发时刻 在同一秒内连发
          两轮（选错题立刻重发）时无法区分，上一轮满分会被算进新轮。
        """
        # ★ 5.1.3：题号去重（保序）。原来不去重，勾选时同一题被算两次，
        #   total 就会比真实题数大 1 —— 学生把全部题做满也只显示 16/17，
        #   全班永远达不到"完成"，下发状态退不掉。
        ids = list(dict.fromkeys(
            int(x) for x in (qids or []) if str(x).strip().isdigit()))
        with self._lock:
            try:
                row = self.con.execute(
                    "SELECT COALESCE(MAX(id),0) FROM reports").fetchone()
                base_id = int((row[0] if row else 0) or 0)
            except Exception:
                base_id = 0
            now = time.time()
            # ★ 5.1.1 计时：duration=None/0 → 不计时；否则 deadline = now + duration。
            #   duration 是老师手改的秒数，auto_sec 留着回显"自动本该多少"。
            dur = 0
            try:
                dur = max(0, int(duration or 0))
            except (TypeError, ValueError):
                dur = 0
            dur = min(dur, 12 * 3600)          # 上限 12 小时，挡住乱填
            deadline = (now + dur) if dur else 0.0
            # ★ 5.1.2：DELETE + INSERT 必须是**一个原子动作**。
            #   原来这两句裸跑：万一 INSERT 抛错（磁盘满、列被改、库被锁），
            #   DELETE 已经生效、commit 没执行 —— 事务悬在那儿，下一次任意
            #   commit 就会把"空的下发"落库，学生端题目栏凭空恢复全部题目。
            #   现在失败就回滚，做到"要么全换、要么保持上一轮"。
            try:
                self.con.execute("DELETE FROM assign")
                if ids:
                    self.con.execute(
                        "INSERT INTO assign(id,ts,qids,klass,base_id,"
                        "duration_sec,deadline_ts,auto_sec,on_expire) "
                        "VALUES(1,?,?,?,?,?,?,?,?)",
                        (now, ",".join(str(i) for i in ids),
                         klass or "", base_id, dur, deadline,
                         int(auto_sec or dur), on_expire or "none"))
                self.con.commit()
            except Exception:
                try:
                    self.con.rollback()
                except Exception:
                    pass
                raise
        return ids

    # 计时预设（秒）：教研口径若调整，改 flags 即可，不用发版
    TIMER_OP_KEY = "timer.op_sec"
    TIMER_CHOICE_KEY = "timer.choice_sec"

    def timer_presets(self):
        """``{"op": 180, "choice": 120}`` —— 单题预设秒数。"""
        def _get(key, dflt):
            try:
                v = int((self.get_flag(key) or "").strip())
                return v if 30 <= v <= 1800 else dflt
            except (TypeError, ValueError):
                return dflt
        return {"op": _get(self.TIMER_OP_KEY, 180),
                "choice": _get(self.TIMER_CHOICE_KEY, 120)}

    def assign_extend(self, sec):
        """把本轮截止时间往后推 ``sec`` 秒（「+1 分钟」）。"""
        try:
            add = max(1, min(3600, int(sec)))
        except (TypeError, ValueError):
            return None
        with self._lock:
            row = self.q.execute(
                "SELECT deadline_ts, duration_sec FROM assign WHERE id=1").fetchone()
            if not row or not float(row[0] or 0):
                return None
            new_dl = float(row[0]) + add
            self.con.execute(
                "UPDATE assign SET deadline_ts=?, duration_sec=COALESCE(duration_sec,0)+? "
                "WHERE id=1", (new_dl, add))
            self.con.commit()
        return new_dl

    def assign_clear(self):
        """结束下发（学生端下次轮询就恢复普通列表）。"""
        with self._lock:
            self.con.execute("DELETE FROM assign")
            self.con.commit()

    def assign_get(self):
        """当前下发 ``{"ids", "ts", "klass", "base_id"}``，没有则 None。"""
        try:
            r = self.q.execute(
                "SELECT ts, qids, klass, COALESCE(base_id,0), "
                "COALESCE(duration_sec,0), COALESCE(deadline_ts,0), "
                "COALESCE(auto_sec,0), COALESCE(on_expire,'none') "
                "FROM assign WHERE id=1").fetchone()
        except Exception:
            # 极老库还没补上 base_id 列时退回三列查询。
            try:
                r = self.q.execute(
                    "SELECT ts, qids, klass FROM assign WHERE id=1").fetchone()
                r = tuple(r) + (0,) if r else None
            except Exception:
                return None
        if not r:
            return None
        ids = [int(x) for x in (r[1] or "").split(",") if x.strip().isdigit()]
        if not ids:
            return None
        return {"ids": ids, "ts": r[0] or 0, "klass": r[2] or "",
                "base_id": int(r[3] or 0),
                "duration_sec": int(r[4] or 0),
                "deadline_ts": float(r[5] or 0),
                "auto_sec": int(r[6] or 0),
                "on_expire": str(r[7] or "none")}

    @staticmethod
    def _round_cut(base_id, since=0):
        """本轮成绩的 SQL 边界 + 参数。

        优先用 ``id > base_id``（精确、不受学生机时钟偏差影响）；老库或
        历史下发没有水位线时退回 ``ts >= since``，保持旧行为可用。
        """
        if base_id:
            return "id>?", [int(base_id)]
        return "ts>=?", [int(since or 0)]

    def _done_qid_sql(self, ids, base_id, since, klass=None, student=None):
        """构造"本轮**这题算完成**"的 (klass, student, qid) 子查询。

        ★ 5.1.3 起口径补了一档。原来只认 ``id > base_id``（下发之后新交的满分），
          于是"下发前已经做满分"的题永远不算：
            老师先打开某题让学生做（未下发）→ 学生做对 → 之后下发 17 题（含这题）
            → 学生不会再重做 → 本轮永远 16/17，而达标统计是 17/17。
          现在补第二档：**本轮完全没交过这题、但本堂内已经满分过** → 也算完成。
          "本轮交过但没满分"的题**不会**被第二档捞回来（NOT EXISTS 挡着），
          避免"做错了还被算完成"。

        返回 ``(sql, args)``，列为 klass / student / qid，已去重。
        """
        ph = ",".join("?" * len(ids))
        w_k = " AND klass=?" if klass else ""
        w_s = " AND student=?" if student else ""
        extra = ([klass] if klass else []) + ([student] if student else [])
        base = int(base_id or 0)
        if base:
            cur_where = "id > ?"
            cur_args = [base]
            pre = ("UNION SELECT r.klass, r.student, r.qid FROM reports r "
                   "WHERE r.qid IN (%s) AND r.total>0 AND r.score>=r.total "
                   "AND r.id <= ? AND r.ts >= ?"
                   " AND NOT EXISTS (SELECT 1 FROM reports r2"
                   "   WHERE r2.klass=r.klass AND r2.student=r.student"
                   "   AND r2.qid=r.qid AND r2.id > ?)%s%s" % (ph, w_k, w_s))
            pre_args = (list(ids) + [base, int(since or 0), base, *extra])
        else:
            # 老库没有水位线：退回"本堂内有过满分"（旧行为）
            cur_where = "ts >= ?"
            cur_args = [int(since or 0)]
            pre, pre_args = "", ()
        sql = ("SELECT klass, student, qid FROM reports "
               "WHERE qid IN (%s) AND total>0 AND score>=total AND %s%s%s"
               % (ph, cur_where, w_k, w_s)) + pre
        args = list(ids) + cur_args + extra + list(pre_args)
        return sql, args

    def has_reports_after(self, base_id):
        """本轮下发之后有没有任何新成绩（判断"自动结束下发"够不够格用）。"""
        try:
            row = self.q.execute(
                "SELECT 1 FROM reports WHERE id > ? LIMIT 1",
                (int(base_id or 0),)).fetchone()
            return bool(row)
        except Exception:
            return False

    def assign_progress(self, klass, student, ids, since=0, base_id=0):
        """这位同学在**本轮**下发的题里算完成的有几道 → ``(完成题数, 总题数)``。

        ★ 判满分用「有没有哪一次提交 score >= total」，不是取 MAX(score) 再比 ——
          后者会把"满分那次的满分"和"另一次的低满分"配错对。
        ★ 4.3.1 用 ``base_id`` 水位线切分轮次；5.1.3 起补上"下发前已满分"的题
          （见 ``_done_qid_sql``），否则"先打开做对、再下发"的那道题永远算不进来，
          学生做完了还显示 16/17。
        """
        if not ids or not student:
            return (0, len(ids or []))
        sql, args = self._done_qid_sql(ids, base_id, since, klass, student)
        try:
            row = self.q.execute(
                "SELECT COUNT(DISTINCT qid) FROM (%s)" % sql, args).fetchone()
            done = int((row[0] if row else 0) or 0)
        except Exception:
            return (0, len(ids))
        return (min(done, len(ids)), len(ids))

    def assign_class_progress(self, klass, ids, since=0, base_id=0,
                              since_act=None):
        """全班在这批下发题上的完成度 → ``(参与人数, 已完成人数)``。

        ★ 4.2.3「全班做完自动结束下发」的判据：
          · 参与人 = 自下发以来有过活动的学生（``seen.last_seen >= since``）。
            没登录的不算，不会因为一个人卡住全班。
          · 完成 = 下发的**每道**题都算完成（与 assign_progress 同一口径）。
          klass 为空 = 不限班（按 (klass, student) 去重）。
        """
        if not ids:
            return (0, 0)
        inner, inner_args = self._done_qid_sql(ids, base_id, since, klass, None)
        w = " AND klass=?" if klass else ""
        # 参与人按**下发之后**有过活动的人算（有人早早离线不该卡住全班）；
        # 成绩判定用 since（本堂开始），两件事不要混。
        act_since = int(since_act if since_act is not None else (since or 0))
        act_args = [act_since] + ([klass] if klass else [])
        sql = ("SELECT COUNT(*), "
               "SUM(CASE WHEN IFNULL(dn.n, 0) >= %d THEN 1 ELSE 0 END) "
               "FROM (SELECT klass, student FROM seen "
               "      WHERE last_seen >= ?%s GROUP BY klass, student) act "
               "LEFT JOIN ("
               "  SELECT klass, student, COUNT(DISTINCT qid) AS n FROM (%s) "
               "  GROUP BY klass, student"
               ") dn ON dn.klass = act.klass AND dn.student = act.student"
               % (len(ids), w, inner))
        try:
            r = self.q.execute(sql, act_args + inner_args).fetchone()
        except Exception:
            return (0, 0)
        return (int(r[0] or 0), int(r[1] or 0))

    # ---------------- 本堂积分 / 本轮完成名单（4.3.1） ----------------
    def mark_assign_done(self, ts, klass, student, done, total):
        """记一次「本轮下发题全部满分」→ 是否新记了一行。

        唯一键 ``(ts, klass, student)`` + ``INSERT OR IGNORE``：学生端每 2.5
        秒轮询一次，做完那一轮会反复回来，一人一轮只能 +1。
        """
        if not student or not ts:
            return False
        try:
            with self._lock:
                cur = self.con.execute(
                    "INSERT OR IGNORE INTO assign_points"
                    "(ts,klass,student,done,total,finished_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (float(ts), str(klass or ""), str(student),
                     int(done or 0), int(total or 0), int(time.time())))
                self.con.commit()
            return cur.rowcount > 0
        except Exception:
            return False

    def assign_round_progress(self, ids, since=0, klass=None, base_id=0):
        """全班在本轮下发题上「各完成几道」→ ``{(klass, student): done}``。

        教师端网格/分组卡一次拿全，不要 56 个人各跑一条 SQL。
        """
        if not ids:
            return {}
        inner, args = self._done_qid_sql(ids, base_id, since, klass, None)
        sql = ("SELECT klass, student, COUNT(DISTINCT qid) FROM (%s) "
               "GROUP BY 1,2" % inner)
        try:
            rows = self.q.execute(sql, args).fetchall()
        except Exception:
            return {}
        n = len(ids)
        return {(r[0] or "", r[1] or ""): min(n, int(r[2] or 0))
                for r in rows}

    def assign_round_answered(self, ids, since=0, klass=None, base_id=0):
        """本轮下发题里「学生至少提交过一次」的去重题数 → ``{(klass, student): n}``。

        与 ``assign_round_progress`` 的区别：后者只数**满分**题；这里数**已交**
        （部分得分也算），用于卡片区分“未开始 / 作答中 / 已交齐”。
        下发前已经满分的题仍按 5.1.3 的口径算已交，否则会出现“全对 1 题但
        已交 0 题”的矛盾。
        """
        if not ids:
            return {}
        ph = ",".join("?" * len(ids))
        w_k = " AND klass=?" if klass else ""
        extra = [klass] if klass else []
        base = int(base_id or 0)
        since = int(since or 0)
        if base:
            inner = (
                "SELECT klass, student, qid FROM reports "
                "WHERE qid IN (%s) AND id > ? AND ts >= ?%s"
                " UNION "
                "SELECT r.klass, r.student, r.qid FROM reports r "
                "WHERE r.qid IN (%s) AND r.total>0 AND r.score>=r.total "
                "AND r.id <= ? AND r.ts >= ?"
                " AND NOT EXISTS (SELECT 1 FROM reports r2"
                "   WHERE r2.klass=r.klass AND r2.student=r.student"
                "   AND r2.qid=r.qid AND r2.id > ?)%s"
                % (ph, w_k, ph, w_k)
            )
            args = (list(ids) + [base, since] + extra
                    + list(ids) + [base, since, base] + extra)
        else:
            inner = ("SELECT klass, student, qid FROM reports "
                     "WHERE qid IN (%s) AND ts >= ?%s" % (ph, w_k))
            args = list(ids) + [since] + extra
        try:
            rows = self.q.execute(
                "SELECT klass, student, COUNT(DISTINCT qid) FROM (%s) "
                "GROUP BY 1,2" % inner, args).fetchall()
        except Exception:
            return {}
        n = len(ids)
        return {(r[0] or "", r[1] or ""): min(n, int(r[2] or 0))
                for r in rows}

    def mark_round_completions(self, ts, ids, since=0, klass=None, base_id=0):
        """把本轮已经全对的人**全部**落库（自动清 assign 之前必须调用）。

        全班做完时内核会删掉 assign 行，题号一没就再也算不出谁完成过；
        而且最后做完的那位可能还没轮到下一次轮询。这里按 reports 全量
        扫一遍补名单，返回新记上的行数。
        """
        prog = self.assign_round_progress(ids, since, klass, base_id)
        n = len(ids)
        made = 0
        for (k, stu), done in prog.items():
            if done >= n and self.mark_assign_done(ts, k, stu, done, n):
                made += 1
        return made

    def completed_map(self, ts=None):
        """本轮已完成名单 → ``{"班级\\u0000姓名", …}``。

        ``ts`` 给下发时刻就只认这一轮；不给（或给 0）则认**最近一轮**。
        4.3.1：全班做完时内核会自动清掉 assign 表，题号一没就再也算不出
        谁完成过 —— 教师端仍要显示绿边完成态，就得从积分表里把刚结束
        那一轮的名单读回来。下课 / 上课都会 clear_points，所以这里天然
        只可能读到本堂的最后一轮，不会串堂。
        """
        try:
            if not ts:
                row = self.q.execute(
                    "SELECT MAX(ts) FROM assign_points").fetchone()
                ts = (row[0] if row else 0) or 0
            if not ts:
                return set()
            # 精确匹配轮次时间戳：ABS(ts-?)<0.001 的容差会把同一秒内连发的
            # 两轮并成一轮（ts 是浮点下发时刻，一轮一人一行的唯一键）。
            rows = self.q.execute(
                "SELECT COALESCE(klass,''), student FROM assign_points "
                "WHERE ts=?", (float(ts),)).fetchall()
        except Exception:
            return set()
        return {"%s\u0000%s" % (r[0] or "", r[1] or "") for r in rows}

    def points_map(self, since=0, klass=None):
        """本堂累计积分 → ``{"班级\\u0000姓名": 满分完成轮数}``。"""
        w = " AND klass=?" if klass else ""
        args = [int(since or 0)] + ([klass] if klass else [])
        try:
            rows = self.q.execute(
                "SELECT COALESCE(klass,''), student, COUNT(*) "
                "FROM assign_points WHERE ts>=?%s GROUP BY 1,2" % w,
                args).fetchall()
        except Exception:
            return {}
        return {"%s\u0000%s" % (r[0] or "", r[1] or ""): int(r[2] or 0)
                for r in rows}

    def points_of(self, klass, student, since=None):
        """这位同学本堂积分；``since`` 不给就读当前课堂的上课时刻。"""
        if since is None:
            _sk, since = self.classroom_scope()
        if not student:
            return 0
        try:
            r = self.q.execute(
                "SELECT COUNT(*) FROM assign_points "
                "WHERE COALESCE(klass,'')=? AND student=? AND ts>=?",
                (str(klass or ""), str(student), int(since or 0))).fetchone()
        except Exception:
            return 0
        return int(r[0] or 0)

    def points_summary(self, since=0):
        """下课归档用：本堂积分总表（按轮数降序）。"""
        try:
            rows = self.q.execute(
                "SELECT COALESCE(klass,''), student, COUNT(*) AS n "
                "FROM assign_points WHERE ts>=? GROUP BY 1,2 "
                "ORDER BY n DESC, 1, 2", (int(since or 0),)).fetchall()
        except Exception:
            return []
        return [{"班级": r[0] or "", "姓名": r[1] or "",
                 "满分完成轮数": int(r[2] or 0)} for r in rows]

    def clear_points(self):
        """下课（归档写完后）/ 上课开新周期时清空积分表。"""
        with self._lock:
            self.con.execute("DELETE FROM assign_points")
            self.con.commit()

    # ---------------- 课堂开关（flags 表） ----------------
    # ------------------------------------------------------------ 分组竞赛
    def group_rank_of(self, klass, student, within=None):
        """这个学生所在的小组，以及它在全部组里的名次（组间竞赛用）。

        分组结果存在 flags 的 students_layout 里（教师端分组页写的），
        这里只做**只读解析**：组内均值取"有成绩的人的平均正确率"，
        与教师端组头显示的口径完全一致（no data → None，不当作 0%）。

        返回 None 的情况：没分过组 / 这个人不在任何组里。
        """
        try:
            layout = json.loads(self.get_flag("students_layout") or "{}")
        except Exception:
            return None
        groups = layout.get("groups") or []
        if not groups:
            return None

        rows = self.students(within=within)
        # (班级, 姓名) → 正确率 & 是否已交卷
        rate = {(r[0], r[1]): float(r[6] or 0.0) for r in rows}
        graded = {(r[0], r[1]) for r in rows if (r[5] or 0) > 0}

        def split(k):
            k = str(k or "")
            if "\u0000" in k:
                a, b = k.split("\u0000", 1)
                return a, b
            return "", k

        stats = []
        for g in groups:
            mem = self._real_members([str(x) for x in (g.get("members") or [])])
            vals = []
            for k in mem:
                kk, sn = split(k)
                if (kk, sn) in graded:
                    vals.append(rate.get((kk, sn), 0.0))
            stats.append({"members": mem,
                          "avg": (sum(vals) / len(vals)) if vals else None})
        if not stats:
            return None

        mine = None
        want = (klass or "", student or "")
        for i, st in enumerate(stats):
            if any(split(k) == want for k in st["members"]):
                mine = i
                break
        if mine is None:
            return None

        # 名次：均值降序；没成绩的组排最后（并列按组号先后）
        order = sorted(range(len(stats)),
                       key=lambda i: (-(stats[i]["avg"] if stats[i]["avg"] is not None else -1.0), i))
        return {
            "name": "第 %d 组" % (mine + 1),
            "index": mine + 1,
            "size": len(stats[mine]["members"]),
            "rate": stats[mine]["avg"],
            "rank": order.index(mine) + 1,
            "total": len(stats),
        }

    # ---------------------------------------------------- 空座位（占位卡）
    @staticmethod
    def _real_members(mem) -> list:
        """只留真实学生键。

        教师端为了对齐机房物理座位，会在分组的 members 里插入空座位占位键
        （``\u0001seat:<号>``，前端 StuCard.holeKey 生成）。这些不是人，
        算人数、算组均分、找"谁在哪组"时都必须排除，否则 6 人组会显示 7 人。
        """
        return [k for k in mem if not str(k).startswith("\u0001")]

    # ---------------------------------------------------- 课堂扣分（只扣分）
    def add_deduction(self, klass, student, seat, reason, delta, group_id=""):
        """记一条课堂扣分；返回这条记录。

        ★ 一人扣分**全组连坐**：记录里带上当时的 group_id，
          组表现分按 group_id 汇总 —— 换组/换班之后新分组不会被旧账影响。
        """
        rec = {
            "ts": int(time.time()),
            "klass": str(klass or ""),
            "student": str(student or ""),
            "seat": str(seat or ""),
            "reason": str(reason or "").strip()[:40],
            "delta": max(1, int(delta or 1)),
            "group": str(group_id or ""),
        }
        arr = self.deductions()
        arr.append(rec)
        self.set_flag("deductions", json.dumps(arr, ensure_ascii=False))
        return rec

    def deductions(self, klass=None, group_id=None):
        """当堂扣分记录（可按班级/组过滤）。"""
        try:
            arr = json.loads(self.get_flag("deductions") or "[]")
        except Exception:
            return []
        if not isinstance(arr, list):
            return []
        out = []
        for r in arr:
            if not isinstance(r, dict):
                continue
            if klass and r.get("klass") != klass:
                continue
            if group_id and r.get("group") != group_id:
                continue
            out.append(r)
        return out

    def clear_deductions(self):
        self.set_flag("deductions", "[]")

    def group_deduct(self, group_id):
        """某组当堂累计扣分（连坐：把组内每个人的扣分加起来）。"""
        return sum(int(r.get("delta") or 0)
                   for r in self.deductions(group_id=group_id))

    # ---------------------------------------------------- 上课 / 下课（课堂）
    def session(self):
        """当前课堂状态：{"started_at":..., "label":...}，空 = 未上课。"""
        try:
            d = json.loads(self.get_flag("session") or "{}")
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def session_start(self, klass="", label="", seats=None):
        """上课：开一堂新课（清空上堂扣分，重新从每组 10 分开始）。

        ★ 4.2.3 起上课要**选班级**：这一堂课教师端就只处理这个班 ——
          下发只发给这个班的学生、课堂状态围绕这个班转。klass 可为空
          （= 不限定，老用法），但推荐课堂里都选上。

        ★ 4.3.3 ``seats`` 是本堂机号范围（如 "1-56"），用来兜住「学生端
          根本没开 / 没登记 / 断网」的机位 —— 那些机位连 seen 都没有，
          光靠成绩表永远发现不了。达标线每堂课回到「自动跟随下发题数」。
        """
        d = {"started_at": int(time.time()),
             "klass": str(klass or "").strip()[:40],
             "label": str(label or "").strip()[:40]}
        self.set_flag("session", json.dumps(d, ensure_ascii=False))
        # ★ 4.3.2：把这次选的班级记进班级簿。下课归档会清空 reports/seen，
        #   不记下来的话，下一堂课「上课」弹窗的班级下拉又是空的。
        self.remember_klass(d["klass"])
        if seats is not None:
            self.set_seats(seats)
        self.set_goal(None)             # 新的一堂课回到自动
        self.clear_deductions()
        # 新的一堂课，积分从 0 重新攒（老师没按下课直接点上课时也不串堂）
        self.clear_points()
        return d

    def session_end(self):
        """下课：把本堂扣分按班级导出成 JSON，然后清空（返回导出结果）。

        ★ 4.2.3 下课 = 本堂课**整周期收尾**：除了原有的扣分导出 + 成绩归档，
          调用方（teacher 路由）还会把下发 / 小组竞赛 / 分组全部清掉，
          教师端回到"等下一次上课选班"的初始状态。
        """
        info = self.session()
        arr = self.deductions()
        self.set_flag("session", json.dumps({}, ensure_ascii=False))
        self.clear_deductions()
        return info, arr

    # ------------------------------------------------------ 小组竞赛（课堂开关）
    def group_race(self):
        """「小组竞赛」是否开启（课堂可选功能，默认关）。"""
        return (self.get_flag("group_race") or "").strip() == "on"

    def set_group_race(self, on):
        self.set_flag("group_race", "on" if on else "off")

    def group_mode(self):
        """「分组模式」总开关（课堂可选功能，默认关）。

        ★ 两级语义：分组模式开 = 分组布局可用（L1）；
          再点「开始竞赛」= 学生端右栏进实时榜（L2）。两者都存 flags，
          下课 / 换班随小组竞赛一起清掉。
        """
        return (self.get_flag("group_mode") or "").strip() == "on"

    def set_group_mode(self, on):
        self.set_flag("group_mode", "on" if on else "off")

    def group_panel(self, klass, student, limit=3):
        """学生端右栏 / 教师端组头要的全部数据。

        计分口径（4.1.8 起，按老师定的口径）：
          · 每组课堂表现 **10 分底**，一人扣分**全组连坐**（组内扣分累加）
          · 表现百分制 = max(0, 10 - 组扣分) × 10
          · 正确率百分制 = 组内已交卷学生平均正确率 × 100（无人交卷 = 空）
          · 综合分 = 正确率 × 50% + 表现 × 50%（无人交卷时综合 = 表现）
        三个名次一起算：综合、正确率、表现 —— 老师讲评时三项都能说。
        """
        try:
            layout = json.loads(self.get_flag("students_layout") or "{}")
        except Exception:
            layout = {}
        groups = layout.get("groups") or []
        session = self.session()
        if not groups:
            return {"on": True, "group": None, "wrongs": [], "more": 0,
                    "session": session}

        rows = self.students()
        rate = {(r[0], r[1]): float(r[6] or 0.0) for r in rows}
        graded = {(r[0], r[1]) for r in rows if (r[5] or 0) > 0}

        def split(k):
            k = str(k or "")
            if "\u0000" in k:
                a, b = k.split("\u0000", 1)
                return a, b
            return "", k

        stats = []
        for g in groups:
            mem = self._real_members([str(x) for x in (g.get("members") or [])])
            vals = [rate.get(split(k), 0.0) for k in mem if split(k) in graded]
            rate_avg = (sum(vals) / len(vals)) if vals else None
            gid = str(g.get("id") or "")
            deduct = self.group_deduct(gid)
            score10 = max(0, 10 - deduct)
            perf = score10 * 10
            r100 = (rate_avg * 100) if rate_avg is not None else None
            comp = (r100 * 0.5 + perf * 0.5) if r100 is not None else float(perf)
            stats.append({"id": gid, "members": mem, "rate": rate_avg,
                          "deduct": deduct, "score10": score10, "perf": perf,
                          "r100": r100, "comp": comp})

        def ranks(key):
            """竞赛式并列名次：同分同名次，下一名按位次跳（1,1,3）。

            要点：表现分都是 10 分的组必须都显示"第 1"，
            而不是被依次标成 1~10 —— 后者会被老师读成"这组被扣了很多"。
            """
            def val(i):
                v = stats[i][key]
                return -1.0 if v is None else float(v)

            order = sorted(range(len(stats)), key=lambda i: (-val(i), i))
            out = [0] * len(stats)
            prev_v = None
            prev_rank = 0
            for pos, i in enumerate(order):
                v = val(i)
                if prev_v is not None and abs(v - prev_v) < 1e-9:
                    out[i] = prev_rank
                else:
                    out[i] = pos + 1
                    prev_rank = pos + 1
                    prev_v = v
            return out

        rk_all, rk_rate, rk_perf = ranks("comp"), ranks("r100"), ranks("perf")

        want = (klass or "", student or "")
        mine = None
        for i, st in enumerate(stats):
            if any(split(k) == want for k in st["members"]):
                mine = i
                break
        if mine is None:
            return {"on": True, "group": None, "wrongs": [], "more": 0,
                    "session": session}

        st = stats[mine]
        base = {
            "name": "第 %d 组" % (mine + 1),
            "index": mine + 1,
            "size": len(st["members"]),
            "rate": st["rate"],
            "rank": rk_all[mine],
            "rankRate": rk_rate[mine],
            "rankPerf": rk_perf[mine],
            "total": len(stats),
            "deduct": st["deduct"],
            "score10": st["score10"],
            "perf": st["perf"],
            "composite": st["comp"],
        }

        # 本组扣分明细（学生端要看"扣了谁、为什么"）
        base["deductions"] = [
            {"seat": r.get("seat") or "", "student": r.get("student") or "",
             "reason": r.get("reason") or "", "delta": int(r.get("delta") or 0),
             "ts": int(r.get("ts") or 0)}
            for r in self.deductions(group_id=st["id"])
        ][-6:]

        # 本组错题（互助卡）
        try:
            wrows = self.wrong_items(False, klass or None, None)
        except Exception:
            wrows = []
        try:
            last = self.last_attempt(False, klass or None, None)
        except Exception:
            last = {}
        want_set = {split(k) for k in st["members"]}
        wrongs = []
        seen = set()
        for (ts, k, stu, qid, subj, title, sub, sub_text, label,
             sc, tt, sec) in wrows:
            if (k, stu) not in want_set:
                continue
            la = last.get((k, stu, qid))
            if la and la[1] and la[0] >= la[1] - 1e-6:
                continue
            key = (qid, k, stu)
            if key in seen:
                continue
            seen.add(key)
            wrongs.append({"qid": qid, "student": stu,
                           "lost": max(0, int(round(float(tt or 0) - float(sc or 0)))),
                           "text": (sub_text or label or title or "").strip()})
        wrongs.sort(key=lambda r: (-int(r.get("lost") or 0), str(r.get("qid"))))
        base["wrongs"] = wrongs[:limit]
        base["more"] = max(0, len(wrongs) - limit)
        return {"on": True, "group": base, "wrongs": base["wrongs"],
                "more": base["more"], "session": session}

    def set_flag(self, name, value):
        """写一个课堂开关状态（如 ban_help）。"""
        with self._lock:
            self.con.execute(
                "INSERT OR REPLACE INTO flags(name,value) VALUES(?,?)",
                (name, str(value)))
            self.con.commit()

    def get_flag(self, name):
        """读一个课堂开关状态，没有则返回空串。"""
        try:
            r = self.q.execute(
                "SELECT value FROM flags WHERE name=?", (name,)).fetchone()
        except Exception:
            return ""
        return (r[0] if r else "") or ""

    # ---- 5.2.0 集中判分 attempt 队列 ----
    def attempt_new(self, attempt_id, qid, klass, student, bank_version):
        """幂等创建 attempt；已存在则返回 False。"""
        try:
            ts = int(time.time())
            self.con.execute(
                "INSERT INTO attempts(attempt_id,qid,klass,student,bank_version,"
                "state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (attempt_id, qid, klass, student, bank_version,
                 "pending", ts, ts))
            self.con.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def attempt_state(self, attempt_id):
        """查询 attempt 状态。"""
        r = self.q.execute(
            "SELECT attempt_id, state, got, total, error, grader_version,"
            " report_json, failed_ops, failed_items, created_at, updated_at"
            " FROM attempts WHERE attempt_id=?", (attempt_id,)).fetchone()
        if not r:
            return None
        return {
            "attempt_id": r[0], "state": r[1], "got": r[2], "total": r[3],
            "error": r[4], "grader_version": r[5],
            "report": json.loads(r[6]) if r[6] else None,
            # 存的是 JSON 文本（与 reports 表口径一致），取回要还原为 list
            "failed_ops": json.loads(r[7]) if r[7] else [],
            "failed_items": json.loads(r[8]) if r[8] else [],
            "created_at": r[9], "updated_at": r[10],
        }

    def attempt_recent(self, limit=20):
        """最近的集中判分队列（待判 / 判分中 / 已回 / 失败），教师端概览页用。"""
        rows = self.q.execute(
            "SELECT attempt_id, qid, klass, student, state, got, total, error,"
            " created_at, updated_at FROM attempts"
            " ORDER BY created_at DESC LIMIT ?",
            (max(1, min(100, int(limit))),)).fetchall()
        return [{
            "attempt_id": r[0], "qid": r[1], "klass": r[2] or "",
            "student": r[3] or "", "state": r[4] or "",
            "got": r[5], "total": r[6], "error": r[7] or "",
            "created_at": r[8], "updated_at": r[9],
        } for r in rows]

    def report_detail(self, attempt_id):
        """返回完整判分报告（attempt_done 后才有）。"""
        st = self.attempt_state(attempt_id)
        return st["report"] if st else None

    def report_detail_save(self, attempt_id, report, failed_ops, failed_items,
                           grader_version):
        """保存判分详情（attempt_done 前调用）。"""
        self.con.execute(
            "UPDATE attempts SET report_json=?, failed_ops=?, failed_items=?,"
            " grader_version=? WHERE attempt_id=?",
            (json.dumps(report, ensure_ascii=False),
             json.dumps(failed_ops or [], ensure_ascii=False),
             json.dumps(failed_items or [], ensure_ascii=False),
             grader_version, attempt_id))
        self.con.commit()

    def attempt_done(self, attempt_id, got, total, error):
        """标记判分完成。"""
        self.con.execute(
            "UPDATE attempts SET state='done', got=?, total=?, error=?,"
            " updated_at=? WHERE attempt_id=?",
            (got, total, error, int(time.time()), attempt_id))
        self.con.commit()

    def attempt_failed(self, attempt_id, error):
        """标记判分失败。"""
        self.con.execute(
            "UPDATE attempts SET state='failed', error=?, updated_at=?"
            " WHERE attempt_id=?",
            (error, int(time.time()), attempt_id))
        self.con.commit()

    def set_ban_help(self, on):
        """一键「禁止请教」：开启后学生端求指教无法点击/生效。"""
        self.set_flag("ban_help", "1" if on else "0")

    def ban_help(self):
        """当前是否禁止请教。"""
        return self.get_flag("ban_help") == "1"

    def archive_history(self):
        """归档区概览：``(次数, 最近一次时间戳, 累计成绩条数)``。界面据此提示。"""
        try:
            row = self.q.execute(
                "SELECT COUNT(*), MAX(ts), COALESCE(SUM(reports),0) "
                "FROM archives").fetchone()
            return (row[0] or 0, row[1] or 0, row[2] or 0)
        except Exception:
            return (0, 0, 0)

    def count(self):
        return self.q.execute("SELECT COUNT(*) FROM reports").fetchone()[0]

    def count_demo(self):
        """来自教师机自己那台学生端的条数（默认不计入统计的那部分）。

        为什么单列：教师在本机讲题时上报的记录会被标 demo 并**默认排除**，
        界面三张表因此可能是空的——教师会以为"学生端没上报"。
        这里给出一个持久化的数字（重启教师端也还在），界面据此显眼提示。
        """
        try:
            return self.q.execute(
                "SELECT COUNT(*) FROM reports WHERE COALESCE(demo,0)=1").fetchone()[0]
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # 记录导出 / 导入：换教师机、重装系统前把收到的成绩备份出来，之后导回去。
    # 与「一键归档」的区别：归档是把本节课数据**移出**界面（活动表清空、留档），
    # 导出后活动数据仍在界面上；导入则是在当前库里追加或覆盖。
    # ------------------------------------------------------------------
    # ------------------------------------------------ 5.0.1 授课进度
    @staticmethod
    def _tp_dict(r):
        if not r:
            return None
        try:
            qids = json.loads(r[2] or "[]")
        except Exception:
            qids = []
        return {"klass": r[0] or "", "qid": int(r[1] or 0),
                "qids": qids if isinstance(qids, list) else [],
                "qtitle": r[3] or "", "subject": r[4] or "",
                "note": r[5] or "", "source": r[6] or "manual",
                "updated_at": int(r[7] or 0)}

    def teach_progress_set(self, klass, qid, qids=None, qtitle="", subject="",
                           note="", source="manual", lesson_id=None):
        """记一条授课进度。qids 是本次一组题，qid 是当前题。"""
        with self._lock:
            self.con.execute(
                "INSERT INTO teach_progress(klass,lesson_id,qids,qid,qtitle,"
                "subject,note,source,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (str(klass or "").strip(), lesson_id,
                 json.dumps(qids or [], ensure_ascii=False), int(qid or 0),
                 qtitle or "", subject or "", note or "",
                 source or "manual", int(time.time())))
            self.con.commit()
        return True

    def teach_progress_current(self, klass):
        """某班当前进度；没手动记录时从长期/活动明细自动推断，并标注来源。"""
        klass = str(klass or "").strip()
        if not klass:
            return None
        row = self.q.execute(
            "SELECT klass,qid,qids,qtitle,subject,note,source,updated_at "
            "FROM teach_progress WHERE klass=? ORDER BY updated_at DESC,id DESC LIMIT 1",
            (klass,)).fetchone()
        if row:
            return self._tp_dict(row)
        row = self.q.execute(
            "SELECT qid,subject,ts FROM lesson_reports WHERE klass=? "
            "ORDER BY ts DESC,id DESC LIMIT 1", (klass,)).fetchone()
        if not row:
            row = self.q.execute(
                "SELECT qid,subject,ts FROM reports WHERE klass=? "
                "AND COALESCE(demo,0)=0 ORDER BY ts DESC,id DESC LIMIT 1",
                (klass,)).fetchone()
        if not row or not row[0]:
            return None
        return {"klass": klass, "qid": int(row[0]), "qids": [int(row[0])],
                "qtitle": "", "subject": row[1] or "", "note": "",
                "source": "auto", "updated_at": int(row[2] or 0)}

    def teach_progress_all(self):
        """按班总览：每个班一条当前进度，按更新时间倒序。"""
        klasses = set()
        try:
            klasses.update(self.klass_book() or [])
        except Exception:
            pass
        for sql in ("SELECT DISTINCT klass FROM teach_progress",
                    "SELECT DISTINCT klass FROM lesson_reports",
                    "SELECT DISTINCT klass FROM reports"):
            try:
                for r in self.q.execute(sql):
                    if r[0]:
                        klasses.add(str(r[0]).strip())
            except Exception:
                pass
        out = []
        for k in sorted(x for x in klasses if x):
            cur = self.teach_progress_current(k)
            if cur:
                out.append(cur)
        out.sort(key=lambda x: -(x.get("updated_at") or 0))
        return out

    def teach_progress_observed(self, klass):
        """某班学生**实际练过**的题：``{qid: 最近一次练习时间}``。

        这是进度自动化的第二条腿：老师不一定每道题都「下发」，但学生只要
        在教师端留下了这道题的作答，就一定上过 / 练过。把它并进「已覆盖」，
        不需要老师再手动点一遍，也不会因为忘记录而漏掉。
        """
        k = str(klass or "").strip()
        if not k:
            return {}
        rows = self.q.execute(
            "SELECT qid, MAX(ts) FROM ("
            "  SELECT qid, ts FROM lesson_reports WHERE klass=?"
            "  UNION ALL"
            "  SELECT qid, ts FROM reports WHERE klass=? AND COALESCE(demo,0)=0"
            ") WHERE qid IS NOT NULL GROUP BY qid",
            (k, k)).fetchall()
        out = {}
        for qid, ts in rows:
            try:
                qi = int(qid)
            except (TypeError, ValueError):
                continue
            if qi:
                out[qi] = int(ts or 0)
        return out

    def teach_progress_taught(self, klass):
        """某班**已覆盖**题集合：manual/auto/undo + 学生实际练过（observed）。

        ★ 5.0.9 起「已讲」不再只看 manual：
          · 下发题目 = 讲过（source=auto，见 /teacher/assign）；
          · 老师口头讲、没下发的，仍可手动记（manual）；
          · 记错了点「取消」→ 写一条 undo，**比它更早的标记作废**；
          · 学生练过但老师没点下发的题 → source=observed，自动补进覆盖。
        ★ undo 是显式否决：只要这道题在 teach_progress 里出现过（含 undo），
          就不再由 observed 自动补回来，避免“取消了又冒出来”。
        """
        k = str(klass or "").strip()
        if not k:
            return {}
        rows = self.q.execute(
            "SELECT qids, source FROM teach_progress WHERE klass=?"
            " ORDER BY updated_at ASC, id ASC", (k,)).fetchall()
        taught = {}
        touched = set()
        for raw, src in rows:
            try:
                ids = json.loads(raw or "[]")
            except Exception:
                ids = []
            for q in ids or []:
                try:
                    qi = int(q)
                except (TypeError, ValueError):
                    continue
                touched.add(qi)
                if src == "undo":
                    taught.pop(qi, None)
                else:
                    taught[qi] = src or "manual"
        for qi in self.teach_progress_observed(k):
            if qi not in touched:
                taught[qi] = "observed"
        return taught

    def teach_progress_cancel(self, klass, qid):
        """取消某题「已讲」（写一条 undo 记录，不改历史）。"""
        k = str(klass or "").strip()
        try:
            qi = int(qid)
        except (TypeError, ValueError):
            return False
        if not (k and qi):
            return False
        self.teach_progress_set(k, qi, [qi], "", "", "", "undo")
        return True

    def teach_progress_overview(self):
        """全部班级概览：每班已讲题集合 + 最近记录时间。

        班级来源要全：班级簿（老师用过的）、**名单里的班**（还没上过也要出现，
        否则"漏了哪个班"看不出来）、进度表 / 成绩表里出现过的。
        """
        klasses = []
        seen = set()

        def _add(k):
            s = str(k or "").strip()
            if s and s not in seen:
                seen.add(s)
                klasses.append(s)

        for k in self.klass_book() or []:
            _add(k)
        for sql in ("SELECT DISTINCT klass FROM roster",
                    "SELECT DISTINCT klass FROM teach_progress",
                    "SELECT DISTINCT klass FROM lesson_reports",
                    "SELECT DISTINCT klass FROM reports"):
            try:
                for r in self.q.execute(sql):
                    _add(r[0])
            except Exception:
                pass

        out = []
        for k in klasses:
            taught = self.teach_progress_taught(k)
            observed = self.teach_progress_observed(k)
            row = self.q.execute(
                "SELECT MAX(updated_at) FROM teach_progress WHERE klass=?",
                (k,)).fetchone()
            last_progress = int((row[0] if row else 0) or 0)
            last_observed = max(observed.values(), default=0)
            sources = {"auto": 0, "manual": 0, "observed": 0}
            for src in taught.values():
                if src in sources:
                    sources[src] += 1
                else:
                    sources["manual"] += 1
            out.append({"klass": k,
                        "qids": sorted(taught.keys()),
                        "lastAt": max(last_progress, last_observed),
                        "sources": sources,
                        "observed": len(observed),
                        "taught": {str(q): src for q, src in taught.items()}})
        out.sort(key=lambda x: (-x["lastAt"], x["klass"]))
        return out

    def teach_progress_history(self, klass, limit=30):
        rows = self.q.execute(
            "SELECT klass,qid,qids,qtitle,subject,note,source,updated_at "
            "FROM teach_progress WHERE klass=? "
            "ORDER BY updated_at DESC,id DESC LIMIT ?",
            (str(klass or "").strip(), max(1, min(200, int(limit or 200))))
        ).fetchall()
        return [self._tp_dict(r) for r in rows]

    def export_records(self, path):
        """把当前全部成绩记录（reports）导出为 JSON 备份，返回导出的条数。

        备份是**可读 JSON**（不是二进制），老师能用记事本打开核对，
        也能只取其中一部分另存。
        """
        cur = self.q.execute("SELECT * FROM reports")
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

    def import_records(self, path, mode="merge"):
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
                self.con.execute("PRAGMA table_info(reports)").fetchall()]
        here = [c for c in here if c != "id"]
        with self._lock:
            if mode == "replace":
                self.con.execute("DELETE FROM reports")
            cols = [c for c in (obj.get("columns") or list(rows[0].keys()))
                    if c in here]
            if not cols:
                raise ValueError("备份里的列与本库对不上，无法导入")
            sql = ("INSERT INTO reports(%s) VALUES(%s)"
                   % (",".join(cols), ",".join("?" * len(cols))))
            n = 0
            for r in rows:
                self.con.execute(sql, [r.get(c) for c in cols])
                n += 1
            self.con.commit()
        self._cache_drop()      # 导进来的可能是别的班/别的日期
        if mode == "replace":
            return (n, "已覆盖导入 %d 条记录（原有记录已清空）" % n)
        return (n, "已导入 %d 条记录" % n)

    def close(self):
        """关掉所有连接（写连接 + 各线程开出来的只读连接）。"""
        with self._readers_lock:
            readers, self._readers = self._readers, []
        for con in readers + [getattr(self, "con", None)]:
            try:
                con.close()
            except Exception:
                pass
