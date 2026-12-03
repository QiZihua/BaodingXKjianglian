# -*- coding: utf-8 -*-
"""CLI：从题库生成 5.2.0 教师端内容包（实现在 src/content_builder.py）。

用法：
    python tools/make_content_pack.py
    python tools/make_content_pack.py "题库/2026保定信息技术全抽题库"
    python tools/make_content_pack.py --force --out data/content/custom
    python tools/make_content_pack.py --all-types   # 正式发布前打开全题型
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config  # noqa: E402
from src import content_builder  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成 5.2.0 教师端内容包")
    ap.add_argument("bank", nargs="?", default="",
                    help="题库目录；缺省用当前生效题库")
    ap.add_argument("--out", default="", help="内容包根目录（缺省 项目/data/content）")
    ap.add_argument("--version", default="", help="覆盖 bank_version（一般不用）")
    ap.add_argument("--force", action="store_true", help="覆盖同名版本目录")
    ap.add_argument("--all-types", action="store_true",
                    help="manifest 直接打开全部题型；默认只开 win/net")
    a = ap.parse_args(argv)
    bank = Path(a.bank) if a.bank else config.current_bank()
    if not bank:
        print("找不到题库")
        return 2
    out = Path(a.out) if a.out else content_builder.default_out()
    try:
        content_builder.build(bank, out, a.version, a.force, a.all_types)
    except Exception as e:  # noqa: BLE001
        print("生成失败：%s: %s" % (type(e).__name__, e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
