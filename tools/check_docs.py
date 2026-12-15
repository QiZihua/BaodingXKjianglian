# -*- coding: utf-8 -*-
"""文档真源校验（P0-1）：版本号 / 表数 / 套件数 / 路由数。

从**代码**抽取事实，再与 README、开发手册、使用说明里的「当前口径」比对；
不一致就列出来并以退出码 1 结束。挂进 check-env.ps1 与打包前流程。

只校验带明确「当前」标记的语句；历史段落里的旧数字（例如 ADR 的验证基线）
是有意保留的存档，不参与比对。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8-sig", errors="replace")


def code_facts():
    version = re.search(r'^VERSION\s*=\s*"([^"]+)"',
                        read("src/version.py"), re.M)
    teacher_ver = re.search(r'^TEACHER_VERSION\s*=\s*"([^"]+)"',
                            read("src/teacher/version.py"), re.M)
    match_ver = re.search(r'^MATCH_STUDENT_VERSION\s*=\s*"([^"]+)"',
                          read("src/teacher/version.py"), re.M)
    schema = read("src/teacher/db_parts/base.py")
    tables = len(re.findall(
        r"CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+", schema, re.I))
    routes = 0
    for p in (ROOT / "core" / "routers").rglob("*.py"):
        routes += len(re.findall(
            r"@router\.(?:get|post|put|patch|delete)\s*\(",
            p.read_text(encoding="utf-8", errors="replace")))
    suites = len(re.findall(r'^\s*\("[^"]+",\s*"tools/',
                            read("tools/test_all.py"), re.M))
    return {
        "version": version.group(1) if version else "?",
        "teacher_version": teacher_ver.group(1) if teacher_ver else "?",
        "match_version": match_ver.group(1) if match_ver else "?",
        "tables": tables,
        "routes": routes,
        "suites": suites,
    }


# (文件, 正则, 代码里的键, 说明)
CHECKS = [
    ("README.md", r"^# 信考讲练 (\d+\.\d+\.\d+)（当前版本）",
     "version", "README 标题版本"),
    ("docs/开发手册.md", r"^# 信考讲练 · 开发手册（(\d+\.\d+\.\d+)）",
     "version", "手册标题版本"),
    ("docs/开发手册.md", r"当前均 \*\*(\d+\.\d+\.\d+)\*\*",
     "version", "手册版本真源段"),
    ("docs/开发手册.md", r"双端产品 (\d+\.\d+\.\d+)",
     "version", "手册产品线版本"),
    ("docs/开发手册.md", r"当前配套版本：双端 \*\*(\d+\.\d+\.\d+)\*\*",
     "version", "手册附录 A 当前版本"),
    ("信考讲练使用说明.txt", r"适用版本 v(\d+\.\d+\.\d+)",
     "version", "使用说明适用版本"),
    ("信考讲练使用说明.txt", r"本版同为 v(\d+\.\d+\.\d+)",
     "version", "使用说明两端版本"),
    ("docs/开发手册.md", r"teacher\.db（(\d+) 张表）",
     "tables", "手册 teacher.db 表数"),
    ("docs/开发手册.md", r"\*\*当前 (\d+) 套\*\*",
     "suites", "手册 §6.5 套件数"),
    ("docs/开发手册.md", r"当前 (\d+) 套全过",
     "suites", "手册 §9.1 套件数"),
    ("docs/开发手册.md", r"可装配 (\d+) 条路由装饰器",
     "routes", "手册路由数"),
]


def main():
    facts = code_facts()
    print("代码事实：版本 %s / 教师端 %s / teacher.db %d 张表 / "
          "路由 %d / 回归 %d 套" %
          (facts["version"], facts["teacher_version"], facts["tables"],
           facts["routes"], facts["suites"]))
    errors = []
    cache = {}
    for rel, pattern, key, label in CHECKS:
        if rel not in cache:
            cache[rel] = read(rel)
        m = re.search(pattern, cache[rel], re.M)
        if not m:
            errors.append("%s：找不到当前口径（%s）" % (label, pattern))
        elif m.group(1) != str(facts[key]):
            errors.append("%s：文档写 %s，代码是 %s" %
                          (label, m.group(1), facts[key]))
    if facts["version"] != facts["teacher_version"]:
        errors.append("两端版本常量不一致：%s / %s" %
                      (facts["version"], facts["teacher_version"]))
    if facts["version"] != facts["match_version"]:
        errors.append("教师端配套版本常量不一致：%s / %s" %
                      (facts["version"], facts["match_version"]))
    if errors:
        for e in errors:
            print("  FAIL " + e)
        return 1
    print("文档口径全绿（%d 项）" % len(CHECKS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
