# -*- coding: utf-8 -*-
"""教师端集中判分（5.2.0）。

学生端只上传答案快照；题库、评分规则、算子全在教师端。
判分目录严格按 src/deploy.py 的语义重建：
    素材包 → deploy_hints（空目录 / 被移走对象的初始态）→ 学生快照差异
最后调用同一个 grade_question / report_dict，保证远程判分与开发期本地对拍一致。
"""
import base64
import io
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

from src import contentpack

GRADER_VERSION = "teacher-central/5.2.0"
_lock = threading.Lock()

# ★ 2026-12-10 事故修复：判分**必须有上限**。
#   原来每份快照就开一条裸线程，全班同时交卷 = 几十条线程一起抢 teacher.db
#   的写锁 + 一起开 Office 自动化，轻则判分全失败，重则把内核拖到不再应答。
#   改用固定线程池：排队的人只是等，不会把库和 CPU 打穿。
GRADE_WORKERS = max(1, int(os.environ.get("XK_GRADE_WORKERS", "3") or 3))
QUEUE_MAX = max(8, int(os.environ.get("XK_GRADE_QUEUE_MAX", "400") or 400))

_POOL = None
_POOL_LOCK = threading.Lock()
_STATS = {"queued": 0, "running": 0, "done": 0, "failed": 0, "rejected": 0}
_STATS_LOCK = threading.Lock()


def _pool():
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _POOL = ThreadPoolExecutor(max_workers=GRADE_WORKERS,
                                       thread_name_prefix="xk-grade")
        return _POOL


def queue_depth() -> int:
    with _STATS_LOCK:
        return int(_STATS["queued"])


def stats() -> dict:
    with _STATS_LOCK:
        d = dict(_STATS)
    d["workers"] = GRADE_WORKERS
    d["queue_max"] = QUEUE_MAX
    return d


def _db():
    # ★ 进程内单例：原来每次判分都新建一条写连接（见 src/teacher/db.py shared()）
    from src.teacher import db as tdb
    return tdb.shared()


def _parts(rel: str):
    return [p for p in contentpack.safe_rel(rel).replace("\\", "/").split("/") if p]


def _write_objects(root: Path, hints: dict) -> None:
    for rel in (hints or {}).get("rule_dirs") or []:
        (root.joinpath(*_parts(rel))).mkdir(parents=True, exist_ok=True)
    for obj in (hints or {}).get("initial_objects") or []:
        rel = obj.get("path") if isinstance(obj, dict) else obj
        kind = (obj.get("kind") if isinstance(obj, dict) else "file") or "file"
        if not rel:
            continue
        p = root.joinpath(*_parts(rel))
        if p.exists():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        if kind == "dir":
            p.mkdir(parents=True, exist_ok=True)
        else:
            p.write_bytes(b"")


def _apply_snapshot(root: Path, snap: dict) -> None:
    for f in snap.get("files") or []:
        rel = f.get("path") or ""
        if not rel:
            continue
        p = root.joinpath(*_parts(rel))
        if f.get("op") == "delete":
            if p.is_file():
                p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        data = base64.b64decode(str(f.get("content_b64") or ""))
        p.write_bytes(data)
    for d in snap.get("dirs") or []:
        rel = d.get("path") or ""
        if not rel:
            continue
        p = root.joinpath(*_parts(rel))
        if d.get("op") == "delete":
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
        else:
            p.mkdir(parents=True, exist_ok=True)


def _extract(zip_bytes: bytes, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        for name in z.namelist():
            target = dst / name
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(name))


def grade_now(snap: dict) -> dict:
    """同步执行一次判分（测试/对拍也用它）。"""
    from .. import content_service as cs
    from .report import report_dict
    from src import bank as bank_mod
    from src import report_view
    from src.checker import grade_question

    # ★ 集中判分必须先把本机题库解析进内存：checker.grade_question 依赖
    #   bank.bankdata_obj()，本地判分是 get_question() 顺带载入的，远程路径
    #   没有这一步，Office 题会一律报「题库未载入，无法判分」。
    if bank_mod.bankdata_obj() is None:
        bank_mod.load_all()

    attempt_id = str(snap.get("attempt_id") or "")
    if not re.match(r"^[0-9a-f]{32}$", attempt_id):
        raise ValueError("非法 attempt_id")

    qid = int(snap.get("qid") or 0)
    version = str(snap.get("bank_version") or cs.STATE.version or "")
    if version != cs.STATE.version:
        raise RuntimeError("题库版本已变化，请在学生端重新拉题后再评分")

    priv = (cs.STATE.root / version / "question_private.json")
    public = cs.STATE.public.get(str(qid))
    if not priv.is_file() or not public:
        raise RuntimeError("教师端内容缺题：%s" % qid)
    all_priv = json.loads(priv.read_text(encoding="utf-8"))
    item = all_priv.get(str(qid))
    if not item:
        raise RuntimeError("私有规则不存在：%s" % qid)
    q = item["question"]

    import tempfile
    td = Path(tempfile.mkdtemp(prefix="xk-grade-"))
    try:
        judge_root = td / "judge"
        original_root = td / "original"
        pkg_hash = public.get("asset_pkg_hash") or ""
        zip_bytes = b""
        if pkg_hash:
            zp = cs.STATE.root / version / "assets" / (pkg_hash + ".zip")
            if not zp.is_file():
                raise RuntimeError("素材包不存在：%s" % pkg_hash)
            zip_bytes = zp.read_bytes()
            _extract(zip_bytes, judge_root)
            _extract(zip_bytes, original_root)

        hints = public.get("deploy_hints") or {}
        _write_objects(judge_root, hints)
        _write_objects(original_root, hints)
        _apply_snapshot(judge_root, snap)

        # ★ 题库里选择题的 type 是 "choice"（老数据才写 single/judge）。
        #   原来只判 single/judge → choice 掉进 Office 分支，报告里还会缺
        #   choice 字段，学生端显示"回答错误、正确答案—"（选什么都错的样子）。
        if q.get("type") in ("choice", "single", "judge"):
            target = original = None
            root_arg = None
        elif q.get("type") in ("win", "net"):
            # ★ 必须把「题库原始素材目录」传给 ruleengine：
            #   _in_original() 靠它判断"宽匹配命中的候选是不是素材里本来就有"。
            #   620001 复制题如果不传，源文件还在会被当成"已复制到目标"白送 5 分。
            target = None
            ex = str(public.get("exam_dir") or "")
            original = (original_root / ex) if ex else original_root
            root_arg = str(judge_root)
        else:
            exam = str(public.get("exam_dir") or "")
            tgt = str(public.get("target") or "")
            target = (judge_root / exam / tgt) if tgt else None
            orig = (original_root / exam / tgt) if tgt else None
            original = orig if orig and orig.exists() else None
            root_arg = None

        rep = grade_question(q, str(target) if target else None,
                             str(original) if original else None,
                             root=root_arg, selected=str(snap.get("answer") or ""))
        out = report_dict(rep, q, str(snap.get("answer") or ""))

        # 用时：教师端收到快照的时间 - 学生端本地生成时间，仅用于展示/排名
        seconds = None
        try:
            seconds = max(0, int(time.time() - float(snap.get("client_ts") or time.time())))
        except Exception:
            seconds = None
        if seconds is not None:
            out["seconds"] = seconds
            from src import timer as tmod
            out["timeText"] = tmod.fmt(seconds)
            full = out["total"] > 0 and out["got"] >= out["total"] - 1e-6
            out["result"] = tmod.result_text(seconds, full)

        failed, failed_items = report_view.failed_of(rep)
        return {
            "report": out,
            "failed_ops": failed,
            "failed_items": failed_items,
            "qtitle": report_view.qtitle(q),
        }
    finally:
        shutil.rmtree(td, ignore_errors=True)


def type_enabled(snap: dict) -> bool:
    """题型灰度门禁：服务端拒绝未开放题型的评分请求。"""
    from .. import content_service as cs
    qtype = str(snap.get("type") or "")
    qid = int(snap.get("qid") or 0)
    pub = cs.STATE.public.get(str(qid))
    if pub:
        qtype = str(pub.get("type") or qtype)
    # ★ 兼容旧配置：题库/题面写 choice，旧白名单可能还是 single/judge。
    #   两者任一开放都视为选择题可判，避免 282 道题被误杀。
    if qtype in ("single", "judge"):
        return ("choice" in cs.STATE.enabled_types
                or qtype in cs.STATE.enabled_types)
    return bool(qtype) and qtype in cs.STATE.enabled_types


def enqueue(snap: dict) -> bool:
    """登记 attempt 并后台判分；重复 attempt_id 不会重复入库。"""
    d = _db()
    aid = str(snap.get("attempt_id") or "")
    if not d.attempt_new(aid, snap.get("qid") or 0,
                         snap.get("klass") or "", snap.get("student") or "",
                         snap.get("bank_version") or ""):
        return False

    with _STATS_LOCK:
        _STATS["queued"] += 1
    try:
        _pool().submit(_run_one, d, aid, snap)
    except Exception as e:  # noqa: BLE001  线程池已关/提交失败
        with _STATS_LOCK:
            _STATS["queued"] = max(0, _STATS["queued"] - 1)
            _STATS["rejected"] += 1
        _diag("grade_submit_failed", "attempt=%s err=%r" % (aid, e))
        try:
            d.attempt_failed(aid, "判分提交失败：%s" % e)
        except Exception:  # noqa: BLE001
            pass
        return False
    return True


def _run_one(d, aid: str, snap: dict) -> None:
    """线程池里的单份判分：全程只碰**同一条共享连接**，且每条写入都自动回滚。"""
    with _STATS_LOCK:
        _STATS["queued"] = max(0, _STATS["queued"] - 1)
        _STATS["running"] += 1
    ok = False
    try:
        result = grade_now(snap)
        report = result["report"]
        d.report_detail_save(aid, report, result["failed_ops"],
                             result["failed_items"], GRADER_VERSION)
        d.attempt_done(aid, report.get("got") or 0, report.get("total") or 0,
                       report.get("error") or "")
        # 摘要进 reports，保证现有统计页口径不变；rid = attempt_id 幂等
        d.add({
            "rid": aid,
            "klass": snap.get("klass") or "",
            "student": snap.get("student") or "",
            "host": snap.get("host") or "",
            "qid": snap.get("qid"),
            "subject": report.get("subject") or "",
            "score": report.get("got") or 0,
            "total": report.get("total") or 0,
            "seconds": report.get("seconds"),
            "failed_ops": result["failed_ops"],
            "failed_items": result["failed_items"],
            "qtitle": result["qtitle"],
            "ts": int(snap.get("client_ts") or time.time()),
        })
        ok = True
    except Exception as e:  # noqa: BLE001
        try:
            d.attempt_failed(aid, "%s: %s" % (type(e).__name__, e))
        except Exception:  # noqa: BLE001
            pass
        _diag("grade_failed", "attempt=%s err=%r" % (aid, e))
    finally:
        with _STATS_LOCK:
            _STATS["running"] = max(0, _STATS["running"] - 1)
            _STATS["done" if ok else "failed"] += 1


def _diag(tag: str, msg: str) -> None:
    try:
        from src import diaglog
        diaglog.log(tag, msg)
    except Exception:  # noqa: BLE001
        pass
    return True
