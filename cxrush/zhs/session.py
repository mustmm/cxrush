"""知到的 HTTP 会话：Cookie 复用 + secretStr 请求封装。

和 ``cxrush.session.CxSession`` 平行的实现，故意不复用：
两套 Cookie 域（``chaoxing.com`` / ``zhihuishu.com``）、两套限速逻辑、
两套错误码，硬合并只会让两边都难改。
"""

from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path
from typing import Any

import httpx

from .crypto import secret

API_T = "https://studyservice-api.zhihuishu.com/gateway/t/v1"
API_F = "https://studyservice-api.zhihuishu.com/gateway/f/v1"
ONLINE_API = "https://onlineservice-api.zhihuishu.com/gateway/t/v1"
STUDY_HOST = "https://studyvideoh5.zhihuishu.com"
PASSPORT = "https://passport.zhihuishu.com"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0"
)

BASE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": STUDY_HOST,
    "Referer": STUDY_HOST + "/",
    "User-Agent": UA,
}


class ZhsError(RuntimeError):
    """知到接口返回了非成功状态。"""


class ZhsAuthError(ZhsError):
    """Cookie 失效 / 未登录。"""


def state_home() -> Path:
    home = Path(os.environ.get("CXRUSH_HOME") or (Path.home() / ".cxrush"))
    home.mkdir(parents=True, exist_ok=True)
    return home


def cookie_path(session: str = "zhs") -> Path:
    return state_home() / f"cookies_{session}.json"


def parse_cookie_string(raw: str) -> dict[str, str]:
    """``a=1; b=2`` -> dict，顺手忽略粘贴时带进来的换行和引号。"""
    jar: dict[str, str] = {}
    for chunk in raw.replace("\n", ";").replace("\r", ";").split(";"):
        if "=" not in chunk:
            continue
        name, _, value = chunk.partition("=")
        name = name.strip().strip('"')
        value = value.strip().strip('"')
        if name:
            jar[name] = value
    return jar


API_HOSTS = ("studyservice-api.zhihuishu.com", "onlineservice-api.zhihuishu.com", "studyvideoh5.zhihuishu.com")


class ZhsSession:
    """一个账号一个实例，Cookie 落盘在 ``$CXRUSH_HOME/cookies_zhs.json``。

    知到的网关按域名分环境发 Cookie：``studyservice-api`` 和 ``onlineservice-api`` 各有一套
    ``acw_tc`` / ``SESSION``，混用会被 WAF 直接返回 500。所以这里除了扁平的 ``cookies``
    还保留 ``domains``（域 -> {名: 值}），落盘时优先存分域结构。
    """

    def __init__(
        self,
        cookies: dict[str, str] | None = None,
        *,
        domains: dict[str, dict[str, str]] | None = None,
        name: str = "zhs",
        min_interval: float = 0.35,
        timeout: float = 20.0,
    ) -> None:
        self.name = name
        self.cookies: dict[str, str] = dict(cookies or {})
        self.domains: dict[str, dict[str, str]] = {k: dict(v) for k, v in (domains or {}).items()}
        self.min_interval = min_interval
        self._last = 0.0
        self.client = httpx.Client(timeout=timeout, follow_redirects=True, headers=BASE_HEADERS)
        if self.domains:
            for dom, jar in self.domains.items():
                for key, value in jar.items():
                    self.client.cookies.set(key, value, domain=dom)
                    self.cookies.setdefault(key, value)
        else:
            # 只有扁平 Cookie（比如用户从浏览器整串粘贴）时，按 .zhihuishu.com 域试探着发
            for key, value in self.cookies.items():
                self.client.cookies.set(key, value, domain=".zhihuishu.com")
                for host in API_HOSTS:
                    self.client.cookies.set(key, value, domain=host)

    @classmethod
    def from_cdp(cls, raw_cookies: list[dict[str, Any]], *, name: str = "zhs", **kwargs: Any) -> "ZhsSession":
        """把 CDP ``Storage.getCookies`` 的结果转成会话（保留每个 Cookie 的真实域）。"""
        domains: dict[str, dict[str, str]] = {}
        for c in raw_cookies:
            dom = (c.get("domain") or "").lstrip(".")
            if "zhihuishu" not in dom or not c.get("name"):
                continue
            domains.setdefault(dom, {})[c["name"]] = c.get("value", "")
        return cls(domains=domains, name=name, **kwargs)

    # ---------------------------------------------------------------- 持久化

    @classmethod
    def load(cls, name: str = "zhs", **kwargs: Any) -> "ZhsSession":
        path = cookie_path(name)
        if not path.exists():
            return cls(name=name, **kwargs)
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("domains"), dict):
            return cls(domains=data["domains"], name=name, **kwargs)
        return cls(data if isinstance(data, dict) else {}, name=name, **kwargs)

    def save(self) -> Path:
        path = cookie_path(self.name)
        domains = {k: dict(v) for k, v in self.domains.items()}
        for c in self.client.cookies.jar:
            dom = (c.domain or "").lstrip(".")
            if not dom:
                continue
            domains.setdefault(dom, {})[c.name] = c.value
            self.cookies[c.name] = c.value
        if domains:
            self.domains = domains
            payload: dict[str, Any] = {"version": 2, "domains": domains}
        else:
            payload = dict(self.cookies)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return path

    @property
    def jt_cas(self) -> str:
        return self.cookies.get("jt-cas", "")

    def logged_in(self) -> bool:
        return bool(self.jt_cas)

    # ---------------------------------------------------------------- 请求

    def _pace(self) -> None:
        gap = self.min_interval + random.uniform(0, self.min_interval * 0.4)
        wait = self._last + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def post_form(
        self,
        url: str,
        form: dict[str, Any],
        *,
        retries: int = 3,
        headers: dict[str, str] | None = None,
    ) -> dict:
        self._pace()
        last: Exception | None = None
        for attempt in range(retries):
            try:
                resp = self.client.post(url, data=form, headers={**BASE_HEADERS, **(headers or {})})
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise ZhsError(f"HTTP {resp.status_code}")
                if resp.status_code == 401:
                    raise ZhsAuthError("HTTP 401，Cookie 可能已失效")
                text = resp.text
                try:
                    return json.loads(text)
                except ValueError as exc:
                    raise ZhsError(f"返回不是 JSON：{text[:160]}") from exc
            except (httpx.HTTPError, ZhsError) as exc:
                last = exc
                time.sleep(0.8 * (attempt + 1))
        raise ZhsError(f"请求失败：{url} ({last})")

    def post_secret(
        self,
        url: str,
        payload: dict,
        *,
        with_time: bool = False,
        retries: int = 3,
    ) -> dict:
        """``secretStr`` 形式的请求。

        ``with_time=True`` 时额外带一个 ``dateFormate`` 明文时间戳 ——
        弹题相关接口要求两者一致，上报接口则不要求。
        """
        form: dict[str, Any] = {"secretStr": secret(payload)}
        if with_time:
            form["dateFormate"] = str(int(time.time() * 1000))
        return self.post_form(url, form, retries=retries)

    def get_json(self, url: str, params: dict | None = None) -> dict:
        self._pace()
        resp = self.client.get(url, params=params)
        try:
            return resp.json()
        except ValueError as exc:
            raise ZhsError(f"返回不是 JSON：{resp.text[:160]}") from exc

    def close(self) -> None:
        self.client.close()
