# -*- coding: utf-8 -*-
"""操作用时计时契约回归（2026-11-13）。

锁住机房反馈的 bug：学生做完题 → 保存评分 → 再点「打开本题」→ 关掉文档
→ 再评分，以前会把计时起点重置成当前时间，教师端收到「2 秒满分」。

    python tools/verify_timer.py

白盒地改 Timer 内部起点来模拟时间流逝，不真的等待。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import timer  # noqa: E402

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


def advance(t, qid, seconds):
    """把某题的起点往前拨 seconds 秒，模拟「已经做了这么久」。"""
    t._t[qid] = time.time() - seconds


# ---------------------------------------------------------------- 基础契约
t = timer.Timer()
q = 301001

check(t.elapsed(q) is None, "没打开素材时 elapsed 应为 None")
t.start(q)
check(t.elapsed(q) is not None, "首次打开后应开始计时")
check(0 <= t.elapsed(q) < 1, "刚打开时用时应该接近 0")

# ---------------------------------------------------------------- 核心复现
# 学生做了 3 分钟后第一次判分
advance(t, q, 180)
first = t.elapsed(q)
check(179 <= first <= 181, "模拟 180 秒后用时应在 180 秒左右，实际 %r" % first)

# 判分后再点「打开本题」（只看一眼素材），然后关掉立刻再判分
t.start(q)
second = t.elapsed(q)
check(
    179 <= second <= 181,
    "★ 重复「打开本题」把计时清零了：第一次判分 %.1fs，第二次只剩 %.1fs，"
    "教师端会收到极短用时的假记录" % (first, second),
)
check(not (second < 5), "第二次判分出现了极短用时（<5 秒）")

# 判分后不清除起点：既有口径是「可以反复判分，用时继续累加」
advance(t, q, 185)
check(t.elapsed(q) >= 184, "判分后起点应保留，用时继续累加（3.x 口径）")

# ---------------------------------------------------------------- 重置语义
t.clear(q)                      # reset_question 调 clear(qid)
check(t.elapsed(q) is None, "重置本题后应无计时起点")
t.start(q)                      # 重新打开 → 从 0 开始
check(t.elapsed(q) is not None and t.elapsed(q) < 1,
      "重置后重新打开应从 0 重新计时")

# ---------------------------------------------------------------- 换人清场
t.start(301002)
advance(t, 301002, 600)
check(t.elapsed(301002) >= 599, "第二题应独立计时")
t.clear_all()                   # profile 换人时调用
check(t.elapsed(q) is None and t.elapsed(301002) is None,
      "换人 clear_all 后所有计时起点都应清空")

# ---------------------------------------------------------------- 实际单例
# 判分服务用的是进程级单例，不能只测 Timer 类
try:
    from core.services.exam import _timer as get_timer
    real = get_timer()
    check(isinstance(real, timer.Timer), "判分服务拿到的不是 Timer 实例")
    real.clear_all()
    real.start(777)
    advance(real, 777, 90)
    real.start(777)             # 重复打开
    check(89 <= real.elapsed(777) <= 91,
          "判分服务单例里的 start 仍会重置计时")
    real.clear_all()
except Exception as e:
    errors.append("无法校验判分服务单例：%r" % e)

# ---------------------------------------------------------------- 文案/阈值
check(timer.EGG_LIMIT == 120.0, "彩蛋阈值应为 120 秒")
check(timer.result_text(60.0, True)["kind"] == "egg", "满分 60 秒应给彩蛋")
check(timer.result_text(180.0, True)["kind"] == "full", "满分 180 秒不应给彩蛋")
check(timer.fmt(180).find("3 分") >= 0, "180 秒应格式化成 3 分")

print("=" * 60)
print("操作用时计时契约回归")
print("=" * 60)
print("首次判分       : %.1f 秒" % first)
print("重复打开后判分 : %.1f 秒（修复前会变成 <1 秒）" % second)
print("重置 / 换人    : 清起点，重新打开从 0 计")
if errors:
    print("\n失败项：")
    for e in errors:
        print("  ✗", e)
    sys.exit(1)
print("\n全部通过 ✓")
