# -*- coding: utf-8 -*-
"""评分判分包：允许题库自带一套判分实现（``.judge/``），随内容包一起下发。

为什么要有这一层
----------------
评分标准里"评分点、分值、断言"本来就存在 ``question.mdb`` 的 rule / property 表里，
换题库就自动换掉了 —— 这一层不用管。真正麻烦的是"怎么读文档、怎么算这一分"的
**算法**，它写在 ``ruleengine.py`` 和 ``checker/`` 这十来个文件里，属于程序本体，
以前改一次就得重装全班学生端。

这一层让题库目录下可以再带一份同样结构的源码：

    <题库>/.judge/__init__.py
    <题库>/.judge/ruleengine.py
    <题库>/.judge/checker/*.py

它和 ``src/`` 里那份是"同一份代码的两个副本"，所以包内相对导入（``from .checker
import word``）原封不动就能跑。唯独 ``from .. import bank`` 指向的 ``bank`` 是程序
内置的题库读取模块、不该随包下发，加载时用 ``sys.modules`` 别名把它接到内置那份。

三道保险
--------
1. 加载前把包里每个 ``.py`` 编译一遍，语法错直接拒绝；
2. 加载后自检：``.judge.json`` 写了 ``selftest`` 就按它给的期望值验，没写就要求
   新引擎与内置引擎在同一批真实题上结果完全一致；
3. 运行期 :func:`grade` 包一层，任何异常都回退内置引擎重判 —— 最坏是"用旧算法
   判"，不会是"判不了分"。

``.judge`` 在题库目录内，所以内容指纹天然覆盖它：评分代码一改，全班自动重拉，
不需要另外的版本机制。
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import sys
import time
from pathlib import Path

PKG_NAME = "xk_judge"
JUDGE_DIR = ".judge"
META_FILE = ".judge.json"
ENTRY_FILE = "ruleengine.py"

# 缓存：{题库绝对路径: {"sig":..., "engine":module|None, "status":dict}}
_CACHE: dict[str, dict] = {}


# ---------------------------------------------------------------- 定位
def judge_root(bank_root: str | Path | None = None) -> Path:
    """当前题库下的判分包目录（不保证存在）。"""
    if bank_root is None:
        from . import config
        bank_root = config.current_bank()
    return Path(bank_root) / JUDGE_DIR


def has_pkg(bank_root: str | Path | None = None) -> bool:
    d = judge_root(bank_root)
    return (d / ENTRY_FILE).is_file() and (d / "checker").is_dir()


def meta(bank_root: str | Path | None = None) -> dict:
    """``.judge.json`` 的内容（没有就返回空 dict）。"""
    for cand in (judge_root(bank_root) / META_FILE,
                 judge_root(bank_root).parent / META_FILE):
        try:
            obj = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except Exception:  # noqa: BLE001
            continue
    return {}


def _sig_dir(d: Path) -> str:
    """目录内容的轻量签名：路径 + 大小 + 修改时间（够判"换没换"）。"""
    h = hashlib.sha256()
    for p in sorted(d.rglob("*.py")):
        try:
            st = p.stat()
        except OSError:
            continue
        h.update(p.relative_to(d).as_posix().encode("utf-8"))
        h.update(b"\0%d\0%d\0" % (st.st_size, int(st.st_mtime)))
    return h.hexdigest()[:16]


def _purge(name: str = PKG_NAME) -> None:
    for k in [k for k in list(sys.modules) if k == name or k.startswith(name + ".")]:
        sys.modules.pop(k, None)


# ---------------------------------------------------------------- 加载
def _compile_all(d: Path) -> tuple[bool, str]:
    """把包里每个 .py 编译一遍，只查语法（不执行）。"""
    bad = []
    for p in sorted(d.rglob("*.py")):
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except SyntaxError as exc:
            bad.append("%s 第 %s 行：%s" % (p.relative_to(d).as_posix(),
                                           exc.lineno, exc.msg))
        except Exception as exc:  # noqa: BLE001
            bad.append("%s：%s" % (p.relative_to(d).as_posix(), exc))
    if bad:
        return False, "评分模块有语法错误：" + "；".join(bad[:3])
    return True, ""


def _load_module(d: Path):
    """把目录当成一个包加载，返回包对象（此时还没导入 ruleengine）。"""
    _purge()
    spec = importlib.util.spec_from_file_location(
        PKG_NAME, d / "__init__.py",
        submodule_search_locations=[str(d)])
    if spec is None or spec.loader is None:
        raise ImportError("无法从 %s 加载评分模块" % d)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[PKG_NAME] = mod

    # 包里 `from .. import bank` → 接到内置 bank（bank.py 不下发、不该被覆盖）
    from . import bank as real_bank
    sys.modules[PKG_NAME + ".bank"] = real_bank

    spec.loader.exec_module(mod)
    return mod


def _sig(rep) -> tuple:
    if rep is None:
        return ("None",)
    return (round(float(getattr(rep, "total", 0) or 0), 3),
            round(float(getattr(rep, "got", 0) or 0), 3),
            len(getattr(rep, "steps", None) or []),
            tuple(round(float(getattr(s, "got", 0) or 0), 3)
                  for s in (getattr(rep, "steps", None) or [])))


def _find_sample(bank_root: Path, q: dict) -> str | None:
    """题内素材的实际落点：``<题库>/<asset_dir>/<exam_dir>/<target>``。"""
    asset, exam, target = q.get("asset_dir"), q.get("exam_dir"), q.get("target")
    if not asset or not target:
        return None
    for c in (bank_root / asset / (exam or "") / target,
              bank_root / asset / target):
        if c.is_file():
            return str(c)
    return None


def selftest(engine, bank_root: str | Path, limit: int = 6) -> dict:
    """自检：``.judge.json`` 有期望值就照期望值验，否则与内置引擎逐项对拍。

    返回 ``{"ok":bool, "mode":"expect|parity|skipped", "rows":[...], "msg":str}``
    """
    bank_root = Path(bank_root)
    expect = {}
    m = meta(bank_root)
    for row in (m.get("selftest") or []):
        try:
            qid = str(row.get("id") or "").strip()
            if qid:
                expect[qid] = (round(float(row.get("total") or 0), 3),
                               round(float(row.get("got") or 0), 3))
        except Exception:  # noqa: BLE001
            continue

    from . import bank as bd
    try:
        qs = bd.all_questions()
        bdobj = bd.bankdata_obj()
    except Exception as exc:  # noqa: BLE001
        return {"ok": True, "mode": "skipped", "rows": [],
                "msg": "题库未就绪，只做了语法检查（%s）" % exc}
    if not qs or bdobj is None:
        return {"ok": True, "mode": "skipped", "rows": [],
                "msg": "题库未就绪，只做了语法检查"}

    from . import ruleengine as builtin

    mode = "expect" if expect else "parity"
    rows, bad, seen = [], 0, set()
    for q in qs:
        if len(rows) >= limit:
            break
        qid = str(q.get("id") or "")
        tp = _find_sample(bank_root, q)
        if not tp:
            continue
        if expect and qid not in expect and q.get("type") in seen:
            continue
        if not expect and q.get("type") in seen:      # 对拍模式：每类一道
            continue
        seen.add(q.get("type"))
        try:
            got_rep = engine.grade_question(q, bdobj, root=str(bank_root), target=tp)
        except Exception as exc:  # noqa: BLE001
            rows.append({"id": qid, "type": q.get("type"), "ok": False,
                         "msg": "判分抛异常：%s" % exc})
            bad += 1
            continue
        if expect:
            want = expect.get(qid)
            if want is None:
                rows.append({"id": qid, "type": q.get("type"), "ok": True,
                             "msg": "未列期望值，只验不崩"})
                continue
            got = (round(float(got_rep.total or 0), 3),
                   round(float(got_rep.got or 0), 3))
            ok = got == want
            rows.append({"id": qid, "type": q.get("type"), "ok": ok,
                         "msg": "" if ok else "期望 %s，实得 %s" % (want, got)})
        else:
            base = builtin.grade_question(q, bdobj, root=str(bank_root), target=tp)
            ok = _sig(base) == _sig(got_rep)
            rows.append({"id": qid, "type": q.get("type"), "ok": ok,
                         "msg": "" if ok else "与内置引擎不一致（%s vs %s）"
                                % (_sig(base), _sig(got_rep))})
        bad += 0 if rows[-1]["ok"] else 1

    if not rows:
        return {"ok": True, "mode": "skipped", "rows": [],
                "msg": "当前题库找不到可验的样题，只做了语法检查"}
    return {"ok": bad == 0, "mode": mode, "rows": rows,
            "msg": "" if bad == 0 else "%d 项自检未通过" % bad}


# ---------------------------------------------------------------- 对外
def status(force: bool = False, bank_root: str | Path | None = None) -> dict:
    """判分包状态（给界面/接口显示，必要时触发一次加载）。"""
    from . import config
    bank_root = Path(bank_root or config.current_bank())
    key = str(bank_root)
    d = bank_root / JUDGE_DIR

    base = {"present": has_pkg(bank_root), "ready": False, "engine": "builtin",
            "version": str(meta(bank_root).get("version") or ""),
            "files": int(meta(bank_root).get("files") or 0),
            "at": int(meta(bank_root).get("at") or 0),
            "msg": "", "selftest": [], "mode": "", "bank": bank_root.name}
    if not base["present"]:
        base["msg"] = "用程序内置的评分（题库未自带评分模块）"
        return base

    sig = _sig_dir(d)
    hit = _CACHE.get(key)
    if not force and hit and hit.get("sig") == sig:
        out = dict(hit["status"])
        out["present"] = True
        return out

    # 真正加载一次
    t0 = time.time()
    ok, msg = _compile_all(d)
    if not ok:
        st = dict(base, ready=False, msg=msg, mode="compile")
    else:
        try:
            _load_module(d)
            engine = importlib.import_module(PKG_NAME + "." + ENTRY_FILE[:-3])
        except Exception as exc:  # noqa: BLE001
            st = dict(base, ready=False, mode="import",
                      msg="评分模块加载失败：%s" % exc)
        else:
            r = selftest(engine, bank_root)
            st = dict(base, ready=bool(r.get("ok")), mode=str(r.get("mode") or ""),
                      msg=str(r.get("msg") or "") or "评分模块自检通过",
                      selftest=list(r.get("rows") or []),
                      engine="pkg" if r.get("ok") else "builtin")
            if not st["files"]:
                st["files"] = sum(1 for _ in d.rglob("*.py"))
            if not st["version"]:
                st["version"] = sig
    st["cost_ms"] = int((time.time() - t0) * 1000)
    _CACHE[key] = {"sig": sig, "engine": (sys.modules.get(PKG_NAME + "." + ENTRY_FILE[:-3])
                                          if st.get("engine") == "pkg" else None),
                   "status": st}
    return dict(st)


def engine(bank_root: str | Path | None = None):
    """取当前该用的判分引擎：判分包自检通过就用它，否则用内置。"""
    st = status(bank_root=bank_root)
    if st.get("engine") == "pkg":
        mod = sys.modules.get(PKG_NAME + "." + ENTRY_FILE[:-3])
        if mod is None:                    # 被别的加载动作清掉了，重载一次
            status(force=True, bank_root=bank_root)
            mod = sys.modules.get(PKG_NAME + "." + ENTRY_FILE[:-3])
        if mod is not None:
            return mod
    from . import ruleengine as builtin
    return builtin


def using_pkg(bank_root: str | Path | None = None) -> bool:
    return status(bank_root=bank_root).get("engine") == "pkg"


def grade(q, bd, root=None, target=None, original=None, bank_root=None):
    """统一判分入口：优先判分包，运行期出任何问题回退内置重判一次。"""
    from . import ruleengine as builtin
    eng = engine(bank_root=bank_root)
    if eng is builtin:
        return builtin.grade_question(q, bd, root=root, target=target,
                                      original=original)
    try:
        return eng.grade_question(q, bd, root=root, target=target,
                                  original=original)
    except Exception:  # noqa: BLE001  最坏是"用旧算法判"，不能是"判不了分"
        return builtin.grade_question(q, bd, root=root, target=target,
                                      original=original)


def warm_up() -> dict:
    """启动时预热：把加载与自检的开销挪到开机，别落在第一道题上。"""
    try:
        return status()
    except Exception as exc:  # noqa: BLE001
        return {"present": False, "ready": False, "engine": "builtin",
                "msg": "预热失败：%s" % exc}