# -*- coding: utf-8 -*-
"""6.4.1 学生端程序自更新：**学生端只留壳，内容是壳+内核从教师端拉来的**。

一句话分工
----------
    · 教师机：老师把网盘下的 `.xkupd` 丢进 `%LOCALAPPDATA%\\XKTeacher\\update\\`，
      19101 的 `/update/manifest`、`/update/pkg` 就开始对外发布（见 content_service）；
    · 学生机：**本模块**开机后自己问一句"有没有比我新的"，有就下载、校验、落盘；
    · 落盘不换正在跑的东西：新内核落新版本目录，只改 `current.json`，
      **下次启动生效**（下一次开机就是这个班最新的版本）。
    · 学生端安装包里那份内核从此只当"引导 + 兜底"：拉不到教师端、或者教师端包坏了，
      照样能上课（这正是 6.4.0 那条"外置失败回退内置"留的后路）。

为什么不在上课时热重启内核
--------------------------
内核一重启，端口就变、前端要重连、练习盘要重挂、学生做到一半的题会丢上下文。
所以本模块只做"落盘 + 标记待生效"，切换时机交给下一次启动。

用法：由 core/app.py 的 lifespan 在学生模式自动拉起，不需要人工调。
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from src.content_sync import DEFAULT_CONTENT_PORT, PORT_TRIES  # noqa: F401

INTERVAL = 15 * 60      # 15 分钟问一次（开机那一次最关键，其余是兜底）
TIMEOUT = 8


def _ver_tuple(v: str) -> tuple:
    out = []
    for part in str(v).split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


class AppUpdateSync:
    """学生端"程序更新"拉取器（只跑学生模式；讲题/离线不跑）。"""

    def __init__(self, discover=None, entry: str = "student"):
        self._discover = discover
        self.entry = entry
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state = {
            "phase": "idle", "message": "", "remote": "", "local": "",
            "teacher": "", "at": 0, "applied": "",
        }

    # ---------------------------------------------------------------- 状态
    def _set(self, **kw):
        with self._lock:
            self._state.update(kw)
            self._state["at"] = int(time.time())

    def status(self) -> dict:
        with self._lock:
            return dict(self._state)

    # ---------------------------------------------------------------- 工具
    def local_version(self) -> str:
        """本机**已装**的外置内核版本（没有外置就是空串）。"""
        try:
            from core.update import kernel_dir
            p = kernel_dir(self.entry) / "current.json"
            if p.is_file():
                return str(json.loads(p.read_text(encoding="utf-8")).get("version") or "")
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _running_version(self) -> str:
        try:
            from src import version
            return version.VERSION
        except Exception:  # noqa: BLE001
            return ""

    def _find_teacher(self):
        fn = self._discover
        if fn is None:
            from src import netproto
            fn = netproto.discover
        try:
            hit = fn()
        except Exception:  # noqa: BLE001
            hit = None
        if not hit:
            return "", None
        host = hit[0] if isinstance(hit, (tuple, list)) else str(hit)
        for port in range(DEFAULT_CONTENT_PORT, DEFAULT_CONTENT_PORT + PORT_TRIES):
            try:
                with urllib.request.urlopen("http://%s:%d/health" % (host, port),
                                            timeout=1.2) as r:
                    if r.status == 200:
                        return host, port
            except Exception:  # noqa: BLE001
                continue
        return host, None

    @staticmethod
    def _get_json(url: str) -> dict:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))

    @staticmethod
    def _download(url: str, dst: Path, expect_size: int = 0) -> None:
        with urllib.request.urlopen(url, timeout=60) as r, open(dst, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        if expect_size and dst.stat().st_size != expect_size:
            raise OSError("下载不完整：%d / %d" % (dst.stat().st_size, expect_size))

    # ---------------------------------------------------------------- 主体
    def run_once(self) -> bool:
        """问一次、比一次、有新的就装。返回 True = 已是最新（或无需更新）。"""
        local = self.local_version() or self._running_version()
        self._set(phase="discover", message="正在找教师端", local=local)
        host, port = self._find_teacher()
        if not host:
            self._set(phase="waiting", message="没找到教师端（不重试到天荒地老，15 分钟后再问）")
            return False
        if not port:
            self._set(phase="waiting", teacher=host,
                      message="找到教师机 %s，但内容端口没响应（防火墙？）" % host)
            return False
        self._set(teacher=host)
        try:
            m = self._get_json("http://%s:%d/update/manifest" % (host, port))
        except Exception as e:  # noqa: BLE001
            self._set(phase="error", message="更新清单请求失败：%s" % e)
            return False
        if not m.get("ok"):
            self._set(phase="error", message="教师端更新清单异常：%s" % m.get("reason", ""))
            return False
        pkg = m.get("pkg")
        if not pkg:
            self._set(phase="done", message="教师机没有更新包（用安装包自带的内核/界面）")
            return True
        remote = str(pkg.get("version") or "")
        self._set(remote=remote)
        if self.entry not in (pkg.get("entries") or []):
            self._set(phase="done",
                      message="教师机的包不含本端（%s），忽略" % self.entry)
            return True
        if local and _ver_tuple(remote) <= _ver_tuple(local):
            self._set(phase="done", message="已是最新（%s）" % local)
            return True

        # 壳太老就别硬装（装了也读不懂新包）
        min_shell = str(pkg.get("min_shell") or "")
        shell = os.environ.get("XK_APP_VERSION", "") or self._running_version()
        if min_shell and shell and _ver_tuple(shell) < _ver_tuple(min_shell):
            self._set(phase="blocked",
                      message="这个包要求壳 ≥ %s，本机 %s：先重装安装包" % (min_shell, shell))
            return False

        size_mb = (pkg.get("size") or 0) / 1048576
        self._set(phase="download", message="正在下载更新包 %.1f MB" % size_mb)
        tmpdir = Path(tempfile.mkdtemp(prefix="xkupd-dl-"))
        dst = tmpdir / str(pkg.get("name") or "update.xkupd")
        try:
            self._download("http://%s:%d/update/pkg" % (host, port), dst, pkg.get("size") or 0)
            got = hashlib.sha256(dst.read_bytes()).hexdigest()
            if pkg.get("sha256") and got != pkg["sha256"]:
                self._set(phase="error", message="更新包哈希不符，已丢弃（重下一轮再试）")
                return False
        except Exception as e:  # noqa: BLE001
            self._set(phase="error", message="下载失败：%s" % e)
            return False

        self._set(phase="apply", message="校验并落盘")
        try:
            from core import update as kupd
            bank = None
            try:
                from src import config
                b = config.current_bank()
                if not b:
                    # 壳拉起内核时带 --bank-root，main.py 会落到这个环境变量上
                    b = os.environ.get("XK_BANKS_ROOT", "")
                bank = Path(b) if b else None
            except Exception:  # noqa: BLE001
                bank = None
            rep = kupd.apply(dst, entry=self.entry, bank_root=bank)
            self._set(phase="done", applied=rep.get("version", ""),
                      message="已装好 %s，**下次启动生效**（这堂课照旧用当前版本）"
                              % rep.get("version"))
            return True
        except SystemExit as e:
            self._set(phase="error", message="包被拒：%s" % e)
            return False
        except Exception as e:  # noqa: BLE001
            self._set(phase="error", message="装包失败：%s" % e)
            return False
        finally:
            for p in tmpdir.glob("*"):
                try:
                    p.unlink()
                except OSError:
                    pass
            try:
                tmpdir.rmdir()
            except OSError:
                pass

    # ---------------------------------------------------------------- 线程
    def _loop(self):
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as e:  # noqa: BLE001
                self._set(phase="error", message="自更新异常：%s" % e)
            self._stop.wait(INTERVAL)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="xk-app-update", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
