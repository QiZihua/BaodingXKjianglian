# -*- coding: utf-8 -*-
"""6.0 内容版本「时间名字」：让老师一眼看出哪份新哪份旧。

指纹（41ddfb76）是给学生端比对用的，老师看两个 8 位十六进制分不出新旧。
这一套守的就是名字这一层：

  1. 有名字、格式是 MM-DD HH:MM，而且跟指纹并存（指纹一个字节都不能动）
  2. 同一份内容反复取清单 / 反复重新生成，名字不变
  3. 真改了内容，名字更新，旧名字留在 old_label 里给「更新总结」对照
  4. 同一分钟内换两次，名字自动补到秒，不会两个版本显示成同一个名字
  5. 学生端落盘、读回、上报走的是同一套名字

跑：python tools/test_600_label.py
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.content_sync import ContentSync                         # noqa: E402
from src.teacher.content_service import ContentService            # noqa: E402

PASS = 0
FAIL = 0
PAT = re.compile(r"^\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?$")


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s %s" % (name, extra))
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, extra))


def _fake_bank(root: Path, tag: str) -> Path:
    b = root / ("假题库-" + tag)
    (b / "Exam").mkdir(parents=True, exist_ok=True)
    (b / "question.mdb").write_bytes(("mdb-" + tag).encode() * 500)
    (b / "Exam" / "t1.docx").write_bytes(b"docx-" + tag.encode() * 200)
    return b


# --------------------------------------------------------------- 教师端：名字
def test_name(tmp: Path):
    print("\n一、内容服务给出的版本名")
    bank = _fake_bank(tmp, "A")
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=tmp / "cache")

    m1 = svc.manifest()
    ok("清单带名字", bool(m1.get("label")), "label=%s" % m1.get("label"))
    ok("名字是时间格式", bool(PAT.match(str(m1.get("label") or ""))))
    ok("指纹还在", len(str(m1.get("version") or "")) >= 8,
       "version=%s" % m1.get("version"))

    m2 = svc.manifest()
    ok("再取一次名字不变", m2.get("label") == m1.get("label"))

    r = svc.rebuild()
    ok("内容没动，重新生成后名字不变",
       r["info"].get("label") == m1.get("label"),
       "%s -> %s" % (m1.get("label"), r["info"].get("label")))
    ok("更新总结里新名字一致", r["diff"].get("new_label") == m1.get("label"))

    info = svc.info()
    ok("info 也带名字", info.get("label") == m1.get("label"))
    ok("info 的名字与指纹配套",
       info.get("version") == m1.get("version"),
       "%s / %s" % (info.get("version"), info.get("label")))

    # 真改内容
    (bank / "Exam" / "t1.docx").write_bytes(b"changed" * 999)
    r2 = svc.rebuild()
    ok("改了内容指纹就变", r2["info"].get("version") != m1.get("version"))
    ok("改了内容名字跟着变", r2["info"].get("label") != m1.get("label"),
       "%s -> %s" % (m1.get("label"), r2["info"].get("label")))
    ok("旧名字留给更新总结", r2["diff"].get("old_label") == m1.get("label"))
    ok("新名字仍是时间格式",
       bool(PAT.match(str(r2["diff"].get("new_label") or ""))))

    # 名字映射落盘
    f = Path(tmp) / "content_labels.json"
    ok("名字映射已落盘", f.is_file(), str(f))
    obj = json.loads(f.read_text(encoding="utf-8"))
    ok("映射里两个版本都在", len(obj) >= 2, "共 %d 条" % len(obj))


def test_same_minute(tmp: Path):
    print("\n二、同一分钟内换两次，名字不能撞")
    bank = _fake_bank(tmp, "B")
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=tmp / "cache2")
    m1 = svc.manifest()
    (bank / "Exam" / "t1.docx").write_bytes(b"v2" * 800)
    r = svc.rebuild()
    ok("两个版本共存", r["info"].get("version") != m1.get("version"))
    ok("名字不同（必要时补到秒）",
       r["info"].get("label") != m1.get("label"),
       "%s vs %s" % (m1.get("label"), r["info"].get("label")))
    ok("名字唯一", len({m1.get("label"), r["info"].get("label")}) == 2)


def test_label_cap(tmp: Path):
    print("\n三、名字映射不会无限长")
    bank = _fake_bank(tmp, "C")
    svc = ContentService(bank_dir_provider=lambda: bank, cache_dir=tmp / "cache3")
    svc.manifest()                    # 先落一次，把文件建起来
    # 直接喂 45 个不同指纹，看裁剪是不是真的发生（走打包太慢，也测不到这条）
    for i in range(45):
        svc._label_of("ver%040d" % i)
    f = svc._label_file()
    obj = json.loads(f.read_text(encoding="utf-8"))
    ok("最多留 40 条", len(obj) <= 40, "实际 %d 条" % len(obj))
    ok("最近的那条还在", "ver%040d" % 44 in obj)


# --------------------------------------------------------------- 学生端：名字
def test_student(tmp: Path):
    print("\n四、学生端落盘与读回")
    vf = tmp / "content_version.json"
    sync = ContentSync(banks_root=tmp / "banks", version_file=vf)

    st = sync.status()
    ok("状态里有本机名字字段", "label" in st and "remote_label" in st)

    sync._write_local_version("abcdef1234567890", "题库甲", "12-17 17:03")
    ok("写盘带上名字", sync._read_local_label() == "12-17 17:03")
    ok("指纹仍在", sync._read_local_version() == "abcdef1234567890")
    obj = json.loads(vf.read_text(encoding="utf-8"))
    ok("名字与指纹一起落盘",
       obj.get("label") == "12-17 17:03" and obj.get("version") == "abcdef1234567890")

    sync._write_local_version("1111222233334444", "题库乙")
    ok("不给名字时不炸（老调用方兼容）", sync._read_local_label() == "")


def main():
    tmp_root = Path(tempfile.mkdtemp(prefix="xk-label-"))
    test_name(tmp_root / "a")
    test_same_minute(tmp_root / "b")
    test_label_cap(tmp_root / "c")
    test_student(tmp_root / "d")

    print("\n%d 项通过，%d 项失败" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())