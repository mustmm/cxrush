"""文档 / PPT 类任务点（cards 里 property.module = insertdoc）。

真机验证过的调用链（原样抄自 `ananas/ueditor/documentJob.js` 的 `finishJob()`）：

    GET /mooc-ans/job/document
        ?jobid=<任务点 id>
        &knowledgeid=<章节 id>
        &courseid=<课程 id>
        &clazzid=<班级 id>
        &jtoken=<cards 下发的 job token>
        &checkMicroTopic=true
        &microTopicId=
        &courseEngineInfo=false

成功响应：`{"msg":"添加考核点成功","status":true}`。
此后重新拉 cards，该附件的 `job` 字段从 `true` 变成空 —— 这就是「已读完」的服务端标记
（文档类没有 `isPassed` 字段，别去找它）。

没有 `job` 的附件（老师在课件里插的图片、参考资料）不是任务点，不需要上报。
"""

from __future__ import annotations

from typing import Any

from ..models import Course, TaskPoint
from ..session import CxSession

__all__ = ["complete", "doc_referer"]

JOB_URL = "https://mooc1.chaoxing.com/mooc-ans/job/document"


def doc_referer(course: Course, chapter_id: str) -> str:
    """文档任务点的 Referer：章节卡片 iframe 的地址。"""
    return (
        "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"
        f"?clazzid={course.class_id}&courseid={course.course_id}"
        f"&knowledgeid={chapter_id}&num=0&ut=s&cpi={course.cpi}"
        f"&v=2025-0424-1038-3&mooc2=1"
    )


def complete(
    session: CxSession,
    course: Course,
    task: TaskPoint,
    *,
    referer: str = "",
    micro_topic_id: str = "",
) -> dict[str, Any]:
    """把一个文档任务点标记为已读完。返回服务端 JSON。"""
    params = {
        "jobid": task.job_id,
        "knowledgeid": task.chapter_id,
        "courseid": course.course_id,
        "clazzid": course.class_id,
        "jtoken": task.jtoken,
        "checkMicroTopic": "true",
        "microTopicId": micro_topic_id,
        "courseEngineInfo": "false",
    }
    headers = {"Referer": referer or doc_referer(course, task.chapter_id)}
    resp = session.request("GET", JOB_URL, params=params, headers=headers)
    try:
        data = resp.json()
    except Exception:  # 服务端偶发返回 HTML 错误页
        return {"status": False, "http_status": resp.status_code, "raw": resp.text[:200]}
    if not isinstance(data, dict):
        return {"status": False, "http_status": resp.status_code, "raw": str(data)[:200]}
    data.setdefault("http_status", resp.status_code)
    return data


def ok(result: dict[str, Any]) -> bool:
    status = result.get("status")
    return status is True or str(status).lower() == "true"
