# -*- coding: utf-8 -*-
"""契约回归：路由输出必须能被 Pydantic 响应模型校验通过。

不依赖 httpx/TestClient；直接校验路由函数返回值，避免为测试引入新依赖。
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.routers import assign as assign_router  # noqa: E402
from core.routers import teacher as teacher_router  # noqa: E402
from core.schemas import (  # noqa: E402
    AssignStateOk,
    GradeReportData,
    GradeReportOk,
    SessionPreflightOk,
    TeacherDashboardOk,
    TeacherStudentsOk,
)
from src.teacher.db import TeacherDB  # noqa: E402


def main():
    root = Path(tempfile.mkdtemp(prefix="xk-contract-"))
    teacher_router._DB = TeacherDB(str(root / "teacher.db"))

    TeacherStudentsOk.model_validate(teacher_router.students())
    SessionPreflightOk.model_validate(teacher_router.session_preflight("26", "1-53"))
    AssignStateOk.model_validate(assign_router.assign_get())
    TeacherDashboardOk.model_validate(teacher_router.dashboard())

    # 判分报告字段较多，至少保证契约模型能容纳真实 report_dict 的核心结构
    sample = GradeReportData(
        qid=301001, subject="word", total=10, got=8, percent=80,
        steps=[{"desc": "字体", "score": 10, "got": 8, "sub": 1,
                "subText": "第一小题", "checks": [
                    {"ok": True, "op": "font", "label": "宋体", "expect": "宋体",
                     "actual": "宋体", "pnt": 8, "sub": 1, "group": -1,
                     "subText": "第一小题"}]}],
        unimplemented=[{"op": "tab", "count": 1}],
    ).model_dump()
    GradeReportOk.model_validate({"ok": True, "data": sample})
    print("API CONTRACTS OK")


if __name__ == "__main__":
    main()
