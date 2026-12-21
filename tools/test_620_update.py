# -*- coding: utf-8 -*-
"""6.4.1 更新包（.xkupd）回归：造包 → 校验 → 装包 → 指针/回滚/拒绝路径。

6.4.3 起多一组：程序更新只认 `.xkupd`，`.zip`（内容包）必须被拒且报错指向内容包导入。

为什么用一个"假内核"测
----------------------
真实的 `xk-core.exe` 是 30 MB，打包+解包会把回归拖成几分钟，而这里要验的是
**包的契约与落盘逻辑**（manifest 哈希、current.json 原子写、web/rules 铺开、
旧版本清理、坏包拒绝）。真内核的"能不能跑"另有 tools/stage_kernel.py 的冒烟负责。

用法：``.venv\\Scripts\\python.exe tools\\test_620_update.py``
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import update as kupd  # noqa: E402

FAILED = []


def check(label: str, cond: bool, extra: str = "") -> None:
    if cond:
        print("  OK   %s" % label)
    else:
        print("  FAIL %s %s" % (label, extra))
        FAILED.append(label)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_pkg(path: Path, version: str = "9.9.1", entries=("teacher", "student"),
             min_shell: str = "6.4.0", web: bool = True) -> Path:
    """造一个结构完整的小更新包（假内核 64 KB）。"""
    tmp = Path(tempfile.mkdtemp(prefix="xkupd-src-"))
    items = []
    for e in entries:
        f = tmp / ("kernel-%s.exe" % e)
        f.write_bytes(bytes([hashlib.sha256(e.encode()).digest()[0]]) * 65536)
        items.append((f, "kernel/%s/xk-core.exe" % e))
    if web:
        idx = tmp / "index.html"
        idx.write_text('<!doctype html><script type="module" src="./assets/a.js"></script>',
                       encoding="utf-8")
        js = tmp / "a.js"
        js.write_text("console.log(1)", encoding="utf-8")
        items += [(idx, "web/index.html"), (js, "web/assets/a.js")]
    r = tmp / "rules.py"
    r.write_text("VALUES = {'coin': 1}\n", encoding="utf-8")
    rj = tmp / ".rules.json"
    rj.write_text('{"version": "r9", "files": 2}', encoding="utf-8")
    items += [(r, "rules/rules.py"), (rj, "rules/.rules.json")]

    files = [{"path": rel, "size": p.stat().st_size, "sha256": sha(p)} for p, rel in items]
    man = {
        "schema": 1, "kind": "full", "version": version, "api_version": version,
        "min_shell": min_shell, "created_at": "2026-12-22T00:00:00",
        "entries": {e: "kernel/%s/xk-core.exe" % e for e in entries},
        "web": web, "rules": {"version": "r9", "files": 2}, "files": files,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(man, ensure_ascii=False))
        for p, rel in items:
            z.write(p, rel)
    shutil.rmtree(tmp, ignore_errors=True)
    return path


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="xkupd-test-"))
    # 用独立的 LOCALAPPDATA，别碰真实用户目录
    os.environ["LOCALAPPDATA"] = str(work / "LocalAppData")
    os.environ["XK_ENTRY"] = "teacher"
    pkg = make_pkg(work / "xk-update-9.9.1-all.xkupd")
    bank = work / "题库" / "demo"
    (bank / ".rules").mkdir(parents=True, exist_ok=True)

    print("=== 1. 校验：好包通过 ===")
    man = kupd.verify(pkg, entry="teacher")
    check("manifest.version", man["version"] == "9.9.1", man["version"])
    check("entries 取到 teacher 内核", man["_kernel_rel"] == "kernel/teacher/xk-core.exe")

    print("=== 2. 校验：缺文件/坏哈希/超龄壳 都要拒 ===")
    bad = work / "bad.xkupd"
    with zipfile.ZipFile(pkg) as src, zipfile.ZipFile(bad, "w") as dst:
        for n in src.namelist():
            if n == "web/assets/a.js":
                continue                      # 故意少一个文件
            dst.writestr(n, src.read(n))
    try:
        kupd.verify(bad, entry="teacher")
        check("缺文件被拒", False)
    except SystemExit:
        check("缺文件被拒", True)

    tampered = work / "tampered.xkupd"
    with zipfile.ZipFile(pkg) as src, zipfile.ZipFile(tampered, "w") as dst:
        for n in src.namelist():
            data = src.read(n)
            if n == "kernel/teacher/xk-core.exe":
                data = b"\x00" * len(data)    # 大小一样、内容变了
            dst.writestr(n, data)
    try:
        kupd.verify(tampered, entry="teacher")
        check("坏哈希被拒", False)
    except SystemExit as e:
        check("坏哈希被拒", "哈希不符" in str(e), str(e))

    try:
        kupd.verify(pkg, entry="teacher", shell_version="6.3.9")
        check("壳太老被拒", False)
    except SystemExit as e:
        check("壳太老被拒", "壳太老" in str(e), str(e))

    try:
        kupd.verify(pkg, entry="offline")
        check("包里没有的入口被拒", False)
    except SystemExit:
        check("包里没有的入口被拒", True)

    print("=== 3. 装包：内核/web/rules/指针 全落位 ===")
    rep = kupd.apply(pkg, entry="teacher", bank_root=bank)
    kdir = Path(os.environ["LOCALAPPDATA"]) / "XKTeacher" / "kernel"
    check("返回 ok", rep["ok"] and rep["version"] == "9.9.1")
    check("内核落到版本目录", (kdir / "9.9.1" / "xk-core.exe").is_file())
    meta = json.loads((kdir / "current.json").read_text(encoding="utf-8"))
    check("current.json 指向该版本", meta["exe"] == "9.9.1/xk-core.exe", meta["exe"])
    check("current.json 记了 sha256", len(meta.get("sha256", "")) == 64)
    check("外置界面 index.html 落地", (kdir / "web" / "index.html").is_file())
    check("外置界面 assets 落地", (kdir / "web" / "assets" / "a.js").is_file())
    check("规则写进题库 .rules",
          (bank / ".rules" / "rules.py").read_text(encoding="utf-8").startswith("VALUES"))
    check("规则版本随之更新",
          json.loads((bank / ".rules" / ".rules.json").read_text(encoding="utf-8"))["version"] == "r9")

    print("=== 4. 再来一版：旧版保留、更老的清掉、陈旧 chunk 清掉 ===")
    v2 = make_pkg(work / "xk-update-9.9.2-all.xkupd", version="9.9.2")
    kupd.apply(v2, entry="teacher", bank_root=bank)
    v3 = make_pkg(work / "xk-update-9.9.3-all.xkupd", version="9.9.3")
    kupd.apply(v3, entry="teacher", bank_root=bank)
    vers = sorted(d.name for d in kdir.iterdir()
                  if d.is_dir() and (d / "xk-core.exe").is_file())
    check("只留最近两版", vers == ["9.9.2", "9.9.3"], str(vers))
    check("指针指向最新", json.loads((kdir / "current.json").read_text(encoding="utf-8"))["version"] == "9.9.3")

    (kdir / "web" / "assets" / "stale.js").write_text("old", encoding="utf-8")
    kupd.apply(v2, entry="teacher", bank_root=bank)   # 装回 9.9.2，dist 里没有 stale.js
    check("上一版残留文件被清掉", not (kdir / "web" / "assets" / "stale.js").exists())

    print("=== 5. 干跑与撤界面 ===")
    before = json.loads((kdir / "current.json").read_text(encoding="utf-8"))["version"]
    rep = kupd.apply(v3, entry="teacher", bank_root=bank, dry_run=True)
    after = json.loads((kdir / "current.json").read_text(encoding="utf-8"))["version"]
    check("--check 不落盘", rep["dry_run"] and before == after, "%s→%s" % (before, after))
    msg = kupd.drop_web("teacher")
    check("撤外置界面", "已删除" in msg and not (kdir / "web").exists(), msg)

    print("=== 6. 学生端入口互不打架 ===")
    kupd.apply(v3, entry="student", bank_root=bank)
    skdir = Path(os.environ["LOCALAPPDATA"]) / "XKPractice" / "kernel"
    check("学生端内核独立目录", (skdir / "9.9.3" / "xk-core.exe").is_file())
    check("教师端指针没被改",
          json.loads((kdir / "current.json").read_text(encoding="utf-8"))["exe"].startswith("9.9.2"))

    print("=== 7. 界面入口（6.4.2 的四个接口，直接调路由函数） ===")
    import asyncio

    from fastapi import HTTPException

    from core import state as kstate
    from core.routers import system_update as su

    kstate.STATE.mode = "teacher"      # 只有教师端 / 讲题端能装包
    # ★ 必须把题库目录钉到临时目录：apply 会把规则写进"当前题库"，不钉的话
    #   跑一次回归就会把测试规则（r9）写进老师真实题库（6.4.2 真踩过）。
    su._bank_root = lambda: bank
    st = su.update_status()["data"]
    check("status 报运行版本", bool(st.get("running")), str(st.get("running")))
    check("status 报已装外置 9.9.2", st.get("external") == "9.9.2", str(st.get("external")))
    check("status 认为待重启", st.get("pending") is True)
    check("status 带发布目录", st.get("update_dir", "").endswith("update"), st.get("update_dir", ""))

    ins = su.update_inspect(su._PkgIn(path=str(v3)))["data"]
    check("inspect 认得 9.9.3", ins["version"] == "9.9.3" and ins["files"] > 0, str(ins["version"]))
    check("inspect 报界面文件数", ins["web_files"] == 2, str(ins["web_files"]))
    check("inspect 报最低壳版本", ins["min_shell"] == "6.4.0", str(ins["min_shell"]))

    html = work / "不是更新包.html"
    html.write_text("<html></html>", encoding="utf-8")
    try:
        su.update_inspect(su._PkgIn(path=str(html)))
        check("非 .xkupd 被拒", False)
    except HTTPException as e:
        check("非 .xkupd 被拒", e.status_code == 400, str(e.status_code))

    # 6.4.3：后缀就是契约。.zip 是内容包（换题库/评分），程序更新只认 .xkupd；
    # 报错必须把老师送到正确的地方去，不能只说"不是更新包"。
    zippkg = work / "内容包-6.4.2.zip"
    zippkg.write_bytes(b"PK\x05\x06" + b"\x00" * 18)   # 空 zip，内容无所谓，只看后缀
    try:
        su.update_inspect(su._PkgIn(path=str(zippkg)))
        check(".zip 在程序更新里被拒", False)
    except HTTPException as e:
        detail = str(e.detail)
        check(".zip 在程序更新里被拒", e.status_code == 400, str(e.status_code))
        check(".zip 的报错指向内容包导入", "内容包" in detail and "内容包导入" in detail, detail[:40])

    with zipfile.ZipFile(zippkg, "w") as _z:                # 真装得下的合法 zip 也不行
        _z.writestr("manifest.json", b"{}")
    try:
        su.update_inspect(su._PkgIn(path=str(zippkg)))
        check("合法 zip 也进不了程序更新", False)
    except HTTPException as e:
        check("合法 zip 也进不了程序更新", e.status_code == 400, str(e.status_code))

    try:
        su.update_inspect(su._PkgIn(path=str(tampered)))
        check("坏包在界面上也被拒", False)
    except HTTPException as e:
        check("坏包在界面上也被拒", e.status_code == 400)

    applied = asyncio.run(su.update_apply(su._PkgIn(path=str(v3))))["data"]
    check("apply 装上 9.9.3", applied["version"] == "9.9.3", str(applied["version"]))
    check("apply 提示要重启", applied["need_restart"] is True)
    check("apply 后指针指向 9.9.3",
          json.loads((kdir / "current.json").read_text(encoding="utf-8"))["version"] == "9.9.3")

    kstate.STATE.mode = "student"
    try:
        asyncio.run(su.update_apply(su._PkgIn(path=str(v3))))
        check("学生端不许手动装包", False)
    except HTTPException as e:
        check("学生端不许手动装包", e.status_code == 403, str(e.status_code))
    kstate.STATE.mode = "teacher"

    r = su.update_reset(su._ResetIn(what="all"))["data"]
    check("回退删掉指针", not (kdir / "current.json").exists())
    check("回退删掉外置界面", not (kdir / "web").exists())
    check("回退给出人话", any("current.json" in x for x in r["done"]), str(r["done"]))

    shutil.rmtree(work, ignore_errors=True)
    print()
    if FAILED:
        print("FAILED %d 项：%s" % (len(FAILED), ", ".join(FAILED)))
        return 1
    print("ALL OK (update 6.4.3: 造包/校验/装包/清理/干跑/撤界面/双入口/界面四接口/只认 xkupd)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
