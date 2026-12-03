"""课程 / 章节 / 任务点的抓取与解析。

超星这套页面是新老混排的：课程列表是 HTML 片段、章节页是 HTML、
任务点走 knowledge/cards 的 JSON。这里全部做「多路兜底」解析，
任何一条路径摸不到就退到下一条，避免页面小改就整条链路挂掉。
"""
from __future__ import annotations

import json
import re
from html import unescape
from typing import Any
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from ..constants import HOST
from ..models import Chapter, Course, TaskKind, TaskPoint
from ..session import CxSession

_KIND_MAP = {
    "video": TaskKind.VIDEO,
    "audio": TaskKind.AUDIO,
    "work": TaskKind.WORK,
    "document": TaskKind.DOC,
    "insertdoc": TaskKind.DOC,
    "doc": TaskKind.DOC,
    "read": TaskKind.READ,
    "insertbook": TaskKind.READ,
}


def list_courses(s: CxSession) -> list[Course]:
    url = f"{HOST['mooc2']}/mooc2-ans/visit/courselistdata"
    resp = s.post(
        url,
        data={"courseType": "1", "courseFolderId": "0", "baseEducation": "0", "superstarClass": "0"},
        headers={"Referer": f"{HOST['mooc2']}/visit/interaction"},
    )
    soup = BeautifulSoup(resp.text, "lxml")
    found: dict[str, Course] = {}

    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "studentcourse" not in href and "courseid" not in href:
            continue
        query = parse_qs(urlparse(href).query)
        course_id = (query.get("courseid") or [""])[0]
        class_id = (query.get("clazzid") or query.get("classid") or [""])[0]
        if not course_id or not class_id:
            continue
        cpi = (query.get("cpi") or [""])[0]
        name = (a.get("title") or a.get_text(" ", strip=True) or "").strip()
        found[f"{course_id}_{class_id}"] = Course(
            course_id=course_id, class_id=class_id, cpi=cpi, name=name[:80]
        )

    # 新版页面把课程信息挂在容器属性上，链接里反而没有参数
    for node in soup.select("[data-courseid][data-clazzid]"):
        course_id = str(node.get("data-courseid", "")).strip()
        class_id = str(node.get("data-clazzid", "")).strip()
        if not course_id or not class_id:
            continue
        text = node.get_text(" ", strip=True)
        found.setdefault(
            f"{course_id}_{class_id}",
            Course(course_id=course_id, class_id=class_id, cpi=str(node.get("data-cpi", "")), name=text[:80]),
        )
    return list(found.values())


_MARG_RE = re.compile(r"mArg\s*=\s*(?=\{)")


def _balanced_json(text: str, start: int) -> str:
    """从 start 处的 '{' 起截出配平的 JSON 对象（跳過字符串里的花括号）。"""
    depth = 0
    quote = ""
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    raise ValueError("cards 响应里的 mArg 对象没有闭合")


class EmptyChapter(Exception):
    """章节页是「暂无内容」——不是解析失败，调用方应当安静跳过。"""


def _extract_cards_json(text: str) -> dict[str, Any]:
    """cards 页把课程数据写在 `mArg = {...}` 里，少数情况直接给纯 JSON。"""
    match = _MARG_RE.search(text)
    if match:
        try:
            return json.loads(_balanced_json(text, match.end()))
        except json.JSONDecodeError:
            pass
    stripped = text.strip()
    if stripped.startswith("{"):
        return json.loads(stripped)
    # 空章节：服务端返回 `mArg = ""; try{ mArg = $mArg; }` + <dd>暂无内容</dd>
    # 注意：正常页面里也有一句 `mArg = "";`（随后被覆盖），所以只能认「暂无内容」这个正文标志。
    if "暂无内容" in text:
        raise EmptyChapter("该章节暂无内容")
    raise ValueError("cards 响应里找不到 mArg 主体，页面结构可能变了")


# 新版目录页：<a class="clicktitle" onclick="toOld('courseid','knowledgeid','clazzid',0)">
_TOOLD_RE = re.compile(r"toOld\(\s*'(\d+)'\s*,\s*'(\d+)'\s*,\s*'(\d+)'\s*,\s*\d+\s*\)")
_TITLE_RE = re.compile(r'title="([^"]{1,160})"')
# 目录页里带一段 var cpi = <数字>（视频心跳 URL 的路径段）
_CPI_RE = re.compile(r"cpi\s*=\s*['\"]?(\d+)")


def _clean_name(raw: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", text).strip()[:100]


def _parse_toold_chapters(html: str) -> list[Chapter]:
    """toOld 是 2025 之后新版目录页的跳转函数，第二个参数就是 knowledgeid。"""
    matches = list(_TOOLD_RE.finditer(html))
    ordered: dict[str, Chapter] = {}
    for i, match in enumerate(matches):
        knowledge_id = match.group(2)
        end = matches[i + 1].start() if i + 1 < len(matches) else min(len(html), match.end() + 1500)
        tail = html[match.end() : end]
        title = _TITLE_RE.search(tail)
        if title:
            name = _clean_name(title.group(1))
        else:
            block = re.search(r"catalog_name[^>]*>(.*?)</div>", tail, re.S)
            name = _clean_name(block.group(1)) if block else ""
        if knowledge_id not in ordered:
            ordered[knowledge_id] = Chapter(
                chapter_id=knowledge_id, name=name, index=len(ordered)
            )
        elif name and not ordered[knowledge_id].name:
            ordered[knowledge_id].name = name
    return list(ordered.values())


def list_chapters(s: CxSession, course: Course) -> list[Chapter]:
    url = f"{HOST['mooc2']}/mooc2-ans/mycourse/studentcourse"
    params = {
        "courseid": course.course_id,
        "clazzid": course.class_id,
        "cpi": course.cpi or "0",
        "ut": "s",
    }
    resp = s.get(
        url,
        params=params,
        headers={"Referer": f"{HOST['mooc2']}/mooc2-ans/visit/courselistdata"},
    )

    chapters = _parse_toold_chapters(resp.text)
    if not course.cpi:
        # 目录页里带一段 var cpi = <数字>，视频心跳的 URL 路径要用它
        m = _CPI_RE.search(resp.text)
        if m:
            course.cpi = m.group(1)
    if chapters:
        return chapters

    soup = BeautifulSoup(resp.text, "lxml")
    ordered: dict[str, Chapter] = {}
    for a in soup.find_all("a", href=True):
        match = re.search(r"chapterId=(\d+)", a["href"])
        if not match:
            continue
        chapter_id = match.group(1)
        name = a.get_text(" ", strip=True)
        if chapter_id in ordered and ordered[chapter_id].name:
            continue
        ordered[chapter_id] = Chapter(chapter_id=chapter_id, name=name[:100], index=len(ordered))

    if not ordered:  # onclick="toNewUrl('...chapterId=...')" 这类老页面
        for match in re.finditer(r"chapterId=(\d+)[^\"'>]*[^>]*>([^<]{1,100})<", resp.text):
            chapter_id = match.group(1)
            ordered.setdefault(
                chapter_id,
                Chapter(chapter_id=chapter_id, name=match.group(2).strip(), index=len(ordered)),
            )

    chapters = list(ordered.values())
    for i, chapter in enumerate(chapters):
        chapter.index = i
    return chapters


CARDS_V = "2025-0424-1038-3"


def cards_url(course: Course, chapter_id: str) -> str:
    """章节卡片 iframe 的地址。视频心跳的 Referer 必须是这个（用 studentstudy 会 403）。"""
    return (
        f"{HOST['mooc1']}/mooc-ans/knowledge/cards"
        f"?clazzid={course.class_id}&courseid={course.course_id}&knowledgeid={chapter_id}"
        f"&num=0&ut=s&cpi={course.cpi}&v={CARDS_V}&mooc2=1"
        f"&isMicroCourse=false&editorPreview=0"
    )


def fetch_cards(s: CxSession, course: Course, chapter_id: str) -> dict[str, Any]:
    url = f"{HOST['mooc1']}/mooc-ans/knowledge/cards"
    params = {
        "clazzid": course.class_id,
        "courseid": course.course_id,
        "knowledgeid": chapter_id,
        "num": "0",
        "ut": "s",
        "cpi": course.cpi,
        "v": CARDS_V,
        "mooc2": "1",
        "isMicroCourse": "false",
        "editorPreview": "0",
    }
    resp = s.get(
        url,
        params=params,
        headers={"Referer": s.chapter_referer(course.course_id, course.class_id, chapter_id)},
    )
    return _extract_cards_json(resp.text)


def _collect_task_nodes(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, dict):
        if {"objectid", "jobid", "workid"} & set(node):
            out.append(node)
        for value in node.values():
            _collect_task_nodes(value, out)
    elif isinstance(node, list):
        for value in node:
            _collect_task_nodes(value, out)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _point_from_attachment(
    node: dict[str, Any], chapter_id: str, ktoken: str = ""
) -> TaskPoint | None:
    object_id = str(node.get("objectId") or node.get("objectid") or "")
    prop = node.get("property") if isinstance(node.get("property"), dict) else {}
    # 优先级：顶层 jobid > property.jobid > property._jobid > aid。
    # 有些视频附件（典型：整章被重新导入过的课程）没有 jobid 只有 aid，真机此时用心跳
    # jobid=<aid>；用空 jobid 上报服务器会记录 playTime 但永不判完成。
    # 作业节点常见只给 property._jobid（"work-<hex>"），不能被 aid 顶掉。
    aid = node.get("aid")
    job_id = str(
        node.get("jobid")
        or node.get("jobId")
        or prop.get("jobid")
        or prop.get("jobId")
        or prop.get("_jobid")
        or (aid if aid not in (None, "") else "")
        or ""
    )
    # 章节测验/作业节点的 workid 在 property 里，顶层 type 是 "workid"
    work_id = str(
        node.get("workid") or node.get("workId") or prop.get("workid") or prop.get("workId") or ""
    )
    if not (object_id or job_id or work_id):
        return None

    raw_kind = str(node.get("type") or node.get("jobtype") or prop.get("module") or "").lower()
    if work_id or raw_kind in ("workid", "work"):
        kind = TaskKind.WORK
    elif raw_kind in _KIND_MAP:
        kind = _KIND_MAP[raw_kind]
    elif object_id:
        kind = TaskKind.VIDEO
    else:
        # 只有 aid 没有 objectId 的多半是图片/文档类附件，没有心跳通道
        kind = TaskKind.UNKNOWN

    if kind is TaskKind.VIDEO and not object_id:
        return None

    # 作业节点：真机 api/work 的 jobid 只在顶层有值时才传，否则传空（只传 originJobId）。
    # 传 work-<hex> 反而 403 —— 以页面 iframe 的真实 src 为准。
    origin_job_id = str(
        prop.get("_jobid") or prop.get("jobid") or prop.get("jobId") or node.get("jobid") or ""
    )
    if kind is TaskKind.WORK:
        job_id = str(node.get("jobid") or node.get("jobId") or "")
        if not origin_job_id:
            origin_job_id = f"work-{work_id}" if work_id else ""
    elif not job_id:
        job_id = str(aid or "")

    name = str(prop.get("title") or prop.get("name") or node.get("name") or "")
    duration = _to_float(node.get("attDuration") or node.get("duration"))
    # playTime 是毫秒；attDuration 是秒
    play_time = _to_float(node.get("playTime")) / 1000.0
    jtoken = str(node.get("jtoken") or prop.get("jtoken") or "")

    if kind is TaskKind.DOC:
        # 文档类没有 isPassed：服务端用 job=true 表示「还没读」，读完这个字段变空。
        # 既没有 jtoken 也没有 job 的附件是老师插在正文里的参考资料，不是任务点，直接跳过。
        if not jtoken and not node.get("job"):
            return None
        finished = not bool(node.get("job"))
    else:
        # 只有 isPassed 才算完成。job=True 只是「任务点已下发/待完成」，
        # 拿它当完成判据会让所有未开始的任务点都被当成已完成（实测踩过一次）。
        finished = bool(node.get("isPassed"))

    return TaskPoint(
        object_id=object_id,
        job_id=job_id,
        work_id=work_id,
        kind=kind,
        name=name[:120],
        duration=duration,
        play_time=play_time,
        finished=finished,
        chapter_id=chapter_id,
        other_info=str(node.get("otherInfo") or ""),
        att_duration_enc=str(node.get("attDurationEnc") or ""),
        face_capture_enc=str(node.get("videoFaceCaptureEnc") or ""),
        enc=str(node.get("enc") or prop.get("enc") or ""),
        work_type=str(prop.get("worktype") or ""),
        mid=str(node.get("mid") or prop.get("mid") or ""),
        origin_job_id=origin_job_id,
        ktoken=ktoken,
        jtoken=jtoken,
    )


def taskpoints_from_cards(cards: dict[str, Any], chapter_id: str = "") -> list[TaskPoint]:
    out: dict[str, TaskPoint] = {}
    # ktoken 在 cards.defaults 里，api/work 解析 numeric workId 时必须带
    defaults = cards.get("defaults") if isinstance(cards.get("defaults"), dict) else {}
    ktoken = str(defaults.get("ktoken") or "")

    # 主路径：cards 里的 attachments 就是本章任务点清单
    for node in cards.get("attachments") or []:
        if not isinstance(node, dict):
            continue
        point = _point_from_attachment(node, chapter_id, ktoken)
        if point is None:
            continue
        key = point.object_id or point.work_id or point.job_id
        out.setdefault(key, point)

    if out:
        return list(out.values())

    # 兜底：某些课程（作业/测验卡）把任务点埋在更深的层级里
    nodes: list[dict[str, Any]] = []
    _collect_task_nodes(cards, nodes)
    for node in nodes:
        point = _point_from_attachment(node, chapter_id, ktoken)
        if point is None:
            continue
        key = point.object_id or point.work_id or point.job_id
        out.setdefault(key, point)
    return list(out.values())


def collect_taskpoints(s: CxSession, course: Course, chapter_filter: str | None = None) -> list[TaskPoint]:
    result: list[TaskPoint] = []
    for chapter in list_chapters(s, course):
        if chapter_filter and chapter_filter not in (chapter.chapter_id, chapter.name):
            continue
        try:
            cards = fetch_cards(s, course, chapter.chapter_id)
        except EmptyChapter:
            continue  # 空章节（暂无内容），不是错误
        except Exception as exc:  # 单章失败不该带走整门课
            print(f"[warn] 章节 {chapter.chapter_id} 解析失败: {exc}")
            continue
        result.extend(taskpoints_from_cards(cards, chapter.chapter_id))
    return result
