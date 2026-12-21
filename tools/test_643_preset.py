# -*- coding: utf-8 -*-
"""6.4.3 题库转储随内容包下发（学生端不带题库、也不一定有 Access 驱动）。

为什么单独一组回归
------------------
6.4.2 把「题库」从学生端安装包里拿掉以后，题库只能靠开机从教师机整包拉。
但内容包里原先只有 ``question.mdb``：落进机房那种只装 32 位 Office 的机器，
`mdbload.load()` 只能退回 ODBC 直读 → 没有 64 位 ACE 驱动 → 学生端顶栏
「题库未加载」，弹的却是"缺 Access 驱动"的安装引导（真机已复现）。
所以约定：**转储跟着内容包走**。教师端生成 ``question.cache.json``（按 mdb
内容哈希校验），学生机零驱动即可读题。

本组验四件事：
  1. `mdbload.ensure_preset` 能生成哈希对得上的转储；已是最新时不重复生成。
  2. 转储坏了/哈希不符时会重新生成（绝不沿用旧评分标准）。
  3. `ContentService.manifest()` 打出来的包里真的带着转储，且内容指纹跟着变
     （指纹不变 = 学生端不会重拉 = 修了也不生效，这条是本次事故的关键）。
  4. 假装本机没有 Access 驱动（``_pick_driver`` 返回 None），从包里解出来的
     题库目录仍能 `load()` 出题 —— 这就是学生机的处境。

用法：``.venv\\Scripts\\python.exe tools\\test_643_preset.py``
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import mdbload                                    # noqa: E402
from src.teacher.content_service import ContentService     # noqa: E402

FAILED: list[str] = []


def check(name: str, ok, detail: str = "") -> None:
    if ok:
        print("  OK   %s %s" % (name, detail))
    else:
        print("  FAIL %s %s" % (name, detail))
        FAILED.append(name)


def fake_dump(mdb: Path, rows: int = 3) -> dict:
    """一份结构正确的假转储（真跑 ODBC 的活由 make_bank_cache 负责）。"""
    return {
        "format": mdbload.CACHE_FORMAT,
        "source": mdb.name,
        "tables": {"question": [{"id": i + 1, "qst_type": 2} for i in range(rows)]},
        "summary": {"counts": {"question": rows}},
    }


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="xk643-preset-"))
    bank = work / "题库-2026保定"
    bank.mkdir()
    mdb = bank / mdbload.MDB_NAME
    mdb.write_bytes(b"fake-mdb-" + b"x" * 4096)          # 内容随便，哈希能有就行
    key = mdbload.file_hash(mdb)

    # 本机（构建机/教师机）"有驱动"：把 _dump 换成假实现，避免依赖真 ACE
    real_dump = mdbload._dump
    real_load = mdbload.load
    mdbload._dump = lambda p: fake_dump(Path(p), rows=3)   # type: ignore[assignment]
    mdbload._mem.clear()

    print("=== 1. ensure_preset 生成 / 复用 ===")
    out = mdbload.ensure_preset(bank)
    check("生成了转储", out is not None and Path(out).is_file(), str(out))
    d = json.loads(Path(out).read_text(encoding="utf-8"))
    check("转储哈希对得上 mdb", d.get("source_hash") == key, str(d.get("source_hash")))
    check("转储带题", len((d.get("tables") or {}).get("question") or []) == 3)
    mtime = Path(out).stat().st_mtime_ns
    mdbload.ensure_preset(bank)
    check("已是最新不重写", Path(out).stat().st_mtime_ns == mtime)

    print("=== 2. 哈希不符要重生成（不能沿用旧评分标准） ===")
    bad = json.loads(json.dumps(d))
    bad["source_hash"] = "0" * 21
    Path(out).write_text(json.dumps(bad), encoding="utf-8")
    out2 = mdbload.ensure_preset(bank)
    d2 = json.loads(Path(out2).read_text(encoding="utf-8"))
    check("旧哈希的转储被判过期并重写", d2.get("source_hash") == key, str(d2.get("source_hash")))

    print("=== 3. 内容包必须带着转储，指纹要跟着变 ===")
    cache = work / "contentcache"
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=cache, encrypt=False)
    before = svc._fingerprint(bank)
    Path(out).unlink()                                   # 回到"6.4.2 的包"：只有 mdb
    # 没有转储时的指纹，用来证明加转储会让版本变
    svc2 = ContentService(bank_dir_provider=lambda: bank, cache_dir=cache, encrypt=False)
    ver_no_preset = svc2._fingerprint(bank)
    man = svc.manifest()
    check("manifest 成功", man.get("ok") is True, str(man.get("reason") or ""))
    check("转储被补回题库目录", (bank / mdbload.PRESET_NAME).is_file())
    pkg_path = Path(svc._pkg)                            # _public 会剥掉 _pkg
    with zipfile.ZipFile(pkg_path) as z:
        names = z.namelist()
        check("包里有 question.cache.json", mdbload.PRESET_NAME in names, str(names[:4]))
        body = json.loads(z.read(mdbload.PRESET_NAME).decode("utf-8"))
        check("包内转储哈希对得上", body.get("source_hash") == key)
    check("内容指纹因转储而变化", man["version"] != ver_no_preset,
          "%s → %s" % (ver_no_preset, man["version"]))

    print("=== 4. 学生机没有驱动，从包里解出来也要能读题 ===")
    stu = work / "XKPractice" / "题库" / bank.name
    stu.mkdir(parents=True)
    with zipfile.ZipFile(pkg_path) as z:
        z.extractall(stu)
    mdbload._mem.clear()
    mdbload._pick_driver = lambda: None                  # type: ignore[assignment]
    _orig_driver = mdbload._driver
    mdbload._driver = None
    try:
        mdbload_d = mdbload.load(stu, force=True)
        check("零驱动也能读出题库", len(mdbload_d["tables"]["question"]) == 3)
    except Exception as e:                               # noqa: BLE001
        mdbload_d = None
        check("零驱动也能读出题库", False, "%s: %s" % (type(e).__name__, e))
    finally:
        mdbload._driver = _orig_driver

    if mdbload_d is None:
        # 驱动缺失时必须是"人话"，而且要点出教师端版本这条最可能的原因
        try:
            (stu / mdbload.PRESET_NAME).unlink()
            mdbload._mem.clear()
            mdbload.load(stu, force=True)
            check("没有转储时给出人话", False)
        except mdbload.MdbError as e:
            msg = str(e)
            check("没有转储时给出人话", "6.4.3" in msg or "转储" in msg, msg[:40])

    mdbload._dump = real_dump                             # type: ignore[assignment]
    mdbload.load = real_load                              # type: ignore[assignment]
    shutil.rmtree(work, ignore_errors=True)
    print()
    if FAILED:
        print("FAILED %d 项：%s" % (len(FAILED), ", ".join(FAILED)))
        return 1
    print("ALL OK (6.4.3: 转储生成/过期重写/随包下发/指纹变化/零驱动读题)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
