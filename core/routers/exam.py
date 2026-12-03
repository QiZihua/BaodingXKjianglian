# -*- coding: utf-8 -*-
"""发卷 / 打开 / 重置 / 判分 / 成绩记录。

判分走任务化：POST 立刻返回 taskId，前端轮询 /api/tasks/{id}。
理由见 core/tasks.py 顶部——不是所有"快"都值得牺牲可观测性，
判分要 1~3 秒，同步 HTTP 会让前端只能转圈、也挡不住用户连点。
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import tasks as task_mod
from ..schemas import ApiOk
from ..services import exam as svc
from ..services import remote_exam as remote_svc

router = APIRouter(prefix="/api", tags=["exam"])


def _svc():
    """5.2.0 全量迁移：教师端在线时学生端走远程瘦壳链路，否则本地（开发/讲题）。"""
    return remote_svc if remote_svc.enabled() else svc


class QidBody(BaseModel):
    qid: int
    # 选择题 / 判断题：学生选的选项代号（A/B/C/D 或 YES/NO）。
    # 实操题不用这个字段（答案在文档里），传了也忽略。
    answer: str | None = None


@router.post("/exam/open", response_model=ApiOk)
def open_question(body: QidBody) -> dict:
    """发卷 + 打开素材（**任务化**，E02）。

    ★ 为什么不用同步：发卷要把整套素材拷到练习盘，Office 题几十 MB，
      同步 HTTP 会让界面一直转圈，还会挡住用户连点。
      和判分一样：立刻返回 taskId，前端轮询 /api/tasks/{id}（或收 WS 进度事件）。
    """
    active = _svc()
    try:
        if active is remote_svc:
            remote_svc.question(body.qid)
        else:
            svc._q(body.qid)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    t = task_mod.TASKS.submit(
        "open", lambda task: active.open_question(body.qid, task))
    return {"ok": True, "data": t.dump()}


@router.post("/exam/reset", response_model=ApiOk)
def reset_question(body: QidBody) -> dict:
    try:
        return {"ok": True, "data": _svc().reset_question(body.qid)}
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/exam/grade", response_model=ApiOk)
def grade(body: QidBody) -> dict:
    active = _svc()
    try:
        if active is remote_svc:
            remote_svc.question(body.qid)
        else:
            svc._q(body.qid)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    t = task_mod.TASKS.submit(
        "grade", lambda task: active.run_grade(body.qid, task, body.answer or ""))
    return {"ok": True, "data": t.dump()}


@router.get("/tasks/{task_id}", response_model=ApiOk)
def task(task_id: str) -> dict:
    t = task_mod.TASKS.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return {"ok": True, "data": t.dump()}


@router.get("/records", response_model=ApiOk)
def records(limit: int = 8) -> dict:
    return {"ok": True, "data": svc.recent_records(max(1, min(50, limit)))}


@router.post("/exam/export", response_model=ApiOk)
def export_records() -> dict:
    """离线版「导出本机成绩」：返回成绩包 JSON，由前端打包成文件下载。

    全程本机、不联网、不需要身份；格式与教师端导入接口互认。
    """
    from src import store
    return {"ok": True, "data": store.export_data()}
