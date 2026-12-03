# -*- coding: utf-8 -*-
"""信考讲练 —— 判分引擎与题库（4.0 内核共用）。

4.0 起界面全部搬进 ``desktop/``（Tauri + React），本包只保留**无界面**的业务内核，
由 ``core/`` 的 HTTP / WebSocket 接口调用（依赖只能**向内**）：

::

    标准库 / 第三方（docx / openpyxl / pptx / lxml / pyodbc）
      │
      ├─ 内核层（无界面、无网络，可独立单测）
      │    version  版本与产品信息（单一真源）
      │    config   路径与运行模式
      │    util     共用小工具
      │    validate 班级/姓名校验（只依赖标准库）
      │    mdbload  题库读取（pyodbc 直读 + 内容哈希缓存）
      │    bankdata 题库转储解析
      │    bank     题库加载
      │    checker  判分（objective 比对 + ruleengine 指令流）
      │    ruleengine 官方评分标准解释器
      │    rule_patch 题库规则修正
      │    store    本地成绩 SQLite（WAL + 索引）
      │    timer    操作用时
      │    deploy   发卷 / 打开素材 / 环境检测
      │    vdrive   练习盘虚拟挂载
      │    report_view 评分报告展示层计算
      │    ace      Access 驱动检测
      │
      ├─ 网络层（学生端 ↔ 教师端协议）
      │    netproto 协议常量与收发
      │    reporter 学生端上报 / 教室呼叫
      │
      └─ 教师端统计口径（core/routers/teacher.py 直接调用）
           teacher/db       教师机成绩库与全部统计口径
           teacher/paths    教师端专属数据目录
           teacher/server   asyncio 收结果（兼容 3.x 学生端）
           teacher/version  教师端版本信息

★ 3.x 的 Qt 界面层（``ui6/``、``ui_qt/``、``practice/``、``teacher/ui6.py``、
  ``teacher/teach.py`` 等，约 1 万行）已在 4.0.0 冻结时删除 —— 界面由
  ``desktop/src`` 承担。需要看原实现：
  ``git show v3.0.2-final:src/ui_qt/mainwin.py``。

版本号等产品信息的单一真源在 src/version.py；这里转发导出，
保证 `from src import VERSION` 与 `from src import version` 两种用法都可用。

用 PEP 562 惰性导出（`__getattr__`）而不是在导入时 `from .version import VERSION`，
是为了保持"取用时才导入"的语义：任何模块只要 `import src`，
都不会顺带把 version 钉进 `sys.modules`，包初始化保持轻量。
"""
from importlib import import_module

# 惰性导出的名字 → 所在子模块（实际取用时才导入）
_LAZY = {
    "APP_NAME": "version",
    "VERSION": "version",
    "CONTACT_EMAIL": "version",
    "DEFAULT_OFFICE": "version",
    "DISCLAIMER": "version",
    "THANKS_LIST": "version",
    "USAGE_NOTE": "version",
    "thanks_text": "version",
    "version_info": "version",
    "version_tuple": "version",
    "version_key": "version",
    "base_version": "version",
    "current_version": "version",
}

__all__ = sorted(_LAZY)


def __getattr__(name):
    mod = _LAZY.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(f".{mod}", __name__), name)


def __dir__():
    return sorted(set(list(globals()) + list(_LAZY)))
