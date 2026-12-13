"""从已登录知到的浏览器里抓 Cookie（走 CDP，浏览器要开 --remote-debugging-port）。

用法：
    python tools/zhs_cookie_from_cdp.py --port 9222
    python tools/zhs_cookie_from_cdp.py --port 9222 --name zhs2

它做的事：连上浏览器 → Storage.getCookies → 只留 zhihuishu 的 → 保留每个 Cookie 真实所属域
→ 存成 ``$CXRUSH_HOME/cookies_<name>.json``（v2 分域格式）。

只取 Cookie，不发任何业务请求；导出时把文件权限收到 600。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cxrush.login import _browser_ws_url, _ws_send  # noqa: E402
from cxrush.zhs.session import ZhsSession  # noqa: E402


def fetch_cookies(port: int) -> list[dict]:
    """取浏览器全量 Cookie。

    注意用 ``Storage.getCookies``：浏览器级 ``Network.getAllCookies`` 在这里会返回空列表。
    """
    ws_url = _browser_ws_url(port)
    reply = _ws_send(ws_url, {"id": 1, "method": "Storage.getCookies"})
    cookies = ((reply.get("result") or {}).get("cookies")) or []
    if not cookies:
        reply = _ws_send(ws_url, {"id": 2, "method": "Network.getAllCookies"})
        cookies = ((reply.get("result") or {}).get("cookies")) or []
    return cookies


def main() -> int:
    parser = argparse.ArgumentParser(description="从浏览器调试端口导入知到 Cookie")
    parser.add_argument("--port", type=int, required=True, help="浏览器远程调试端口")
    parser.add_argument("--name", default="zhs", help="账号名（对应 cookies_<name>.json）")
    args = parser.parse_args()

    raw = fetch_cookies(args.port)
    if not raw:
        print("连上了浏览器但没拿到任何 Cookie：确认浏览器是带 --remote-debugging-port 启动的。")
        return 1
    session = ZhsSession.from_cdp(raw, name=args.name)
    if not session.domains:
        print("没抓到 zhihuishu 的 Cookie：先在浏览器里登录知到，再重新运行。")
        return 1
    path = session.save()
    print(f"已保存 {len(raw)} 条 Cookie / {len(session.domains)} 个域 → {path}")
    for domain, jar in sorted(session.domains.items()):
        print(f"  {domain}: {', '.join(sorted(jar))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
