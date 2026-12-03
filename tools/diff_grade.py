# -*- coding: utf-8 -*-
"""判分对拍：3.x 原始链路 vs 4.0 API 链路，逐字段比对（Phase 3 硬门禁）。

它防的不是"算法写错"，而是这三类更隐蔽的事故：
    1. API 层序列化时丢了字段（比如 steps 少了、checks 被过滤光）；
    2. 为了"适配接口"顺手改了调用参数（target/original/root 传错一个就全错）；
    3. 4.0 走了另一条数据路径（不同题库、不同工作目录、不同配置）。

做法：
    · 父进程按 3.x 的 panel._do_judge 原样调用一次 → 得到基线；
    · **父子共用同一个练习盘（Z:）**：4.0 的内核启动时会挂虚拟盘（与 3.x 同款），
      父进程也挂上，两边就判的是**同一份答卷**——这才是对拍该有的语义。
      （以前是"两边各改各的副本"，内核挂盘后就不成立了）；
    · 起一个内核子进程，走 POST /api/exam/grade → 得到 API 结果；
    · 逐项比较：总分、得分、每步 desc/score/got、每条 check 的 ok/label/expect/actual、
      "未实现算子"列表。
    · 全程使用临时 LOCALAPPDATA，**不污染真实成绩库**。

用法：
    python tools/diff_grade.py                 # 默认三科各一题
    python tools/diff_grade.py 301001 302001   # 指定题号
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="xk_diff_"))
os.environ["LOCALAPPDATA"] = str(TMP)          # ★ 必须在 import src 之前

DEFAULT_QIDS = [301001, 50111045, 407001, 607001, 801001]

# --mutate：判分前用 python 改一处文档内容，制造"部分得分"的答卷。
# 全 0 分的对拍只能证明"两边都没判出分"，非零分才真正验证判分口径一致。
MUTATE = False


def mutate(q):
    """按题目要求改一处，制造非零得分（只为对拍，不追求满分）。

    301001 第 2 条：正文第一段加粗、倾斜 —— 对应评分点 4 分。
    其它题型暂不改（Excel/PPT 的单元格与占位符改动风险高，另行处理）。
    """
    from src import deploy
    if q.get("type") != "word":
        return False
    tp = deploy.target_path(q)
    if not tp or not Path(tp).exists():
        return False
    try:
        from docx import Document
        doc = Document(str(tp))
        paras = [p for p in doc.paragraphs if p.text.strip()]
        if len(paras) < 2:
            return False
        for r in paras[1].runs:          # 第 0 段是标题，第 1 段是正文第一段
            r.bold = True
            r.italic = True
        doc.save(str(tp))
        return True
    except Exception as e:
        print("（改文档失败，跳过：%s）" % e)
        return False


# ---------------------------------------------------------------- 3.x 基线
def baseline(qid: int) -> dict:
    from src import bank, deploy
    from src.checker import grade_question

    q = bank.get_question(qid)
    if not q:
        raise SystemExit("题库里没有这道题：%s" % qid)
    deploy.ensure_deployed(q)
    if MUTATE:
        mutate(q)
    tp = deploy.target_path(q)
    op = deploy.original_path(q)
    root = str(deploy.judge_root(q)) if q.get("type") in ("win", "net") else None
    rep = grade_question(q, str(tp) if tp else None,
                         str(op) if op and op.exists() else None, root=root)

    steps = []
    for st in getattr(rep, "steps", []) or []:
        checks = []
        for c in getattr(st, "checks", []) or []:
            if getattr(c, "kind", "") == "sel":
                continue
            checks.append({
                "ok": bool(getattr(c, "ok", False)),
                "label": getattr(c, "label", "") or "",
                "op": getattr(c, "op", "") or "",
                "expect": getattr(c, "expect", "") or "",
                "actual": getattr(c, "actual", "") or "",
            })
        steps.append({
            "desc": getattr(st, "desc", "") or "",
            "score": round(float(getattr(st, "score", 0) or 0), 2),
            "got": round(float(getattr(st, "got", 0) or 0), 2),
            "checks": checks,
        })
    return {
        "total": round(float(rep.total or 0), 2),
        "got": round(float(rep.got or 0), 2),
        "error": getattr(rep, "error", "") or "",
        "steps": steps,
        "unimplemented": sorted(
            [[str(n), int(k)] for n, k in (getattr(rep, "unimplemented", []) or [])]),
    }


# ---------------------------------------------------------------- 4.0 API
def _post(url, payload, token=None):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-KX-Token", token)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _get(url, token=None):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-KX-Token", token)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def boot_core():
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(TMP)             # 子进程与父进程同一套数据目录
    proc = subprocess.Popen(
        [sys.executable, "-m", "core.main", "--port", "0", "--dev"],
        cwd=str(ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    t0 = time.time()
    while time.time() - t0 < 40:
        line = proc.stdout.readline()
        if "XKREADY" in line:
            info = json.loads(re.sub(r"^.*?XKREADY\s*", "", line).strip())
            return proc, "http://127.0.0.1:%d" % info["port"], info["token"]
        if proc.poll() is not None:
            raise SystemExit("内核启动失败：\n%s" % (proc.stderr.read() or "")[-1500:])
    proc.kill()
    raise SystemExit("40s 内没等到 XKREADY")


def api_grade(base: str, token: str, qid: int, timeout=90.0) -> dict:
    t = _post(base + "/api/exam/grade", {"qid": qid}, token)["data"]
    tid = t["id"]
    t0 = time.time()
    while time.time() - t0 < timeout:
        cur = _get(base + "/api/tasks/" + tid, token)["data"]
        if cur["state"] in ("done", "failed"):
            if cur["state"] == "failed":
                raise SystemExit("判分任务失败：%s" % cur.get("error"))
            r = cur["result"]
            if r.get("errorCode"):
                return {"total": r.get("total", 0), "got": 0, "error": r.get("error", ""),
                        "steps": [], "unimplemented": []}
            steps = []
            for st in r.get("steps", []):
                steps.append({
                    "desc": st["desc"],
                    "score": round(float(st["score"]), 2),
                    "got": round(float(st["got"]), 2),
                    "checks": [{"ok": c["ok"], "label": c["label"], "op": c["op"],
                                "expect": c["expect"], "actual": c["actual"]}
                               for c in st.get("checks", [])],
                })
            return {
                "total": round(float(r["total"]), 2),
                "got": round(float(r["got"]), 2),
                "error": r.get("error", ""),
                "steps": steps,
                "unimplemented": sorted([[u["op"], u["count"]] for u in r.get("unimplemented", [])]),
            }
        time.sleep(0.25)
    raise SystemExit("判分超时（%.0fs）" % timeout)


# ---------------------------------------------------------------- 比对
def diff(a, b, path="", out=None):
    out = out if out is not None else []
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        out.append("%s: 类型 %s != %s" % (path, type(a).__name__, type(b).__name__))
        return out
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append("%s.%s: 基线缺失，API 有" % (path, k))
            elif k not in b:
                out.append("%s.%s: 基线有，API 缺失" % (path, k))
            else:
                diff(a[k], b[k], "%s.%s" % (path, k), out)
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append("%s: 长度 %d != %d" % (path, len(a), len(b)))
        for i in range(min(len(a), len(b))):
            diff(a[i], b[i], "%s[%d]" % (path, i), out)
    else:
        if isinstance(a, float):
            if abs(a - b) > 0.001:
                out.append("%s: %r != %r" % (path, a, b))
        elif a != b:
            out.append("%s: %r != %r" % (path, str(a)[:60], str(b)[:60]))
    return out


def main():
    global MUTATE
    argv = [a for a in sys.argv[1:] if a != "--mutate"]
    MUTATE = "--mutate" in sys.argv
    qids = [int(x) for x in argv] or DEFAULT_QIDS
    print("对拍题号：%s%s" % (qids, "（改文档制造部分得分）" if MUTATE else "（未作答，0 分基线）"))
    print("临时数据目录：%s\n" % TMP)

    base_results = {}
    for qid in qids:
        t0 = time.time()
        base_results[qid] = baseline(qid)
        r = base_results[qid]
        print("[3.x] %d  %.1f/%.1f  steps=%d  unimpl=%d  %.1fs"
              % (qid, r["got"], r["total"], len(r["steps"]), len(r["unimplemented"]),
                 time.time() - t0))

    # ★ 不卸载，改成**父子共用同一个 Z: 盘**：
    #   4.0 内核启动时会挂虚拟盘（src.vdrive，与 3.x 同款），父进程也挂上，
    #   两边判的是同一份答卷。父进程先挂，内核的 ensure() 会识别并复用。
    try:
        from src import vdrive
        d, _root = vdrive.ensure()
        print("练习盘：%s（父子共用，判的是同一份答卷）" % (d or "未挂载"))
    except Exception as e:
        print("（挂载练习盘失败，继续：%s）" % e)

    proc, base, token = boot_core()
    fails = 0
    try:
        for qid in qids:
            t0 = time.time()
            if MUTATE:
                # 先跑一次让内核把卷发好（判 0 分的那次结果丢弃），再改文档、再判
                api_grade(base, token, qid)
                from src import bank as _bank
                mutate(_bank.get_question(qid))
            api = api_grade(base, token, qid)
            print("[4.0] %d  %.1f/%.1f  steps=%d  unimpl=%d  %.1fs"
                  % (qid, api["got"], api["total"], len(api["steps"]),
                     len(api["unimplemented"]), time.time() - t0))
            d = diff(base_results[qid], api)
            if d:
                fails += 1
                print("  ✗ 有 %d 处差异：" % len(d))
                for line in d[:8]:
                    print("    -", line)
            else:
                print("  ✓ 完全一致（分数/明细/未实现算子）")
            print()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        try:
            from src import vdrive
            vdrive.unmount()
        except Exception:
            pass

    print("-" * 60)
    if fails:
        print("对拍失败：%d/%d 题不一致" % (fails, len(qids)))
        return 1
    print("对拍通过：%d 题全部一致" % len(qids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
