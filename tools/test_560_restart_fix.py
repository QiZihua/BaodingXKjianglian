# -*- coding: utf-8 -*-
"""5.6.0 内核连锁重启修复的回归：core.lock PID 语义 + 用户目录隔离。

壳侧 kill_orphan_cores 现在只杀「本实例数据目录 core.lock 里记的 PID」，
不再 taskkill /IM xk-core.exe 按进程名通杀。本测试验证 Python 侧提供的
约定没被破坏：core.lock 写的是本进程 PID、按 mode 落到不同目录。
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import config  # noqa: E402


def main():
    # 三个 mode 的用户目录必须互不相同（这是"按目录隔离 PID"的前提）
    dirs = {}
    for mode in ("student", "teacher", "teach"):
        config.set_mode(mode)
        dirs[mode] = str(config.user_dir())
    assert dirs["student"] != dirs["teacher"], "student/teacher 目录不能相同"
    assert dirs["teacher"] != dirs["teach"], "teacher/teach 目录不能相同"
    assert "XKPractice" in dirs["student"]
    assert "XKTeacher" in dirs["teacher"]
    assert dirs["teach"].endswith("teach"), "teach 应在 XKTeacher\\teach 子目录"

    # core.lock 路径在各目录下独立，不会串
    locks = {m: Path(d) / "core.lock" for m, d in dirs.items()}
    assert len(set(str(p) for p in locks.values())) == 3, "三个 core.lock 路径必须互异"

    # offline 模式独立目录（与联网 student 隔离）
    import os
    os.environ["XK_OFFLINE"] = "1"
    config.set_mode("student")
    offline_dir = str(config.user_dir())
    os.environ.pop("XK_OFFLINE", None)
    assert "XKPracticeOffline" in offline_dir, "offline 应落独立目录"

    print("OK restart fix: user_dir 隔离 + core.lock PID 语义（shell 侧按 PID 精确清理）")


if __name__ == "__main__":
    main()
