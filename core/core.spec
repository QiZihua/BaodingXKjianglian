# -*- mode: python ; coding: utf-8 -*-
"""内核 sidecar 打包（4.0）。

产物：dist/xk-core.exe（单文件），随 Tauri 安装包一起分发，由壳拉起。

几个刻意的选择：
    · **onefile**：Tauri 的 externalBin 只接受单文件；首启解压 2~3 秒可接受，
      之后走系统缓存。onedir 更快，但要额外处理资源目录，先不引入。
    · **console=False**：不给学生看到黑窗口。stdout 仍可通过管道读取，
      `XKREADY {port,token}` 就是这么传给壳的。
    · **excludes**：把 PySide6/qfluentwidgets/tkinter 全部排除。3.x 的界面层
      不在 sidecar 里，带上会让体积从 ~15MB 涨到 ~60MB。
    · 题库**不打进 exe**：官方题库会换，跟着安装目录走（与 3.x 一致）。

用法：
    python -m PyInstaller core/core.spec --noconfirm
"""
import os
from PyInstaller.utils.hooks import collect_submodules

# spec 里的相对路径以 **spec 所在目录** 为基准（不是运行目录）。
# 写成 "core/main.py" 会被拼成 core/core/main.py —— 第一次打包就踩了这个。
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

hidden = []
hidden += collect_submodules("uvicorn")
hidden += collect_submodules("src.checker")          # 三科算子：动态 import，必须显式收
# ★ 三科文档库必须**全量收**：python-docx / openpyxl / python-pptx 内部大量
#   延迟导入子模块，静态分析只能收个大概，少一个就在判分时炸。
hidden += collect_submodules("docx")
hidden += collect_submodules("openpyxl")
hidden += collect_submodules("pptx")
# ★ WebSocket 事件推送（E07）：uvicorn 的 WS 实现按字符串动态导入，
#   websockets 包也是 try/except 里探测的 —— 两个都得显式收进来，
#   否则冻结版的 /ws/events 恒定 404（看着像路由没注册，其实是缺依赖）。
hidden += collect_submodules("websockets")
hidden += collect_submodules("uvicorn.protocols.websockets")
# ★ 教师端那套（core/routers/teacher.py 里是函数内 import，静态分析收不到）：
#   src.teacher.server/db/paths/version —— 少一个，教师端模式启动就炸。
hidden += collect_submodules("src.teacher")
hidden += [
    "src.bank", "src.bankdata", "src.mdbload", "src.ruleengine", "src.rule_patch",
    "src.deploy", "src.vdrive", "src.store", "src.reporter", "src.netproto",
    "src.config", "src.util", "src.report_view", "src.validate", "src.version",
    "core.app", "core.state", "core.tasks", "core.services.exam",
    "core.services.report",
    "core.routers.health", "core.routers.bank", "core.routers.exam",
    "core.routers.profile", "core.routers.call", "core.routers.teacher",
]
# ★ 5.2.0 内容链路（函数内 import，静态分析收不到，必须显式列）：
#   content_service 在教师端启动内容服务；content_builder 做题库→内容包自动构建；
#   teacher_grade 集中判分；remote/content_admin 是学生端/管理面路由。
hidden += [
    "src.contentpack", "src.content_builder",
    "core.content_service", "core.content_patch", "core.remote_bank",
    "core.services.teacher_grade",
    "core.routers.content_admin", "core.routers.remote", "core.routers.assign",
]

# ★ 5.2.0：把规则源文件作为 datas 打进去。content_builder 冻结后要算
#   rule_patch.py / ruleengine.py 的 sha256 来决定内容包是否过期，而 PyInstaller
#   默认只把 .py 编进 PYZ（没有物理文件）。放一份到 _internal/src/ 下，
#   config._bundle() 正好指到那儿；体积代价 < 100KB。
datas = [
    (os.path.join(ROOT, "src", "rule_patch.py"), "src"),
    (os.path.join(ROOT, "src", "ruleengine.py"), "src"),
]

a = Analysis(
    [os.path.join(SPECPATH, "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "tkinter", "PySide6", "qfluentwidgets", "matplotlib", "numpy",
        "PyQt5", "PyQt6",
        # ★★ PIL（Pillow）**不能排**！python-pptx 的 pptx/parts/image.py 顶层
        #   就 `from PIL import Image`。排掉它 → import pptx 失败 →
        #   src.checker 一次性导入 excel/ppt/word 时整句崩 → **连 Word 题都读不到
        #   文档，学生做了题也判 0 分**（4.0 初版真踩过，判 0 分查了半小时）。
        #   体积代价：sidecar 大约 +4 MB，换三科判分全部可用，值得。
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
    name="xk-core",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
