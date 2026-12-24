# -*- coding: utf-8 -*-
"""7.0 自带内容（自包含）：双端各自带齐全套内容，不再有分发链路。

为什么单独一组回归
------------------
6.4.x 的内容分发分三层：19101 内容服务（题库/评分/规则整包下发）、
5.10/5.11 热更（题库包、判分包、规则包）、6.4.x 内核与 ``/ui`` 外置更新包。
7.0 按用户决定**全部删掉**：换题库 / 换内核 = 重装双端同批安装包。

删掉功能比加上功能更容易"删一半"：路由还挂着、字段还在读、打包还少带题库，
界面看着正常、装到机房才炸。本组就是钉住这件事：

  1. 路由层：不剩任何 ``content`` / ``update`` 相关的 API，``/ui`` 静态挂载也没了。
  2. 模块层：那几个模块文件确实不存在了（不是留着没人 import）。
  3. 接口形状：``/health`` 只有 bank 一块；``/boot`` 的 ready 只看题库。
  4. 内容自带：``pack-conf.cjs`` 三个入口都打题库（没有 NEEDS_BANK 开关）；
     ``src/version.py`` 与教师端文案不再承诺"开机从教师端取题"。
  5. 内核字段：``reporter.content_version()`` 恒空串（6.x 客户端的 ack 兜底）。

用法：``.venv\\Scripts\\python.exe tools\\test_700_selfcontained.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILED: list[str] = []


def check(name: str, ok, detail: str = "") -> None:
    if ok:
        print("  OK   %s %s" % (name, detail))
    else:
        print("  FAIL %s %s" % (name, detail))
        FAILED.append(name)


def test_no_content_routes() -> None:
    from core.app import create_app

    app = create_app()
    paths = [getattr(r, "path", "") for r in app.routes]
    bad = [p for p in paths
           if "/content" in p or p.startswith("/ui") or "system_update" in p]
    check("没有 content/update/ui 路由", not bad, str(bad))
    n = len([r for r in app.routes if getattr(r, "methods", None)])
    # ★ 7.2.1：151 —— 7.0 删分发后是 148，之后加了 /roster/clear（一键清空名单）、
    #   /data/rows、/diagnosis/identity 三条业务路由。这个守卫是防"分发链路
    #   又悄悄长回来"，不是禁止正常业务增长，所以按真实业务路由数上调。
    # ★ 7.2.2：153 —— 7.2.2 加 /data/health（开机自检）、/data/backups/restore（从备份恢复）两条
    #   数据防呆路由。同样是正常业务增长按真实路由数上调；分发链路一条都不许回来。
    check("路由数已控制在 153 以内（删分发后 148 + 业务 5 条 = 153）", n <= 153, str(n))
    check("/api/records/wrong 在册", "/api/records/wrong" in paths)
    check("/api/bank/reload 仍在册", "/api/bank/reload" in paths)


def test_modules_gone() -> None:
    gone = [
        "core/routers/system_update.py",
        "core/update.py",
        "src/teacher/content_service.py",
        "src/content_sync.py",
        "src/app_update_sync.py",
        "src/content_crypto.py",
        "src/judge_pkg.py",
        "src/rules_pkg.py",
        "src/teacher/bank_import.py",
        "tools/pack_update.py",
        "tools/stage_kernel.py",
        "tools/pack_rules.py",
    ]
    left = [p for p in gone if (ROOT / p).exists()]
    check("分发相关模块文件已删除", not left, str(left))


def test_boot_and_health_shape() -> None:
    import inspect

    from core.routers import boot as boot_mod
    from core.routers import health as health_mod
    from core.schemas import HealthData

    src = inspect.getsource(boot_mod)
    check("boot 不再返回 content 块", "content" not in src)
    check("boot ready 只看题库", "bank_loaded" in src)

    data = health_mod.health()["data"]
    for field in ("rules", "update", "kernel_source"):
        check("health 响应无 %s 字段" % field, field not in data)
    check("HealthData 无 rules/content 字段",
          not any(f in HealthData.model_fields for f in ("rules", "update", "kernel_source")))


def test_shell_is_self_contained() -> None:
    conf = (ROOT / "desktop/pack-conf.cjs").read_text(encoding="utf-8")
    check("pack-conf 没有 NEEDS_BANK 开关", "NEEDS_BANK" not in conf)
    check("pack-conf 注释写明三端都带题库", "三个入口都带题库" in conf)

    lib = (ROOT / "desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    for name in ("kernel_dir(", "resolve_external_kernel", "external_web_dir",
                 "pick_update_pkg", "relaunch_app", "XK_KERNEL_SOURCE"):
        check("lib.rs 已删 %s" % name, name not in lib)
    check("lib.rs 只剩打包资源界面", 'WebviewUrl::App("index.html".into())' in lib)


def test_copy_no_longer_promises_fetch() -> None:
    from src import version as stu_ver
    from src.teacher import version as tch_ver

    usage = stu_ver.USAGE_NOTE
    check("学生端文案：题库随包自带", "随安装包自带" in usage)
    check("学生端文案不再说开机取题库", "开机就从教师端取" not in usage)

    tusage = tch_ver.USAGE_NOTE
    check("教师端文案不再提内容端口", "19101" not in tusage)
    check("教师端文案不再提题库分发", "题库分发" not in tusage)


def test_kernel_content_version_is_blank() -> None:
    from src import reporter

    check("reporter.content_version 恒空串", reporter.content_version() == "")


def main() -> int:
    print("7.0 自带内容（自包含）")
    test_no_content_routes()
    test_modules_gone()
    test_boot_and_health_shape()
    test_shell_is_self_contained()
    test_copy_no_longer_promises_fetch()
    test_kernel_content_version_is_blank()
    if FAILED:
        print("\nFAILED: %s" % ", ".join(FAILED))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
