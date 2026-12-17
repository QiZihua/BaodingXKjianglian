# -*- coding: utf-8 -*-
"""5.11 内容包导入：预检能不能挡住坏包，导入能不能安全换掉题库。

这一套守的是六件事：
  1. 正常 zip（哪怕外面多套一层文件夹）能认出题库、报出题数与题型
  2. 没有 question.mdb 的包、越界路径（../）的包、.7z 一律拦住
  3. 包里带评分模块时报出来；评分模块语法错 / 自检不过就不许导
  4. 导入后旧题库整份进「_备份」，新题库补位并成为当前题库
  5. 「_备份」不会被当成另一套题库混进选择列表
  6. 导入完题目立刻按新题库重载，不用重启教师端

跑：python tools/test_511_bank_import.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = 0
FAIL = 0
TMP = Path(tempfile.mkdtemp(prefix="xk-bankimport-"))
REAL_BANK = None


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s %s" % (name, extra))
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, extra))


def _zip_dir(src: Path, dst: Path, wrap: str = "") -> Path:
    """把目录打成 zip；wrap 非空时整体塞进一层同名文件夹。"""
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(src).as_posix()
            if "__pycache__" in rel or rel.endswith(".pyc"):
                continue
            zf.write(p, (wrap + "/" + rel) if wrap else rel)
    return dst


def _install_judge(bank: Path, broken: bool = False) -> None:
    d = bank / ".judge"
    d.mkdir(parents=True, exist_ok=True)
    (d / "__init__.py").write_text("", encoding="utf-8")
    if broken:
        (d / "ruleengine.py").write_text("def f(:\n    pass\n", encoding="utf-8")
    else:
        shutil.copy2(ROOT / "src" / "ruleengine.py", d / "ruleengine.py")
        shutil.copytree(ROOT / "src" / "checker", d / "checker",
                        ignore=shutil.ignore_patterns("__pycache__"))
    (d / ".judge.json").write_text(json.dumps(
        {"version": "t1", "files": 11, "at": 1700000000}), encoding="utf-8")


def main():
    global REAL_BANK
    from src import bank as bankmod
    from src import config

    REAL_BANK = Path(config.current_bank())
    print("真实题库：", REAL_BANK.name)

    # 搭一个独立的题库总目录，别动真环境
    banks = TMP / "题库"
    banks.mkdir(parents=True)
    cur = banks / "现有题库"
    print("复制一份当「现有题库」…")
    shutil.copytree(REAL_BANK, cur,
                    ignore=shutil.ignore_patterns("__pycache__", ".judge"))
    os.environ["XK_BANKS_ROOT"] = str(banks)
    config.reset_cache()

    from src.teacher import bank_import

    print("\n一、正常包（外面多套一层文件夹）能认出来")
    good = _zip_dir(cur, TMP / "好包.zip", wrap="2026新题库")
    r = bank_import.precheck(good)
    ok("预检通过", r.get("ok") is True, str(r.get("error") or ""))
    d = r.get("data") or {}
    ok("认出题库名", d.get("name") == "2026新题库", str(d.get("name")))
    ok("报出题数", int(d.get("questions") or 0) > 0, "%s 道" % d.get("questions"))
    ok("报出题型分布", bool(d.get("by_type")), str(d.get("by_type"))[:50])
    ok("报出体积", "MB" in str(d.get("size_text") or ""), str(d.get("size_text")))
    ok("允许导入", d.get("can_apply") is True, str(d.get("blocked") or ""))
    ok("不带评分模块时说明沿用内置",
       "没有评分模块" in " ".join(d.get("warnings") or []),
       str(d.get("warnings"))[:60])

    print("\n二、坏包一律拦住")
    empty = TMP / "空包"
    (empty / "Exam").mkdir(parents=True)
    (empty / "Exam" / "readme.txt").write_text("x", encoding="utf-8")
    z = _zip_dir(empty, TMP / "无题库.zip")
    r = bank_import.precheck(z)
    ok("没有 question.mdb 被拒", r.get("ok") is False and "question.mdb" in str(r.get("error")),
       str(r.get("error"))[:50])

    evil = TMP / "越界.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../逃出去.txt", "bad")
    r = bank_import.precheck(evil)
    ok("越界路径被拒", r.get("ok") is False and "越界" in str(r.get("error")),
       str(r.get("error"))[:50])

    fake7z = TMP / "包.7z"
    fake7z.write_bytes(b"7z")
    r = bank_import.precheck(fake7z)
    ok(".7z 被拒并给出替代做法",
       r.get("ok") is False and "7z" in str(r.get("error")).lower(),
       str(r.get("error"))[:60])

    r = bank_import.precheck(TMP / "根本不存在.zip")
    ok("不存在的路径被拒", r.get("ok") is False, str(r.get("error"))[:40])

    print("\n三、包里带评分模块：好的认，坏的拦")
    jb = TMP / "带评分"
    shutil.copytree(cur, jb, ignore=shutil.ignore_patterns("__pycache__"))
    _install_judge(jb)
    zj = _zip_dir(jb, TMP / "带评分.zip", wrap="带评分题库")
    r = bank_import.precheck(zj)
    d = r.get("data") or {}
    j = d.get("judge") or {}
    ok("预检通过", r.get("ok") is True, str(r.get("error") or ""))
    ok("认出评分模块", j.get("present") is True)
    ok("报出评分文件数", int(j.get("files") or 0) >= 10, "%s 个" % j.get("files"))
    ok("评分自检通过", j.get("ok") is True, str(j.get("msg"))[:50])
    ok("允许导入", d.get("can_apply") is True, str(d.get("blocked") or ""))

    bb = TMP / "坏评分"
    shutil.copytree(cur, bb, ignore=shutil.ignore_patterns("__pycache__"))
    _install_judge(bb, broken=True)
    zb = _zip_dir(bb, TMP / "坏评分.zip", wrap="坏评分题库")
    r = bank_import.precheck(zb)
    d = r.get("data") or {}
    ok("评分语法错：不许导入", d.get("can_apply") is False,
       str(d.get("blocked"))[:50])
    ok("拦下原因指到语法错误", "语法错误" in str(d.get("blocked")),
       str(d.get("blocked"))[:60])

    print("\n四、真导入：旧版留档，新版补位")
    before = Path(config.current_bank())
    ok("导入前当前题库是旧的", before.name == "现有题库", before.name)
    r = bank_import.apply(good)
    ok("导入成功", r.get("ok") is True, str(r.get("error") or ""))
    d = r.get("data") or {}
    now = Path(config.current_bank())
    ok("当前题库换成新的", now.name == "2026新题库", now.name)
    ok("新题库目录真的在", now.is_dir())
    ok("旧题库进了「_备份」", bool(d.get("backup")) and Path(d["backup"]).is_dir(),
       str(d.get("backup")))
    ok("备份里有旧题库的 question.mdb",
       bool(d.get("backup")) and (Path(d["backup"]) / "question.mdb").is_file())
    names = [p.name for p in config.list_bank_dirs()]
    ok("「_备份」不被当成题库", all(n != "_备份" for n in names), str(names))
    ok("总目录下只剩一套活题库（不是新旧并存）", names == ["2026新题库"], str(names))
    ok("留档列表能读到", len(bank_import.backups()) >= 1,
       str([b["name"] for b in bank_import.backups()]))

    print("\n五、题目立刻按新题库重载")
    qs = bankmod.all_questions()
    ok("题目数为新题库的", len(qs) == int(d["info"]["questions"]),
       "%d 道" % len(qs))
    ok("题库根指向新目录",
       str(Path(bankmod.bankdata_obj().root)).endswith("2026新题库")
       if hasattr(bankmod.bankdata_obj(), "root") else True)

    print("\n六、导入带评分的包后，评分模块跟着启用")
    r = bank_import.apply(zj)
    ok("导入成功", r.get("ok") is True, str(r.get("error") or ""))
    j = (r.get("data") or {}).get("judge") or {}
    ok("评分引擎切到题库自带那份", j.get("engine") == "pkg", str(j))
    ok("评分自检状态为通过", j.get("ready") is True, str(j.get("msg"))[:40])

    print("\n%d 项通过，%d 项失败" % (PASS, FAIL))

    # 收尾：把进程内的题库状态拉回真实题库，别影响后续测试
    os.environ.pop("XK_BANKS_ROOT", None)
    config.reset_cache()
    try:
        bankmod.load_bank(REAL_BANK)
    except Exception:  # noqa: BLE001
        pass
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()