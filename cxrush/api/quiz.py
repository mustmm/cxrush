"""章节测验 / 作业：拉题、解析、两段式交卷。

实测链路（2026-12 学习通）：

1. 章节 cards 的 attachments 里有一个 ``type == "workid"`` 的节点，
   它的 ``property.workid`` 是 32 位 hex，不懂的人会直接拿去当 workId 用 —— 不行，
   ``doHomeWorkNew`` 只认数值型 workId/workAnswerId。
2. ``GET /mooc-ans/api/work?api=1&workId=<hex>&jobid=<job>&originJobId=<job>
   &needRedirect=true&skipHeader=true&knowledgeid=&ktoken=&cpi=&ut=s&clazzId=
   &type=&enc=<cards 下发的 enc>&utenc=&mooc2=1&courseid=``
   → 302 ``/mooc-ans/workHandle/handle?...``（这个 302 负责把 hex 解析成数值 id）
3. 那一步再 302 到 ``/mooc-ans/work/doHomeWorkNew?...&workId=<numeric>&workAnswerId=<numeric>``
   → 200，就是作答页（含 10 道题、全部 hidden 字段、form1.action）。
4. 交卷前必须 ``GET /mooc-ans/work/validate?classId&courseId&knowledgeId&cpi``：
   status 0 = 正常，1 = 账号异常，2 = 需要验证码，3 = 直接放行。
5. 交卷 ``POST form1.action``（``/mooc-ans/work/addStudentWorkNewWeb?...``），
   body 是 ``$("#form1").serialize()``，也就是 hidden 字段 + answer<num>。
   ``data.status`` 为真才算交成功。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..constants import HOST
from ..models import Option, Question, QuestionType, Quiz, TaskPoint
from ..session import CxSession


class QuizError(RuntimeError):
    """测验链路里的可预期失败（题被删、无权限、需要验证码…）。"""


WORK_API = "/mooc-ans/api/work"
WORK_HANDLE = "/mooc-ans/workHandle/handle"
DO_HOMEWORK = "/mooc-ans/work/doHomeWorkNew"
VALIDATE = "/mooc-ans/work/validate"
SUBMIT = "/mooc-ans/work/addStudentWorkNewWeb"

# 题型数字：0 单选、1 多选、3 判断（页面 .TiMu[data] 与 hidden answertype<num> 同源）
_TYPE_MAP = {
    "0": QuestionType.SINGLE,
    "1": QuestionType.MULTI,
    "2": QuestionType.FILL,
    "3": QuestionType.JUDGE,
    "4": QuestionType.ESSAY,
}


@dataclass
class WorkRef:
    work_id: str = ""          # 数值 workId
    answer_id: str = ""        # 数值 workAnswerId
    url: str = ""              # doHomeWorkNew 完整地址
    html: str = ""
    hops: list[str] = field(default_factory=list)


def _host(name: str = "mooc1") -> str:
    return HOST[name].rstrip("/")


def _redirect(resp: Any) -> str:
    return resp.headers.get("location") or resp.headers.get("Location") or ""


def resolve_work(
    s: CxSession,
    course: Any,
    task: TaskPoint,
    *,
    knowledge_id: str = "",
    referer: str = "",
    skip_header: bool = True,
    follow: bool = True,
) -> WorkRef:
    """把 cards 里的 hex workid 解析成数值 workId / workAnswerId，并取回作答页。"""
    knowledge_id = knowledge_id or task.chapter_id
    # 真机 api/work 的参数形态（从 cards 里 work 模块 iframe 的真实 src 抓到的）：
    #   workId=<hex>&jobid=<顶层 jobid，没有就留空>&originJobId=work-<hex>
    # 把 work-<hex> 塞进 jobid 反而 403。
    jobid = str(task.job_id or "")
    origin_job_id = str(task.origin_job_id or f"work-{task.work_id}")
    params = {
        "api": "1",
        "workId": task.work_id,
        "jobid": jobid,
        "originJobId": origin_job_id,
        "needRedirect": "true",
        "skipHeader": "true" if skip_header else "false",
        "knowledgeid": knowledge_id,
        "ktoken": task.ktoken,
        "cpi": course.cpi,
        "ut": "s",
        "clazzId": course.class_id,
        "type": "b" if task.work_type == "workB" else "",
        "enc": task.enc,
        "utenc": "",
        "mooc2": "1",
        "courseid": course.course_id,
    }
    api_url = f"{_host()}{WORK_API}"
    ref = referer or f"{_host()}/mooc2-ans/mycourse/studentstudy?courseid={course.course_id}"

    ref_obj = WorkRef()
    resp = s.get(api_url, params=params, headers={"Referer": ref}, follow_redirects=False)
    ref_obj.hops.append(f"{resp.status_code} {api_url}")
    if resp.status_code not in (301, 302, 303, 307, 308):
        raise QuizError(
            f"api/work 没有跳转（HTTP {resp.status_code}），"
            f"通常是 ktoken/enc 失效或该测验不是你的任务点：{resp.text[:120]}"
        )
    handle_url = urljoin(api_url, _redirect(resp))

    # workHandle 需要 userid 才能定位到「我的」作答记录
    if s.uid and "userid=" in handle_url and "userid=&" in handle_url:
        handle_url = handle_url.replace("userid=&", f"userid={s.uid}&", 1)
    elif s.uid:
        handle_url = re.sub(r"([?&])userid=(?=&|$)", rf"\1userid={s.uid}", handle_url, count=1)

    resp2 = s.get(handle_url, headers={"Referer": api_url}, follow_redirects=False)
    ref_obj.hops.append(f"{resp2.status_code} {handle_url[:120]}")
    loc2 = _redirect(resp2)
    if loc2:
        page_url = urljoin(handle_url, loc2)
    else:
        page_url = handle_url

    if follow:
        resp3 = s.get(page_url, headers={"Referer": handle_url}, follow_redirects=True)
        ref_obj.hops.append(f"{resp3.status_code} {page_url[:120]}")
        ref_obj.html = resp3.text
    ref_obj.url = page_url
    query = parse_qs(urlsplit(page_url).query)
    ref_obj.work_id = (query.get("workId") or [""])[0]
    ref_obj.answer_id = (query.get("workAnswerId") or query.get("answerId") or [""])[0]
    return ref_obj


def _text(node: Any) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)) if node is not None else ""


def _strip_type_label(stem: str, labels: tuple[str, ...] = ()) -> str:
    text = stem.strip()
    # 页面把「题号 + 题型角标 + 题干」堆在一起，顺序不固定（批阅页是「1【单选题】题干」，
    # 作答页是「【单选题】题干」），所以要反复剥到稳定为止。
    for _ in range(3):
        before = text
        for label in labels:
            if text.startswith(label):
                text = text[len(label) :].lstrip(" ：:、.")
                break
        # 题型角标：【单选题】【判断题】【多选题】…
        text = re.sub(r"^\s*[【\[][^】\]]{1,8}[】\]]\s*", "", text)
        # 题号：1. 1、 (1) 第1题
        text = re.sub(r"^\s*(第?\s*\d+\s*[题小]?[.、．)）:：]?)\s*", "", text)
        if text == before:
            break
    return text.strip()


def parse_quiz(html: str, *, page_url: str = "", decode=None) -> Quiz:
    """解析作答页。``decode`` 是字体反混淆函数（cxrush.font.decode 的偏函数）。"""
    decode = decode or (lambda text: text)
    soup = BeautifulSoup(html, "lxml")

    form = soup.find("form", id="form1") or soup.find("form")
    fields: dict[str, str] = {}
    action = ""
    if form is not None:
        action = str(form.get("action") or "")
        for inp in form.find_all("input"):
            name = inp.get("name")
            if not name:
                continue
            itype = (inp.get("type") or "").lower()
            if itype in ("submit", "button", "file", "reset"):
                continue
            fields[name] = inp.get("value") or ""

    title = _text(soup.select_one(".mark_name, .workTitle, h1, .ZyTop h1")) or _text(
        soup.select_one("title")
    )

    # 每道题的数值 id 往往决定 answered 字段，先收 hidden
    type_of: dict[str, str] = {}
    for name, value in fields.items():
        match = re.fullmatch(r"answertype(\d+)", name)
        if match:
            type_of[match.group(1)] = value.strip()

    questions: list[Question] = []
    blocks = soup.select(".singleQuesId") or soup.select(".TiMu")
    for i, block in enumerate(blocks):
        num = str(block.get("data") or block.get("id") or "").strip()
        num = re.sub(r"\D", "", num) or str(i)
        ti = block.select_one(".TiMu") or block
        qtype_raw = str(ti.get("data") or "").strip()
        if not qtype_raw:
            qtype_raw = type_of.get(num, "")

        head = block.select_one(".Zy_TItle") or block
        label_node = head.select_one("span.newZy_TItle, span.qtContent")
        label = _text(label_node)
        stem = _text(head)
        stem = _strip_type_label(decode(stem), (decode(label), label) if label else ())

        options: list[Option] = []
        for li in block.select("ul.Zy_ulTop li, .answerList li"):
            span = li.select_one("span.num_option, span.option")
            if span is None:
                continue
            data = str(span.get("data") or "").strip()
            text_node = li.select_one("a") or li
            options.append(Option(label=data or chr(ord("A") + len(options)), text=decode(_text(text_node))))

        qtype = _TYPE_MAP.get(qtype_raw, QuestionType.UNKNOWN)
        if qtype is QuestionType.UNKNOWN:
            if len(options) == 2 and {o.label.lower() for o in options} <= {"true", "false"}:
                qtype = QuestionType.JUDGE
            elif len(options) > 1:
                qtype = QuestionType.SINGLE
            else:
                qtype = QuestionType.FILL

        score = 0.0
        score_node = block.select_one(".point, .score")
        if score_node:
            match = re.search(r"\d+(?:\.\d+)?", _text(score_node))
            if match:
                score = float(match.group())

        questions.append(
            Question(
                index=len(questions),
                stem=stem,
                type=qtype,
                options=options,
                score=score,
                raw_id=num,
                answer_field=f"answer{num}",
                question_field=f"question{num}",
            )
        )

    attempts = None
    for key in ("limitWorkSubmitTimes", "workTimes", "submitTimes"):
        if key in fields and fields[key].isdigit():
            attempts = int(fields[key])
            break

    quiz = Quiz(
        work_id=(parse_qs(urlsplit(page_url).query).get("workId") or [fields.get("workId", "")])[0],
        title=title[:120],
        questions=questions,
        attempts_left=attempts,
        total_score=float(fields.get("fullScore") or 0) or 0.0,
        form_fields=fields,
        page_url=page_url,
        action=action,
        answer_id=fields.get("workAnswerId") or fields.get("answerId") or "",
        relation_id=fields.get("workRelationId") or "",
    )
    return quiz


@dataclass
class ReviewItem:
    """已批阅页面里的一道题：我的答案 + 是否正确（正确即可沉淀进题库）。"""

    question: Question
    my_answer: str = ""
    correct: bool = False
    right_answer: str = ""

    label: str = ""

def parse_review(html: str, *, decode=None) -> list[ReviewItem]:
    """解析「已批阅」页面（``selectWorkQuestionYiPiYue``）。

    这一页已经交过卷，所以没有 ``ul.Zy_ulTop`` 里的 ``span.num_option``，
    选项是 ``<i>A、</i><a>选项文本</a>``，另附「我的答案」与对错标记
    （``.marking_dui`` 对 / ``.marking_cuo`` 错）。答对的题正好可以回灌题库。
    """
    decode = decode or (lambda text: text)
    soup = BeautifulSoup(html, "lxml")
    items: list[ReviewItem] = []
    for block in soup.select(".TiMu.singleQuesId") or soup.select(".singleQuesId"):
        num = re.sub(r"\D", "", str(block.get("data") or block.get("id") or ""))
        head = block.select_one(".Zy_TItle") or block
        label_node = head.select_one("span.newZy_TItle")
        label = decode(_text(label_node))
        stem = _strip_type_label(decode(_text(head)), (label,))

        options: list[Option] = []
        for li in block.select("ul.Zy_ulTop li"):
            tag = li.select_one("i")
            raw = _text(tag).strip(" 、.．")
            data = raw[:1].upper() if raw else chr(ord("A") + len(options))
            text_node = li.select_one("a") or li
            options.append(Option(label=data, text=decode(_text(text_node))))

        qtype = _TYPE_MAP.get("", QuestionType.UNKNOWN)
        onclick = " ".join(str(a.get("onclick") or "") for a in block.select("[onclick]"))
        match = re.search(r"initAssistantCeyan\('[^']*'\s*,\s*'(\d+)'", onclick)
        if match:
            qtype = _TYPE_MAP.get(match.group(1), QuestionType.UNKNOWN)
        if qtype is QuestionType.UNKNOWN:
            for key, kind in (("判断", QuestionType.JUDGE), ("多选", QuestionType.MULTI),
                              ("单选", QuestionType.SINGLE), ("填空", QuestionType.FILL),
                              ("简答", QuestionType.ESSAY)):
                if key in label:
                    qtype = kind
                    break

        my_node = block.select_one(".myAnswer .answerCon, .myAnswer .answerCon p")
        my_answer = decode(_text(my_node)).strip()
        right_node = block.select_one(".rightAnswer, .correctAnswer, .answerCon.right")
        right_answer = decode(_text(right_node)).strip()
        # 批阅页把标签一起包进来：「正确答案： A」→「A」
        right_answer = re.sub(r"^正确答案[:：]\s*", "", right_answer).strip()
        correct = bool(block.select_one(".marking_dui"))

        question = Question(
            index=len(items),
            stem=stem,
            type=qtype,
            options=options,
            raw_id=num,
            answer_field=f"answer{num}",
            question_field=f"question{num}",
        )
        items.append(
            ReviewItem(
                question=question,
                my_answer=my_answer,
                correct=correct,
                right_answer=right_answer,
                label=label,
            )
        )
    return items


def validate(s: CxSession, course: Any, knowledge_id: str, *, referer: str = "") -> dict[str, Any]:
    """交卷前置检查。status: 0 正常 / 1 账号异常 / 2 需要验证码 / 3 放行。"""
    url = f"{_host()}{VALIDATE}"
    params = {
        "classId": course.class_id,
        "courseId": course.course_id,
        "knowledgeId": knowledge_id,
        "cpi": course.cpi,
    }
    resp = s.get(url, params=params, headers={"Referer": referer or _host()})
    try:
        data = resp.json()
    except Exception:  # 有时候返回 JSONP
        match = re.search(r"\{.*\}", resp.text, re.S)
        data = json.loads(match.group()) if match else {"status": resp.status_code}
    if isinstance(data, dict):
        data.setdefault("http_status", resp.status_code)
    return data


def build_payload(quiz: Quiz, answers: dict[int, str]) -> dict[str, str]:
    """hidden 字段原样回传 + 覆盖 answer<num>。

    页面 JS 在 toadd() 里还会补三样东西，缺任何一样服务端都回
    ``{"msg":"无效的参数：code-1！"}``：
      - ``answerwqbid``：全部题目 id 用逗号连接、末尾带逗号
      - ``pyFlag``：固定空串
      - ``enc``：validate 回调给的值（status 3 时就是空串）
    """
    payload = dict(quiz.form_fields)
    for q in quiz.questions:
        payload[q.answer_field] = answers.get(q.index, "")
    payload["answerwqbid"] = "".join(f"{q.raw_id}," for q in quiz.questions)
    payload.setdefault("pyFlag", "")
    payload.setdefault("enc", "")
    return payload


def _version_url(action: str) -> str:
    """照抄页面 version()：追加 ua/formType/saveStatus/version。"""
    url = action
    if re.search(r"(?:[?&])version=\d+", url):
        url = re.sub(r"([?&])version=(\d+)", lambda m: f"{m.group(1)}version={int(m.group(2)) + 1}", url)
    else:
        url += "&version=1"
    return url + "&ua=pc&formType=post&saveStatus=1"


def submit(
    s: CxSession,
    quiz: Quiz,
    answers: dict[int, str],
    *,
    referer: str = "",
) -> dict[str, Any]:
    action = quiz.action or f"{_host()}{SUBMIT}"
    url = urljoin(quiz.page_url or _host(), _version_url(action))
    payload = build_payload(quiz, answers)
    resp = s.post(
        url,
        data=payload,
        headers={
            "Referer": referer or quiz.page_url or _host(),
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    data: Any = {}
    try:
        data = resp.json()
    except Exception:
        text = resp.text or ""
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            try:
                data = json.loads(match.group())
            except Exception:
                data = {}
        if not isinstance(data, dict) or not data:
            # 有些测验（记叙文填空之类）交卷后直接回 HTML 结果页，不是 JSON
            data = {"raw": text[:300], "html": "achievement" in text or "scoreNum" in text}
    if not isinstance(data, dict):
        data = {"raw": data}
    data.setdefault("http_status", resp.status_code)
    return data


def submit_ok(data: dict[str, Any]) -> bool:
    if data.get("status") in (True, "true", 1, "1"):
        return True
    # 成功响应长这样：{"msg":"success!","stuStatus":4,"url":"/mooc-ans/api/work?...&submit=true"}
    if str(data.get("msg", "")).strip().lower().startswith("success"):
        return True
    # 有的测验直接回 HTML 结果页（带成绩），没有 JSON 响应体
    return bool(data.get("html"))


def fetch_result(
    s: CxSession, quiz: Quiz, *, url_override: str = "", referer: str = ""
) -> dict[str, Any]:
    """交卷后回读结果页（交卷响应里的 url 就是 `submit=true` 分支）。"""
    page = url_override or quiz.page_url or ""
    if not page:
        return {}
    if not url_override:
        page = re.sub(r"submit=(false|true)", "submit=true", page)
        if "submit=" not in page:
            page += ("&" if "?" in page else "?") + "submit=true"
    resp = s.get(page, headers={"Referer": referer or quiz.page_url or page})
    return {"html": resp.text, "status": resp.status_code}


_SCORE_RE = re.compile(r"(?:本次成绩|总分|得分)[^0-9]{0,12}(\d+(?:\.\d+)?)")


def parse_score(html: str) -> float | None:
    """本次成绩在 ``span.achievement i`` 里；``span.scoreNum`` 是单题得分，别拿它当总分。"""
    soup = BeautifulSoup(html, "lxml")
    node = soup.select_one("span.achievement i, span.achievement")
    if node is not None:
        match = re.search(r"\d+(?:\.\d+)?", _text(node))
        if match:
            return float(match.group())
    for selector in (".mark_score", ".totalScore", ".finalScore"):
        node = soup.select_one(selector)
        if node is not None:
            match = re.search(r"\d+(?:\.\d+)?", _text(node))
            if match:
                return float(match.group())
    match = _SCORE_RE.search(_text(soup))
    return float(match.group(1)) if match else None
