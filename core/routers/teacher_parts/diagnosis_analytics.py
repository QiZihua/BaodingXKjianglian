# -*- coding: utf-8 -*-
"""教师端路由 · 学情诊断域。

由 core/routers/teacher.py 拆分而来；路径与行为保持不变。
"""
import json
import os
import re
import time
from pathlib import Path

from fastapi import Body
from fastapi.responses import JSONResponse

from ... import events as kevents
from ...schemas import (
    SessionActionBody,
    SessionPreflightOk,
    SessionStartOk,
    TeacherStudentsOk,
)
from ..teacher import _fail, _filter, _flag, db, router, server_state

from .roster import _diag_db


def _range_tag(r: str | None) -> str:
    """相对窗口 → 引擎窗口标签：``7d`` / ``30d`` / ``all``（无法识别按全部）。

    ★ 6.3.1：以前这里返回 ``int(time.time()) - N*86400`` 的绝对时间戳，既被塞进
      诊断缓存 key（每秒都变 → 缓存无限增长），又让窗口边界在调用方算。现在只
      传标签，窗口边界由诊断引擎在取数时刻现算（见 diagnosis._rows）。
    """
    s = (r or "").strip().lower()
    return s if s in ("7d", "30d") else "all"


@router.get("/diagnosis/overview", response_model=None)
def diagnosis_overview(klass: str | None = None, range: str | None = None) -> dict:
    """班级 × 模块 掌握度矩阵 + 学生分层（方案 A 热力图数据源）。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.overview(_diag_db(), k, _range_tag(range))}


@router.get("/diagnosis/student", response_model=None)
def diagnosis_student(klass: str | None = None, student: str | None = None,
                      range: str | None = None) -> dict:
    """学生个人纵向报告（时间轴 + 模块掌握度 + 顽固点 + 成长）。"""
    k = (klass or "").strip()
    s = (student or "").strip()
    if not k or not s:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "班级与学生名必填"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.student_report(_diag_db(), k, s, _range_tag(range))}


@router.get("/diagnosis/laggards", response_model=None)
def diagnosis_laggards(klass: str | None = None, range: str | None = None) -> dict:
    """后进生分层（红 / 黄 / 绿 多信号融合）。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.laggards(_diag_db(), k, _range_tag(range))}


@router.post("/diagnosis/hint", response_model=None)
def diagnosis_hint(body: dict | None = Body(default=None)) -> dict:
    """**热点 → 操作提示**：把这个薄弱考点在各题里的标准操作路径拿出来。

    7.1.0 打通的最后一节：学情上说"这个考点弱"，老师得能立刻看到"那这个
    操作到底怎么做"。数据直接取题库 ``hints.json``（与学生在提示窗里看到的
    是同一条路径，不是另写一份），并按出现次数排序，附带出现在哪几题。

    入参 ``label``（考点名，热点行显示的那个），可选 ``subject`` 收窄科目。
    """
    b = body or {}
    label = str(b.get("label") or "").strip()
    if not label:
        return {"ok": False, "error": {"code": "BAD_INPUT", "message": "缺少考点名"}}
    from src import bank as bk

    hits: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for q in bk.all_questions():
        code = q["code"]
        for p in bk.hints_of(code):
            names = [p.get("target") or ""] + [t for t in (p.get("merged_targets") or [])]
            if label not in [n.strip() for n in names]:
                continue
            key = (code, p.get("path_hint") or "")
            if key in seen:
                continue
            seen.add(key)
            hits.append({
                "code": code,
                "title": (q.get("desc") or q.get("stem") or "")[:60],
                "subject": q.get("type") or "",
                "path": p.get("path_hint") or "",
                "sub": p.get("sub") or "",
                "rid": p.get("rid") or 0,
                "prop": p.get("prop") or "",
            })
    # 同一路径在多题重复时只留代表，但记录出现次数
    by_path: dict[str, dict] = {}
    for h in hits:
        row = by_path.get(h["path"])
        if row is None:
            row = by_path[h["path"]] = dict(h, count=0, codes=[])
        row["count"] += 1
        row["codes"].append(h["code"])
    out = sorted(by_path.values(), key=lambda r: -r["count"])
    return {"ok": True, "data": {"label": label, "total": len(hits), "paths": out[:8]}}


@router.get("/diagnosis/kpoints", response_model=None)
def diagnosis_kpoints(klass: str | None = None, range: str | None = None) -> dict:
    """库里出现过的考点 + 当前模块映射（映射维护界面用）。"""
    k = (klass or "").strip()
    if not k:
        return {"ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}}
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.class_kpoints(_diag_db(), k, _range_tag(range))}


@router.get("/diagnosis/identity", response_model=None)
def diagnosis_identity() -> dict:
    """待核验（尚未 verified）的学生名清单（按班分组）。

    ★ 2026-11-13 修「教师端点学情白屏卡死」：以前这里多包了一层
      ``{"items": [...]}``，而前端 teacherApi 声明/使用为数组，
      LearnPage 的 ``identity.find(...)`` 在渲染期抛 TypeError，
      全项目无 ErrorBoundary → React 整棵树被卸载 → 白屏且点什么都没反应。
      现在与 overview / laggards / kpoints 保持一致，**直接返回数组**。
    """
    from src.teacher import diagnosis as diag
    return {"ok": True, "data": diag.identity_pending(_diag_db())}


@router.post("/diagnosis/kpoint", response_model=None)
def diagnosis_kpoint_set(label: str = "", module: str = "", subject: str = "",
                         standard: str = "", enabled: int = 1,
                         body: dict | None = Body(default=None)) -> dict:
    """更新一个考点的模块映射（``subject`` 可选：空=通用，带科目=只对该科目生效）。

    ★ 2026-11-13：前端 ``post()`` 发的是 JSON body，而这里原本只声明标量
      query 参数 → 四个值永远取默认值、保存必失败（"label 与 module 必填"）。
      现在同时兼容 body 与 query（旧的 query 调用不受影响）。
    ★ 6.3.1：新增 subject（题库题型 word/excel/ppt/win/net/choice），缺省空串=通用。
    """
    b = body or {}
    label = str(b.get("label") or label or "")
    module = str(b.get("module") or module or "")
    subject = str(b.get("subject") or subject or "")
    standard = str(b.get("standard") or standard or "")
    enabled = int(b.get("enabled", enabled) or 1)
    if not label or not module:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "label 与 module 必填"}}
    from src.teacher import diagnosis as diag
    diag.kpoint_map_set(_diag_db(), label, module, standard or None, enabled, subject)
    return {"ok": True, "data": {"label": label, "subject": subject.strip().lower(),
                                 "module": module}}


@router.post("/diagnosis/identity_merge", response_model=None)
def diagnosis_identity_merge(klass: str = "", raw_name: str = "",
                            canonical_name: str = "",
                            body: dict | None = Body(default=None)) -> dict:
    """把 raw_name 合并到 canonical_name 并标记 verified（跨名归并立即生效）。

    ★ 2026-11-13：同 kpoint，兼容前端 JSON body 与旧 query 两种调用。
    """
    b = body or {}
    klass = str(b.get("klass") or klass or "")
    raw_name = str(b.get("raw_name") or raw_name or "")
    canonical_name = str(b.get("canonical_name") or canonical_name or "")
    if not klass or not raw_name:
        return {"ok": False, "error": {"code": "BAD_PARAM", "message": "klass 与 raw_name 必填"}}
    from src.teacher import diagnosis as diag
    canon = canonical_name or raw_name
    diag.identity_merge(_diag_db(), klass, raw_name, canon)
    return {"ok": True, "data": {"klass": klass, "raw_name": raw_name,
                                 "canonical_name": canon}}
