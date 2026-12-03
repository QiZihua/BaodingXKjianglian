# -*- coding: utf-8 -*-
"""8.1 自动构建链路测试（开发态，用项目 .venv 跑）。"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["XK_BANKS_ROOT"] = str(ROOT / "题库")
sys.path.insert(0, str(ROOT))

import core.content_service as cs  # noqa: E402

tmp = tempfile.mkdtemp(prefix="xk-content-test-")
cs.STATE.root = Path(tmp)
print("content root:", cs.STATE.root)
print("initial versions:", cs.versions())

st = cs.reload()
print("after reload -> version:", repr(st["version"]), "build:", st["build"])

# 首次：无版本 -> 应触发后台构建
cs.ensure_built()
for _ in range(240):
    if not cs.STATE.build.get("active"):
        break
    time.sleep(0.5)
print("build stage:", cs.STATE.build["stage"], "version:", cs.STATE.build["version"])
print("error:", cs.STATE.error)
st = cs.status()
print("final version:", st["version"], "questions:", st["question_count"])
print("manifest match:", cs._manifest_matches(cs.STATE.manifest))
print("enabled types:", st["enabled_types"])
assert st["version"], "自动构建后应有激活版本"
assert st["question_count"] == 355, "应有 355 题"
assert cs._manifest_matches(cs.STATE.manifest), "manifest 应匹配本机题库+规则"

# 第二次：已匹配 -> 应跳过（不重建）
print("--- second ensure_built (should skip) ---")
cs.ensure_built()
print("after second, build.active:", cs.STATE.build.get("active"))
assert not cs.STATE.build.get("active"), "已匹配时应跳过构建"
print("ALL OK")
