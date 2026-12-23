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
# 7.1.1：删掉 5 条重复的「插入文本框（空文字）」提示点（见 rule_patch 的
# _patch_dup_textbox），基线从 307 降到 302。
MIN_QUESTIONS = 73
MIN_POINTS = 302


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

    # ③ 空态三句必须是「三种意思」：没选题 / 选了题但还不能看 / 本题确实没有
    check("提示窗有缺内容与缺路径两种空态",
          "还没选题目" in src and "本题没有可展开的路径" in src)
    check("提示窗空态支持第三种缘由（q.note）", "q.note" in src)


# ------------------------------------------------- ⑦ 提示文案（7.0.3 术语校订）
def test_hint_wording_2010(qs: dict) -> None:
    """用户逐题挑出来的错：提示里出现 Office 2010 里根本不存在的按钮路径。

    钉三类硬伤：
      ① PPT 把「插入图片」和「横排文本框」写成同一条（插入 → 图片 / 横排文本框）；
      ② 「幻灯片 → 切换效果」「幻灯片 → 版式」当成选项卡名（2010 里是「切换」「开始」）；
      ③ 动画方向写成「设置方向」（真实按钮是「效果选项」）。
    另钉两个数据错行：0616001#2 新建文件夹给了删除的路径。
    """
    if not qs:
        return
    bad_merge, bad_tab, bad_dir, bad_row, bad_btn = [], [], [], [], []
    for code, block in qs.items():
        for i, pt in enumerate((block or {}).get("points") or [], 1):
            h = str(pt.get("path_hint") or "")
            tag = "%s#%d" % (code, i)
            if "图片 / 横排文本框" in h:
                bad_merge.append(tag)
            # ★ 7.1.0：「开始 → 幻灯片 → 版式」是**正确**路径（版式就在开始选项卡的
            #   幻灯片组里）。守卫要抓的是把「幻灯片」当**选项卡**的写法，所以只在
            #   "幻灯片"位于路径开头时才判错，别把正常的两跳路径一起误杀。
            if re.search(r"(^|[；;。])\s*幻灯片 → (切换效果|版式)", h):
                bad_tab.append(tag)
            if "设置方向" in h:
                bad_dir.append(tag)
            # 7.0.3 人工校验结论：按钮名后不再跟快捷键字母（加粗（B）/倾斜（I）…）
            if re.search(r"（[BIUA]）", h):
                bad_btn.append(tag)
            t = str(pt.get("target") or "")
            if ("文件夹" in t and ("新建" in t or "创建" in t)) or ("文件夹" in t and "移动" in t):
                if "Delete" in h and "移动" not in t and "删除" not in t:
                    bad_row.append(tag)
    check("没有「图片 / 横排文本框」混写", not bad_merge, str(bad_merge[:5]))
    check("没有把「切换」「版式」当幻灯片选项卡", not bad_tab, str(bad_tab[:5]))
    check("动画方向走「效果选项」", not bad_dir, str(bad_dir[:5]))
    check("新建文件夹没有错配删除路径", not bad_row, str(bad_row[:5]))
    check("按钮名不带快捷键字母（B/I/U/A）", not bad_btn, str(bad_btn[:5]))

    # 校订脚本要能复算：重跑一遍不产生新变化，说明文件与脚本一致
    fixer = ROOT / "tools" / "fix_hints_2010.py"
    check("术语校订脚本在（可复算）", fixer.exists(), str(fixer))
    review = ROOT / "tools" / "hints_review.json"
    check("人工校验结论留档在", review.exists(), str(review))
    if review.exists():
        keys = (json.loads(review.read_text(encoding="utf-8")).get("by_point") or {})
        check("校验结论覆盖到点（>=140 条）", len(keys) >= 140, str(len(keys)))


# ------------------------ ⑨ 题面 ↔ 评分点 ↔ 提示 三重一致（7.0.6 现场反馈）
CACHE = BANK_DIR / "question.cache.json"
FN_CALL = re.compile(r"=\s*([A-Za-z]{2,})\s*\(")


def _valid_rules() -> dict:
    """题库 rule 行里真正参与评分的点（rule_pnt>0 且考点名非空），按题号归组。

    ★ 7.1.0：改走**运行态**（与 `tools/bind_hints_rid.py`、判分同一口径）。
      读磁盘 cache 是补丁前的 495 行，而判分跑的是补丁后的规则：
      050211042/050211047 被 `rule_patch` 删掉一条过时公式断言、0502011 补了
      一条「合并居中」。拿 raw 来比，这三题必然报"点数不符"——是**口径错**，
      不是提示错。
    """
    try:
        import sys as _sys
        _sys.path.insert(0, str(ROOT))
        from src import bank as _bk
        ok, _msg = _bk.load_bank(BANK_DIR)
        if not ok:
            return {}
        out: dict[str, list[dict]] = {}
        for q in _bk.all_questions():
            rows: list[dict] = []
            for st in q.get("steps") or []:
                rows.extend(st.get("asserts") or [])
            rows = [r for r in rows
                    if float(r.get("rule_pnt") or 0) > 0 and (r.get("rule_cmnt") or "").strip()]
            if rows:
                out[str(q["code"])] = rows
        return out
    except Exception:
        pass
    if not CACHE.exists():
        return {}
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    out: dict[str, list[dict]] = {}
    for r in cache["tables"]["rule"]:
        if float(r.get("rule_pnt") or 0) <= 0:
            continue
        if not (r.get("rule_cmnt") or "").strip():
            continue
        out.setdefault(str(r["qst_no"]), []).append(r)
    return out


def test_hint_matches_rule(qs: dict) -> None:
    """7.0.6 课堂反馈：「题目要求用 SUM 函数，提示给的是公式计算」。

    根因不是术语表写错，是**提示的粒度和判分参数脱钩**：考点名统一叫
    「单元格计算公式计算」，算式（=C2*D2）和函数（=SUM(C2:E2)）共用一条
    「输入 = 开头的公式」，于是函数题被提示成了算式题。

    这一组把四件事钉死：
      ① 每题的提示点数 = 真实评分点数（历史上 0502011 被手工压成 2 点）；
      ② 每点的（考点名, 分值）多重集 = 评分规则的（考点名, 分值）多重集；
      ③ 判分参数里是函数（=SUM(...)）→ 提示必须点名该函数并给「fx / 插入函数」；
      ④ 提示点顺序必须跟着题面子句走（第 N 点不能飘到第 N+1 句上）。
    """
    rules = _valid_rules()
    if not qs or not rules:
        print("  SKIP 题库 rule 表不可读，跳过题面一致性校验")
        return

    # 「重复点」（同一操作在另一行/另一处再校验一遍）不要求重述函数路径，
    # 提示的用意是「这一步已经做过，别重复操作」。名单在人工校验结论里留档。
    dup: set[str] = set()
    review = ROOT / "tools" / "hints_review.json"
    if review.exists():
        try:
            dup = set(json.loads(review.read_text(encoding="utf-8")).get("_kept_duplicates") or {})
        except Exception:
            dup = set()

    count_bad, set_bad, fn_bad, rev_bad, order_bad = [], [], [], [], []
    for code, block in qs.items():
        pts = (block or {}).get("points") or []
        pool = rules.get(code) or []
        if not pool:
            continue
        tag = code
        if len(pts) != len(pool):
            count_bad.append("%s 提示 %d 点 / 评分 %d 点" % (tag, len(pts), len(pool)))
            continue
        want = sorted((r["rule_cmnt"].strip(), round(float(r["rule_pnt"]), 1)) for r in pool)
        got = sorted((str(p["target"]).strip(), round(float(p["pnt"]), 1)) for p in pts)
        if want != got:
            set_bad.append(tag)
        # 按考点名找判分参数（rule 行物理顺序不可靠，不能按下标取）
        subs = []
        for i, p in enumerate(pts, 1):
            hit = [r for r in pool if r["rule_cmnt"].strip() == str(p["target"]).strip()]
            if not hit:
                continue
            r = hit[0]
            para = str(r.get("rule_para") or "")
            hint = str(p.get("path_hint") or "")
            if r.get("_sub"):
                subs.append((r["_sub"], i))
            if "%s#%d" % (code, i) in dup:
                continue                          # 重复点不要求重述函数路径
            m = FN_CALL.search(para)
            if m:
                fn = m.group(1).upper()
                if fn not in hint.upper() or ("fx" not in hint and "插入函数" not in hint):
                    fn_bad.append("%s#%d 参数 %s 是 %s，提示没说函数" % (code, i, para, fn))
                if "输入 = 开头的公式" in hint:
                    rev_bad.append("%s#%d 函数点仍在用「输入 = 开头的公式」" % (code, i))
            elif re.search(r"\b(SUM|AVERAGE|MAX|MIN|COUNT)\b", hint.upper()):
                rev_bad.append("%s#%d 算式点出现了函数名" % (code, i))
        seq = [s for s, _ in subs]
        if seq != sorted(seq):
            order_bad.append("%s 提示点顺序 %s 不跟题面子句" % (code, seq))

    check("每题提示点数 = 真实评分点数", not count_bad, str(count_bad[:4]))
    check("每点（考点名, 分值）= 评分规则", not set_bad, str(set_bad[:4]))
    check("函数点必须点名函数并给「fx / 插入函数」", not fn_bad, str(fn_bad[:4]))
    check("函数点不用「输入 = 开头的公式」、算式点不出现函数名", not rev_bad, str(rev_bad[:4]))
    check("提示点顺序跟着题面子句", not order_bad, str(order_bad[:4]))


# ------------------------------------------ ⑧ 重置本题要清 usedHint（7.0.3）
def test_reset_clears_used_hint() -> None:
    """7.0.2 现场缺陷：点「重置本题」后按钮停在「已查看提示」，判分后也点不动。

    根因：doReset 只清 report/step/记录，壳里的 hint_used 还在，而主窗口
    有个 1.5 秒轮询会把壳集合并回本地 —— 只清本地 Set 会被并回来。
    所以两侧都要有：壳命令 hint_unmark_used + doReset 里调用它。
    """
    rust = ROOT / "desktop" / "src-tauri" / "src" / "lib.rs"
    ts = ROOT / "desktop" / "src" / "lib" / "tauri.ts"
    screen = ROOT / "desktop" / "src" / "screens" / "StudentMain.tsx"
    rsrc = rust.read_text(encoding="utf-8") if rust.exists() else ""
    check("壳有 hint_unmark_used 命令",
          "fn hint_unmark_used" in rsrc and "hint_unmark_used," in rsrc)
    check("壳命令按题号过滤而不是全清",
          "retain(|id| *id != qid)" in rsrc)
    check("前端有 hintUnmarkUsed 包装",
          ts.exists() and "hint_unmark_used" in ts.read_text(encoding="utf-8"))
    ssrc = screen.read_text(encoding="utf-8") if screen.exists() else ""
    seg = ssrc.split("const doReset", 1)[-1][:1600]
    check("重置本题会清本地 usedHint", "setUsedHintIds" in seg and "next.delete(qid)" in seg)
    check("重置本题会清壳 usedHint", "hintUnmarkUsed(qid)" in seg)


def test_hint_float_entry() -> None:
    """7.0.6 现场缺陷：题面浮窗上的「提示」按钮拉起的是**空卡**。

    链路本该是：主窗口 hint_set 预置本题提示卡 → 浮窗 hint_show() 无参拉起 →
    壳用缓存的那份注入。实际断了两处，且两处都不报错：

      ① 壳 `hint_show` 直接用"传进来的 payload"生成注入脚本，无参时写成
         ``__XK_HINT_Q__ = null`` —— 注释写着"回落到已预置的卡"，实现是清空。
      ② 前端 `useQuestionHint` 只在 ``hintOn`` 为真时才 hint_set，而 hintOn
         只有从主界面开过提示才是 true，等于**从来没预置过**。

    守卫钉三件：壳的两个入口都必须经 `take_hint_payload` 回落；前端 hintSet
    不得再被 hintOn 卡住；窄窗下标题与路径 chip 不许顶出容器。
    """
    rust = ROOT / "desktop" / "src-tauri" / "src" / "lib.rs"
    ts = ROOT / "desktop" / "src" / "features" / "student" / "useQuestionHint.ts"
    rsrc = rust.read_text(encoding="utf-8") if rust.exists() else ""
    tsrc = ts.read_text(encoding="utf-8") if ts.exists() else ""

    check("壳有 take_hint_payload（无参回落到缓存）",
          "fn take_hint_payload" in rsrc and "st.hint.lock().unwrap().clone()" in rsrc)
    for cmd in ("hint_show", "hint_toggle"):
        seg = rsrc.split("async fn %s(" % cmd, 1)[-1][:400]
        check("壳 %s 走 take_hint_payload" % cmd, "take_hint_payload(&app, payload)" in seg)
        check("壳 %s 不再直接用入参生成脚本" % cmd, "hint_script(&app, payload.as_ref())" not in seg)

    # 前端：hintSet 必须无条件同步（不能出现 `if (!hintOn) return` 的旧形状）。
    # 只检查 hintSet 调用点前面那一段 —— 可见性轮询那个 effect 里本来就有
    # `!hintOn` 守卫，那是另一件事（窗关了才停轮询），不能一起判。
    seg = tsrc.split("hintSet(hintPayload)", 1)[0][-400:] if "hintSet(hintPayload)" in tsrc else "MISSING"
    check("前端始终把提示卡同步给壳",
          "hintSet(hintPayload)" in tsrc and "if (!hintOn) return" not in seg)

    # 窄窗加固：标题题名可收缩、路径 chip 可断行（长英文不顶破 480 宽）
    hw = (ROOT / "desktop" / "src" / "components" / "HintWindow.tsx").read_text(encoding="utf-8")
    check("标题题名带 min-w-0（truncate 才生效）",
          'min-w-0 flex-1 truncate text-[11px]' in hw)
    check("路径 chip 允许断行（break-all）", "break-all" in hw)
    check("内容区带回顶引用（全部展开后归位）", "bodyRef.current.scrollTop = 0" in hw)


# --------------------------- ⑩ 题面句字段 + 7.0.7 视觉改稿（方案 A 路径轨道）
def test_hint_sub_and_layout(qs: dict) -> None:
    """7.0.7：提示窗改版靠的是"这条说的是题面哪件事"和三类 step。

    课堂原话是「三条都叫单元格填充色，分不清做的是哪一列」——0502004 三个评分点的
    考点名、菜单路径**完全一样**，光标号根本认不出。所以在提示卡里补 ``sub``
    （该点所属的题面原句，来自 rule 行 ``_sub_text``），前端据此显示「第 2/3 条」
    与展开态下的「题面」行。

    钉四件事：
      ① hints.json 绝大多数点带 sub（题库允许个别题没有编号子句，留 5% 余量）；
      ② sub 里不带题面编号前缀（"1 " "2." 这类，显示时会像列表序号）；
      ③ 前端有同名计数与题面行（"第 {…}/{…} 条"、"题面"）；
      ④ 三类 step 与概况条在组件里（solid 末步 / dashed 自主动作 / 概览条）。
    """
    if qs:
        total = miss = 0
        lead = []
        for code, block in qs.items():
            for i, pt in enumerate((block or {}).get("points") or [], 1):
                total += 1
                sub = str(pt.get("sub") or "").strip()
                if not sub:
                    miss += 1
                    continue
                if re.match(r"^\d+\s*[\.、．]", sub):
                    lead.append("%s#%d" % (code, i))
        check("提示点带题面句（缺省 <= 5%）",
              total > 0 and miss <= max(2, int(total * 0.05)),
              "共 %d 点，缺 %d" % (total, miss))
        check("题面句不带编号前缀", not lead, str(lead[:5]))

    hw = (ROOT / "desktop" / "src" / "components" / "HintWindow.tsx").read_text(encoding="utf-8")
    check("同名考点显示「第 k/m 条」", "第 {dupIndex + 1}/{dupTotal} 条" in hw)
    check("展开态显示题面原句", "题面" in hw and "hint.sub" in hw)
    check("末步实心、自主动作虚线", 'kind === "solid"' in hw and 'kind === "action"' in hw)
    check("有落点预览（跳过自主动作取菜单两跳）",
          "function previewOf" in hw and "ACT_RE.test(n)" in hw)
    check("重复点灰化不可展开", "同一操作" in hw and "不用再做" in hw)
    check("概况条含评分点总数与展开进度",
          "个评分点 · 共" in hw and "已展开 {openCount}" in hw)
    check("旧版顶部说明条已收进概况条（不再有那句引导语）",
          "先自己想一步，卡住了再展开对应路径" not in hw)


def main() -> int:
    print("7.0.1 操作提示 / 诊断包相关口径")
    qs = test_hints_file()
    if qs:
        test_bank_hints(qs)
    test_hint_no_egg()
    test_teacher_hint_visible()
    test_assign_ts_float()
    test_hint_window_layout()
    test_hint_wording_2010(qs)
    test_hint_matches_rule(qs)
    test_hint_sub_and_layout(qs)
    test_reset_clears_used_hint()
    test_hint_float_entry()
    if FAILED:
        print("\nFAILED: %s" % ", ".join(FAILED))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
