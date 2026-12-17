# -*- coding: utf-8 -*-
"""版本号单一真源同步（5.9.0 P0）

以前发版要手改六处，漏一处就会出现"文档 5.8.9 / 包 5.8.8"这种自相矛盾：
    src/version.py                     VERSION
    src/teacher/version.py             TEACHER_VERSION / MATCH_STUDENT_VERSION
    desktop/package.json               version
    desktop/src-tauri/tauri.conf.json  version
    desktop/src-tauri/Cargo.toml       version（+ description 里那句）
    desktop/src-tauri/Cargo.lock       [[package]] name = "xk-desktop" 的 version
    desktop/license.txt                标题里的版本号

用法：
    python tools/sync_version.py            # 把 version.json 写进上面六处
    python tools/sync_version.py --check     # 只检查是否一致（给 gate.py 用），不一致退出码 1

Cargo.lock 只在 "name = \"xk-desktop\"" 之后 400 字符窗口内替换，避免误改其它 crate
的版本号（Cargo.lock 里有几千个 version 字段）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "version.json"


def read_version() -> str:
    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    ver = str(data.get("version") or "").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise SystemExit(f"version.json 里的 version 不是 x.y.z 形式：{ver!r}")
    return ver


def _sub(path: Path, pattern: str, repl: str, count: int = 1) -> str:
    """按正则替换并返回替换前的旧值（用于报告）。"""
    text = path.read_text(encoding="utf-8")
    m = re.search(pattern, text, re.M)
    if not m:
        raise SystemExit(f"找不到版本位：{path.relative_to(ROOT)} / {pattern}")
    old = m.group(0)
    new = re.sub(pattern, repl, text, count=count, flags=re.M)
    if new != text:
        path.write_text(new, encoding="utf-8", newline="")
    return old


def _cargo_lock(path: Path, ver: str) -> str:
    """只替换 xk-desktop 自己那一段，避免误改 Cargo.lock 里其它 crate 的版本。"""
    text = path.read_text(encoding="utf-8")
    m = re.search(r'(name = "xk-desktop"\nversion = ")([^"]+)(")', text)
    if not m:
        raise SystemExit("Cargo.lock 里找不到 xk-desktop 包")
    old = m.group(2)
    if old != ver:
        text = text[: m.start(2)] + ver + text[m.end(2):]
        path.write_text(text, encoding="utf-8", newline="")
    return old


def apply(ver: str) -> list[str]:
    notes: list[str] = []
    _sub(ROOT / "src/version.py", r'^VERSION = "[^"]+"', f'VERSION = "{ver}"')
    _sub(ROOT / "src/teacher/version.py", r'^TEACHER_VERSION = "[^"]+"', f'TEACHER_VERSION = "{ver}"')
    _sub(ROOT / "src/teacher/version.py", r'^MATCH_STUDENT_VERSION = "[^"]+"',
         f'MATCH_STUDENT_VERSION = "{ver}"')
    _sub(ROOT / "desktop/package.json", r'^(\s*)"version": "[^"]+"', rf'\1"version": "{ver}"')
    _sub(ROOT / "desktop/src-tauri/tauri.conf.json", r'^(\s*)"version": "[^"]+"',
         rf'\1"version": "{ver}"')
    _sub(ROOT / "desktop/src-tauri/Cargo.toml", r'^version = "[^"]+"', f'version = "{ver}"')
    _sub(ROOT / "desktop/src-tauri/Cargo.toml", r'^description = "信考讲练 [\d.]+ · ',
         f'description = "信考讲练 {ver} · ')
    _cargo_lock(ROOT / "desktop/src-tauri/Cargo.lock", ver)
    _sub(ROOT / "desktop/license.txt", r"信考讲练 [\d.]+", f"信考讲练 {ver}")
    notes.append(f"已写入 {ver}")
    return notes


def check(ver: str) -> list[str]:
    bad: list[str] = []
    checks = [
        ("src/version.py", r'^VERSION = "([^"]+)"'),
        ("src/teacher/version.py", r'^TEACHER_VERSION = "([^"]+)"'),
        ("src/teacher/version.py", r'^MATCH_STUDENT_VERSION = "([^"]+)"'),
        ("desktop/package.json", r'^\s*"version": "([^"]+)"'),
        ("desktop/src-tauri/tauri.conf.json", r'^\s*"version": "([^"]+)"'),
        ("desktop/src-tauri/Cargo.toml", r'^version = "([^"]+)"'),
        ("desktop/src-tauri/Cargo.lock", r'name = "xk-desktop"\nversion = "([^"]+)"'),
        ("desktop/license.txt", r"信考讲练 ([\d.]+)"),
    ]
    for rel, pat in checks:
        text = (ROOT / rel).read_text(encoding="utf-8")
        m = re.search(pat, text, re.M)
        got = m.group(1) if m else "?"
        if got != ver:
            bad.append(f"{rel}: {got} ≠ {ver}")
    return bad


def main(argv: list[str]) -> int:
    ver = read_version()
    if "--check" in argv:
        bad = check(ver)
        if bad:
            print(f"版本不一致（version.json = {ver}）：")
            for b in bad:
                print("  ✗", b)
            return 1
        print(f"版本一致（{ver}）：六处真源已对齐")
        return 0
    for note in apply(ver):
        print(note)
    bad = check(ver)
    print("复查：", "全部一致" if not bad else "; ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))