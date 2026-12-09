# -*- coding: utf-8 -*-
"""TeacherDB · attempts 域。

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


__all__ = ("attempt_new", "attempt_state", "attempt_recent", "report_detail", "report_detail_save", "attempt_done", "attempt_failed")


def attempt_new(_db, attempt_id, qid, klass, student, bank_version):
    """幂等创建 attempt；已存在则返回 False。"""
    try:
        ts = int(time.time())
        _db.con.execute(
            "INSERT INTO attempts(attempt_id,qid,klass,student,bank_version,"
            "state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (attempt_id, qid, klass, student, bank_version,
             "pending", ts, ts))
        _db.con.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def attempt_state(_db, attempt_id):
    """查询 attempt 状态。"""
    r = _db.q.execute(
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


def attempt_recent(_db, limit=20):
    """最近的集中判分队列（待判 / 判分中 / 已回 / 失败），教师端概览页用。"""
    rows = _db.q.execute(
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


def report_detail(_db, attempt_id):
    """返回完整判分报告（attempt_done 后才有）。"""
    st = _db.attempt_state(attempt_id)
    return st["report"] if st else None


def report_detail_save(_db, attempt_id, report, failed_ops, failed_items,
                       grader_version):
    """保存判分详情（attempt_done 前调用）。"""
    _db.con.execute(
        "UPDATE attempts SET report_json=?, failed_ops=?, failed_items=?,"
        " grader_version=? WHERE attempt_id=?",
        (json.dumps(report, ensure_ascii=False),
         json.dumps(failed_ops or [], ensure_ascii=False),
         json.dumps(failed_items or [], ensure_ascii=False),
         grader_version, attempt_id))
    _db.con.commit()


def attempt_done(_db, attempt_id, got, total, error):
    """标记判分完成。"""
    _db.con.execute(
        "UPDATE attempts SET state='done', got=?, total=?, error=?,"
        " updated_at=? WHERE attempt_id=?",
        (got, total, error, int(time.time()), attempt_id))
    _db.con.commit()


def attempt_failed(_db, attempt_id, error):
    """标记判分失败。"""
    _db.con.execute(
        "UPDATE attempts SET state='failed', error=?, updated_at=?"
        " WHERE attempt_id=?",
        (error, int(time.time()), attempt_id))
    _db.con.commit()
