# -*- coding: utf-8 -*-
"""把「题库/」目录打成 data/default_bank.zip（随包携带的默认题库）。

为什么要有这个脚本：3.x 时代这一步藏在 ``build.py::_pack_default_bank`` 里，
但 4.0 起学生端/教师端都由 Tauri 打包（``desktop/build-shell.ps1``），
``build.py`` 已经删掉 —— 题库一换就没人会生成这个 zip 了。
把这段逻辑单独留在这里，换题库后跑一次即可。

用法：
    python tools/make_bank_zip.py                  # → data/default_bank.zip
    python tools/make_bank_zip.py --out D:/x.zip    # 指定输出
    python tools/make_bank_zip.py --check           # 只比对，不写

★ 用 zip 而不是目录，是因为 NSIS / PyInstaller 都不复制空目录，
  而题库里的空目录（WINKT\\EXAMxx、NET001）正是学生要往里放东西的位置。

★ 换题库后**还要**重新生成题库转储（机房只装 32 位 Office，没有 64 位 Access 驱动）：
    python tools/make_bank_cache.py
"""
import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BANKS_DIRNAME = "题库"          # 与 src/config.py 的 banks_root() 约定一致
DEFAULT_OUT = ROOT / "data" / "default_bank.zip"

# 题库里不该进包的临时文件（Office 打开文档时生成的 ~$xxx 锁文件等）
JUNK_PATTERNS = ("~$*", "*.tmp", "Thumbs.db", ".DS_Store")


def banks(root: Path):
    """题库目录下所有「含 question.mdb 的子目录」算一套题库。"""
    src = root / BANKS_DIRNAME
    if not src.is_dir():
        return src, []
    return src, [d for d in sorted(src.iterdir())
                 if d.is_dir() and (d / "question.mdb").is_file()]


def pack(src: Path, banks_list, out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for b in banks_list:
            for p in b.rglob("*"):
                rel = p.relative_to(src)
                if any(p.match(pat) for pat in JUNK_PATTERNS):
                    continue
                if p.is_dir():
                    # 显式写入目录项，空目录才留得住
                    z.writestr(str(rel).replace("\\", "/") + "/", "")
                else:
                    z.write(p, str(rel).replace("\\", "/"))
                    n += 1
    print("[题库] %d 套 / %d 个文件 → %s（%.1f MB）"
          % (len(banks_list), n, out, out.stat().st_size / 1024 / 1024))
    return n


def check(src: Path, banks_list, out: Path) -> int:
    """比对现有 zip 与磁盘题库的文件清单，返回差异条数。"""
    if not out.is_file():
        print("[题库] 没有 %s，直接打包即可" % out)
        return 1
    want = set()
    for b in banks_list:
        for p in b.rglob("*"):
            if any(p.match(pat) for pat in JUNK_PATTERNS):
                continue
            rel = str(p.relative_to(src)).replace("\\", "/")
            want.add(rel + "/" if p.is_dir() else rel)
    with zipfile.ZipFile(out) as z:
        have = set(z.namelist())
    missing, extra = sorted(want - have), sorted(have - want)
    for m in missing[:20]:
        print("  缺：", m)
    for e in extra[:20]:
        print("  多：", e)
    print("[题库] 差异 %d 条（缺 %d / 多 %d）" % (len(missing) + len(extra), len(missing), len(extra)))
    return 0 if not missing and not extra else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--check", action="store_true", help="只比对，不写")
    a = ap.parse_args()

    src, banks_list = banks(ROOT)
    if not banks_list:
        sys.exit("找不到题库：%s（需要一个含 question.mdb 的子目录）" % src)
    out = Path(a.out)
    if a.check:
        sys.exit(check(src, banks_list, out))
    pack(src, banks_list, out)


if __name__ == "__main__":
    main()
