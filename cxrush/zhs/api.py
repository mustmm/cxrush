"""知到接口封装（学服 + 课程 + 弹题）。

字段名全部来自抓包/开源实现，混淆字段保持原样（``ewssw`` 等），
避免看起来更"干净"却对不上服务端。
"""

from __future__ import annotations

import base64
import time
from typing import Any, Iterable

from .crypto import secret
from .models import ZhsCourse, ZhsLesson, ZhsPopupQuestion, ZhsQuizPoint
from .session import (
    API_F,
    API_T,
    ONLINE_API,
    ZhsError,
    ZhsSession,
)

# 课程列表接口的这个空载荷在前端是写死的密文，先按参考实现直接用。
_EMPTY_COURSE_SECRET = "NEuH3llD9woD4DQgu0k6Uvp5yyo8WT84Dq5lU2iPwvgKNatePzJ+vu/4PRaNYy+K"


def now_ms() -> int:
    return int(time.time() * 1000)


def _ok(payload: dict) -> bool:
    code = payload.get("code")
    if code in (0, "0", 200, "200"):
        return True
    if payload.get("status") in (True, 200, "200"):
        return True
    return str(payload.get("message", "")).strip() in {"成功", "success", "ok"}


def whoami(s: ZhsSession) -> dict:
    """``getLoginUserInfo``：既验证 Cookie，也拿到上报要用到的 ``uuid``。

    学生端走 ``/t/`` 网关才有 uuid，``/f/`` 只会回空对象；老账号反过来，所以两头都试一遍。
    """
    last: dict = {}
    for base in (API_T, API_F):
        try:
            payload = s.get_json(f"{base}/login/getLoginUserInfo", {"dateFormate": now_ms()})
        except ZhsError:
            continue
        last = payload
        data = payload.get("data") or {}
        if data.get("uuid"):
            return data
    raise ZhsError(f"未登录或 Cookie 失效：{str(last)[:200]}")


def list_courses(s: ZhsSession) -> list[ZhsCourse]:
    """我的课程。返回的 ``secret`` 就是后续所有接口的 ``recruitAndCourseId``。"""
    url = f"{ONLINE_API}/student/course/share/queryShareCourseInfo"
    stamp = now_ms()
    payload = s.post_form(url, {"secretStr": _EMPTY_COURSE_SECRET, "date": str(stamp)})
    if not (payload.get("result") or {}).get("courseOpenDtos"):
        # 有些账号这个接口需要自加密的空载荷，试一次
        payload = s.post_form(
            url,
            {
                "secretStr": secret({"recruitAndCourseId": "", "dateFormate": stamp}),
                "date": str(stamp),
            },
        )
    result = payload.get("result") or {}
    courses: list[ZhsCourse] = []
    for item in result.get("courseOpenDtos") or []:
        courses.append(
            ZhsCourse(
                name=str(item.get("courseName") or item.get("name") or "未命名课程"),
                course_id=item.get("courseId") or item.get("recruitId") or "",
                secret=str(item.get("secret") or ""),
            )
        )
    return courses


def open_course(s: ZhsSession, course: ZhsCourse) -> ZhsCourse:
    """``queryCourse``：课程页打开时前端调的就是它，拿 recruitId。"""
    payload = s.post_secret(
        f"{API_T}/learning/queryCourse",
        {"recruitAndCourseId": course.secret, "dateFormate": now_ms()},
    )
    data = payload.get("data") or {}
    course.recruit_id = data.get("recruitId") or course.recruit_id
    info = data.get("courseInfo") or {}
    if info.get("courseId"):
        course.course_id = info["courseId"]
    if info.get("classId"):
        course.class_id = info["classId"]
    return course


def video_chapters(s: ZhsSession, course: ZhsCourse) -> list[dict]:
    payload = s.post_secret(
        f"{API_T}/learning/videolist",
        {"recruitAndCourseId": course.secret, "dateFormate": now_ms()},
    )
    data = payload.get("data") or {}
    course.recruit_id = data.get("recruitId") or course.recruit_id
    if data.get("courseId"):
        course.course_id = data["courseId"]
    return data.get("videoChapterDtos") or []


def _flatten_lessons(chapters: Iterable[dict]) -> tuple[list[ZhsLesson], list, list]:
    lessons: list[ZhsLesson] = []
    lesson_ids: list[int] = []
    small_ids: list[int] = []
    for chapter in chapters:
        for big in chapter.get("videoLessons") or []:
            lesson_ids.append(big.get("id"))
            big_id = big.get("id")
            chapter_id = big.get("chapterId") or chapter.get("id")
            if big.get("ishaveChildrenLesson"):
                for small in big.get("videoSmallLessons") or []:
                    small_ids.append(small.get("id"))
                    lessons.append(
                        ZhsLesson(
                            name=f"{big.get('name', '')} / {small.get('name', '')}".strip(" /"),
                            lesson_id=big_id,
                            video_id=small.get("videoId"),
                            chapter_id=chapter_id,
                            video_sec=int(small.get("videoSec") or 0),
                            small_id=small.get("id") or 0,
                        )
                    )
            else:
                lessons.append(
                    ZhsLesson(
                        name=str(big.get("name") or ""),
                        lesson_id=big_id,
                        video_id=big.get("videoId"),
                        chapter_id=chapter_id,
                        video_sec=int(big.get("videoSec") or 0),
                    )
                )
    return lessons, lesson_ids, small_ids


def study_state(
    s: ZhsSession,
    recruit_id: int | str,
    lesson_ids: list,
    small_ids: list,
) -> dict[str, dict]:
    """``queryStuyInfo``：每条任务点的 ``studyTotalTime`` 和 ``watchState``。"""
    payload = s.post_secret(
        f"{API_T}/learning/queryStuyInfo",
        {
            "recruitId": recruit_id,
            "lessonIds": lesson_ids,
            "lessonVideoIds": small_ids,
            "dateFormate": now_ms(),
        },
    )
    data = payload.get("data") or {}
    merged: dict[str, dict] = {}
    for bucket in ("lesson", "lv"):
        for key, info in (data.get(bucket) or {}).items():
            merged.setdefault(str(key), {}).update(info or {})
    return merged


def lessons_of(s: ZhsSession, course: ZhsCourse) -> list[ZhsLesson]:
    if course.recruit_id is None:
        open_course(s, course)
    chapters = video_chapters(s, course)
    lessons, lesson_ids, small_ids = _flatten_lessons(chapters)
    state = study_state(s, course.recruit_id or "", lesson_ids, small_ids)
    for lesson in lessons:
        info = state.get(str(lesson.small_id)) if lesson.small_id else None
        info = info or state.get(str(lesson.lesson_id)) or {}
        lesson.watched = int(info.get("studyTotalTime") or 0)
        lesson.watch_state = int(info.get("watchState") or 0)
        lesson.finished = lesson.watch_state == 1 or (
            lesson.video_sec > 0 and lesson.watched >= lesson.video_sec
        )
    return lessons


def prelearning(s: ZhsSession, course: ZhsCourse, lesson: ZhsLesson) -> dict:
    """``prelearningNote``：开始播放入口，返回 ``studiedLessonDto``（含 learningTokenId）。"""
    payload = s.post_secret(
        f"{API_T}/learning/prelearningNote",
        {
            "ccCourseId": course.course_id,
            "chapterId": lesson.chapter_id,
            "isApply": 1,
            "lessonId": lesson.lesson_id,
            "lessonVideoId": lesson.small_id or 0,
            "recruitId": course.recruit_id,
            "videoId": lesson.video_id,
        },
        with_time=True,
    )
    data = payload.get("data") or {}
    dto = data.get("studiedLessonDto") or {}
    if not dto.get("id"):
        raise ZhsError(f"prelearningNote 没给 tokenId：{str(payload)[:200]}")
    return dto


def report(
    s: ZhsSession,
    course: ZhsCourse,
    token_id: int | str,
    watch_point: str,
    encoded: str,
) -> dict:
    """``saveDatabaseIntervalTimeV2``：真正的学时上报。"""
    payload = s.post_secret(
        f"{API_T}/learning/saveDatabaseIntervalTimeV2",
        {
            "ewssw": watch_point,
            "sdsew": encoded,
            "zwsds": base64.b64encode(str(token_id).encode("utf-8")).decode("ascii"),
            "courseId": course.course_id,
        },
    )
    if not _ok(payload):
        raise ZhsError(f"上报失败：{str(payload)[:200]}")
    return payload


def popup_points(s: ZhsSession, course: ZhsCourse, lesson: ZhsLesson) -> list[ZhsQuizPoint]:
    """``loadVideoPointerInfo``：这个视频在第几秒弹哪几道题。"""
    payload = s.post_secret(
        f"{API_T}/popupAnswer/loadVideoPointerInfo",
        {
            "lessonId": lesson.lesson_id,
            "recruitId": course.recruit_id,
            "courseId": course.course_id,
            "lessonVideoId": lesson.small_id or 0,
            "dateFormate": now_ms(),
        },
        with_time=True,
    )
    data = payload.get("data") or {}
    points: list[ZhsQuizPoint] = []
    for item in data.get("questionPoint") or []:
        points.append(
            ZhsQuizPoint(
                time_sec=int(item.get("timeSec") or 0),
                question_ids=item.get("questionIds") or [],
            )
        )
    return sorted(points, key=lambda p: p.time_sec)


def popup_questions(
    s: ZhsSession, lesson: ZhsLesson, question_ids: Any
) -> list[ZhsPopupQuestion]:
    """``lessonPopupExam``：题面 + 正确选项（服务端直接标了 ``result == "1"``）。"""
    payload = s.post_secret(
        f"{API_T}/popupAnswer/lessonPopupExam",
        {
            "lessonId": lesson.lesson_id,
            "questionIds": question_ids,
            "dateFormate": now_ms(),
        },
        with_time=True,
    )
    data = payload.get("data") or {}
    questions: list[ZhsPopupQuestion] = []
    for wrapper in data.get("lessonTestQuestionUseInterfaceDtos") or []:
        question = wrapper.get("testQuestion") or {}
        questions.append(
            ZhsPopupQuestion(
                question_id=question.get("questionId") or wrapper.get("questionId"),
                stem=str(question.get("questionName") or question.get("stem") or ""),
                options=question.get("questionOptions") or [],
                qtype=str(question.get("questionType") or ""),
            )
        )
    return questions


def popup_submit(
    s: ZhsSession,
    course: ZhsCourse,
    lesson: ZhsLesson,
    question: ZhsPopupQuestion,
) -> dict:
    answers = question.answer_ids()
    if not answers:
        raise ZhsError("弹题里没有任何 result=1 的选项，无法作答")
    payload = s.post_secret(
        f"{API_T}/popupAnswer/saveLessonPopupExamSaveAnswer",
        {
            "courseId": course.course_id,
            "recruitId": course.recruit_id,
            "testQuestionId": question.question_id,
            "isCurrent": "1",
            "lessonId": lesson.lesson_id,
            "answer": answers,
            "testType": 0,
            "dateFormate": now_ms(),
        },
        with_time=True,
    )
    if not _ok(payload):
        raise ZhsError(f"弹题提交失败：{str(payload)[:200]}")
    return payload
