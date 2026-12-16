# -*- coding: utf-8 -*-
"""5.8.7 回归：单题星改彩蛋制 + 课堂任务按完成比例自动结算。

对应设计稿 docs/5.8.7-加星与课堂任务结算改造设计.md §2/§9：
  · 单题星只在"满分且用时 ≤ 120 秒"时给（与学生端彩蛋同一条线）；
  · 课堂任务下发只填一个总星数 S，本轮 T 题，全对拿满 S，
    否则 floor(S×全对题数/T)，完成即结算，截止/下课只兜底。
"""
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.teacher.db import TeacherDB  # noqa: E402
from src.timer import EGG_LIMIT  # noqa: E402

K = "99"


def _db():
    return TeacherDB(Path(tempfile.mkdtemp()) / "settle.db")


def _report(d, stu, qid, full=True, sec=20, rid=None):
    msg = {"klass": K, "student": stu, "qid": qid,
           "score": 10 if full else 4, "total": 10,
           "rid": rid or ("r-%s-%s" % (stu, qid))}
    if sec is not None:
        msg["seconds"] = sec
    d.add(msg, "172.16.15.3")
    d.task_report(K, stu, qid, full, 0, 100 if full else 40)
    return msg


def _backdate(d, stu, secs=600):
    """把"任务开始 + 该生成绩"整体往前拨（模拟"截止前就做完了"，教师端 ts 不可伪造）。"""
    d.con.execute("UPDATE reports SET ts=ts-? WHERE klass=? AND student=?",
                  (int(secs), K, stu))
    d.con.execute("UPDATE class_task SET created_at=created_at-?, assign_ts=assign_ts-?"
                  " WHERE klass=?", (int(secs), int(secs), K))
    d.con.commit()


def case_award_egg():
    """A. 单题星：彩蛋制（满分 + ≤EGG_LIMIT）。"""
    d = _db()
    m = _report(d, "甲", 1, sec=30)
    assert d.pet_wallet(K, "甲")["points"] == 1
    assert m.get("_award") == {"points": 1, "wallet": 1}, m

    # 满分但超时：不给星，且不给 award 字段（学生端彩蛋窗会显示"本题用时"）
    m2 = _report(d, "甲", 2, sec=EGG_LIMIT + 1)
    assert d.pet_wallet(K, "甲")["points"] == 1
    assert "_award" not in m2

    # 刚好踩线（=120 秒）：算彩蛋，给星
    _report(d, "甲", 3, sec=EGG_LIMIT)
    assert d.pet_wallet(K, "甲")["points"] == 2

    # 没满分：从来不给星
    _report(d, "甲", 4, full=False, sec=5)
    assert d.pet_wallet(K, "甲")["points"] == 2

    # 没有用时：不出彩蛋，也就不给星
    _report(d, "甲", 5, sec=None)
    assert d.pet_wallet(K, "甲")["points"] == 2

    # 同一题重复交卷：去重键挡掉
    _report(d, "甲", 3, sec=10, rid="dup-q3")
    assert d.pet_wallet(K, "甲")["points"] == 2
    print("  OK   单题星只在彩蛋（满分且 ≤%d 秒）给" % int(EGG_LIMIT))


def case_ratio():
    """B. 任务按比例：全对拿满、部分 floor、0 题 0 星。"""
    d = _db()
    qids = [11, 12, 13, 14, 15, 16]
    r = d.task_create(K, "correct_n", "本轮 6 题", 6, 7, qids=qids)
    assert r["ok"], r
    # 甲：6 题全对 → 7 星
    for q in qids:
        _report(d, "甲", q, sec=10)
    assert d.pet_wallet(K, "甲")["points"] == 6 + 7, d.pet_wallet(K, "甲")
    # 乙：5/6 全对 → floor(7*5/6)=5；此时还没截止，不结算
    for q in qids[:5]:
        _report(d, "乙", q, sec=10)
    assert d.pet_wallet(K, "乙")["points"] == 5, d.pet_wallet(K, "乙")
    assert d.task_settle_due(K, "乙") == []
    # 丙：0/6 → 截止结算 0 星，但要有播报（学生端要看鼓励语）
    _report(d, "丙", 99, full=False, sec=9)
    print("  OK   全对拿满 %d 星，完成即结算" % 7)
    return d, qids


def case_deadline(d):
    """C. 截止兜底：按比例结算 + 播报一次性。"""
    # 让"截止前就交的卷"落在截止之前，再把任务置为过期
    _backdate(d, "乙")
    _backdate(d, "丙")
    d.con.execute("UPDATE class_task SET deadline_ts=?", (time.time() - 5,))
    d.con.commit()
    got = d.task_settle_due(K, "乙")
    assert got and got[0]["stars"] == 5, got
    assert got[0]["done"] == 5 and got[0]["total"] == 6, got
    assert d.pet_wallet(K, "乙")["points"] == 5 + 5

    # 丙：0/6 → 0 星，但有通知（allDone=False）
    got_c = d.task_settle_due(K, "丙")
    assert got_c and got_c[0]["stars"] == 0, got_c

    # 通知只取一次
    n1 = d.task_settle_take(K, "乙")
    assert len(n1) == 1 and n1[0]["stars"] == 5 and not n1[0]["allDone"], n1
    assert d.task_settle_take(K, "乙") == []

    # 幂等：再结算 / 下课都不会重复发
    before = d.pet_wallet(K, "乙")["points"]
    assert d.task_settle(K, "乙", reason="deadline").get("settled") == []
    d.task_end_class(K)
    assert d.pet_wallet(K, "乙")["points"] == before
    print("  OK   截止兜底按 floor(S×k/T) 结算，播报只取一次，重复结算不发")


def case_batch_snapshot():
    """D. 批次快照：下发被换掉之后，结算仍按"这批题"算。"""
    d = _db()
    d.task_create(K, "correct_n", "本轮 4 题", 4, 8,
                  qids=[21, 22, 23, 24], base_id=0,
                  deadline_ts=time.time() - 1)
    for q in (21, 22, 23):
        _report(d, "丁", q, sec=12)
    _backdate(d, "丁")
    got = d.task_settle_due(K, "丁")
    assert got and got[0]["stars"] == 6, got          # 8*3//4
    assert d.pet_wallet(K, "丁")["points"] == 3 + 6
    print("  OK   批次快照独立于 assign 现状（3/4 → 6 星）")


def case_endclass():
    """E. 下课兜底：截止时间没到就下课，也要按比例结算。"""
    d = _db()
    d.task_create(K, "correct_n", "本轮 4 题", 4, 10, qids=[31, 32, 33, 34])
    for q in (31, 32):
        _report(d, "戊", q, sec=8)
    res = d.task_end_class(K)
    assert res["ended"], res
    assert d.pet_wallet(K, "戊")["points"] == 2 + 5      # 10*2//4
    assert d.task_settle_take(K, "戊"), "下课结算也要有播报"
    assert not d.task_end_class(K)["settled"], "重复下课不该再发"
    print("  OK   下课兜底结算（2/4 → 5 星），重复下课不重复发")


def case_manual_claim_guard():
    """F. 兼容接口：未达成的手动结算必须拒绝，不能把任务吞掉。"""
    d = _db()
    d.task_create(K, "correct_n", "本轮 2 题", 2, 4, qids=[41, 42],
                  task_id="guard")
    assert d.task_claim(K, "己", "guard")["error"] == "NOT_ACHIEVED"
    for q in (41, 42):
        _report(d, "己", q, sec=15)
    assert d.pet_wallet(K, "己")["points"] == 2 + 4
    c = d.task_claim(K, "己", "guard")
    assert c["ok"] and c["duplicate"], c
    print("  OK   未达成不结算、达成后幂等")


def case_poll_transport():
    """G. 轮询回包带货：到点结算 → 学生在轮询里拿到一条播报，且只拿一次。"""
    import asyncio
    from src.teacher.server import TeacherServer

    d = _db()
    d.roster_add(K, "庚", 5)
    d.session_start(K)
    d.task_create(K, "correct_n", "本轮 2 题", 2, 6, qids=[51, 52],
                  deadline_ts=time.time() - 1)
    d.add({"klass": K, "student": "庚", "qid": 51, "score": 10, "total": 10,
           "seconds": 10, "rid": "g-51"}, "172.16.15.5")
    d.task_report(K, "庚", 51, True, 0, 100)
    _backdate(d, "庚")
    srv = TeacherServer("", db_obj=d)
    msg = {"klass": K, "student": "庚", "type": "poll"}
    rep = asyncio.run(srv._poll_reply(msg, "172.16.15.5"))
    items = rep.get("task_settle") or []
    assert items and items[0]["stars"] == 3, items       # 6*1//2
    assert items[0]["total"] == 2 and items[0]["done"] == 1, items
    rep2 = asyncio.run(srv._poll_reply(dict(msg), "172.16.15.5"))
    assert not (rep2.get("task_settle") or []), "同一条播报被重复带出"
    print("  OK   轮询回包带结算播报，且只带一次")


def case_deadline_cap():
    """H. 5.8.9：截止之后补做的题不再计入本轮完成度。

    结算挂在该生自己的轮询上：截止那一刻关机的学生会等到下次上线才结算。
    修复前 `_full_stats` 只有 since 没有 until，晚交的卷被算进完成度，
    开关机的两个人做同样的题拿到不同的星。
    """
    d = _db()
    # 任务已过期，学生此刻才交一题全对 → 不计入，0 星但要有播报
    d.task_create(K, "correct_n", "本轮 2 题", 2, 10, qids=[61, 62],
                  deadline_ts=time.time() - 60)
    _report(d, "辛", 61, sec=10)
    got = d.task_settle_due(K, "辛")
    assert got and got[0]["stars"] == 0 and got[0]["done"] == 0, got
    assert got[0]["reason"] == "deadline", got
    # 单题星与任务截止无关（满分 + ≤120 秒照给 1 星），任务星必须是 0
    assert d.pet_wallet(K, "辛")["points"] == 1, d.pet_wallet(K, "辛")
    assert d.task_settle_take(K, "辛"), "0 星也要播报（学生要看鼓励语）"

    # 截止时间在将来 → 正常按比例结算（封口不影响正常时长）
    d2 = _db()
    d2.task_create(K, "correct_n", "本轮 4 题", 4, 10, qids=[71, 72, 73, 74],
                   deadline_ts=time.time() + 3600)
    for q in (71, 72):
        _report(d2, "壬", q, sec=10)
    d2.task_end_class(K)
    assert d2.pet_wallet(K, "壬")["points"] == 2 + 5, d2.pet_wallet(K, "壬")

    # 达成时间落在截止之后：不能靠 achieved_at 兜成"全对拿满"
    d3 = _db()
    d3.task_create(K, "correct_n", "本轮 2 题", 2, 8, qids=[81, 82],
                   deadline_ts=time.time() - 30, task_id="cap")
    _report(d3, "癸", 81, sec=10)
    _report(d3, "癸", 82, sec=10)          # 两题都是截止后交的
    d3.task_end_class(K)
    # 2 星是两题的单题星，任务星仍为 0（截止后达成不算本轮）
    assert d3.pet_wallet(K, "癸")["points"] == 2, d3.pet_wallet(K, "癸")
    print("  OK   截止后补做不计入完成度（0 星也播报，达成时间不越界兜底）")


def main():
    print("=" * 56)
    print("5.8.7 加星与课堂任务结算回归")
    print("=" * 56)
    case_award_egg()
    d, _qids = case_ratio()
    case_deadline(d)
    case_batch_snapshot()
    case_endclass()
    case_manual_claim_guard()
    case_poll_transport()
    case_deadline_cap()
    print("全部通过 ✓")


if __name__ == "__main__":
    main()