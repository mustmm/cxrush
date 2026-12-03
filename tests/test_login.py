"""登录相关的纯逻辑测试（不联网）。"""

from __future__ import annotations

import base64

from cxrush import login as login_api


def _decrypt(b64: str, key: str) -> str:
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    raw = base64.b64decode(b64)
    dec = Cipher(algorithms.AES(key.encode()), modes.CBC(key.encode())).decryptor()
    plain = dec.update(raw) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(plain) + unpadder.finalize()).decode("utf-8")


def test_encrypt_field_roundtrip():
    """页面用 AES-CBC + 同一常量做 key/iv，我们算出来的必须是能解回去的密文。"""
    enc = login_api.encrypt_field("13900000001")
    assert enc != "13900000001"
    assert _decrypt(enc, login_api.TRANSFER_KEY) == "13900000001"


def test_encrypt_field_is_deterministic():
    """iv 固定，所以同输入必然同输出——抓包里两次登录密文一致，这点要成立。"""
    a = login_api.encrypt_field("abc123")
    b = login_api.encrypt_field("abc123")
    assert a == b


def test_login_result_dict_shape():
    res = login_api.LoginResult(False, "用户名或密码错误")
    data = res.as_dict()
    assert data["ok"] is False
    assert "uid" in data and data["uid"] == ""
    assert data["need_vcode"] is False
