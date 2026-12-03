"""跨层数据结构。解析层产出它们，引擎层只吃它们。"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class TaskKind(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"
    DOC = "doc"
    WORK = "work"      # 章节测验 / 作业
    READ = "read"
    UNKNOWN = "unknown"


class Course(BaseModel):
    course_id: str
    class_id: str
    cpi: str = ""
    name: str = ""
    teacher: str = ""

    @property
    def key(self) -> str:
        return f"{self.course_id}_{self.class_id}"


class Chapter(BaseModel):
    chapter_id: str
    name: str = ""
    index: int = 0
    finished: bool = False


class TaskPoint(BaseModel):
    object_id: str = ""
    job_id: str = ""
    kind: TaskKind = TaskKind.UNKNOWN
    name: str = ""
    duration: float = 0.0       # 秒，来自 ananas/status 或 cards.attDuration
    work_id: str = ""
    finished: bool = False
    chapter_id: str = ""
    # cards 接口随视频下发的签名串，心跳时原样回传即可（含 nodeId/cpi/rt/v/enc 等）
    other_info: str = ""
    play_time: float = 0.0      # 服务端记录已观看秒数
    att_duration_enc: str = ""  # 加密后的总时长，心跳 form 里要带
    face_capture_enc: str = ""  # 人脸抓拍签名，心跳 form 里的 videoFaceCaptureEnc
    # ---- 测验 / 作业节点专用 ----
    enc: str = ""               # 章节测验卡片下发的 enc，api/work 与交卷都要带
    work_type: str = ""         # workA=章节测验, workB=作业
    mid: str = ""               # cards 里的 media id，work 模块用它定位节点
    ktoken: str = ""            # cards.defaults.ktoken，api/work 的必需参数
    origin_job_id: str = ""     # cards 里的 work-<hex>，api/work 的 originJobId
    jtoken: str = ""            # 文档/PPT 任务点的 job token，/job/document 要带

    @property
    def playable(self) -> bool:
        return self.kind in (TaskKind.VIDEO, TaskKind.AUDIO)

    @property
    def readable(self) -> bool:
        """文档 / PPT 任务点：一次请求就能标记完成，没有时长概念。"""
        return self.kind is TaskKind.DOC


class QuestionType(str, Enum):
    SINGLE = "single"
    MULTI = "multi"
    JUDGE = "judge"
    FILL = "fill"
    ESSAY = "essay"
    UNKNOWN = "unknown"


class Option(BaseModel):
    label: str          # A / B / C ...
    text: str = ""


class Question(BaseModel):
    index: int
    stem: str
    type: QuestionType = QuestionType.UNKNOWN
    options: list[Option] = Field(default_factory=list)
    answer: str = ""            # 归一化后的答案：选项字母串 / true|false / 文本
    score: float = 0.0
    raw_id: str = ""            # 页面上 hidden input 的名字，比如 question0
    answer_field: str = ""      # 提交表单里答案字段名，比如 answer0
    question_field: str = ""    # 提交表单里题目 id 字段名，比如 question0

    def normalized_stem(self) -> str:
        """去空白、去题号、去括号内分值，用于题库去重。"""
        text = "".join(self.stem.split())
        for ch in "（）()【】[]":
            text = text.replace(ch, "")
        return text


class Quiz(BaseModel):
    work_id: str
    title: str = ""
    questions: list[Question] = Field(default_factory=list)
    attempts_left: int | None = None   # None = 未知/不限
    best_score: float | None = None
    total_score: float = 0.0
    # 页面上的全部 hidden 字段原样保留，交卷时整体回传：
    # 这样即使超星改了字段名，只要 answer*/question* 前缀不变就还能用。
    form_fields: dict[str, str] = Field(default_factory=dict)
    # 作答页地址与 form1 的 action（含 _classId/courseid/token/workid 等 query）
    page_url: str = ""
    action: str = ""
    answer_id: str = ""
    relation_id: str = ""


class Beat(BaseModel):
    """一次心跳上报。clip 是本次声称的播放进度，sleep 是下一次之前的等待秒数。"""

    clip: float
    playing: float
    sleep: float
    final: bool = False
