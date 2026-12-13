"""登录：手机号 + 密码直连 passport2，登录成功直接拿 cookie 落盘。

超星登录页（passport2.chaoxing.com）在 t=true 模式下会先把手机号和密码做
AES-CBC 加密再提交：

    key = iv = "u2oh6Vu^HWe4_AES"（UTF-8，16 字节）
    密文 = base64(AES-CBC-PKCS7(明文))

对应页面里的 `encryptByAES()`（passport2-static.chaoxing.com/js/fanya/util.js）。
提交字段名是 `password`（不是 `pwd`），另外必须带 `t=true`，否则服务端要求明文
并直接返回「参数为空」。

这条路径不需要浏览器，也不需要用户去 F12 复制 cookie；只有服务端要求图形验证码
（`needVcode`）时才需要退回到浏览器登录（见本模块的 browser_login）。
"""

from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx

from .crypto import aes_cbc_b64
from .session import CxSession

LOGIN_URL = "https://passport2.chaoxing.com/fanyalogin"
PASSPORT_HOME = "https://passport2.chaoxing.com/login?fid=&refer=http%3A%2F%2Fi.chaoxing.com"
HOME_URL = "https://i.chaoxing.com/base"
TRANSFER_KEY = "u2oh6Vu^HWe4_AES"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)


class LoginError(RuntimeError):
    """登录失败（消息直接给用户看）。"""


def encrypt_field(text: str) -> str:
    """复刻页面里的 encryptByAES：key 与 iv 都是同一个 16 字节常量。"""
    return aes_cbc_b64(text, TRANSFER_KEY, TRANSFER_KEY)


@dataclass
class LoginResult:
    ok: bool
    message: str
    uid: str = ""
    fid: str = ""
    cookies: dict[str, str] | None = None
    need_vcode: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "message": self.message,
            "uid": self.uid,
            "fid": self.fid,
            "need_vcode": self.need_vcode,
        }


def _client() -> httpx.Client:
    return httpx.Client(
        headers={
            "User-Agent": UA,
            "Referer": PASSPORT_HOME,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        },
        timeout=25.0,
        follow_redirects=True,
    )


def password_login(
    uname: str,
    password: str,
    *,
    fid: str = "",
    name: str = "default",
    save: bool = True,
) -> LoginResult:
    """手机号 / 用户名 + 密码登录，成功后把 cookie 写进数据目录。"""
    uname = (uname or "").strip()
    if not uname or not password:
        raise LoginError("手机号和密码都要填")
    payload = {
        "fid": fid or "",
        "uname": encrypt_field(uname),
        "password": encrypt_field(password),
        "refer": "http%3A%2F%2Fi.chaoxing.com",
        "t": "true",
        "forbidotherlogin": "false",
        "validate": "",
        "doubleFactorLogin": "0",
        "independentId": "0",
        "independentNameId": "0",
    }
    with _client() as c:
        resp = c.post(LOGIN_URL, data=payload)
        try:
            data = resp.json()
        except ValueError:
            raise LoginError(f"登录接口返回了非 JSON（HTTP {resp.status_code}），稍后再试")
        if not data.get("status"):
            msg = str(data.get("msg2") or data.get("msg") or "登录失败")
            need = "验证码" in msg or "vcode" in msg.lower()
            hint = ""
            if need:
                hint = "：账号被要求输入图形验证码，请改用浏览器登录（cxrush login --browser）"
            elif "单位" in msg or "fid" in msg.lower():
                hint = "：可能需要指定学校 fid（cxrush setup --fid 学校编号 或 --fid 参数）"
            return LoginResult(False, msg + hint, need_vcode=need)

        # 登录成功后必须访问一次主页，_uid / vc3 等 cookie 才会真正下发
        try:
            c.get(HOME_URL)
        except httpx.HTTPError:
            pass
        jar = {k: v for k, v in c.cookies.items()}
        if "_uid" not in jar:
            return LoginResult(
                False,
                "登录接口返回成功，但没拿到 _uid（可能是单位要求二次验证），请改用浏览器登录",
            )
        if save:
            CxSession(jar).save(name)
        return LoginResult(
            True,
            "登录成功",
            uid=jar.get("_uid", ""),
            fid=jar.get("fid", ""),
            cookies=jar,
        )


# ---------------------------------------------------------------- 浏览器登录


def _find_browser() -> Path:
    """找一个已经装好的 Edge / Chrome，返回可执行文件路径。"""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for raw in candidates:
        p = Path(raw)
        if p.is_file():
            return p
    raise LoginError("没找到 Edge 或 Chrome，请先用手机号密码登录，或手动粘贴 Cookie")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _CDP:
    """极简 Chrome DevTools Protocol 客户端（只用到 HTTP 端点 + 一条 WS 命令）。"""

    def __init__(self, port: int, timeout: float = 5.0) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self.timeout = timeout

    def wait_ready(self, deadline: float) -> str:
        last = ""
        while time.time() < deadline:
            try:
                r = httpx.get(f"{self.base}/json/version", timeout=1.5)
                if r.status_code == 200:
                    return str(r.json().get("webSocketDebuggerUrl") or "")
            except (httpx.HTTPError, ValueError) as exc:  # 浏览器还没起来
                last = str(exc)
            time.sleep(0.4)
        raise LoginError(f"浏览器调试端口没起来（{last}）")


def _browser_ws_url(port: int, timeout: float = 5.0) -> str:
    """取浏览器级 WS 地址（浏览器级 endpoint 才能一次拿到所有域的 Cookie）。"""
    deadline = time.time() + timeout
    return _CDP(port, timeout).wait_ready(deadline)


def _ws_send(ws_url: str, message: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
    """发一条 CDP 命令并读回同 id 的响应。只支持短帧，够取 cookie 用。"""
    from urllib.parse import urlparse

    import base64
    import os
    import struct

    u = urlparse(ws_url)
    host = u.hostname or "127.0.0.1"
    port = u.port or 80
    path = u.path + (("?" + u.query) if u.query else "")
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        raise LoginError(f"连不上浏览器调试端口：{exc}") from exc
    sock.settimeout(timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (
        f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(req.encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(4096)
        if not chunk:
            raise LoginError("和浏览器的调试通道握手失败")
        head += chunk
    if b"101" not in head.split(b"\r\n")[0]:
        raise LoginError("和浏览器的调试通道握手失败（HTTP 非 101）")

    body = json.dumps(message, ensure_ascii=False).encode()
    mask = os.urandom(4)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
    n = len(body)
    if n < 126:
        frame = struct.pack("!BB", 0x81, 0x80 | n) + mask + masked
    else:
        frame = struct.pack("!BBH", 0x81, 0x80 | 126, n) + mask + masked
    sock.sendall(frame)

    want_id = message.get("id")
    deadline = time.time() + timeout
    buf = b""
    try:
        while time.time() < deadline:
            buf += sock.recv(65536)
            while len(buf) >= 2:
                b1, b2 = buf[0], buf[1]
                op = b1 & 0x0F
                ln = b2 & 0x7F
                offset = 2
                if ln == 126:
                    if len(buf) < 4:
                        break
                    ln = struct.unpack("!H", buf[2:4])[0]
                    offset = 4
                elif ln == 127:
                    if len(buf) < 10:
                        break
                    ln = struct.unpack("!Q", buf[2:10])[0]
                    offset = 10
                if len(buf) < offset + ln:
                    break
                payload = buf[offset : offset + ln]
                buf = buf[offset + ln :]
                if op == 0x8:
                    raise LoginError("浏览器调试通道被关闭")
                if op != 0x1:
                    continue
                try:
                    data = json.loads(payload.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if want_id is None or data.get("id") == want_id:
                    return data
    finally:
        try:
            sock.close()
        except OSError:
            pass
    raise LoginError("等浏览器返回超时")


def browser_cookies(
    *,
    start_url: str,
    domain_hint: str,
    ready_key: str,
    timeout: float = 300.0,
    log: Callable[[str], None] | None = None,
) -> dict[str, str]:
    """拉起独立浏览器窗口，等到 ``ready_key`` 这个 Cookie 出现后把该域的 Cookie 全取出来。

    学习通和知到共用这一段：只差起始网址、Cookie 域关键字、判定"登录成功"的 Cookie 名。
    临时 profile 用完即删，不在磁盘留登录痕迹。
    """
    import subprocess
    import tempfile

    say = log or (lambda _m: None)
    exe = _find_browser()
    port = _free_port()
    profile = Path(tempfile.mkdtemp(prefix="cxrush-login-"))
    proc = subprocess.Popen(
        [
            str(exe),
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            start_url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cdp = _CDP(port)
    try:
        ws = cdp.wait_ready(time.time() + 30)
        say("浏览器已打开，请在窗口里完成登录（扫码或账号密码都行）")
        deadline = time.time() + timeout
        jar: dict[str, str] = {}
        while time.time() < deadline:
            if proc.poll() is not None:
                raise LoginError("登录窗口被关掉了，请重新运行登录命令")
            try:
                resp = _ws_send(ws, {"id": 1, "method": "Network.getAllCookies"})
            except LoginError:
                if proc.poll() is not None:
                    raise LoginError("登录窗口被关掉了，请重新运行登录命令") from None
                ws = cdp.wait_ready(time.time() + 10)
                time.sleep(1.0)
                continue
            jar = {
                c["name"]: c["value"]
                for c in resp.get("result", {}).get("cookies", [])
                if domain_hint in (c.get("domain") or "")
            }
            if jar.get(ready_key):
                break
            time.sleep(1.5)
        else:
            raise LoginError("等待登录超时，请重试")
        return jar
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except (OSError, Exception):  # noqa: BLE001 关窗口失败不影响结果
            pass
        try:
            import shutil
            import time as _time

            for _ in range(5):
                try:
                    shutil.rmtree(profile, ignore_errors=False)
                    break
                except OSError:
                    _time.sleep(0.5)  # 浏览器还没完全退出，文件被占用
        except OSError:
            pass


def browser_login(
    *,
    name: str = "default",
    timeout: float = 240.0,
    log: Callable[[str], None] | None = None,
) -> LoginResult:
    """拉起一个独立的 Edge/Chrome 窗口让用户登录，登录成功后自动读走 cookie。

    用的是独立 user-data-dir（和你日常浏览器完全隔开），关掉窗口即清干净。
    """
    say = log or (lambda _m: None)
    try:
        jar = browser_cookies(
            start_url=PASSPORT_HOME,
            domain_hint="chaoxing",
            ready_key="_uid",
            timeout=timeout,
            log=say,
        )
    except LoginError as exc:
        return LoginResult(False, str(exc))
    CxSession(jar).save(name)
    return LoginResult(
        True, "已从浏览器读取登录态", uid=jar.get("_uid", ""), fid=jar.get("fid", ""), cookies=jar
    )
