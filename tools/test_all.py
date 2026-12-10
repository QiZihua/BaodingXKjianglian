# -*- coding: utf-8 -*-
"""统一回归入口（P1-5）。

用法：
    .venv\\Scripts\\python.exe tools\\test_all.py        # 后端核心回归
    .venv\\Scripts\\python.exe tools\\test_all.py --ui   # 再加教师端表单 UI smoke

新增脚本时只需往下面的 SUITES 里登记，check-env.ps1 / 打包前统一跑这一条。
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SUITES = [
    ("API 契约", "tools/test_api_contracts.py"),
    ("上课生命周期", "tools/test_session_preflight.py"),
    ("TeacherDB 分域", "tools/test_db_facade.py"),
    ("座位口径 P2-2", "tools/test_seat_source.py"),
    ("宠物系统 5.3.10", "tools/test_pets.py"),
    ("数据源维护 5.3.10", "tools/test_data_maintenance.py"),
    ("积分完整性 5.3.10", "tools/test_points_integrity.py"),
    ("题目树成绩生命周期", "tools/test_tree_score_lifecycle.py"),
    ("身份与宠物持久化", "tools/test_identity_persistence.py"),
    # 5.6.0：课堂任务 / 碎片商店 / 宠物羁绊（数据层、接口层、TCP op 分发）+ 内核重启修复
    ("5.6.0 三功能数据层", "tools/test_560_features.py"),
    ("5.6.0 三功能接口", "tools/test_560_api.py"),
    ("5.6.0 学生端 op 分发", "tools/test_560_op.py"),
    ("5.6.0 内核重启修复", "tools/test_560_restart_fix.py"),
]
UI_SUITES = [
    ("上课弹窗 UI", "tmp-ui/test_forms.py"),
]


def run(name: str, rel: str) -> bool:
    script = ROOT / rel
    print("\n=== %s ===" % name)
    proc = subprocess.run([sys.executable, str(script)], cwd=ROOT)
    return proc.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ui", action="store_true", help="追加教师端 CDP UI 冒烟")
    args = ap.parse_args()

    suites = list(SUITES) + (UI_SUITES if args.ui else [])
    failed = [name for name, rel in suites if not run(name, rel)]
    if failed:
        print("\nFAILED: " + ", ".join(failed))
        return 1
    print("\nALL OK (%d suites)" % len(suites))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
