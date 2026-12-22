# -*- coding: utf-8 -*-
"""7.0.1 操作提示（hints）专项回归 + /api/assign 浮点 ts。

为什么单独一组回归
------------------
「操作提示」是 6.3 就上线的功能（学生端题目卡上的「看提示」），链路横跨
题库（hints.json）→ 内核（bank.hints_of / /api/bank/question）→ 学生端
（独立置顶窗 + 二次确认）→ 判分（used_hint）→ 教师端（reports.used_hint）。
它**没有**独立回归，一直是靠"顺手试一下"验证的，于是：

  · 题库更新后 hints.json 少一个字段、少一道题，没人发现（界面只是没提示可点）；
  · 判分降级（看过提示不弹彩蛋、不给星）被改坏了，也没人发现；
  · 教师端在 7.0.0 之前**根本看不到**谁用过提示——课堂 Beta 没法评估。

这组用例把上面四段各钉一条，改动任何一段都会红：

  ① hints.json 覆盖率与字段完整性（73 题 / 307 点，逐点非空）；
  ② bank.hints_of 真能按题号取到提示点（题库装载后）；
  ③ 判分降级：allow_egg=False 时满分快答也不出彩蛋，只出 full；
  ④ 教师端：used_hint 落库 → hint_used_map 聚合 → /api/teacher/students 的
     hintUsed → 学生详情逐条记录也带 hintUsed。

外加一条现场缺陷的守卫：/api/assign 的 ``ts`` 是浮点秒，7.0.0 的
``AssignStateData.ts: int`` 让教师在途下发时学生端每 5 秒吃一个 500
（诊断包 301 行全是它）。这里用响应模型直接校验一遍。

用法：``.venv\\Scripts\\python.exe tools\\test_710_hint.py``
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILED: list[str] = []

BANK_DIR = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK_DIR / "hints.json"

# 7.0.1 现场基线。题库后续增补只会更多，所以用 >=；掉到线下说明有人改坏了数据。
MIN_QUESTIONS = 73
MIN_POINTS = 307


def check(name: str, ok, detail: str = "") -> None:
    if ok:
        print("  OK   %s %s" % (name, detail))
    else:
        print("  FAIL %s %s" % (name, detail))
        FAILED.append(name)


# ---------------------------------------------------------------- ① 提示数据
def test_hints_file() -> dict:
    check("hints.json 在题库根目录", HINTS.exists(), str(HINTS))
    if not HINTS.exists():
        return {}
    data = json.loads(HINTS.read_text(encoding="utf-8"))
    check("hints.json 版本是 1", data.get("version") == 1, str(data.get("version")))
    qs = data.get("questions") or {}
    check("覆盖题数达到基线", len(qs) >= MIN_QUESTIONS,
          "%d 题（基线 %d）" % (len(qs), MIN_QUESTIONS))

    total = 0
    empty_q, bad_pt = [], []
    for code, block in qs.items():
        pts = (block or {}).get("points") or []
        if not pts:
            empty_q.append(code)
            continue
        total += len(pts)
        for i, pt in enumerate(pts):
            if not isinstance(pt, dict):
                bad_pt.append("%s#%d 不是对象" % (code, i))
                continue
            if not str(pt.get("target") or "").strip():
                bad_pt.append("%s#%d 缺 target" % (code, i))
            if not str(pt.get("path_hint") or "").strip():
                bad_pt.append("%s#%d 缺 path_hint" % (code, i))
            try:
                if float(pt.get("pnt") or 0) <= 0:
                    bad_pt.append("%s#%d 分值非正" % (code, i))
            except (TypeError, ValueError):
                bad_pt.append("%s#%d 分值不是数字" % (code, i))
    check("每个题号都有提示点", not empty_q, str(empty_q[:5]))
    check("提示点总数达到基线", total >= MIN_POINTS,
          "%d 点（基线 %d）" % (total, MIN_POINTS))
    check("每个提示点都有 target/path_hint/分值", not bad_pt, str(bad_pt[:5]))
    return qs


# ------------------------------------------------------- ② 内核按题号取提示
def test_bank_hints(qs: dict) -> None:
    from src import bank

    bank.reload()
    rows = bank.load_all()
    codes = []
    for items in (rows or {}).values():
        for q in items:
            codes.append(str(q.get("code") or q.get("id") or ""))
    missing = [c for c in qs if c not in codes]
    # hints.json 的题号应与题库一致；多出来的提示点说明题库删题后没清 hints
    check("hints.json 的题号都在题库里", not missing, str(missing[:5]))

    hit = None
    for c in qs:
        got = bank.hints_of(c)
        if got:
            hit = (c, got)
            break
    check("bank.hints_of 能取到提示点", hit is not None)
    if hit:
        c, got = hit
        first = got[0]
        check("提示点字段可直接给前端",
              set(["target", "pnt", "path_hint"]) <= set(first),
              "%s → %s" % (c, sorted(first)))
    check("未知题号返回空列表而不是抛错", bank.hints_of("999999") == [])


# ---------------------------------------------------------- ③ 判分降级口径
def test_hint_no_egg() -> None:
    from src import timer

    fast = max(1.0, timer.EGG_LIMIT - 10)
    egg = timer.result_text(fast, True, allow_egg=True)
    check("没用提示：满分快答给彩蛋", egg and egg.get("kind") == "egg", str(egg))

    dull = timer.result_text(fast, True, allow_egg=False)
    check("用过提示：满分快答降级 full", dull and dull.get("kind") == "full", str(dull))

    slow = timer.result_text(timer.EGG_LIMIT + 30, True, allow_egg=True)
    check("没用提示但超时：不给彩蛋", slow and slow.get("kind") == "full", str(slow))


# ------------------------------------------- ④ 教师端：落库 → 聚合 → 接口
def _seed(db) -> None:
    """一个班两个人：甲看过提示做对两题，乙没看提示做对一题。"""
    now = int(time.time())
    base = {
        "klass": "26", "host": "pc-01", "ip": "172.16.15.101",
        "subject": "Word", "total": 10.0, "score": 10.0, "seconds": 40,
        "ts": now, "qtitle": "测试题", "demo": 0,
    }
    for i, qid in enumerate((6101, 6102), start=1):
        msg = dict(base, student="甲", qid=qid, used_hint=1)
        db.add(msg)
    db.add(dict(base, student="乙", qid=6101, host="pc-02",
                ip="172.16.15.102", used_hint=0))
    # 演示记录不算（教师机自己开学生端讲题的满分演示）
    db.add(dict(base, student="甲", qid=6103, demo=1, used_hint=1))


def test_teacher_hint_visible() -> None:
    from core import state as kstate
    from core.routers import teacher as teacher_router
    from core.routers.teacher_parts import overview as overview_part
    from src.teacher.db import TeacherDB

    tmp = Path(tempfile.mkdtemp(prefix="xk-710-"))
    db = TeacherDB(str(tmp / "teacher.db"))
    teacher_router._DB = db
    kstate.STATE.mode = "teacher"
    _seed(db)

    # 落库：used_hint 真的进了 reports
    rows = db.q.execute(
        "SELECT qid, COALESCE(used_hint,0) FROM reports WHERE student='甲' "
        "AND COALESCE(demo,0)=0 ORDER BY qid").fetchall()
    check("used_hint 落库", rows == [(6101, 1), (6102, 1)], str(rows))

    # 聚合：按 (班级, 姓名) 去重计数，演示记录不算
    m = db.hint_used_map()
    check("hint_used_map 计数按人", m.get(("26", "甲")) == 2, str(m))
    check("没看提示的人不出现", ("26", "乙") not in m, str(m))
    check("演示记录不计入", all(k[1] != "甲" or v == 2 for k, v in m.items()), str(m))

    # 接口：/api/teacher/students 的每条都带 hintUsed
    data = overview_part.students(klass="26")
    items = {it["student"]: it for it in data["data"]["items"]}
    check("学生列表带 hintUsed", items.get("甲", {}).get("hintUsed") == 2,
          str(items.get("甲", {}).get("hintUsed")))
    check("没用提示的学生是 0", items.get("乙", {}).get("hintUsed") == 0,
          str(items.get("乙", {}).get("hintUsed")))

    # ★ 7.0.1 现场缺陷：有在途下发时 /api/teacher/students 也 500
    #   （loc=('data','assignTs')，20 次）。这里带着下发再取一次列表并用
    #   响应模型校验 —— 这正是 7.0.0 会炸的那条路径。
    from core.schemas import TeacherStudentsOk

    db.assign_set([6101], klass="26")
    data2 = overview_part.students(klass="26")
    try:
        ok = TeacherStudentsOk.model_validate(data2)
        bad = ""
    except Exception as e:  # noqa: BLE001
        ok, bad = None, "%s: %s" % (type(e).__name__, e)
    check("有在途下发时学生列表能过响应模型", ok is not None, bad)

    # 详情抽屉：逐条记录带 hintUsed
    detail = overview_part.student_detail(name="甲", klass="26")
    recs = detail["data"]["records"]
    check("详情记录带 hintUsed", recs and all(r.get("hintUsed") for r in recs),
          str([(r["qid"], r.get("hintUsed")) for r in recs]))


# ------------------------------------------------- ⑤ /api/assign 浮点 ts
def test_assign_ts_float() -> None:
    from core import state as kstate
    from core.routers import assign as assign_router
    from core.routers import teacher as teacher_router
    from core.schemas import AssignStateOk
    from src.teacher.db import TeacherDB

    tmp = Path(tempfile.mkdtemp(prefix="xk-710a-"))
    db = TeacherDB(str(tmp / "teacher.db"))
    teacher_router._DB = db
    kstate.STATE.mode = "teacher"

    db.assign_set([6101, 6102], klass="26")
    raw = db.assign_get()
    check("下发 ts 是浮点秒", isinstance(raw.get("ts"), float),
          "%r (%s)" % (raw.get("ts"), type(raw.get("ts")).__name__))

    resp = assign_router.assign_get()
    try:
        ok = AssignStateOk.model_validate(resp)
        bad = ""
    except Exception as e:  # noqa: BLE001
        ok, bad = None, "%s: %s" % (type(e).__name__, e)
    check("响应能过 AssignStateOk（7.0.0 这里 500）", ok is not None, bad)
    if ok is not None:
        check("校验后 ts 保留亚秒精度",
              abs(float(ok.data.ts) - float(raw["ts"])) < 1e-6,
              "%r" % (ok.data.ts,))
        check("题号原样返回", ok.data.ids == [6101, 6102], str(ok.data.ids))


# --------------------------------------------- ⑥ 提示窗版式（7.0.2 现场缺陷）
def test_hint_window_layout() -> None:
    """7.0.1 学生装完报告「提示打开还是占位图」，根因是**图标漏写尺寸类**：

    ``HintRow`` 里 ``<ChevIcon className="shrink-0 text-ink-faint" />`` 把组件内
    默认的 ``h-3.5 w-3.5`` 整段覆盖掉了，svg 没有 width/height 属性就按 300×150
    撑满整行 —— 屏幕上就是一张巨大的灰箭头，目标文字被挤成竖排，看着像"没内容"。

    这条守卫盯两件事：组件里的 svg 必须有 width/height 兜底；调用点一旦传
    className 就必须自带 h-/w- 尺寸类。以后再抄一个漏尺寸的图标进来会红。
    """
    p = ROOT / "desktop" / "src" / "components" / "HintWindow.tsx"
    check("提示窗组件在", p.exists(), str(p))
    if not p.exists():
        return
    src = p.read_text(encoding="utf-8")

    # ① 每个 <svg ...> 都要有 width= 与 height= 兜底
    svgs = re.findall(r"<svg[\s\S]*?>", src)
    naked = [s.splitlines()[0] for s in svgs
             if "width=" not in s or "height=" not in s]
    check("图标 svg 都有 width/height 兜底", not naked,
          "%d 个 svg，缺兜底 %d" % (len(svgs), len(naked)))

    # ② 图标调用点传了 className 就必须带 h-/w-
    bad = []
    for name in ("ChevIcon", "BulbIcon"):
        for cls in re.findall(r"<%s[^>]*className=\"([^\"]*)\"" % name, src):
            if not (re.search(r"\bh-\S", cls) and re.search(r"\bw-\S", cls)):
                bad.append("%s: %s" % (name, cls))
    check("图标调用点的 className 自带尺寸", not bad, str(bad))

    # ③ 空态两句必须是「两种意思」，不能都写成没内容
    check("提示窗有缺内容与缺路径两种空态",
          "在主窗口选一道题" in src and "本题没有可展开的路径提示" in src)


def main() -> int:
    print("7.0.1 操作提示 / 诊断包相关口径")
    qs = test_hints_file()
    if qs:
        test_bank_hints(qs)
    test_hint_no_egg()
    test_teacher_hint_visible()
    test_assign_ts_float()
    test_hint_window_layout()
    if FAILED:
        print("\nFAILED: %s" % ", ".join(FAILED))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
