# -*- coding: utf-8 -*-
"""8.1 重建场景：篡改 manifest 的 source_hash 后应触发重建。"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["XK_BANKS_ROOT"] = str(ROOT / "题库")
sys.path.insert(0, str(ROOT))

import core.content_service as cs  # noqa: E402
from src import contentpack  # noqa: E402

tmp = tempfile.mkdtemp(prefix="xk-content-rb-")
cs.STATE.root = Path(tmp)
cs.reload()
cs.ensure_built()
for _ in range(240):
    if not cs.STATE.build.get("active"):
        break
    time.sleep(0.5)
assert cs.STATE.version, "首次构建失败: %s" % cs.STATE.error
print("first build ok:", cs.STATE.version)

# 篡改 manifest 的 source_hash（模拟规则/题库变更导致内容过期）
mf_path = cs.STATE.root / cs.STATE.version / "manifest.json"
mf = contentpack.load_json(mf_path)
mf["source_hash"] = "tampered-deadbeef-0"
contentpack.write_json(mf_path, mf)
cs.reload()
print("after tamper, match:", cs._manifest_matches(cs.STATE.manifest))
assert not cs._manifest_matches(cs.STATE.manifest), "篡改后应判定为不匹配"

# 再次 ensure_built -> 应重建（force 覆盖同名版本）
cs.ensure_built()
for _ in range(240):
    if not cs.STATE.build.get("active"):
        break
    time.sleep(0.5)
print("rebuild stage:", cs.STATE.build["stage"], "error:", cs.STATE.error)
st = cs.status()
print("after rebuild version:", st["version"], "match:", cs._manifest_matches(cs.STATE.manifest))
assert st["version"] and cs._manifest_matches(cs.STATE.manifest), "重建后应恢复匹配"
print("REBUILD OK")
