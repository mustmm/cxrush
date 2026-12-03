"""心跳序列生成。

把「倍速」定义成 clipTime 增量 / 实际等待时间。服务端去重窗口是 60s，
所以单次跨度直接顶到 MAX_CLIP_JUMP，用「少而大」的上报换速度，
而不是高频小步——后者会被丢进去重窗口里白白浪费请求。
"""
from __future__ import annotations

import random

from ..constants import MAX_CLIP_JUMP
from ..models import Beat


def plan(
    duration: float,
    speed: float = 8.0,
    *,
    max_jump: float = MAX_CLIP_JUMP,
    jitter: float = 0.15,
    seed: int | None = None,
) -> list[Beat]:
    duration = max(1.0, float(duration))
    speed = max(0.2, float(speed))
    rng = random.Random(seed)

    interval = max(3.0, min(60.0, max_jump / speed))
    beats: list[Beat] = []
    clip = 0.0
    playing = 0.0

    while clip < duration - 1e-6:
        step = min(max_jump, speed * interval * (1 + rng.uniform(-jitter, jitter)))
        clip = min(duration, clip + step)
        playing += interval * (1 + rng.uniform(-0.05, 0.05))
        final = clip >= duration - 1e-6
        beats.append(
            Beat(
                clip=round(clip, 1),
                playing=round(min(playing, duration), 1),
                sleep=0.0 if final else round(interval, 1),
                final=final,
            )
        )
    return beats


def estimate_seconds(duration: float, speed: float = 8.0) -> float:
    return sum(beat.sleep for beat in plan(duration, speed))


def summarize(duration: float, speed: float = 8.0) -> str:
    beats = plan(duration, speed)
    wall = sum(b.sleep for b in beats)
    return f"{len(beats)} 次心跳 / 约 {wall / 60:.1f} 分钟跑完 {duration / 60:.0f} 分钟素材"
