# -*- coding: utf-8 -*-
"""发布物治理清单（P1-3）。

默认只输出报告，不移动、不删除任何文件。确认冷归档目标后再加 --apply。
保留口径：当前版 + 上一个稳定版 + 5.2.0 冻结基线；其余版本列为冷归档候选。
"""
import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "发布"
KEEP = {"5.3.10", "5.3.9", "5.3.8", "5.3.7", "5.3.6", "5.3.5", "5.3.4", "5.3.3", "5.3.2", "5.3.1", "5.3.0", "5.2.1", "5.2.0", "4.3.6"}


def version_dirs():
    return sorted((p for p in RELEASE.iterdir() if p.is_dir()),
                  key=lambda p: p.name)


def size_of(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", metavar="目标目录",
                    help="确认后把冷归档候选移动到此目录（不再默认执行）")
    args = ap.parse_args()

    dirs = version_dirs()
    keep = [p for p in dirs if p.name in KEEP]
    cold = [p for p in dirs if p.name not in KEEP]
    total = size_of(RELEASE)
    cold_size = sum(size_of(p) for p in cold)
    print("发布目录：%s" % RELEASE)
    print("总计 %.2f GB / %d 个版本目录" % (total / 1024**3, len(dirs)))
    print("保留：%s" % ", ".join(p.name for p in keep))
    print("冷归档候选 %d 个，约 %.2f GB：" % (len(cold), cold_size / 1024**3))
    for p in cold:
        print("  %-10s %.2f GB" % (p.name, size_of(p) / 1024**3))

    if not args.apply:
        print("\nDRY-RUN：未移动任何文件。确认清单后再加 --apply <目标目录>。")
        return 0
    target = Path(args.apply).expanduser().resolve()
    if not target.is_dir():
        print("目标目录不存在：%s" % target)
        return 1
    if RELEASE in target.parents or target == RELEASE:
        print("拒绝把归档目标放在发布目录内部")
        return 1
    for p in cold:
        dst = target / p.name
        if dst.exists():
            print("跳过（目标已存在）：%s" % dst)
            continue
        shutil.move(str(p), str(dst))
        print("已移动：%s -> %s" % (p.name, dst))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
