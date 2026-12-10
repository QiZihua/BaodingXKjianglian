# -*- coding: utf-8 -*-
"""教师端数据源维护域（5.3.5）。

硬原则：
  · 体检只读；删除先备份、再进隔离区，可恢复。
  · 只允许白名单表与白名单风险规则，前端不能传任意 SQL。
  · 服务端强制保护：进行中的课堂 / 近 7 天作答 / 有内容的归档 / 系统设置不可删。
"""
import json
import sqlite3
import time
import uuid
from pathlib import Path

from src.teacher import paths as tpaths

__all__ = (
    "data_inventory", "data_scan", "data_rows", "data_backup",
    "data_quarantine", "data_quarantine_list", "data_restore",
    "data_purge", "data_log",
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
                    #   数据源维护里要可见且不可误删（data_inventory 会列出全部表）。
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
    """用 SQLite 在线备份生成带时间戳的副本，不锁死读写。"""
    now = int(time.time())
    folder = tpaths.user_dir() / "data_maintenance" / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("teacher-backup-%d.db" % now)
    dst = sqlite3.connect(str(target))
    try:
        _db.con.backup(dst)
    finally:
        dst.close()
    _log(_db, "backup", {"path": str(target)}, "teacher")
    _db.con.commit()
    return {"ok": True, "path": str(target), "size": target.stat().st_size,
            "createdAt": now}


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
            if table in PROTECTED_TABLES:
                failed.append({"id": qid, "reason": "系统表不可恢复"})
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
