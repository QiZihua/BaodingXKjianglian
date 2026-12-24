# -*- coding: utf-8 -*-
"""教师机本地成绩库（收到的判分结果存这里，供界面汇总）。

刻意与学生端 store.py 分开：学生端那库会被"全部重做/换学生"清空，
且机房还原卡可能直接抹掉；教师机这库才是**唯一可信的历史**。

* 5.2.1 P0-2：业务方法已按域拆到 ``db_parts/``，本文件只保留连接、
  缓存、静态口径工具与同名转调入口（Facade）。
"""
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

from .db_parts.base import (CALL_KEEP, INDEXES, SCHEMA, UNSORTED_SUB, VIEWS,
                            _DAY, _STU_SQL, _day_range)
# ★ 7.0.5：彩蛋门槛只有一处真源（src/timer.py 的 EGG_LIMIT），不再手抄 120.0
from ..timer import EGG_LIMIT as _EGG_LIMIT

# ★ 5.8.7：单题加星的彩蛋门槛（秒）。口径只有一处真源 —— src/timer.py 的
#   EGG_LIMIT：学生端"出彩蛋"和教师端"给星"是同一条线，差一秒就会出现
#   "彩蛋弹了但没加星"或"没彩蛋却悄悄加星"。回归里有对拍用例守着这一条。
#   （7.0.5 起直接 import；pet_rules 里那个没人读的同名常量已删。）


class _Conn(sqlite3.Connection):
    """连接级兜底：**任何一条语句失败都先回滚再抛**。

    ★ 2026-12-10 机房事故（全班不能评分 / 结束下发失败 / 下课失败）的根因：
      ``add()`` 只 ``except sqlite3.IntegrityError``，别的异常直接往外抛，
      那条 INSERT 已经开启的写事务既没 commit 也没 rollback；而连接是
      按请求新建、从不关闭的（见 core/services/teacher_grade.py 的 _db()），
      于是 teacher.db 的写锁被一个**再也无人引用**的连接永久钉住 ——
      之后所有写入都等满 busy_timeout 后报 database is locked。

      只要语句一失败就 rollback，事务就不可能泄漏到连接生命周期之外。
    """

    def _rollback_quiet(self) -> None:
        try:
            if self.in_transaction:
                self.rollback()
        except Exception:  # noqa: BLE001  回滚失败也只能算了
            pass

    def execute(self, sql, parameters=()):  # noqa: D102
        try:
            return super().execute(sql, parameters)
        except Exception:
            self._rollback_quiet()
            raise

    def executemany(self, sql, seq_of_parameters):  # noqa: D102
        try:
            return super().executemany(sql, seq_of_parameters)
        except Exception:
            self._rollback_quiet()
            raise

    def executescript(self, script):  # noqa: D102
        try:
            return super().executescript(script)
        except Exception:
            self._rollback_quiet()
            raise


class TeacherDB:
    _STU_SQL = _STU_SQL

    GOAL_KEY = "classroom_goal"      # 空 = 自动跟随本轮下发题数；数字 = 老师手改

    SEATS_KEY = "classroom_seats"    # 本堂机号范围（如 "1-56"），空 = 不检查未签到

    KLASS_BOOK_KEY = "klass_book"

    ROSTER_STRICT_KEY = "roster_strict"

    TIMER_OP_KEY = "timer.op_sec"

    TIMER_CHOICE_KEY = "timer.choice_sec"

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # ★ 锁必须最早建：__init__ 里调的 _migrate_v500() 也是「写方法」，
        #   会被 __getattr__ 套上写守卫，守卫第一件事就是拿这把锁。
        # ★ RLock 而不是 Lock：写方法会被包一层「进程级串行 + 失败回滚」的
        #   守卫（见 __getattr__ / _write_guard），守卫里再加一次 self._lock，
        #   自己调自己的写方法（add → pet_award_points）才不会自锁。
        self._lock = threading.RLock()
        # 写事务泄漏看门狗：真出意外时把库救回来，而不是等老师重启软件。
        self._txn_recoveries = 0
        self._watching = True
        self.con = sqlite3.connect(str(self.path), check_same_thread=False,
                                   timeout=10.0, factory=_Conn)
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
                         ("rid", "TEXT"),
                         ("used_hint", "INTEGER DEFAULT 0")):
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
            # ★ 5.7.0：任务绑定下发批次（老库平滑升级）
            "ALTER TABLE class_task ADD COLUMN assign_ts REAL DEFAULT 0",
            # ★ 5.8.7：把"这一批题"落到任务行上 —— 结算发生在截止之后，
            #   那时 assign 表可能已被下一轮下发覆盖，只剩这里能还原 qids。
            "ALTER TABLE class_task ADD COLUMN qids TEXT DEFAULT ''",
            "ALTER TABLE class_task ADD COLUMN base_id INTEGER DEFAULT 0",
            "ALTER TABLE class_task ADD COLUMN deadline_ts REAL DEFAULT 0",
            # ★ 6.3.0：长期明细补 used_hint（老库平滑升级；表不存在则跳过）
            "ALTER TABLE lesson_reports ADD COLUMN used_hint INTEGER DEFAULT 0",
            # ★ 7.2.1：长期明细补 qtitle —— 归档后 reports 被清空，
            #   以前题名只存在 reports.qtitle，学情/错题里就只剩题号了。
            "ALTER TABLE lesson_reports ADD COLUMN qtitle TEXT DEFAULT ''",
        ):
            try:
                self.con.execute(_sql)
            except Exception:
                pass
        # ★ 5.8.1：商店兑换改为"先入袋、再使用"，老库补 used 列：
        #   默认 1 = 历史购买都已即时到账，不能当成待用再发一次。
        try:
            self.con.execute(
                "ALTER TABLE shop_purchase ADD COLUMN used INTEGER DEFAULT 1")
        except Exception:
            pass
        # ★ 5.6.0：shop_purchase 早期版本带了 UNIQUE(sku,klass,student,created_at)，
        #   同一秒买两次就撞约束（实测第 2 次购买报 SERVER 错误）。这里检测到旧约束
        #   就重建表去掉它 —— 该表只记限购流水、无业务数据需要保留，重建安全。
        try:
            _ddl = self.con.execute(
                "SELECT sql FROM sqlite_master WHERE type='table'"
                " AND name='shop_purchase'").fetchone()
            if _ddl and _ddl[0] and "UNIQUE" in _ddl[0].upper():
                self.con.executescript(
                    "CREATE TABLE IF NOT EXISTS shop_purchase_new("
                    " id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL,"
                    " klass TEXT, student TEXT, created_at INTEGER NOT NULL,"
                    " used INTEGER DEFAULT 1);"
                    " INSERT INTO shop_purchase_new(sku,klass,student,created_at,used)"
                    " SELECT sku,klass,student,created_at,"
                    " COALESCE(used,1) FROM shop_purchase;"
                    " DROP TABLE shop_purchase;"
                    " ALTER TABLE shop_purchase_new RENAME TO shop_purchase;")
        except Exception:
            pass
        # ★ 5.8.4：兑换实付金额，用于"商品下架 / 已拥有宠物"时原价退碎片。
        #   必须放在上面"重建表去 UNIQUE"之后 —— 重建时不会带 paid 列。
        try:
            self.con.execute(
                "ALTER TABLE shop_purchase ADD COLUMN paid INTEGER DEFAULT 0")
        except Exception:
            pass
        # ★ 6.3.1：kpoint_map 主键由 label 扩为 (label, subject)（学情诊断按科目
        #   区分冲突通用词）。老库就地重建迁移：已有映射全部保留、subject 置 ''
        #   作通用映射；后面的 INDEXES 会为新表补回 idx_kpoint_module。
        try:
            _kp_cols = [r[1] for r in self.con.execute(
                "PRAGMA table_info(kpoint_map)").fetchall()]
            if _kp_cols and "subject" not in _kp_cols:
                self.con.executescript(
                    "ALTER TABLE kpoint_map RENAME TO kpoint_map_old;"
                    "CREATE TABLE kpoint_map("
                    " label TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',"
                    " module TEXT NOT NULL, standard TEXT, enabled INTEGER DEFAULT 1,"
                    " PRIMARY KEY(label, subject));"
                    "INSERT OR IGNORE INTO kpoint_map(label, subject, module, standard, enabled)"
                    " SELECT label, '', module, standard, COALESCE(enabled,1) FROM kpoint_map_old;"
                    "DROP TABLE kpoint_map_old;")
        except Exception:
            pass
        self.con.commit()
        # ★ 索引必须在补完缺列之后再建（见 INDEXES 上的说明）。
        #   首次升级老库时这一句要建 6 条索引、扫一遍全表，10 万行约 1 秒 ——
        #   一次性成本，之后 IF NOT EXISTS 都是空转。
        self.con.executescript(INDEXES)
        # ★ 7.2.1 成绩口径单一真源：v_reports = reports ∪ lesson_reports。
        #   每次启动**先 DROP 再建**，这样改了视图定义（加列、改过滤）能立即生效，
        #   不需要老师手动删库。视图只读，写侧（归档/清空）仍只碰 reports。
        try:
            self.con.execute("DROP VIEW IF EXISTS v_reports")
            self.con.executescript(VIEWS)
            self.con.commit()
        except Exception:  # noqa: BLE001
            logging.getLogger("xk.core").exception(
                "建 v_reports 视图失败（读查询会退回单表口径）")
        # ★ 5.0.0：老库首次打开时把 archives 里的历史明细展开到长期表，
        #   幂等且失败不阻断启动（见 _migrate_v500）。
        self._migrate_v500()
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
        self._start_txn_watch()
        # ★ 5.6.0：首装播种默认商品与羁绊（只做一次，flag 守着）。
        #   必须放在 __init__ **最后**：seed_defaults 内部要用到只读连接 self.q
        #   与缓存锁，提前调用会因 _tls 尚未建立而静默失败（播种只成功一半）。
        #   失败不阻断启动 —— 默认配置只是"省老师一步"，不是必需品。
        try:
            from .db_parts import features as _features
            _features.seed_defaults(self)
        except Exception:  # noqa: BLE001
            pass
        # ★ 5.8.8：经济参数 / 商品 / 羁绊全部内置。这里按版本号把常量覆盖进老库，
        #   老师以前改过的数值不再生效（教师端只剩展示 + 功能开关）。
        try:
            from src import pet_rules as _rules
            _rules.apply_builtin(self)
        except Exception:  # noqa: BLE001
            pass
        # ★ 考点→能力模块种子映射：首次启动补空灌入（INSERT OR IGNORE，
        #   不覆盖老师在映射弹窗里已有的人工口径）；失败不阻断启动。
        try:
            from src import kpoint_seed as _kpoint_seed
            _kpoint_seed.apply_builtin(self)
        except Exception:  # noqa: BLE001
            pass
        # ★ 7.2.1：每天首次启动自动备份一次。
        #   2026-12-23 事故最扎心的一条：名单整张表没了，本地只有一份 11-20 的
        #   旧备份 —— 备份这件事不能指望老师记得点，必须由程序自动做且自动轮转。
        # ★ 7.2.2 数据防呆：保留从「7 份」放宽到「14 份 + 最近 8 个自然周每周 1 份」；
        #   轮转前先验最新一份可用（见 data_backup_prune）；备份再拷一份到 文档\信考讲练备份。
        #   只在本机数据目录内操作，失败只记日志、不影响启动。
        try:
            from .db_parts import data_maintenance as _dm
            _today = time.strftime("%Y-%m-%d")
            if (self.get_flag("auto_backup_day") or "") != _today:
                _dm.data_backup(self)
                _dm.data_backup_prune(self, _dm.AUTO_KEEP_DAILY, "auto",
                                      weekly=_dm.AUTO_KEEP_WEEKLY)
                self.set_flag("auto_backup_day", _today)
                logging.getLogger("xk.core").info(
                    "每日自动备份完成（保留最近 %d 份 + 最近 %d 周周备份）",
                    _dm.AUTO_KEEP_DAILY, _dm.AUTO_KEEP_WEEKLY)
        except Exception:  # noqa: BLE001
            logging.getLogger("xk.core").exception(
                "每日自动备份失败（不影响使用，下次启动再试）")

    # ---------------- 写事务看门狗（2026-12-10 事故的兜底） ----------------
    def _start_txn_watch(self) -> None:
        """每 5 秒确认「写连接上没有滞留的未提交事务」，滞留超过 15 秒强制回滚。

        ★ 为什么需要：一旦某个写事务漏了 commit，整个库的写锁就被它占住，
          现场表现是全班评分全失败、结束下发/下课全失败，且**只能重启整个程序**。
          有了它，最坏情况也只是卡 15 秒，之后自动恢复并留一条日志。
        """
        def run() -> None:
            stuck = 0
            while self._watching:
                time.sleep(5)
                try:
                    with self._lock:
                        if not self.con.in_transaction:
                            stuck = 0
                            continue
                        stuck += 1
                        if stuck < 3:
                            continue
                        self.con.rollback()
                        stuck = 0
                        self._txn_recoveries += 1
                    try:
                        from .. import diaglog
                        diaglog.log("db_txn_leak",
                                    "写事务滞留 15s，已强制回滚（累计 %d 次）"
                                    % self._txn_recoveries)
                    except Exception:  # noqa: BLE001
                        pass
                except Exception:  # noqa: BLE001
                    pass

        threading.Thread(target=run, name="xk-db-txn-watch", daemon=True).start()

    def health(self) -> dict:
        """给教师端「运行诊断」用：写锁/事务/泄漏自愈次数。"""
        try:
            with self._lock:
                in_txn = bool(self.con.in_transaction)
        except Exception:  # noqa: BLE001
            in_txn = False
        return {
            "path": str(self.path),
            "write_txn_open": in_txn,
            "txn_recoveries": int(self._txn_recoveries),
            "readers": len(self._readers),
        }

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
        # ★ 5.3.11 服务端认人：上课班级 + 名单机号优先，客户端自报姓名兜底。
        klass, reported_student = self.canonical_student(
            klass, msg.get("student"), ip)
        # ★ 5.8.4 修复（S1）：规范身份回写给调用方。
        #   以前 add 只在函数内部改写 klass/student 再入库，msg 里仍是客户端
        #   自报的原名；server 紧接着用 msg 调 task_report，就出现"钱包加星用
        #   规范名、任务进度写自报名"，名单里的学生永远领不到任务奖励。
        msg["_c_klass"] = klass or ""
        msg["_c_student"] = reported_student or ""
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
                    "seconds,failed_ops,ts,ip,demo,qtitle,failed_items,client_ts,rid,used_hint)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (klass or "", reported_student or "未知",
                     msg.get("host") or "",
                     msg.get("qid"), msg.get("subject") or "",
                     msg.get("score") or 0, msg.get("total") or 0,
                     msg.get("seconds"), json.dumps(ops, ensure_ascii=False),
                     ts, ip,
                     1 if msg.get("demo") else 0,
                     (msg.get("qtitle") or "").strip(),
                     json.dumps(items, ensure_ascii=False) if items else "",
                     client_ts or None, rid or None,
                     1 if msg.get("used_hint") else 0))
                self.con.execute(
                    "INSERT OR REPLACE INTO seen(klass,student,host,ip,last_seen)"
                    " VALUES(?,?,?,?,?)",
                    (klass or "", reported_student or "未知",
                     msg.get("host") or "", ip, int(time.time())))
                self.con.commit()
            except sqlite3.IntegrityError:
                # 并发下同一 rid 撞唯一索引：视作重复，不当成写库失败
                return False
        # ★ 5.3.7：每题全对 → 按教师配置的「每题全对星」入账（星就是积分）。
        #   去重键改为「下发轮次 + 题号 + 班级 + 姓名」，防止同一题反复交卷刷星；
        #   老师重新下发同一题（base_id 变化）才算新一轮。任何宠物侧异常都不能
        #   反过来影响成绩入库。
        # ★ 5.8.7：收紧为"彩蛋制" —— 只有满分 **且用时 ≤ 彩蛋门槛**（与
        #   src/timer.py 的 EGG_LIMIT 同一口径）才给星，也就是学生看到的那个
        #   彩蛋窗里才有星；满分但超时只剩「本题用时」，不给星。
        #   没有用时（sec=None，判分时没在计时）同样不给星：那种情况学生端
        #   也不会出彩蛋，不能出现"没彩蛋却悄悄加了星"。
        try:
            total = float(msg.get("total") or 0)
            score = float(msg.get("score") or 0)
            try:
                fast = float(msg.get("seconds")) <= _EGG_LIMIT
            except (TypeError, ValueError):
                fast = False
            # ★ 7.0.5：老学生端（≤7.0.4）的摘要不含 seconds/used_hint，
            #   这两个值可被改包伪造 → 一律不给彩蛋星。成绩照常入库。
            if msg.get("_sig_legacy"):
                fast = False
            if total > 0 and score >= total and fast and not msg.get("demo") \
                    and not msg.get("used_hint"):
                who = str(reported_student or "").strip()
                qid = str(msg.get("qid") or "").strip()
                row = self.con.execute(
                    "SELECT base_id FROM assign WHERE id=1").fetchone()
                round_key = int(row[0] or 0) if row else 0
                if not round_key:
                    row = self.con.execute(
                        "SELECT id FROM lessons WHERE klass=?"
                        " ORDER BY started_at DESC,id DESC LIMIT 1", (klass,)).fetchone()
                    round_key = int(row[0] or 0) if row else 0
                pref = "q:%d:%s:%s:%s" % (round_key, qid, klass, who)
                cfg = self.pet_config()
                amount = int(cfg.get("points_per_question", 1) or 0)
                amount = max(0, min(100, amount))
                if amount:
                    paid = self.pet_award_points(
                        klass, who, amount, pref,
                        {"qid": msg.get("qid"), "ts": ts, "rid": rid or "",
                         "egg": True, "seconds": msg.get("seconds")})
                    if paid:
                        # 回给 ack：学生端彩蛋窗据此确认"这题确实加了星"
                        w = self.pet_wallet(klass, who) or {}
                        msg["_award"] = {"points": paid,
                                         "wallet": int(w.get("points") or 0)}
        except Exception as exc:                      # noqa: BLE001
            logging.getLogger("xk.pet").warning("pet award failed: %r", exc)
        # 清单缓存失效放在锁外（_note_new 要拿 _cache_lock，避免锁套锁）
        self._note_new("classes", klass)
        self._note_new("days", time.strftime("%Y-%m-%d", time.localtime(ts)))
        # ★ 2026-12-10：这行以前写在 return True **之后**，等于永远不执行 ——
        #   题号清单缓存从来不失效，新交的题在"按题筛选"里要等缓存过期才出现。
        self._note_new("qlist", msg.get("qid"))
        return True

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
            # 支持三位数字并截到 99：老师写成 1-100 时明确按 1-99 处理，
            # 而不是整段丢掉（前端上课弹窗会给同样的提示）。
            m = re.fullmatch(r"(\d{1,3})(?:[-~–至](\d{1,3}))?", part)
            if not m:
                continue
            a = int(m.group(1))
            b = int(m.group(2) or a)
            if b < a:
                a, b = b, a
            for n in range(max(1, a), min(99, b) + 1):
                out.add(n)
        return sorted(out)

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
        # ★ 7.2.1 并源：只查 reports 时，下课归档一清，日期下拉就整列变空
        #   （老师看到的现象是"学情/错题选不出日期"）。改用 v_reports 覆盖历史。
        sql = ("SELECT DISTINCT " + _DAY + " FROM v_reports WHERE "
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
        """筛选条件零件 ``(parts, args)``，供还要再追加条件的查询复用。

        ★ 6.2.2：课中不再**强制**锁本堂。是否「本堂口径」由调用方通过
          ``day="session"`` 显式表达（前端范围条时间段的「本堂」选项；
          不传时间时的默认本堂由 core.routers.teacher._filter 兜底）。
          传了 klass → 就查那个班（课中也能切班看别班历史）。
        """
        parts, args = [], []
        if not include_demo:
            parts.append("COALESCE(demo,0)=0")
        if isinstance(day, str) and day.strip() == "session":
            sk, since = self.classroom_scope()
            if since:
                k = (klass or "").strip() or sk
                if k:
                    parts.append("klass=?")
                    args.append(k)
                parts.append("ts>=?")
                args.append(since)
                return parts, args
            day = None          # 不在上课中：「本堂」退化成不筛时间
        if klass:
            parts.append("klass=?")
            args.append(klass)
        if day:
            # ★ 用 ts 区间，不写 date(ts,...)=?：后者在列上套函数，索引全废。
            lo, hi = _day_range(day)
            parts.append("ts>=? AND ts<?")
            args.extend((lo, hi))
        return parts, args

    def _lr_parts(self, klass=None, day=None):
        """``lesson_reports``（已归档长期明细）版筛选零件。

        这张表没有 demo 列，其余口径与 :meth:`_parts` 一致：
        klass / day（"session" = 上课以来）/ 都不给 = 全部历史。
        """
        parts, args = [], []
        if isinstance(day, str) and day.strip() == "session":
            sk, since = self.classroom_scope()
            if since:
                k = (klass or "").strip() or sk
                if k:
                    parts.append("klass=?")
                    args.append(k)
                parts.append("ts>=?")
                args.append(since)
                return parts, args
            day = None
        if klass:
            parts.append("klass=?")
            args.append(klass)
        if day:
            lo, hi = _day_range(day)
            parts.append("ts>=? AND ts<?")
            args.extend((lo, hi))
        return parts, args

    @staticmethod
    def _where(include_demo):
        """是否排除"教师机本机演示"记录（默认排除）。"""
        return "" if include_demo else " WHERE COALESCE(demo,0)=0"

    @staticmethod
    def _items_of(failed_ops, failed_items):
        """把一条记录的失败项解析成统一结构。

        ``[{"op","label","sub","sub_text","rid","prop"}]``

        ``rid``（官方 rule_id）与 ``prop``（算子号）是 7.1.0 起上报的评分点
        身份；老版本学生端没这两项时为 0/""，调用方需回落到 ``label`` 聚合。
        """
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
                    try:
                        rid = int(d.get("rid") or 0)
                    except Exception:
                        rid = 0
                    items.append({"op": op,
                                  "label": (d.get("label") or "").strip() or op,
                                  "sub": sub,
                                  "sub_text": (d.get("sub_text") or "").strip(),
                                  "rid": rid,
                                  "prop": (d.get("prop") or "").strip()})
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
                                  "sub": None, "sub_text": "",
                                  "rid": 0, "prop": ""})
        except Exception:
            pass
        return items

    def clear(self):
        with self._lock:
            self.con.execute("DELETE FROM reports")
            self.con.execute("DELETE FROM seen")
            self.con.commit()
        self._cache_drop()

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

    @staticmethod
    def _real_members(mem) -> list:
        """只留真实学生键。

        教师端为了对齐机房物理座位，会在分组的 members 里插入空座位占位键
        （``\u0001seat:<号>``，前端 StuCard.holeKey 生成）。这些不是人，
        算人数、算组均分、找"谁在哪组"时都必须排除，否则 6 人组会显示 7 人。
        """
        return [k for k in mem if not str(k).startswith("\u0001")]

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

    def close(self):
        """关掉所有连接（写连接 + 各线程开出来的只读连接）。"""
        with self._readers_lock:
            readers, self._readers = self._readers, []
        for con in readers + [getattr(self, "con", None)]:
            try:
                con.close()
            except Exception:
                pass

    # ---------------- 分域同名转调（P0-2） ----------------
    _METHOD_MAP: dict = {}

    def __getattr__(self, name):
        """域方法按需绑定；保留旧 ``db.xxx()`` 调用方式，避免一次性改全部调用方。

        ★ 写方法额外套一层 ``_write_guard``：进程级串行 + 失败必回滚。
          这条是 2026-12-10 事故的直接修复 —— 同一个库有了多把写连接时，
          只要有一处漏提交，其余人全部 database is locked。
        """
        fn = self._METHOD_MAP.get(name)
        if fn is None:
            raise AttributeError(f"TeacherDB has no attribute {name!r}")
        if name in _WRITE_METHODS:
            bound = self._write_guard(fn)
        else:
            bound = fn.__get__(self, type(self))
        setattr(self, name, bound)
        return bound

    def _write_guard(self, fn):
        """包一层写守卫：加写锁 → 执行 → 异常先回滚再抛。"""
        def call(*args, **kwargs):
            with self._lock:
                try:
                    return fn(self, *args, **kwargs)
                except Exception:
                    try:
                        if self.con.in_transaction:
                            self.con.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    raise
        call.__name__ = getattr(fn, "__name__", "write")
        call.__doc__ = getattr(fn, "__doc__", None)
        return call

    def __dir__(self):
        return sorted(set(super().__dir__()) | set(self._METHOD_MAP))


# 域模块在类定义之后导入，避免与 db.py 形成循环依赖。
from .db_parts import (archive, assign, attempts, calls, data_maintenance, diagnosis,
                       features, groups, pets, progress, roster, seats, session,
                       stats, students)

_DOMAIN_MODULES = (calls, students, roster, seats, stats, diagnosis, assign, groups,
                   session, archive, progress, attempts, pets, data_maintenance,
                   features)
TeacherDB._METHOD_MAP = {
    name: getattr(mod, name)
    for mod in _DOMAIN_MODULES
    for name in getattr(mod, "__all__", ())
}


# ---------------------------------------------------------------- 写方法清单
# ★ 冻结版（PyInstaller）里 inspect.getsource 拿不到源码，所以必须有一份
#   硬编码兜底；能拿到源码时再自动并集，新增的写方法不用回来改这里。
_WRITE_FALLBACK = frozenset({
    "add", "touch", "touch_throttled", "mark_offline", "set_flag",
    "assign_set", "assign_clear", "assign_extend", "clear_points",
    "mark_assign_done", "attempt_new", "attempt_done", "attempt_failed",
    "report_detail_save", "archive_all", "import_records", "data_purge",
    "data_quarantine", "data_restore", "roster_add", "roster_update",
    # ★ 6.1：清理四类对象 + 裁备份，都是真删，冻结版必须显式登记
    "data_clean", "data_backup_prune",
    # ★ 7.2.2：从整库备份恢复（整库回灌，冻结版必须显式登记才能拿到写守卫）
    "data_backup_restore",
    "roster_delete", "roster_undo", "klass_book", "seat_set", "seat_clear",
    "seat_clear_all", "add_call", "close_help", "set_call_state", "take_calls",
    "rename_student", "pet_award_points", "pet_draw", "pet_draw_free", "pet_equip",
    "pet_grant", "pet_inherit", "pet_open_egg",
    "pet_set_config", "pet_train", "pet_upgrade", "teach_progress_set",
    # 5.6.0 写方法（冻结版无源码，必须显式登记，否则写守卫不会生效）
    "task_create", "task_claim", "task_report", "task_end_class",
    # ★ 5.8.7：结算写钱包 + 写播报表，都算写方法
    "task_settle", "task_settle_due", "task_settle_take",
    "shop_set", "shop_buy", "shop_use", "bond_set",
})


def _detect_writes() -> frozenset:
    import inspect
    hits = set(_WRITE_FALLBACK)
    for name, fn in TeacherDB._METHOD_MAP.items():
        try:
            src = inspect.getsource(fn)
        except Exception:  # noqa: BLE001  冻结版没有源码
            continue
        if re.search(r"(INSERT\s|UPDATE\s|DELETE\s+FROM|REPLACE\s+INTO|"
                     r"executescript\()", src):
            hits.add(name)
    return frozenset(hits)


_WRITE_METHODS = _detect_writes()


# ---------------------------------------------------------------- 进程内单例
# ★ 2026-12-10 事故的另一半：content_service 与 teacher_grade 每次请求都
#   ``TeacherDB(path)`` 新建一条写连接（还重跑一遍建表/迁移），一次课下来
#   能漏出几十条连接 —— 几十把写锁抢同一个库。现在全进程共用一条。
_SHARED: dict = {}
_SHARED_LOCK = threading.Lock()


def _default_db_path() -> str:
    from . import paths
    return str(paths.db_path())


def shared(path=None) -> "TeacherDB":
    """取进程内共享的 TeacherDB（同一个 path 只建一次）。"""
    key = str(path or _default_db_path())
    with _SHARED_LOCK:
        inst = _SHARED.get(key)
        if inst is None:
            inst = TeacherDB(key)
            _SHARED[key] = inst
        return inst


def shared_health() -> dict:
    """所有共享实例的健康快照（教师端「运行诊断」用）。"""
    with _SHARED_LOCK:
        items = list(_SHARED.items())
    return {"instances": len(items),
            "details": [inst.health() for _, inst in items]}


def close_shared() -> None:
    """关掉所有共享实例（退出/切换数据目录时用）。"""
    global _SHARED
    with _SHARED_LOCK:
        items, _SHARED = list(_SHARED.values()), {}
    for inst in items:
        try:
            inst._watching = False
            inst.close()
        except Exception:  # noqa: BLE001
            pass

