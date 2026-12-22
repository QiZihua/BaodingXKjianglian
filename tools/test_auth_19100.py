# -*- coding: utf-8 -*-
"""P0-3 回归：19100 会话票据、报文摘要、合理性校验与短窗去重。

用临时 LOCALAPPDATA + 临时库，绝不动真实成绩库；不启网络服务，
直接验证服务端校验函数与数据层去重。
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="xk_auth_"))
os.environ["LOCALAPPDATA"] = str(TMP)      # ★ 必须在 import src 之前
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import auth_session                      # noqa: E402
from src.teacher.db import TeacherDB              # noqa: E402
from src.teacher.server import TeacherServer      # noqa: E402

IP = "192.168.18.23"
KL = "初二(3)班"
STU = "张三"


def msg_report(**kw):
    m = {"type": "report", "magic": "XKPRACTICE1", "klass": KL,
         "student": STU, "qid": "301001", "subject": "word",
         "score": 6, "total": 10, "ts": int(time.time()),
         "rid": "r-%d" % time.time_ns()}
    m.update(kw)
    return m


def signed_report(srv, sess, **kw):
    m = msg_report(**kw)
    m["ticket"] = sess["ticket"]
    m["sig"] = auth_session.sign(sess["salt"], auth_session.report_fields(m))
    return m


def check_ticket():
    secret = b"k" * 32
    sess = auth_session.issue_session(secret, KL, STU, IP)
    info = auth_session.parse_ticket(secret, sess["ticket"])
    assert info and info["k"] == KL and info["s"] == STU
    assert info["ip"] == IP and info["salt"] == sess["salt"]
    assert auth_session.parse_ticket(b"x" * 32, sess["ticket"]) is None, \
        "错误密钥不应验签通过"
    assert auth_session.parse_ticket(secret, sess["ticket"] + "x") is None
    old = auth_session.issue_ticket(secret, KL, STU, IP, ttl=-1)
    assert auth_session.parse_ticket(secret, old) is None, "过期票据应被拒"
    print("  OK 票据签发/验签/过期")


def check_signature():
    salt = "abc123"
    fields = ["初二(3)班", "张三", "301001", "6", "10", "1700000000"]
    sig = auth_session.sign(salt, fields)
    assert auth_session.verify(salt, fields, sig)
    tampered = list(fields)
    tampered[3] = "10"                      # 改分
    assert not auth_session.verify(salt, tampered, sig), "改分必须验签失败"
    assert not auth_session.verify("other", fields, sig)
    print("  OK 报文摘要抗篡改")


def check_authorize():
    db = TeacherDB(str(TMP / "teacher.db"))
    srv = TeacherServer(str(TMP / "teacher.db"), db_obj=db)
    sess = auth_session.issue_session(srv.auth_secret, KL, STU, IP)

    # 1) 带票据 + 正确摘要 → 通过
    ok = signed_report(srv, sess)
    assert srv._authorize("report", ok, IP)
    assert srv.stats["auth_ok"] >= 1

    # 2) 改分 / 换身份 / 换 IP → 拒
    assert not srv._authorize("report", dict(ok, score=10), IP)
    assert not srv._authorize("report", dict(ok, student="李四"), IP)
    assert not srv._authorize("report", ok, "192.168.18.99")
    assert not srv._authorize("report", dict(ok, ticket="bad.ticket"), IP)

    # 3) 旧版无票据 → 灰度放行并计数；严格模式 → 拒
    assert srv._authorize("report", msg_report(), IP)
    assert srv.stats["unsigned"] == 1
    srv.auth_strict = True
    assert not srv._authorize("report", msg_report(), IP)
    srv.auth_strict = False

    # 4) 合理性：分数越界 / 空题号 → 拒
    assert srv._reasonable_report(msg_report(score=11, total=10)) is False
    assert srv._reasonable_report(msg_report(score=-1)) is False
    assert srv._reasonable_report(msg_report(qid="")) is False
    assert srv._reasonable_report(msg_report(score=10, total=10)) is True
    print("  OK 票据/摘要/灰度/严格模式/分数范围")

    # 4.5) ★ 7.0.5：摘要必须覆盖 seconds / used_hint —— 否则拿到票据的人
    #   只要改这两个值，每题都能领一颗彩蛋星（成绩不受影响，被薅的是宠物星）。
    good = signed_report(srv, sess, seconds=30, used_hint=False)
    assert srv._authorize("report", good, IP)
    assert not srv._authorize("report", dict(good, seconds=1), IP), \
        "改用时必须验签失败"
    assert not srv._authorize("report", dict(good, used_hint=True), IP), \
        "改「用过提示」必须验签失败"

    # 4.6) 老学生端（≤7.0.4）的摘要只覆盖六个字段：成绩照收，但要打标记，
    #   让 db.add 知道这道题的用时不可信（不给彩蛋星）。
    legacy = msg_report(seconds=5, used_hint=False)
    legacy["ticket"] = sess["ticket"]
    legacy["sig"] = auth_session.sign(sess["salt"],
                                      auth_session.report_fields_legacy(legacy))
    assert srv._authorize("report", legacy, IP)
    assert legacy.get("_sig_legacy") is True
    assert srv.stats["legacy_sig"] == 1
    # 老摘要也不能被用来改分
    assert not srv._authorize("report", dict(legacy, score=10), IP)
    print("  OK 摘要覆盖用时/提示标志 + 老客户端降级")

    # 5) pet_op：canonical 改名后必须与票据身份一致
    def _canonical(_k, _n, _ip):
        return KL, "李四"                 # 座位指向别人
    db.canonical_student = _canonical
    pet = {"type": "pet_op", "magic": "XKPRACTICE1", "klass": KL,
           "student": STU, "action": "draw", "ts": int(time.time()),
           "ticket": sess["ticket"]}
    pet["sig"] = auth_session.sign(sess["salt"],
                                   auth_session.pet_fields(pet))
    rep = asyncio.run(srv._on_pet_op(pet, IP))
    assert rep["result"].get("error") == "FORBIDDEN", \
        "票据身份与座位身份不一致时必须拒绝"
    print("  OK pet_op 冒名保护")

    return db


def check_dedup(db):
    srv = TeacherServer(str(TMP / "dedup.db"), db_obj=db)
    a = msg_report()
    assert not srv._too_soon(a, IP)
    assert db.add(a, IP) is True
    srv._mark_report(a, IP)
    assert srv._too_soon(a, IP)                       # 同机同题 5 秒内重发
    assert not srv._too_soon(msg_report(qid="301002"), IP)  # 换题不受影响
    assert db.add(msg_report(qid="301002"), IP) is True
    # ★ 数据层语义保留：重复交卷仍入库，发星按轮次去重（见积分完整性回归）
    assert db.add(msg_report(), IP) is True
    print("  OK 网络层短窗去重 / 数据层重复交卷语义保留")


def check_e2e():
    """真起 19100 服务，用学生端 reporter 走一遍登记 → 上报 → 验签。"""
    import json
    from src import config, reporter

    (config.user_dir() / "monitor.json").write_text(
        json.dumps({"klass": KL, "student": STU, "enabled": True}),
        encoding="utf-8")
    e2e_db = str(TMP / "e2e.db")
    srv = TeacherServer(e2e_db, port=0, db_obj=TeacherDB(e2e_db))
    srv.allow_loopback = True          # 回环来源当演示，成绩仍入库
    srv.start()
    try:
        reporter.set_target("127.0.0.1", srv.port)
        rep = reporter.roster_lookup(KL, STU, timeout=2.0)
        assert isinstance(rep, dict) and rep.get("session"), \
            "登记回包必须带会话票据"
        reporter.report("301001", "word", 6, 10, {"seconds": 3})
        for _ in range(80):
            if srv.stats["reports"]:
                break
            time.sleep(0.05)
        assert srv.stats["reports"] >= 1, "成绩没有被教师端收到"
        assert srv.stats["auth_ok"] >= 1, "成绩没有走票据验签"
        assert srv.stats["auth_reject"] == 0
        print("  OK 学生端 → 教师端真联调（登记取票据 → 签名上报）")
    finally:
        srv.stop()


def main():
    print("=== 19100 鉴权回归 (P0-3) ===")
    check_ticket()
    check_signature()
    db = check_authorize()
    check_dedup(db)
    check_e2e()
    print("ALL OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
