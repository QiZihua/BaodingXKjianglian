# -*- coding: utf-8 -*-
"""6.4.1 更新包的应用器（内核 / 规则 / 前端 三样一起换）。

为什么应用器长在内核里，而不是另做一个 exe
------------------------------------------
学生机上没有 Python，只有安装包里那个冻结内核。再打一个 `xk-updater.exe` 就是
多一份 30 MB 的 PyInstaller 产物、多一条要维护的构建线。而内核自己就能干这件事：

    · 新内核落在 **新版本目录** `<kernel>/<ver>/xk-core.exe`，不覆盖正在跑的自己；
    · 真正生效只改一处 —— `current.json`（`os.replace` 原子替换）；
    · 规则写进 `<题库>\\.rules`，前端写进 `<kernel>\\web`。

所以 "更新中" 这个状态在磁盘上是不可见的：写坏了一半 = 指针还没动 = 老版本照旧能跑。

包格式（`.xkupd`，就是一个 zip）
--------------------------------
    manifest.json
    kernel/teacher/xk-core.exe
    kernel/student/xk-core-student.exe
    web/index.html, web/assets/…
    rules/rules.py, rules/.rules.json

manifest.json:
    {"schema":1,"kind":"full","version":"6.4.1","api_version":"6.4.1",
     "min_shell":"6.4.0","created_at":"…","entries":{"teacher":"kernel/teacher/xk-core.exe",…},
     "web":true,"rules":{"version":"r2"},
     "files":[{"path":"…","size":123,"sha256":"…"}]}

用法::

    # 应用（默认按当前入口取自己那份内核；--entry 可强制）
    xk-core.exe --apply-update D:\\下载\\xk-update-6.4.1-student.xkupd
    # 干跑：只校验包，不落盘
    xk-core.exe --apply-update <pkg> --check
    # 撤掉外置界面（白屏自救）
    xk-core.exe --drop-web
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path

MANIFEST = "manifest.json"
SCHEMA = 1
KERNEL_META = "current.json"
KEEP_VERSIONS = 2  # 留最近 2 份（能回滚一次，又不让目录无限长）

ENTRY_DIRS = {
    "teacher": ("XKTeacher",),
    "teach": ("XKTeacher", "teach"),
    "offline": ("XKPracticeOffline",),
    "student": ("XKPractice",),
}


# --------------------------------------------------------------------- 路径
def _local_appdata() -> Path:
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        raise SystemExit("拿不到 LOCALAPPDATA，无法定位更新目录")
    return Path(local)


def kernel_dir(entry: str) -> Path:
    parts = ENTRY_DIRS.get(entry)
    if not parts:
        raise SystemExit("未知入口 %s（可选：%s）" % (entry, "/".join(ENTRY_DIRS)))
    return _local_appdata().joinpath(*parts, "kernel")


def current_entry() -> str:
    """当前进程是哪个入口：env XK_ENTRY 优先（壳会传），否则看 XK_MODE。"""
    e = (os.environ.get("XK_ENTRY") or "").strip().lower()
    if e in ENTRY_DIRS:
        return e
    mode = (os.environ.get("XK_MODE") or "student").strip().lower()
    if mode in ("teacher", "teach", "offline"):
        return mode
    return "student"


# --------------------------------------------------------------------- 校验
def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(pkg: Path) -> dict:
    with zipfile.ZipFile(pkg) as z:
        try:
            raw = z.read(MANIFEST)
        except KeyError:
            raise SystemExit("不是合法更新包：缺少 %s" % MANIFEST)
    return json.loads(raw.decode("utf-8"))


def _ver_tuple(v: str) -> tuple:
    out = []
    for part in str(v).split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def verify(pkg: Path, entry: str = "", shell_version: str = "") -> dict:
    """整包校验：schema / 入口存在 / min_shell / 每个文件的大小与 sha256。

    返回 manifest（校验通过才返回）；任何一条不对就 SystemExit —— 更新包是
    "装错就得重装整个机房"的东西，宁可当场拒绝，也不做"尽量应用"。
    """
    if not pkg.is_file():
        raise SystemExit("找不到更新包：%s" % pkg)
    if pkg.suffix.lower() != ".xkupd":
        # 6.4.3 起后缀就是契约：.zip 是内容包（换题库/评分），.xkupd 才是换程序。
        if pkg.suffix.lower() == ".zip":
            raise SystemExit(
                "这是内容包（.zip），不是程序更新包。换题库请用内容包导入，"
                "换程序要选 .xkupd（形如 xk-update-6.4.3-all.xkupd）"
            )
        raise SystemExit("不是程序更新包（只认 .xkupd）：%s" % pkg.name)
    man = read_manifest(pkg)
    if int(man.get("schema", 0)) != SCHEMA:
        raise SystemExit("更新包版本不认：schema=%r（本机支持 %d）" % (man.get("schema"), SCHEMA))
    entry = entry or current_entry()
    entries = man.get("entries") or {}
    kernel_rel = entries.get(entry) or ""
    if not kernel_rel:
        raise SystemExit("更新包里没有 %s 的内核（entries=%s）" % (entry, list(entries)))

    shell_version = shell_version or os.environ.get("XK_APP_VERSION", "") or _own_version()
    need = str(man.get("min_shell") or "").strip()
    if need and shell_version and _ver_tuple(shell_version) < _ver_tuple(need):
        raise SystemExit(
            "壳太老：这个包要求壳 ≥ %s，本机是 %s（先装新安装包，再热更内核）"
            % (need, shell_version)
        )

    files = man.get("files") or []
    if not files:
        raise SystemExit("更新包的 files 清单是空的")
    want = {f["path"] for f in files}
    if kernel_rel not in want:
        raise SystemExit("files 清单里没有该入口的内核：%s" % kernel_rel)
    with zipfile.ZipFile(pkg) as z:
        names = set(z.namelist())
        for f in files:
            rel = f["path"]
            if rel not in names:
                raise SystemExit("包里缺文件：%s" % rel)
            info = z.getinfo(rel)
            if int(f.get("size", -1)) >= 0 and info.file_size != int(f["size"]):
                raise SystemExit("大小不符：%s（清单 %s / 实际 %s）"
                                 % (rel, f["size"], info.file_size))
            h = hashlib.sha256()
            with z.open(rel) as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    h.update(chunk)
            if h.hexdigest() != f.get("sha256"):
                raise SystemExit("哈希不符：%s" % rel)
    man["_entry"] = entry
    man["_kernel_rel"] = kernel_rel
    return man


def _own_version() -> str:
    try:
        from src import version  # 冻结态里也在包内
        return version.VERSION
    except Exception:
        return ""


# --------------------------------------------------------------------- 应用
def _write_kernel(z: zipfile.ZipFile, man: dict, kdir: Path) -> Path:
    ver = str(man.get("version") or "0.0.0")
    vdir = kdir / ver
    vdir.mkdir(parents=True, exist_ok=True)
    target = vdir / "xk-core.exe"
    tmp = vdir / "xk-core.exe.part"
    with z.open(man["_kernel_rel"]) as src, open(tmp, "wb") as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    os.replace(tmp, target)          # 同目录替换：要么旧要么新，不会出现半个 exe
    return target


def _write_tree(z: zipfile.ZipFile, prefix: str, dest: Path) -> int:
    """把包里 prefix/ 下的文件铺到 dest（覆盖写、删掉包里没有的旧文件）。"""
    prefix = prefix.rstrip("/") + "/"
    names = [n for n in z.namelist() if n.startswith(prefix) and not n.endswith("/")]
    if not names:
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    keep = set()
    for n in names:
        rel = n[len(prefix):]
        if not rel or ".." in rel.replace("\\", "/").split("/"):
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        with z.open(n) as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        keep.add(rel.replace("/", os.sep))
    # 清掉上一版残留（旧 chunk 不删，/ui 目录会越滚越大）
    for p in sorted(dest.rglob("*"), reverse=True):
        if p.is_file() and str(p.relative_to(dest)) not in keep:
            try:
                p.unlink()
            except OSError:
                pass
    return len(keep)


def _write_rules(z: zipfile.ZipFile, man: dict, bank_root: Path | None) -> str:
    """规则写进 <题库>\\.rules；题库未知就跳过（内核下次启动仍用内置规则）。"""
    if not bank_root:
        return "跳过（没有题库目录）"
    names = [n for n in z.namelist() if n.startswith("rules/") and not n.endswith("/")]
    if not names:
        return "包里没有规则"
    dest = bank_root / ".rules"
    dest.mkdir(parents=True, exist_ok=True)
    for n in names:
        rel = n[len("rules/"):]
        if not rel:
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        with z.open(n) as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst)
    # .pyc 会让"改了 rules.py 却没生效"变成悬案
    for pyc in dest.rglob("__pycache__"):
        shutil.rmtree(pyc, ignore_errors=True)
    return "已写入 %s" % dest


def _write_meta(kdir: Path, ver: str, exe: Path, web: bool) -> Path:
    meta = {
        "version": ver,
        "exe": "%s/%s" % (ver, exe.name),
        "sha256": _sha256_file(exe),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "entry": current_entry(),
        "web": bool(web),
        "source": "update-package",
    }
    p = kdir / KERNEL_META
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)               # ★ 唯一原子点：这里成功才算"更新生效"
    return p


def _prune(kdir: Path, keep_ver: str) -> list[str]:
    gone = []
    dirs = [d for d in kdir.iterdir() if d.is_dir() and (d / "xk-core.exe").is_file()]
    dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    for d in dirs[KEEP_VERSIONS:]:
        if d.name == keep_ver:
            continue
        shutil.rmtree(d, ignore_errors=True)
        gone.append(d.name)
    for junk in kdir.glob(".staging-*"):
        shutil.rmtree(junk, ignore_errors=True)
    return gone


def apply(pkg: Path, entry: str = "", bank_root: Path | None = None,
          dry_run: bool = False) -> dict:
    """应用一个更新包，返回结果摘要（给 CLI 与 HTTP 共用）。"""
    man = verify(pkg, entry=entry)
    ver = str(man.get("version") or "")
    kdir = kernel_dir(man["_entry"])
    has_web = bool(man.get("web"))
    report = {
        "ok": True, "version": ver, "entry": man["_entry"], "dry_run": dry_run,
        "kernel_dir": str(kdir), "web": has_web, "rules": "",
    }
    if dry_run:
        report["note"] = "只校验，未落盘"
        return report

    with zipfile.ZipFile(pkg) as z:
        exe = _write_kernel(z, man, kdir)
        nweb = _write_tree(z, "web", kdir / "web") if has_web else 0
        report["web_files"] = nweb
        report["rules"] = _write_rules(z, man, bank_root)
    meta = _write_meta(kdir, ver, exe, has_web)
    report["meta"] = str(meta)
    report["pruned"] = _prune(kdir, ver)
    return report


def drop_web(entry: str = "") -> str:
    """撤掉外置界面（白屏自救：删掉后壳自动回打包资源）。"""
    d = kernel_dir(entry or current_entry()) / "web"
    if not d.exists():
        return "没有外置界面：%s" % d
    shutil.rmtree(d, ignore_errors=True)
    return "已删除 %s（下次启动用内置界面）" % d


# --------------------------------------------------------------------- CLI
def cli(argv: list[str]) -> int:
    """`xk-core.exe --apply-update <pkg> [--check] [--entry x] [--bank-root p]`"""
    import argparse
    ap = argparse.ArgumentParser(prog="xk-core --apply-update")
    ap.add_argument("pkg", help="更新包路径（.xkupd）")
    ap.add_argument("--entry", default="", choices=["", *ENTRY_DIRS.keys()])
    ap.add_argument("--bank-root", default="", help="题库目录（规则落 .rules 用）")
    ap.add_argument("--check", action="store_true", help="只校验不落盘")
    a = ap.parse_args(argv)

    bank = Path(a.bank_root) if a.bank_root else _guess_bank()
    try:
        rep = apply(Path(a.pkg), entry=a.entry, bank_root=bank, dry_run=a.check)
    except SystemExit as e:
        print("× %s" % e)
        return 2
    print("✓ 更新包 %s（%s）" % (rep["version"], rep["entry"]))
    if rep["dry_run"]:
        print("  %s" % rep["note"])
        return 0
    print("  内核 → %s" % rep["kernel_dir"])
    print("  界面 → %s 个文件" % rep.get("web_files", 0))
    print("  规则 → %s" % rep["rules"])
    if rep.get("pruned"):
        print("  清理旧版本 → %s" % ", ".join(rep["pruned"]))
    print("  指针 → %s" % rep["meta"])
    print("  下次启动壳即生效（旧版本目录保留，可回滚）。")
    return 0


def _guess_bank() -> Path | None:
    try:
        from src import config
        b = config.current_bank()
        return Path(b) if b else None
    except Exception:
        return None


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
