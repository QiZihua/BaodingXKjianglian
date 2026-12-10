# -*- coding: utf-8 -*-
"""题目树成绩列回归：本地重置清空、重新评分更新。

★ 5.4.0：判分与重置都回到学生端本机（core.services.exam），
  不再走 core.services.remote_exam（已删除）。断言内容与原测试一致：
  「重置后题目树百分比消失、重新评分后按新分数显示，不被历史最高值卡住」。
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="xk-tree-lifecycle-")

from src import store  # noqa: E402
from src.version import VERSION as PRODUCT_VERSION  # noqa: E402
from core import state as kstate  # noqa: E402
from core.services import exam as svc  # noqa: E402
from src import deploy  # noqa: E402

FAKE_Q = {"id": 610001, "type": "win", "title": "测试", "qtype": "win"}


def _local_reset(qid: int) -> dict:
    """跑本地重置，但绕开真实文件操作（测试机不该动练习盘）。"""
    with patch.object(svc, "_q", return_value=FAKE_Q), \
            patch.object(deploy, "reset", return_value={"ok": True}):
        return svc.reset_question(qid)


def main():
    qid = 610001
    store.save(qid, "win", 8, 10, {"failed_ops": ["copy"]})
    assert store.best_scores().get(qid) == 0.8

    # 本地重置必须清掉本机成绩：题目树百分比消失
    out = _local_reset(qid)
    assert out["cleared"] >= 1, out
    assert store.best_scores().get(qid) is None

    # 重新评分写入新结果：题目树按新分数显示
    store.save(qid, "win", 10, 10, {"failed_ops": []})
    assert store.best_scores().get(qid) == 1.0

    # 再重置、再提交低分：新结果必须覆盖旧结果，不被历史最高值卡住
    out = _local_reset(qid)
    assert out["cleared"] >= 1, out
    assert store.best_scores().get(qid) is None
    store.save(qid, "win", 8, 10, {"failed_ops": ["copy"]})
    assert store.best_scores().get(qid) == 0.8

    # 冻结内核无构建期 env 时，显示版本不能停在旧的 5.2.0
    assert kstate.API_VERSION == PRODUCT_VERSION
    print("OK tree score lifecycle + displayed version")


if __name__ == "__main__":
    main()
