"""视频任务点：取 duration/dtoken → 造心跳 → 上报。

协议（2026-12 真机实测，GET 而非 POST，路径里带的是 cpi 与 dtoken，不是 uid/clazzid）：

    GET {mooc1}/mooc-ans/multimedia/log/a/{cpi}/{dtoken}
        ?clazzId=&playingTime=&duration=&clipTime=0_<dur>&objectId=
        &otherInfo=<cards 下发的 nodeId_...-enc_...>&courseId=&jobid=&userid=
        &isdrag=0&view=pc&enc=<签名>&rt=0.9&videoFaceCaptureEnc=
        &dtype=Video&_t=<ms>&attDuration=&attDurationEnc=&courseEngineInfo=false

服务端对「同一任务点 + 60s 内」的重复提交不累计时长，所以加速靠放大单次
上报的 playingTime 跃迁，而不是提高请求频率。
"""
from __future__ import annotations

import re
import time
from typing import Any

from ..constants import HOST, PASS_RATIO, VIDEO_ENC_SALT
from ..crypto import other_info, video_enc
from ..models import Beat, Course, TaskPoint
from ..session import CxSession

__all__ = [
    "cards_referer",
    "video_status",
    "duration_of",
    "build_beat",
    "report",
    "is_passed",
    "pass_target",
    "dtype_of",
]

_AUDIO_EXT = (".mp3", ".m4a", ".wma", ".aac", ".wav", ".ogg", ".amr")


def dtype_of(task: TaskPoint) -> str:
    """心跳的 dtype：音频任务点必须报 Audio，报 Video 会被记下 playTime 但永不判完成。"""
    name = (task.name or "").lower()
    if name.endswith(_AUDIO_EXT) or "ds_d-" in (task.other_info or ""):
        return "Audio"
    return "Video"


def build_beat(duration: float, playing: float, *, sleep: float = 0.0) -> Beat:
    """造一拍心跳。

    播放器真机的行为是：clipTime 恒为 "0_<整段时长>"（不是当前进度），
    只有 playingTime 单调前进，所以 clip 直接取 duration。
    """
    total = float(duration)
    return Beat(
        clip=total,
        playing=min(max(0.0, float(playing)), total),
        sleep=sleep,
    )


def cards_referer(course: Course, chapter_id: str) -> str:
    """心跳 / 状态接口要求的 Referer：章节卡片 iframe 的 URL。"""
    from .course import cards_url

    return cards_url(course, chapter_id)


def video_status(s: CxSession, object_id: str, referer: str | None = None) -> dict[str, Any]:
    """ananas/status 返回 duration / dtoken，是心跳的必填前置。"""
    url = f"{HOST['mooc1']}/ananas/status/{object_id}"
    return s.get_json(
        url,
        params={"k": s.fid, "flag": "normal"},
        headers={"Referer": referer or "https://mooc1.chaoxing.com/"},
    )


def duration_of(status: dict[str, Any]) -> float:
    for key in ("duration", "dtoken_duration", "videoDuration"):
        try:
            value = float(status.get(key) or 0)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return 0.0


def _rt_of(payload: str) -> str:
    match = re.search(r"rt_([0-9.]+)", payload or "")
    return match.group(1) if match else "0.9"


def report(
    s: CxSession,
    course: Course,
    task: TaskPoint,
    beat: Beat,
    *,
    duration: float,
    dtoken: str = "",
    referer: str | None = None,
    is_drag: int = 0,
) -> dict[str, Any]:
    """发一条心跳。clipTime 固定 "0_<duration>"（播放器对整段视频就是这么报的）。"""
    if not task.other_info:
        # 没有服务端下发的签名串就自己拼，需要真机校准，否则抛 NotCalibrated
        task.other_info = other_info(
            clip_time=beat.clip,
            duration=duration,
            playing_time=beat.playing,
            job_id=task.job_id,
            object_id=task.object_id,
            user_id=s.uid,
        )

    clip_time = f"0_{int(beat.clip)}"
    playing = int(beat.playing)
    # cards 下发的 otherInfo 尾部带了 "&courseId=xxxx"，那是独立 query 参数，
    # 直接塞进 otherInfo 会让服务端拿到一个多出后缀的签名串 → 403。
    payload = (task.other_info or "").split("&")[0]
    enc = video_enc(
        clazz_id=course.class_id,
        user_id=s.uid,
        job_id=task.job_id,
        object_id=task.object_id,
        playing_time=playing,
        duration=int(duration),
        clip_time=clip_time,
    )

    url = f"{HOST['mooc1']}/mooc-ans/multimedia/log/a/{course.cpi}/{dtoken}"
    params = {
        "clazzId": course.class_id,
        "playingTime": playing,
        "duration": int(duration),
        "clipTime": clip_time,
        "objectId": task.object_id,
        "otherInfo": payload,
        "courseId": course.course_id,
        "jobid": task.job_id,
        "userid": s.uid,
        "isdrag": is_drag,
        "view": "pc",
        "enc": enc,
        "rt": _rt_of(payload),
        "videoFaceCaptureEnc": task.face_capture_enc,
        "dtype": dtype_of(task),
        "_t": int(time.time() * 1000),
        "attDuration": int(duration),
        "attDurationEnc": task.att_duration_enc,
        "courseEngineInfo": "false",
    }
    resp = s.get(
        url,
        params=params,
        headers={
            "Referer": referer or cards_referer(course, task.chapter_id),
            "Content-Type": "application/json",
        },
    )
    try:
        return resp.json()
    except ValueError:
        return {"status": False, "raw": resp.text[:300]}


def is_passed(result: dict[str, Any]) -> bool:
    """服务端确认任务点完成的几种返回形态。"""
    if not isinstance(result, dict):
        return False
    if result.get("isPassed") is True:
        return True
    if str(result.get("isPassed")).lower() == "true":
        return True
    return str(result.get("status")) in ("true", "1")


def pass_target(duration: float, ratio: float = PASS_RATIO) -> float:
    """任务点通过所需的最短观看秒数。"""
    return max(1.0, duration * ratio)
