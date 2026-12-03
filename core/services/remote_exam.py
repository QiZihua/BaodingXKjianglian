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
import time
import uuid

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

    if task is not None:
        task.stage = "正在从教师端下载素材"
    raw = rb.asset(pkg)
    if not raw:
        raise RuntimeError("素材下载失败：%s（教师端内容服务可能已断开）" % pkg[:16])

    if task is not None:
        task.stage = "正在把素材送到练习盘"
    r = bridge.open_asset_impl({
        "qid": qid,
        "code": pub.get("code") or qid,
        "type": qtype,
        "exam_dir": pub.get("exam_dir") or "",
        "answer_dir": pub.get("answer_dir") or "",
        "target": pub.get("target") or "",
        "deploy_hints": pub.get("deploy_hints") or {},
        "zip_b64": base64.b64encode(raw).decode("ascii"),
    })

    # 与本地发卷同一口径：素材真的落盘后才开始计时（计时函数内部幂等）。
    try:
        _timer().start(qid)
    except Exception:  # noqa: BLE001
        pass

    return {
        "qid": qid,
        "opened": True,
        "message": "已用系统默认程序打开本题",
        "target": r.get("target") or None,
        "examDir": str(pub.get("exam_dir") or ""),
    }


def reset_question(qid: int) -> dict:
    return bridge.reset_asset_impl(int(qid))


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
                    return rep
                raise RuntimeError("判分已完成但取不到报告")
            if state == "failed":
                raise RuntimeError(st.get("error") or "教师端判分失败")
        time.sleep(0.6)

    raise TimeoutError("判分超时，请稍后在成绩记录中查看")
