# -*- mode: python ; coding: utf-8 -*-
"""学生端内核 sidecar（冻结版）。

与 core/core.spec 的区别：
    · 产物名 xk-core-student，和教师端 sidecar 物理分离，后续只更新教师端时
      不会覆盖已冻结的学生端内核；
    · **带完整本地题库与判分算子**（5.4.0 起）：src.checker / src.ruleengine /
      docx / openpyxl / pptx 全部收回，学生端自己判分，不再上传答案快照；
    · 仍不收 src.teacher —— 那是教师端成绩库（SQLite）与班级数据结构，
      学生端既没有也不会用；
    · 题库与 data/bankcache 这类**数据资源**不在 spec 的 datas 里，由
      desktop/pack-conf.cjs 打进安装包的 resources/题库 与 data/bankcache。

★ 为什么 5.4.0 把算子收回来：
  5.2.0 把判分搬到教师端（瘦学生端 + 集中判分），2026-12-10 课堂上出现
  「全班同时评分 → teacher.db 写锁被钉死 → 全班不能评分 / 不能结束下发」
  的恶性故障，根因是判分集中把 20 台机的写压力压到教师端一条连接上。
  判分回到本机后压力摊回各学生机，结构性消除该故障；且两端用的是**同一套**
  src.checker 算子，判分口径与教师端完全一致。

用法：
    python -m PyInstaller core/core.student.spec --noconfirm \
        --distpath dist --workpath build/core-student
"""
import os
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

hidden = []
hidden += collect_submodules("uvicorn")
# WebSocket 事件推送：按字符串动态导入，必须显式收
hidden += collect_submodules("websockets")
hidden += collect_submodules("uvicorn.protocols.websockets")

# ★ 判分算子按科目动态导入（ruleengine 在执行时才 import ops_word/ops_excel/
#   ops_ppt），静态分析必然漏收 —— 必须整包收集，否则内核能起、一判分就
#   "算子未实现"或 ModuleNotFoundError。
hidden += collect_submodules("src.checker")
hidden += ["src.ruleengine"]

# 学生端要能启动、挂临时练习盘、本机判分、通过 19100 与教师端交换小信令。
hidden += [
    "src.bank", "src.bankdata", "src.mdbload", "src.rule_patch", "src.rules_pkg",
    # ★ 5.3.1 宠物：学生端只展示，目录数据在函数内 import，静态分析漏收，
    #   必须显式列出，否则内核能起、一点宠物页就 ModuleNotFoundError。
    "src.pet_catalog",
    "src.config", "src.deploy", "src.netproto", "src.reporter",
    "src.report_view", "src.store", "src.timer", "src.util", "src.validate",
    "src.vdrive", "src.version",
    "core.app", "core.state", "core.tasks", "core.services.exam",
    "core.routers.health", "core.routers.bank", "core.routers.exam",
    "core.routers.profile", "core.routers.call", "core.routers.assign",
    # ★ 5.3.1：宠物路由在 create_app 里导入，显式列出避免漏收。
    "core.routers.pets",
]

a = Analysis(
    [os.path.join(SPECPATH, "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "tkinter", "PySide6", "qfluentwidgets", "matplotlib", "numpy",
        "PyQt5", "PyQt6",
        # ★ 5.4.0：只排除教师端成绩库与班级数据结构。
        #   ★ 千万别再把 src.checker / src.ruleengine / docx / openpyxl / pptx
        #     加回来 —— 学生端要靠它们在本机判分。
        "src.teacher",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="xk-core-student",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
