# -*- coding: utf-8 -*-
"""出包前题库对账（7.1.0）：两条会静默毁掉安装包的链路。

## 为什么要它

**坑一：预置转储哈希失配 → 机房「题库未加载 · 0 题」**

内核读题库是四级流水（见 ``src/mdbload.py::load``）：
内存 → 用户缓存 → **预置转储** ``data/bankcache/question.cache.json`` →
pyodbc + ACE 驱动直读。第 3 级按 ``source_hash`` **严格相等**放行
（5.1.4 特意把"空哈希放行"改掉，否则会按旧评分标准判分）。

机房统一装 Office 2010（32 位），系统里**没有** 64 位 Access 驱动，所以
第 4 级必然失败。于是：题库换了（``question.mdb`` 哈希变）而转储没重生成
→ 前三级全不中 → 第 4 级连不上 → 学生端 0 题，界面只挂一句"题库未加载"，
老师完全看不出根因。这条必须在出包前挡住。

**坑二：``tauri.conf.json`` 的 resources 是手工枚举的白名单**

Tauri 对整目录通配不可靠、NSIS 又不复制空目录（题库里的空目录正是学生要
往里放东西的位置），所以题库是 **107 条逐文件白名单**。手工维护意味着：
新题库多一个素材文件，清单不会自动跟上，安装包里就少一个文件 —— 表现为
"某一题的素材打不开"，同样没有任何报错。

## 校验的四件事

1. ``question.mdb`` 的内容哈希 == ``data/bankcache/question.cache.json`` 的
   ``source_hash``（转储没过期）；
2. 转储本体可用：``format == xk-bank-dump/1``、``question`` 表非空；
3. 题库目录里那份 ``question.cache.json``（若有）同样对得上；
4. ``tauri.conf.json`` 的题库白名单 == 题库实际文件集（缺/多都报）。

## 用法

    python tools/audit_bank_pack.py          # 对账，失败退出码 1
    python tools/audit_bank_pack.py -v       # 顺带列出白名单分类统计

修法（脚本不自动改，避免私自重排 tauri.conf）：
- 转储失配 → ``python tools/make_bank_cache.py`` 重生成 ``data/bankcache/``；
- 白名单缺项 → 把报出来的文件按 ``"../../题库/<相对路径>": "题库/<相对路径>"``
  补进 ``desktop/src-tauri/tauri.conf.json`` 的 ``bundle.resources``。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import mdbload  # noqa: E402

CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
# resources 里题库条目的前缀（相对 desktop/src-tauri/）
BANK_PREFIX = "../../题库/"
# 系统垃圾：不参与对账（题库里 7 个 ini/Thumbs.db 是资源管理器留下的，
# 白名单里带不带都无害，不该让它把"有效文件对不对"这件事搅浑）
JUNK = {"thumbs.db"}


def _is_junk(name: str) -> bool:
    n = name.lower()
    return n in JUNK or (n.endswith(".ini") and "desktop" in n)


def find_bank() -> Path | None:
    """当前题库目录：优先 config.current_bank()，回落 题库/ 下第一个含 mdb 的。"""
    try:
        from src import config
        b = config.current_bank()
        if b and (Path(b) / "question.mdb").is_file():
            return Path(b)
    except Exception:
        pass
    root = ROOT / "题库"
    if root.is_dir():
        for p in sorted(root.iterdir()):
            if p.is_dir() and (p / "question.mdb").is_file():
                return p
    return None


def check_preset(bank: Path, errors: list, verbose: bool) -> None:
    mdb = bank / "question.mdb"
    key = mdbload.file_hash(mdb)
    print("  题库：%s" % bank.name)
    print("  question.mdb 内容哈希：%s" % key)

    targets = [ROOT / "data" / "bankcache" / "question.cache.json",
               bank / "question.cache.json"]
    hit = 0
    for p in targets:
        rel = p.relative_to(ROOT) if p.is_relative_to(ROOT) else p
        if not p.is_file():
            print("  SKIP %s 不存在" % rel)
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errors.append("%s 读不动：%s" % (rel, e))
            continue
        if not isinstance(d, dict) or d.get("format") != mdbload.CACHE_FORMAT:
            errors.append("%s 格式不是 %s" % (rel, mdbload.CACHE_FORMAT))
            continue
        got = (d.get("source_hash") or "").strip()
        rows = len((d.get("tables") or {}).get("question") or [])
        if got != key:
            errors.append("%s 转储过期：source_hash=%s 但题库是 %s"
                          "（先跑 tools/make_bank_cache.py）" % (rel, got or "(空)", key))
            continue
        if rows <= 0:
            errors.append("%s 里 question 表 0 行（空转储比没转储更坏）" % rel)
            continue
        hit += 1
        print("  OK   %s 命中（%d 题）" % (rel, rows))
    if hit == 0:
        errors.append("没有任何一份转储能被内核第 3 级命中：机房无 64 位 Access 驱动时"
                      "会直接掉到 ODBC 直读并失败，表现为「题库未加载 · 0 题」")


def check_resources(bank: Path, errors: list, verbose: bool) -> None:
    if not CONF.is_file():
        errors.append("找不到 %s" % CONF)
        return
    try:
        conf = json.loads(CONF.read_text(encoding="utf-8-sig"))
        resources = conf["bundle"]["resources"]
        if not isinstance(resources, dict):
            raise TypeError("resources 不是字典")
    except Exception as e:  # noqa: BLE001
        errors.append("%s 解析失败：%s" % (CONF.name, e))
        return

    want = set()
    # 白名单 key 形如 ../../题库/<题库名>/<相对路径>，所以和题库实际文件比对时
    # 要带上题库目录名这一层（题库名本身就是分发路径的一部分）
    for p in bank.rglob("*"):
        if p.is_file() and not _is_junk(p.name):
            want.add("%s/%s" % (bank.name, p.relative_to(bank).as_posix()))

    got = {}
    for k, v in resources.items():
        if not k.replace("\\", "/").startswith(BANK_PREFIX):
            continue
        rel = k.replace("\\", "/")[len(BANK_PREFIX):]
        if _is_junk(rel.rsplit("/", 1)[-1]):
            continue
        got[rel] = v

    missing = sorted(want - set(got))
    extra = sorted(set(got) - want)
    print("  题库文件 %d 个 / 白名单 %d 条" % (len(want), len(got)))

    if missing:
        errors.append("白名单漏了 %d 个文件（安装包会缺素材，课堂表现为"
                      "「某题素材打不开」）：%s" % (len(missing), ", ".join(missing[:6])))
    if extra:
        errors.append("白名单多出 %d 条题库里没有的文件（打包会失败或引用空路径）：%s"
                      % (len(extra), ", ".join(extra[:6])))

    # 映射目标必须落在 题库/<题库名>/ 之下，否则解包后内核找不到
    bad_dst = [k for k, v in got.items()
               if not str(v).replace("\\", "/").startswith("题库/")]
    if bad_dst:
        errors.append("resources 目标路径不在 题库/ 下：%s" % ", ".join(bad_dst[:4]))

    # 顺带盯住预置转储那条（它是安装机零驱动读题的关键）
    cache_key = "../../data/bankcache/question.cache.json"
    if cache_key not in {k.replace("\\", "/") for k in resources}:
        errors.append("resources 里没有 %s：安装包不带转储，"
                      "机房无驱动时必然「题库未加载」" % cache_key)
    elif not (ROOT / "data" / "bankcache" / "question.cache.json").is_file():
        errors.append("resources 声明了 %s 但源文件不存在" % cache_key)

    if verbose and got:
        by_top = {}
        for rel in got:
            top = rel.split("/")[0] if "/" in rel else "(根文件)"
            by_top[top] = by_top.get(top, 0) + 1
        for top, n in sorted(by_top.items()):
            print("    %-14s %3d 个" % (top, n))


def main() -> int:
    verbose = "-v" in sys.argv or "--verbose" in sys.argv
    print("题库出包对账（7.1.0）")
    bank = find_bank()
    if bank is None:
        print("  SKIP 没找到题库（缺 question.mdb），本次不校验")
        print("结论：跳过")
        return 0
    errors = []
    check_preset(bank, errors, verbose)
    check_resources(bank, errors, verbose)
    if errors:
        for e in errors:
            print("  FAIL " + e)
        print("结论：不能出包 —— 题库/转储/白名单不一致")
        return 1
    print("结论：题库、预置转储、打包白名单三者一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
