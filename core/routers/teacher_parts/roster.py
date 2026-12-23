# -*- coding: utf-8 -*-
"""教师端路由 · 名单 / 座位域。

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


# ===========================================================================
# 学情追踪诊断（4.3.4）
#   长期追踪语义：按 klass 全历史聚合，故意绕过课中 classroom_scope 本堂锁定。
#   数据源只读 reports；只在 kpoint_map / identity_map 两张新增表里写。
# ===========================================================================
def _diag_db():
    return db()


# ---------------------------------------------------------------- 学生名单（5.0.5）
# 名单 = 「这个班应该有谁」的事实表，学生端登记时对账用。
# 与身份核验（identity_map，事后合并自填名）分工不同：名单管"准入"，核验管"归并"。
# 名单只存本机，不上传；学生端只能在登记时逐条问"我在名单里吗"，拿不到全班名单。

@router.get("/roster", response_model=None)
def roster_list(klass: str = "") -> dict:
    """名单明细 + 每人是否已经登记过（seen/reports 里出现过）。"""
    d = db()
    k = (klass or "").strip()
    rows = d.roster_rows(k or None)
    # 已登记的人（本堂课活动表口径：seen 签到/轮询 + reports 交卷；下课归档清表 → 归零）
    # ★ 6.2.3：「全部班级」视图（k 为空）以前直接当"没人登记"，未登记数 = 名单总人数。
    #   现在按 (班级, 姓名) 逐班判定，两个视图口径一致。
    try:
        if k:
            reg = {r[0] for r in d.q.execute(
                "SELECT DISTINCT student FROM seen WHERE COALESCE(klass,'')=? "
                "UNION SELECT DISTINCT student FROM reports WHERE COALESCE(klass,'')=?",
                (k, k)).fetchall()}
        else:
            reg = {(str(r[0] or ""), r[1]) for r in d.q.execute(
                "SELECT DISTINCT COALESCE(klass,''), student FROM seen "
                "UNION SELECT DISTINCT COALESCE(klass,''), student FROM reports"
            ).fetchall()}
    except Exception:
        reg = set()
    for r in rows:
        r["registered"] = (r["student"] in reg) if k else ((r["klass"], r["student"]) in reg)
    return {"ok": True, "data": {"klass": k, "rows": rows,
                                  "strict": d.roster_strict(),
                                  "ver": d.roster_ver(),
                                  "counts": d.roster_counts(k or None)}}


@router.post("/roster/strict", response_model=None)
def roster_strict(body: dict) -> dict:
    """严格校验开关：开 = 不在名单就不让登记；关 = 只标记不拦。"""
    d = db()
    on = bool(body.get("on", True))
    d.roster_set_strict(on)
    return {"ok": True, "data": {"strict": d.roster_strict()}}


@router.post("/roster/add", response_model=None)
def roster_add(body: dict) -> dict:
    from src import validate
    d = db()
    ok, k, n, tip = validate.check_identity(body.get("klass"), body.get("student"))
    if not ok:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "INVALID", "message": tip}})
    r = d.roster_add(k, n, body.get("seat") or "", "manual")
    d.remember_klass(k)
    return {"ok": True, "data": {"result": r, "klass": k, "student": n}}


@router.post("/roster/update", response_model=None)
def roster_update(body: dict) -> dict:
    from src import validate
    d = db()
    try:
        rid = int(body.get("id") or 0)
    except Exception:
        rid = 0
    if not rid:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT", "message": "缺少 id"}})
    ok, k, n, tip = validate.check_identity(body.get("klass"), body.get("student"))
    if not ok:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "INVALID", "message": tip}})
    if not d.roster_update(rid, k, n, body.get("seat") or ""):
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "DUP",
                                   "message": "这个班已经有同名的人了，改不了"}})
    return {"ok": True, "data": {"klass": k, "student": n}}


@router.post("/roster/delete", response_model=None)
def roster_delete(body: dict) -> dict:
    d = db()
    try:
        rid = int(body.get("id") or 0)
    except Exception:
        rid = 0
    if not rid:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT", "message": "缺少 id"}})
    return {"ok": True, "data": {"removed": d.roster_delete(rid)}}


@router.post("/roster/import", response_model=None)
def roster_import(body: dict) -> dict:
    """批量导入。``rows`` 是 [[班级, 姓名, 机号?], ...]（已在前端切好行）。

    ★ 格式错的行不静默丢：逐条回 ``invalid``，界面标红让人改。
    """
    d = db()
    rows = body.get("rows") or []
    batch = str(body.get("batch") or "")
    if not batch:
        batch = "b%d" % int(time.time())
    clean = []
    for r in rows:
        if isinstance(r, (list, tuple)):
            clean.append((r[0] if len(r) > 0 else "",
                          r[1] if len(r) > 1 else "",
                          r[2] if len(r) > 2 else ""))
    res = d.roster_import(clean, body.get("source") or "paste", batch)
    for k in {str(x[0]).strip() for x in clean if str(x[0]).strip()}:
        try:
            from src import validate
            ok, kk = validate.check_class(k)
            if ok:
                d.remember_klass(kk)
        except Exception:
            pass
    res["batch"] = batch
    return {"ok": True, "data": res}


@router.post("/roster/undo", response_model=None)
def roster_undo(body: dict) -> dict:
    d = db()
    return {"ok": True, "data": {"removed": d.roster_undo(body.get("batch") or "")}}


@router.post("/roster/clear", response_model=None)
def roster_clear(body: dict) -> dict:
    """一键清空名单（下学期换学生用）。``klass`` 留空＝清空全部班级。

    ★ 必须带 ``expect`` = 界面上看到的人数：库里对不上就整单拒绝。
      真正的删除逻辑（备份 → 删 → 审计）在 db.roster_clear 里。
    """
    d = db()
    res = d.roster_clear(
        klass=str(body.get("klass") or "").strip(),
        expect=body.get("expect"),
        operator=str(body.get("operator") or "teacher"))
    if not res.get("ok"):
        code = str(res.get("reason") or "CLEAR_FAILED")
        msg = {
            "COUNT_MISMATCH": "名单数量和你看到的不一致，已停止清空，请刷新后再看一遍",
            "BACKUP_FAILED": "清空前的备份没写成功，为了安全这次没有删任何名单",
        }.get(code, "清空失败")
        return JSONResponse(status_code=409, content={
            "ok": False, "error": {"code": code, "message": msg},
            "data": res})
    return {"ok": True, "data": res}


@router.get("/roster/seat_plan", response_model=None)
def roster_seat_plan(klass: str = "") -> dict:
    """座位表（教师指定）：{座号: 人} + 未落座名单 + 最近调整记录。"""
    k = (klass or "").strip()
    if not k:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}})
    d = db()
    plan = d.seat_plan(k)
    return {"ok": True, "data": plan}


@router.post("/roster/seat", response_model=None)
def roster_seat_action(body: dict) -> dict:
    """座位表操作：``set`` / ``swap`` / ``clear`` / ``auto`` / ``from_online`` / ``clear_all``。

    ★ 改完立刻落库（roster.seat），**下节课默认沿用**；每次改动都写 seat_log 留痕。
    """
    import time as _t
    d = db()
    action = str(body.get("action") or "").strip()
    k = str(body.get("klass") or "").strip()
    if not k:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "NO_KLASS", "message": "请先选择班级"}})
    if action == "place":
        # 界面主用这条：把人放到某座，原占用者自动跟随交换
        d.seat_place(k, body.get("seat") or "", body.get("student") or "")
        msg = "%s 已排到 %s 号机" % (body.get("student") or "", d._seat_key(body.get("seat")))
    elif action == "set":
        ok = d.seat_set(k, body.get("student") or "", body.get("seat") or "")
        if not ok:
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "NOT_IN_ROSTER",
                                       "message": "这个人不在本班名单里"}})
        msg = "%s 已排到 %s 号机" % (body.get("student") or "", d._seat_key(body.get("seat")))
    elif action == "swap":
        if not d.seat_swap(k, body.get("a") or "", body.get("b") or ""):
            return JSONResponse(status_code=400, content={
                "ok": False, "error": {"code": "BAD_INPUT",
                                       "message": "这两个座位都是空的，没法换"}})
        msg = "%s 号与 %s 号已互换" % (d._seat_key(body.get("a")), d._seat_key(body.get("b")))
    elif action == "clear":
        d.seat_clear(k, body.get("seat") or "")
        msg = "已清空 %s 号机" % d._seat_key(body.get("seat"))
    elif action == "auto":
        n = d.seat_auto(k, body.get("start") or 1)
        msg = "已按名单顺序排座（%d 人，从 %s 号起）" % (n, body.get("start") or 1)
    elif action == "from_online":
        n = d.seat_from_online(k)
        msg = "已按当前在线回填 %d 人的座位" % n
    elif action == "clear_all":
        n = d.seat_clear_all(k)
        msg = "已清空座位表（%d 人）" % n
    else:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_ACTION", "message": "未知操作"}})
    plan = d.seat_plan(k)
    plan["message"] = msg
    plan["ts"] = int(_t.time())
    return {"ok": True, "data": plan}


@router.get("/roster/orphans", response_model=None)
def roster_orphans(klass: str = "") -> dict:
    """已经上报过、却不在名单里的人（老师一键收编）。"""
    return {"ok": True, "data": {"rows": db().roster_orphans((klass or "").strip() or None)}}


@router.get("/roster/history", response_model=None)
def roster_history(klass: str = "") -> dict:
    """历史上出现过的 (班级,姓名)：第一次上新版时用它一键生成初稿。"""
    return {"ok": True, "data": {"rows": db().roster_history((klass or "").strip() or None)}}


def _roster_cell_class(v: str):
    """班级单元格 → 纯数字串（拿不到返回空串）。

    · ``25``（哪怕 Excel 里存的是文本）→ ``25``
    · ``八年级(1)班`` / ``1班`` / ``初二3班`` → 取「班」前面那个数字
      —— 老师手上现成的花名册大多是这种写法，直接判错等于逼人先改表。
    """
    s = str(v or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{1,6}", s):
        return s
    m = re.search(r"(\d{1,6})\s*[)）]?\s*班", s)
    if m:
        return m.group(1)
    return ""


def _roster_rows_from_grid(grid):
    """一张表 → [(班级, 姓名, 机号)]，顺带返回 (跳过行数, 被归一的班级数)。

    列是**自动认的**：逐列统计"像班级（纯数字）"与"像姓名（纯汉字）"的比例，
    取比例最高的两列。所以「姓名在前、班级在后」这种常见排法也能认。
    认不出来才退回"第一列班级、第二列姓名"。
    """
    data = [r for r in grid if any(str(c).strip() for c in r)]
    if not data:
        return [], 0, 0
    ncol = max(len(r) for r in data)
    sample = data[:60]
    class_col, name_col = 0, 1
    best_c = best_n = 0.0
    for c in range(ncol):
        vals = [str(r[c]).strip() for r in sample if c < len(r) and str(r[c]).strip()]
        if len(vals) < 2:
            continue
        digit = sum(1 for v in vals if re.fullmatch(r"\d{1,6}", v)) / len(vals)
        cjk = sum(1 for v in vals if re.fullmatch(r"[\u4e00-\u9fff·]{2,12}", v)) / len(vals)
        if digit > best_c:
            best_c, class_col = digit, c
        if cjk > best_n:
            best_n, name_col = cjk, c
    if best_c < 0.5 or best_n < 0.5 or class_col == name_col:
        class_col, name_col = 0, 1          # 认不出来 → 按约定顺序

    out, skipped, normalized = [], 0, 0
    for r in data:
        raw_k = str(r[class_col]).strip() if class_col < len(r) else ""
        nm = str(r[name_col]).strip() if name_col < len(r) else ""
        k = _roster_cell_class(raw_k)
        # 姓名只留汉字（去空格/全角空格），带字母数字的交给后面的格式校验去报
        nm = nm.replace("\u3000", " ").replace(" ", "")
        if not k or not re.fullmatch(r"[\u4e00-\u9fff·]{1,12}", nm):
            skipped += 1
            continue
        if raw_k != k:
            normalized += 1
        seat = ""
        for c, v in enumerate(r):
            if c in (class_col, name_col):
                continue
            if re.fullmatch(r"\d{1,3}", str(v).strip()):
                seat = str(v).strip()
                break
        out.append([k, nm, seat])
    return out, skipped, normalized


@router.post("/roster/parse-xlsx", response_model=None)
def roster_parse_xlsx(body: dict) -> dict:
    """解析 Excel/CSV（前端把文件读成 base64 传上来）。

    ★ 5.0.6：**扫描全部工作表**（一本花名册常见是"一个班一张表"，
      实测用户给的《八年级花名册》有 10 张表 / 523 人），并能**自动认列** ——
      按列内容判断哪列像班级（纯数字）、哪列像姓名（纯汉字），
      所以「姓名在前、班级在后」这种排法也能认（旧版死认前两列，会导反）。
    班级单元格写成「八年级(1)班」「1班」时自动取出数字（回 ``normalized`` 计数）。

    返回 ``rows``（[班级, 姓名, 机号]）、``skipped``（表头 / 空行 / 认不出的行）、
    ``sheets``（每张表读到多少行，界面用来确认没漏表）。
    """
    import base64
    import io as _io
    name = str(body.get("name") or "")
    b64 = body.get("b64") or ""
    if not b64:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_INPUT", "message": "没有文件内容"}})
    try:
        raw = base64.b64decode(b64.split(",")[-1])
    except Exception as e:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "BAD_FILE", "message": "文件读不出来：%s" % e}})

    rows, skipped, sheets, normalized = [], 0, [], 0
    try:
        if name.lower().endswith((".csv", ".txt")):
            text = raw.decode("utf-8-sig", errors="replace")
            import csv
            grid = [[str(c).strip() for c in r] for r in csv.reader(_io.StringIO(text))]
            got, sk, nz = _roster_rows_from_grid(grid)
            rows.extend(got)
            skipped += sk
            normalized += nz
            sheets.append({"name": "(CSV)", "rows": len(got)})
        else:
            from openpyxl import load_workbook
            wb = load_workbook(_io.BytesIO(raw), read_only=True, data_only=True)
            for ws in wb.worksheets:
                try:
                    grid = [["" if c is None else str(c).strip() for c in r]
                            for r in ws.iter_rows(values_only=True)]
                except Exception:
                    continue
                got, sk, nz = _roster_rows_from_grid(grid)
                skipped += sk
                normalized += nz
                if got:
                    rows.extend(got)
                    sheets.append({"name": ws.title, "rows": len(got)})
            wb.close()
    except Exception as e:
        return JSONResponse(status_code=400, content={
            "ok": False, "error": {"code": "PARSE_FAILED",
                                   "message": "解析失败：%s" % e}})

    return {"ok": True, "data": {"rows": rows, "skipped": skipped,
                                 "total": len(rows), "sheets": sheets,
                                 "normalized": normalized}}
