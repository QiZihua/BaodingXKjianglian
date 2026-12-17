"""5.10 学生端内容同步：开机从教师端整包拿题库，**上课过程零网络依赖**。

为什么是"整包"而不是"逐题去取"
--------------------------------
逐题远程取会把课堂判分绑在网络调用上：取不到 → 判不了分 → 卡住全班。
整包只在开机那一刻发生一次（实测 60 台千兆约 3 秒，见
``docs/5.10-台阶0-容量实测.md``），之后判分全在本机。教师端中途挂了也
不影响已经开机的机器答完交卷。

链路
----
1. ``netproto.discover()`` 找教师端（沿用现有 UDP 广播，不新增发现机制）
2. ``GET http://<教师机>:19101/manifest`` 问版本
3. 版本不同 → 下 ``/content.pkg`` → 校验 sha256
4. 解压到临时目录 → 原子替换题库目录 → 回调让内核重新载入

失败一律不阻断：状态写进 ``status()``，后台每 10 秒重试。内核照常可用。

台阶 3：包里可能是 XKE1 混淆包
------------------------------
``manifest.enc`` 非空时，下回来的是混淆包，用 ``manifest.key`` 在**内存/临时文件**
里解成 zip 再解压；密钥不写进 ``content_version.json``，也不留在磁盘上
（临时文件解压完即删）。教师端把开关关掉（``XK_CONTENT_ENCRYPT=0``）时
``enc`` 为空，这里按老样子直接当 zip 用 —— 旧教师端 + 新学生端也照此兼容。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from src import content_crypto

DEFAULT_CONTENT_PORT = 19101
PORT_TRIES = 10                 # 教师端端口被占时会顺延，学生端跟着试
RETRY_GAP = 10.0                # 教师端不在时的重试间隔（秒）
# ★ 等多久还没见到教师端就自动降级为"单机模式"（用本地题库）。
#   机房场景教师端一定在，等就对了；但学生在家用、老师单机演示时没有教师端，
#   不给这条兜底就会**永远进不去界面**。设计草案里的"不留跳过按钮"针对的是
#   "让人手点跳过"，不是"永远卡死"——这里是自动降级，不需要人操作。
WAIT_GIVE_UP_SEC = 180.0


class ContentSync:
    """后台同步器。``status()`` 是给 ``/api/boot/progress`` 读的只读快照。"""

    def __init__(self, banks_root: Path | None = None,
                 version_file: Path | None = None,
                 discover=None,
                 on_reload=None,
                 retry_gap: float = RETRY_GAP,
                 timeout: float = 8.0,
                 give_up_after: float = WAIT_GIVE_UP_SEC):
        self._banks_root = Path(banks_root) if banks_root else None
        self._version_file = Path(version_file) if version_file else None
        self._discover = discover
        self._on_reload = on_reload
        self._retry_gap = retry_gap
        self._timeout = timeout
        self._give_up_after = float(give_up_after)

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._st = {
            "phase": "idle",        # idle/discover/manifest/download/unpack/reload/done/waiting/error
            "percent": 0,
            "message": "",
            "teacher": "",
            "port_ok": False,
            "attempts": 0,
            "started_at": 0.0,
            "waited_ms": 0,
            "version": "",          # 本地持有（指纹）
            "label": "",            # 本地持有的版本名（12-17 17:03）
            "remote": "",           # 教师端最新（指纹）
            "remote_label": "",     # 教师端最新（版本名）
            "error": "",
            "done": False,
            "degraded": False,      # True = 等到超时也没见到教师端，已切单机模式
        }

    # ------------------------------------------------------------------ 路径
    def banks_root(self) -> Path:
        if self._banks_root:
            return self._banks_root
        from src import config
        return Path(config.banks_root())

    def version_file(self) -> Path:
        if self._version_file:
            return self._version_file
        from src import config
        return Path(config.user_dir()) / "content_version.json"

    # ------------------------------------------------------------------ 状态
    def _set(self, **kw):
        with self._lock:
            self._st.update(kw)
            if self._st.get("started_at"):
                self._st["waited_ms"] = int((time.time() - self._st["started_at"]) * 1000)

    def status(self) -> dict:
        with self._lock:
            st = dict(self._st)
        if st.get("started_at"):
            st["waited_ms"] = int((time.time() - st["started_at"]) * 1000)
        return st

    def _read_local_version(self) -> str:
        try:
            obj = json.loads(self.version_file().read_text(encoding="utf-8"))
            return str(obj.get("version") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _read_local_label(self) -> str:
        try:
            obj = json.loads(self.version_file().read_text(encoding="utf-8"))
            return str(obj.get("label") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _write_local_version(self, version: str, name: str, label: str = ""):
        try:
            f = self.version_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            # 6.0：多存一个 label，学生端「关于」与同步提示都显示成时间
            f.write_text(json.dumps({"version": version, "name": name, "label": label,
                                     "at": int(time.time())}, ensure_ascii=False),
                         encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 网络
    def _find_teacher(self):
        """返回 (host, content_port)；找不到返回 (host, None)。"""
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
        # 内容端口：教师端从 19101 起顺延
        for port in range(DEFAULT_CONTENT_PORT, DEFAULT_CONTENT_PORT + PORT_TRIES):
            try:
                with urllib.request.urlopen(
                        "http://%s:%d/health" % (host, port), timeout=1.2) as r:
                    if r.status == 200:
                        return host, port
            except Exception:  # noqa: BLE001
                continue
        return host, None

    def _get_json(self, url: str) -> dict:
        with urllib.request.urlopen(url, timeout=self._timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    # ------------------------------------------------------------------ 主体
    def run_once(self) -> bool:
        """同步一轮。返回 True = 本地已是最新（无需下载也算）。"""
        self._set(phase="discover", percent=2, message="正在查找教师端",
                  error="", attempts=self.status()["attempts"] + 1)
        host, port = self._find_teacher()
        self._set(teacher=host, port_ok=bool(port))
        if not host:
            self._set(phase="waiting", percent=2, done=False,
                      message="没找到教师端，正在重试")
            return False
        if not port:
            self._set(phase="waiting", percent=4, done=False,
                      message="已找到教师机 %s，但内容端口没响应（防火墙？）" % host)
            return False

        self._set(phase="manifest", percent=6, message="正在核对题库版本")
        try:
            m = self._get_json("http://%s:%d/manifest" % (host, port))
        except Exception as e:  # noqa: BLE001
            self._set(phase="error", message="清单请求失败：%s" % e, error=repr(e))
            return False
        if not m.get("ok"):
            self._set(phase="error", message="教师端无题库：%s" % m.get("reason", ""))
            return False

        remote = str(m.get("version") or "")
        # 6.0：教师端给的是内容指纹 + 时间名字，界面上只显示名字
        remote_label = str(m.get("label") or "") or remote
        local = self._read_local_version()
        local_label = self._read_local_label() or local
        self._set(remote=remote, remote_label=remote_label,
                  version=local, label=local_label)
        if local and local == remote:
            self._set(phase="done", percent=100, done=True,
                      message="题库已是最新（%s）" % remote_label)
            return True

        # 下载
        self._set(phase="download", percent=10,
                  message="正在下载题库（%.1f MB）" % (m.get("size", 0) / 1048576))
        tmpdir = self.banks_root().parent / (self.banks_root().name + "_sync_tmp")
        if tmpdir.exists():
            shutil.rmtree(tmpdir, ignore_errors=True)
        tmpdir.mkdir(parents=True, exist_ok=True)
        pkg = tmpdir / "content.pkg"
        try:
            self._download("http://%s:%d/content.pkg" % (host, port), pkg, int(m.get("size") or 0))
        except Exception as e:  # noqa: BLE001
            self._set(phase="error", message="下载失败：%s" % e, error=repr(e))
            return False

        # 校验
        self._set(percent=80, message="正在校验")
        if m.get("sha256") and self._sha256(pkg) != m["sha256"]:
            self._set(phase="error", message="包校验不通过，已放弃本次同步")
            shutil.rmtree(tmpdir, ignore_errors=True)
            return False

        # 台阶 3：混淆包先解成 zip（密钥只在下发的那一次用到，不落盘）
        if str(m.get("enc") or ""):
            self._set(phase="unpack", percent=82, message="正在解包")
            plain = tmpdir / "content.zip"
            try:
                content_crypto.decrypt_file(pkg, plain, str(m.get("key") or ""))
            except Exception as e:  # noqa: BLE001
                self._set(phase="error", message="内容包解不开（密钥不匹配？）：%s" % e,
                          error=repr(e))
                shutil.rmtree(tmpdir, ignore_errors=True)
                return False
            try:
                pkg.unlink()
            except OSError:
                pass
            pkg = plain

        # 解压 + 原子替换
        self._set(phase="unpack", percent=84, message="正在解压")
        try:
            self._install(pkg, tmpdir, str(m.get("name") or "题库"), remote)
        except Exception as e:  # noqa: BLE001
            self._set(phase="error", message="安装失败：%s" % e, error=repr(e))
            shutil.rmtree(tmpdir, ignore_errors=True)
            return False

        # 让内核重新载入
        self._set(phase="reload", percent=94, message="正在载入题库")
        if self._on_reload:
            try:
                self._on_reload()
            except Exception as e:  # noqa: BLE001
                self._set(phase="error", message="载入失败：%s" % e, error=repr(e))
                return False

        self._write_local_version(remote, str(m.get("name") or ""), remote_label)
        self._set(phase="done", percent=100, done=True, version=remote,
                  label=remote_label, message="题库已更新到 %s" % remote_label)
        return True

    def _download(self, url: str, dst: Path, expect: int):
        with urllib.request.urlopen(url, timeout=self._timeout) as r, dst.open("wb") as f:
            got = 0
            total = expect or int(r.headers.get("Content-Length") or 0)
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total:
                    # 下载占 10%~80%
                    pct = 10 + int(70 * got / total)
                    self._set(percent=min(pct, 80))

    @staticmethod
    def _sha256(p: Path) -> str:
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def _install(self, pkg: Path, tmpdir: Path, name: str, version: str):
        """解压到 tmp → 整体搬到题库目录下，先改旧名再替换，失败可回退。"""
        safe = _safe_name(name) or ("bank-" + version)
        stage = tmpdir / "stage"
        stage.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(pkg) as zf:
            for member in zf.infolist():
                target = (stage / member.filename).resolve()
                if not str(target).startswith(str(stage.resolve())):
                    raise ValueError("包里有越界路径：%s" % member.filename)
            zf.extractall(stage)

        root = self.banks_root()
        root.mkdir(parents=True, exist_ok=True)
        dst = root / safe
        old = None
        if dst.exists():
            old = root / (safe + ".old_%d" % int(time.time()))
            dst.rename(old)
        stage.rename(dst)          # 同一分区内，原子
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
        shutil.rmtree(tmpdir, ignore_errors=True)
        try:
            from src import config
            config.reset_cache()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 生命周期
    def _loop(self, once: bool):
        while not self._stop.is_set():
            try:
                ok = self.run_once()
            except Exception as e:  # noqa: BLE001  兜底：线程不能死
                self._set(phase="error", message="同步异常：%s" % e, error=repr(e))
                ok = False
            if once:
                return
            if ok:
                return
            # 一直没见到教师端 → 超时后自动降级，别让界面永远卡在等待上
            waited = self.status().get("waited_ms", 0) / 1000.0
            if waited >= self._give_up_after and not self.status().get("port_ok"):
                self._set(phase="done", percent=100, done=True, degraded=True,
                          message="未找到教师端，已按单机模式使用本地题库")
                return
            self._stop.wait(self._retry_gap)

    def start(self, once: bool = False):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._set(started_at=time.time(), phase="discover", percent=1,
                  message="准备同步题库", done=False, error="")
        self._thread = threading.Thread(target=self._loop, args=(once,),
                                        daemon=True, name="xk-content-sync")
        self._thread.start()

    def stop(self):
        self._stop.set()


def local_version() -> str:
    """本机开机同步到的题库版本（没有同步过 / 文件坏了都返回空串）。

    给 reporter 的心跳用：教师端靠它判断"这台机器是不是和本堂课同一份题"。
    读文件很轻，但心跳每 2.5 秒一次，调用方（reporter）自己做了 30 秒缓存。
    """
    try:
        from src import config
        f = Path(config.user_dir()) / "content_version.json"
        return str(json.loads(f.read_text(encoding="utf-8")).get("version") or "")
    except Exception:            # noqa: BLE001  拿不到就当没同步过
        return ""


def local_label() -> str:
    """本机这份题库的版本名（12-17 17:03），给「关于」窗口显示。

    老版本落盘的 content_version.json 里没有 label，那就退回空串，
    调用方自己退回显示指纹 —— 不能为了显示把整段逻辑搞脆。
    """
    try:
        from src import config
        f = Path(config.user_dir()) / "content_version.json"
        return str(json.loads(f.read_text(encoding="utf-8")).get("label") or "")
    except Exception:            # noqa: BLE001
        return ""


def _safe_name(s: str) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if c in bad else c for c in (s or "")).strip(" .")
    return out[:40]