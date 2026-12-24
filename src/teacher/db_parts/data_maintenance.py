# -*- coding: utf-8 -*-
"""教师端清理与备份域（5.3.5）。

硬原则：
  · 体检只读；删除先备份、再进隔离区，可恢复。
  · 只允许白名单表与白名单风险规则，前端不能传任意 SQL。
  · 服务端强制保护：进行中的课堂 / 近 7 天作答 / 有内容的归档 / 系统设置不可删。

★ 6.1（2026-12-18）整域升级：从「只列风险」变成「能动手清」。
  新增四类可清理对象 —— 归档快照 / 课堂记录 / 名单外的人 / 空班级，
  以及备份目录的盘查与裁剪。仍走同一条链：
      备份 → 每行写一条 data_quarantine（payload 存整行）→ 删除。
  恢复靠 data_restore 的 INSERT OR REPLACE，所以只要目标表有主键就一定能回来。
"""
import json
import shutil
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path

from src.teacher import paths as tpaths

__all__ = (
    "data_inventory", "data_scan", "data_rows", "data_backup",
    "data_quarantine", "data_quarantine_list", "data_restore",
    "data_purge", "data_log",
    # 6.1 新增
    "data_overview", "data_classroom", "data_orphans",
    "data_backups", "data_backup_prune", "data_clean",
    # ★ 7.2.2 数据防呆：启动自检 + 从整库备份恢复
    "data_health", "data_backup_restore",
)

# 风险规则：where 必须是常量，不接受前端传入
RULES = {
    "lesson_zero": {
        "table": "lessons", "where": "ended_at=started_at AND ended_at<>0",
        "label": "零时长课堂", "severity": "warn", "actionable": True,
    },
    "lesson_no_klass": {
        "table": "lessons", "where": "trim(coalesce(klass,''))=''",
        "label": "缺班级课堂", "severity": "warn", "actionable": True,
    },
    "archive_empty": {
        "table": "archives", "where": "coalesce(reports,0)=0 AND coalesce(seen,0)=0 AND coalesce(calls,0)=0",
        "label": "空归档", "severity": "warn", "actionable": True,
    },
    "report_demo": {
        "table": "reports", "where": "coalesce(demo,0)=1",
        "label": "演示数据", "severity": "danger", "actionable": True,
    },
    "report_empty_identity": {
        "table": "reports", "where": "trim(coalesce(klass,''))='' OR trim(coalesce(student,''))=''",
        "label": "缺班级/姓名作答", "severity": "danger", "actionable": True,
    },
    "roster_empty_seat": {
        "table": "roster", "where": "trim(coalesce(seat,''))=''",
        "label": "空座位名单", "severity": "info", "actionable": False,
    },
}

PROTECTED_TABLES = {"flags", "kpoint_map", "identity_map", "seen", "assign",
                    "assign_points", "teach_progress", "pet_config",
                    # ★ 5.6.0：课堂任务 / 商店 / 羁绊是运行态配置与发放凭据，
                    #   清理与备份里要可见且不可误删（data_inventory 会列出全部表）。
                    "class_task", "class_task_progress", "shop_item",
                    "bond_rule", "shop_purchase"}


def _changed(_db, action: str, **detail) -> None:
    """数据变更后让教师端其他页面立即重拉，并清掉清单缓存。"""
    try:
        _db._cache_drop()
    except Exception:
        pass
    try:
        from core import events
        events.emit({"type": "teacher_changed", "kind": "data_maintenance",
                     "action": action, **detail})
    except Exception:
        pass


def _cols(_db, table):
    return [r[1] for r in _db.q.execute('PRAGMA table_info("%s")' % table).fetchall()]


def _real_tables(_db) -> set:
    try:
        return {r[0] for r in _db.q.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    except Exception:
        return set()


def _as_dicts(cur):
    names = [d[0] for d in (cur.description or [])]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _log(_db, action, detail, operator):
    _db.con.execute(
        "INSERT INTO data_maintenance_log(action,detail,operator,created_at)"
        " VALUES(?,?,?,?)",
        (action, json.dumps(detail or {}, ensure_ascii=False), operator or "teacher",
         int(time.time())))


def data_inventory(_db) -> dict:
    """数据库路径、大小、表清单与行数（只读）。"""
    tables = [r[0] for r in _db.q.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
    rows = []
    for name in tables:
        try:
            count = _db.q.execute('SELECT COUNT(*) FROM "%s"' % name).fetchone()[0]
        except Exception:
            count = -1
        rows.append({"table": name, "rows": count})
    p = Path(_db.path)
    return {
        "path": str(p), "size": p.stat().st_size if p.exists() else 0,
        "tables": rows, "totalRows": max(0, sum(r["rows"] for r in rows)),
    }


def data_scan(_db) -> dict:
    """按白名单规则体检，只返回统计，不改数据。"""
    findings = []
    for key, rule in RULES.items():
        table, where = rule["table"], rule["where"]
        try:
            count = _db.q.execute(
                'SELECT COUNT(*) FROM "%s" WHERE %s' % (table, where)).fetchone()[0]
        except Exception:
            count = 0
        findings.append({
            "type": key, "table": table, "label": rule["label"],
            "severity": rule["severity"], "actionable": rule["actionable"],
            "count": count,
        })
    return {"findings": findings, "checkedAt": int(time.time())}


def data_rows(_db, kind: str, limit=50, offset=0) -> dict:
    """分页预览某类风险记录；kind 必须是白名单键。"""
    rule = RULES.get(str(kind or ""))
    if not rule:
        return {"items": [], "error": "BAD_KIND"}
    limit = max(1, min(200, int(limit or 50)))
    offset = max(0, int(offset or 0))
    cols = _cols(_db, rule["table"])
    cur = _db.q.execute(
        'SELECT * FROM "%s" WHERE %s ORDER BY id DESC LIMIT ? OFFSET ?'
        % (rule["table"], rule["where"]), (limit, offset))
    # ★ 5.5.0：把「这一行能不能删」连同原因一起回给前端。
    #   以前前端只能拿到行数据，勾了受保护的行点清理 → 后端静默拒绝（moved=0,
    #   refused=[{reason:"近 7 天数据不可删除"}]），列表没变，老师看到的就是
    #   "删了还在"。现在前端能提前标出受保护行、并解释为什么。
    items = []
    for r in cur.fetchall():
        row = dict(zip(cols, r))
        row["_protected"] = _protect(_db, rule["table"], row)
        items.append(row)
    return {"items": items, "columns": cols, "table": rule["table"]}


def data_backup(_db) -> dict:
    """用 SQLite 在线备份生成带时间戳的副本，不锁死读写。

    ★ 7.2.2 数据防呆：备份除了写在库旁边的 data_maintenance/backups，
      再往 文档\\信考讲练备份 拷一份（第二份备份，防"数据目录被换/被清"连锅端）。
    """
    now = int(time.time())
    folder = _backup_dir(_db)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("teacher-backup-%d.db" % now)
    dst = sqlite3.connect(str(target))
    try:
        _db.con.backup(dst)
    finally:
        dst.close()
    mirror = _mirror_backup(target, _db)
    _log(_db, "backup", {"path": str(target), "mirror": mirror}, "teacher")
    _db.con.commit()
    return {"ok": True, "path": str(target), "size": target.stat().st_size,
            "mirror": mirror, "createdAt": now}


def _protect(_db, table, row):
    """返回不可删除原因，空串表示允许。"""
    if table in PROTECTED_TABLES:
        return "系统设置不可删除"
    now = int(time.time())
    recent_cols = [c for c in ("ts", "created_at", "updated_at") if c in row]
    if table in ("reports", "lesson_reports", "lessons", "archives"):
        for c in recent_cols:
            try:
                if int(row.get(c) or 0) >= now - 7 * 86400:
                    return "近 7 天数据不可删除"
            except Exception:
                pass
    if table == "lessons" and int(row.get("ended_at") or 0) == 0:
        return "正在进行的课堂不可删除"
    if table == "archives" and any(int(row.get(c) or 0) > 0
                                   for c in ("reports", "seen", "calls")):
        return "含作答记录的归档不可删除"
    return ""


def data_quarantine(_db, items, reason="", operator="teacher") -> dict:
    """把选中的风险记录移入隔离区；先自动备份。"""
    items = items if isinstance(items, list) else []
    if not items:
        return {"ok": False, "error": "EMPTY"}
    backup = data_backup(_db)
    batch = "q%s" % uuid.uuid4().hex
    moved, refused = [], []
    now = int(time.time())
    with _db._lock:
        for item in items:
            kind = str(item.get("type") or "")
            rule = RULES.get(kind)
            ref = item.get("refId") or item.get("id")
            if not rule or not rule["actionable"] or ref is None:
                refused.append({"refId": ref, "reason": "不允许的清理项"})
                continue
            table = rule["table"]
            cols = _cols(_db, table)
            if "id" not in cols:
                refused.append({"refId": ref, "reason": "表不支持按 id 清理"})
                continue
            cur = _db.q.execute(
                'SELECT * FROM "%s" WHERE id=? AND (%s)' % (table, rule["where"]),
                (ref,))
            got = cur.fetchone()
            row = dict(zip(cols, got)) if got else None
            if not row:
                refused.append({"refId": ref, "reason": "记录不存在或已不匹配风险"})
                continue
            why = _protect(_db, table, row)
            if why:
                refused.append({"refId": ref, "reason": why})
                continue
            _db.con.execute(
                "INSERT INTO data_quarantine(batch_id,source_table,ref_id,payload,"
                "klass,student,reason,operator,deleted_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (batch, table, str(ref),
                 json.dumps(row, ensure_ascii=False, default=str),
                 str(row.get("klass") or ""), str(row.get("student") or ""),
                 str(reason or ""), operator or "teacher", now))
            _db.con.execute('DELETE FROM "%s" WHERE id=?' % table, (ref,))
            moved.append({"table": table, "refId": int(ref)})
        _log(_db, "quarantine",
             {"batch": batch, "moved": len(moved), "refused": refused,
              "backup": backup["path"], "reason": reason}, operator)
        _db.con.commit()
        _changed(_db, "quarantine", batch=batch, moved=len(moved), refused=len(refused))
    return {"ok": True, "batch": batch, "moved": moved,
            "refused": refused, "backup": backup}


def data_quarantine_list(_db, status="active", limit=100) -> dict:
    status = str(status or "active")
    limit = max(1, min(300, int(limit or 100)))
    where = "restored_at=0 AND purged_at=0"
    if status == "restored":
        where = "restored_at<>0"
    elif status == "purged":
        where = "purged_at<>0"
    rows = _db.q.execute(
        "SELECT id,batch_id,source_table,ref_id,klass,student,reason,operator,"
        "deleted_at,restored_at,purged_at FROM data_quarantine WHERE %s"
        " ORDER BY id DESC LIMIT ?" % where, (limit,)).fetchall()
    keys = ("id", "batchId", "table", "refId", "klass", "student", "reason",
            "operator", "deletedAt", "restoredAt", "purgedAt")
    return {"items": [dict(zip(keys, r)) for r in rows]}


def data_restore(_db, ids, operator="teacher") -> dict:
    ids = [int(x) for x in (ids or []) if str(x).isdigit()]
    if not ids:
        return {"ok": False, "error": "EMPTY"}
    restored, failed = [], []
    with _db._lock:
        for qid in ids:
            row = _db.q.execute(
                "SELECT source_table,payload FROM data_quarantine"
                " WHERE id=? AND restored_at=0 AND purged_at=0", (qid,)).fetchone()
            if not row:
                continue
            table = str(row[0])
            # ★ 6.1：这里原来看 PROTECTED_TABLES，结果空班清理会连带删掉
            #   class_task / teach_progress，而它们恰在保护表里 —— 删得掉、
            #   恢复不了。隔离区里躺着的行一定是本系统自己删的，只要表还在
            #   就该能回来。保护表的护栏留在「删除」这一侧（_protect）。
            if table not in _real_tables(_db):
                failed.append({"id": qid, "reason": "目标表不存在"})
                continue
            try:
                data = json.loads(row[1])
                cols = list(data.keys())
                _db.con.execute(
                    'INSERT OR REPLACE INTO "%s" (%s) VALUES(%s)'
                    % (table, ",".join('"%s"' % c for c in cols),
                       ",".join("?" for _ in cols)),
                    [data[c] for c in cols])
                _db.con.execute(
                    "UPDATE data_quarantine SET restored_at=? WHERE id=?",
                    (int(time.time()), qid))
                restored.append(qid)
            except Exception as e:
                failed.append({"id": qid, "reason": str(e)})
        _log(_db, "restore", {"restored": restored, "failed": failed}, operator)
        _db.con.commit()
        _changed(_db, "restore", restored=len(restored), failed=len(failed))
    return {"ok": True, "restored": restored, "failed": failed}


def data_purge(_db, ids, confirm="", operator="teacher") -> dict:
    if str(confirm or "") != "PURGE":
        return {"ok": False, "error": "NEED_CONFIRM"}
    ids = [int(x) for x in (ids or []) if str(x).isdigit()]
    if not ids:
        return {"ok": False, "error": "EMPTY"}
    placeholders = ",".join("?" for _ in ids)
    with _db._lock:
        _db.con.execute(
            "DELETE FROM data_quarantine WHERE id IN (%s) AND purged_at=0"
            % placeholders, ids)
        update_sql = (
            "UPDATE data_quarantine SET purged_at=? WHERE id IN (%s)"
            " AND restored_at<>0" % placeholders)
        _db.con.execute(update_sql, [int(time.time())] + ids)
        _log(_db, "purge", {"ids": ids}, operator)
        _db.con.commit()
        _changed(_db, "purge", purged=len(ids))
    return {"ok": True, "purged": ids}


def data_log(_db, limit=100) -> dict:
    limit = max(1, min(300, int(limit or 100)))
    rows = _db.q.execute(
        "SELECT id,action,detail,operator,created_at FROM data_maintenance_log"
        " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    keys = ("id", "action", "detail", "operator", "createdAt")
    items = []
    for r in rows:
        item = dict(zip(keys, r))
        try:
            item["detail"] = json.loads(item["detail"])
        except Exception:
            pass
        items.append(item)
    return {"items": items}


# ================================================================ 6.1 整域升级
# 从「只能看的风险清单」升级为「能动手清」。四类对象：
#   archive        归档快照（连带 source_archive_id 指向它的课堂）
#   lesson         课堂记录（连带它的 lesson_reports）
#   orphan_person  名单外的人（宠物账本/钱包、作答、课堂作答全带走）
#   orphan_class   空班级（名单 0 人，但别处还留着它的任务、进度、课堂）
# 一律：备份 → 每行一条隔离记录 → 删除。恢复仍走 data_restore。

CLEAN_KINDS = ("archive", "lesson", "orphan_person", "orphan_class")
# 默认留 20 份：一份约 330 KB，20 份才 6.6 MB，却能把「上周清错了、这周才发现」
# 这类真实情形罩住。10 份偏紧，省下的 3 MB 不值这个风险。
BACKUP_KEEP_DEFAULT = 20
# ★ 7.2.2 数据防呆：自动备份（每日启动）留最近 14 份 + 最近 8 个自然周每周保底 1 份。
#   7.2.1 只留 7 份 —— 12-24 08:02 一次启动就把 11 份旧备份删了，12-22 那份差点没保住。
#   教师机课多时一天一份，7 份只有一周；14 份 + 周保底才罩得住"放假两周回来"。
AUTO_KEEP_DAILY = 14
AUTO_KEEP_WEEKLY = 8
# ★ 7.2.2 第二份备份（文档\信考讲练备份）留最近 16 份
MIRROR_KEEP = 16
# ★ 7.2.2 判定一份备份"有内容"的最小行数（名单+长期明细+活动成绩）：低于它视为空壳/新库
BACKUP_MIN_ROWS = 20


def _backup_dir(db=None) -> Path:
    """备份目录跟着成绩库走：库在哪，备份就在它旁边的 data_maintenance/backups。

    ★ 以前固定取 tpaths.user_dir()，与库的实际位置脱钩 —— 测试拿临时库跑清理时，
      备份照样写进真实的 %LOCALAPPDATA%\\XKTeacher，实测跑一轮门禁多出 4 份。
      生产中库就在 user_dir 下，所以这条改动对老师机器是等价的。
    """
    base = None
    p = getattr(db, "path", None) if db is not None else None
    if p:
        try:
            base = Path(str(p)).resolve().parent
        except Exception:
            base = None
    return (base or tpaths.user_dir()) / "data_maintenance" / "backups"


def _docs_backup_dir() -> Path:
    """★ 7.2.2 第二份备份目录：Windows「文档」下的 信考讲练备份。"""
    home = Path.home()
    for name in ("Documents", "文档"):
        d = home / name
        if d.is_dir():
            return d / "信考讲练备份"
    return home / "Documents" / "信考讲练备份"


def _mirror_list() -> list:
    folder = _docs_backup_dir()
    items = []
    if not folder.is_dir():
        return items
    for p in folder.glob("teacher-backup-*.db"):
        try:
            st = p.stat()
        except OSError:
            continue
        try:
            ts = int(p.stem.rsplit("-", 1)[-1])
        except Exception:  # noqa: BLE001
            ts = int(st.st_mtime)
        items.append({"name": p.name, "size": st.st_size, "ts": ts})
    items.sort(key=lambda x: (x["ts"], x["name"]), reverse=True)
    return items


def _mirror_backup(target: Path, db=None) -> str:
    """★ 7.2.2 数据防呆：把刚生成的整库备份再拷一份到 文档\\信考讲练备份。

    只在"正在使用的是老师真实数据目录（%LOCALAPPDATA%\\XKTeacher）"时才拷 ——
    测试/临时库不往老师的文档里写东西。失败不影响备份本身，返回空串。
    """
    try:
        p = getattr(db, "path", None) if db is not None else None
        if p:
            base = Path(str(p)).resolve().parent
            try:
                real = Path(str(tpaths.user_dir())).resolve()
            except Exception:  # noqa: BLE001
                real = None
            if real is not None and base != real:
                return ""
        folder = _docs_backup_dir()
        folder.mkdir(parents=True, exist_ok=True)
        dst = folder / target.name
        shutil.copyfile(target, dst)
        for it in _mirror_list()[MIRROR_KEEP:]:
            try:
                (folder / it["name"]).unlink()
            except OSError:
                pass
        return str(dst)
    except Exception:  # noqa: BLE001
        return ""


def _backup_list(db=None) -> list:
    folder = _backup_dir(db)
    items = []
    if not folder.is_dir():
        return items
    for p in folder.glob("teacher-backup-*.db"):
        try:
            st = p.stat()
        except OSError:
            continue
        try:
            ts = int(p.stem.rsplit("-", 1)[-1])
        except Exception:
            ts = int(st.st_mtime)
        items.append({"name": p.name, "size": st.st_size, "ts": ts})
    items.sort(key=lambda x: (x["ts"], x["name"]), reverse=True)
    return items


# 探针结果缓存：键 = (路径, 字节数, mtime_ns)。一份 50MB 备份 quick_check 约几百毫秒，
# 首页自检/备份列表每次都实测会让界面发卡，缓存后只有新备份才重算。
_PROBE_CACHE: dict = {}
_PROBE_CACHE_MAX = 32


def _probe_backup(path) -> dict:
    """★ 7.2.2 只读探针：这份备份能不能打开、里面有多少"长期数据"。

    rows = roster + lesson_reports + reports 的行数和 —— 拿它判断
    "备份是不是空的 / 被换成了新库"（12-23 事故的两个前兆）。
    """
    p = Path(path)
    try:
        st = p.stat()
    except OSError as e:
        return {"ok": False, "reason": "读不到文件：%s" % e, "rows": 0, "roster": 0,
                "lessonReports": 0, "reports": 0, "bytes": 0, "tables": 0}
    key = (str(p), st.st_size, st.st_mtime_ns)
    hit = _PROBE_CACHE.get(key)
    if hit is not None:
        return dict(hit)
    out = {"ok": False, "reason": "", "rows": 0, "roster": 0,
           "lessonReports": 0, "reports": 0, "bytes": st.st_size, "tables": 0}
    try:
        con = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True, timeout=3.0)
        try:
            qc = con.execute("PRAGMA quick_check(1)").fetchone()
            if not qc or str(qc[0]).lower() != "ok":
                out["reason"] = "quick_check 未通过：%s" % (qc[0] if qc else "?")
                return out
            names = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            out["tables"] = len(names)
            for t, k in (("roster", "roster"), ("lesson_reports", "lessonReports"),
                         ("reports", "reports")):
                if t in names:
                    out[k] = int(con.execute(
                        'SELECT COUNT(*) FROM "%s"' % t).fetchone()[0] or 0)
            out["rows"] = out["roster"] + out["lessonReports"] + out["reports"]
            out["ok"] = True
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001
        out["reason"] = str(e)
    if len(_PROBE_CACHE) >= _PROBE_CACHE_MAX:
        _PROBE_CACHE.clear()
    _PROBE_CACHE[key] = dict(out)
    return out


def data_backups(_db=None) -> dict:
    """备份目录盘查。这个目录以前界面上完全看不见 —— 实测能长到库的 100 倍。"""
    items = _backup_list(_db)
    mirror = _mirror_list()
    return {"dir": str(_backup_dir(_db)), "count": len(items),
            "size": sum(i["size"] for i in items),
            "items": items[:200], "keepDefault": BACKUP_KEEP_DEFAULT,
            "autoKeepDaily": AUTO_KEEP_DAILY, "autoKeepWeekly": AUTO_KEEP_WEEKLY,
            "mirrorDir": str(_docs_backup_dir()), "mirrorCount": len(mirror),
            "mirrorSize": sum(i["size"] for i in mirror)}


def _week_key(ts) -> tuple:
    """自然周编号 (ISO 年, ISO 周) —— 周备份保底用。"""
    try:
        iso = datetime.fromtimestamp(int(ts)).isocalendar()
        return (int(iso[0]), int(iso[1]))
    except Exception:  # noqa: BLE001
        return (0, 0)


def _prune_plan(items: list, keep: int, weekly: int) -> set:
    """返回要保留的备份文件名集合：最近 keep 份 + 最近 weekly 个自然周各一份。"""
    keep_set = {it["name"] for it in items[:keep]}
    if weekly > 0:
        weeks = []
        for it in items:
            wk = _week_key(it["ts"])
            if wk in weeks:
                continue
            weeks.append(wk)
            keep_set.add(it["name"])
            if len(weeks) >= weekly:
                break
    return keep_set


def data_backup_prune(_db, keep=20, operator="teacher", weekly=0) -> dict:
    """轮转旧备份：留最近 keep 份；weekly>0 时最近 weekly 个自然周各再保底一份。

    ★ 7.2.2 数据防呆 —— 删之前先验最新一份：
      · 最新一份打不开 / quick_check 不过 → 拒绝删任何东西；
      · 最新一份的内容量比更早的备份少一半以上 → 判定"最新这份是空的/新库"，
        同样拒绝删旧备份（旧备份正是救命的那一份）。
    12-24 08:02 就是 7.2.1 的自动轮转把 11 份旧备份删掉的（12-22 那份差点没了）。
    """
    keep = max(1, min(500, int(keep or BACKUP_KEEP_DEFAULT)))
    weekly = max(0, min(60, int(weekly or 0)))
    items = _backup_list(_db)
    if len(items) <= keep:
        return {"ok": True, "deleted": 0, "freed": 0, "kept": len(items),
                "keep": keep, "weekly": weekly, "weeklyKept": 0,
                "refused": False, "reason": ""}
    folder = _backup_dir(_db)
    newest = items[0]
    pr = _probe_backup(folder / newest["name"])
    if not pr["ok"]:
        return {"ok": True, "deleted": 0, "freed": 0, "kept": len(items),
                "keep": keep, "weekly": weekly, "weeklyKept": 0, "refused": True,
                "reason": "最新一份备份（%s）打不开：%s —— 为安全不删任何旧备份"
                          % (newest["name"], pr["reason"] or "未知原因")}
    older_rows = 0
    for it in items[1:4]:
        r = _probe_backup(folder / it["name"])
        if r["ok"]:
            older_rows = max(older_rows, r["rows"])
    if older_rows >= BACKUP_MIN_ROWS and pr["rows"] * 2 < older_rows:
        return {"ok": True, "deleted": 0, "freed": 0, "kept": len(items),
                "keep": keep, "weekly": weekly, "weeklyKept": 0, "refused": True,
                "reason": "最新一份备份只有 %d 条记录，而更早的备份有 %d 条 —— "
                          "最新这份疑似空的/新库，为安全不删旧备份"
                          % (pr["rows"], older_rows)}
    keep_set = _prune_plan(items, keep, weekly)
    deleted = freed = 0
    for it in items:
        if it["name"] in keep_set:
            continue
        try:
            (folder / it["name"]).unlink()
            deleted += 1
            freed += it["size"]
        except OSError:
            pass
    with _db._lock:
        _log(_db, "backup_prune",
             {"keep": keep, "weekly": weekly, "deleted": deleted, "freed": freed}, operator)
        _db.con.commit()
        _changed(_db, "backup_prune", deleted=deleted, freed=freed)
    return {"ok": True, "deleted": deleted, "freed": freed,
            "kept": len(items) - deleted, "keep": keep, "weekly": weekly,
            "weeklyKept": max(0, len(keep_set) - min(keep, len(items))),
            "refused": False, "reason": ""}


def _current_counts(_db) -> dict:
    """当前库的"长期数据量"：名单 + 长期明细 + 活动成绩。"""
    cur = {"roster": 0, "lessonReports": 0, "reports": 0}
    for t, k in (("roster", "roster"), ("lesson_reports", "lessonReports"),
                 ("reports", "reports")):
        try:
            cur[k] = int(_db.q.execute(
                'SELECT COUNT(*) FROM "%s"' % t).fetchone()[0] or 0)
        except Exception:  # noqa: BLE001
            pass
    cur["rows"] = cur["roster"] + cur["lessonReports"] + cur["reports"]
    return cur


def data_health(_db) -> dict:
    """★ 7.2.2 数据防呆·启动自检（只读，不改任何数据）。

    拿当前库的"长期数据量"（名单 + 长期明细 + 活动成绩）与最近几份备份比：
    当前库比某份**能打开、内容齐全**的备份少了一半以上 → warn=True，
    并给出那份备份（前端据此在首页亮红条 +「从这份备份恢复」）。
    12-23 库被换新后 roster / lesson_reports 全是 0，而 12-22 的备份有 4.9 万条 ——
    有这条自检，当天开机第一屏就会红，不用等到老师发现学情空了。
    """
    cur = _current_counts(_db)
    try:
        cur["size"] = (Path(str(_db.path)).stat().st_size
                       if getattr(_db, "path", None) else 0)
    except OSError:
        cur["size"] = 0
    folder = _backup_dir(_db)
    cands = []
    for it in _backup_list(_db)[:5]:
        pr = _probe_backup(folder / it["name"])
        cands.append({"name": it["name"], "ts": it["ts"], "size": it["size"],
                      "rows": pr["rows"], "roster": pr["roster"],
                      "lessonReports": pr["lessonReports"],
                      "ok": pr["ok"], "reason": pr["reason"]})
    pick = None
    for c in cands:   # 从新到旧，取第一份"内容至少是当前库两倍"的可用备份
        if c["ok"] and c["rows"] >= BACKUP_MIN_ROWS and c["rows"] > cur["rows"] * 2:
            pick = c
            break
    return {"warn": pick is not None, "current": cur, "backup": pick,
            "candidates": cands, "dir": str(folder)}


def data_backup_restore(_db, name, confirm="", operator="teacher") -> dict:
    """★ 7.2.2 从整库备份恢复（把一份备份整库灌回当前库）。

    安全步骤：校验文件名与备份可用 → 先给"现在的库"再备一份（反悔药）→
    sqlite backup API 整库回灌 → 补列 + 重建 v_reports（老备份缺的新列/视图）→ 记审计。
    confirm 必须等于 "RESTORE"（前端二次确认后传）。
    """
    nm = str(name or "").strip()
    if (not nm or "/" in nm or "\\" in nm or ".." in nm
            or not nm.startswith("teacher-backup-") or not nm.endswith(".db")):
        return {"ok": False, "error": "BAD_NAME", "reason": "备份文件名不合法"}
    if str(confirm or "").strip().upper() != "RESTORE":
        return {"ok": False, "error": "NEED_CONFIRM", "reason": "需要确认"}
    try:
        if _db.session():
            return {"ok": False, "error": "IN_CLASS",
                    "reason": "正在上课，请先下课再恢复"}
    except Exception:  # noqa: BLE001
        pass
    folder = _backup_dir(_db)
    src_path = folder / nm
    if not src_path.is_file():
        return {"ok": False, "error": "NOT_FOUND", "reason": "备份文件不存在"}
    pr = _probe_backup(src_path)
    if not pr["ok"]:
        return {"ok": False, "error": "BAD_BACKUP",
                "reason": "这份备份打不开：%s" % (pr["reason"] or "未知原因")}
    # 1) 先给当前库留一份（哪怕它已经不对，也要能退回去看）
    safety = ""
    try:
        safety = str(data_backup(_db).get("path") or "")
    except Exception:  # noqa: BLE001
        safety = ""
    # 2) 整库回灌
    src = sqlite3.connect(src_path.resolve().as_uri() + "?mode=ro",
                          uri=True, timeout=5.0)
    try:
        with _db._lock:
            src.backup(_db.con)
            _db.con.commit()
    finally:
        src.close()
    # 3) 老备份可能缺新列 / 缺 v_reports 视图：照启动迁移的口径补齐
    try:
        for _sql in (
            "ALTER TABLE lesson_reports ADD COLUMN used_hint INTEGER DEFAULT 0",
            "ALTER TABLE lesson_reports ADD COLUMN qtitle TEXT DEFAULT ''",
            "ALTER TABLE reports ADD COLUMN used_hint INTEGER DEFAULT 0",
            "ALTER TABLE reports ADD COLUMN qtitle TEXT DEFAULT ''",
            "ALTER TABLE reports ADD COLUMN rid TEXT DEFAULT ''",
            "ALTER TABLE reports ADD COLUMN demo INTEGER DEFAULT 0",
            "ALTER TABLE reports ADD COLUMN client_ts REAL DEFAULT 0",
        ):
            try:
                _db.con.execute(_sql)
            except Exception:  # noqa: BLE001
                pass
        from .base import INDEXES, VIEWS
        try:
            _db.con.executescript(INDEXES)
        except Exception:  # noqa: BLE001
            pass
        _db.con.execute("DROP VIEW IF EXISTS v_reports")
        _db.con.executescript(VIEWS)
        _db.con.commit()
    except Exception:  # noqa: BLE001
        try:
            _db.con.rollback()
        except Exception:  # noqa: BLE001
            pass
    # 4) 审计 + 通知界面重拉
    after = _current_counts(_db)
    try:
        _log(_db, "restore_backup",
             {"name": nm, "safety": safety, "rows": after["rows"]}, operator)
        _db.con.commit()
    except Exception:  # noqa: BLE001
        pass
    _changed(_db, "restore_backup", name=nm)
    return {"ok": True, "restored": nm, "safety": safety,
            "rows": after["rows"], "roster": after["roster"],
            "lessonReports": after["lessonReports"], "reports": after["reports"]}


def _pick(_db, table, where, params):
    cols = _cols(_db, table)
    if not cols:
        return []
    try:
        rows = _db.q.execute('SELECT * FROM "%s" WHERE %s' % (table, where),
                             list(params)).fetchall()
    except Exception:
        return []
    return [dict(zip(cols, r)) for r in rows]


def _roster_pairs(_db) -> set:
    try:
        return {(str(a or ""), str(b or ""))
                for a, b in _db.q.execute("SELECT klass, student FROM roster")}
    except Exception:
        return set()


def _klass_book(_db) -> list:
    try:
        row = _db.q.execute(
            "SELECT value FROM flags WHERE name='klass_book'").fetchone()
        arr = json.loads(row[0]) if row and row[0] else []
    except Exception:
        arr = []
    out = []
    for x in arr:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def data_classroom(_db) -> dict:
    """归档快照与课堂记录的明细（清理页要用）。"""
    archives = []
    for r in _db.q.execute(
            "SELECT id,ts,label,reports,seen,calls,length(coalesce(data,''))"
            " FROM archives ORDER BY id DESC").fetchall():
        rid, ts, label, reports, seen, calls, dlen = r
        reports, seen, calls = int(reports or 0), int(seen or 0), int(calls or 0)
        archives.append({
            "id": rid, "ts": int(ts or 0), "label": str(label or ""),
            "reports": reports, "seen": seen, "calls": calls,
            "size": int(dlen or 0),
            "empty": (reports + seen + calls) == 0,
        })

    try:
        rc = dict(_db.q.execute(
            "SELECT lesson_id, COUNT(*) FROM lesson_reports GROUP BY lesson_id"
        ).fetchall())
    except Exception:
        rc = {}

    lessons = []
    for r in _db.q.execute(
            "SELECT id,klass,label,started_at,ended_at,source_archive_id"
            " FROM lessons ORDER BY id DESC").fetchall():
        lid, klass, label, s, e, src = r
        s, e = int(s or 0), int(e or 0)
        lessons.append({
            "id": lid, "klass": str(klass or "").strip(),
            "label": str(label or ""), "startedAt": s, "endedAt": e,
            "seconds": max(0, e - s) if e else 0,
            "reports": int(rc.get(lid, 0) or 0),
            "sourceArchiveId": int(src or 0),
            "running": e == 0,
        })

    return {
        "archives": archives, "lessons": lessons,
        "counts": {
            "archives": len(archives),
            "archivesEmpty": sum(1 for a in archives if a["empty"]),
            "lessons": len(lessons),
            "lessonsZero": sum(1 for x in lessons if x["endedAt"] and not x["seconds"]),
            "lessonsRunning": sum(1 for x in lessons if x["running"]),
        },
    }


def data_orphans(_db) -> dict:
    """名单里已经没有、但数据还留着的「人」，以及名单 0 人的「班」。"""
    pairs = _roster_pairs(_db)
    agg = {}
    order = []

    def bump(klass, student, field, n=1):
        k, s = str(klass or "").strip(), str(student or "").strip()
        if not k or not s:
            return
        key = (k, s)
        if key not in agg:
            agg[key] = {"klass": k, "student": s, "ledger": 0, "wallet": 0,
                        "stars": 0, "attempts": 0, "reports": 0}
            order.append(key)
        agg[key][field] += n

    try:
        for k, s, n in _db.q.execute(
                "SELECT klass,student,COUNT(*) FROM pet_ledger"
                " GROUP BY klass,student").fetchall():
            bump(k, s, "ledger", int(n or 0))
    except Exception:
        pass
    try:
        for k, s, pts in _db.q.execute(
                "SELECT klass,student,coalesce(points,0) FROM pet_wallet").fetchall():
            bump(k, s, "wallet", 1)
            agg[(str(k or "").strip(), str(s or "").strip())]["stars"] += int(pts or 0)
    except Exception:
        pass
    try:
        for k, s, n in _db.q.execute(
                "SELECT klass,student,COUNT(*) FROM attempts"
                " GROUP BY klass,student").fetchall():
            bump(k, s, "attempts", int(n or 0))
    except Exception:
        pass
    try:
        for k, s, n in _db.q.execute(
                "SELECT klass,student,COUNT(*) FROM lesson_reports"
                " GROUP BY klass,student").fetchall():
            bump(k, s, "reports", int(n or 0))
    except Exception:
        pass

    people = [agg[k] for k in order if k not in pairs]

    # 班：名单里有人的班 + 别处出现过的班 + 班名册里登记过的班
    roster_cnt = {}
    try:
        for k, n in _db.q.execute(
                "SELECT klass,COUNT(*) FROM roster GROUP BY klass").fetchall():
            roster_cnt[str(k or "").strip()] = int(n or 0)
    except Exception:
        pass
    seen = set(roster_cnt)
    for t in ("lessons", "class_task", "teach_progress", "attempts",
              "pet_ledger", "pet_wallet", "lesson_reports"):
        try:
            for (k,) in _db.q.execute('SELECT DISTINCT klass FROM "%s"' % t):
                k = str(k or "").strip()
                if k:
                    seen.add(k)
        except Exception:
            pass
    seen.update(_klass_book(_db))

    classes = []
    for k in sorted(seen):
        n = int(roster_cnt.get(k, 0) or 0)
        try:
            lessons = _db.q.execute(
                "SELECT COUNT(*) FROM lessons WHERE klass=?", (k,)).fetchone()[0]
        except Exception:
            lessons = 0
        try:
            tasks = _db.q.execute(
                "SELECT COUNT(*) FROM class_task WHERE klass=?", (k,)).fetchone()[0]
        except Exception:
            tasks = 0
        try:
            prog = _db.q.execute(
                "SELECT COUNT(*) FROM teach_progress WHERE klass=?", (k,)).fetchone()[0]
        except Exception:
            prog = 0
        classes.append({"klass": k, "roster": n, "lessons": int(lessons or 0),
                        "tasks": int(tasks or 0), "progress": int(prog or 0),
                        "orphan": n == 0})

    return {
        "people": people, "classes": classes,
        "counts": {
            "people": len(people),
            "peopleStars": sum(p["stars"] for p in people),
            "peopleRows": sum(p["ledger"] + p["wallet"] + p["attempts"] + p["reports"]
                              for p in people),
            "classes": len(classes),
            "emptyClasses": sum(1 for c in classes if c["orphan"]),
        },
    }


def data_overview(_db) -> dict:
    """清理页首屏一次性要的全部数字。"""
    inv = data_inventory(_db)
    cls = data_classroom(_db)["counts"]
    orp = data_orphans(_db)["counts"]
    bk = data_backups()
    try:
        trash = int(_db.q.execute(
            "SELECT COUNT(*) FROM data_quarantine"
            " WHERE restored_at=0 AND purged_at=0").fetchone()[0])
    except Exception:
        trash = 0
    return {
        "db": {"path": inv["path"], "size": inv["size"],
               "tables": len(inv["tables"]), "rows": inv["totalRows"]},
        "classroom": cls, "orphans": orp,
        "backups": {"count": bk["count"], "size": bk["size"],
                    "dir": bk["dir"], "keepDefault": bk["keepDefault"]},
        "trash": trash,
    }


def _qput(_db, batch, table, ref_id, row, reason, operator, now):
    _db.con.execute(
        "INSERT INTO data_quarantine(batch_id,source_table,ref_id,payload,"
        "klass,student,reason,operator,deleted_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (batch, table, str(ref_id),
         json.dumps(row, ensure_ascii=False, default=str),
         str(row.get("klass") or ""), str(row.get("student") or ""),
         str(reason or ""), operator or "teacher", now))


def _take_rows(_db, batch, table, rows, keycols, reason, operator, now) -> int:
    """逐行搬进隔离区再删。keycols 用来定位（普通表 ("id",)，pet_wallet 是复合主键）。"""
    n = 0
    for row in rows:
        key = "|".join(str(row.get(c)) for c in keycols)
        _qput(_db, batch, table, key, row, reason, operator, now)
        where = " AND ".join('"%s"=?' % c for c in keycols)
        _db.con.execute('DELETE FROM "%s" WHERE %s' % (table, where),
                        [row.get(c) for c in keycols])
        n += 1
    return n


def _drop_lesson_children(_db, batch, lid, reason, operator, now) -> int:
    rows = _pick(_db, "lesson_reports", "lesson_id=?", [lid])
    return _take_rows(_db, batch, "lesson_reports", rows, ("id",),
                      reason, operator, now)


def _clean_archive(_db, batch, rid, reason, operator, now):
    rows = _pick(_db, "archives", "id=?", [rid])
    if not rows:
        return 0, "归档不存在"
    linked = _pick(_db, "lessons", "source_archive_id=?", [rid])
    for L in linked:
        if int(L.get("ended_at") or 0) == 0:
            return 0, "这个归档对应的课堂还在进行，先结束再清"
    n = 0
    for L in linked:
        n += _drop_lesson_children(_db, batch, L.get("id"), reason, operator, now)
        n += _take_rows(_db, batch, "lessons", [L], ("id",), reason, operator, now)
    n += _take_rows(_db, batch, "archives", rows, ("id",), reason, operator, now)
    return n, ""


def _clean_lesson(_db, batch, lid, reason, operator, now):
    rows = _pick(_db, "lessons", "id=?", [lid])
    if not rows:
        return 0, "课堂不存在"
    if int(rows[0].get("ended_at") or 0) == 0:
        return 0, "正在进行的课堂不可删除"
    n = _drop_lesson_children(_db, batch, lid, reason, operator, now)
    n += _take_rows(_db, batch, "lessons", rows, ("id",), reason, operator, now)
    return n, ""


def _clean_person(_db, batch, klass, student, reason, operator, now):
    klass, student = str(klass or "").strip(), str(student or "").strip()
    if not klass or not student:
        return 0, "缺班级或姓名"
    if (klass, student) in _roster_pairs(_db):
        return 0, "这个人在名单里，不能按孤儿清理"
    n = 0
    for table, keycols in (("pet_ledger", ("id",)),
                           ("pet_wallet", ("klass", "student")),
                           ("attempts", ("attempt_id",)),
                           ("lesson_reports", ("id",))):
        rows = _pick(_db, table, "klass=? AND student=?", [klass, student])
        if rows:
            n += _take_rows(_db, batch, table, rows, keycols,
                            reason, operator, now)
    return n, ""


def _clean_class(_db, batch, klass, reason, operator, now):
    klass = str(klass or "").strip()
    if not klass:
        return 0, "缺班级名"
    if int(_db.q.execute("SELECT COUNT(*) FROM roster WHERE klass=?",
                         (klass,)).fetchone()[0] or 0) > 0:
        return 0, "这个班名单里还有人，不能按空班清理"
    n = 0
    # 班都没了，这个班里的人自然全是孤儿 —— 一并带走，否则老师清完班
    # 还会在「名单外的人」里看到同一批人，以为没清干净。
    for table, keycols in (("pet_ledger", ("id",)),
                           ("pet_wallet", ("klass", "student")),
                           ("attempts", ("attempt_id",)),
                           ("lesson_reports", ("id",))):
        rows = _pick(_db, table, "klass=?", [klass])
        if rows:
            n += _take_rows(_db, batch, table, rows, keycols,
                            reason, operator, now)
    for table, keycols in (("class_task", ("id",)),
                           ("teach_progress", ("id",)),
                           ("lessons", ("id",))):
        rows = _pick(_db, table, "klass=?", [klass])
        if table == "lessons":
            rows = [r for r in rows if int(r.get("ended_at") or 0) != 0]
            for r in rows:
                n += _drop_lesson_children(_db, batch, r.get("id"),
                                           reason, operator, now)
        if rows:
            n += _take_rows(_db, batch, table, rows, keycols,
                            reason, operator, now)
    if n:
        # 从班名册里摘掉，否则下次开机它又出现
        try:
            row = _db.q.execute(
                "SELECT value FROM flags WHERE name='klass_book'").fetchone()
            arr = json.loads(row[0]) if row and row[0] else []
            arr = [x for x in arr if str(x) != klass]
            _db.con.execute(
                "UPDATE flags SET value=? WHERE name='klass_book'",
                (json.dumps(arr, ensure_ascii=False),))
        except Exception:
            pass
    return n, ""


def data_clean(_db, items, reason="", operator="teacher") -> dict:
    """四类清理的统一入口。先备份，再逐条搬隔离区，最后删。"""
    items = items if isinstance(items, list) else []
    if not items:
        return {"ok": False, "error": "EMPTY"}
    for it in items:
        if str((it or {}).get("kind") or "") not in CLEAN_KINDS:
            return {"ok": False, "error": "BAD_KIND"}

    backup = data_backup(_db)
    batch = "c%s" % uuid.uuid4().hex
    now = int(time.time())
    moved, refused = {}, []
    with _db._lock:
        for it in items:
            kind = str(it.get("kind") or "")
            try:
                if kind == "archive":
                    n, why = _clean_archive(_db, batch, it.get("id"),
                                            reason, operator, now)
                elif kind == "lesson":
                    n, why = _clean_lesson(_db, batch, it.get("id"),
                                           reason, operator, now)
                elif kind == "orphan_person":
                    n, why = _clean_person(_db, batch, it.get("klass"),
                                           it.get("student"), reason,
                                           operator, now)
                else:
                    n, why = _clean_class(_db, batch, it.get("klass"),
                                          reason, operator, now)
            except Exception as e:  # noqa: BLE001
                n, why = 0, "%s: %s" % (type(e).__name__, e)
            if why:
                refused.append({"kind": kind, "id": it.get("id"),
                                "klass": it.get("klass"),
                                "student": it.get("student"), "reason": why})
            if n:
                moved[kind] = moved.get(kind, 0) + n
        total = sum(moved.values())
        _log(_db, "clean", {"batch": batch, "moved": moved, "refused": refused,
                            "backup": backup["path"], "reason": reason}, operator)
        _db.con.commit()
        _changed(_db, "clean", batch=batch, moved=moved, refused=len(refused))
    return {"ok": True, "batch": batch, "moved": moved, "total": total,
            "refused": refused, "backup": backup}
