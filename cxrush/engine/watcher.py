"""任务点观察器：把一个视频任务点刷到服务端确认通过（isPassed）。

实测结论（2026-12 真机，四史课程）：
  * playTime 是「最后一次上报的 playingTime」，服务端接受任意大的跃迁，
    但它不等于完成判定；
  * 完成判定用的是一份按时长累计的观看量，短时间内的重复上报不叠加，
    实际速率约等于墙钟 1x（10 分钟跑完 10 个任务点，每个只长了 ~600s）；
  * 心跳响应里的 isPassed 不可靠（真播放器播到片尾也是 false），
    唯一可信的判据是章节卡片（cards）里的 isPassed。

因此这里的策略是：保持自然节奏（默认 30s 一拍、每次 +60s），
多任务点并行 —— 并行度才是总时长的除数；完成状态只认 cards 的 isPassed，
beat 响应里的 isPassed 一律忽略（实测是假的）。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ..api import course as course_api
from ..api import video as video_api
from ..models import Course, TaskPoint
from ..session import CxSession


@dataclass
class WatchConfig:
    jump: float = 60.0         # 单次上报往前推多少秒（服务端每拍最多认 60s）
    interval: float = 1.5      # 两次上报之间的墙钟间隔
    jitter: float = 0.3        # 间隔随机抖动上限，避免整齐划一
    max_beats: int = 400
    check_every: int = 20      # 每 N 拍回读一次 cards 确认（约 30s）
    slack: float = 60.0        # 累计墙钟超过 duration 后再多等这么久
    dry_run: bool = False


@dataclass
class WatchResult:
    task: TaskPoint
    passed: bool = False
    beats: int = 0
    played: float = 0.0
    duration: float = 0.0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.task.name or self.task.object_id


def _server_state(session: CxSession, course: Course, task: TaskPoint) -> tuple[float, bool]:
    """回读 cards，拿服务端认可的 playTime 与 isPassed。"""
    fresh = course_api.collect_taskpoints(session, course, task.chapter_id)
    for item in fresh:
        if item.object_id == task.object_id:
            return item.play_time, item.finished
    return task.play_time, task.finished


def watch_task(
    session: CxSession,
    course: Course,
    task: TaskPoint,
    cfg: WatchConfig,
    log: Callable[[str], None] = lambda _m: None,
) -> WatchResult:
    result = WatchResult(task=task)
    referer = course_api.cards_url(course, task.chapter_id)

    status = video_api.video_status(session, task.object_id, referer)
    duration = video_api.duration_of(status) or task.duration
    dtoken = str(status.get("dtoken") or "")
    result.duration = duration
    if duration <= 0:
        result.errors.append("时长为 0")
        return result

    playing = min(task.play_time, duration)
    result.played = playing
    started = time.monotonic()
    log(f"{task.name}: 时长 {duration:.0f}s，服务端已记 {playing:.0f}s，按 {cfg.interval:.0f}s/拍 推进")

    if task.finished:
        result.passed = True
        return result

    hinted = False
    last_check = started
    check_interval = max(10.0, min(15.0, cfg.interval * max(1, cfg.check_every)))
    # 服务端每拍最多认 60s 进度，理论墙钟 = duration / 60 * interval；
    # 但它还要等一次自己的落库/异步结算（实测同一个任务点 35s 记录、100s 才判绿），
    # 所以预算给足 10 倍 + 180s 兜底，宁可多打几拍也不要提前放弃。
    step = cfg.jump if cfg.jump > 0 else duration
    budget = max(180.0, duration / min(60.0, step) * cfg.interval * 10) + cfg.slack

    for index in range(cfg.max_beats):
        elapsed = time.monotonic() - started
        if elapsed > budget:
            log(f"  ⚠ 墙钟 {elapsed:.0f}s 超过预算 {budget:.0f}s，放弃（服务端可能不认）")
            break

        # 严格 60s 一拍：服务端对单拍计入量有上限（约 60s），
        # 加大 jump 不会更快（实测 120/300 都被削回 60），只能靠缩短间隔。
        playing = min(duration, playing + step)
        beat = video_api.build_beat(duration, playing)
        if cfg.dry_run:
            result.beats += 1
            log(f"  [dry] playingTime={int(playing)}")
            if playing >= duration:
                break
            continue

        try:
            resp = video_api.report(
                session, course, task, beat, duration=duration, dtoken=dtoken, referer=referer
            )
        except Exception as exc:  # 网络/解析异常都不该打断其它任务点
            result.errors.append(f"beat#{index}: {exc}")
            log(f"  beat#{index} 异常: {exc}")
            time.sleep(cfg.interval)
            continue

        result.beats += 1
        result.played = playing

        # beat 响应里的 isPassed 是假的：实测报 true 时 cards 的 isPassed 仍是
        # None（1216691911/1216691912/1216691917/1216691924 全部如此）。
        # 所以这里只记一笔，绝不拿它当完成依据 —— 完成只认 cards。
        if video_api.is_passed(resp) and not hinted:
            hinted = True
            log(f"  第 {result.beats} 拍 beat 声称 isPassed（不可信，继续等 cards 确认）")

        # 片尾之后不会再有新信息，只能等服务端把累计量算够
        now = time.monotonic()
        if now - last_check >= check_interval:
            last_check = now
            try:
                server_play, passed = _server_state(session, course, task)
            except Exception:
                server_play, passed = playing, False
            result.played = max(result.played, server_play)
            if passed:
                result.passed = True
                log(f"  cards 确认完成（服务端 {server_play:.0f}s）")
                break
            log(
                f"    [{result.beats:>2} 拍] 服务端 {server_play:.0f}/{duration:.0f}s"
                f" · 墙钟 {now - started:.0f}s（{(now - started) / duration:.2f}x）"
            )

        time.sleep(cfg.interval + _jitter(cfg.jitter))

    result.seconds = time.monotonic() - started
    return result


def _jitter(limit: float) -> float:
    import random

    return random.uniform(0, limit) if limit > 0 else 0.0


def collect_video_tasks(
    session: CxSession, course: Course, chapter: str | None = None
) -> list[TaskPoint]:
    """待刷的视频任务点。

    ``duration == 0`` 的是文档/音频/表格类任务点（``.xls``/``.docx``/``.pptx``），
    走不了视频心跳，这里直接排除，由后面的文档通道单独处理。
    """
    tasks = course_api.collect_taskpoints(session, course, chapter)
    return [t for t in tasks if t.playable and not t.finished and (t.duration or 0) > 0]


def run_parallel(
    session: CxSession,
    course: Course,
    tasks: list[TaskPoint],
    cfg: WatchConfig,
    *,
    workers: int = 8,
    log: Callable[[str], None] = lambda _m: None,
) -> list[WatchResult]:
    """并行跑一批任务点，返回全部结果（顺序与输入一致）。"""
    from concurrent.futures import ThreadPoolExecutor

    results: list[WatchResult | None] = [None] * len(tasks)
    lock = threading.Lock()

    def _safe_log(msg: str) -> None:
        with lock:
            log(msg)

    def _run(i: int, task: TaskPoint) -> None:
        try:
            results[i] = watch_task(session, course, task, cfg, _safe_log)
        except Exception as exc:
            results[i] = WatchResult(task=task, errors=[str(exc)])
            _safe_log(f"{task.name}: 整体失败 {exc}")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i, task in enumerate(tasks):
            pool.submit(_run, i, task)

    return [r for r in results if r is not None]


__all__ = [
    "WatchConfig",
    "WatchResult",
    "watch_task",
    "run_parallel",
    "collect_video_tasks",
]
