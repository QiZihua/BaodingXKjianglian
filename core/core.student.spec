# -*- mode: python ; coding: utf-8 -*-
"""学生端瘦壳内核 sidecar（5.2.0 起，冻结版）。

与 core/core.spec 的区别：
    · 产物名 xk-core-student，和教师端 sidecar 物理分离，后续只更新教师端时
      不会覆盖已冻结的学生端内核；
    · 不收 src.teacher / src.checker / src.ruleengine / docx / openpyxl / pptx，
      学生端不再带本地题库规则与判分算子；
    · 题库与 data/bankcache 这类**数据资源**不在这里（spec 的 datas 一直为空），
      由 desktop/pack-conf.cjs 按入口决定是否打进安装包：学生端 5.2.0 不打。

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

# 学生端仍要能启动、挂临时练习盘、通过 19100 与教师端交换小信令。
hidden += [
    "src.bank", "src.bankdata", "src.mdbload", "src.rule_patch",
    # ★ 5.3.1 宠物：学生端只展示，目录数据在函数内 import，静态分析漏收，
    #   必须显式列出，否则内核能起、一点宠物页就 ModuleNotFoundError。
    "src.pet_catalog",
    "src.config", "src.deploy", "src.netproto", "src.reporter",
    "src.report_view", "src.store", "src.timer", "src.util", "src.validate",
    "src.vdrive", "src.version",
    "core.app", "core.state", "core.tasks", "core.services.exam",
    # ★ 全量迁移：学生端拉素材/交快照/等判分的编排模块
    "core.services.remote_exam",
    "core.routers.health", "core.routers.bank", "core.routers.exam",
    "core.routers.profile", "core.routers.call", "core.routers.assign",
    # ★ 5.3.1：宠物路由在 create_app 里导入，显式列出避免漏收。
    "core.routers.pets",
    "core.routers.remote",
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
        # 5.2.0 学生端不下发判分算子与教师端数据结构：
        # 判分全部在教师端完成，学生端只上传答案快照并展示报告。
        "src.teacher", "src.checker", "src.ruleengine",
        "docx", "openpyxl", "pptx",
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
