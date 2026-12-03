# -*- coding: utf-8 -*-
"""教师端：机房练习监控（B 方案 · 结果汇总）。

与学生端**完全独立**的 exe：只做"接收判分结果 + 按人按题汇总"，
不带练习盘、不带题面浮窗、不判分。题库和判分引擎的代码不引用，
因此学生端改动不会牵连教师端，反之亦然。

目录（3.0.0）：
    server.py    TCP 收结果 + UDP 应答广播（asyncio 单线程并发）
    db.py        教师机本地 SQLite（按人 / 按题汇总查询，WAL + 索引 + 缓存）
    ui6.py       Qt 界面（概览 / 学生 / 排名 / 错题 / 设置）
    teach.py     讲题窗口（教师端自己的窗口，复用 src/practice 练习组件）
    paths.py     数据目录与设置
    fw.py        防火墙放行（学生机找不到教师机时的出口）
    archdlg.py   归档命名 / 存档选择对话框
    common.py    界面/查询共用的常量与小工具
    version.py   教师端版本号（与学生端版本号分离的单一真源）
"""

from concurrent.futures import ThreadPoolExecutor
import threading
import weakref

try:
    from concurrent.futures.thread import _worker as _tp_worker
except Exception:  # 内部 API 变动时退回普通池（不会更糟）
    _tp_worker = None


class _DaemonThreadPoolExecutor(ThreadPoolExecutor):
    """工作线程为**守护线程**的线程池。

    默认 ``ThreadPoolExecutor`` 的工作线程是**非守护**的，``shutdown(wait=False)``
    不会立刻结束它们；一旦有任务卡在 DB 锁 / 网络等待上，这些线程会让整个进程在
    退出时"赖着不走"——表现为：教师端点退出、托盘也消失了，任务管理器里却还残留
    一个进程（关不掉，只能手杀）。改成守护线程后，主线程结束即被解释器强制回收，
    进程干净退出。
    """

    def _adjust_thread_count(self):
        if _tp_worker is None:
            return super()._adjust_thread_count()
        # 有空闲线程就别再新建（与父类一致）
        if self._idle_semaphore.acquire(timeout=0):
            return
        num_threads = len(self._threads)
        if num_threads < self._max_workers:
            name = "%s_%d" % (self._thread_name_prefix or id(self), num_threads)
            t = threading.Thread(name=name, target=_tp_worker,
                                args=(weakref.ref(self), self._work_queue,
                                      self._initializer, self._initargs))
            t.daemon = True
            t.start()
            self._threads.add(t)

