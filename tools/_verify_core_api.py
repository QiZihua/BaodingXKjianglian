# -*- coding: utf-8 -*-
"""内核 API 冒烟测试（4.0 Phase 0/2 门禁）。

覆盖：
1. 启动协议：能从 stdout 读到 XKREADY，端口/token 可解析；
2. /health：题库加载成功、题数 > 0、字段齐全；
3. /api/bank/tree：分组非空、题号/标题/分值齐全，与 src.bank 口径一致；
4. /api/bank/question/{id}：题干原文、评分点、素材字段都在；
5. 鉴权：非 dev 模式下不带 token 必须 401；
6. 进程能被干净结束（不留残留）。

用法：
    python tools/_verify_core_api.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))          # 为了 from src import reporter
PY = sys.executable
OK = 0
FAIL = 0


def post(url, body, token=None):
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-KX-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, None


def wait_grade(base, body, timeout=60):
    """判分是任务化的：POST 只回 taskId，这里轮询到出结果为止。"""
    task = (body.get("data") or {})
    tid = task.get("id")
    if not tid:
        return {}
    t0 = time.time()
    while time.time() - t0 < timeout:
        code, tb = get(base + "/api/tasks/%s" % tid)
        t = (tb or {}).get("data") or {}
        if t.get("state") in ("done", "failed"):
            return t.get("result") or {}
        time.sleep(0.25)
    return {}


def save_identity_snapshot():
    """身份登记写的是本机 monitor.json —— 测完必须还原，不能把用户的真身份改了。"""
    try:
        from src import reporter
        p = reporter.settings_path()
        if p.exists():
            return (str(p), p.read_bytes())
        return (str(p), None)
    except Exception:
        return (None, None)


def restore_identity_snapshot(snap):
    if not snap:
        return
    path, data = snap
    try:
        if data is None:
            Path(path).unlink(missing_ok=True)
        else:
            Path(path).write_bytes(data)
    except Exception:
        pass


def post_task(url, body, token=None, timeout_ms=120000):
    """发一个**任务化**的 POST，等它跑完，返回 (status, result_dict)。

    ★ 4.0 的发卷 / 判分都是任务化的（E02/E03）：POST 立刻返回 taskId，
      要轮询 /api/tasks/{id} 拿结果。测试脚本跟真实前端一样等它。
    """
    import time
    code, resp = post(url, body, token)
    if code != 200:
        return code, resp
    data = resp.get("data") or {}
    if "state" not in data:              # 不是任务，直接返回
        return code, resp
    t0 = time.time()
    cur = data
    while cur.get("state") not in ("done", "failed"):
        if time.time() - t0 > timeout_ms / 1000.0:
            return 599, {"ok": False, "error": {"message": "任务超时"}}
        time.sleep(0.25)
        c2, r2 = get("%s/api/tasks/%s" % (url.rsplit("/api/", 1)[0], cur["id"]), token)
        cur = (r2 or {}).get("data") or {}
    if cur.get("state") == "failed":
        return 599, {"ok": False, "error": {"message": cur.get("error") or "任务失败"}}
    return code, {"ok": True, "data": cur.get("result")}


def check(cond, name, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  OK   %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s   %s" % (name, detail))


def get(url, token=None):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-KX-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, None


def boot(dev=True):
    """起一个内核子进程，返回 (proc, base, token)。"""
    args = [PY, "-m", "core.main", "--port", "0"]
    if dev:
        args.append("--dev")
    env = dict(os.environ)
    env.pop("XK_TOKEN", None)
    proc = subprocess.Popen(
        args, cwd=str(ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    line = ""
    t0 = time.time()
    while time.time() - t0 < 40:
        line = proc.stdout.readline()
        if "XKREADY" in line:
            break
        if proc.poll() is not None:
            err = proc.stderr.read()
            raise RuntimeError("内核提前退出：\n%s" % err[-2000:])
    if "XKREADY" not in line:
        raise RuntimeError("40s 内没读到 XKREADY 启动行")
    info = json.loads(re.sub(r"^.*?XKREADY\s*", "", line).strip())
    return proc, "http://127.0.0.1:%d" % info["port"], info["token"]


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    for s in (proc.stdout, proc.stderr):
        try:
            s.close()
        except Exception:
            pass


def main():
    print("=== 1. 启动协议 + 健康检查（dev）===")
    proc, base, _tok = boot(dev=True)
    try:
        code, body = get(base + "/health")
        check(code == 200 and body and body.get("ok") is True, "GET /health 返回 ok", (code, body))
        d = body["data"]
        check(d["app"] and d["api_version"], "带有 app 与 api_version", d.get("api_version"))
        check(d["bank"]["loaded"] is True, "题库已加载", d["bank"])
        check(d["bank"]["total"] > 0, "题数 > 0", d["bank"]["total"])
        check(d["bank"]["stats"].get("word", 0) > 0, "科目统计有 Word", d["bank"]["stats"])
        check("mounted" in d["drive"], "带练习盘状态", d["drive"])

        print("=== 2. 题库目录树 ===")
        code, body = get(base + "/api/bank/tree")
        tree = body["data"]
        check(code == 200 and tree["total"] > 0, "GET /tree 返回题目", tree.get("total"))
        check(len(tree["groups"]) >= 5, "至少 5 个科目分组", len(tree["groups"]))
        g0 = tree["groups"][0]
        check(g0["count"] == len(g0["questions"]), "分组 count 与题目数一致", (g0["count"], len(g0["questions"])))
        q0 = g0["questions"][0]
        check(bool(q0["id"]) and bool(q0["title"]) and q0["pnt"] >= 0,
              "题目摘要字段齐全", q0)
        keys = [g["key"] for g in tree["groups"]]
        # 分组顺序按题号首位排（1 单选 / 2 判断 / 3 Word / 4 PPT / 5 Excel /
        # 6 Windows / 8 因特网）—— 老师找题的自然顺序，见 core/routers/bank.py
        order = ["single", "judge", "word", "ppt", "excel", "win", "net"]
        check(keys == [k for k in order if k in keys], "分组按题号首位排序", keys)
        leads = [str(g["questions"][0]["id"])[0] for g in tree["groups"]]
        check(leads == sorted(leads), "首个题号首位递增（1→2→3…）", leads)

        print("=== 3. 题目详情 ===")
        # 用 Word 实操题验详情：题干带多行编号与评分点，比选择题的字段更全。
        # （分组改成按题号首位排序后，q0 变成单选题，原来的"题干含换行"断言就不成立了）
        word_grp = next((g for g in tree["groups"] if g["key"] == "word"), None)
        brief = word_grp["questions"][0] if word_grp else q0
        qid = brief["id"]
        code, body = get(base + "/api/bank/question/%d" % qid)
        check(code == 200, "GET /question 返回 200", code)
        qd = body["data"]
        check(len(qd["stem"]) > 10, "题干原文非空", len(qd["stem"]))
        check("\n" in qd["stem"] or "、" in qd["stem"], "题干保留原始换行/条目", qd["stem"][:40])
        check(qd["pnt"] == brief["pnt"], "详情分值 == 列表分值", (qd["pnt"], brief["pnt"]))
        check(isinstance(qd["steps"], list), "评分点字段是列表", type(qd["steps"]).__name__)

        print("=== 4. 不存在的题目 ===")
        code, body = get(base + "/api/bank/question/999999999")
        check(code == 404, "未知题号返回 404", code)
        check(body and body.get("ok") is False and body["error"]["code"],
              "404 也是统一错误信封", body)

        print("=== 5. 重载题库 ===")
        req = urllib.request.Request(base + "/api/bank/reload", method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            body = json.loads(r.read().decode("utf-8"))
        check(body["ok"] and body["data"]["status"] == "ok", "POST /api/bank/reload 成功",
              body["data"])

        print("=== 6. 选择题 / 判断题（选项 + 判分）===")
        single_ids = [q["id"] for g in tree["groups"]
                      if g["key"] == "single" for q in g["questions"][:3]]
        judge_ids = [q["id"] for g in tree["groups"]
                     if g["key"] == "judge" for q in g["questions"][:3]]
        if judge_ids:
            code, body = get(base + "/api/bank/question/%d" % judge_ids[0])
            jd = body["data"]
            check(jd["qtype"] == "judge", "判断题 qtype = judge", jd.get("qtype"))
            check(jd["options"] == [["YES", "正确"], ["NO", "错误"]],
                  "判断题补出 正确/错误 两个选项", jd.get("options"))
            check(jd["is_choice"] is True, "判断题 is_choice = true", jd.get("is_choice"))
        else:
            check(False, "题库里有判断题", "没有 judge 题")

        if single_ids:
            code, body = get(base + "/api/bank/question/%d" % single_ids[0])
            sd = body["data"]
            check(len(sd.get("options") or []) >= 2, "单选题带选项", sd.get("options"))
            check(sd.get("qtype") == "single", "单选题 qtype = single", sd.get("qtype"))

            # 空答案 → NO_ANSWER
            code, body = post(base + "/api/exam/grade",
                              {"qid": single_ids[0]})
            rep = wait_grade(base, body)
            check(rep.get("errorCode") == "NO_ANSWER", "空答案返回 NO_ANSWER", rep)

            # 先答错
            wrong = str(sd["options"][-1][0]).upper()
            code, body = post(base + "/api/exam/grade",
                              {"qid": single_ids[0], "answer": wrong})
            rep = wait_grade(base, body)
            ch = rep.get("choice") or {}
            check(bool(ch), "选择题判分返回 choice", rep)
            check(ch.get("right") is False, "答错 right = false", ch)
            check(bool(ch.get("selectedText")) and bool(ch.get("answerText")),
                  "choice 带 你的答案/正确答案", ch)
            # 再答对
            right_key = str(ch.get("answer") or sd["options"][0][0]).upper()
            code, body = post(base + "/api/exam/grade",
                              {"qid": single_ids[0], "answer": right_key})
            rep = wait_grade(base, body)
            ch = rep.get("choice") or {}
            check(ch.get("right") is True, "答对 right = true", ch)
        else:
            check(False, "题库里有单选题", "没有 single 题")

        print("=== 7. 操作题判分（做了题必须给分）===")
        # ★ 这条断言是给"打包漏依赖"立的死规矩：
        #   4.0 初版 sidecar 排除了 PIL → python-pptx 顶层 import 失败 →
        #   src.checker 一次导入三科时整句崩 → 连 Word 题都读不到文档 →
        #   **学生做了题也判 0 分**，而且每条"期望/实际"全是空的（看不出原因）。
        #   现在：改工作副本里的文档 → 判分必须给分，且检查项要写清期望/实际。
        word_ids = [q["id"] for g in tree["groups"]
                    if g["key"] == "word" for q in g["questions"]]
        if word_ids:
            wid = word_ids[0]
            # 发卷已任务化（E02）→ 等它跑完再取结果
            code, body = post_task(base + "/api/exam/open", {"qid": wid})
            target = (body.get("data") or {}).get("target")
            check(bool(target) and os.path.exists(target), "发卷成功，目标文件存在", target)
            backup = None
            try:
                import docx
                import gc
                import tempfile
                doc = docx.Document(target)
                # 备份放**临时目录**，别丢在学生的练习盘上（Z:// 里学生看得见）
                backup = os.path.join(tempfile.mkdtemp(prefix="xk_bak_"), "doc.bak")
                shutil.copy2(target, backup)
                # ★ 要改**正文第一段**，不是 paragraphs[0]：
                #   本题素材的 [0] 是标题（「成功者」），[1] 才是正文第一段
                #   （checker 的 body_start 会跳过标题段）。
                #   改错段落 → 判 0 分是**正确行为**，这条断言就白测了。
                body = None
                for par in doc.paragraphs:
                    if len(par.text.strip()) > 20:
                        body = par
                        break
                if body is None:
                    body = doc.paragraphs[-1]
                for run in body.runs:
                    run.bold = True
                    run.italic = True
                doc.save(target)
                # python-docx 打开 docx 时会一直占着文件句柄（Windows 上直接锁死），
                # 不释放的话后面还原备份会 PermissionError。
                del doc
                gc.collect()
                code, body = post(base + "/api/exam/grade", {"qid": wid})
                tid = (body.get("data") or {}).get("id")
                rep = {}
                for _ in range(200):
                    _code, tk = get(base + "/api/tasks/%s" % tid)
                    t = (tk or {}).get("data") or {}
                    if t.get("state") in ("done", "failed"):
                        rep = t.get("result") or {}
                        break
                    time.sleep(0.25)
                got = float(rep.get("got") or 0)
                check(got > 0, "做了题必须给分（got=%s）" % got, rep.get("error"))
                checks = [c for s in (rep.get("steps") or []) for c in (s.get("checks") or [])]
                check(any(c.get("expect") for c in checks),
                      "检查项要写清期望/实际（不能全是空的）",
                      checks[:2])
                check(not rep.get("error"), "没有读文件失败之类的错误", rep.get("error"))

                # 成绩列：做过之后，题库树里要带最高得分率（3.x 题库树右列那个百分比）
                code, body = get(base + "/api/bank/tree")
                tq = (body.get("data") or {})
                best = None
                for g in tq.get("groups", []):
                    for q in g.get("questions", []):
                        if q.get("id") == wid:
                            best = q.get("best")
                check(best is not None and float(best) > 0,
                      "题库树带成绩列（best=%s）" % best, best)

                # 教师机地址字段（3.x 的「设置 → 网络设置」搬过来的）
                code, body = get(base + "/api/profile")
                pd = body.get("data") or {}
                check("host" in pd and "port" in pd,
                      "profile 带教师机地址字段", pd)
            finally:
                # 还原学生的工作副本，别把测试痕迹留在人家机器上
                try:
                    if backup and os.path.exists(backup):
                        shutil.copy2(backup, target)
                        os.remove(backup)
                        shutil.rmtree(os.path.dirname(backup), ignore_errors=True)
                except Exception as e:
                    print("   （还原工作副本失败，不影响判分结论：%s）" % e)
        else:
            check(False, "题库里有 Word 题", "没有 word 题")

        print("=== 8. 身份登记 / 求指教 / 关于 ===")
        snapshot = save_identity_snapshot()
        try:
            code, body = get(base + "/api/profile")
            check(code == 200 and body.get("ok"), "GET /api/profile", (code, body))

            code, body = post(base + "/api/profile", {"klass": "3班", "student": "张三"})
            check(body.get("error", {}).get("code") == "CLASS_INVALID",
                  "班级填汉字被拦（CLASS_INVALID）", body)
            code, body = post(base + "/api/profile", {"klass": "3", "student": "Zhang3"})
            check(body.get("error", {}).get("code") == "NAME_INVALID",
                  "姓名填字母被拦（NAME_INVALID）", body)
            code, body = post(base + "/api/profile", {"klass": "", "student": ""})
            check(body.get("error", {}).get("code") == "EMPTY",
                  "两项都空被拦（EMPTY）", body)
            code, body = post(base + "/api/profile", {"klass": "3", "student": "张三"})
            data = body.get("data") or {}
            check(data.get("klass") == "3" and data.get("student") == "张三",
                  "合法身份登记成功", body)
            check(bool(data.get("message")), "登记有回执文案", data)
            code, body = get(base + "/api/profile")
            check(body["data"]["klass"] == "3", "身份已持久化", body["data"])

            code, body = get(base + "/api/help")
            check(code == 200 and body.get("ok"), "GET /api/help", (code, body))
            check(bool(body["data"].get("status")), "求助状态带教师机连接文案", body["data"])
            code, body = post(base + "/api/help",
                              {"on": True, "qid": single_ids[0] if single_ids else 0,
                               "text": "301001（Word）"})
            hd = body.get("data") or {}
            check(code == 200 and bool(hd.get("message")),
                  "发起求指教有结果文案（没教师端也是人话提示）", body)
            code, body = post(base + "/api/help", {"on": False})
            check(body.get("data", {}).get("on") is False, "撤回求指教", body)

            code, body = get(base + "/api/about")
            ab = body.get("data") or {}
            check(code == 200 and body.get("ok"), "GET /api/about", (code, body))
            for f in ("version", "contact", "disclaimer", "thanks", "usage", "features"):
                check(bool(ab.get(f)), "关于里有 %s" % f, ab.get(f))
        finally:
            restore_identity_snapshot(snapshot)

        print("=== 9. 教室呼叫（A22/A23）===")
        # 这里只验"接口在、契约对"；真正的收发链路在 tools/_verify_call.py 里
        # （那里会真起一个 3.x 教师端服务端，跟学生端对拍）。
        code, body = get(base + "/api/calls")
        cd_ = body.get("data") or {}
        check(code == 200 and body.get("ok"), "GET /api/calls", (code, body))
        check(isinstance(cd_.get("items"), list), "呼叫列表是数组", cd_)
        check("closeSeq" in cd_, "呼叫列表带 closeSeq（老师结束呼叫的信号）", cd_)

        # 没有呼叫时回执一个不存在的 id → 不该崩，且要给出人话提示
        code, body = post(base + "/api/calls/ack", {"id": 0, "done": False})
        check(body.get("error", {}).get("code") == "BAD_ID",
              "回执缺 id 被拦（BAD_ID）", body)
    finally:
        stop(proc)

    print("=== 6. 鉴权（生产模式必须带 token）===")
    proc, base, tok = boot(dev=False)
    try:
        code, body = get(base + "/health")
        check(code == 200, "/health 不需要 token（启动探活要用）", code)
        code, body = get(base + "/api/bank/tree")
        check(code == 401, "无 token 访问 /api 被拒（401）", code)
        check(body and body.get("error", {}).get("code") == "UNAUTHORIZED",
              "401 也是统一错误信封", body)
        code, body = get(base + "/api/bank/tree", token=tok)
        check(code == 200 and body.get("ok"), "带 token 访问正常", code)
    finally:
        stop(proc)

    print()
    if FAIL:
        print("有失败：%d 项（通过 %d 项）" % (FAIL, OK))
        return 1
    print("全部通过（%d 项）" % OK)
    return 0


if __name__ == "__main__":
    sys.exit(main())
