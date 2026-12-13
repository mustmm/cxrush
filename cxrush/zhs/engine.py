"""知到的刷课引擎：把"看视频"拆成一段段学时上报。

上报节奏（``span`` 秒一段）来自前端实现：每段提交一次
``saveDatabaseIntervalTimeV2``，四个字段里只有 ``courseId`` 是明文。
服务端按段累加 ``studyTotalTime``，所以提速靠缩短两次上报之间的**等待**，
不靠伪造时间——伪造的时间戳字段（``dateFormate``）服务端并不校验。

一个视频跑完要 ``video_sec / span`` 次上报；以 10 秒一段、4 倍速为例，
一小时的课约 15 分钟跑完。想更快就调 ``--speed``，但段数与间隔的乘积
低于服务的风控阈值时可能返回"操作过于频繁"，引擎会自动退避。
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from . import api
from .crypto import clock, playing_encrypt, watch_point
from .models import ZhsCourse, ZhsLesson
from .session import ZhsError, ZhsSession

ZHS_PLATFORM_NAME = "知到 / 智慧树"

Log = Callable[[str], None]


def _noop(_: str) -> None:
    return None


@dataclass
class WatchOutcome:
    lesson: str
    ok: bool = False
    played: int = 0          # 实际推到的秒数
    total: int = 0           # 视频总长
    blocks: int = 0          # 上报次数
    popups: int = 0          # 弹题作答次数
    seconds: float = 0.0     # 墙钟耗时
    error: str = ""

    @property
    def speed(self) -> float:
        return (self.played / self.seconds) if self.seconds else 0.0

    def line(self) -> str:
        head = "通过" if self.ok else "失败"
        tail = f" · {self.error}" if self.error else ""
        return (
            f"{head} {self.lesson}：{self.blocks} 段 / {self.played}s"
            f"（{self.seconds:.0f}s，{self.speed:.1f}x）{tail}"
        )


def _clone_session(base: ZhsSession) -> ZhsSession:
    """每个线程一个 client；分域 Cookie 必须原样带走，否则网关会当成未登录直接 500。"""
    return ZhsSession(
        dict(base.cookies),
        domains=base.domains,
        name=base.name,
        min_interval=base.min_interval,
    )


def watch_lesson(
    session: ZhsSession,
    course: ZhsCourse,
    lesson: ZhsLesson,
    *,
    speed: float = 4.0,
    span: int = 10,
    popups: bool = True,
    log: Log = _noop,
    max_retry: int = 8,
) -> WatchOutcome:
    """把一个任务点推到 `video_sec`。"""
    started = time.monotonic()
    outcome = WatchOutcome(lesson=lesson.name or lesson.key, total=lesson.video_sec)
    if lesson.finished or lesson.video_sec <= 0:
        outcome.ok = True
        outcome.played = lesson.video_sec
        return outcome

    try:
        dto = api.prelearning(session, course, lesson)
    except Exception as exc:  # noqa: BLE001 - 单点失败不影响整门课
        outcome.error = f"prelearningNote: {exc}"
        outcome.seconds = time.monotonic() - started
        return outcome

    token_id = dto.get("id")
    watched = int(dto.get("studyTotalTime") or lesson.watched or 0)
    log(f"  {outcome.lesson}：服务端已记录 {watched}/{lesson.video_sec}s")

    points = []
    if popups:
        try:
            points = api.popup_points(session, course, lesson)
            if points:
                log(f"  {outcome.lesson}：{len(points)} 个弹题点 " + "/".join(str(p.time_sec) for p in points))
        except Exception as exc:  # noqa: BLE001
            log(f"  {outcome.lesson}：弹题点获取失败（忽略）：{exc}")

    sleep_for = max(0.0, float(span) / max(1.0, float(speed)))
    handled: set[int] = set()
    total = lesson.video_sec
    duration_token = _prime_uuid(session) + "zhs"

    while watched < total:
        end = min(total, watched + span)
        wp = watch_point(end, span)
        encoded = playing_encrypt(
            [
                course.recruit_id,
                lesson.lesson_id,
                lesson.small_id or 0,
                lesson.video_id,
                lesson.chapter_id,
                "0",
                min(span, end - watched),
                end,
                clock(end),
                duration_token,
            ]
        )
        ok = False
        last_error = ""
        for attempt in range(max_retry):
            try:
                api.report(session, course, token_id, wp, encoded)
                ok = True
                break
            except ZhsError as exc:
                last_error = str(exc)
                if "多窗口" in last_error:
                    # 知到按账号查"同时播放的窗口数"，并发>1 会被判多窗口，重试也没用
                    outcome.error = last_error
                    break
                log(f"  {outcome.lesson}：上报重试 {attempt + 1}/{max_retry} · {last_error}")
                time.sleep(min(30.0, 2.0 * (attempt + 1)))
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                log(f"  {outcome.lesson}：上报重试 {attempt + 1}/{max_retry} · {last_error}")
                time.sleep(min(30.0, 2.0 * (attempt + 1)))
        if not ok:
            outcome.error = outcome.error or f"上报始终失败：{last_error}"
            break

        outcome.blocks += 1
        watched = end
        outcome.played = watched

        for point in points:
            if point.time_sec in handled or not (0 < point.time_sec <= watched):
                continue
            handled.add(point.time_sec)
            try:
                questions = api.popup_questions(session, lesson, point.question_ids)
                for question in questions:
                    api.popup_submit(session, course, lesson, question)
                outcome.popups += len(questions)
                log(f"  {outcome.lesson}：第 {point.time_sec}s 弹题 {len(questions)} 道，已按服务端答案提交")
            except Exception as exc:  # noqa: BLE001
                log(f"  {outcome.lesson}：弹题处理失败：{exc}")

        if watched < total:
            time.sleep(sleep_for)

    outcome.ok = watched >= total
    outcome.seconds = time.monotonic() - started
    return outcome


_uuid_cache: dict[int, str] = {}


def _prime_uuid(session: ZhsSession) -> str:
    if id(session) not in _uuid_cache:
        _uuid_cache[id(session)] = str(api.whoami(session).get("uuid") or "")
    return _uuid_cache[id(session)]


def watch_course(
    session: ZhsSession,
    course: ZhsCourse,
    *,
    speed: float = 4.0,
    span: int = 10,
    workers: int = 3,
    popups: bool = True,
    limit: int | None = None,
    log: Log = _noop,
    progress: Callable[[WatchOutcome], None] | None = None,
) -> list[WatchOutcome]:
    """把一门课里所有没看完的视频跑完。"""
    lessons = api.lessons_of(session, course)
    _prime_uuid(session)
    todo = [item for item in lessons if item.playable and not item.finished]
    if limit:
        todo = todo[:limit]
    if not todo:
        log("没有待刷的视频任务点")
        return []

    remain = sum(item.remain for item in todo)
    log(
        f"待刷 {len(todo)} 个任务点 · 共 {remain / 3600:.2f}h · "
        f"并发 {workers} · {span}s/段 · {speed:g}x"
    )

    outcomes: list[WatchOutcome] = []
    lock = threading.Lock()

    def task(lesson: ZhsLesson) -> WatchOutcome:
        local = _clone_session(session)
        try:
            result = watch_lesson(
                local, course, lesson, speed=speed, span=span, popups=popups, log=log
            )
            if result.ok:
                result.ok = _confirm(local, course, lesson)
            return result
        finally:
            local.close()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(task, item): item for item in todo}
        for future in as_completed(futures):
            result = future.result()
            with lock:
                outcomes.append(result)
            log(result.line())
            if progress:
                progress(result)

    return outcomes


def _confirm(session: ZhsSession, course: ZhsCourse, lesson: ZhsLesson) -> bool:
    """以服务端 ``watchState`` 为准，别信上报返回值。"""
    try:
        fresh = api.lessons_of(session, course)
    except Exception:  # noqa: BLE001
        return False
    for item in fresh:
        if item.key == lesson.key:
            return item.finished
    return False
