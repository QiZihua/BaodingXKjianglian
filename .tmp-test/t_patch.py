# -*- coding: utf-8 -*-
"""隔离环境端到端验证：预览 → 待生效 → 下课后切换 → 历史。"""
import json, os, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="xk_patchtest_"))
os.environ["LOCALAPPDATA"] = str(TMP)
sys.path.insert(0, str(ROOT))

from src import contentpack
from core import content_service as cs
import core.content_patch as cpatch

SRC = sorted((ROOT / "data/content").glob("7e6fbbe5*"))[0]
VER = "7e6fbbe5503e29e8-1982464-pef8af5ff"

cs.STATE.root = TMP / "content"
shutil.copytree(SRC, cs.STATE.root / VER)
cs._flag("content_version", VER)
cs.reload()
print("seed:", cs.STATE.version, len(cs.STATE.index), "题")

# ---- 造一个新版本目录
new = TMP / "new"
shutil.copytree(cs.STATE.root / VER, new)
pub = json.loads((new / "question_public.json").read_text(encoding="utf-8"))
pri = json.loads((new / "question_private.json").read_text(encoding="utf-8"))
idx = json.loads((new / "question_index.json").read_text(encoding="utf-8"))
NEWV = "test-new-0001"

# 1) 修改一题：题干 + 一个评分点 2.0 → 3.0
for q in pub:
    if int(q["qid"]) == 301001:
        q["stem"] = q["stem"] + "（2026 修订：请同时设置页脚）"
        q["bank_version"] = NEWV
for qid, item in pri.items():
    if int(qid) == 301001:
        item["bank_version"] = NEWV
        item["question"]["steps"][0]["score"] = 3.0
        item["question"]["steps"][0]["sub_text"] = "将标题「成功者」转换成竖排文本框（含页脚）"
# 2) 删除一道题（101001）
pub = [q for q in pub if int(q["qid"]) != 101001]
pri.pop("101001", None)
idx = [q for q in idx if int(q["qid"]) != 101001]
# 3) 新增一道题（复制 301002 → 999001）
src_q = next(q for q in pub if int(q["qid"]) == 301002)
src_i = next(q for q in idx if int(q["qid"]) == 301002)
src_p = pri["301002"]
nq = dict(src_q); nq.update({"qid": 999001, "no": "999001", "code": "999001",
                             "title": "新增题：页脚与页码", "bank_version": NEWV})
ni = dict(src_i); ni.update({"qid": 999001, "no": "999001", "code": "999001",
                             "title": "新增题：页脚与页码", "bank_version": NEWV})
np_ = json.loads(json.dumps(src_p)); np_["bank_version"] = NEWV
np_["question"]["id"] = 999001; np_["question"]["no"] = "999001"; np_["question"]["code"] = "999001"
pub.append(nq); idx.append(ni); pri["999001"] = np_
# 所有条目统一 bank_version
for q in pub: q["bank_version"] = NEWV
for q in idx: q["bank_version"] = NEWV
for v in pri.values(): v["bank_version"] = NEWV

for name, obj in (("question_public.json", pub), ("question_private.json", pri), ("question_index.json", idx)):
    contentpack.write_json(new / name, obj)

counts = {}
for q in pub:
    counts[str(q.get("type"))] = counts.get(str(q.get("type")), 0) + 1
meta = {
    "bank_version": NEWV,
    "source_hash": "test-source-0001",
    "rule_patch_version": "testrule0001",
    "grader_engine_version": "5.2.1-test",
    "created_at": "2026-12-04T10:00:00",
    "counts": counts,
    "enabled_remote_types": ["word","excel","ppt","win","net","single","judge"],
}
contentpack.write_json(new / "manifest.json", contentpack.manifest_for_dir(new, meta))

# ---- 生成补丁
patch_path = TMP / "patch-test.xkpack"
sys.argv = ["make_patch", "--base", str(cs.STATE.root / VER), "--new", str(new), "--out", str(patch_path)]
import runpy
try:
    runpy.run_path(str(ROOT / "tools/make_patch.py"), run_name="__main__")
except SystemExit:
    pass

# ---- 预览
pv = cs.preview_patch(str(patch_path))
c = pv["counts"]
print("\n预览汇总:", json.dumps(c, ensure_ascii=False))
assert c["added"] == 1 and c["removed"] == 1, c
assert c["questions_after"] - c["questions_before"] == 0, c
for it in pv["items"]:
    if it["change"] == "mod":
        print("  修改题", it["qid"], [f["name"] for f in it["fields"]],
              [(s["op"], s["text"][:18], s["from"], s["to"]) for s in it["scores"]])

# ---- 有课在上 → 待生效
db = cs._db(); db.session_start("3", "第1节", "")
st = cs.import_patch(str(patch_path), now=False)
print("\n导入后：当前=%s 待生效=%s applied_now=%s" % (st["version"], st["pending_version"], st.get("applied_now")))
assert st["pending_version"] == NEWV and st["version"] == VER

# ---- 下课 → 自动切换
r = cs.apply_pending()
print("apply_pending:", r["applied"], r["version"])
assert r["applied"] and cs.STATE.version == NEWV
assert len(cs.STATE.index) == 355
assert cs.status()["pending_version"] == ""

h = cs.history()
print("历史:", [(i["version"][:14], i["questions"], i["source"], i["current"]) for i in h["items"][:3]])

# ---- 补丁是否留档
saved = list(cs.patches_dir().glob("*.xkpack"))
print("补丁留档:", [p.name for p in saved])
assert saved, "补丁没有留档"
print("\nALL PASS")
shutil.rmtree(TMP, ignore_errors=True)
