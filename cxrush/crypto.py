"""签名 / 加密原语。

设计原则：算法形状写死，密钥全部走 CALIB（环境变量可覆盖）。
没有校准过就 NotCalibrated，绝不发出一个注定失败的签名请求。
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from typing import Any

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .constants import CALIB


class NotCalibrated(RuntimeError):
    """密钥/字段模板还是占位值，需要真机抓包回填。"""


def require(name: str) -> str:
    value = CALIB.get(name, "")
    if not value or value == "CALIBRATE":
        raise NotCalibrated(
            f"{name} 未校准。抓包后设置环境变量 "
            f"CXRUSH_{name}=... 或在 cxrush/constants.py 里回填。"
        )
    return value


def md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def aes_cbc_b64(data: str, key: str, iv: str) -> str:
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(key.encode("utf-8")), modes.CBC(iv.encode("utf-8"))).encryptor()
    return base64.b64encode(enc.update(padded) + enc.finalize()).decode()


def aes_ecb_b64(data: str, key: str) -> str:
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(key.encode("utf-8")), modes.ECB()).encryptor()
    return base64.b64encode(enc.update(padded) + enc.finalize()).decode()


def cxsign(params: dict[str, Any], secret: str | None = None) -> str:
    """App 端 header 签名：key 升序 → 拼 "kv"（无分隔）→ 追加 secret → md5。"""
    secret = secret or require("CXSIGN_SECRET")
    joined = "".join(f"{k}{params[k]}" for k in sorted(params))
    return md5(joined + secret)


def video_enc(
    clazz_id: str,
    user_id: str,
    job_id: str,
    object_id: str,
    playing_time: float,
    duration: float,
    clip_time: str,
    *,
    salt: str | None = None,
    template: str | None = None,
) -> str:
    """视频心跳的 enc 签名（2026-12 实测逆向，三条真实样本全命中）。

    md5("[clazzId][userid][jobid][objectId][playing*1000][SALT][duration*1000][clipTime]")
    其中 clipTime 形如 "0_1157"（起点_终点，单位秒）。
    """
    from .constants import VIDEO_ENC_SALT, VIDEO_ENC_TEMPLATE

    salt = salt or VIDEO_ENC_SALT
    template = template or VIDEO_ENC_TEMPLATE
    return md5(
        template.format(
            clazz_id,
            user_id,
            job_id,
            object_id,
            int(round(playing_time * 1000)),
            salt,
            int(round(duration * 1000)),
            clip_time,
        )
    )


def work_enc(work_id: str, answer_id: str, user_id: str, salt: str | None = None) -> str:
    """测验提交页 getEnc() 的等价实现，盐随版本变。"""
    salt = salt or require("WORK_ENC_SALT")
    return md5(f"{work_id}{answer_id}{user_id}{salt}")


def other_info(
    *,
    clip_time: float,
    duration: float,
    playing_time: float,
    job_id: str,
    object_id: str,
    user_id: str,
    extra: dict[str, Any] | None = None,
) -> str:
    """视频心跳 otherInfo：组装明文 → AES/CBC/PKCS7 → base64。"""
    template: dict[str, Any] = dict(CALIB["OTHERINFO_TEMPLATE"])
    if set(template) == {"ts", "rt", "vt", "bt"}:
        raise NotCalibrated(
            "OTHERINFO_TEMPLATE 还是占位结构。抓一条真实心跳，把 otherInfo 解密后的"
            "字段名原样填进 cxrush/constants.py 的 CALIB['OTHERINFO_TEMPLATE']。"
        )
    now_ms = int(time.time() * 1000)
    payload = {
        "ts": now_ms,
        "vt": int(clip_time),
        "bt": int(playing_time),
        "rt": int(duration),
    }
    payload.update({k: v for k, v in template.items() if k not in payload})
    if extra:
        payload.update(extra)
    plain = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return aes_cbc_b64(plain, require("OTHERINFO_KEY"), require("OTHERINFO_IV"))


def detect_calibration() -> dict[str, bool]:
    """给 `cxrush doctor` 用：哪些签名材料已经就绪。"""
    out: dict[str, bool] = {}
    for name in ("WORK_ENC_SALT", "CXSIGN_SECRET", "OTHERINFO_KEY", "OTHERINFO_IV"):
        out[name] = bool(CALIB.get(name)) and CALIB[name] != "CALIBRATE"
    out["OTHERINFO_TEMPLATE"] = set(CALIB["OTHERINFO_TEMPLATE"]) != {"ts", "rt", "vt", "bt"}
    return out
