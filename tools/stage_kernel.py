# -*- coding: utf-8 -*-
"""620 内核热更的**落盘工具**：把一份新的 ``xk-core.exe`` 装进"更新目录"。

为什么需要它（这是 620 拆分的第二半）
------------------------------------
壳（Rust）只负责一件事：**能外置就外置，外置不行就回退内置**。
它不认识"版本、来源、断点续传"，也**不做哈希校验**——壳没有 sha2 依赖，为
一次低频的换内核动作多引一个 crate，等于把编译链风险塞进每次发版。

所以"可信"这件事放在这张纸的另一半：

    下载/选择 exe  →  本工具算 sha256 → 拷贝进更新目录 → 原子写 current.json

布局（与 ``desktop/src-tauri/src/lib.rs`` 的 ``kernel_dir()`` 严格对齐）::

    %LOCALAPPDATA%\\XKTeacher\\kernel\\          ← 教师端
    %LOCALAPPDATA%\\XKPractice\\kernel\\         ← 学生端
    %LOCALAPPDATA%\\XKTeacher\\teach\\kernel\\   ← 讲题
    %LOCALAPPDATA%\\XKPracticeOffline\\kernel\\  ← 离线版
        ├─ current.json          {"version","exe","sha256","at","entry"}
        └─ 6.4.1\\xk-core.exe

用法::

    # 装/升级（会先跑一遍冒烟：真把内核拉起来等 XKREADY，再关掉）
    .venv\\Scripts\\python.exe tools\\stage_kernel.py --install core\\dist\\xk-core.exe --version 6.4.1

    # 只看：当前指向哪份、哈希对不对、外置到底有没有
    .venv\\Scripts\\python.exe tools\\stage_kernel.py --show

    # 撤掉外置（下次开机就回内置，用来验证回退）
    .venv\\Scripts\\python.exe tools\\stage_kernel.py --remove

★ ``--smoke`` 默认开。装一份**起不来**的内核是这套机制里最贵的错误（老师端
  白屏），花 10 秒先自己拉一次，比事后看日志便宜得多。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

META = "current.json"
EXE_NAME = "xk-core.exe"

# 入口 → 用户目录（与 src/config.py 的 _USER_PARTS、lib.rs 的 kernel_dir 三处一致）
ENTRY_DIRS = {
    "teacher": ("XKTeacher",),
    "teach": ("XKTeacher", "teach"),
    "offline": ("XKPracticeOffline",),
    "student": ("XKPractice",),
}
# 入口 → 内核启动参数（冒烟用，与 lib.rs 的 run_kernel 一致）
ENTRY_ARGS = {
    "teacher": ["--mode", "teacher"],
    "teach": ["--mode", "teach"],
    "offline": ["--offline"],
    "student": [],
}

# 判废线：真内核 30 MB 上下，1 MB 以下基本是壳/空文件/杀软占位
MIN_EXE_BYTES = 1 * 1024 * 1024


def _local_appdata() -> Path:
    """LOCALAPPDATA；测试用 XK_KERNEL_HOME 顶掉（不污染真实用户目录）。"""
    home = os.environ.get("XK_KERNEL_HOME", "")
    if home:
        return Path(home)
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        raise SystemExit("拿不到 LOCALAPPDATA，无法定位更新目录")
    return Path(local)


def kernel_dir(entry: str) -> Path:
    parts = ENTRY_DIRS.get(entry)
    if not parts:
        raise SystemExit(f"未知入口 {entry}（可选：{'/'.join(ENTRY_DIRS)}）")
    return _local_appdata().joinpath(*parts, "kernel")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_meta(entry: str) -> dict | None:
    p = kernel_dir(entry) / META
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # 坏 JSON 等于没有外置（不要让壳崩在解析上）
        print(f"  ! current.json 解析失败：{e}")
        return None


def resolve_exe(entry: str) -> tuple[Path | None, dict | None]:
    """按壳的规则解析：current.json 里的 exe 必须落在 kernel 目录内。"""
    meta = read_meta(entry)
    if not meta:
        return None, None
    d = kernel_dir(entry)
    rel = str(meta.get("exe") or "").replace("/", "\\").strip()
    if not rel:
        return None, meta
    candidate = d / rel
    try:
        resolved = candidate.resolve()
        base = d.resolve()
    except OSError:
        return None, meta
    if base != resolved and base not in resolved.parents:
        print("  ! current.json 的 exe 越界（必须在 kernel 目录内）")
        return None, meta
    if not resolved.exists():
        return None, meta
    return resolved, meta


def cmd_show(entry: str) -> int:
    d = kernel_dir(entry)
    print(f"kernel 目录：{d}  （存在={d.exists()}）")
    exe, meta = resolve_exe(entry)
    if not meta:
        print("  状态：没有外置内核 → 壳会直接用**内置**那份（bundled）")
        return 0
    print(f"  current.json：version={meta.get('version')!r} exe={meta.get('exe')!r}")
    print(f"                sha256={str(meta.get('sha256'))[:16]}… at={meta.get('at')}")
    if not exe:
        print("  状态：current.json 有，但 exe 找不到 → 壳回退内置")
        return 0
    size = exe.stat().st_size
    actual = sha256_of(exe)
    ok = actual == meta.get("sha256")
    print(f"  exe：{exe}  {size:,} B")
    print(f"  哈希：{'一致 ✓' if ok else '不一致 ✗（壳不会校验，但说明文件被改过）'}")
    if d.exists():
        vers = sorted([p.name for p in d.iterdir() if p.is_dir()])
        if vers:
            print(f"  已装版本：{', '.join(vers)}")
    return 0 if ok else 2


def _parse_version(name: str) -> str:
    """从文件名里捞版本（xk-core-6.4.1.exe → 6.4.1）；捞不到返回空串。"""
    import re
    m = re.search(r"(\d+\.\d+\.\d+)", Path(name).stem)
    return m.group(1) if m else ""


def smoke_run(exe: Path, entry: str, timeout_s: int = 60) -> tuple[bool, str]:
    """真拉一次内核，等 stdout 的 XKREADY 出现就杀掉。

    判据与壳一致：XKREADY 里必须有非 0 端口。stdin 给管道 → 本进程退出时内核
    会因 --parent-watch 的 EOF 自己了断，不留孤儿。
    """
    args = [str(exe), "--parent-watch", "--dev", "--port", "0"] + ENTRY_ARGS.get(entry, [])
    bank = ""
    try:
        from src import config
        b = config.current_bank()
        bank = str(b) if b else ""
    except Exception:
        bank = ""
    if bank:
        args += ["--bank-root", bank]
    env = dict(os.environ)
    env.update({"XK_KERNEL_SOURCE": "smoke", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    started = time.time()
    proc = subprocess.Popen(
        args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    ready = False
    detail = ""
    try:
        while time.time() - started < timeout_s:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    detail = f"进程提前退出 code={proc.returncode}"
                    break
                continue
            text = line.decode("utf-8", "replace").strip()
            if text.startswith("XKREADY "):
                try:
                    info = json.loads(text[len("XKREADY "):])
                except Exception:
                    continue
                if info.get("port"):
                    ready = True
                    detail = f"port={info.get('port')} api={info.get('api')} pid={info.get('pid')}"
                    break
        if not ready and not detail:
            detail = f"{timeout_s} 秒内没等到 XKREADY"
    finally:
        try:
            proc.kill()
            proc.wait(timeout=10)
        except Exception:
            pass
    return ready, detail


def cmd_install(entry: str, src: str, version: str, do_smoke: bool, note: str) -> int:
    exe = Path(src).resolve()
    if not exe.exists():
        print(f"× 源文件不存在：{exe}")
        return 2
    size = exe.stat().st_size
    if size < MIN_EXE_BYTES:
        print(f"× 拒绝安装：{size:,} B 太小，不像真内核（判废线 {MIN_EXE_BYTES:,} B）")
        return 2
    version = version or _parse_version(exe.name)
    if not version:
        print("× 认不出版本号，请加 --version（如 --version 6.4.1）")
        return 2

    print(f"装入 {entry} 更新目录：{exe}  {size:,} B  version={version}")
    digest = sha256_of(exe)
    print(f"  sha256={digest}")

    if do_smoke:
        print("  冒烟：真的拉起来等 XKREADY …")
        ok, detail = smoke_run(exe, entry)
        if not ok:
            print(f"  × 冒烟失败（{detail}）→ 不安装。装一份起不来的内核，代价是老师端白屏。")
            return 3
        print(f"  ✓ 冒烟通过：{detail}")

    d = kernel_dir(entry)
    target_dir = d / version
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / EXE_NAME
    # 先写临时名再替换，避免半个 exe 被壳读到
    tmp = target.with_suffix(".exe.part")
    shutil.copyfile(exe, tmp)
    if target.exists():
        target.unlink()
    tmp.replace(target)

    meta = {
        "version": version,
        "exe": f"{version}/{EXE_NAME}",
        "sha256": digest,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "entry": entry,
        "note": note,
    }
    meta_path = d / META
    mtmp = meta_path.with_suffix(".json.part")
    mtmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    mtmp.replace(meta_path)
    print(f"  ✓ 已写 {meta_path}")

    # 只留最近 2 份（够回滚一次，又不让目录无限长）
    keep = {version}
    others = sorted([p for p in d.iterdir() if p.is_dir() and p.name != version],
                    key=lambda p: p.stat().st_mtime, reverse=True)
    for old in others[:1]:
        keep.add(old.name)
    for p in d.iterdir():
        if p.is_dir() and p.name not in keep:
            shutil.rmtree(p, ignore_errors=True)
            print(f"  - 清理旧版本 {p.name}")
    print("完成。下次启动壳：先试外置这份，起不来就回内置并在本次运行内不再重试。")
    return 0


def cmd_remove(entry: str) -> int:
    d = kernel_dir(entry)
    if not d.exists():
        print(f"没有更新目录：{d}（本来就是内置内核）")
        return 0
    shutil.rmtree(d, ignore_errors=True)
    print(f"已删除 {d} → 下次启动直接用内置内核")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="620 内核外置/回退工具（更新目录）")
    ap.add_argument("--entry", default="teacher", choices=list(ENTRY_DIRS),
                    help="装给哪个入口（默认 teacher）")
    ap.add_argument("--install", metavar="EXE", help="把这份 xk-core.exe 装成外置内核")
    ap.add_argument("--version", default="", help="版本号，缺省从文件名里认")
    ap.add_argument("--no-smoke", action="store_true", help="跳过冒烟（不建议）")
    ap.add_argument("--note", default="", help="备注，写进 current.json")
    ap.add_argument("--show", action="store_true", help="看当前外置状态")
    ap.add_argument("--remove", action="store_true", help="撤掉外置，回到内置")
    a = ap.parse_args(argv)

    if a.install:
        return cmd_install(a.entry, a.install, a.version, not a.no_smoke, a.note)
    if a.remove:
        return cmd_remove(a.entry)
    return cmd_show(a.entry)


if __name__ == "__main__":
    sys.exit(main())
