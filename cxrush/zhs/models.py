"""知到的数据结构。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ZhsCourse:
    name: str
    course_id: int | str
    secret: str          # recruitAndCourseId，后续接口的入口凭证
    recruit_id: int | None = None
    class_id: int | None = None

    @property
    def key(self) -> str:
        return f"zhs:{self.course_id}"


@dataclass
class ZhsLesson:
    """一个可播放任务点（大节或大节下的小节）。"""

    name: str
    lesson_id: int          # 大节 id（lessonId / bigLessionId）
    video_id: int
    chapter_id: int
    video_sec: int          # 视频总时长（秒）
    small_id: int = 0       # 小节 id（lessonVideoId），0 表示没有小节
    watched: int = 0        # 服务端已记录的 studyTotalTime
    finished: bool = False  # watchState == 1
    watch_state: int = 0

    @property
    def key(self) -> str:
        return f"{self.lesson_id}:{self.small_id or self.video_id}"

    @property
    def playable(self) -> bool:
        return self.video_sec > 0

    @property
    def remain(self) -> int:
        return max(0, self.video_sec - self.watched)

    def progress(self) -> float:
        if not self.video_sec:
            return 1.0 if self.finished else 0.0
        if self.finished:
            return 1.0
        return min(1.0, self.watched / self.video_sec)


@dataclass
class ZhsQuizPoint:
    """视频中途的弹题触发点。"""

    time_sec: int
    question_ids: list = field(default_factory=list)


@dataclass
class ZhsPopupQuestion:
    question_id: int | str
    stem: str
    options: list[dict] = field(default_factory=list)   # [{id, content, result}]
    qtype: str = ""

    def answer_ids(self) -> str:
        """服务端在弹题详情里直接给了 ``result == "1"`` 的选项，取它们即可。"""
        picked = [str(o.get("id")) for o in self.options if str(o.get("result")) == "1"]
        return ",".join(picked)
