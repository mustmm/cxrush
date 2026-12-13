"""知到协议用到的三个加密原语。

三条线都要能单独替换，所以都走环境变量覆盖：

* ``CXRUSH_ZHS_KEY``       学服接口密钥（videolist / queryStuyInfo / 上报 / 弹题）
* ``CXRUSH_ZHS_LOGIN_KEY`` 账号接口密钥（passport，本模块不直接用，留给以后做密码登录）
* ``CXRUSH_ZHS_IV``        初始向量，默认是下面那个 hex，解出来就是 ``1g3qqdh4jvbskb9x``

抓包发现某个字段变红（服务端返回 ``code != 0`` 或密文解不开）时，
只要把新密钥写进环境变量就能继续，不用改代码。
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any, Iterable

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

DEFAULT_KEY = "azp53h0kft7qi78q"
DEFAULT_LOGIN_KEY = "7q9oko0vqb3la20r"
DEFAULT_IV_HEX = "31673371716468346a7662736b623978"

ENV_KEY = "CXRUSH_ZHS_KEY"
ENV_LOGIN_KEY = "CXRUSH_ZHS_LOGIN_KEY"
ENV_IV = "CXRUSH_ZHS_IV"

_OBFUSCATE_SALT = "zzpttjd"


def study_key() -> str:
    """学服接口密钥。"""
    return os.environ.get(ENV_KEY, DEFAULT_KEY)


def login_key() -> str:
    """账号接口密钥（当前流程用不到，保留给密码登录）。"""
    return os.environ.get(ENV_LOGIN_KEY, DEFAULT_LOGIN_KEY)


def iv_bytes() -> bytes:
    raw = os.environ.get(ENV_IV, DEFAULT_IV_HEX)
    try:
        return bytes.fromhex(raw)
    except ValueError:
        return raw.encode("utf-8")[:16].ljust(16, b"\0")


def _aes_cbc(message: str, key: str, iv: bytes) -> bytes:
    padder = PKCS7(128).padder()
    data = padder.update(message.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(key.encode("utf-8")), modes.CBC(iv))
    encryptor = cipher.encryptor()
    return encryptor.update(data) + encryptor.finalize()


def secret(payload: Any, key: str | None = None) -> str:
    """把 dict / list 变成协议要求的 ``secretStr`` 密文。

    知到前端用的是 ``JSON.stringify`` 之后再加密，但服务端对单引号也能解，
    这里统一走 JSON，避免 Python 的 ``True / None`` 变成 ``true / null`` 之外的写法。
    """
    if isinstance(payload, str):
        text = payload
    else:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return base64.b64encode(_aes_cbc(text, key or study_key(), iv_bytes())).decode("ascii")


def decrypt(blob: str, key: str | None = None) -> str:
    """解回明文，抓包对字段时用得上。"""
    raw = base64.b64decode(blob)
    cipher = Cipher(algorithms.AES((key or study_key()).encode("utf-8")), modes.CBC(iv_bytes()))
    decryptor = cipher.decryptor()
    padded = decryptor.update(raw) + decryptor.finalize()
    unpadder = PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode("utf-8", "ignore")


def _obf_char(value: int) -> str:
    """单个字符的异或结果转十六进制，取末四位（与前端 ``Y()`` 一致）。"""
    text = hex(value)[2:]
    if len(text) < 2:
        text = "0" + text
    return text[-4:]


def playing_encrypt(values: Iterable[Any]) -> str:
    """``sdsew`` 字段：把播放参数数组编成一串十六进制。

    数组顺序固定为
    ``[recruitId, lessonId, lessonVideoId, videoId, chapterId, "0",
      本次已播秒数, 累计已播秒数, "HH:MM:SS", uuid + "zhs"]``。
    """
    text = ";".join(str(v) for v in values)
    return "".join(
        _obf_char(ord(ch) ^ ord(_OBFUSCATE_SALT[i % len(_OBFUSCATE_SALT)]))
        for i, ch in enumerate(text)
    )


def watch_point(total_seconds: int, span: int = 10) -> str:
    """``ewssw`` 字段：本段上报覆盖的每一秒各给一个采样点。

    前端每次上报固定带 ``"0,1"`` 前缀，再按秒追加 ``round(累计秒数 / 5) + 2``。
    """
    start = max(0, int(total_seconds) - int(span))
    items = ["0", "1"]
    for second in range(start, int(total_seconds)):
        items.append(str(round(second / 5) + 2))
    return ",".join(items)


def clock(seconds: float) -> str:
    """秒 -> ``HH:MM:SS``。"""
    total = max(0, int(seconds))
    return "%02d:%02d:%02d" % (total // 3600, (total % 3600) // 60, total % 60)
