# -*- coding: utf-8 -*-
"""长任务管理（判分、发卷这类会阻塞几秒的操作）。

为什么不用 FastAPI 的 BackgroundTasks：
    它没有"任务状态"这个概念，前端拿不到进度，也没法防重复提交。
    判分是 CPU + 文件 IO，并发高了反而慢，所以固定 2 个 worker。

任务 ID 用短随机串，前端轮询 /api/tasks/{id}（250ms）即可；
WS 推送留到有"真进度"的时候再做——现在判分是黑盒，硬造进度条是骗人。
"""
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

MAX_KEEP = 50          # 只保留最近 50 个任务，避免长期运行内存涨


class Task:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.state = "queued"          # queued / running / done / failed
        self._stage = "排队中"
        self.result: Any = None
        self.error: str = ""
        self.error_code = ""
        self.created = time.time()
        self.started = 0.0
        self.finished = 0.0

    @property
    def stage(self) -> str:
        return self._stage

    @stage.setter
    def stage(self, v: str):
        """阶段变了就推一条 WS 事件（E02/E03：进度事件）。

        ★ 做成**属性**而不是普通字段：服务层到处是 ``task.stage = "正在发卷"``
          这样的直写，改成属性后不管哪儿写的都会推出去，不用逐处改。
        """
        self._stage = v
        self._push()

    def _push(self) -> None:
        """把当前状态推给前端。

        推不出去不影响任务本身（前端还有 250ms 轮询兜底）。
        """
        try:
            from . import events as kevents
            kevents.notify_threadsafe({"type": "task", "task": self.dump()})
        except Exception:
            pass

    def begin(self, stage: str = "执行中"):
        self.state = "running"
        self.stage = stage
        self.started = time.time()

    def ok(self, result: Any):
        self.state = "done"
        self.stage = "完成"
        self.result = result
        self.finished = time.time()
        self._push()

    def fail(self, message: str, code: str = "TASK_FAILED"):
        self.state = "failed"
        self.stage = "失败"
        self.error = message
        self.error_code = code
        self.finished = time.time()
        self._push()

    def dump(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "stage": self.stage,
            "error": self.error,
            "errorCode": self.error_code,
            "result": self.result,
            "elapsedMs": int(((self.finished or time.time()) - (self.started or self.created)) * 1000),
        }


class TaskManager:
    def __init__(self, workers: int = 2):
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="xk-task")
        self._tasks: dict[str, Task] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def submit(self, kind: str, fn: Callable[[Task], Any]) -> Task:
        t = Task(kind)
        with self._lock:
            self._tasks[t.id] = t
            self._order.append(t.id)
            while len(self._order) > MAX_KEEP:
                self._tasks.pop(self._order.pop(0), None)

        def _run():
            t.begin()
            try:
                t.ok(fn(t))
            except Exception as e:                      # noqa: BLE001
                import traceback
                traceback.print_exc()
                t.fail("%s: %s" % (type(e).__name__, e), "TASK_EXCEPTION")

        self._pool.submit(_run)
        return t

    def get(self, task_id: str) -> Optional[Task]:
        with self._lock:
            return self._tasks.get(task_id)

    def shutdown(self):
        self._pool.shutdown(wait=False, cancel_futures=True)


TASKS = TaskManager()
