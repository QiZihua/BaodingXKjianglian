# -*- coding: utf-8 -*-
"""生成随包题库转储（`data/bankcache/question.cache.json`）。

**什么时候要跑**：官方题库换了新版本（`题库/` 里的 `question.mdb` 变了）。

**为什么要它**：4.0 的内核原先是"64 位 pyodbc + Access 驱动"直读 .mdb，
机房统一装 Office 2010（32 位）——系统里没有 64 位 ACE 驱动，装完打开就是
「题库未加载、0 题」。改成：随安装包带一份**已经转好的 JSON**，内核按 mdb 的
sha256 校验后直接用，**任何机器都不需要驱动**；哈希对不上（换了题库）才退回
ODBC 直读。所以每次换题库都必须重新生成一次，否则新题库读不出来。

**在哪跑**：构建机（装有 64 位 Office / Access Database Engine 的那台）。

用法：
    python tools/make_bank_cache.py                     # 用「当前题库」
    python tools/make_bank_cache.py "题库/2026保定信息技术全抽题库"
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, mdbload  # noqa: E402

OUT = ROOT / "data" / "bankcache" / "question.cache.json"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成随包题库转储（免 ODBC 读题库）")
    ap.add_argument("bank", nargs="?", default="",
                    help="题库目录；缺省用当前生效的那套")
    a = ap.parse_args(argv)

    bank = Path(a.bank) if a.bank else config.current_bank()
    if not bank:
        print("找不到题库：请显式传题库目录，或先把题库放进「题库/」目录")
        return 2
    if not config.is_bank(bank):
        print("不是有效题库（缺 %s）：%s" % (config.BANK_MDB_NAME, bank))
        return 2

    mdb = mdbload.mdb_path(bank)
    key = mdbload.file_hash(mdb)
    print("题库：%s" % bank)
    print("hash：%s" % key)

    try:
        # 强制真读一遍（不走缓存、也不走预置转储），必须用 ODBC
        d = mdbload._dump(mdb)
    except Exception as e:                      # noqa: BLE001
        print("读取失败：%s: %s" % (type(e).__name__, e))
        print("—— 这台机器缺 64 位 Access 驱动 / pyodbc。请换构建机，或装 "
              "Microsoft Access Database Engine 2016 Redistributable (x64)。")
        return 1

    rows = len(d["tables"].get("question") or [])
    if rows <= 0:
        print("转储里一道题都没有，拒绝写入（题库文件可能损坏）")
        return 1

    d["source_hash"] = key
    d["preset"] = "随包预置题库缓存（4.0，免 ODBC/Access 驱动）"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    print("已写入：%s（%.1f KB，%d 题）" % (OUT, OUT.stat().st_size / 1024, rows))
    print("提示：这份文件要跟着安装包发出去（tauri.conf.json 已映射到 data/bankcache/）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
