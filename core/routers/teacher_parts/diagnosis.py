# -*- coding: utf-8 -*-
"""教师端路由 · 错题 / 诊断查询域。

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


@router.get("/rank", response_model=None)
def rank(qid: int, klass: str | None = None, day: str | None = None,
         demo: bool = False) -> dict:
    """某题的得分/用时排名（点「按题排名」用）。"""
    f = _filter(klass, day, demo)
    items = db().ranking(int(qid), f["demo"], f["klass"], f["day"])
    return {"ok": True, "data": {"qid": int(qid), "items": items}}


@router.get("/board", response_model=None)
def board(klass: str | None = None, day: str | None = None,
          demo: bool = False) -> dict:
    """排行榜：科目榜 / 题目榜 / 记录榜 + 一组总览数字，一次取全。

    三张榜共用同一套口径（见 db_parts/diagnosis.py 的 board 注释），
    前端不再自己聚合 —— 否则"科目正确率"和"题目正确率"会各算各的。
    """
    f = _filter(klass, day, demo)
    return {"ok": True, "data": db().board(f["demo"], f["klass"], f["day"])}


@router.get("/questions", response_model=None)
def questions(klass: str | None = None, day: str | None = None,
              demo: bool = False) -> dict:
    """库里出现过的题目清单（排名页的题目下拉用）。"""
    f = _filter(klass, day, demo)
    rows = db().questions(f["demo"], f["klass"], f["day"])
    # db 返回的是紧凑元组：
    #   (题号, 科目, 标题, 作答人次, 平均得分率, 满分人次, 平均用时)
    # 展开成字典，前端不按下标猜含义（与 overview 的 hard/subjects 同理）。
    items = [{"qid": qid, "subject": subject, "qtitle": title,
              "n": n, "rate": rate, "full": full, "avgSeconds": avg}
             for (qid, subject, title, n, rate, full, avg) in rows]
    return {"ok": True, "data": {"items": items}}


@router.get("/wrong", response_model=None)
def wrong(klass: str | None = None, day: str | None = None,
          demo: bool = False, hotspot: str | None = None) -> dict:
    """错题明细（按题聚合：错的人数、错误率、涉及班级、名单）。

    ``hotspot``：按能力热点过滤；module → 原始 label 展开后只保留该热点的失分点。
    """
    f = _filter(klass, day, demo)
    d = db()
    rows = d.wrong_items(f["demo"], f["klass"], f["day"],
                         labels=_hotspot_labels(d, hotspot),
                         include_archive=bool(hotspot))
    last = d.last_attempt(f["demo"], f["klass"], f["day"],
                          include_archive=bool(hotspot))

    # 这题有多少人交过（分母）：last_attempt 是"每人每题的最后一次提交"，
    # 条目数就是人数。
    attempts_by_qid = {}
    for (kk, stu, qq) in last:
        attempts_by_qid[qq] = attempts_by_qid.get(qq, 0) + 1

    # 按题聚合
    by_qid = {}
    # ★ 7.1.0：末尾可能多出 (rid, prop)，用 *_rest 吃住，12/14 元都兼容
    for (ts, k, stu, qid, subj, title, sub, sub_text, label,
         sc, tt, sec, *_rest) in rows:
        g = by_qid.get(qid)
        if g is None:
            g = by_qid[qid] = {
                "qid": qid, "subject": subj or "", "title": title or "",
                "errors": 0, "students": {}, "klasses": {},
                "subs": {}, "fixed": set(),
            }
        g["errors"] += 1
        # ★ 认人不认机：同一题可能被不同班同名的人做过 → 用 (班级,姓名) 区分
        g["students"][(k, stu)] = g["students"].get((k, stu), 0) + 1
        g["klasses"][k] = g["klasses"].get(k, 0) + 1
        sk = g["subs"].setdefault(str(sub), {"sub": sub, "text": sub_text,
                                             "errors": 0, "label": label})
        sk["errors"] += 1
        # ★ 已经改对的人不算"还错着"（3.x：错题本上"还不会"和"已经改对了"
        #   必须分开看，否则老师会把早就改对的人再讲一遍）
        la = last.get((k, stu, qid))
        if la and la[1] and la[0] >= la[1] - 1e-6:
            g["fixed"].add((k, stu))

    out = []
    for qid, g in by_qid.items():
        attempts = attempts_by_qid.get(qid, 0)
        # 错误人数 = 有失分**且还没改对**的学生数
        wrong_students = [p for p in g["students"] if p not in g["fixed"]]
        names = sorted(g["students"].items(), key=lambda r: -r[1])
        out.append({
            "qid": qid,
            "subject": g["subject"],
            "title": g["title"],
            # 失分点总数（不是人数）
            "errors": g["errors"],
            # 错误人数（还没改对的）
            "students": len(wrong_students),
            # 已改对的人数
            "fixed": len(g["fixed"]),
            # 作答人次（分母）
            "attempts": attempts,
            "rate": (len(wrong_students) / attempts) if attempts else 0.0,
            "klasses": sorted(g["klasses"].items(), key=lambda r: -r[1]),
            "subs": sorted(g["subs"].values(), key=lambda r: -r["errors"]),
            "names": [{"klass": k, "student": n, "errors": c,
                       "fixed": (k, n) in g["fixed"]}
                      for (k, n), c in names],
        })
    # 排序：错的人多的排前面；一样多时看错误率
    out.sort(key=lambda r: (-r["students"], -r["rate"]))
    return {"ok": True, "data": {"items": out, "detail": len(rows)}}
def _classroom_dir() -> Path:
    """课堂归档的**唯一固定文件夹**：教师端安装目录下的「课堂记录」。

    4.3.1 起下课归档的两项数据（课堂扣分 / 成绩归档）都落在这里，
    老师要交给班主任 / 德育处时，进安装目录一眼就能找到，不用记
    %LOCALAPPDATA% 那串路径。安装目录不可写时才退回教师数据目录。
    """
    import sys

    cands = []
    try:
        if getattr(sys, "frozen", False):
            cands.append(Path(sys.executable).parent / "课堂记录")
        else:
            cands.append(Path(__file__).resolve().parents[2] / "课堂记录")
    except Exception:
        pass
    try:
        from src.teacher import paths as tpaths
        cands.append(tpaths.user_dir() / "课堂记录")
    except Exception:
        pass
    for d in cands:
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".w"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return d
        except Exception:
            continue
    return Path(".")


def _safe_name(text: str) -> str:
    bad = '\\/:*?"<>|'
    out = "".join("_" if c in bad else c for c in str(text or ""))
    return (out.strip() or "未命名")[:40]


def _safe_file(name: str) -> str:
    """整文件名清洗：保留扩展名，不按 40 字截断（长班级名 + 机号会超）。"""
    bad = '\\/:*?"<>|'
    return ("".join("_" if c in bad else c for c in str(name or ""))
            .strip()[:120] or "错题清单.txt")


def _period_name(label: str) -> str:
    """节次 → 文件名里的一段。填「3」和「第3节」归一成同一个名字。"""
    s = str(label or "").strip()
    if not s:
        return "未填节次"
    if re.fullmatch(r"\d+", s):
        return "第%s节" % s
    return _safe_name(s)


def _classroom_stem(info: dict, klass: str, ts: int) -> str:
    """文件名主干：``时间_班级_节次``（时间取**上课当天**）。"""
    started = int(info.get("started_at") or ts)
    day = time.strftime("%Y%m%d", time.localtime(started))
    return "%s_%s_%s" % (day, _safe_name(klass or "未选班级"),
                         _period_name(info.get("label") or ""))


def _next_classroom_seq(folder: Path, stem: str) -> int:
    """同一天 / 同班 / 同节次再下课一次时的**序号**（不覆盖上一次）。

    直接看文件夹里已有文件的最大序号：不额外维护计数器，老师手工删掉
    某个文件也不会导致编号错乱或重复覆盖。
    """
    pat = re.compile(r"^%s_(\d+)_" % re.escape(stem))
    mx = 0
    try:
        # ★ 4.3.3 错题清单是 .txt：也要算进序号，否则「课中手动导过一次」
        #   和下课自动那份会拿到同一个序号、同名文件互相覆盖。
        for ext in ("*.json", "*.txt"):
            for p in folder.glob(ext):
                m = pat.match(p.name)
                if m:
                    mx = max(mx, int(m.group(1)))
    except Exception:
        pass
    return mx + 1


# ------------------------------------------------------------------ 错题清单 4.3.3
#
# 三处共用一份快照：错题页「按人」Tab、手动导出、下课自动归档。
# 口径：课中由 classroom_scope() 锁「本班 + 上课之后」；没上课时按当前筛选，
# 并在文件头明写「按当前筛选（未上课）」，绝不假装是本堂数据。
# 只出 .txt（UTF-8 带 BOM，记事本直接开不乱码），**任何文件都不写学生姓名**：
# 全班讲义不点名，每人一份按机号命名与抬头，学生凭机号认领。

def _hotspot_labels(d, hotspot):
    """能力热点 → 原始考点标签集合。

    学情的「热点」是 kpoint_map 里的 module；错题明细记的是官方 rule_cmnt
    （label）。必须先把 module 展开成它名下所有 label，否则按热点筛选会永远 0 条。
    没被映射过的热点，自己就是 label。
    """
    h = (hotspot or "").strip()
    if not h:
        return None
    try:
        rows = d.q.execute(
            "SELECT label FROM kpoint_map WHERE enabled=1 AND module=?",
            (h,)).fetchall()
        labels = {str(r[0]).strip() for r in rows if r and str(r[0]).strip()}
    except Exception:
        labels = set()
    labels.add(h)
    return labels


def _wrong_person_map(f, labels=None, include_archive=False):
    """``{(班级,姓名): {题号: {qid,subject,title,subs:{失分点:次数}}}}``。

    只保留**还没改对**的题；失分点按人聚合，供「每人一份」写出「你错在哪」。
    """
    d = db()
    out = {}
    try:
        rows = d.wrong_items(f["demo"], f["klass"], f["day"], labels=labels,
                             include_archive=include_archive)
        last = d.last_attempt(f["demo"], f["klass"], f["day"],
                              include_archive=include_archive)
    except Exception:
        return out
    for (ts, k, stu, qid, subj, title, sub, sub_text, label,
         sc, tt, sec, *_rest) in rows:
        qs = out.setdefault((k or "", stu or ""), {})
        q = qs.setdefault(qid, {
            "qid": qid, "subject": subj or "", "title": title or "",
            "subs": {},
        })
        lab = str(label or sub_text or sub or "").strip()
        if lab:
            q["subs"][lab] = q["subs"].get(lab, 0) + 1
    for key, qs in out.items():
        for qid in list(qs):
            la = last.get((key[0], key[1], qid))
            if la and la[1] and la[0] >= la[1] - 1e-6:
                qs.pop(qid, None)      # 已经重做满分，不用再发给他复习
    return out


def _wrong_snapshot(f=None, hotspot=None):
    """一次算齐全班讲义 / 按人视图 / 未达标名单所需的数据。"""
    d = db()
    f = f or _filter(None, None, False)
    labels = _hotspot_labels(d, hotspot)
    sk, since = d.classroom_scope()
    try:
        items = wrong(klass=f["klass"], day=f["day"],
                      demo=f["demo"], hotspot=hotspot)["data"]["items"]
    except Exception:
        items = []
    pmap = _wrong_person_map(f, labels=labels,
                             include_archive=bool(hotspot))
    try:
        people = d.roster(sk, since, f["klass"], f["day"])
    except Exception:
        people = []
    g = d.goal_state()
    unsigned = d.unsigned_seats(sk, since) if since else []
    # 每人挂上他自己的错题（含失分点），并按未达标状况排序：零作答 > 未达标 > 达标
    by_qid = {it["qid"]: it for it in items}
    for p in people:
        qs = pmap.get((p["klass"], p["student"]), {})
        detail = []
        for qid, q in qs.items():
            it = by_qid.get(qid) or {}
            detail.append({
                "qid": qid, "subject": q["subject"], "title": q["title"],
                "rate": float(it.get("rate") or 0),
                "subs": sorted(q["subs"].items(), key=lambda r: -r[1])[:4],
            })
        detail.sort(key=lambda r: -r["rate"])
        p["wrongs"] = detail
        p["wrongCount"] = len(detail)
        p["lost"] = sum(len(d["subs"]) for d in detail)
    people.sort(key=lambda p: (
        0 if p["level"] == "zero" else 1 if p["level"] == "below" else 2,
        p["seat"] if p["seat"] is not None else 999))
    return {
        "items": items,
        "people": people,
        "scope": {
            "inClass": bool(since),
            "klass": sk or f["klass"] or "",
            "goal": g["goal"], "auto": g["auto"],
            "assignCount": g["assignCount"],
            "unsigned": unsigned,
            "below": d.below_goal_list(people) if since else [],
        },
    }


def _pending_items(snap):
    """清单里该出现的题：至少还有一个学生没改对。

    ★ 2026-12-18（数据清洗时发现）：``items`` 包含"全班都已改对"的题
      （``students == 0``），原先整份塞进讲义，一份 24 题的清单里能有 14 道
      谁都不需要再看 —— 发到班级群等于让学生白复习一半。
      屏幕上的错题页有「只看未改对」开关挡着，导出这一路没有，所以在这里收口。
    """
    return [it for it in snap["items"] if int(it.get("students") or 0) > 0]


def _txt_class_handout(snap, klass, label, start_txt, scope_txt):
    """① 全班讲义：按题、不点名，可直接整份发班级群。"""
    items = _pending_items(snap)
    L = [
        "%s · %s · %s错题清单" % (klass or "全部班级", label or "本节课", "本堂"),
        "上课时间：%s" % start_txt,
        "范围：%s　　共 %d 道题有失分" % (scope_txt, len(items)),
        "（按错的人数从多到少排，供课后复习）",
        "",
        "─" * 32,
    ]
    for i, it in enumerate(items, 1):
        L.append("%d. 题 %s　%s · %s" % (
            i, it["qid"], it["subject"] or "综合", it["title"] or "（无题面标题）"))
        L.append("   错误率 %d%%　%d 人错 / %d 人次" % (
            round(float(it["rate"]) * 100), it["students"], it["attempts"]))
        subs = it.get("subs") or []
        if subs:
            L.append("   高频失分点：" + "、".join(
                "%s（%d）" % (str(s.get("label") or s.get("text") or s.get("sub")),
                             int(s.get("errors") or 0)) for s in subs[:4]))
        L.append("   → 回学生端重做本题，做到满分再继续")
        L.append("")
    L.append("─" * 32)
    L.append("本清单不含姓名，可整份发班级群。")
    return "\r\n".join(L) + "\r\n"


def _txt_person(p, snap, klass, label, start_txt):
    """② 每人一份：按机号，只列他自己还没改对的题与失分点。"""
    seat = ("%02d" % p["seat"]) if p["seat"] else "未知"
    goal = p["goal"] or 0
    L = [
        "机号 %s · 本堂课后复习清单" % seat,
        "%s · %s　%s" % (klass or "全部班级", label or "本节课", start_txt),
        "你本堂有 %d 道题需要重做%s" % (
            p["wrongCount"], "（本堂共 %d 题）" % goal if goal else ""),
        "",
        "─" * 32,
    ]
    if not p["wrongs"]:
        # 一题没做 / 做得太少的学生也要拿到一张纸：上面没有错题可列，
        # 但「本堂做了几题、差多少」正是他课后最该知道的一句话。
        L.append("本堂没有留下错题记录。")
        L.append("")
    for i, q in enumerate(p["wrongs"], 1):
        L.append("%d. 题 %s　%s · %s" % (
            i, q["qid"], q["subject"] or "综合", q["title"] or "（无题面标题）"))
        if q["subs"]:
            L.append("   你错在：" + "、".join(s[0] for s in q["subs"]))
        L.append("   全班 %d%% 的同学也错在这道题" % round(q["rate"] * 100))
        L.append("")
    L.append("─" * 32)
    if goal:
        L.append("本堂作答 %d / %d 题，%s。" % (
            p["answered"], goal,
            "未达到本堂要求，请先把上面各题重做到满分"
            if p["level"] in ("zero", "below") else "已达到本堂要求"))
    L.append("文件不带姓名，按机号认领。")
    return "\r\n".join(L) + "\r\n"


def _write_wrong_txt(snap, mode="class", folder=None, stamp=None,
                     klass="", label="", start_txt="", scope_txt=""):
    """把快照写成 TXT。返回 (文件路径列表, 讲义份数, 每人份数)。

    ``mode``: class 全班讲义 / each 每人一份 / both 两份都要。
    **本堂一道错题都没有时全班讲义不写空文件**（每人一份更不会写）。
    """
    folder = Path(str(folder or _classroom_dir()))
    stamp = str(stamp or "错题清单")
    files = []
    n_class = n_each = 0
    items = _pending_items(snap)
    if mode in ("class", "both") and items:
        f = folder / _safe_file("%s_错题清单.txt" % stamp)
        f.write_text(_txt_class_handout(snap, klass, label, start_txt, scope_txt),
                     encoding="utf-8-sig")
        files.append(str(f))
        n_class = 1
    if mode in ("each", "both"):
        for p in snap["people"]:
            # 达标且没错题的人不给空清单；**未达标但没错题的人一定要给** ——
            # 一题不做 / 做得太少正是这次要解决的问题，纸上要写明差多少。
            if not p["wrongs"] and p["level"] == "ok":
                continue
            seat = ("%02d" % p["seat"]) if p["seat"] else "未知"
            f = folder / _safe_file("%s_错题清单_机号%s.txt" % (stamp, seat))
            f.write_text(_txt_person(p, snap, klass, label, start_txt),
                         encoding="utf-8-sig")
            files.append(str(f))
            n_each += 1
    return files, n_class, n_each


@router.get("/wrong/by_student", response_model=None)
def wrong_by_student(klass: str | None = None, day: str | None = None,
                     demo: bool = False, hotspot: str | None = None) -> dict:
    """按人视图：在座名单 + 每人错题 + 本堂作答 / 达标线 / 未签到机位。

    分母来自 ``seen``（不评分也在），分子来自 ``reports``（只认自主评分）；
    零作答的人会排在最上面，不会被「没有错题」悄悄过滤掉。
    """
    try:
        snap = _wrong_snapshot(_filter(klass, day, demo), hotspot=hotspot)
    except Exception as e:                                   # noqa: BLE001
        return _fail("WRONG_BY_STUDENT", "读不到按人错题：%s" % e)
    return {"ok": True, "data": {
        "items": snap["items"], "people": snap["people"],
        "scope": snap["scope"],
    }}


@router.post("/wrong/export", response_model=None)
def wrong_export(body: dict) -> dict:
    """手动导出本堂错题（纯 TXT）。body: ``{mode: class|each|both}``。"""
    mode = str(body.get("mode") or "class").strip()
    if mode not in ("class", "each", "both"):
        return _fail("BAD_MODE", "mode 只能是 class / each / both。")
    hotspot = str(body.get("hotspot") or "").strip()
    d = db()
    info = d.session()
    sk, since = d.classroom_scope()
    ts = int(time.time())
    folder = _classroom_dir()
    if since:
        stem = _classroom_stem(info, sk or "未选班级", ts)
        session_klass = sk or ""
        label = info.get("label") or ""
        start_txt = time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(int(info.get("started_at") or ts)))
        scope_txt = "本班本堂课"
    else:
        stem = "%s_%s_按当前筛选" % (
            time.strftime("%Y%m%d", time.localtime(ts)),
            _safe_name(sk or "全部班级"))
        session_klass = sk or ""
        label = ""
        start_txt = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
        scope_txt = "按当前筛选（未上课）"
    seq = _next_classroom_seq(folder, stem)
    stamp = "%s_%02d" % (stem, seq)
    try:
        if hotspot:
            # 从学情页带热点来导出时，导出的内容必须和页面看到的筛选一致，
            # 不能悄悄退回「全班全部错题」。
            f = _filter(body.get("klass"), body.get("day"), bool(body.get("demo")))
            snap = _wrong_snapshot(f, hotspot=hotspot)
        else:
            snap = _wrong_snapshot(_filter(None, None, False))
        files, nc, ne = _write_wrong_txt(
            snap, mode, folder=folder, stamp=stamp,
            klass=session_klass, label=label,
            start_txt=start_txt, scope_txt=scope_txt)
    except Exception as e:                                   # noqa: BLE001
        return _fail("EXPORT_FAIL", "写错题清单失败：%s" % e)
    if not files:
        return {"ok": True, "data": {
            "files": [], "folder": str(folder), "stamp": stamp, "count": 0,
            "message": "本堂还没有错题，没有生成文件。",
        }}
    return {"ok": True, "data": {
        "files": files, "folder": str(folder), "stamp": stamp,
        "count": len(files), "classFiles": nc, "personFiles": ne,
        "message": "已导出 %d 份错题清单（%s）到「课堂记录」：%s" % (
            len(files), scope_txt, stamp),
    }}
