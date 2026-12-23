# -*- coding: utf-8 -*-
"""操作提示「人工校对」工具的本地服务（网页版，直接改 hints.json）。

为什么要有服务端：`hints.json` 在 `题库/` 里（题库正本，动手改的是真文件），
浏览器 `file://` 页面既读不到也写不回。所以起一个只绑 127.0.0.1 的小服务：
页面读 `/api/data`，改完点保存 `POST /api/save`，服务端做三件事——

1. **备份**：`题库/…/hints.json` 复制到 `output/_提示备份/hints-<时间戳>.json`（只留最近 30 份）；
2. **落盘**：把改过的 `path_hint / target / sub` 写回 `hints.json`（先写 `.tmp` 再替换，避免半截文件）；
3. **留痕**：`tools/hints_manual.json` 记「谁改成了什么、改之前是什么、校对状态」，
   git 能看见、重跑 `fix_hints_2010.py` 后可用 `tools/apply_hints_manual.py` 复原人手改动。

数据一律取运行态（`tools/hint_review_data.build()`，含 rule_patch），所以点数、rid
与判分链路完全一致，不会出现"磁盘表少一行"的假警报。

用法：
  .venv\\Scripts\\python.exe tools\\hint_editor_server.py            # 默认 127.0.0.1:8899
  .venv\\Scripts\\python.exe tools\\hint_editor_server.py --port 8901
浏览器打开服务打印的地址即可；Ctrl+C 结束。
"""
from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "题库" / "2026保定信息技术全抽题库"
HINTS = BANK / "hints.json"
MANUAL = ROOT / "tools" / "hints_manual.json"
PAGE = ROOT / "output" / "提示校对工具.html"
BACKUP_DIR = ROOT / "output" / "_提示备份"
LOCK = threading.Lock()

sys.path.insert(0, str(ROOT))


# --------------------------------------------------------------------- 数据
def load_payload() -> dict:
    """每次请求现算：题库小（73 题），省掉缓存失效的心智负担。"""
    from tools import hint_review_data  # noqa: E402
    return hint_review_data.build()


def load_manual() -> dict:
    if MANUAL.exists():
        try:
            d = json.loads(MANUAL.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("items", {})
                d.setdefault("review", {})
                return d
        except Exception:
            pass
    return {"version": 1, "items": {}, "review": {}}


def save_manual(d: dict) -> None:
    d["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    MANUAL.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def rel(p: Path) -> str:
    """尽量给相对项目根的路径，方便人看；不在项目里就原样返回。"""
    try:
        return str(Path(p).relative_to(ROOT))
    except ValueError:
        return str(p)


def backup_hints() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dst = BACKUP_DIR / f"hints-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    shutil.copy2(HINTS, dst)
    olds = sorted(BACKUP_DIR.glob("hints-*.json"))
    for f in olds[:-30]:
        f.unlink(missing_ok=True)
    return dst


def apply_save(body: dict) -> dict:
    """body = {"items":[{code,i,path,target,sub}], "review":{"code#i":"pass|todo"}}"""
    items = body.get("items") or []
    review = body.get("review") or {}
    with LOCK:
        data = json.loads(HINTS.read_text(encoding="utf-8"))
        qs = data.get("questions") or {}
        manual = load_manual()
        changed = []
        for it in items:
            code = str(it.get("code") or "").strip()
            i = int(it.get("i") or 0)
            block = qs.get(code)
            if not block or not isinstance(block.get("points"), list):
                continue
            if not (1 <= i <= len(block["points"])):
                continue
            p = block["points"][i - 1]
            key = f"{code}#{i}"
            rec = manual["items"].setdefault(key, {})
            for fld, fkey in (("path", "path_hint"), ("target", "target"), ("sub", "sub")):
                if fld not in it:
                    continue
                new = str(it[fld] or "").strip()
                old = str(p.get(fkey) or "").strip()
                if new == old:
                    continue
                if fld == "path" and not new:
                    # 路径清空 = 这一点从提示卡里消失，判分仍会算这分，学生看不到怎么做——不写
                    changed.append({"key": key, "field": "warn", "old": old,
                                    "new": "路径为空，已忽略；要删点请改代码，不要清空"})
                    continue
                rec.setdefault("before", {}).setdefault(fkey, old)
                p[fkey] = new
                rec[fkey] = new
                changed.append({"key": key, "field": fkey, "old": old, "new": new})
        wrote_path = any(c["field"] in ("path_hint", "target", "sub") for c in changed)
        review_touched = False
        for key, st in review.items():
            if st not in ("pass", "todo", ""):
                continue
            review_touched = True
            if st:
                manual["review"][key] = st
            else:
                manual["review"].pop(key, None)
        if not wrote_path and not review_touched:
            return {"ok": True, "changed": 0, "note": "没有变化", "items": changed}
        bak = None
        if wrote_path:
            bak = backup_hints()
            tmp = HINTS.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(HINTS)
        save_manual(manual)
        return {"ok": True, "changed": len([c for c in changed if c["field"] != "warn"]),
                "backup": rel(bak) if bak else "",
                "items": changed}


def export_list() -> dict:
    """把人工改动与校对进度导出成 Markdown，供写进版本说明 / 复盘。"""
    payload = load_payload()
    manual = load_manual()
    items = manual.get("items") or {}
    review = manual.get("review") or {}
    n_pts = payload["stats"]["pts"]
    passed = sum(1 for v in review.values() if v == "pass")
    lines = [f"# 操作提示人工校对清单（{datetime.now().strftime('%Y-%m-%d %H:%M')}）", "",
             f"- 题库：`{payload['bank']}`",
             f"- 规模：{payload['stats']['q']} 题 / {n_pts} 个提示点",
             f"- 校对进度：通过 {passed} / {n_pts}",
             f"- 人工改动：{len(items)} 条", ""]
    if items:
        lines += ["## 改动明细", ""]
        for key in sorted(items):
            rec = items[key]
            before = rec.get("before") or {}
            lines.append(f"### {key}")
            for fld in ("path_hint", "target", "sub"):
                if fld in rec:
                    lines.append(f"- `{fld}`")
                    if before.get(fld):
                        lines.append(f"  - 原：{before[fld]}")
                    lines.append(f"  - 新：{rec[fld]}")
            if review.get(key):
                lines.append(f"- 状态：{review[key]}")
            lines.append("")
    out = ROOT / "output" / f"提示校对清单-{datetime.now().strftime('%Y%m%d')}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return {"ok": True, "file": rel(out), "passed": passed, "total": n_pts}


# --------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "XKHintEditor/1.0"

    def log_message(self, fmt, *args):   # 别把每条请求都刷到控制台
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            if not PAGE.exists():
                self._send(500, "缺少页面文件 output/提示校对工具.html".encode("utf-8"),
                           "text/plain; charset=utf-8")
                return
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/data":
            try:
                payload = load_payload()
                manual = load_manual()
                payload["review"] = manual.get("review") or {}
                payload["manual_n"] = len(manual.get("items") or {})
                self._json(payload)
            except Exception as e:                       # 题库坏了要让页面看得见
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._json({"ok": False, "error": "body 不是合法 JSON"}, 400)
            return
        try:
            if path == "/api/save":
                self._json(apply_save(body))
            elif path == "/api/export":
                self._json(export_list())
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)


def main() -> int:
    port = 8899
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    if not HINTS.exists():
        print(f"找不到题库提示文件：{HINTS}")
        return 1
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"提示校对工具：http://127.0.0.1:{port}/     （题库：{BANK.name}，Ctrl+C 结束）")
    print(f"改动会写回 {HINTS}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        srv.server_close()
        time.sleep(0.1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
