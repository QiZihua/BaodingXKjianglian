# -*- coding: utf-8 -*-
"""隔离环境 HTTP 全链路：内容构建 → 补丁预览 → 待生效 → 下课切换。"""
import atexit, json, os, shutil, subprocess, sys, tempfile, time
import urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="xk_api_"))
PORT = 8796
env = dict(os.environ); env["LOCALAPPDATA"] = str(TMP); env["PYTHONIOENCODING"] = "utf-8"

py = str(ROOT / ".venv/Scripts/python.exe")
proc = subprocess.Popen(
    [py, "-m", "core.main", "--dev", "--port", str(PORT), "--mode", "teacher",
     "--bank-root", str(ROOT / "题库")],
    cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    text=True, encoding="utf-8", errors="replace", bufsize=1)

def cleanup():
    try: proc.terminate(); proc.wait(timeout=10)
    except Exception:
        try: proc.kill()
        except Exception: pass
    shutil.rmtree(TMP, ignore_errors=True)
atexit.register(cleanup)

# 等 XKREADY
tok = ""
t0 = time.time()
while time.time() - t0 < 120:
    line = proc.stdout.readline()
    if not line:
        time.sleep(0.05); continue
    if line.startswith("XKREADY "):
        tok = json.loads(line[len("XKREADY "):]).get("token") or ""
        break
else:
    raise SystemExit("内核未就绪")
print("内核就绪，token 长度", len(tok))

base = "http://127.0.0.1:%d" % PORT
def call(method, path, body=None, timeout=180):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", "X-XK-Token": tok})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())

# 等内容包构建完
ver, cnt = "", 0
for _ in range(180):
    c, j = call("GET", "/api/teacher/content/status")
    if c == 200 and j.get("version") and j.get("question_count") and not (j.get("build") or {}).get("active"):
        ver, cnt = j["version"], j["question_count"]; break
    time.sleep(1)
print("内容就绪:", ver, cnt, "题")
assert ver and cnt

src_dir = TMP / "XKTeacher" / "content" / ver
for _ in range(60):
    if (src_dir / "manifest.json").is_file(): break
    time.sleep(0.5)
assert (src_dir / "manifest.json").is_file(), src_dir

from src import contentpack
new = TMP / "new"; shutil.copytree(src_dir, new)
pub = json.loads((new / "question_public.json").read_text(encoding="utf-8"))
pri = json.loads((new / "question_private.json").read_text(encoding="utf-8"))
idx = json.loads((new / "question_index.json").read_text(encoding="utf-8"))
NEWV = "api-test-0002"
tgt = next(q for q in pub if q.get("type") == "word")
tgt["stem"] += "（测）"
qid = int(tgt["qid"])
for k, v in pri.items():
    if int(k) == qid:
        st0 = v["question"]["steps"][0]
        st0["score"] = float(st0.get("score") or 1) + 1
for q in pub: q["bank_version"] = NEWV
for q in idx: q["bank_version"] = NEWV
for v in pri.values(): v["bank_version"] = NEWV
for name, obj in (("question_public.json", pub), ("question_private.json", pri), ("question_index.json", idx)):
    contentpack.write_json(new / name, obj)
counts = {}
for q in pub: counts[str(q.get("type"))] = counts.get(str(q.get("type")), 0) + 1
meta = {"bank_version": NEWV, "source_hash": "api-test-src", "rule_patch_version": "apitest02",
        "grader_engine_version": "5.2.1-test", "created_at": "2026-12-04T11:00:00",
        "counts": counts, "enabled_remote_types": ["word","excel","ppt","win","net","single","judge"]}
contentpack.write_json(new / "manifest.json", contentpack.manifest_for_dir(new, meta))

patch = TMP / "patch-api.xkpack"
subprocess.run([py, str(ROOT / "tools/make_patch.py"), "--base", str(src_dir),
                "--new", str(new), "--out", str(patch)], check=True)

c, pv = call("POST", "/api/teacher/content/patch/preview", {"path": str(patch)})
print("预览 HTTP=%s counts=%s" % (c, json.dumps(pv.get("counts"), ensure_ascii=False)))
assert c == 200 and pv["counts"]["modified"] == 1
row = pv["items"][0]
print("  明细:", row["code"], row["change"], [f["name"] for f in row["fields"]],
      [(s["op"], s["from"], s["to"]) for s in row["scores"]])

c, j = call("POST", "/api/teacher/session", {"action": "start", "klass": "3"})
print("上课:", c, (j.get("data") or {}).get("message", "")[:24])

c, st2 = call("POST", "/api/teacher/content/patch/import", {"path": str(patch), "now": False})
print("导入 HTTP=%s 当前=%s 待生效=%s" % (c, st2.get("version", "")[:18], st2.get("pending_version")))
assert c == 200 and st2.get("pending_version") == NEWV

c, h = call("GET", "/api/teacher/content/history")
print("历史:", [(i["version"][:14], i["questions"], i["source"], i["current"], i["pending"]) for i in h["items"]])

c, j = call("POST", "/api/teacher/session", {"action": "end"})
d = j.get("data") or {}
print("下课 HTTP=%s switched=%s" % (c, d.get("content_switched")))
assert c == 200 and d.get("content_switched") == NEWV, j

c, st3 = call("GET", "/api/teacher/content/status")
print("切换后 version=%s 待生效=%r" % (st3.get("version"), st3.get("pending_version")))
assert st3.get("version") == NEWV and not st3.get("pending_version")
print("\nHTTP 全链路 PASS")
