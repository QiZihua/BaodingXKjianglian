# -*- coding: utf-8 -*-
"""TeacherDB 共享基座：表结构、索引与日期工具。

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
    -- used_hint：本次作答是否看过提示卡（1=借提示完成）；与加星拦截同口径，落库供学情标注。
    client_ts INTEGER, rid TEXT, used_hint INTEGER DEFAULT 0);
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
-- ★ 6.3.1：主键扩为 (label, subject)——subject='' 是通用映射，带科目优先命中
--   （「字号」在 Excel 归单元格格式、在 PPT/Word 归字体类）；老库就地迁移见 db.py。
CREATE TABLE IF NOT EXISTS kpoint_map(
    label TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    module TEXT NOT NULL,
    standard TEXT,
    enabled INTEGER DEFAULT 1,
    PRIMARY KEY(label, subject));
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
    rid           TEXT,
    used_hint     INTEGER DEFAULT 0,
    -- ★ 7.2.1：题面标题随明细落到长期表。以前只存在 reports.qtitle，
    --   归档清空 reports 后，学情/错题里的题名就全空了（本轮实测复现）。
    qtitle        TEXT DEFAULT ''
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
--
-- ★ 5.4.0 现状：集中判分已下线（判分回到学生机本机），这张表**没有写入方**了。
--   保留原因：① 旧版本升级上来的库里已有历史数据，删表会让老师查不到旧判分明细；
--             ② test_db_facade 仍覆盖 attempt_* 接口，保持 DB 层稳定。
--   新装机器这张表恒为空，属正常。DELETE 到这里的历史数据可用数据维护页清理。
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
-- ★ 5.3.1 宠物系统：星就是积分（同一余额），服务端权威。
CREATE TABLE IF NOT EXISTS pet_wallet(
    klass TEXT NOT NULL, student TEXT NOT NULL,
    points INTEGER NOT NULL DEFAULT 0,
    shards INTEGER NOT NULL DEFAULT 0,
    eggs INTEGER NOT NULL DEFAULT 0,
    draw_count INTEGER NOT NULL DEFAULT 0,
    pity_count INTEGER NOT NULL DEFAULT 0,
    equipped_pet_id TEXT,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(klass, student));
CREATE TABLE IF NOT EXISTS pet_owned(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    klass TEXT NOT NULL, student TEXT NOT NULL,
    pet_id TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    attr_int INTEGER NOT NULL DEFAULT 1,
    attr_sta INTEGER NOT NULL DEFAULT 1,
    attr_agi INTEGER NOT NULL DEFAULT 1,
    source TEXT DEFAULT 'draw',
    obtained_at INTEGER NOT NULL,
    UNIQUE(klass, student, pet_id));
CREATE INDEX IF NOT EXISTS idx_pet_owned_who ON pet_owned(klass, student);
CREATE TABLE IF NOT EXISTS pet_ledger(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    klass TEXT NOT NULL, student TEXT NOT NULL,
    kind TEXT NOT NULL,
    delta_points INTEGER NOT NULL DEFAULT 0,
    delta_shards INTEGER NOT NULL DEFAULT 0,
    delta_eggs INTEGER NOT NULL DEFAULT 0,
    ref_id TEXT,
    detail TEXT,
    operator TEXT DEFAULT 'system',
    created_at INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pet_ledger_ref
    ON pet_ledger(kind, ref_id) WHERE ref_id IS NOT NULL AND ref_id <> '';
CREATE INDEX IF NOT EXISTS idx_pet_ledger_who ON pet_ledger(klass, student, created_at);
CREATE TABLE IF NOT EXISTS pet_celebrate(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    klass TEXT NOT NULL, student TEXT NOT NULL,
    seat_no INTEGER, pet_id TEXT, pet_name TEXT, rarity TEXT,
    event TEXT, text TEXT, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_pet_celebrate_klass_ts ON pet_celebrate(klass, created_at);
CREATE TABLE IF NOT EXISTS pet_config(
    key TEXT PRIMARY KEY, value TEXT NOT NULL,
    updated_at INTEGER NOT NULL, operator TEXT DEFAULT 'system');
-- 5.8.4 规则变更留痕：谁、何时、改了哪个字段、旧值→新值。只做回溯，
-- 不参与任何判定；清掉它不影响宠物规则本身。
CREATE TABLE IF NOT EXISTS pet_config_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL, old_value TEXT, new_value TEXT,
    operator TEXT DEFAULT 'teacher', created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_pet_config_log_ts ON pet_config_log(created_at DESC);
-- 5.3.5 数据源维护：删除先进隔离区，可恢复；审计独立留痕。
CREATE TABLE IF NOT EXISTS data_quarantine(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    source_table TEXT NOT NULL,
    ref_id TEXT,
    payload TEXT NOT NULL,
    klass TEXT DEFAULT '', student TEXT DEFAULT '',
    reason TEXT DEFAULT '', operator TEXT DEFAULT 'teacher',
    deleted_at INTEGER NOT NULL,
    restored_at INTEGER DEFAULT 0,
    purged_at INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_quarantine_batch ON data_quarantine(batch_id);
CREATE INDEX IF NOT EXISTS idx_quarantine_status ON data_quarantine(restored_at, purged_at);
CREATE TABLE IF NOT EXISTS data_maintenance_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL, detail TEXT NOT NULL,
    operator TEXT DEFAULT 'teacher', created_at INTEGER NOT NULL);
-- ★ 5.6.0 课堂任务：task_id 全局唯一（uuid），round_key 每堂课由下课接口清零。
-- ★ 5.7.0：assign_ts = 绑定的下发批次时刻（0 = 独立任务，兼容 5.6.x 老数据）。
--   绑定后判定只统计"该批下发的题 + 下发之后交的卷"，不再算整堂课所有作答。
CREATE TABLE IF NOT EXISTS class_task(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    klass TEXT NOT NULL, task_id TEXT NOT NULL UNIQUE,
    template TEXT NOT NULL, name TEXT NOT NULL, target INTEGER NOT NULL,
    reward_points INTEGER DEFAULT 0, reward_shards INTEGER DEFAULT 0,
    reward_eggs INTEGER DEFAULT 0,
    audience TEXT DEFAULT 'all', round_key INTEGER DEFAULT 0,
    assign_ts REAL DEFAULT 0,
    status TEXT DEFAULT 'active',
    created_at INTEGER NOT NULL, ended_at INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS class_task_progress(
    task_id TEXT NOT NULL, klass TEXT NOT NULL, student TEXT NOT NULL,
    progress INTEGER DEFAULT 0, claimed INTEGER DEFAULT 0,
    achieved_at INTEGER DEFAULT 0,
    PRIMARY KEY(task_id, klass, student));
-- ★ 5.8.7 任务结算播报：结算自动到账后，学生端下次轮询取走一次就置 seen=1。
--   单独一张表而不是复用 progress，是因为"到账"与"播报"是两件事：
--   学生离线时结算照样发生，等它回来再把弹窗补上（只播一次）。
CREATE TABLE IF NOT EXISTS task_settle_notice(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL, klass TEXT NOT NULL, student TEXT NOT NULL,
    stars INTEGER DEFAULT 0, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
    all_done INTEGER DEFAULT 0, reason TEXT DEFAULT '',
    seen INTEGER DEFAULT 0, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_task_notice_who
    ON task_settle_notice(klass, student, seen);
-- ★ 5.6.0 碎片商店与羁绊：限购流水 + 教师配置。
CREATE TABLE IF NOT EXISTS shop_item(
    id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, kind TEXT NOT NULL,
    price_shards INTEGER NOT NULL, limit_per TEXT DEFAULT '',
    stock INTEGER DEFAULT -1, enabled INTEGER DEFAULT 1,
    payload TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS bond_rule(
    id INTEGER PRIMARY KEY AUTOINCREMENT, bond_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, requirement TEXT NOT NULL, effect TEXT NOT NULL,
    enabled INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS shop_purchase(
    id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL,
    klass TEXT, student TEXT, created_at INTEGER NOT NULL,
    -- ★ 5.8.1：0=已兑换未使用（在"我的兑换"里）；1=已使用/历史已到账。
    --   老库补列默认 1，避免历史购买记录被当成待领再次发货。
    used INTEGER DEFAULT 1,
    -- ★ 5.8.4：兑换时实付碎片。商品下架/已拥有宠物要退碎片时，
    --   没有这一列就只能按"当前标价"猜，改了价或删了 SKU 就退错。
    paid INTEGER DEFAULT 0);
-- ★ 5.6.0 修复：这里**不能**加 UNIQUE(sku,klass,student,created_at) ——
--   created_at 是秒级时间戳，同一秒内买两次同一商品就会撞唯一约束报
--   IntegrityError（实测第 2 次购买直接 SERVER 错误）。限购靠 shop_buy 里
--   按 day/week 窗口 COUNT 判断，不需要唯一键防重；幂等由协议层保证。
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
-- 5.6.0：任务/商店/羁绊的高频查询路径。
CREATE INDEX IF NOT EXISTS idx_task_klass_status ON class_task(klass, status);
CREATE INDEX IF NOT EXISTS idx_task_progress_who ON class_task_progress(klass, student);
CREATE INDEX IF NOT EXISTS idx_shop_purchase_lookup
    ON shop_purchase(sku, klass, student, created_at);
"""


# ★ 7.2.1 成绩口径的**单一真源**。
#   背景（2026-12-23 真机事故复盘）：库里有两条成绩流 ——
#     · reports        本堂课活动表，下课归档时被 DELETE 清空；
#     · lesson_reports 归档后的跨课明细，只增不删。
#   读查询原本散在十几处，有的查一张、有的并两张。归档一跑，
#   只查 reports 的那批立刻变空（实测：日期筛选、学生页、题名全空），
#   而修的人每次只看到"当时那一页"，于是同一个 bug 修了三次还没修完。
#
#   治法：把「两张表的并集」固化成视图，**所有读查询一律 FROM v_reports**；
#   写/归档/删除仍然只碰 reports（视图不可写）。
#   这样口径只存在这一处，以后加字段、改过滤只改这里。
#
#   列必须与 reports 一一对齐（archive 里有 SELECT * FROM reports 的写侧代码，
#   但它们碰的是真表，不受影响）。lesson_reports 缺的列按语义补：
#     host/ip/qtitle → ''，demo → 0（归档数据一定是真实成绩，不是演示）。
VIEWS = """
CREATE VIEW v_reports AS
  SELECT 'r'||id                AS vkey,
         id, klass, student,
         COALESCE(host,'')        AS host,
         qid, subject,
         score, total,
         COALESCE(seconds,0)      AS seconds,
         failed_ops, ts,
         COALESCE(ip,'')          AS ip,
         COALESCE(qtitle,'')      AS qtitle,
         failed_items, client_ts, rid, used_hint,
         COALESCE(demo,0)         AS demo
    FROM reports
  UNION ALL
  SELECT 'l'||id                AS vkey,
         id, klass, student,
         ''                       AS host,
         qid, subject,
         score, total,
         COALESCE(seconds,0)      AS seconds,
         failed_ops, ts,
         ''                       AS ip,
         COALESCE(qtitle,'')      AS qtitle,
         failed_items, client_ts, rid, used_hint,
         0                        AS demo
    FROM lesson_reports;
"""


_STU_SQL = _STU_SQL = """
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
    -- ★ 7.2.1：{src} 可能是 v_reports（两表并集），两边的 id 会撞号，
    --   必须用视图里的唯一键 vkey 定位，否则 JOIN 会一对多、行数膨胀。
    SELECT a.nk AS nk, a.ns AS ns, r.qid, r.score, r.total,
           COALESCE(r.seconds,0) AS sec
      FROM act a JOIN {src} r
        ON r.vkey = (SELECT r2.vkey FROM {src} r2
                      WHERE r2.student = a.ns
                        AND COALESCE(r2.klass,'') = a.nk {cond2}
                      ORDER BY r2.ts DESC, r2.id DESC, r2.vkey DESC LIMIT 1))
SELECT a.nk, a.ns, COALESCE(sp.host,''), COALESCE(sp.ip,''), a.last_seen,
       COALESCE(g.n,0), COALESCE(g.s,0), COALESCE(g.t,0), COALESCE(g.sec,0),
       lq.qid, COALESCE(lq.score,0), COALESCE(lq.total,0), COALESCE(lq.sec,0)
  FROM act a
  LEFT JOIN spot  sp ON sp.nk=a.nk AND sp.ns=a.ns
  LEFT JOIN agg   g  ON g.nk=a.nk  AND g.ns=a.ns
  LEFT JOIN lastq lq ON lq.nk=a.nk AND lq.ns=a.ns
"""
