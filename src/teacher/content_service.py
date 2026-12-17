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
  GET /manifest      → {ok, version, size, sha256, name, count, at}
  GET /content.pkg   → 题库 zip（带 Content-Length，便于学生端算进度）
  GET /health        → {ok: true}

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

DEFAULT_PORT = 19101
PKG_NAME = "content.pkg"


class ContentService:
    """把「当前题库目录」变成一个只读 HTTP 包源。

    ``bank_dir_provider`` 返回题库目录（None = 还没有题库）。默认取
    ``src.config.current_bank()``，测试里可以注入别的目录。
    """

    def __init__(self, bank_dir_provider=None, port: int = DEFAULT_PORT,
                 cache_dir: Path | None = None, host: str = "0.0.0.0"):
        self.port = int(port)
        self.host = host
        self._provider = bank_dir_provider
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self._lock = threading.Lock()
        self._manifest: dict | None = None
        self._pkg: Path | None = None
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
        """打包成 zip 并算 sha256；已存在同版本包就直接复用。"""
        cache = self._resolve_cache()
        pkg = cache / ("%s-%s-%s" % (root.name[:24] or "bank", version, PKG_NAME))
        if pkg.exists() and pkg.stat().st_size > 0:
            return pkg, self._sha256_file(pkg), pkg.stat().st_size

        tmp = pkg.with_suffix(".part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for p in sorted(x for x in root.rglob("*") if x.is_file()):
                zf.write(p, p.relative_to(root).as_posix())
        os.replace(tmp, pkg)
        return pkg, self._sha256_file(pkg), pkg.stat().st_size

    @staticmethod
    def _sha256_file(p: Path) -> str:
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    # ------------------------------------------------------------------ 对外
    def manifest(self, force: bool = False) -> dict:
        """当前题库的清单；换题库后会自动重算、重打包。"""
        root = self._bank_dir()
        if root is None or not root.is_dir():
            return {"ok": False, "reason": "还没有题库"}
        with self._lock:
            if self._manifest and not force:
                # 目录没动过（大小 + mtime 粗判）就直接返回缓存，避免每次请求都全量哈希
                if self._manifest.get("_sig") == self._dir_sig(root):
                    return self._public(self._manifest)
            try:
                version = self._fingerprint(root)
                pkg, sha, size = self._pack(root, version)
                self._pkg = pkg
                self._manifest = {
                    "ok": True,
                    "version": version,
                    "size": size,
                    "sha256": sha,
                    "name": root.name,
                    "count": sum(1 for _ in root.rglob("*") if _.is_file()),
                    "at": int(time.time()),
                    "_sig": self._dir_sig(root),
                }
                return self._public(self._manifest)
            except Exception as e:  # noqa: BLE001  内容服务不能把教师端拖死
                self.last_error = repr(e)
                return {"ok": False, "reason": "打包失败：%s" % e}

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
                    self.send_header("Content-Type", "application/zip")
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