# -*- coding: utf-8 -*-
"""5.10 内容同步：整包下发 → 学生端落地 → 启动进度语义。

这一套守的是四件事：
  1. 教师端内容服务能出清单、能发完整包，且哈希对得上
  2. 学生端"版本相同就不下载"，不白跑流量
  3. 落地是**原子替换**：旧题库先改名再换，失败不留半个题库
  4. `/api/boot/progress` 的 ready 语义：教师端不在时 ready=false（出等待界面），
     超时后自动降级为单机模式（否则没有教师端的场景永远进不去）

跑：python tools/test_510_content_sync.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.content_sync import ContentSync                      # noqa: E402
from src.teacher.content_service import ContentService        # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s %s" % (name, extra))
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, extra))


def _fake_bank(root: Path, tag: str) -> Path:
    """造一个假题库：结构同真的（question.mdb + Excel/Word 素材目录）。"""
    b = root / ("假题库-" + tag)
    (b / "Exam").mkdir(parents=True, exist_ok=True)
    (b / "question.mdb").write_bytes(("mdb-" + tag).encode() * 1000)
    (b / "Exam" / "t1.docx").write_bytes(b"docx-" + tag.encode() * 500)
    return b


def test_manifest(tmp: Path):
    bank = _fake_bank(tmp, "A")
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=tmp / "cache")
    port = svc.start()
    try:
        m = svc.manifest()
        ok("manifest 有版本", bool(m.get("ok") and len(m.get("version", "")) >= 8),
           "version=%s" % m.get("version"))
        ok("manifest 报文件数", m.get("count") == 2, "count=%s" % m.get("count"))
        pkg = svc.pkg_path()
        ok("包已生成", pkg is not None and pkg.exists() and pkg.stat().st_size > 0)
        ok("包哈希与清单一致", svc._sha256_file(pkg) == m.get("sha256"))
        ok("端口在 19101 起", port >= 19101, "port=%d" % port)

        # 课中锁版本：改了题库，本堂课仍出旧版本（否则后开机的机器拿到新题、
        # 先开机的还是旧题，同一堂课两套题两套规则）
        v1 = m["version"]
        (bank / "question.mdb").write_bytes(b"changed-content")
        m2 = svc.manifest()
        ok("课中改题不影响本堂版本", m2["version"] == v1, "%s → %s" % (v1, m2["version"]))
        ok("清单一律指向钉住的那个包", svc.pkg_path() is not None)

        # 下课放开版本锁 → 新版本生效
        v3 = svc.unpin()
        ok("unpin 后版本变化", v3 != v1, "%s → %s" % (v1, v3))
        ok("unpin 后清单跟着换", svc.manifest()["version"] == v3)
    finally:
        svc.stop()


def test_sync(tmp: Path):
    bank = _fake_bank(tmp, "B")
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=tmp / "cache2")
    svc.start()
    banks_root = tmp / "题库"
    vfile = tmp / "content_version.json"
    calls = []
    cs = ContentSync(banks_root=banks_root, version_file=vfile,
                     discover=lambda: ("127.0.0.1", 19100),
                     on_reload=lambda: calls.append(1), retry_gap=0.2)
    try:
        ok("首次同步成功", cs.run_once() is True)
        st = cs.status()
        ok("状态为完成", st["phase"] == "done" and st["done"], st["phase"])
        ok("进度到 100", st["percent"] == 100)
        landed = banks_root / "假题库-B"
        ok("题库已落地", landed.is_dir() and (landed / "question.mdb").exists())
        ok("内容一致", (landed / "question.mdb").read_bytes() == (bank / "question.mdb").read_bytes())
        ok("载入回调触发", len(calls) == 1, "calls=%d" % len(calls))
        ok("版本已记录", json.loads(vfile.read_text(encoding="utf-8"))["version"] == st["remote"])

        # 第二次：版本相同，不该再下载、不该再重载
        t0 = time.time()
        calls.clear()
        ok("二次同步秒过", cs.run_once() is True)
        ok("二次不再重载", len(calls) == 0)
        ok("二次耗时 < 0.3s", (time.time() - t0) < 0.3, "%.3fs" % (time.time() - t0))

        # 下课放开版本锁 + 题库变了 → 学生端下次开机重新拉
        (bank / "question.mdb").write_bytes(b"v2-content")
        svc.unpin()
        ok("变更后再次同步", cs.run_once() is True)
        ok("落地内容已更新",
           (banks_root / "假题库-B" / "question.mdb").read_bytes() == b"v2-content")
        leftovers = [p.name for p in banks_root.iterdir() if ".old_" in p.name]
        ok("没有残留旧版本目录", leftovers == [], str(leftovers))
    finally:
        svc.stop()


def test_ready_semantics(tmp: Path):
    """boot 接口的 ready 判定：三种模式各验一次。"""
    from core import state as kstate
    from core.routers.boot import boot_progress

    bank = _fake_bank(tmp, "C")
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=tmp / "cache3")
    svc.start()
    cs = ContentSync(banks_root=tmp / "题库3", version_file=tmp / "v3.json",
                     discover=lambda: ("127.0.0.1", 19100), retry_gap=0.2)
    try:
        s = kstate.STATE
        s.mode = "student"
        s.bank_loaded = True
        s.content_sync = cs
        s.content_service = None

        # 同步还没跑：ready 必须是 false（前端出等待界面）
        r = boot_progress()
        ok("未同步时 ready=false", r["ready"] is False, "phase=%s" % (r["content"] or {}).get("phase"))

        cs.run_once()
        r = boot_progress()
        ok("同步完成后 ready=true", r["ready"] is True)

        # 教师端 / 讲题 / 离线：没有同步这回事，题库载入即可用
        s.content_sync = None
        r = boot_progress()
        ok("无同步器时 ready 跟随题库", r["ready"] is True and r["content"] is None)

        s.bank_loaded = False
        r = boot_progress()
        ok("题库没载入时 ready=false", r["ready"] is False)

        # 永远找不到教师端 → 超时后自动降级，不能卡死
        s.bank_loaded = True
        cs2 = ContentSync(banks_root=tmp / "题库4", version_file=tmp / "v4.json",
                          discover=lambda: None, retry_gap=0.05, give_up_after=0.2)
        s.content_sync = cs2
        cs2.start()
        deadline = time.time() + 5
        while time.time() < deadline and not cs2.status().get("done"):
            time.sleep(0.05)
        st = cs2.status()
        ok("超时后自动降级", st.get("done") is True and st.get("degraded") is True,
           "phase=%s msg=%s" % (st.get("phase"), st.get("message")))
        ok("降级后 ready=true", boot_progress()["ready"] is True)
        cs2.stop()
        s.content_sync = None
    finally:
        svc.stop()


def test_version_board(tmp: Path):
    """教师端看板：谁跟本堂课同版本、谁是旧题库、谁还没报。"""
    from src.teacher import db as tdb
    from src.teacher.server import TeacherServer

    tdb_path = str(tmp / "teacher.db")
    db = tdb.TeacherDB(tdb_path)
    srv = TeacherServer(tdb_path, db_obj=db)
    try:
        ok("没接版本源时是空串", srv.content_version() == "")
        d0 = srv.content_versions()
        ok("没学生时清单为空", d0["items"] == [] and d0["expected"] == "")

        srv.content_version_fn = lambda: "aaa111"
        srv._note_cver({"klass": "99班", "student": "1号机", "content_version": "aaa111"})
        srv._note_cver({"klass": "99班", "student": "2号机", "content_version": "bbb222"})
        srv._note_cver({"klass": "99班", "student": "3号机"})       # 旧版学生端不带这个字段
        # 另一个班的同名同学：不能把 99班1号机 的版本算到她头上
        srv._note_cver({"klass": "98班", "student": "1号机", "content_version": "bbb222"})
        d = srv.content_versions()
        state = {(i["klass"], i["student"]): i["state"] for i in d["items"]}
        ok("同版本记 ok", state.get(("99班", "1号机")) == "ok", str(state))
        ok("异版本记 old", state.get(("99班", "2号机")) == "old", str(state))
        ok("同名不同班分开记", state.get(("98班", "1号机")) == "old", str(state))
        ok("没报版本的不进名单", len(d["items"]) == 3, "items=%d" % len(d["items"]))
        ok("统计口径对", d["mismatch"] == 2 and d["synced"] == 1, str(d))
        ok("带时间戳", all(i["at"] > 0 for i in d["items"]))

        # 版本源暂时算不出来（内容服务还没预热完）→ 一律 unknown，
        # 绝不能因为"教师端报空"就把全班标成旧题库，那是虚警
        srv.content_version_fn = lambda: ""
        d2 = srv.content_versions()
        ok("版本未知时标 unknown", d2["unknown"] == 3 and d2["mismatch"] == 0, str(d2))
    finally:
        try:
            db.close()
        except Exception:            # noqa: BLE001
            pass


def main() -> int:
    print("=== 5.10 内容同步 ===")
    with tempfile.TemporaryDirectory(prefix="xk-510-") as d:
        tmp = Path(d)
        print("[1/4] 教师端内容服务")
        test_manifest(tmp / "a")
        print("[2/4] 学生端整包同步")
        (tmp / "b").mkdir()
        test_sync(tmp / "b")
        print("[3/3] 启动进度语义")
        (tmp / "c").mkdir()
        test_ready_semantics(tmp / "c")
        print("[4/4] 教师端版本看板")
        (tmp / "d").mkdir()
        test_version_board(tmp / "d")
    print("\n通过 %d / 失败 %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())