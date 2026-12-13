"""知到（智慧树）单元测验 / 作业：列表、开卷、答题、提交。

测验接口全部要求 ``secretStr`` 加密，而密钥是页面里 ``window.labc(id)`` 现取的
（RSA 加密请求 → 返回一次性 AES key），再交给 ``window.yxyz(data, key)`` 做 AES。
复刻这套 RSA/AES 不划算且密钥会轮换，所以这里走 **CDP 桥**：复用用户已登录的浏览器
标签页，在页面上下文里调用 ``labc`` / ``yxyz`` 发请求，Python 只负责编排和算答案。

前提：浏览器里已经登录知到，并打开任意 ``onlineexamh5new.zhihuishu.com`` 页面。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

API = "https://studentexam-api.zhihuishu.com/studentExam/gateway/t/v1"

# 在页面里注册一个通用调用器：__zsapi(path, body) -> 解析后的 JSON
BRIDGE_JS = r"""
window.__zsapi = async function(path, body){
  if (!window.__k3) window.__k3 = await window.labc(3);
  var key = window.__k3;
  var enc = window.yxyz(body, key);
  var res = await fetch('%(api)s' + path, {
    method: 'POST',
    credentials: 'include',
    headers: {'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'},
    body: new URLSearchParams({secretStr: enc}).toString()
  });
  var text = await res.text();
  try { return JSON.parse(text); } catch (e) { return {status: '-1', msg: 'bad json', raw: text.slice(0, 300)}; }
};
""" % {"api": API}


@dataclass
class Option:
    id: str
    text: str


@dataclass
class Question:
    index: int
    eid: str
    qtype: int
    type_name: str
    stem: str
    options: list[Option] = field(default_factory=list)
    score: str = "2"

    def plain(self) -> dict[str, Any]:
        return {
            "i": self.index,
            "eid": self.eid,
            "type": self.qtype,
            "typeName": self.type_name,
            "name": self.stem,
            "opts": [{"id": o.id, "text": o.text} for o in self.options],
            "score": self.score,
        }


@dataclass
class Paper:
    """一份打开的试卷。"""
    recruit_id: str
    course_id: str
    exam_id: str
    student_exam_id: str
    school_id: int
    questions: list[Question]

    def to_dict(self) -> dict[str, Any]:
        return {
            "recruitId": self.recruit_id,
            "courseId": self.course_id,
            "examId": self.exam_id,
            "studentExamId": self.student_exam_id,
            "schoolId": self.school_id,
            "questions": [q.plain() for q in self.questions],
        }


def _strip(html: str) -> str:
    out, depth = [], 0
    for ch in html or "":
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    text = "".join(out)
    return (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&gt;", ">").replace("&lt;", "<").replace("&quot;", '"')).strip()


def parse_paper(payload: dict[str, Any], *, recruit_id: str, course_id: str,
                school_id: int, student_exam_id: str = "") -> Paper:
    """把 ``/student/doHomework`` 的响应解析成 Paper。

    注意：响应里 ``examBase`` 只有 ``id``（形如 ``5XGMZVLe``，即 examId），**没有**
    stuExamId；stuExamId 要用作业列表里的数字 ``id``，必须由调用方传进来。
    少了这一个字段，saveStudentAnswer 会回 ``保存学生单道试题答案异常 / NullPointerException``。
    """
    rt = payload.get("rt") or {}
    base = rt.get("examBase") or {}
    questions: list[Question] = []
    for part in base.get("workExamParts") or []:
        for q in part.get("questionDtos") or []:
            qt = q.get("questionType") or {}
            questions.append(Question(
                index=len(questions),
                eid=q.get("eid") or "",
                qtype=int(qt.get("id") or 0),
                type_name=str(qt.get("name") or ""),
                stem=_strip(q.get("name") or ""),
                options=[Option(str(o.get("id")), _strip(o.get("content") or ""))
                         for o in (q.get("questionOptions") or [])],
                score=str(q.get("questionScore") or "2"),
            ))
    return Paper(
        recruit_id=recruit_id,
        course_id=course_id,
        exam_id=str(base.get("id") or rt.get("examId") or ""),
        student_exam_id=str(student_exam_id or rt.get("stuExamId") or base.get("id") or ""),
        school_id=school_id,
        questions=questions,
    )


def answer_item(paper: Paper, q: Question, answer: str) -> dict[str, Any]:
    """构造 saveStudentAnswer 里的一条答题记录。"""
    return {
        "examId": paper.exam_id,
        "recruitId": paper.recruit_id,
        "stuExamId": paper.student_exam_id,
        "eid": q.eid,
        "answer": answer,
        "schoolId": paper.school_id,
        "deviceId": "",
        "examType": 1,
        "fromType": 3,
        "dataIds": "",
        "questionType": q.qtype,
    }


_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "‘": "'",
                         "（": "(", "）": ")", "，": ",", "。": ".", "：": ":",
                         "；": ";", "！": "!", "？": "?", "　": " "})


def _norm(text: str) -> str:
    """去掉空白和标点差异，只留字母数字与常见符号，用于答案文本比对。"""
    t = (text or "").translate(_QUOTES)
    t = "".join(ch for ch in t if not ch.isspace())
    return t.replace("，", ",").replace("。", ".")


def as_answer(q: Question, choice: Iterable[str] | str) -> str:
    """把选项下标/字母/文本归一化成平台要的 answer 字段。

    测验的 answer 必须是**选项 id**；题库里存的是选项原文，所以这里要能靠原文
    反查 id。踩过的坑：题干/选项里全角引号（“rb”）与半角（"rb"）不一致，
    原文比对失败就会发出空答案，服务端回 ``status -1``，卷面勉强提交却是 0 分。
    """
    if isinstance(choice, str):
        choice = [choice]
    picked: list[str] = []
    for c in choice:
        c = str(c).strip()
        if not c:
            continue
        if c.isdigit() and q.options:
            idx = int(c)
            if 0 <= idx < len(q.options):
                picked.append(q.options[idx].id)
                continue
        if len(c) <= 2 and c.isalpha() and q.options:  # A/B/C/D
            idx = ord(c.upper()) - 65
            if 0 <= idx < len(q.options):
                picked.append(q.options[idx].id)
                continue
        if not q.options:
            picked.append(c)
            continue
        target = _norm(c)
        hit = ""
        for o in q.options:                          # 1) 归一化后完全一致
            if _norm(o.text) == target:
                hit = o.id
                break
        if not hit:                                  # 2) 互相包含
            for o in q.options:
                a = _norm(o.text)
                if a and target and (a in target or target in a):
                    hit = o.id
                    break
        if not hit:                                  # 3) 判断题：对/错、√/×
            for o in q.options:
                a = _norm(o.text)[:1]
                if a and target[:1] and a == target[:1]:
                    hit = o.id
                    break
        if not hit:                                  # 4) 只差标点：去标点再比
            strip = lambda s: "".join(ch for ch in _norm(s) if ch.isalnum())
            t2 = strip(c)
            for o in q.options:
                if strip(o.text) == t2 and t2:
                    hit = o.id
                    break
        if hit:
            picked.append(hit)
    return ",".join(picked)
