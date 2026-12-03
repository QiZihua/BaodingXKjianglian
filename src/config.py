# -*- coding: utf-8 -*-
"""路径与运行模式。

7.0 起软件是**题库的"壳子"**：题库由上级以官方形态整包下发，老师解压后
复制到「题库」目录即可，软件只负责读取与运行。

一个「题库」＝ 一个自包含文件夹（就是官方题库解压出来的样子）::

    2026保定信息技术全抽题库/
        question.mdb       题面 + 评分标准（Jet/Access 库，由 32 位读取器转 JSON）
        Exam/<题号>/<目录>/  Office / Windows / 因特网题的素材与答题文件夹
        Net/<站点>/         因特网题要浏览的网页
        Attachments/ media/ doc/ …   附件、音频等

题库总目录：`安装目录\\题库\\`；安装目录不可写（Program Files）时自动退到
`%LOCALAPPDATA%\\XKPractice\\题库\\`（讲题模式下退到 `XKTeacher\\teach\\题库\\`，
见下面「运行模式」）。
"""
import os
import sys
import tempfile
from pathlib import Path

from . import util

APP_NAME = "信考讲练学生端"

# --------------------------------------------------------------------------
# 运行模式：学生端 / 教师端「讲题」
# --------------------------------------------------------------------------
# 讲题跑的是**同一个练习内核**（这套代码），但它装在教师端里，数据必须与
# 真正的学生端分开：教师机上若同时装了学生端（老用法），两边的成绩库、答题
# 工作区、练习盘混在一起，就会出现"讲题把学生成绩清了""练习盘被对方占着"
# 这类事故。
#   student → %LOCALAPPDATA%\XKPractice
#   teach   → %LOCALAPPDATA%\XKTeacher\teach
#   teacher → %LOCALAPPDATA%\XKTeacher（教师端；讲题工作区在其 teach 子目录）
# ★ 必须在任何路径被取用**之前**调用 set_mode()（见 teacher_main.py 的 --teach）。
MODE_STUDENT = "student"
MODE_TEACH = "teach"
MODE_TEACHER = "teacher"
_MODE = MODE_STUDENT
_USER_PARTS = ("XKPractice",)
# ★ 教师端同时承担"看全班成绩"和"讲题"两件事，用途不同 → 数据目录不同：
#   看成绩 → XKTeacher（成绩库、在线名单、归档）
#   讲题   → XKTeacher\teach（讲题工作区、练习盘副本）
#   同一进程里按用途切换（见 use_purpose()）。
_PURPOSE = "main"


def set_mode(mode):
    """切换运行模式；返回实际生效的模式。"""
    global _MODE, _USER_PARTS
    if mode == MODE_TEACH:
        _MODE, _USER_PARTS = MODE_TEACH, ("XKTeacher", "teach")
    elif mode == MODE_TEACHER:
        _MODE, _USER_PARTS = MODE_TEACHER, ("XKTeacher",)
    else:
        # ★ 2026-11-13 离线版：成绩库/练习盘落到独立目录，
        #   与同机已装的联网学生端 XKPractice 彻底隔离（互不覆盖、互不误清）。
        parts = ("XKPracticeOffline",) if os.environ.get("XK_OFFLINE") == "1" \
            else ("XKPractice",)
        _MODE, _USER_PARTS = MODE_STUDENT, parts
    reset_cache()
    return _MODE


def use_purpose(purpose):
    """教师端内部切换数据用途：``main``（看成绩）/ ``teach``（讲题）。

    只在教师端有意义 —— 学生端与讲题端各只有一个用途。
    """
    global _PURPOSE, _USER_PARTS
    if _MODE != MODE_TEACHER:
        return _PURPOSE
    _PURPOSE = purpose
    _USER_PARTS = ("XKTeacher", "teach") if purpose == "teach" else ("XKTeacher",)
    reset_cache()
    return _PURPOSE


def purpose():
    """当前数据用途（main / teach）。"""
    return _PURPOSE


# ★ 教师端合并讲题后，**同一个进程**里有两个窗口：
#   主窗口看全班成绩（XKTeacher）· 讲题窗口做练习（XKTeacher\teach）
#   练习相关的东西（答题工作区 / 成绩库 / 练习盘副本 / 题库缓存）必须分开，
#   否则「讲题时打开的题」会污染教师端的记录，「清空成绩」会清掉讲题内容。
#   用 **contextvar** 存当前用途：FastAPI 每个请求在独立 context 里跑，
#   于是同一个进程里两个窗口的请求各自拿到自己的目录。
_PURPOSE_CTX = None


def _init_purpose_ctx():
    global _PURPOSE_CTX
    if _PURPOSE_CTX is None:
        try:
            from contextvars import ContextVar
            _PURPOSE_CTX = ContextVar("xk_purpose", default="main")
        except Exception:                       # pragma: no cover
            _PURPOSE_CTX = False
    return _PURPOSE_CTX


def current_purpose() -> str:
    """当前上下文的数据用途（main / teach）。

    教师端进程里：主窗口 → main；讲题窗口 → teach。
    其它模式只有一种用途，永远返回各自的固定值。
    """
    if _MODE != MODE_TEACHER:
        return "teach" if _MODE == MODE_TEACH else "main"
    ctx = _init_purpose_ctx()
    if ctx is False:
        return _PURPOSE
    try:
        return ctx.get()
    except Exception:
        return "main"


def set_purpose_ctx(purpose: str):
    """把当前上下文切到某个用途；返回一个恢复用的 token。"""
    if _MODE != MODE_TEACHER:
        return None
    ctx = _init_purpose_ctx()
    if ctx is False:
        return None
    try:
        return ctx.set(purpose)
    except Exception:
        return None


def reset_purpose_ctx(token) -> None:
    """恢复用途上下文（配合 set_purpose_ctx 用）。"""
    if token is None:
        return
    ctx = _init_purpose_ctx()
    if ctx is False:
        return
    try:
        ctx.reset(token)
    except Exception:
        pass


def mode() -> str:
    return _MODE


def teach_mode() -> bool:
    """是否在「教师端讲题」模式下运行（界面据此换标题、关掉联网）。"""
    return _MODE == MODE_TEACH


# 题库总目录名 / 题库名片文件名 / 官方题库关键文件名
BANKS_DIRNAME = "题库"
BANK_META_NAME = "bank.json"         # 可选：老师可放一张名片（名称 / 版本 / 备注）
BANK_MDB_NAME = "question.mdb"       # 题面 + 评分标准
BANK_EXAM_DIR = "Exam"               # 题目素材目录
BANK_NET_DIR = "Net"                 # 因特网题的网页站点

# 进程内缓存（测试可用 reset_cache() 清掉）
_BANKS_ROOT = None
_CUR_BANK = None
_CUR_BANK_READ = False


def reset_cache():
    """清空路径缓存（切换题库后调用）。"""
    global _BANKS_ROOT, _CUR_BANK, _CUR_BANK_READ
    _BANKS_ROOT = None
    _CUR_BANK = None
    _CUR_BANK_READ = False


def _base() -> Path:
    """可执行文件所在目录（可写）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _bundle() -> Path:
    """打包资源目录（只读）。

    - onefile：运行自解压到临时目录 sys._MEIPASS；
    - onedir：PyInstaller 6.x 把资源收集到 exe 同级的 _internal 子目录
      （sys._MEIPASS 此时不存在），故优先用 _internal；
    - 未打包（开发模式）：与 _base() 一致。
    """
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        internal = _base() / "_internal"
        if internal.exists():
            return internal
        return _base()
    return _base()


def user_dir() -> Path:
    """本模式的用户数据目录（成绩库 / 题库缓存 / 练习盘 / 浮窗位置都在里面）。

    ★ 路径随运行模式走（见文件头的「运行模式」一节）：讲题模式落在
      ``XKTeacher\\teach``，与学生端的 ``XKPractice`` 井水不犯河水。
      所有子目录都**必须**经这里派生，别再各自拼 LOCALAPPDATA。
    ★ 教师端（4.0 把讲题合并进来后）按**当前用途**解析：
      主窗口（看成绩）→ ``XKTeacher``；讲题窗口 → ``XKTeacher\\teach``。
      同一进程里两个窗口的练习内容互不干扰。
    """
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    parts = _USER_PARTS
    if _MODE == MODE_TEACHER and current_purpose() == "teach":
        parts = ("XKTeacher", "teach")
    p = Path(root).joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------------
# 题库：识别 / 总目录 / 当前题库
# --------------------------------------------------------------------------
def _writable(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        t = p / ".wtest"
        t.write_text("1", encoding="utf-8")
        t.unlink()
        return True
    except Exception:
        return False


def banks_root() -> Path:
    """题库总目录：`安装目录\\题库` 优先，不可写则退到用户目录。

    ★ 4.0 起支持环境变量 ``XK_BANKS_ROOT`` 显式指定：内核作为 sidecar 由 Tauri
      拉起时，exe 在安装目录，但开发态题库在项目根 —— 没有这个开关，开发时
      只能看到"题库未加载"。显式指定优先于自动探测，设错了也不影响原有默认。
    """
    global _BANKS_ROOT
    if _BANKS_ROOT is not None:
        return _BANKS_ROOT
    env = os.environ.get("XK_BANKS_ROOT")
    if env:
        p = Path(env)
        try:
            p.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        _BANKS_ROOT = p
        return p
    # ★ 候选顺序：
    #   ① 安装目录\题库      （3.x 的位置：题库随安装包躺在程序旁边）
    #   ② 安装目录\resources\题库  （4.0 的 Tauri resource 位置）
    #   ③ 用户目录\题库      （装到 Program Files 不可写时的退路）
    #   装到**别的机器**上时，① ② 才找得到 —— 只认开发机的编译期路径
    #   会导致"装完打开，题库未加载"。
    for cand in (_base() / BANKS_DIRNAME,
                 _base() / "resources" / BANKS_DIRNAME):
        if cand.is_dir() and _writable(cand):
            _BANKS_ROOT = cand
            return _BANKS_ROOT
    cand = _base() / BANKS_DIRNAME
    if _writable(cand):
        _BANKS_ROOT = cand
    else:
        p = user_dir() / BANKS_DIRNAME
        p.mkdir(parents=True, exist_ok=True)
        _BANKS_ROOT = p
    return _BANKS_ROOT


def is_bank(p) -> bool:
    """一个目录是不是题库：**看有没有 question.mdb**（官方形态的唯一标志）。"""
    try:
        p = Path(p)
    except Exception:
        return False
    return (p / BANK_MDB_NAME).is_file()


def bank_meta(p) -> dict:
    """读题库名片 bank.json（官方题库没有，返回空字典）。"""
    f = Path(p) / BANK_META_NAME
    return util.load_json(f) if f.exists() else {}


def bank_name(p) -> str:
    """题库展示名：名片 name → 目录名（官方题库目录名通常已很完整）。"""
    if p is None:
        return ""
    m = bank_meta(p)
    return m.get("name") or Path(p).name


def list_bank_dirs() -> list:
    """题库总目录下所有题库（按名称排序，供界面展示）。"""
    out = []
    try:
        root = banks_root()
        for p in sorted(root.iterdir(), key=lambda x: x.name):
            if p.is_dir() and not p.name.startswith(".") and is_bank(p):
                out.append(p)
    except Exception:
        pass
    return out


def _mtime(p) -> float:
    try:
        return Path(p).stat().st_mtime
    except Exception:
        return 0.0


def newest_bank():
    """题库总目录下"最近复制进来"的题库（mtime 最新）。

    老师把新题库文件夹复制进题库目录后，其 mtime 就是复制时间，
    因此这一步天然实现"粘进去就用新的"。
    """
    dirs = list_bank_dirs()
    if not dirs:
        return None
    return max(dirs, key=_mtime)


def current_bank_file() -> Path:
    return user_dir() / "current_bank.json"


def _remembered_bank():
    """上次显式选择的题库路径（可能不存在）。"""
    f = current_bank_file()
    if not f.exists():
        return None
    obj = util.load_json(f)
    for key in ("path", "name"):
        v = obj.get(key)
        if not v:
            continue
        p = Path(v)
        if not p.is_absolute():
            p = banks_root() / v
        return p
    return None


def current_bank():
    """当前题库目录；找不到返回 None。

    规则（7.0）：
    1. 题库总目录里有题库时，**最新复制进来的那套**自动生效——老师把新题库
       文件夹粘进「题库」目录，重启即为新题库（不需要任何选择动作）；
       但若曾显式切换到某套，且没有"更新的题库"出现，则尊重那次选择；
    2. 记住的题库在题库总目录之外（手动指定的路径）时，直接用记住的那个。
    """
    global _CUR_BANK, _CUR_BANK_READ
    if _CUR_BANK_READ:
        return _CUR_BANK
    _CUR_BANK_READ = True
    _CUR_BANK = None

    remembered = _remembered_bank()
    dirs = list_bank_dirs()

    if dirs:
        newest = newest_bank()
        if remembered is not None and remembered in dirs:
            # 记忆中的那套若已被"更新粘进来的"套住（mtime 更晚），让位给新的
            if newest is not None and _mtime(newest) > _mtime(remembered) + 2:
                _CUR_BANK = newest
            else:
                _CUR_BANK = remembered
            return _CUR_BANK
        _CUR_BANK = newest or dirs[0]
        return _CUR_BANK

    if remembered is not None and is_bank(remembered):
        _CUR_BANK = remembered
        return _CUR_BANK

    return None


def set_current_bank(path):
    """切换当前题库（记住选择）。"""
    global _CUR_BANK, _CUR_BANK_READ
    p = Path(path)
    util.save_json(current_bank_file(), {"path": str(p)})
    _CUR_BANK = p
    _CUR_BANK_READ = True
    return p


def clear_current_bank():
    """取消手动选择，回到自动顺序。"""
    global _CUR_BANK, _CUR_BANK_READ
    try:
        current_bank_file().unlink()
    except Exception:
        pass
    reset_cache()


# --------------------------------------------------------------------------
# 数据目录（界面素材等随包资源）
# --------------------------------------------------------------------------
def data_roots() -> list:
    """数据目录查找顺序：程序目录 → 打包资源。"""
    out = []
    for p in (_base() / "data", _bundle() / "data"):
        if p not in out:
            out.append(p)
    return out


def find_data(rel) -> Path:
    """按优先级查找数据文件/目录；都不存在时返回首选路径。"""
    rel = str(rel).replace("\\", "/")
    roots = data_roots()
    for r in roots:
        f = r / rel
        if f.exists():
            return f
    return roots[0] / rel


def assets_root() -> Path:
    """当前题库目录（素材与评分都在里面）；没有题库时返回空目录。"""
    b = current_bank()
    if b:
        return Path(b)
    return _base() / "data" / BANKS_DIRNAME


def workspace_root() -> Path:
    """答题工作区：必须放在用户目录，Program Files 下没有写权限。

    走 user_dir() 派生，才能跟着运行模式一起隔离（讲题 ↔ 学生端各用各的）。
    """
    p = user_dir() / "workspace"
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return user_dir() / "records.db"


def ui_asset(name: str) -> Path:
    """界面素材（应用图标/启动闪屏）：优先打包内置资源，其次源码目录。"""
    for p in (_bundle() / "data" / "assets", _base() / "data" / "assets"):
        f = p / name
        if f.exists():
            return f
    return _base() / "data" / "assets" / name
