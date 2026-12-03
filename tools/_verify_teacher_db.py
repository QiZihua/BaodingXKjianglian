# -*- coding: utf-8 -*-
"""教师端数据库改造的**等价性回归**：旧实现 vs 新实现，逐方法比对输出。

改造（WAL / 索引 / 只读连接 / 窗口函数替 N+1）只允许更快，不许改变任何口径。
这个脚本把 ``git show HEAD:src/teacher/db.py`` 载成旧模块，与新模块在同一份
数据上跑同一批查询，逐项比结果。差异一律视为回归。

用法： python tools/_verify_teacher_db.py
"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAIL = []


def check(name, old, new):
    if old == new:
        print("  ok    %s" % name)
        return
    FAIL.append(name)
    print("  FAIL  %s" % name)
    print("        旧: %s" % (old,))
    print("        新: %s" % (new,))


def load_old():
    """从 git 取改造前的 db.py，载成独立模块。"""
    src = subprocess.check_output(
        ["git", "show", "HEAD:src/teacher/db.py"], cwd=ROOT)
    p = os.path.join(tempfile.gettempdir(), "_old_teacher_db.py")
    with open(p, "wb") as f:
        f.write(src)
    spec = importlib.util.spec_from_file_location("old_teacher_db", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(path):
    """造一份小库：3 班 × 8 人 × 4 天，含跨班同名、演示行、旧版只有算子的行。"""
    now = int(time.time())
    rows, seen, calls = [], [], []
    qids = [101001, 201001, 201002, 301001]
    for c, klass in enumerate(("初二3班", "初二4班", "初二5班")):
        for s in range(8):
            # 每个班都有一个"张伟" —— 专门用来验证 (班级,姓名) 不会被串
            stu = "张伟" if s == 0 else "学生%02d" % s
            host = "PC%d-%02d" % (c + 1, s + 1)   # 机位唯一，跨班不重名
            ip = "172.16.15.%d" % (101 + s + c * 20)
            for d in range(4):
                base = now - d * 86400
                for k, qid in enumerate(qids):
                    full = (s + d + k) % 4 == 0
                    sc, tt = (10.0, 10.0) if full else (float((s + k) % 8), 10.0)
                    if full:
                        fops, fitems = "[]", ""
                    elif (s + d) % 3 == 0:
                        # 旧版学生端：只有算子名，没有小题信息
                        fops = json.dumps(["set_font", "set_align"])
                        fitems = ""
                    else:
                        fitems = json.dumps([
                            {"op": "set_font", "label": "设置字体",
                             "sub": 1, "sub_text": "第一小题"},
                            {"op": "set_color", "label": "设置颜色",
                             "sub": 2, "sub_text": "第二小题"}],
                            ensure_ascii=False)
                        fops = json.dumps(["set_font", "set_color"])
                    demo = 1 if (c == 0 and s == 7 and d == 0) else 0
                    rows.append((klass, stu, host, qid,
                                 "word" if qid < 200000 else "excel",
                                 sc, tt, 60 + s * 10 + d,
                                 fops, base - k * 600, ip, demo,
                                 "第%d题的题面" % qid, fitems))
            seen.append((klass, stu, host, ip, now - (31 if s == 5 else 0)))
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE reports(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        klass TEXT, student TEXT, host TEXT, qid INTEGER, subject TEXT,
        score REAL, total REAL, seconds INTEGER,
        failed_ops TEXT, ts INTEGER, ip TEXT,
        qtitle TEXT, failed_items TEXT, demo INTEGER DEFAULT 0);
    CREATE TABLE seen(klass TEXT, student TEXT, host TEXT, ip TEXT,
        last_seen INTEGER, PRIMARY KEY(student, host));
    CREATE TABLE calls(id INTEGER PRIMARY KEY AUTOINCREMENT,
        klass TEXT, student TEXT, host TEXT, src TEXT, kind TEXT, text TEXT,
        qid TEXT, state TEXT, ts INTEGER, ack_ts INTEGER);
    CREATE TABLE archives(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER,
        label TEXT, reports INTEGER, seen INTEGER, calls INTEGER, data TEXT);
    """)
    con.executemany("INSERT INTO reports(klass,student,host,qid,subject,score,"
                    "total,seconds,failed_ops,ts,ip,demo,qtitle,failed_items)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO seen(klass,student,host,ip,last_seen)"
                    " VALUES(?,?,?,?,?)", seen)
    con.execute("INSERT INTO calls(klass,student,host,src,kind,text,qid,state,"
                "ts,ack_ts) VALUES('初二3班','学生01','PC-02','teacher','ask',"
                "'回答问题','101001','pending',?,0)", (now,))
    con.commit()
    con.close()
    return len(rows)


def norm(rows):
    """统一成可比较的形态（元组→列表，浮点保留 6 位）。"""
    out = []
    for r in rows:
        if isinstance(r, dict):
            out.append({k: (round(v, 6) if isinstance(v, float) else v)
                        for k, v in sorted(r.items())})
        elif isinstance(r, (list, tuple)):
            out.append(tuple(round(v, 6) if isinstance(v, float) else v
                             for v in r))
        else:
            out.append(r)
    return out


def main():
    old_mod = load_old()
    from src.teacher import db as new_mod

    path = os.path.join(tempfile.gettempdir(), "xk_verify_teacher.db")
    for suf in ("", "-wal", "-shm"):
        try:
            os.remove(path + suf)
        except OSError:
            pass
    n = build(path)
    print("样本库：%d 条 reports（3 班 × 8 人 × 4 天 × 4 题）\n" % n)

    o = old_mod.TeacherDB(path)
    nw = new_mod.TeacherDB(path)
    day = time.strftime("%Y-%m-%d")
    days = nw.days()

    print("[students]")
    for kw in ({}, {"klass": "初二3班"}, {"day": day},
               {"klass": "初二3班", "day": day},
               {"day": days[-1] if days else None}):
        if "day" in kw and not kw["day"]:
            continue
        check("students(%s)" % kw, norm(o.students(**kw)), norm(nw.students(**kw)))

    print("[聚合类]")
    for kw in ({}, {"klass": "初二4班"}, {"day": day}):
        check("overview(%s)" % kw, o.overview(**kw), nw.overview(**kw))
        check("score_dist(%s)" % kw, o.score_dist(**kw), nw.score_dist(**kw))
        check("subject_rates(%s)" % kw,
              norm(o.subject_rates(**kw)), norm(nw.subject_rates(**kw)))
        check("hard_questions(%s)" % kw,
              norm(o.hard_questions(limit=10, **kw)),
              norm(nw.hard_questions(limit=10, **kw)))
        check("questions(%s)" % kw, norm(o.questions(**kw)),
              norm(nw.questions(**kw)))
        check("question_list(%s)" % kw, norm(o.question_list(**kw)),
              norm(nw.question_list(**kw)))
        check("classes()", o.classes(), nw.classes())
        check("days()", o.days(), nw.days())

    print("[概览合并查询 overview_bundle]")
    for kw in ({}, {"klass": "初二4班"}, {"day": day}):
        b = nw.overview_bundle(hard_limit=8, **kw)
        check("bundle.ov(%s)" % kw, o.overview(**kw), b["ov"])
        check("bundle.dist(%s)" % kw, o.score_dist(**kw), b["dist"])
        check("bundle.subjects(%s)" % kw, norm(o.subject_rates(**kw)),
              norm(b["subjects"]))
        check("bundle.hard(%s)" % kw, norm(o.hard_questions(limit=8, **kw)),
              norm(b["hard"]))

    print("[排名 / 错题]")
    for kw in ({}, {"klass": "初二3班"}, {"day": day}):
        for qid in (101001, 301001):
            check("ranking(%d,%s)" % (qid, kw),
                  norm(o.ranking(qid, **kw)), norm(nw.ranking(qid, **kw)))
        check("wrong_items(%s)" % kw,
              norm(o.wrong_items(**kw)), norm(nw.wrong_items(**kw)))
        check("last_attempt(%s)" % kw,
              sorted(o.last_attempt(**kw).items()),
              sorted(nw.last_attempt(**kw).items()))
        # 并列项（错误次数相同）的先后本来就无定义，比较前按题号归一
        def _wt(mod):
            return sorted(norm(mod.weak_tree(**kw)),
                          key=lambda q: str(q["qid"]))
        check("weak_tree(%s)" % kw,
              json.dumps(_wt(o), ensure_ascii=False),
              json.dumps(_wt(nw), ensure_ascii=False))
        check("student_weak(%s)" % kw,
              norm(o.student_weak("张伟", klass=kw.get("klass"),
                                  day=kw.get("day"))),
              norm(nw.student_weak("张伟", klass=kw.get("klass"),
                                   day=kw.get("day"))))
        check("student_detail(%s)" % kw,
              o.student_detail("学生01", klass=kw.get("klass"),
                               day=kw.get("day")),
              nw.student_detail("学生01", klass=kw.get("klass"),
                                day=kw.get("day")))
    check("wrong_students(全条件)",
          norm(o.wrong_students(qid=201001, sub=1, op="set_font",
                                label="设置字体")),
          norm(nw.wrong_students(qid=201001, sub=1, op="set_font",
                                 label="设置字体")))
    check("wrong_students(只给qid)", norm(o.wrong_students(qid=201001)),
          norm(nw.wrong_students(qid=201001)))
    check("wrong_students(未分小题)",
          norm(o.wrong_students(qid=201001, sub=new_mod.UNSORTED_SUB)),
          norm(nw.wrong_students(qid=201001, sub=new_mod.UNSORTED_SUB)))
    check("call_states()", o.call_states(), nw.call_states())
    check("help_state()", o.help_state("初二3班", "学生01"),
          nw.help_state("初二3班", "学生01"))
    check("count()", o.count(), nw.count())
    check("count_demo()", o.count_demo(), nw.count_demo())

    print("[schedule / 写路径]")
    msg = {"klass": "初二3班", "student": "学生02", "host": "PC-03",
           "qid": 101001, "subject": "word", "score": 6, "total": 10,
           "seconds": 90, "failed_ops": ["set_font"], "ts": int(time.time()),
           "qtitle": "题面", "failed_items": [{"op": "set_font",
                                              "label": "设置字体",
                                              "sub": 1, "sub_text": "第一小题"}]}
    o.add(dict(msg), "172.16.15.103")
    nw.add(dict(msg), "172.16.15.103")
    check("add() 后 students 一致", norm(o.students()), norm(nw.students()))
    check("add() 后 wrong_items 一致",
          norm(o.wrong_items()), norm(nw.wrong_items()))
    check("add() 后 count 一致", o.count(), nw.count())
    check("touch_throttled 一致",
          o.touch_throttled(dict(msg), "172.16.15.103"),
          nw.touch_throttled(dict(msg), "172.16.15.103"))

    print("[清单缓存：新值一定立刻可见，老值不许重复算]")
    # 1) 三个清单先各算一遍（这时才有"已知取值"可作比较）
    k0 = nw.classes()
    d0 = nw.days()
    q0 = [q for q, _t in nw.question_list()]
    check("classes() 命中缓存", True, ("classes",) in nw._cache)
    check("days() 命中缓存", True, ("days", "") in nw._cache)
    check("question_list() 命中缓存",
          True, ("qlist", False, "", "") in nw._cache)
    check("缓存结果与首次一致", [k0, d0, q0],
          [nw.classes(), nw.days(), [q for q, _t in nw.question_list()]])

    # 2) 已有班级/已有日期的普通上报 → 缓存**不应**被作废（否则等于没缓存）
    same = dict(msg, klass="初二3班", qid=q0[0])
    nw.add(dict(same), "172.16.15.104")
    check("同班同题上报不作废缓存", True, ("classes",) in nw._cache
          and ("qlist", False, "", "") in nw._cache)

    # 3) 冒出新班级 / 新日期 / 新题号 → 必须立刻出现在清单里
    nw.add(dict(msg, klass="高一1班"), "172.16.15.105")
    check("新班级立刻出现在 classes()", True, "高一1班" in nw.classes())
    old_ts = int(time.time()) - 400 * 86400
    nw.add(dict(msg, ts=old_ts), "172.16.15.106")
    want_day = time.strftime("%Y-%m-%d", time.localtime(old_ts))
    check("新日期立刻出现在 days()", True, want_day in nw.days())
    nw.add(dict(msg, qid=999777), "172.16.15.107")
    check("新题号立刻出现在 question_list()", True,
          999777 in [q for q, _t in nw.question_list()])

    # 4) 清库 → 清单必须跟着空（不能留着上一节课的班级/日期）
    nw.clear()
    check("clear() 后班级清单为空", [], nw.classes())
    check("clear() 后日期清单为空", [], nw.days())

    print("[新增索引 / WAL 生效]")
    mode = nw.con.execute("PRAGMA journal_mode").fetchone()[0]
    check("journal_mode", "wal", mode.lower())
    idx = sorted(r[0] for r in nw.con.execute(
        "SELECT name FROM sqlite_master WHERE type='index'"
        " AND name NOT LIKE 'sqlite_%'").fetchall())
    for want in ("idx_reports_klass_ts", "idx_reports_ts",
                 "idx_reports_student_ts", "idx_reports_student_qid",
                 "idx_reports_aggv2", "idx_seen_klass"):
        check("索引 %s" % want, True, want in idx)
    ro = nw.q.execute("PRAGMA query_only").fetchone()[0]
    check("查询连接只读", 1, ro)

    o.close()
    nw.close()
    print("\n%s（%d 项失败）" % ("全部通过" if not FAIL else "有回归：" + "，".join(FAIL),
                              len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
