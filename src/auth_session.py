# -*- coding: utf-8 -*-
"""19100 局域网会话票据（P0-3）。

解决的问题：协议源码公开、magic 是常量，任何人都能直连 19100 伪造
``report`` / ``pet_op``。本模块给教师端下发一张**自包含、带签名**的票据，
学生端回传时附上报文摘要，服务端据此确认"这条消息来自已登记的那台机器"。

设计要点：
- 票据自包含 ``(班级, 姓名, 来源 IP, 会话盐, 过期时间)``，用**服务端私有密钥**
  签名。密钥只存在教师机 ``%LOCALAPPDATA%\\XKTeacher\\auth.key``，不下发，
  攻击者无法自己签发票据。
- 会话盐随票据下发，学生端用它对报文字段做 HMAC-SHA256；服务端从票据里
  取回同一个盐验签。盐只是"每条会话一个随机摘要键"，真正的信任根是密钥。
- 教师端重启后密钥不变，旧票据仍有效；学生端待发队列里保存的报文也仍可补发。
- 票据默认 7 天有效，学生端每次轮询都会换新的，正常上课不会过期。

**能力边界（务必记住）**：本方案提高的是伪造门槛，不是"服务端重判"。
持有票据的人仍可能改自己的 score；彻底解决需要把判分放回教师端（P0-3 第 3 步）。
本模块配合 ``server.py`` 的合理性校验与去重，挡住的是"随便写个包就能改分/刷星"。
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time
from pathlib import Path

SECRET_FILE = "auth.key"
TICKET_TTL = 7 * 24 * 3600     # 秒；学生端每 2.5 秒轮询刷新，实际远小于此


def _secret_path(user_dir=None):
    if user_dir is not None:
        return Path(user_dir) / SECRET_FILE
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(root) / "XKTeacher" / SECRET_FILE


def load_or_create_secret(user_dir=None) -> bytes:
    """读取（或首次生成）教师机私有密钥；文件权限尽量收紧。"""
    p = _secret_path(user_dir)
    try:
        if p.exists():
            raw = p.read_bytes().strip()
            if len(raw) >= 32:
                return raw
    except Exception:
        pass
    raw = secrets.token_hex(32).encode("ascii")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        try:
            os.chmod(str(p), 0o600)
        except Exception:
            pass
    except Exception:
        pass
    return raw


def new_salt() -> str:
    return secrets.token_hex(16)


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _mac(secret: bytes, raw: bytes) -> str:
    return hmac.new(secret, raw, hashlib.sha256).hexdigest()


def issue_ticket(secret, klass, student, ip, salt=None, ttl=TICKET_TTL,
                 now=None) -> str:
    """签发票据（教师端调用）。返回 ``payload.signature`` 形式的字符串。"""
    now = int(now if now is not None else time.time())
    body = {
        "k": str(klass or "").strip(),
        "s": str(student or "").strip(),
        "ip": str(ip or "").strip(),
        "salt": str(salt or new_salt()),
        "exp": now + int(ttl),
        "iat": now,
        "n": secrets.token_hex(8),
    }
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "%s.%s" % (_b64e(raw), _mac(secret, raw))


def parse_ticket(secret, ticket, now=None) -> dict:
    """验签并解析票据；无效/过期返回 None（调用方按未认证处理）。"""
    try:
        text = str(ticket or "")
        body_b64, sig = text.rsplit(".", 1)
        raw = _b64d(body_b64)
        if not hmac.compare_digest(_mac(secret, raw), sig):
            return None
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict):
            return None
        now = int(now if now is not None else time.time())
        if int(obj.get("exp") or 0) <= now:
            return None
        if not obj.get("salt"):
            return None
        return obj
    except Exception:
        return None


def sign(salt, fields) -> str:
    """对报文字段做 HMAC（两端必须按同样顺序组装 fields）。"""
    raw = json.dumps(list(fields), ensure_ascii=False,
                     separators=(",", ":")).encode("utf-8")
    return hmac.new(str(salt or "").encode("utf-8"), raw,
                    hashlib.sha256).hexdigest()


def verify(salt, fields, sig) -> bool:
    try:
        return hmac.compare_digest(sign(salt, fields), str(sig or ""))
    except Exception:
        return False


def report_fields(msg) -> list:
    """``report`` 的签名覆盖字段（v2）：身份 + 题目 + 分数 + 客户端时间 +
    防伪字段（用时 / 是否用过提示）。

    ★ 7.0.5：7.0.4 及以前只签前六个字段，``seconds`` 与 ``used_hint``
      **不在摘要里** —— 持有票据的学生改这两个值就能每题领一颗彩蛋星
      （成绩不受影响，被薅的是宠物星）。现在纳入签名。
      老学生端用 :func:`report_fields_legacy` 仍能过（成绩不能因此丢），
      但教师端不再采信它的用时（见 ``server._authorize``）。
    """
    return report_fields_legacy(msg) + [
        str(msg.get("seconds") or ""),
        "1" if msg.get("used_hint") else "0",
    ]


def report_fields_legacy(msg) -> list:
    """7.0.4 及以前的 ``report`` 摘要字段（**只用于兼容老学生端**）。"""
    return [str(msg.get("klass") or "").strip(),
            str(msg.get("student") or "").strip(),
            str(msg.get("qid") or "").strip(),
            str(msg.get("score") or ""),
            str(msg.get("total") or ""),
            str(msg.get("ts") or "")]


def pet_fields(msg) -> list:
    """``pet_op`` 的签名覆盖字段：身份 + 操作 + 客户端时间。"""
    return [str(msg.get("klass") or "").strip(),
            str(msg.get("student") or "").strip(),
            str(msg.get("action") or "").strip(),
            str(msg.get("ts") or "")]


def issue_session(secret, klass, student, ip, now=None) -> dict:
    """下发给学生端的会话包：票据 + 盐（盐单独给一份，方便学生端算摘要）。"""
    salt = new_salt()
    return {"ticket": issue_ticket(secret, klass, student, ip,
                                   salt=salt, now=now),
            "salt": salt,
            "exp": int(now if now is not None else time.time()) + TICKET_TTL}
