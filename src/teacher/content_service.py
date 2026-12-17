"""5.10 内容服务：把当前题库整包发给学生端（HTTP，默认 19101）。

为什么单开端口
--------------
19100 是「一帧一连接 + 一行 JSON」的小信令通道（``src/netproto.py:41-56``），
塞不下 5.83 MB 的二进制包。当年 5.2.0 就是这么分的
（``docs/归档/5.2.0-架构设计.md`` §1.2 第三条：19100 只传小信令，素材走独立端口）。
独立端口还有个实打实的好处：**内容服务出问题不影响成绩上报与轮询**。

安全口径
--------
只监听局域网，暂不做鉴权。题库本来就随安装包发到每台机器，这一步不新增暴露面；
真正敏感的判分规则在台阶 3 单独加密（见 ``docs/5.10-学生端瘦壳重启设计（草案）.md`` §4.4）。

接口
----
  GET /manifest      → {ok, version, size, sha256, name, count, at, enc, key}
  GET /content.pkg   → 内容包（台阶 3 起默认是 XKE1 混淆包；``enc`` 为空即原样 zip）
  GET /health        → {ok: true}

台阶 3（落盘混淆）
------------------
``content_crypto`` 的 XOR-SHAKE 混淆，密钥存在教师端 ``content_key.json``，
随 ``manifest`` 下发给学生端；学生端不落密钥、只在内存里解成 zip 再解压。
**它不是密码学意义上的加密**，边界写在 ``src/content_crypto.py`` 顶部。
开关：环境变量 ``XK_CONTENT_ENCRYPT=0`` 或构造参数 ``encrypt=False`` → 退回
明文（A 方案），学生端两种都能收（认 ``enc`` 字段）。

版本怎么算
----------
对题库目录下所有文件取 ``(相对路径, 大小, 内容 sha256)`` 排序后再 sha256。
7.7 MB 全量哈希约 30~60 ms，只在 manifest 请求时算一次并缓存；
换题库后第一次请求会重算并重打包，之后一直命中缓存。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src import content_crypto

DEFAULT_PORT = 19101
PKG_NAME = "content.pkg"


class ContentService:
    """把「当前题库目录」变成一个只读 HTTP 包源。

    ``bank_dir_provider`` 返回题库目录（None = 还没有题库）。默认取
    ``src.config.current_bank()``，测试里可以注入别的目录。
    """

    def __init__(self, bank_dir_provider=None, port: int = DEFAULT_PORT,
                 cache_dir: Path | None = None, host: str = "0.0.0.0",
                 encrypt: bool | None = None, key: str | None = None):
        self.port = int(port)
        self.host = host
        self._provider = bank_dir_provider
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self._encrypt = encrypt           # None = 看环境变量，默认开
        self._key: str = key or ""
        self._lock = threading.Lock()
        self._manifest: dict | None = None
        self._pkg: Path | None = None
        # ★ 5.10：一堂课钉住一个版本。
        #   学生开机拉包的那一刻起，本堂课的题库就固定了 —— 中途老师改了题库
        #   不会让"后开机的机器拿到新题、先开机的机器还是旧题"，也不会让
        #   判分规则在课中变掉。改题要下课后 unpin() 或重启教师端才生效。
        self._pinned: str = ""
        self._by_version: dict[str, dict] = {}
        self._srv: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.last_error = ""

    # ------------------------------------------------------------------ 内部
    def _bank_dir(self) -> Path | None:
        if self._provider is not None:
            d = self._provider()
        else:
            from src import config
            d = config.current_bank()
        return Path(d) if d else None

    def _resolve_cache(self) -> Path:
        if self._cache_dir:
            d = self._cache_dir
        else:
            from src import config
            d = Path(config.user_dir()) / "contentcache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _fingerprint(root: Path) -> str:
        """内容指纹：路径 + 大小 + 内容哈希，排序后汇总。"""
        h = hashlib.sha256()
        files = sorted(p for p in root.rglob("*") if p.is_file())
        for p in files:
            rel = p.relative_to(root).as_posix()
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            fh = hashlib.sha256()
            with p.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    fh.update(chunk)
            h.update(fh.digest())
            h.update(b"\0")
        return h.hexdigest()[:16]

    def _pack(self, root: Path, version: str) -> tuple[Path, str, int]:
        """打包（+混淆）并算 sha256；已存在同版本同密钥的包就直接复用。"""
        cache = self._resolve_cache()
        enc = self.encrypt_enabled()
        tag = "plain" if not enc else content_crypto.key_tag(self.key()).hex()
        pkg = cache / ("%s-%s-%s-%s" % (root.name[:24] or "bank", version, tag, PKG_NAME))
        if pkg.exists() and pkg.stat().st_size > 0:
            return pkg, self._sha256_file(pkg), pkg.stat().st_size

        tmp = pkg.with_suffix(".part")
        zip_tmp = pkg.with_suffix(".ziptmp")
        with zipfile.ZipFile(zip_tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for p in sorted(x for x in root.rglob("*") if x.is_file()):
                zf.write(p, p.relative_to(root).as_posix())
        if enc:
            content_crypto.encrypt_file(zip_tmp, tmp, self.key())
            try:
                zip_tmp.unlink()
            except OSError:
                pass
        else:
            os.replace(zip_tmp, tmp)
        os.replace(tmp, pkg)
        return pkg, self._sha256_file(pkg), pkg.stat().st_size

    # ------------------------------------------------------- 台阶 3：落盘混淆
    def encrypt_enabled(self) -> bool:
        if self._encrypt is not None:
            return bool(self._encrypt)
        return os.environ.get("XK_CONTENT_ENCRYPT", "1").strip() not in ("0", "off", "false")

    def key(self) -> str:
        if not self._key:
            self._key = content_crypto.load_or_create_key(self._resolve_cache().parent)
        return self._key

    @staticmethod
    def _sha256_file(p: Path) -> str:
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    # ------------------------------------------------------------------ 对外
    def manifest(self, force: bool = False) -> dict:
        """当前题库的清单；换题库后会自动重算、重打包。

        ★ 5.10：一旦钉住（本堂课第一次出清单），后续一律返回**钉住的那个版本**，
        即使题库文件已经变了 —— 保证一堂课内全班拿到的是同一份题与同一套规则。
        """
        root = self._bank_dir()
        if root is None or not root.is_dir():
            return {"ok": False, "reason": "还没有题库"}
        with self._lock:
            pinned = self._pinned
            if pinned and pinned in self._by_version:
                meta = self._by_version[pinned]
                self._pkg = Path(meta["_pkg"])
                return self._public(meta)
            if self._manifest and not force:
                # 目录没动过（大小 + mtime 粗判）就直接返回缓存，避免每次请求都全量哈希
                if self._manifest.get("_sig") == self._dir_sig(root):
                    return self._public(self._manifest)
            try:
                version = self._fingerprint(root)
                pkg, sha, size = self._pack(root, version)
                enc = self.encrypt_enabled()
                self._pkg = pkg
                self._manifest = {
                    "ok": True,
                    "version": version,
                    "size": size,
                    "sha256": sha,
                    "name": root.name,
                    "count": sum(1 for _ in root.rglob("*") if _.is_file()),
                    "at": int(time.time()),
                    # 台阶 3：enc 非空表示包是 XKE1 混淆包，key 是解它的密钥。
                    # 明文模式两项都为空 —— 学生端按 enc 判断，两种都能收。
                    "enc": "xke1" if enc else "",
                    "key": self.key() if enc else "",
                    "_sig": self._dir_sig(root),
                    "_pkg": str(pkg),
                }
                self._by_version[version] = self._manifest
                if not self._pinned:
                    self._pinned = version
                return self._public(self._manifest)
            except Exception as e:  # noqa: BLE001  内容服务不能把教师端拖死
                self.last_error = repr(e)
                return {"ok": False, "reason": "打包失败：%s" % e}

    def version_cached(self) -> str:
        """已算好的版本号（O(1)，给每 2.5 秒一次的心跳用）。

        没算过返回空串：调用方按"还不知道"处理，不要在这里触发打包。
        """
        with self._lock:
            return str(self._pinned or (self._manifest or {}).get("version") or "")

    def unpin(self) -> str:
        """下课后放开版本锁，让题库修改生效；返回释放后的新版本。"""
        with self._lock:
            self._pinned = ""
            self._manifest = None
        return str(self.manifest().get("version") or "")

    def warm_up(self) -> None:
        """后台预热一次清单（教师端刚起来、还没学生来拉时就能报出版本）。"""
        def _go():
            try:
                self.manifest()
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_go, name="xk-content-warm", daemon=True).start()

    @staticmethod
    def _dir_sig(root: Path) -> str:
        h = hashlib.sha256()
        for p in sorted(x for x in root.rglob("*") if x.is_file()):
            st = p.stat()
            h.update(p.relative_to(root).as_posix().encode("utf-8"))
            h.update(str(st.st_size).encode())
            h.update(str(int(st.st_mtime)).encode())
        return h.hexdigest()[:16]

    @staticmethod
    def _public(m: dict) -> dict:
        return {k: v for k, v in m.items() if not k.startswith("_")}

    def pkg_path(self) -> Path | None:
        return self._pkg

    # ------------------------------------------------------------------ 服务
    def start(self) -> int:
        """起 HTTP 服务，返回实际端口（端口被占时顺延）。"""
        svc = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"   # 关掉 keep-alive，学生端拉完即断

            def log_message(self, *a):      # 不污染教师端日志
                pass

            def _json(self, obj, code=200):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):               # noqa: N802
                path = self.path.split("?")[0]
                if path == "/health":
                    return self._json({"ok": True, "port": svc.port})
                if path == "/manifest":
                    return self._json(svc.manifest())
                if path == "/content.pkg":
                    pkg = svc.pkg_path()
                    if pkg is None:
                        m = svc.manifest()
                        pkg = svc.pkg_path()
                    if pkg is None or not pkg.exists():
                        return self._json({"ok": False, "reason": "没有可发的内容包"},
                                          code=404)
                    size = pkg.stat().st_size
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(size))
                    self.end_headers()
                    try:
                        with pkg.open("rb") as f:
                            for chunk in iter(lambda: f.read(1 << 20), b""):
                                self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return None
                return self._json({"ok": False, "reason": "未知路径"}, code=404)

        last = ""
        for port in range(self.port, self.port + 10):
            try:
                srv = ThreadingHTTPServer((self.host, port), Handler)
                srv.daemon_threads = True
                self._srv = srv
                self.port = port
                self._thread = threading.Thread(target=srv.serve_forever,
                                                kwargs={"poll_interval": 0.2},
                                                daemon=True, name="xk-content")
                self._thread.start()
                return port
            except OSError as e:
                last = str(e)
                continue
        raise OSError("内容服务起不来（19101-19110 都被占）：%s" % last)

    def stop(self) -> None:
        if self._srv:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception:  # noqa: BLE001
                pass
            self._srv = None
        self._thread = None