"""用户配置：把「登录态 + 答题模型」收敛到一处。

设计意图：让不会写代码的人也能用。
- 登录态：一段浏览器 Cookie，写进 `<状态目录>/cookies_<档案名>.json`
- 模型：OpenAI 兼容的 key/base/model，写进 `<状态目录>/.env`

所有可写路径都走 `state_home()`（`CXRUSH_HOME` 优先，否则 `~/.cxrush`），
避免把用户数据散在仓库里。
"""

from __future__ import annotations

import os
from pathlib import Path

from .env import load_env
from .session import CxSession, parse_cookie_string
from .store import state_home

#: .env 里本工具认识的键，以及缺省值（用于「没配也能跑」的降级）
DEFAULTS: dict[str, str] = {
    "CXRUSH_LLM_KEY": "",
    "CXRUSH_LLM_BASE": "https://api.deepseek.com/v1",
    "CXRUSH_LLM_MODEL": "deepseek-chat",
    "CXRUSH_PASS_SCORE": "90",
    "CXRUSH_MIN_INTERVAL": "0.4",
    "CXRUSH_VIDEO_ENC_SALT": "d_yHJ!$pdA~5",
}

SECRET_KEYS = {"CXRUSH_LLM_KEY"}


def env_path() -> Path:
    """配置文件位置。"""
    return state_home() / ".env"


def cookie_path(name: str = "default") -> Path:
    return state_home() / f"cookies_{name}.json"


def has_cookie(name: str = "default") -> bool:
    return cookie_path(name).is_file()


def mask(value: str) -> str:
    """把密钥打码成 sk-ab…12cd，够确认「填的是哪一个」但不泄露。"""
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 8:
        return text[0] + "*" * (len(text) - 1)
    return f"{text[:5]}…{text[-4:]}"


def save_cookies(raw: str, name: str = "default") -> Path:
    """保存一段浏览器 Cookie。返回落盘路径。

    带了 `_uid` 才认，否则 100% 是没登录或复制错了位置——早报错比后面 401 好。
    """
    jar = parse_cookie_string(raw)
    if not jar:
        raise ValueError("这段内容里没有解析出任何 cookie，请重新复制（形如 a=1; b=2; …）")
    if "_uid" not in jar:
        raise ValueError(
            "Cookie 里没有 _uid，通常是没登录或只复制了部分。"
            "请确认浏览器里已经登录成功，再整段复制 Cookie。"
        )
    return CxSession(jar).save(name)


def save_env(values: dict[str, str]) -> Path:
    """把键值合并进 .env（保留原有其它行与注释）。"""
    path = env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, str] = {}
    lines: list[str] = []
    if path.is_file():
        for line in path.read_text("utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                lines.append(line)
                continue
            key, _, old = stripped.partition("=")
            key = key.strip()
            existing[key] = old.strip()
            lines.append(line)

    merged = dict(existing)
    for key, value in values.items():
        if value is None:
            continue
        text = str(value).strip()
        if text == "" and key in existing:
            continue  # 空值不覆盖已有配置
        merged[key] = text

    out: list[str] = [line for line in lines]
    seen = set()
    for i, line in enumerate(out):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.partition("=")[0].strip()
        if key in merged:
            out[i] = f"{key}={merged[key]}"
            seen.add(key)
    missing = [k for k in merged if k not in seen]
    if missing:
        if out and out[-1].strip():
            out.append("")
        out.extend(f"{k}={merged[k]}" for k in missing)
    path.write_text("\n".join(out).rstrip() + "\n", "utf-8")
    return path


def read_env() -> dict[str, str]:
    """读当前 .env（不读进程环境变量）。"""
    path = env_path()
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    for line in path.read_text("utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        data[key.strip()] = value.strip()
    return data


def summary(name: str = "default") -> dict:
    """给 CLI / GUI / doctor 共用的配置快照。"""
    load_env()  # 顺手把 .env 读进环境变量，免得调用方各自记得
    key = os.getenv("CXRUSH_LLM_KEY", "").strip()
    base = os.getenv("CXRUSH_LLM_BASE", DEFAULTS["CXRUSH_LLM_BASE"]).strip()
    model = os.getenv(
        "CXRUSH_LLM_MODEL",
        DEFAULTS["CXRUSH_LLM_MODEL"] if "deepseek" in base else "gpt-4o-mini",
    ).strip()
    path = cookie_path(name)
    if not path.is_file():  # 兼容早期把 cookie 放在 ~/.cxrush 的安装
        legacy = Path.home() / ".cxrush" / f"cookies_{name}.json"
        if legacy.is_file():
            path = legacy
    uid = ""
    if path.is_file():
        try:
            uid = CxSession.load(name).uid
        except Exception:  # 文件在但读不出来，当成没配
            uid = ""
    return {
        "session": name,
        "cookie_path": str(path),
        "cookie_ready": bool(uid),
        "uid": uid,
        "llm_key": mask(key),
        "llm_ready": bool(key),
        "llm_base": base,
        "llm_model": model,
        "env_path": str(env_path()),
        "home": str(state_home()),
    }
