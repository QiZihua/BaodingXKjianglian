# -*- coding: utf-8 -*-
"""练习盘：把"考生答题文件夹"挂载成虚拟盘（Z:），学生所见即考场所见。

为什么要"副本"而不是直接挂题源目录：
    直接挂源目录时，学生在盘上的新建/修改/删除会写回原始素材库，做完一次
    题库就被污染，既无法重做，换学生也没法重新发卷。因此挂载的是一个可写
    副本目录（%LOCALAPPDATA%\\XKPractice\\ZDrive）。

盘面模型（7.0.5 起）—— **空盘 + 按题抽取**：
    启动时只把副本目录清空后挂载，**不预先放任何东西**；学生开哪道题，
    `deploy.deploy()` 就把**那道题**的素材抽到它自己的考生答题文件夹：

        Z:\\0301001\\WORD01\\1.docx        （Word/Excel/PPT：Exam/<题号> 整份）
        Z:\\0607001\\WINKT\\EXAM6-1\\…     （Windows：Exam/<题号> 整份）
        Z:\\0801001\\Net\\net2601\\2601.html（因特网：Net/<站点> 整份 + NET001 答卷夹）

    于是 Z:\\ 根上只会出现学生**做过**的题号目录（纯数字名），既干净也不泄题。

盘符：优先 Z:，被占用依次退回 Y/X/W/…。软件退出时用 `subst /D` 卸载，
并注册 atexit 兜底，避免残留盘符。挂载失败（无权限/无可用盘符）自动退回
本机工作区，功能不受影响。
"""
import atexit
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import config, util

PREFERRED = ["Z", "Y", "X", "W", "V", "U", "T", "S", "R", "Q"]
_NO_WINDOW = 0x08000000

_state = {"drive": None}
_atexit_ok = False


def state_file():
    return config.user_dir() / "vdrive.json"


def mount_root() -> Path:
    """虚拟盘指向的真实目录（可写副本）。"""
    p = config.user_dir() / "ZDrive"
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------------
# subst 交互
# --------------------------------------------------------------------------
def _cmd(args):
    """执行 cmd 内部命令（subst 不是独立 exe，必须经 cmd /c）。

    注意：**stderr 也要收**。subst 的失败原因（"拒绝访问"/"驱动器已存在"）走的是
    stderr，只取 stdout 会拿到空字符串，故障就变成"静默未挂载、无线索"。
    """
    try:
        r = subprocess.run(["cmd", "/c"] + list(args), capture_output=True,
                           creationflags=_NO_WINDOW)
    except Exception as e:
        return f"<执行失败 {e}>"
    raw = (r.stdout or b"") + (r.stderr or b"")
    for enc in ("gbk", "utf-8"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _notify(drive, added=True):
    """通知资源管理器盘符出现/消失，否则"此电脑"里要手动刷新才看得到。"""
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(
            0x00000100 if added else 0x00000101,   # SHCNE_DRIVEADD / DRIVEREMOVED
            0x0005,                                # SHCNF_PATHW
            ctypes.c_wchar_p(drive), None)
    except Exception:
        pass


def _mounted():
    """当前 subst 映射表：{'Z:': 'C:\\...'}。"""
    out = {}
    for line in _cmd(["subst"]).splitlines():
        line = line.strip()
        if "=>" not in line:
            continue
        drv, _, tgt = line.partition("=>")
        d = drv.strip()[:2].upper()
        t = tgt.strip()
        if d.endswith(":") and t:
            out[d] = t
    return out


def _same(a, b):
    try:
        return os.path.normcase(os.path.abspath(str(a))) == \
            os.path.normcase(os.path.abspath(str(b)))
    except Exception:
        return str(a).lower() == str(b).lower()


def _pid_alive(pid) -> bool:
    """进程是否还活着（用来判断残留盘符是"有主"还是"孤儿"）。"""
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False
    try:
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == STILL_ACTIVE
    except Exception:
        return False


def _our_roots() -> list:
    """本软件**所有**可能挂过的练习盘根目录（跨模式）。

    ★ 为什么不能只看当前模式的目录：学生端、教师端、讲题窗口各有一份
      ``ZDrive``（XKPractice / XKTeacher / XKTeacher\\teach）。学生端异常退出
      留下的 Z: 在 XKPractice 下，之后老师打开教师端（挂的是 XKTeacher\\ZDrive）
      退出时只卸自己的，Z: 就永远赖在"此电脑"里 —— 4.0 机房反馈的"关了软件
      Z 盘还在"多一半是这么来的（另一个原因是教师端关窗后缩在托盘里没退出）。
    """
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    base = Path(root)
    out = [base / "XKPractice" / "ZDrive",
           base / "XKTeacher" / "ZDrive",
           base / "XKTeacher" / "teach" / "ZDrive"]
    try:
        t = str(_load().get("target") or "").strip()
        if t:
            out.append(Path(t))
    except Exception:
        pass
    return [p for p in out if str(p).strip()]


def _under(path, root) -> bool:
    try:
        p = os.path.normcase(os.path.abspath(str(path))).rstrip("\\")
        r = os.path.normcase(os.path.abspath(str(root))).rstrip("\\")
        return p == r or p.startswith(r + "\\")
    except Exception:
        return False


def _mark_owner(target: Path):
    """在练习盘根上写属主标记（pid）：卸载/清理时据此判断是不是"我们的盘"。"""
    try:
        (target / ".xkdrive").write_text(
            "XKPractice virtual drive\npid=%d\n" % os.getpid(), encoding="utf-8")
    except Exception:
        pass


def _owner_pid(target: Path) -> int:
    try:
        for line in (target / ".xkdrive").read_text(
                encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.lower().startswith("pid="):
                return int(line[4:])
    except Exception:
        pass
    return 0


def _sweep_stale(reason: str = "", include_self: bool = False) -> list:
    """清掉**没有活着的属主**的练习盘映射（孤儿盘符）。

    判定依据是根目录里的 ``.xkdrive``（含属主 pid）：属主进程还在 → 别动，
    那是另一个正在运行的实例（比如教师机上同时开着学生端讲题）；
    属主已死 / 没写 pid → 一定是上次崩溃、强杀、或被任务管理器结束后留下的。
    返回被卸载的盘符列表（供日志/自检展示）。
    """
    killed = []
    roots = _our_roots()
    table = _mounted()
    for d, t in table.items():
        if not any(_under(t, r) for r in roots):
            continue
        pid = _owner_pid(Path(t))
        if pid and pid != os.getpid() and _pid_alive(pid):
            continue
        if pid == os.getpid() and not include_self:
            continue
        _cmd(["subst", d, "/D"])
        _notify(d + os.sep, False)
        killed.append(d)
    if killed:
        try:
            import logging
            logging.getLogger("xk.core").info(
                "清理残留练习盘 %s（%s）", ",".join(killed), reason or "无属主")
        except Exception:
            pass
    return killed


def _load():
    return util.load_json(state_file())


def _save(drive, source):
    util.save_json(state_file(), {"drive": drive, "source": str(source),
                                  "target": str(mount_root())})


def _clear(root: Path):
    """清空练习盘内容（换题源/清空工作区时使用）。"""
    if not root.exists():
        return
    for p in list(root.iterdir()):
        try:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()
        except Exception:
            pass


def _reset_target(target: Path):
    """把练习盘副本目录清空 —— 启动时挂的是**空盘**（7.0.5 起的盘面模型）。

    不再预先把题库整份复制进来：学生看不到别的题、也看不到 `question.mdb`
    （评分标准），启动也不用再等一次约 8 MB 的复制。素材由 `deploy.deploy()`
    在打开题目时按题抽取到 `Z:\\<题号>\\`。

    清空而非保留：学生的作答不跨会话保留，下次启动重新发卷。
    """
    _clear(target)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


# --------------------------------------------------------------------------
# 对外接口
# --------------------------------------------------------------------------
def drive():
    """已挂载的盘符（如 'Z:'）；未挂载返回 None。"""
    d = _state.get("drive")
    if d and os.path.exists(d + os.sep):
        return d
    return None


def drive_path():
    """已挂载盘符的根路径（Path('Z:\\\\')）；未挂载返回 None。"""
    d = drive()
    return Path(d + os.sep) if d else None


def ensure():
    """挂载练习盘，返回 (盘符, 盘根路径)；失败返回 (None, None)。

    幂等：已挂载则直接复用；未挂载则**清空副本目录后挂一个空盘**
    （7.0.5 起不再整份镜像题库，素材由 deploy 按题抽取）。
    """
    d = drive()
    if d:
        return d, Path(d + os.sep)
    # ★ 挂之前先扫一遍孤儿盘符：上一次崩溃/强杀留下的 Z:（属主进程已死）
    #   必须先卸掉，否则本节只能退到 Y:，而 Z: 从此一直留在"此电脑"里。
    _sweep_stale("挂载前清理")
    target = mount_root()
    src = str(config.assets_root())
    _reset_target(target)
    st = _load()

    global _atexit_ok
    table = _mounted()
    cands = []
    if st.get("drive"):
        cands.append(str(st["drive"]).upper()[:2])
    cands += [L + ":" for L in PREFERRED]
    for d in cands:
        cur = table.get(d)
        if cur:                             # 已被别的 subst 占用
            if _same(cur, target):          # 是我们上次残留的：直接复用
                _state["drive"] = d
                _save(d, src)
                _mark_owner(target)         # 属主换成本进程
                if not _atexit_ok:          # 复用残留盘符也要保证退出时卸载
                    atexit.register(unmount)
                    _atexit_ok = True
                return d, Path(d + os.sep)
            continue
        if os.path.exists(d + os.sep):      # 该盘符是真实/网络驱动器
            _state["reason"] = f"盘符 {d} 已被真实/网络驱动器占用"
            continue
        out = _cmd(["subst", d, str(target)])
        ok = os.path.exists(d + os.sep)
        if not ok:
            # 偶发：subst 已返回但盘符尚未对当前进程可见，短等后复检一次
            time.sleep(0.4)
            ok = os.path.exists(d + os.sep)
        if ok:
            _state["drive"] = d
            _state["reason"] = ""
            # 盘根留一个标记：属主 pid + 用途。卸载/清理靠它精确识别
            # "这是本软件的练习盘"，避免误卸他人的盘符（别删）。
            _mark_owner(target)
            _save(d, src)
            _notify(d + os.sep, True)
            if not _atexit_ok:
                atexit.register(unmount)
                _atexit_ok = True
            return d, Path(d + os.sep)
        _state["reason"] = (out.strip() or "subst 无输出")[:200]
    _state["drive"] = None
    return None, None


def last_reason():
    """最近一次挂载失败的原因（成功为空串）。供界面提示，别再让用户猜。"""
    return _state.get("reason") or ""


def unmount():
    """卸载练习盘（退出时调用，残留盘符会一直留在资源管理器里）。"""
    target = mount_root()
    table = _mounted()
    for d, t in table.items():
        if _same(t, target):
            _cmd(["subst", d, "/D"])
            _notify(d + os.sep, False)
    d = str(_load().get("drive") or "").upper()[:2]
    if d.endswith(":"):
        _cmd(["subst", d, "/D"])            # 映射表读不到时的兜底
        _notify(d + os.sep, False)
    # ★ 再把**跨模式**的残留一起清掉（学生端 / 教师端 / 讲题窗口各有一份 ZDrive）：
    #   只卸当前模式那一份，另一种模式留下的盘符会一直挂在"此电脑"里。
    _sweep_stale("退出清理", include_self=True)
    _state["drive"] = None
    try:
        state_file().unlink()
    except Exception:
        pass


def clear():
    """清空练习盘上的所有题目副本（下次做题自动重新发卷）。"""
    _clear(mount_root())


def status_text():
    """练习盘状态的**短**文字（挂在顶栏）。

    刻意不追加括号补充说明（"空盘，打开题目时自动发卷""已发卷 N 题"之类）：
    顶栏就那么大，一行短状态够用了；想知道细节去点它，自检窗口里有完整事实。
    """
    d = drive()
    if not d:
        return "练习盘未挂载"
    return f"练习盘 {d} 已挂载"


def is_admin():
    """本进程是否以管理员（提权）令牌运行。

    这直接决定 Z: 盘对不对其他程序可见：subst 建的是**会话级**映射，
    管理员进程建的盘符，资源管理器 / Office（普通令牌）看不到。
    """
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def diagnose(retry=True):
    """练习盘体检：把挂载成败的关键事实一次列全（供界面显示/复制给用户反馈）。

    为什么需要它：subst 失败原因五花八门（盘符被真实盘占用、权限不足、
    UAC 令牌分离、安全软件拦截……）。以前界面只写"未挂载"，用户无从下手，
    只能来回猜。未挂载时默认**现场重试一次**，把 subst 的原文输出带回来。
    """
    target = mount_root()
    lines = ["【练习盘自检】"]
    lines.append(f"1. 当前状态：{'已挂载 ' + str(drive()) if drive() else '未挂载'}")
    lines.append(f"2. 管理员权限运行：{'是' if is_admin() else '否'}")
    lines.append(f"3. 用户数据目录：{config.user_dir()}")
    lines.append(f"4. 练习盘真实目录：{target}"
                 f"（{'存在' if target.exists() else '不存在'}，"
                 f"{'可写' if os.access(str(target), os.W_OK) else '不可写'}）")
    lines.append(f"5. 当前 subst 映射表：{_mounted() or '（空）'}")

    # 逐个候选盘符检查占用情况
    lines.append("6. 候选盘符占用情况：")
    for L in PREFERRED[:5]:
        d = L + ":"
        cur = _mounted().get(d)
        try:
            exists = os.path.exists(d + os.sep)
        except Exception:
            exists = False
        if cur:
            same = "（本软件的盘，可复用）" if _same(cur, target) else "（被别的 subst 占用）"
            lines.append(f"   {d} 已 subst → {cur} {same}")
        elif exists:
            lines.append(f"   {d} 已被真实/网络驱动器占用")
        else:
            lines.append(f"   {d} 可用")

    why = last_reason()
    if why:
        lines.append(f"7. 最近一次失败原因：{why}")

    if not drive():
        if retry:
            d, _p = ensure()
            if d:
                lines.append(f"8. 现场重试结果：挂载成功（{d}）")
            else:
                lines.append("8. 现场重试结果：仍失败"
                             + (f"，原因：{last_reason()}" if last_reason() else "，subst 无输出"))
        else:
            lines.append("8. （未重试）")

    # 最可能的两个坑，直接给结论，别让用户猜
    if drive() and is_admin():
        lines.append("")
        lines.append("★ 本软件正以管理员身份运行：Z: 盘是会话级映射，"
                     "资源管理器 / Word / Excel 等普通权限程序**看不到它**，"
                     "会出现“素材打不开”。请关闭本软件，从桌面快捷方式重新打开。")
    elif not drive():
        lines.append("")
        lines.append("★ 练习盘未挂载，已改用本机工作区（功能可用，但学生看不到 Z: 盘）。"
                     "常见原因：安全软件拦截 subst、所有候选盘符都被占用、"
                     "或用户目录位于网络位置。")
    return "\n".join(lines)
