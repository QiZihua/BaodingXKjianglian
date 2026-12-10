# -*- coding: utf-8 -*-
"""学生端远程发卷 / 判分编排（5.2.0 全量迁移）。

瘦壳学生端不含题库、不含评分算子，所以 `/api/exam/open` 与 `/api/exam/grade`
不能再走 `services/exam.py` 的本地链路。这里把三步串起来：

    教师端内容服务拉素材 → 本地文件桥解压到练习盘 → 做题后上传差异快照
    → 轮询教师端集中判分 → 把 GradeReport 原样交还前端

对外函数签名与 `services/exam.py` 一致，路由层只做一次分流，前端无需改调用方式。
选择题没有练习盘目录，直接把所选代号塞进快照，仍由教师端判分。
"""
import base64
import os
import sys
import time
import uuid
from pathlib import Path

from .. import remote_bank as rb
from ..routers import remote as bridge


def enabled() -> bool:
    """远程链路是否可用（教师端在线且已拿到 content token）。"""
    try:
        return bool(rb.status().get("enabled"))
    except Exception:  # noqa: BLE001
        return False


def status() -> dict:
    st = rb.status()
    return {
        "remote": bool(st.get("enabled")),
        "version": st.get("version") or "",
        "count": int(st.get("count") or 0),
        "host": st.get("host") or "",
        "error": st.get("error") or "",
    }


def _timer():
    from .exam import _timer as make_timer
    return make_timer()


def _identity() -> dict:
    from src import reporter
    return {
        "klass": reporter.klass() or "",
        "student": reporter.student_name() or "",
        "host": reporter.host_name() or "",
    }


def question(qid: int) -> dict:
    q = rb.question(int(qid))
    if not q:
        raise LookupError("远程题库里没有这道题：%s" % qid)
    return q


def _open_target(pub: dict, root: str) -> tuple:
    """把已落盘的素材真正打开（文件或文件夹）。

    与本地链路 ``deploy.open_target`` 对齐（5.2.0 之前这里只落盘、从不打开）：

    - Office（word/excel/ppt）：打开目标文档 ``Z:\\<题号>\\<exam_dir>\\<target>``；
    - Windows（win）：打开考场目录 ``Z:\\<题号>\\WINKT``（学生在里面跨目录操作）；
    - 因特网（net）：打开网页入口 ``Z:\\<题号>\\<target>``（远程瘦壳把素材摊平在
      题号目录下，浏览器打开 2601.html；答卷仍按题面存进 NET001）。

    返回 ``(ok, path)``；打开失败只返回失败，不抛异常（素材已就位，学生仍可在
    Z: 盘手动打开）。
    """
    qtype = str(pub.get("type") or "")
    base = Path(root)
    exam_dir = str(pub.get("exam_dir") or "")
    target = str(pub.get("target") or "")

    if qtype in ("word", "excel", "ppt") and target:
        p = base / exam_dir / target if exam_dir else base / target
    elif qtype == "net" and target:
        p = base / target
    elif qtype == "win":
        p = base / exam_dir if exam_dir else base
    else:
        p = base

    if not p.exists():
        return False, None
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # noqa: S606
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(p)])
        return True, str(p)
    except Exception:  # noqa: BLE001
        return False, str(p)


def open_question(qid: int, task=None) -> dict:
    pub = question(qid)
    qtype = str(pub.get("type") or "")

    if qtype == "choice":
        return {
            "qid": qid, "opened": False,
            "message": "选择题不需要打开素材，直接在题面里作答。",
            "target": None, "examDir": "",
        }

    pkg = str(pub.get("asset_pkg_hash") or "")
    if not pkg:
        raise RuntimeError("题面缺素材包哈希：%s" % qid)

    body = {
        "qid": qid,
        "code": pub.get("code") or qid,
        "type": qtype,
        "exam_dir": pub.get("exam_dir") or "",
        "answer_dir": pub.get("answer_dir") or "",
        "target": pub.get("target") or "",
        "deploy_hints": pub.get("deploy_hints") or {},
        "version": str(pub.get("bank_version") or rb.status().get("version") or ""),
    }

    # ★ 2026-12-09：同一份卷面（题库版本也没变）就只打开现有作答，
    #   不下载、不清空、不重扫基准。学生「评分后发现有错 → 再点打开本题」
    #   走的就是这条；以前这里会无条件重发，把刚做的成果清掉。
    if bridge.reusable(body):
        if task is not None:
            task.stage = "正在打开上次的作答"
        r = bridge.open_asset_impl(dict(body, reuse=True))
    else:
        if task is not None:
            task.stage = "正在从教师端下载素材"
        raw = rb.asset(pkg)
        if not raw:
            raise RuntimeError("素材下载失败：%s（教师端内容服务可能已断开）" % pkg[:16])

        if task is not None:
            task.stage = "正在把素材送到练习盘"
        r = bridge.open_asset_impl(dict(body, zip_b64=base64.b64encode(raw).decode("ascii")))

    # ★ 5.2.0 修复：素材落盘后必须真正打开（文件或文件夹），
    #   不能只返回 "opened: True"。打开成功才计时（与本地发卷同一口径）。
    if task is not None:
        task.stage = "正在打开素材"
    ok, opened_path = _open_target(pub, r.get("root") or "")

    if ok:
        try:
            _timer().start(qid)
        except Exception:  # noqa: BLE001
            pass

    if ok:
        message = ("已打开上次的作答，接着改就行，改完点评「评分上报」"
                   if r.get("reused") else "已用系统默认程序打开本题")
    else:
        message = "素材已就位，但自动打开失败，请到练习盘（Z:）手动打开"

    return {
        "qid": qid,
        "opened": bool(ok),
        "reused": bool(r.get("reused")),
        "message": message,
        "target": opened_path or r.get("target") or None,
        "examDir": str(r.get("root") or ""),
    }


def reset_question(qid: int) -> dict:
    """重置练习盘，并清掉本机该题成绩，题目树上的百分比要立刻消失。"""
    out = dict(bridge.reset_asset_impl(int(qid)) or {})
    try:
        from src import store
        cleared = int(store.clear_question(int(qid)) or 0)
    except Exception:
        cleared = 0
    try:
        from src import timer as _timer
        _timer.clear(int(qid))
    except Exception:
        pass
    out["qid"] = int(qid)
    out["cleared"] = cleared
    out["message"] = ("已重置本题作答与成绩，可重新作答。"
                      + ("（清除 %d 条记录）" % cleared if cleared else ""))
    return out


def _save_local_record(qid: int, pub: dict, rep: dict) -> None:
    """远程判分结果也要写本机 records，题目树成绩列才能保持/更新。"""
    try:
        from src import store
        total = float(rep.get("total") or 0)
        got = float(rep.get("got") or 0)
        detail = {
            "qtitle": str(pub.get("title") or pub.get("stem") or ""),
            "seconds": int(rep.get("seconds") or 0),
            "remote": True,
        }
        store.save(int(qid), str(rep.get("subject") or pub.get("type") or ""),
                   got, total, detail)
    except Exception as exc:  # noqa: BLE001  判分结果不能被写库失败影响
        import logging
        logging.getLogger("xk.remote").warning("local record save failed: %r", exc)


def run_grade(qid: int, task=None, answer: str = "") -> dict:
    pub = question(qid)
    qtype = str(pub.get("type") or "")
    version = str(pub.get("bank_version") or rb.status().get("version") or "")
    attempt_id = uuid.uuid4().hex

    if qtype == "choice":
        # 选择题没有练习盘目录，答案就是所选代号；仍走教师端判分。
        snap = {
            "attempt_id": attempt_id, "qid": qid, "bank_version": version,
            "files": [], "dirs": [], "answer": answer, "client_ts": time.time(),
        }
    else:
        if task is not None:
            task.stage = "正在生成答案快照"
        snap = bridge.snapshot_impl({
            "qid": qid,
            "code": pub.get("code") or qid,
            "type": qtype,
            "bank_version": version,
        })
        snap["answer"] = answer
        # ★ snapshot_impl 内部会重新生成 attempt_id（教师端按它登记判分任务），
        #   后续轮询必须用这个 ID，而不是外层自己造的那个 —— 否则 grade_status
        #   永远查不到（404）→ 操作题远程判分全部超时。
        attempt_id = str(snap.get("attempt_id") or attempt_id)

    snap.update(_identity())

    if task is not None:
        task.stage = "正在上传快照到教师端"
    up = rb.snapshot(snap)
    if not up:
        raise RuntimeError("快照上传失败：教师端内容服务暂时连不上")

    if task is not None:
        task.stage = "教师端正在判分"

    deadline = time.time() + 90
    while time.time() < deadline:
        st = rb.grade_status(attempt_id)
        if st:
            state = str(st.get("state") or "")
            if state == "done":
                rep = rb.grade_report(attempt_id)
                if rep:
                    _save_local_record(qid, pub, rep)
                    return rep
                raise RuntimeError("判分已完成但取不到报告")
            if state == "failed":
                raise RuntimeError(st.get("error") or "教师端判分失败")
        time.sleep(0.6)

    raise TimeoutError("判分超时，请稍后在成绩记录中查看")
