"""5.10 台阶 3：内容包的"落盘混淆"（设计草案 §4.4 的 B 选项）。

先把边界说清楚，免得后人以为这是加密方案
------------------------------------------
这一步**不是密码学意义上的加密**，它挡的是两件具体的事：

1. 同一局域网里有人抓包 —— 抓到的不是 zip，`unzip` 打不开；
2. 有人顺手把学生机上的 `content.pkg` 拷走 —— 拷走也用不了。

它**挡不住**：

1. 学生机题库目录本身仍是明文（判分要在本机读题，这是冷启动整包同步的前提）；
2. 会读代码的人照抄 `src/content_crypto.py` 几行就能解 —— 密钥本来就在
   `manifest` 响应里明文下发（局域网、无鉴权，和 5.9.x 一样）。

所以别把它当安全设施，它只是把"随手就能拿到一份整理好的题库"抬成一个需要
动点手的动作。真要更强的保护，得先把"判分挪回教师端"，那是另一个方向，
和瘦壳的目标直接冲突。

算法
----
密钥流：`shake_128(key)` 按 64 KB 分块、每块喂一个 8 字节块号，XOR 到数据上。
用 sha256 现成实现，纯标准库（项目不引入 cryptography，避免学生端重新冻结
体积膨胀）。文件格式：

    b"XKE1" + keytag(8B, = sha256(key)[:8]) + 密文

`keytag` 只用来给出"密钥不匹配"的明确报错，不参与安全。
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path

MAGIC = b"XKE1"
BLOCK = 64 * 1024
KEY_BYTES = 16


def new_key() -> str:
    """新的 16 字节密钥（hex，32 字符）。"""
    return secrets.token_hex(KEY_BYTES)


def key_bytes(key: str) -> bytes:
    """accept hex / 任意字符串，统一成 16 字节。"""
    raw = (key or "").strip()
    try:
        b = bytes.fromhex(raw)
        if len(b) == KEY_BYTES:
            return b
    except ValueError:
        pass
    return hashlib.sha256(raw.encode("utf-8")).digest()[:KEY_BYTES]


def key_tag(key: str) -> bytes:
    return hashlib.sha256(key_bytes(key)).digest()[:8]


def _keystream(key: str, index: int, n: int) -> bytes:
    h = hashlib.shake_128(key_bytes(key) + index.to_bytes(8, "big"))
    return h.digest(n)


def _xor(data: bytes, key: str, index0: int = 0) -> bytes:
    out = bytearray(len(data))
    for i in range(0, len(data), BLOCK):
        seg = data[i:i + BLOCK]
        ks = _keystream(key, index0 + i // BLOCK, len(seg))
        for j, b in enumerate(seg):
            out[i + j] = b ^ ks[j]
    return bytes(out)


def encrypt_bytes(data: bytes, key: str) -> bytes:
    return MAGIC + key_tag(key) + _xor(data, key)


def decrypt_bytes(data: bytes, key: str) -> bytes:
    if not data.startswith(MAGIC):
        raise ValueError("不是 XKE1 包")
    tag = data[len(MAGIC):len(MAGIC) + 8]
    if tag != key_tag(key):
        raise ValueError("密钥不匹配")
    return _xor(data[len(MAGIC) + 8:], key)


def encrypt_file(src: Path, dst: Path, key: str) -> None:
    """流式加密（5.8 MB 量级，整块读也行，但不留一次性两份内存的习惯）。"""
    tmp = dst.with_suffix(dst.suffix + ".part")
    with Path(src).open("rb") as fi, tmp.open("wb") as fo:
        fo.write(MAGIC + key_tag(key))
        index = 0
        while True:
            chunk = fi.read(BLOCK)
            if not chunk:
                break
            fo.write(_xor(chunk, key, index))
            index += 1
    os.replace(tmp, dst)


def decrypt_file(src: Path, dst: Path, key: str) -> None:
    with Path(src).open("rb") as fi:
        head = fi.read(len(MAGIC) + 8)
        if not head.startswith(MAGIC):
            raise ValueError("不是 XKE1 包")
        if head[len(MAGIC):] != key_tag(key):
            raise ValueError("密钥不匹配")
        tmp = dst.with_suffix(dst.suffix + ".part")
        with tmp.open("wb") as fo:
            index = 0
            while True:
                chunk = fi.read(BLOCK)
                if not chunk:
                    break
                fo.write(_xor(chunk, key, index))
                index += 1
    os.replace(tmp, dst)


# ----------------------------------------------------------------- 密钥存放
def key_file(user_dir: Path | None = None) -> Path:
    if user_dir is None:
        from src import config
        user_dir = Path(config.user_dir())
    return Path(user_dir) / "content_key.json"


def load_or_create_key(user_dir: Path | None = None) -> str:
    """教师端：密钥本机持久化一份，换题库不用换密钥，加密包缓存才能长期复用。"""
    f = key_file(user_dir)
    try:
        obj = json.loads(f.read_text(encoding="utf-8"))
        k = str(obj.get("key") or "").strip()
        if k:
            return k
    except Exception:  # noqa: BLE001
        pass
    k = new_key()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"key": k, "at": int(__import__("time").time())},
                                ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001  写不下去就这次会话用一个临时密钥
        pass
    return k