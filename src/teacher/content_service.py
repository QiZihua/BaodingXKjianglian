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
        # 6.4.1：更新包 sha256 缓存（40 MB 的包每次请求都重算会把 19101 拖死）
        self._upd_cache: dict = {}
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
    def _iter_files(root: Path):
        """遍历要下发的内容文件。

        ★ 必须排除 ``__pycache__`` 与 ``*.pyc``：题库自带评分模块（``.judge/``）后，
          判分包一被加载就会在身边生成字节码缓存，而那会改变内容指纹 ——
          明明没改任何东西，全班却会因为"多了一堆 pyc"重新下载一遍。
        """
        for p in sorted(x for x in root.rglob("*") if x.is_file()):
            rel = p.relative_to(root)
            if "__pycache__" in rel.parts:
                continue
            if p.suffix.lower() in (".pyc", ".pyo"):
                continue
            yield p

    @staticmethod
    def _judge_meta(root: Path) -> dict:
        """题库自带评分模块的元信息（``.judge.json``），没有就空 dict。"""
        for cand in (root / ".judge.json", root / ".judge" / ".judge.json"):
            try:
                obj = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(obj, dict):
                    return obj
            except Exception:  # noqa: BLE001
                continue
        return {}

    @classmethod
    def _scan(cls, root: Path) -> tuple[str, dict[str, str]]:
        """一次遍历同时算出内容版本与逐文件摘要。

        版本算法与 5.10 台阶 1 完全一致（路径 + 内容 sha256 排序汇总），
        所以**版本号不会因为加了这个方法而变**；另外返回 ``{相对路径: sha256[:16]}``
        给「更新总结」做差异对比用 —— 原先只算汇总、不留明细，这里顺手存下来。
        """
        h = hashlib.sha256()
        files: dict[str, str] = {}
        for p in cls._iter_files(root):
            rel = p.relative_to(root).as_posix()
            fh = hashlib.sha256()
            with p.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    fh.update(chunk)
            digest = fh.digest()
            files[rel] = digest.hex()[:16]
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(digest)
            h.update(b"\0")
        return h.hexdigest()[:16], files

    @classmethod
    def _fingerprint(cls, root: Path) -> str:
        """内容指纹：路径 + 大小 + 内容哈希，排序后汇总。"""
        return cls._scan(root)[0]

    # ------------------------------------------------- 更新总结：上一版明细
    def _files_file(self) -> Path:
        """上一版内容包的文件明细（给「更新总结」对比用）。

        放在内容包缓存的同级目录，测试注入 cache_dir 时自然隔离。
        """
        return self._resolve_cache().parent / "content_last_files.json"

    def _load_last(self) -> dict:
        try:
            obj = json.loads(self._files_file().read_text(encoding="utf-8"))
            return obj if isinstance(obj, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _save_last(self, meta: dict, files: dict[str, str]) -> None:
        try:
            f = self._files_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({
                "version": str(meta.get("version") or ""),
                "size": int(meta.get("size") or 0),
                "name": str(meta.get("name") or ""),
                "at": int(meta.get("at") or time.time()),
                "files": files,
            }, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001  写不下去不影响出包
            pass

    # ------------------------------------------------- 内容版本的人读名字
    # 「41ddfb76」拿来比对是对的（改一个字节就变），但老师看界面时看不出
    # 哪个新哪个旧 —— 两个 8 位十六进制并排，观感上几乎是同一个东西。
    # 所以给每个指纹记一个「第一次启用它的时刻」，界面显示成「12-17 17:03」。
    # ★ 指纹本身一点不动：学生端 if_ver、打包缓存、节流判定全还按 version 走。
    def _label_file(self) -> Path:
        return self._resolve_cache().parent / "content_labels.json"

    def _labels(self) -> dict:
        try:
            obj = json.loads(self._label_file().read_text(encoding="utf-8"))
            return obj if isinstance(obj, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _label_of(self, version: str, at: int | None = None) -> str:
        """指纹 → 时间名字；第一次见到这个指纹时用 ``at``（缺省现在）记下来。

        好处是名字稳定且可逆：同一份内容反复重新生成，名字不变（老师不会以为
        又变了）；换回以前用过的那一套，名字也回到当初那一刻（一眼认出"这是上次那版"）。
        """
        if not version:
            return ""
        m = self._labels()
        hit = m.get(version)
        if isinstance(hit, dict) and hit.get("label"):
            return str(hit["label"])
        ts = int(at or time.time())
        label = time.strftime("%m-%d %H:%M", time.localtime(ts))
        # 同一分钟里连着换两次内容，两个版本会显示成同一个名字 —— 这种情况
        # 补上秒。平时不补，保持「12-17 17:03」这种短格式。
        if any(str(v.get("label") or "") == label
               for v in m.values() if isinstance(v, dict)):
            label = time.strftime("%m-%d %H:%M:%S", time.localtime(ts))
        m[version] = {"label": label, "at": ts}
        if len(m) > 40:  # 只留最近的，防止这个文件无限长大
            keep = sorted(m.items(), key=lambda kv: int((kv[1] or {}).get("at") or 0))[-40:]
            m = dict(keep)
        try:
            f = self._label_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001  写不下去只影响显示，不影响出包
            pass
        return label

    def _diff(self, old: dict, version: str, files: dict[str, str],
              size: int, cost_ms: int) -> dict:
        """新旧文件明细的差异：新增 / 删除 / 改动 / 未变。"""
        prev = (old or {}).get("files") or {}
        cur = set(files)
        had = set(prev)
        added = sorted(cur - had)
        removed = sorted(had - cur)
        changed = sorted(k for k in (cur & had) if files[k] != prev[k])
        old_ver = str((old or {}).get("version") or "")
        return {
            "first": not prev,
            "old_version": old_ver,
            "new_version": version,
            # 界面上「内容版本」只显示这两个时间名字；指纹留在 tooltip / 文档里
            "old_label": self._label_of(old_ver, int((old or {}).get("at") or 0)) if old_ver else "",
            "new_label": self._label_of(version),
            "added": added,
            "removed": removed,
            "changed": changed,
            "same": len(cur & had) - len(changed),
            "files": len(cur),
            "old_size": int((old or {}).get("size") or 0),
            "new_size": int(size or 0),
            "cost_ms": int(cost_ms),
        }

    def _ensure_preset(self, root: Path):
        """题库目录里必须有"跟当前 mdb 对得上"的转储（6.4.3 起随内容包下发）。

        为什么放在教师端生成：教师机本来就要读库讲题（有 64 位 ACE），
        而学生机是机房那批只装 32 位 Office 的机器 —— 让它们去直读 .mdb
        必然「题库未加载」。学生端不带题库以后，这份转储是它唯一能零驱动读题的路。

        失败要**退避**：机房 60 台机器开机同时来问 manifest，教师机要是没驱动，
        每台都去撞一次 ODBC 会把 19101 拖住。所以失败后 10 分钟内不再试。
        """
        try:
            mdb = root / "question.mdb"
            if not mdb.is_file():
                return None
            st = mdb.stat()
            sig = (st.st_size, int(st.st_mtime))
            ok = getattr(self, "_preset_ok", "")
            if getattr(self, "_preset_sig", None) == sig and ok and Path(ok).is_file():
                return Path(ok)
            if time.time() - float(getattr(self, "_preset_try", 0.0)) < 600:
                return None
            self._preset_try = time.time()
            from src import mdbload
            out = mdbload.ensure_preset(root)
            if out:
                self._preset_ok = str(out)
                self._preset_sig = sig
            return out
        except Exception as e:  # noqa: BLE001  转储生成失败不能把内容服务拖死
            self.last_error = "题库转储生成失败：%r" % (e,)
            return None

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
            for p in self._iter_files(root):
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

    # ------------------------------------------------------ 6.4.1 程序更新包
    # ★ 分工：更新包只换「内核 + 规则 + 前端」，题库继续走 /manifest 这条老路。
    #   老师把网盘下来的 .xkupd 丢进 XKTeacher\update\ 即自动对外发布，
    #   学生端开机自己问"有没有比我新的"（src/app_update_sync.py）。
    def update_dir(self) -> Path:
        from src import config
        d = Path(config.user_dir()) / "update"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def update_manifest(self) -> dict:
        """最新一个 .xkupd 的清单（没有包时 pkg=None，不是错误）。"""
        best: Path | None = None
        try:
            for p in self.update_dir().glob("*.xkupd"):
                if best is None or p.stat().st_mtime > best.stat().st_mtime:
                    best = p
        except OSError as e:
            return {"ok": False, "reason": "读更新目录失败：%s" % e}
        if best is None:
            return {"ok": True, "pkg": None, "dir": str(self.update_dir())}
        try:
            with zipfile.ZipFile(best) as z:
                man = json.loads(z.read("manifest.json").decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "reason": "更新包 manifest 读不出（%s）：%s" % (best.name, e)}
        st = best.stat()
        cache_key = (best.name, st.st_size, int(st.st_mtime))
        if self._upd_cache.get("key") != cache_key:
            self._upd_cache = {"key": cache_key, "sha256": self._sha256_file(best),
                               "size": st.st_size}
        return {
            "ok": True,
            "pkg": {
                "name": best.name,
                "version": str(man.get("version") or ""),
                "min_shell": str(man.get("min_shell") or ""),
                "entries": list((man.get("entries") or {}).keys()),
                "web": bool(man.get("web")),
                "size": self._upd_cache["size"],
                "sha256": self._upd_cache["sha256"],
            },
        }

    def update_pkg(self) -> Path | None:
        """最新更新包本体（/update/pkg 用）。"""
        best: Path | None = None
        for p in self.update_dir().glob("*.xkupd"):
            if best is None or p.stat().st_mtime > best.stat().st_mtime:
                best = p
        return best

    # ------------------------------------------------------------------ 对外
    def manifest(self, force: bool = False, record: bool = True,
                 pin: bool = True) -> dict:
        """当前题库的清单；换题库后会自动重算、重打包。

        ★ 5.10：一旦钉住（**学生真的来拿包**那一刻），后续一律返回钉住的那个版本，
        即使题库文件已经变了 —— 保证一堂课内全班拿到的是同一份题与同一套规则。

        三个开关各管一件事，别混：
        ``pin``    —— 拿到清单时是否建立本堂版本锁。只有 HTTP ``/manifest`` 该传 True
                      （学生来拿了）；``warm_up``/``unpin``/``rebuild`` 必须传 False，
                      否则下课刚放开就被自己重新钉回去，「下课解锁」等于没做。
        ``record`` —— 出包成功时是否把逐文件明细记成"上一版基线"。
                      ``rebuild()`` 传 False，由它比对完差异后自己写。
        ``force``  —— 忽略"目录没动过"的缓存，强制重算重打包。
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
                    # ★ 缓存命中也要能上锁：学生第二次来拿、目录又没变，
                    #   走的正是这条路，漏了这段就永远锁不上。
                    if pin and not self._pinned:
                        self._pinned = str(self._manifest.get("version") or "")
                    return self._public(self._manifest)
            try:
                # ★ 6.4.3：先把"随库转储"补进题库目录，再算指纹/打包 ——
                #   学生端不再带题库，若内容包里只有 question.mdb，落到没有 64 位
                #   Access 驱动的学生机上就是「题库未加载」。转储进来后它自然进
                #   指纹（版本变一次，全班重拉一次）也自然进包。
                self._ensure_preset(root)
                version = self._fingerprint(root)
                pkg, sha, size = self._pack(root, version)
                enc = self.encrypt_enabled()
                self._pkg = pkg
                jm = self._judge_meta(root)
                self._manifest = {
                    "ok": True,
                    "version": version,
                    # 给人看的名字（12-17 17:03）；version 仍是真正的比对依据
                    "label": self._label_of(version),
                    "size": size,
                    "sha256": sha,
                    "name": root.name,
                    "count": sum(1 for _ in self._iter_files(root)),
                    "at": int(time.time()),
                    # 台阶 3：enc 非空表示包是 XKE1 混淆包，key 是解它的密钥。
                    # 明文模式两项都为空 —— 学生端按 enc 判断，两种都能收。
                    "enc": "xke1" if enc else "",
                    "key": self.key() if enc else "",
                    # 5.11：题库是否自带评分模块（.judge/），界面据此显示"含评分"
                    "judge": bool((root / ".judge" / "ruleengine.py").is_file()),
                    "judge_version": str(jm.get("version") or ""),
                    "_sig": self._dir_sig(root),
                    "_pkg": str(pkg),
                }
                self._by_version[version] = self._manifest
                if pin and not self._pinned:
                    self._pinned = version
                if record and not self._load_last().get("files"):
                    # 只补一次基线：还没记录过"上一版"时，把当前状态当作起点，
                    # 之后老师改题点「重新生成」才有东西可比。
                    self._save_last(self._manifest, self._scan(root)[1])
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
        """下课后放开版本锁，让题库修改生效；返回释放后的新版本。

        ★ 必须用 ``manifest(pin=False)``：早先这里用默认引脚，
          算一遍清单又把版本钉回去，「下课解锁」等于没做。
        """
        with self._lock:
            self._pinned = ""
            self._manifest = None
        return str(self.manifest(pin=False).get("version") or "")

    def info(self) -> dict:
        """给教师端「内容分发」卡片读的只读快照（不加锁调用别的加锁方法，防死锁）。"""
        with self._lock:
            m = self._manifest or {}
            ver = str(self._pinned or m.get("version") or "")
            return {
                "version": ver,
                # 名字跟着 version 走，不跟 self._manifest 走：钉住的版本可能
                # 不是最近算出来的那一版，两个字段错配会让老师看到"时间对不上"
                "label": str(m.get("label") or "") if ver == str(m.get("version") or "")
                else self._label_of(ver),
                "name": str(m.get("name") or ""),
                "size": int(m.get("size") or 0),
                "count": int(m.get("count") or 0),
                "at": int(m.get("at") or 0),
                "enc": str(m.get("enc") or ""),
                "judge": bool(m.get("judge")),
                "judge_version": str(m.get("judge_version") or ""),
                "pinned": bool(self._pinned),
                "port": int(self.port or 0),
                "running": self._srv is not None,
                "error": self.last_error,
            }

    def rebuild(self) -> dict:
        """改完题点「重新生成内容包」：放开版本锁 + 强制重算指纹与重打包，
        并把「相比上一版改了什么」一起返回（前端弹更新总结）。

        课中不允许走到这里（设置页整页置灰）；下课自动 unpin 之后老师再点也一样有效。
        出包过程**不引脚**：新版本要等下一台学生机真的来拿时才锁住。
        """
        root = self._bank_dir()
        if root is None or not root.is_dir():
            return {"ok": False, "reason": "还没有题库"}
        old = self._load_last()
        t0 = time.time()
        with self._lock:
            self._pinned = ""
            self._manifest = None
        m = self.manifest(force=True, record=False, pin=False)
        if not m.get("ok"):
            return {"ok": False, "reason": str(m.get("reason") or "打包失败")}
        version, files = self._scan(root)
        cost = int((time.time() - t0) * 1000)
        diff = self._diff(old, version, files, int(m.get("size") or 0), cost)
        self._save_last(m, files)
        return {"ok": True, "info": self.info(), "diff": diff}

    def warm_up(self) -> None:
        """后台预热一次清单（教师端刚起来、还没学生来拉时就能报出版本）。

        ★ 预热**不引脚**：版本锁的语义是"学生已经拿走这一份了"，没人来拿就
          不该锁住 —— 否则老师下课后改题库、重启教师端，锁着自己又白钉一遍。
        """
        def _go():
            try:
                self.manifest(pin=False)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_go, name="xk-content-warm", daemon=True).start()

    @classmethod
    def _dir_sig(cls, root: Path) -> str:
        h = hashlib.sha256()
        for p in cls._iter_files(root):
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
                if path == "/update/manifest":
                    return self._json(svc.update_manifest())
                if path == "/update/pkg":
                    pkg = svc.update_pkg()
                    if pkg is None or not pkg.exists():
                        return self._json({"ok": False, "reason": "教师机没有更新包"},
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