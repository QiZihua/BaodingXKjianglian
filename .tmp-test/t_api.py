# -*- coding: utf-8 -*-
"""隔离环境跑 HTTP 全链路：内容服务 → 补丁预览 → 导入(待生效) → 下课切换。"""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="xk_api_"))
env = dict(os.environ)
env["LOCALAPPDATA"] = str(TMP)
env["PYTHONIOENCODING"] = "utf-8"

py = str(ROOT / ".venv/Scripts/python.exe")
proc = subprocess.Popen(
    [py, "-m", "core.main", "--dev", "--port", "8795", "--mode", "teacher",
     "--bank-root", str(ROOT / "题库")],
    cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    text=True, encoding="utf-8", errors="replace", bufsize=1,
)

def wait_ready(timeout=120):
    t0 = time.time()
    info = None
    while time.time() - t0 < timeout:
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.1); continue
        if line.startswith("XKREADY "):
            info = json.loads(line[len("XKREADY "):])
            break
    if not info:
        raise SystemExit("内核没起来")
    return info

try:
    _run_all()
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    shutil.rmtree(TMP, ignore_errors=True)


def _unused():
    pass
base = "http://127.0.0.1:%d" % ready["port"]
token = ready.get("token") or ""
print("内核就绪 port=%s" % ready["port"])

def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={
        "Content-Type": "application/json", "X-XK-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())

# 等内容包构建完（构建中 version 可能已写但目录还没落好，必须等 active=False）
for _ in range(180):
    c, j = call("GET", "/api/teacher/content/status")
    if c == 200 and j.get("version") and j.get("question_count") and not (j.get("build") or {}).get("active"):
        break
    time.sleep(1)
c, st = call("GET", "/api/teacher/content/status")
print("内容状态: HTTP=%s version=%s 题量=%s" % (c, st.get("version", "")[:22], st.get("question_count")))
assert c == 200 and st.get("version"), st

# —— 造补丁 ——
sys.path.insert(0, str(ROOT))
from src import contentpack
VER = st["version"]
src_dir = TMP / "XKTeacher" / "content" / VER
for _ in range(60):
    if src_dir.is_dir() and (src_dir / "manifest.json").is_file():
        break
    time.sleep(0.5)
else:
    raise SystemExit("内容目录没落盘：%s" % src_dir)
new = TMP / "new"
shutil.copytree(src_dir, new)
pub = json.loads((new / "question_public.json").read_text(encoding="utf-8"))
pri = json.loads((new / "question_private.json").read_text(encoding="utf-8"))
idx = json.loads((new / "question_index.json").read_text(encoding="utf-8"))
NEWV = "api-test-0001"
target = next(q for q in pub if q.get("type") == "word")
target["stem"] = target["stem"] + "（测）"
qid = int(target["qid"])
for k, v in pri.items():
    if int(k) == qid:
        v["question"]["steps"][0]["score"] = float(v["question"]["steps"][0].get("score") or 1) + 1
for q in pub: q["bank_version"] = NEWV
for q in idx: q["bank_version"] = NEWV
for v in pri.values(): v["bank_version"] = NEWV
for name, obj in (("question_public.json", pub), ("question_private.json", pri), ("question_index.json", idx)):
    contentpack.write_json(new / name, obj)
counts = {}
for q in pub: counts[str(q.get("type"))] = counts.get(str(q.get("type")), 0) + 1
meta = {"bank_version": NEWV, "source_hash": "api-test-src", "rule_patch_version": "apitest01",
        "grader_engine_version": "5.2.1-test", "created_at": "2026-12-04T11:00:00",
        "counts": counts, "enabled_remote_types": ["word","excel","ppt","win","net","single","judge"]}
contentpack.write_json(new / "manifest.json", contentpack.manifest_for_dir(new, meta))

patch = TMP / "patch-api-test.xkpack"
subprocess.run([py, str(ROOT / "tools/make_patch.py"), "--base", str(src_dir),
                "--new", str(new), "--out", str(patch)], check=True)

# —— 预览 ——
c, pv = call("POST", "/api/teacher/content/patch/preview", {"path": str(patch)})
print("预览: HTTP=%s counts=%s" % (c, json.dumps(pv.get("counts"), ensure_ascii=False)))
assert c == 200 and pv["counts"]["modified"] == 1, pv
row = pv["items"][0]
print("  明细:", row["code"], row["change"], [f["name"] for f in row["fields"]],
      [(s["op"], s["from"], s["to"]) for s in row["scores"]])

# —— 上课 → 导入变待生效 ——
c, j = call("POST", "/api/teacher/session", {"action": "start", "klass": "3"})
print("上课:", c, (j.get("data") or {}).get("message", "")[:30])
c, st2 = call("POST", "/api/teacher/content/patch/import", {"path": str(patch), "now": False})
print("导入: HTTP=%s 当前=%s 待生效=%s" % (c, st2.get("version", "")[:22], st2.get("pending_version")))
assert c == 200 and st2.get("pending_version") == NEWV

c, h = call("GET", "/api/teacher/content/history")
print("历史:", [(i["version"][:16], i["questions"], i["source"], i["current"], i["pending"]) for i in h["items"]])

# —— 下课 → 自动切换 ——
c, j = call("POST", "/api/teacher/session", {"action": "end"})
msg = (j.get("data") or {}).get("message", "")
sw = (j.get("data") or {}).get("content_switched")
print("下课: HTTP=%s switched=%s" % (c, sw))
assert c == 200 and sw == NEWV, (c, j)
c, st3 = call("GET", "/api/teacher/content/status")
print("切换后: version=%s 待生效=%r" % (st3.get("version"), st3.get("pending_version")))
assert st3.get("version") == NEWV and not st3.get("pending_version")

print("\nHTTP 全链路 PASS")
