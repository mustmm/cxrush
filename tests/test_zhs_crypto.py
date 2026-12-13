"""知到加密层的测试：不联网，只校验算法与参考实现逐字节一致。

参考值来自 Bao-qing/zhihuishu 的 ``playing_encrypt`` / ``watch_point``
（Python 端口），以及 ``encrypt/encrypt.py`` 的 AES-CBC-PKCS7。
"""

from __future__ import annotations

from cxrush.zhs import crypto


def _reference_playing_encrypt(values):  # 逐字符移植的参考实现
    def z(items):
        joined = ";".join(items)
        out = ""
        salt = "zzpttjd"
        for i, ch in enumerate(joined):
            out += y(ord(ch) ^ ord(salt[i % len(salt)]))
        return out

    def y(number):
        text = hex(number)[2:]
        if len(text) < 2:
            text = "0" + text
        return text[-4:]

    return z([str(v) for v in values])


def test_playing_encrypt_matches_reference():
    payload = [123456, 1000309492, 1001248005, 9001234, 555, "0", 10, 240, "00:04:00", "abc-uuid-123zhs"]
    assert crypto.playing_encrypt(payload) == _reference_playing_encrypt(payload)


def test_playing_encrypt_is_hex_pairs():
    out = crypto.playing_encrypt([1, 2, 3])
    assert out and all(ch in "0123456789abcdef" for ch in out)
    # 每个字符的取值是 hex 末四位，小于 0x1000 时更短，因此只保证是偶数长度
    assert len(out) % 2 == 0


def test_watch_point_has_prefix_and_per_second_samples():
    assert crypto.watch_point(10, 10) == "0,1,2,2,2,3,3,3,3,3,4,4"
    assert crypto.watch_point(10, 10).split(",")[:2] == ["0", "1"]
    # 第二段接着时间轴走，不会重置
    assert crypto.watch_point(20, 10) == "0,1,4,4,4,5,5,5,5,5,6,6"
    # 每段固定 2 + span 个采样点
    assert len(crypto.watch_point(300, 10).split(",")) == 12
    assert len(crypto.watch_point(300, 5).split(",")) == 7


def test_clock():
    assert crypto.clock(0) == "00:00:00"
    assert crypto.clock(3661) == "01:01:01"
    assert crypto.clock(-5) == "00:00:00"


def test_secret_roundtrip():
    payload = {"recruitAndCourseId": "abc", "dateFormate": 1700000000000}
    blob = crypto.secret(payload)
    assert crypto.decrypt(blob).replace(" ", "") == (
        '{"recruitAndCourseId":"abc","dateFormate":1700000000000}'
    )


def test_key_override_from_env(monkeypatch):
    blob_default = crypto.secret({"a": 1})
    monkeypatch.setenv("CXRUSH_ZHS_KEY", "0123456789abcdef")
    assert crypto.study_key() == "0123456789abcdef"
    blob_env = crypto.secret({"a": 1})
    assert blob_default != blob_env
    assert crypto.decrypt(blob_env, key="0123456789abcdef") == '{"a":1}'
