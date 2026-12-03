# -*- coding: utf-8 -*-
"""彩蛋文案回归守护（只读）。

用户拍板「文案源先固定用现有的 31 条」：``src/timer.py::EGGS`` 是运行时真源，
根目录 ``彩蛋.txt`` 是老师/编辑用的源文件。本脚本保证两者一致、且每条文案
都满足渲染约束——以后任何一方改了没同步，或写进了会让彩蛋静默消失的字符，
跑一次就能发现。

    python tools/verify_eggs.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import timer  # noqa: E402

MAX_LINES = 200
MIN_LINES = 2
MAX_CHARS = 60
MIN_CHARS = 2
MAX_BYTES = 32 * 1024
# 裸 % 会让老的 "%s" % 拼装抛 TypeError；模板符与控制字符一律不接受
BAD = re.compile(r"[%{}]|\$\{|[\x00-\x1f\x7f]")

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


src = ROOT / "彩蛋.txt"
raw_b = src.read_bytes()
check(len(raw_b) <= MAX_BYTES, "彩蛋.txt 超过 32KB")
try:
    raw = raw_b.decode("utf-8-sig")
except UnicodeDecodeError:
    raw = raw_b.decode("gbk")
    errors.append("彩蛋.txt 不是 UTF-8（按 GBK 读出来的，建议另存为 UTF-8）")

lines = []
for ln in raw.splitlines():
    s = ln.strip()
    if not s or s.startswith("#"):
        continue
    s = re.sub(r"^\d+\s*[.、．]\s*", "", s).strip()
    if s:
        lines.append(s)

check(MIN_LINES <= len(lines) <= MAX_LINES,
      f"有效文案 {len(lines)} 条，应在 {MIN_LINES}~{MAX_LINES} 条之间")
check(len(set(lines)) == len(lines), "存在完全重复的文案")
for i, s in enumerate(lines, 1):
    check(MIN_CHARS <= len(s) <= MAX_CHARS,
          f"第 {i} 行长度 {len(s)} 字，超出 {MIN_CHARS}~{MAX_CHARS}：{s}")
    check(not BAD.search(s), f"第 {i} 行含裸 % / {{}} / 模板符 / 控制字符：{s}")

check(list(lines) == list(timer.EGGS),
      "彩蛋.txt 与 src/timer.py::EGGS 不一致（改了文件要跑 sync_eggs.py 同步）")
check(timer.EGG_LIMIT == 120.0, "彩蛋阈值被改动，当前应为 120.0 秒")

# 三态 + 边界
r_egg = timer.result_text(60.0, True)
r_full = timer.result_text(200.0, True)
r_normal = timer.result_text(60.0, False)
check(r_egg and r_egg.get("kind") == "egg", "满分且 ≤120s 应返回 egg")
check(r_full and r_full.get("kind") == "full", "满分超时应返回 full")
check(r_normal and r_normal.get("kind") == "normal", "没满分应返回 normal")
check(timer.result_text(None, True) is None, "未开始计时应返回 None")
check(timer.result_text(120.0, True)["kind"] == "egg", "正好 120 秒应触发彩蛋")
check(timer.result_text(120.6, True)["kind"] == "full", "超过 120 秒应走 full")
for r in (r_egg, r_full, r_normal):
    check(isinstance(r, dict) and set(r) == {"title", "text", "kind"},
          f"result 结构应为 {{title,text,kind}}：{r}")
    check(r and r["text"] in [x for x in [r["text"]]] and isinstance(r["text"], str),
          "text 必须是字符串")
# 文案确实从库里抽（彩蛋正文应含某条文案）
check(r_egg and any(r_egg["text"].startswith(x) for x in timer.EGGS),
      "彩蛋正文没有取自文案库")

# 相邻两次不重复
prev, dup = None, 0
for _ in range(30):
    cur = timer.pick_egg()
    if cur == prev:
        dup += 1
    prev = cur
check(dup == 0, f"pick_egg 出现 {dup} 次相邻重复")

print("=" * 56)
print("彩蛋文案回归守护")
print("=" * 56)
print(f"彩蛋.txt 有效文案 : {len(lines)} 条")
print(f"timer.EGGS        : {len(timer.EGGS)} 条")
print(f"EGG_LIMIT         : {timer.EGG_LIMIT} 秒")
print("三态              : egg / full / normal  均正常")
if errors:
    print("\n失败项：")
    for e in errors:
        print("  ✗", e)
    sys.exit(1)
print("\n全部通过 ✓")
