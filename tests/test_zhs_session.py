"""知到会话的 Cookie 处理：分域落盘、CDP 导入、扁平兜底。"""

from __future__ import annotations

from cxrush.zhs.session import ZhsSession, parse_cookie_string


def test_parse_cookie_string_handles_paste_noise():
    jar = parse_cookie_string('  jt-cas=abc ; CASTGC="d=e";\nrand=1')
    assert jar["jt-cas"] == "abc"
    assert jar["CASTGC"] == "d=e"
    assert jar["rand"] == "1"


def test_save_keeps_domains_and_load_restores_them(tmp_path, monkeypatch):
    monkeypatch.setenv("CXRUSH_HOME", str(tmp_path))
    domains = {
        "studyservice-api.zhihuishu.com": {"acw_tc": "s", "SESSION": "s1"},
        "onlineservice-api.zhihuishu.com": {"acw_tc": "o", "SESSION": "o1"},
        ".zhihuishu.com": {"jt-cas": "jt"},
    }
    session = ZhsSession(domains=domains, name="zhs")
    path = session.save()

    raw = path.read_text(encoding="utf-8")
    assert '"domains"' in raw and "studyservice-api" in raw

    again = ZhsSession.load("zhs")
    assert again.domains["studyservice-api.zhihuishu.com"]["SESSION"] == "s1"
    assert again.domains["onlineservice-api.zhihuishu.com"]["SESSION"] == "o1"
    assert again.jt_cas == "jt"


def test_flat_cookie_file_still_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("CXRUSH_HOME", str(tmp_path))
    (tmp_path / "cookies_zhs.json").write_text('{"jt-cas": "abc", "SESSION": "x"}', encoding="utf-8")
    session = ZhsSession.load("zhs")
    assert session.jt_cas == "abc"
    assert session.domains == {}          # 老格式没有分域信息
    # 扁平 Cookie 会按宿主域兜底下发，至少保证请求带上 jt-cas
    sent = [c for c in session.client.cookies.jar if c.name == "jt-cas"]
    assert sent and all(c.value == "abc" for c in sent)


def test_from_cdp_groups_by_domain():
    raw = [
        {"name": "acw_tc", "value": "a", "domain": ".zhihuishu.com"},
        {"name": "SESSION", "value": "s", "domain": "studyservice-api.zhihuishu.com"},
        {"name": "irrelevant", "value": "x", "domain": "example.com"},
    ]
    session = ZhsSession.from_cdp(raw)
    assert set(session.domains) == {"zhihuishu.com", "studyservice-api.zhihuishu.com"}
    assert session.domains["studyservice-api.zhihuishu.com"] == {"SESSION": "s"}
