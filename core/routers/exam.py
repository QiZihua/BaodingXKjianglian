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

router = APIRouter(prefix="/api", tags=["exam"])

# ★ 5.4.0 架构回归：判分回到**学生端本机**。
#   5.2.0 曾把判分整体搬到教师端（远程瘦壳 + 集中判分），2026-12-10 课堂上
#   出现「全班同时评分 → teacher.db 写锁被钉死 → 不能评分/不能结束下发」的
#   恶性故障。根因是判分集中：20 台机同时挤一条写库连接。
#   本机判分把负载摊回各学生机，结构性消除该故障，且与教师端集中判分
#   用的是同一套 src.checker 算子，口径天然一致。
#   题库同样回到本机（安装目录的「题库」），不再向教师端拉索引。


class QidBody(BaseModel):
    qid: int
    # 选择题 / 判断题：学生选的选项代号（A/B/C/D 或 YES/NO）。
    # 实操题不用这个字段（答案在文档里），传了也忽略。
    answer: str | None = None
    # 学生本题是否已打开过操作提示卡：用过提示则不触发彩蛋、教师端不给星。
    used_hint: bool = False


@router.post("/exam/open", response_model=ApiOk)
def open_question(body: QidBody) -> dict:
    """发卷 + 打开素材（**任务化**，E02）。

    ★ 为什么不用同步：发卷要把整套素材拷到练习盘，Office 题几十 MB，
      同步 HTTP 会让界面一直转圈，还会挡住用户连点。
      和判分一样：立刻返回 taskId，前端轮询 /api/tasks/{id}（或收 WS 进度事件）。
    """
    active = svc
    try:
        svc._q(body.qid)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    t = task_mod.TASKS.submit(
        "open", lambda task: active.open_question(body.qid, task))
    return {"ok": True, "data": t.dump()}


@router.post("/exam/reset", response_model=ApiOk)
def reset_question(body: QidBody) -> dict:
    try:
        return {"ok": True, "data": svc.reset_question(body.qid)}
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:  # noqa: BLE001
        # ★ 目录被 Office 占用、题库缺素材这类是**可读的业务错误**，必须原样给前端。
        #   以前只接 LookupError，RuntimeError 会变成 500「内核处理出错，请把这一句
        #   反馈给开发者：RuntimeError」—— 学生看不懂，也定位不到该关哪个文档。
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/exam/grade", response_model=ApiOk)
def grade(body: QidBody) -> dict:
    active = svc
    try:
        svc._q(body.qid)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    t = task_mod.TASKS.submit(
        "grade", lambda task: active.run_grade(
            body.qid, task, body.answer or "", body.used_hint))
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


@router.get("/records/wrong", response_model=ApiOk)
def records_wrong(limit: int = 200) -> dict:
    """错题本（7.0 离线版「基础闭环」的一项）。

    口径：历史最高得分率 < 100% 的题，做到过满分就自动离开。
    只读本机 records.db，不联网、不需要身份。
    """
    return {"ok": True, "data": svc.wrong_book(max(1, min(500, limit)))}


@router.post("/exam/export", response_model=ApiOk)
def export_records() -> dict:
    """离线版「导出本机成绩」：返回成绩包 JSON，由前端打包成文件下载。

    全程本机、不联网、不需要身份；格式与教师端导入接口互认。
    """
    from src import store
    return {"ok": True, "data": store.export_data()}
