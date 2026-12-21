# -*- coding: utf-8 -*-
"""6.4.1 更新包生产者：把「内核 + 规则 + 前端」打成一份 `.xkupd`，网盘一发就能全机房升级。

分工先说清楚
------------
    · 本工具（开发机，有 Python）：**造包**，做完全部校验，出了包就不再改；
    · `xk-core.exe --apply-update <pkg>`（任何装了软件的机器）：**装包**，见 core/update.py；
    · 壳：只管"外置优先、失败回退"，不认识包格式。

为什么"全量"里没有题库
----------------------
题库 7.8 MB，改它的时机是"换一套题"（开学、换教材），频率完全不同；而且它装在
`Program Files`（需要管理员）或用户题库目录里，动它必须考虑练习盘 Z: 挂着、
Office 开着题这类现实情况。所以题库继续走原有内容通道（19101 内容包 / 新建题库），
本包只换"程序侧的三个可替换单元"：内核 exe、规则包、前端 dist。

用法::

    # 双入口包（推荐：一个文件，装的时候各取各的）
    .venv\\Scripts\\python.exe tools\\pack_update.py --version 6.4.1
    # 只打学生端（学生机只留壳，包要更小）
    .venv\\Scripts\\python.exe tools\\pack_update.py --version 6.4.1 --entry student
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = 1
# 能读 current.json / 会切 /ui 的壳，从 6.4.0 起（6.4.0 只认内核，6.4.1 起认前端）
DEFAULT_MIN_SHELL = "6.4.0"

KERNEL_SRC = {
    "teacher": ["desktop/src-tauri/binaries/xk-core-teacher-x86_64-pc-windows-msvc.exe",
                "core/dist/xk-core.exe"],
    "student": ["desktop/src-tauri/binaries/xk-core-student-x86_64-pc-windows-msvc.exe",
                "core/dist/xk-core-student.exe"],
}
IN_ZIP = {"teacher": "kernel/teacher/xk-core.exe", "student": "kernel/student/xk-core.exe"}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_kernel(entry: str) -> Path:
    for rel in KERNEL_SRC[entry]:
        p = ROOT / rel
        if p.is_file():
            return p
    raise SystemExit("找不到 %s 端的内核 exe（先出一次安装包，或 core/dist 里冻一份）" % entry)


def bank_dir(explicit: str = "") -> Path:
    if explicit:
        return Path(explicit)
    from src import config
    d = config.current_bank()
    if not d:
        raise SystemExit("找不到当前题库（先选一套题库，或 --bank 指定）")
    return Path(d)


def collect_rules(bank: Path) -> list[tuple[Path, str]]:
    """规则包：<题库>\\.rules\\* → 包里 rules/*"""
    d = bank / ".rules"
    if not (d / "rules.py").is_file():
        raise SystemExit("题库里没有规则包：%s（先跑 tools/pack_rules.py --install）" % d)
    out = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and ".pyc" not in p.suffix and "__pycache__" not in p.parts:
            out.append((p, "rules/" + p.relative_to(d).as_posix()))
    return out


def collect_web(web: Path) -> list[tuple[Path, str]]:
    if not (web / "index.html").is_file():
        raise SystemExit("前端没构建：%s\\index.html 不存在（先 npm run build）" % web)
    html = (web / "index.html").read_text(encoding="utf-8", errors="replace")
    if 'src="/assets' in html or 'href="/assets' in html:
        raise SystemExit(
            "dist 用的是绝对资源路径（/assets/…），挂到 /ui 下会 404。\n"
            "把 desktop/vite.config.ts 的 base 设为 \"./\" 后重新 npm run build。"
        )
    out = []
    for p in sorted(web.rglob("*")):
        if p.is_file():
            out.append((p, "web/" + p.relative_to(web).as_posix()))
    return out


def build(version: str, entries: list[str], bank: Path, web: Path,
          out_dir: Path, min_shell: str) -> list[Path]:
    items: list[tuple[Path, str]] = []
    entry_map = {}
    for e in entries:
        src = find_kernel(e)
        items.append((src, IN_ZIP[e]))
        entry_map[e] = IN_ZIP[e]
    rules = collect_rules(bank)
    items += rules
    web_files = collect_web(web)
    items += web_files

    rules_ver = ""
    meta_rules = bank / ".rules" / ".rules.json"
    if meta_rules.is_file():
        try:
            rules_ver = str(json.loads(meta_rules.read_text(encoding="utf-8")).get("version") or "")
        except Exception:
            rules_ver = ""

    files = []
    for src, rel in items:
        files.append({"path": rel, "size": src.stat().st_size, "sha256": sha256_file(src)})

    manifest = {
        "schema": SCHEMA,
        "kind": "full",
        "version": version,
        "api_version": version,
        "min_shell": min_shell,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "entries": entry_map,
        "web": True,
        "rules": {"version": rules_ver, "files": len(rules)},
        "files": files,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    suffix = "all" if len(entries) > 1 else entries[0]
    pkg = out_dir / ("xk-update-%s-%s.xkupd" % (version, suffix))
    with zipfile.ZipFile(pkg, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        for src, rel in items:
            z.write(src, rel)
    digest = sha256_file(pkg)
    (out_dir / (pkg.name + ".sha256")).write_text(
        "%s  %s\n" % (digest, pkg.name), encoding="utf-8")
    made.append(pkg)

    size_mb = pkg.stat().st_size / (1024 * 1024)
    print("✓ %s  %.1f MB  sha256=%s…" % (pkg.name, size_mb, digest[:16]))
    print("   内核 %s / 规则 %d 个文件(ver=%s) / 前端 %d 个文件"
          % ("+".join(entries), len(rules), rules_ver or "?", len(web_files)))
    return made


def self_check(pkg: Path, entries: list[str]) -> None:
    """造完包回读一遍：走的是**装包那一侧**的同一套校验（core.update.verify）。"""
    from core import update as kupd
    for e in entries:
        man = kupd.verify(pkg, entry=e)
        print("   自检 %s：schema/入口/min_shell(%s)/%d 个文件哈希 全部通过"
              % (e, man.get("min_shell"), len(man.get("files") or [])))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="620 全量更新包生产者")
    ap.add_argument("--version", default="", help="包版本，缺省取 version.json")
    ap.add_argument("--entry", default="both", choices=["both", "teacher", "student"])
    ap.add_argument("--bank", default="", help="题库目录（取 .rules）")
    ap.add_argument("--web", default="", help="前端 dist 目录（缺省 desktop\\dist）")
    ap.add_argument("--out", default="", help="输出目录（缺省 发布\\updates）")
    ap.add_argument("--min-shell", default=DEFAULT_MIN_SHELL, help="允许装这个包的最低壳版本")
    ap.add_argument("--no-selfcheck", action="store_true")
    a = ap.parse_args(argv)

    version = a.version.strip()
    if not version:
        version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
    entries = ["teacher", "student"] if a.entry == "both" else [a.entry]
    web = Path(a.web) if a.web else ROOT / "desktop" / "dist"
    out_dir = Path(a.out) if a.out else ROOT / "发布" / "updates"

    made = build(version, entries, bank_dir(a.bank), web, out_dir, a.min_shell)
    if not a.no_selfcheck:
        for pkg in made:
            self_check(pkg, entries)
    print("说明：把 .xkupd 传到网盘；机房机器下载后执行")
    print("      xk-core.exe --apply-update <包路径>   （教师端安装目录内），重启软件即生效。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
