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
    # P0-3：19100 会话票据 / 摘要 / 合理性 / 去重
    ("19100 鉴权加固", "tools/test_auth_19100.py"),
    # 5.8.6：轮询认人（「记」与「查」同一身份；班级名/姓名差一个字也读得到星）
    ("5.8.6 轮询认人", "tools/test_poll_identity.py"),
    # 5.8.7：单题星改彩蛋制 + 课堂任务按完成比例自动结算
    ("5.8.7 加星与任务结算", "tools/test_587_settle.py"),
    # 5.8.8：经济参数/商品/羁绊内置化 + 教师端写入口锁定
    ("5.8.8 经济内置化", "tools/test_588_rules.py"),
    # 5.8.8：羁绊实证（凑齐才激活 + 蛋率/保底/碎片真的参与结算）
    ("5.8.8 羁绊实证", "tools/test_588_bonds.py"),
    # 原先游离在统一入口之外，登记后“统一回归”名副其实
    ("计时与起点", "tools/verify_timer.py"),
    ("彩蛋文案一致性", "tools/verify_eggs.py"),
    # P0-2：20 题判分金标（含 3 条真实部分得分用例）
    ("判分金标 20 题", "tools/golden_grade.py"),
    # 5.10：开机整包同步（教师端内容服务 → 学生端落地 → 启动进度语义）
    ("5.10 内容同步", "tools/test_510_content_sync.py"),
    # 5.11：题库自带评分模块的热更新（加载 / 自检 / 回退，29 项）
    ("5.11 评分判分包", "tools/test_511_judge_pkg.py"),
    # 5.11：内容包导入（预检拦截 / 旧版留档 / 替换生效，32 项）
    ("5.11 内容包导入", "tools/test_511_bank_import.py"),
    # 6.0：内容版本的人读名字（时间命名 / 稳定性 / 同分钟不撞，24 项）
    ("6.0 版本时间名", "tools/test_600_label.py"),
    # 6.1：日志导出（门禁/打包/编码）与数据清理（四类对象/恢复/裁备份，62 项）
    ("6.1 日志导出与数据清理", "tools/test_610_diag_clean.py"),
    # 6.2：讲义清单过滤"全班已改对" + 归档 seen 按班封存 + 归档文件落盘
    ("6.2 讲义清单与归档按班", "tools/test_620_handout_seen.py"),
    # 6.2.2：混班练习 + 未上课下发门禁 + 课中可切班 + 历史数据并源
    ("6.2.2 混班与下发门禁", "tools/test_622_mixed_class.py"),
    # 6.2.3：名单「未登记」逐班判定（全部班级不串同名）+ 未登记名单口径
    ("6.2.3 名单未登记名单", "tools/test_623_roster_miss.py"),
    # 6.2.5：课中学生页卡片（只签到没交卷也要出卡；切班看历史/按日期口径不串）
    ("6.2.5 学生页课中卡片", "tools/test_625_students_session.py"),
    # 6.2.6：宠物看板不锁班级时全员不截断（原 200 上限会把 523 人截掉 323）
    ("6.2.6 宠物看板全员名单", "tools/test_626_pet_usability.py"),
    # 6.3.1：学情口径纠偏（每题最后一次 / 分层单一来源 / 顽固点 / 个人报告并轨 /
    #        科目感知映射 / 模式归并 / 缓存 LRU / 窗口 / 老库迁移）
    ("6.3.1 学情诊断口径", "tools/test_diagnosis.py"),
    # 6.4.0：规则包外置（生成/装载/回退/内置兜底一致）
    ("6.4.0 规则包热更", "tools/test_620_rules.py"),
    # 6.4.1：更新包（造包/校验拒绝路径/装包落位/多版本清理/check/drop-web）
    ("6.4.1 更新包", "tools/test_620_update.py"),
    # 6.4.3：题库转储随内容包下发（学生端不带题库 → 没驱动也得能读题）
    ("6.4.3 题库转储随包", "tools/test_643_preset.py"),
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

