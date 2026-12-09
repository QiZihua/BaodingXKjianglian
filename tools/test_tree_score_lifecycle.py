# -*- coding: utf-8 -*-
"""题目树成绩列回归：远程重置清空、重新评分更新。"""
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
from core.services import remote_exam  # noqa: E402


def main():
    qid = 610001
    store.save(qid, "win", 8, 10, {"failed_ops": ["copy"]})
    assert store.best_scores().get(qid) == 0.8

    # 远程重置必须清掉本机成绩：题目树百分比消失
    with patch.object(remote_exam.bridge, "reset_asset_impl", return_value={"ok": True}):
        out = remote_exam.reset_question(qid)
    assert out["cleared"] >= 1
    assert store.best_scores().get(qid) is None

    # 重新提交评分写入新结果：题目树按新分数显示
    remote_exam._save_local_record(
        qid, {"type": "win", "title": "测试"},
        {"subject": "win", "got": 10, "total": 10, "seconds": 42})
    assert store.best_scores().get(qid) == 1.0

    # 再重置、再提交低分：新结果必须覆盖旧结果，不被历史最高值卡住
    with patch.object(remote_exam.bridge, "reset_asset_impl", return_value={"ok": True}):
        remote_exam.reset_question(qid)
    assert store.best_scores().get(qid) is None
    remote_exam._save_local_record(
        qid, {"type": "win", "title": "测试"},
        {"subject": "win", "got": 8, "total": 10, "seconds": 55})
    assert store.best_scores().get(qid) == 0.8

    # 冻结内核无构建期 env 时，显示版本不能停在旧的 5.2.0
    assert kstate.API_VERSION == PRODUCT_VERSION
    print("OK tree score lifecycle + displayed version")


if __name__ == "__main__":
    main()
