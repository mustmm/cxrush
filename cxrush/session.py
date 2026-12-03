"""带 cookie 持久化、限速、重试的 HTTP 会话层。"""
from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from .constants import DEFAULT_MIN_INTERVAL, DEFAULT_TIMEOUT, UA_DESKTOP


def _state_home() -> Path:
    env = os.getenv("CXRUSH_HOME", "").strip()
    return Path(env) if env else (Path.home() / ".cxrush")


def parse_cookie_string(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in raw.replace("\n", ";").split(";"):
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        key, value = key.strip(), value.strip()
        if key:
            out[key] = value
    return out


class CxSession:
    def __init__(
        self,
        cookies: dict[str, str] | None = None,
        *,
        home: Path | None = None,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        timeout: float = DEFAULT_TIMEOUT,
        proxy: str | None = None,
    ) -> None:
        self.home = home or _state_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self._last_call = 0.0
        # 并行 watcher 会从多个线程打同一个会话，限速器必须串行化
        self._pace_lock = threading.Lock()
        self.client = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            proxy=proxy,
            headers={
                "User-Agent": UA_DESKTOP,
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            },
        )
        for key, value in (cookies or {}).items():
            self.client.cookies.set(key, value)

    # ---- 生命周期 -------------------------------------------------------
    @classmethod
    def from_cookie_string(cls, raw: str, **kwargs: Any) -> "CxSession":
        return cls(parse_cookie_string(raw), **kwargs)

    @classmethod
    def load(cls, name: str = "default", **kwargs: Any) -> "CxSession":
        # 状态目录可能被 CXRUSH_HOME 改到工作区，但 cookie 通常还在 ~/.cxrush，
        # 两处都找，先工作区后主目录。
        candidates = [_state_home() / f"cookies_{name}.json",
                      Path.home() / ".cxrush" / f"cookies_{name}.json"]
        for path in candidates:
            if path.exists():
                return cls(json.loads(path.read_text("utf-8")), **kwargs)
        raise FileNotFoundError(
            f"没有找到 cookies_{name}.json（试过 {', '.join(map(str, candidates))}），"
            "先执行 cxrush login --cookie '...'"
        )

    def save(self, name: str = "default") -> Path:
        path = self.home / f"cookies_{name}.json"
        path.write_text(json.dumps(self.jar(), ensure_ascii=False, indent=2), "utf-8")
        return path

    def jar(self) -> dict[str, str]:
        return {c.name: c.value for c in self.client.cookies.jar}

    # ---- 身份 -----------------------------------------------------------
    @property
    def uid(self) -> str:
        return self.jar().get("_uid", "")

    @property
    def fid(self) -> str:
        return self.jar().get("fid", "")

    def chapter_referer(self, course_id: str, class_id: str, chapter_id: str) -> str:
        from .constants import REFERER_CHAPTER

        return REFERER_CHAPTER.format(
            chapter_id=chapter_id, course_id=course_id, class_id=class_id
        )

    # ---- 请求 -----------------------------------------------------------
    def _pace(self) -> None:
        with self._pace_lock:
            wait = self.min_interval + random.uniform(0, 0.6) - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    def request(self, method: str, url: str, *, retries: int = 3, **kwargs: Any) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("Referer", "https://mooc1.chaoxing.com/")
        last: Exception | None = None
        for attempt in range(retries):
            self._pace()
            try:
                resp = self.client.request(method, url, headers=headers, **kwargs)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt + 1 < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return resp
            except httpx.HTTPError as exc:  # 网络抖动重试，不吞掉最终错误
                last = exc
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"请求失败 {url}: {last}")

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        resp = self.get(url, **kwargs)
        resp.raise_for_status()
        return resp.json()

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "CxSession":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
