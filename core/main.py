# -*- coding: utf-8 -*-
"""内核入口（sidecar 进程）。

启动协议（Tauri 靠这一行拿端口和 token）：
    XKREADY {"port": 52134, "token": "…", "pid": 1234, "api": "4.1.3"}

设计要点：
    · **端口不写死**：bind 0 让系统分配，再回传实际端口 —— 避免多开/占用；
    · 只绑 127.0.0.1：本机 WebView 才能连，机房其他机器连不上；
    · token 优先取环境变量（Tauri 注入），缺省时随机生成并打印；
    · `--dev` 关闭鉴权、开放 /docs，浏览器直连调试用。

用法：
    python -m core.main --mode student
    python -m core.main --dev --port 8787     # 浏览器调试
"""
import argparse
import asyncio
import json
import logging
import os
import pathlib
import secrets
import socket
import sys
import time

# ★ 直接运行 `python core/main.py` 时，sys.path[0] 是 **core/** 而不是项目根，
#   `from src import config` 就找不到模块（ModuleNotFoundError: No module named 'src'）。
#   把项目根补进 sys.path，两种启动方式都能跑：
#     python -m core.main      （正常用法）
#     python core/main.py      （直接跑脚本）
if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

# ★ 内核状态（API 版本号等）。
#   ★ 必须用**绝对导入** `from core import state`，不能用 `from . import state`：
#     ① python -m core.main      （包上下文 → 相对导入也行）
#     ② python core/main.py      （**没有**包上下文 → 相对导入直接炸：
#                                 "attempted relative import with no known
#                                  parent package"）
#     ③ PyInstaller 冻结版       （core.spec 的入口是 core/main.py，
#                                 PyInstaller 以**脚本**方式运行它 → 同 ②）
#     绝对导入三种场景都成立（sys.path 兜底已把项目根加进去了）。
#   之前用 try/except 兜底是**不够的**：except 里写的 `import state`
#   在冻结版里同样找不到（state 被打包成 core.state，不是顶层 state）。
from core import state as kstate

log = logging.getLogger("xk.core")


def _parse_args(argv=None):
    ap = argparse.ArgumentParser(description="信考讲练 4.0 内核 API")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（只允许本机）")
    ap.add_argument("--port", type=int, default=0, help="0 = 由系统分配")
    ap.add_argument("--token", default=os.environ.get("XK_TOKEN", ""),
                    help="鉴权 token；缺省读 XK_TOKEN，再缺省随机生成")
    ap.add_argument("--mode", default=os.environ.get("XK_MODE", "student"),
                    choices=("student", "teach", "teacher"))
    ap.add_argument("--dev", action="store_true",
                    help="开发模式：不校验 token、开放 /docs")
    ap.add_argument("--bank-root", default=os.environ.get("XK_BANKS_ROOT", ""),
                    help="题库总目录（含各套题库子目录）；缺省按安装目录/用户目录探测")
    ap.add_argument("--parent-watch", action="store_true",
                    help="壳拉起时加：stdin 关闭即视为壳已退出，内核自我了断（防孤儿）")
    ap.add_argument("--teacher-port", type=int, default=0,
                    help="教师端模式：学生端往这里上报的端口（0=协议默认 19100）")
    ap.add_argument("--offline", action="store_true",
                    help="离线版：关掉教师机发现/教室呼叫轮询/成绩上报，数据目录独立")
    # ---------------- 6.4.1 更新包（不进 FastAPI，起服务之前就处理完退出） ----------------
    ap.add_argument("--apply-update", default="", metavar="PKG",
                    help="应用一个 .xkupd 更新包（内核+规则+前端），成功即退出")
    ap.add_argument("--check", action="store_true", help="配合 --apply-update：只校验不落盘")
    ap.add_argument("--entry", default="", help="配合 --apply-update：指定入口 teacher/student/teach/offline")
    ap.add_argument("--drop-web", action="store_true",
                    help="删掉外置界面（热更后白屏的自救），下次启动回内置界面")
    return ap.parse_args(argv)


def _unmount_drive() -> None:
    """退出时卸载练习盘（虚拟盘）。

    ★ 为什么必须显式卸载：`os._exit()` **不走 atexit**，而 vdrive.ensure()
      恰恰是把卸载挂在 atexit 上的。壳被强杀 → parent-watch 走 os._exit →
      不显式卸就会在学生机上留下一个 Z: 盘（资源管理器里一直有）。
    """
    try:
        from src import vdrive
        vdrive.unmount()
    except Exception:
        pass


def _say_goodbye() -> None:
    """退出前告诉教师端「我下线了」（短超时，失败无妨）。

    ★ 教师端的在线判据是 last_seen 在 15 分钟内；正常关软件不打招呼的话，
      卡片要再挂 15 分钟才变离线（2026-11 机房反馈："学生端关了，卡片还在线"）。
    ★ 只在学生端做：讲题/教师端本来就不上报。
    """
    try:
        if os.environ.get("XK_MODE", "student") != "student":
            return
        from src import reporter
        reporter.goodbye()
    except Exception:
        pass


_INSTANCE_FH = None


def _acquire_instance_lock() -> tuple:
    """同一数据目录只允许一个内核。

    ★ 2026-12-10 恶性故障：上一个内核没退干净（壳先死了、它还在跑），
      新内核照样起来，两个进程抢同一个 teacher.db 的写锁、抢同一个 19101。
      Windows 的 SO_REUSEADDR 允许「重叠绑定」，旧进程一退，新进程的 accept
      立刻 WinError 64 —— 内容服务就变成端口还在、谁来都不受理的假活状态。
      用一把文件锁把这件事从源头堵掉：第二个内核直接拒绝启动并说清原因。

    返回 ``(ok, 说明)``。锁随进程退出由操作系统自动释放，不会留死锁。
    """
    global _INSTANCE_FH
    if os.name != "nt":          # 只在 Windows 上有这个风险（SO_REUSEADDR 语义）
        return True, ""
    try:
        from src import config
        p = config.user_dir() / "core.lock"
    except Exception as e:       # noqa: BLE001  取不到目录就不拦，别把启动搞挂
        return True, "lock skipped: %r" % (e,)
    fh = None
    try:
        fh = open(p, "a+b")
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except Exception:            # noqa: BLE001
        try:
            if fh is not None:
                fh.close()
        except Exception:        # noqa: BLE001
            pass
        return False, ("另一个内核已在运行（数据目录 %s）——它很可能就是"
                       "上一次没退干净的残留进程，请先在任务管理器里结束 "
                       "xk-core.exe 再启动" % p.parent)
    try:
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()).encode())
        fh.flush()
    except Exception:            # noqa: BLE001
        pass
    _INSTANCE_FH = fh            # 进程存活期间一直持有
    return True, ""


def _watch_parent_stdin() -> None:
    """盯住 stdin：壳一死，管道关闭，read 返回 b"" → 内核退出。

    ★ 为什么需要它：壳里虽然监听了 RunEvent::Exit 去 kill 子进程，但
      **被任务管理器强杀、崩溃、或 kill 掉进程时那个回调不会跑**，sidecar 就
      成了孤儿。实测踩过：残留的 xk-core.exe 一直占着
      target\\release\\xk-core.exe，下一次编译时 tauri-build 要覆盖这个文件，
      `fs::remove_file` 直接 PermissionDenied，整个构建在第 3 步失败。
      父进程死 → 它持有的管道写端关闭 → 这里读到 EOF，是操作系统级保证，
      不依赖任何回调。只在壳拉起时启用（--parent-watch），手动跑命令行不受影响。
    """
    import threading

    def run() -> None:
        try:
            while True:
                chunk = sys.stdin.buffer.read(1)
                if not chunk:
                    break
        except Exception:
            pass
        log.warning("stdin 已关闭（壳已退出），内核随之退出")
        # 先跟教师端打个招呼（"我下线了"），再卸练习盘：
        # os._exit 之后没有任何机会发网络包了。
        _say_goodbye()
        # 练习盘要先卸：os._exit 不走 atexit，残留 Z: 会留在学生机上
        _unmount_drive()
        # 用 os._exit：uvicorn 的 asyncio 循环此时未必能优雅收尾，直接退更干净
        os._exit(0)

    threading.Thread(target=run, name="parent-watch", daemon=True).start()


def main(argv=None) -> int:
    args = _parse_args(argv)

    # ★ 6.4.1：更新包 / 撤外置界面是**离线动作**，在起服务、挂练习盘之前就结束，
    #   跑完直接 return —— 绝不能让"应用更新"顺手起一个内核、抢走 19100/19101。
    if args.apply_update or args.drop_web:
        from core import update as kupd
        if args.drop_web:
            print(kupd.drop_web(args.entry))
            return 0
        return kupd.cli(
            [args.apply_update]
            + (["--entry", args.entry] if args.entry else [])
            + (["--bank-root", args.bank_root] if args.bank_root else [])
            + (["--check"] if args.check else [])
        )

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("拒绝启动：内核只允许绑定本机回环地址（当前 %s）" % args.host,
              file=sys.stderr)
        return 2

    # ★ 离线版开关必须在 config.set_mode() 之前设好：数据目录要据此切到
    #   XKPracticeOffline，且与联网学生端共用一台机器时不能互相清库。
    if args.offline:
        # 只设环境变量；KernelState.offline 由 core/app.py 的 lifespan 统一设置，
        # 避免在这里为「-m core.main」与「直接跑脚本」两种启动方式补导入分支。
        os.environ["XK_OFFLINE"] = "1"
    else:
        os.environ.pop("XK_OFFLINE", None)

    # ★ 运行模式必须在任何路径被取用之前设定（决定数据目录）
    from src import config
    if args.mode == "teach":
        config.set_mode("teach")
    elif args.mode == "teacher":
        config.set_mode("teacher")
    else:
        config.set_mode("student")
    os.environ["XK_MODE"] = args.mode
    if args.bank_root:
        # 必须在 config 首次读 banks_root() 之前设置（lifespan 里才加载题库，来得及）
        os.environ["XK_BANKS_ROOT"] = args.bank_root
    if args.teacher_port:
        # 教师端监听的端口：放在环境变量里给 lifespan 里的路由用
        os.environ["XK_TEACHER_PORT"] = str(args.teacher_port)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%H:%M:%S",
    )

    # ★ 单实例：第二个内核直接退出（理由见 _acquire_instance_lock）。
    ok, why = _acquire_instance_lock()
    if not ok:
        print("拒绝启动：" + why, file=sys.stderr, flush=True)
        try:
            from src import diaglog
            diaglog.log("kernel_already_running", why)
        except Exception:  # noqa: BLE001
            pass
        return 3
    if why:
        log.info("单实例锁：%s", why)

    token = args.token or secrets.token_urlsafe(32)
    if args.dev:
        token = token or "dev"

    from core.app import create_app  # 绝对导入：PyInstaller 以本文件为入口时也能跑
    app = create_app(token=token, dev=args.dev)

    # 先 bind 拿到真实端口，再把 socket 交给 uvicorn —— 避免"先查空闲端口再绑定"的竞态
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    sock.listen(128)
    sock.setblocking(False)
    port = sock.getsockname()[1]

    import uvicorn
    cfg = uvicorn.Config(app, log_config=None, access_log=False,
                         lifespan="on", loop="asyncio")
    server = uvicorn.Server(cfg)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    if args.parent_watch:
        _watch_parent_stdin()

    # ★ stdout 只给协议行：Tauri 逐行扫描 XKREADY，其他日志一律走 stderr
    ready = {"port": port, "token": token, "pid": os.getpid(),
             "api": kstate.API_VERSION, "t": int(time.time())}
    print("XKREADY " + json.dumps(ready, ensure_ascii=False), flush=True)
    logging.getLogger("xk.core").info("内核监听 127.0.0.1:%d（mode=%s）", port, args.mode)

    try:
        loop.run_until_complete(server.serve(sockets=[sock]))
    except KeyboardInterrupt:
        pass
    finally:
        _say_goodbye()            # 告诉教师端"我下线了"（正常退出路径）
        _unmount_drive()          # 正常退出也要卸练习盘
        try:
            sock.close()
        except Exception:
            pass
        loop.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
