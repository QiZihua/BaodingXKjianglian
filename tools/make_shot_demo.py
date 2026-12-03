# -*- coding: utf-8 -*-
"""造一套「宣传用」演示数据，写进**临时** LOCALAPPDATA 下的教师库。

绝不碰真实数据：调用方必须把 LOCALAPPDATA 指到临时目录再运行本脚本，
src.teacher.paths 会据此把 teacher.db 建在那个临时目录里。
"""
import json
import os
import random
import sys
import time
import pathlib

REPO = r"E:\信考操作练习软件\信考操作练习软件"
sys.path.insert(0, REPO)

from src import bank                      # noqa: E402
from src.teacher import paths             # noqa: E402
from src.teacher.db import TeacherDB      # noqa: E402

random.seed(20261104)

CLASSES = {
    "八年级(1)班": ["张明", "李思远", "王雨桐", "赵子涵", "刘思彤", "陈嘉懿",
                    "杨博文", "黄若曦", "周天佑", "吴佳怡", "徐皓轩", "孙梦琪",
                    "马晨曦", "朱一诺"],
    "八年级(2)班": ["胡俊熙", "林可欣", "何雨泽", "郭雨萱", "高子涵", "罗一鸣",
                    "郑欣怡", "梁宇轩", "谢雨欣", "唐嘉言", "韩沛霖", "邓可为"],
}

# 每个科目配一组"看起来真实"的考点名（错题页会按这些聚合）
OPS = {
    "word": ["字体设置", "段落缩进", "行距设置", "页边距", "项目符号", "插入表格"],
    "excel": ["公式计算", "单元格格式", "排序筛选", "图表插入", "条件格式"],
    "ppt": ["切换效果", "动画设置", "母版修改", "插入音频"],
    "win": ["文件重命名", "文件夹新建", "快捷方式", "属性设置"],
    "net": ["网页保存", "邮件发送"],
}


def pick_questions():
    """从真实题库里挑 10 道操作题：Word 3 / Excel 3 / PPT 2 / Windows 2。"""
    bank.autoload()
    data = bank.load_all()
    plan = {"word": 3, "excel": 3, "ppt": 2, "win": 2}
    out = []
    for subj, n in plan.items():
        items = [q for q in data.get(subj) or [] if q.get("stem")]
        random.shuffle(items)
        for q in items[:n]:
            stem = " ".join(str(q.get("stem") or "").split())
            title = stem[:26] + ("…" if len(stem) > 26 else "")
            out.append({
                "id": int(q.get("id")),
                "subject": subj,
                "title": title,
                "total": float(q.get("pnt") or 10),
            })
    return out


def main():
    assert "xkdemo" in os.environ.get("LOCALAPPDATA", ""), \
        "LOCALAPPDATA 必须指向临时目录 xkdemo（拒绝写真实数据）"
    db_file = paths.db_path()
    print("教师库:", db_file)
    if db_file.exists():
        db_file.unlink()
    db = TeacherDB(db_file)

    qs = pick_questions()
    print("题目:", ", ".join("%s#%s" % (q["subject"], q["id"]) for q in qs))

    now = int(time.time())
    n = 0
    for klass, names in CLASSES.items():
        for name in names:
            # 每人做 4~6 道，成绩整体偏好（宣传图别一片红）
            picked = random.sample(qs, random.randint(4, 6))
            for q in picked:
                total = q["total"]
                ratio = random.choice([1.0, 1.0, 0.9, 0.8, 0.8, 0.7, 0.6, 0.5])
                score = round(total * ratio, 1)
                ok = ratio >= 0.999
                fails = []
                if not ok:
                    ops = OPS.get(q["subject"], ["操作步骤"])
                    for op in random.sample(ops, random.randint(1, min(3, len(ops)))):
                        fails.append({
                            "op": op, "label": op,
                            "sub": random.randint(0, 2),
                            "sub_text": "",
                        })
                msg = {
                    "klass": klass,
                    "student": name,
                    "host": "PC-%02d" % random.randint(1, 40),
                    "qid": q["id"],
                    "subject": q["subject"],
                    "score": score,
                    "total": total,
                    "seconds": random.randint(180, 900),
                    "failed_ops": [f["op"] for f in fails],
                    "failed_items": fails,
                    "qtitle": q["title"],
                    "ts": now - random.randint(300, 7200),
                }
                db.add(msg, ip="192.168.1.%d" % random.randint(20, 60))
                n += 1

    # 在线状态：六成在线（last_seen 刚刷新），其余挂在 40 分钟前
    with db._lock:
        for klass, names in CLASSES.items():
            for i, name in enumerate(names):
                last = now - (30 if i % 5 != 4 else 2400)
                db.con.execute(
                    "UPDATE seen SET last_seen=? WHERE student=? AND klass=?",
                    (last, name, klass))
        db.con.commit()

    print("已写入 %d 条成绩，%d 个班 %d 名学生" % (
        n, len(CLASSES), sum(len(v) for v in CLASSES.values())))
    print("班级:", db.classes() if hasattr(db, "classes") else "?")


if __name__ == "__main__":
    main()
