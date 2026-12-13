"""知到刷课引擎的逻辑测试：把 api 层替换成假实现，只验证节奏和参数。"""

from __future__ import annotations

import pytest

from cxrush.zhs import api, engine
from cxrush.zhs.models import ZhsCourse, ZhsLesson, ZhsPopupQuestion, ZhsQuizPoint
from cxrush.zhs.session import ZhsSession


class FakeSession:
    def __init__(self) -> None:
        self.cookies = {"jt-cas": "fake"}
        self.name = "zhs"
        self.min_interval = 0.0
        self.closed = False

    def close(self) -> None:
        self.closed = True


@pytest.fixture()
def wired(monkeypatch):
    calls = {"pre": 0, "report": [], "popup": [], "submit": [], "who": 0}

    monkeypatch.setattr(engine, "time", engine.time)
    monkeypatch.setattr(api, "whoami", lambda s: calls.__setitem__("who", calls["who"] + 1) or {"uuid": "U1"})
    monkeypatch.setattr(
        api,
        "prelearning",
        lambda s, c, l: calls.__setitem__("pre", calls["pre"] + 1) or {"id": 778899, "studyTotalTime": 20},
    )
    monkeypatch.setattr(api, "popup_points", lambda s, c, l: [ZhsQuizPoint(time_sec=20, question_ids=[1])])

    def fake_questions(s, lesson, ids):
        calls["popup"].append(list(ids))
        return [ZhsPopupQuestion(question_id=1, stem="?", options=[{"id": 11, "result": "1"}, {"id": 12, "result": "0"}])]

    def fake_report(s, course, token_id, wp, encoded):
        calls["report"].append((token_id, wp, encoded))
        return {"code": 0, "message": "成功"}

    monkeypatch.setattr(api, "popup_questions", fake_questions)
    monkeypatch.setattr(api, "popup_submit", lambda s, c, l, q: calls["submit"].append(q.answer_ids()) or {"code": 0})
    monkeypatch.setattr(api, "report", fake_report)
    monkeypatch.setattr(engine.time, "sleep", lambda *_: None)
    return calls


def _lesson(sec=40, watched=0):
    return ZhsLesson(
        name="第一节",
        lesson_id=1001,
        video_id=2002,
        chapter_id=3003,
        video_sec=sec,
        small_id=0,
        watched=watched,
    )


def test_watch_lesson_pushes_blocks_until_end(wired):
    session = FakeSession()
    course = ZhsCourse(name="课", course_id=9, secret="s", recruit_id=77)
    outcome = engine.watch_lesson(session, course, _lesson(40, 20), speed=1.0, span=10, popups=True)

    assert outcome.ok is True
    assert outcome.played == 40
    assert outcome.blocks == 2                      # 20→30、30→40
    assert wired["pre"] == 1
    assert [r[0] for r in wired["report"]] == [778899, 778899]
    # watch_point 每段 2+span 个采样点，且第二段接着时间轴
    assert wired["report"][0][1] == "0,1,6,6,6,7,7,7,7,7,8,8"
    assert wired["report"][1][1] == "0,1,8,8,8,9,9,9,9,9,10,10"
    # 弹题在第 20s 触发一次，答案取服务端标记 result=1 的选项
    assert wired["popup"] == [[1]]
    assert wired["submit"] == ["11"]


def test_watch_lesson_skips_finished(wired):
    session = FakeSession()
    course = ZhsCourse(name="课", course_id=9, secret="s", recruit_id=77)
    lesson = _lesson(40)
    lesson.finished = True
    outcome = engine.watch_lesson(session, course, lesson, speed=1.0, span=10, popups=True)
    assert outcome.ok is True
    assert wired["pre"] == 0 and wired["report"] == []


def test_watch_lesson_stops_on_multi_window(wired, monkeypatch):
    """code -10「疑是多窗口观看」是账号级风控，重试无用，应当立刻放弃。"""
    attempts = {"n": 0}

    def multi(*_a, **_k):
        attempts["n"] += 1
        raise engine.ZhsError("上报失败：{'code': -10, 'message': '疑是多窗口观看'}")

    monkeypatch.setattr(api, "report", multi)
    session = FakeSession()
    course = ZhsCourse(name="课", course_id=9, secret="s", recruit_id=77)
    outcome = engine.watch_lesson(session, course, _lesson(40), speed=1.0, span=10, popups=False, max_retry=8)
    assert outcome.ok is False
    assert "多窗口" in outcome.error
    assert attempts["n"] == 1      # 不重试
    assert outcome.blocks == 0


def test_clone_session_keeps_domain_cookies(wired):
    """并发线程复制会话时必须带上分域 Cookie，否则网关当未登录返回 500。"""
    base = ZhsSession(
        {"jt-cas": "jt"},
        domains={"studyservice-api.zhihuishu.com": {"SESSION": "s1"}},
        name="zhs",
    )
    clone = engine._clone_session(base)
    assert clone.domains["studyservice-api.zhihuishu.com"]["SESSION"] == "s1"
    assert clone.name == "zhs"


def test_watch_lesson_retries_then_fails(wired, monkeypatch):
    attempts = {"n": 0}

    def boom(*_a, **_k):
        attempts["n"] += 1
        raise RuntimeError("操作过于频繁")

    monkeypatch.setattr(api, "report", boom)
    session = FakeSession()
    course = ZhsCourse(name="课", course_id=9, secret="s", recruit_id=77)
    outcome = engine.watch_lesson(
        session, course, _lesson(40), speed=1.0, span=10, popups=False, max_retry=3
    )
    assert outcome.ok is False
    assert "上报始终失败" in outcome.error
    assert attempts["n"] == 3   # 同一段重试 max_retry 次后才放弃整个任务点
    assert outcome.blocks == 0
