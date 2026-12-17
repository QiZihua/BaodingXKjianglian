# -*- coding: utf-8 -*-
"""5.11 评分判分包：题库自带的判分实现能否安全热更新。

这一套守的是六件事：
  1. 题库不带 ``.judge/`` 时，一切照旧走内置判分（不能因为加了这层就改变默认行为）
  2. 带了一个正常的包 → 加载成功、自检通过、判分结果与内置完全一致
  3. 包里语法错 → 拒绝加载、回退内置，且**判分照样出分**
  4. 包能加载但算法被判坏了 → 自检对拍拦住，回退内置
  5. 算法确实要改时，走 ``.judge.json`` 的 selftest 期望值，按期望值受控发布
  6. 自检过了但运行期某道题抛异常 → 该题回退内置重判，绝不"判不了分"

跑：python tools/test_511_judge_pkg.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import bank as bd                                     # noqa: E402
from src import config, judge_pkg                              # noqa: E402

PASS = 0
FAIL = 0
TMP = Path(tempfile.mkdtemp(prefix="xk-judge-test-"))


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s %s" % (name, extra))
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, extra))


def _copy_bank(tag: str) -> Path:
    src = Path(config.current_bank())
    dst = TMP / ("题库-" + tag)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", ".judge"))
    return dst


def _install_pkg(bank_root: Path, entry_src: Path | None = None) -> None:
    """把 src 里的判分实现装成题库的 ``.judge/``。"""
    d = bank_root / judge_pkg.JUDGE_DIR
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / "__init__.py").write_text("", encoding="utf-8")
    shutil.copy2(entry_src or (ROOT / "src" / "ruleengine.py"), d / "ruleengine.py")
    shutil.copytree(ROOT / "src" / "checker", d / "checker",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (d / judge_pkg.META_FILE).write_text(json.dumps({
        "version": "t1", "files": 11, "at": 1700000000}, ensure_ascii=False),
        encoding="utf-8")


def _sample_question(bank_root: Path, skip_ids=()):
    """挑一道有素材的题：返回 (题目, target 绝对路径)。"""
    for q in bd.all_questions():
        qid = str(q.get("id") or "")
        if qid in skip_ids:
            continue
        tp = judge_pkg._find_sample(bank_root, q)
        if tp:
            return q, tp
    return None, None


def _sig(rep):
    return judge_pkg._sig(rep)


def main():
    print("准备：复制一份题库到临时目录（不动真题库）")
    bank_root = _copy_bank("nojudge")
    print("  题库：", bank_root.name)

    from src import ruleengine as builtin

    print("\n一、题库不带评分模块时，行为必须和以前一样")
    bd.autoload()
    bdobj = bd.bankdata_obj()
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("present=false", st["present"] is False)
    ok("engine=builtin", st["engine"] == "builtin")
    ok("提示语指向内置", "内置" in st["msg"], st["msg"])
    q, tp = _sample_question(bank_root)
    ok("能挑到样题", q is not None, q.get("id") if q else "")
    base = builtin.grade_question(q, bdobj, root=str(bank_root), target=tp)
    got = judge_pkg.grade(q, bdobj, root=str(bank_root), target=tp, bank_root=bank_root)
    ok("判分结果与内置一致", _sig(base) == _sig(got), str(_sig(got)))

    print("\n二、装一个正常包：加载 + 自检 + 判分一致")
    _install_pkg(bank_root)
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("present=true", st["present"] is True)
    ok("ready=true", st["ready"] is True, st["msg"])
    ok("engine=pkg", st["engine"] == "pkg")
    ok("自检走对拍模式", st["mode"] == "parity", st["mode"])
    ok("自检有样题", len(st["selftest"]) > 0, "%d 道" % len(st["selftest"]))
    ok("自检全通过", all(r["ok"] for r in st["selftest"]))
    WHITE = {r["id"] for r in st["selftest"]}      # 自检用的那几道，测试六拿来做白名单
    got = judge_pkg.grade(q, bdobj, root=str(bank_root), target=tp, bank_root=bank_root)
    ok("热更新引擎判分与内置一致", _sig(base) == _sig(got), str(_sig(got)))
    ok("engine() 真的返回包里那份", judge_pkg.engine(bank_root=bank_root) is not builtin)
    ok("包内 checker 子模块已加载", "xk_judge.checker" in sys.modules)

    print("\n三、包里语法错：拒绝加载，判分照样出分")
    d = bank_root / judge_pkg.JUDGE_DIR
    (d / "checker" / "broken.py").write_text("def f(:\n    pass\n", encoding="utf-8")
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("ready=false", st["ready"] is False)
    ok("engine 回退 builtin", st["engine"] == "builtin")
    ok("提示语法错误", "语法错误" in st["msg"], st["msg"][:60])
    got = judge_pkg.grade(q, bdobj, root=str(bank_root), target=tp, bank_root=bank_root)
    ok("判分仍出分且与内置一致", _sig(base) == _sig(got), str(_sig(got)))
    (d / "checker" / "broken.py").unlink()

    print("\n四、包能加载但算法被判坏：对拍拦住")
    bad = TMP / "bad_ruleengine.py"
    bad.write_text(
        "# -*- coding: utf-8 -*-\n"
        "from .checker.common import Report\n"
        "def grade_question(question, bd, root=None, target=None, original=None):\n"
        "    return Report(qid=question.get('id', 0), subject=question.get('type'),\n"
        "                  total=999.0, got=999.0)\n", encoding="utf-8")
    _install_pkg(bank_root, entry_src=bad)
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("ready=false", st["ready"] is False, st["msg"][:60])
    ok("engine 回退 builtin", st["engine"] == "builtin")
    ok("自检给出了不一致的样题",
       any(not r["ok"] for r in st["selftest"]), str(len(st["selftest"])))

    print("\n五、算法确实要改时：按 .judge.json 的期望值受控发布")
    (d / judge_pkg.META_FILE).write_text(json.dumps({
        "version": "t2", "files": 11, "at": 1700000000,
        "selftest": [{"id": str(q.get("id")), "total": 999.0, "got": 999.0}],
    }, ensure_ascii=False), encoding="utf-8")
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("ready=true（符合期望值）", st["ready"] is True, st["msg"])
    ok("engine=pkg", st["engine"] == "pkg")
    ok("自检走期望值模式", st["mode"] == "expect", st["mode"])

    print("\n六、自检过了但运行期某道题炸：该题回退内置，绝不判不了分")
    flaky = TMP / "flaky_ruleengine.py"
    flaky.write_text(
        "# -*- coding: utf-8 -*-\n"
        "import src.ruleengine as _real\n"
        "_OK = {qid}\n"
        "def grade_question(question, bd, root=None, target=None, original=None):\n"
        "    if str(question.get('id')) not in _OK:\n"
        "        raise RuntimeError('boom')\n"
        "    return _real.grade_question(question, bd, root=root, target=target,\n"
        "                                original=original)\n"
        .format(qid=repr(WHITE)), encoding="utf-8")
    _install_pkg(bank_root, entry_src=flaky)
    (d / judge_pkg.META_FILE).write_text(json.dumps({
        "version": "t3", "files": 11, "at": 1700000000,
    }, ensure_ascii=False), encoding="utf-8")
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("自检通过（白名单内那几题正常）", st["ready"] is True, st["msg"])
    q2, tp2 = _sample_question(bank_root, skip_ids=WHITE)
    ok("挑到白名单外的题", q2 is not None, q2.get("id") if q2 else "")
    if q2:
        rep = judge_pkg.grade(q2, bdobj, root=str(bank_root), target=tp2,
                              bank_root=bank_root)
        want = builtin.grade_question(q2, bdobj, root=str(bank_root), target=tp2)
        ok("运行期异常已回退内置并出分", _sig(rep) == _sig(want), str(_sig(rep)))

    print("\n七、删掉包后立刻回到内置")
    shutil.rmtree(d)
    st = judge_pkg.status(force=True, bank_root=bank_root)
    ok("present=false", st["present"] is False)
    ok("engine=builtin", st["engine"] == "builtin")

    print("\n%d 项通过，%d 项失败" % (PASS, FAIL))
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()