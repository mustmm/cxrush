"""把一门课所有测验题目导出成 JSON，供人工/外部模型作答后再回灌题库。

用法：
    python tools/dump_quizzes.py 大学语文 > quizzes.json

输出每项包含 course/chapter/work 定位、题干、选项与 qhash（回灌题库时的键）。
"""
from __future__ import annotations

import json
import sys

from cxrush.api import course as course_api
from cxrush.api import quiz as quiz_api
from cxrush import font
from cxrush.session import CxSession
from cxrush.store import Store
from cxrush.answer.bank import question_hash
from cxrush.models import TaskKind


def main(pattern: str, out_path: str | None = None) -> int:
    s = CxSession.load("default")
    store = Store()
    courses = [c for c in course_api.list_courses(s) if pattern in c.name]
    if not courses:
        print(f"没有匹配 {pattern} 的课程", file=sys.stderr)
        return 1
    course = courses[0]
    tasks = [t for t in course_api.collect_taskpoints(s, course) if t.kind is TaskKind.WORK]
    out = []
    for task in tasks:
        try:
            ref = quiz_api.resolve_work(s, course, task)
        except quiz_api.QuizError as exc:
            print(f"[skip] {task.name}: {exc}", file=sys.stderr)
            continue
        mapping = font.load_map(ref.html, store.home) or {}
        quiz = quiz_api.parse_quiz(ref.html, page_url=ref.url, decode=lambda t: font.decode(t, mapping))
        for q in quiz.questions:
            out.append(
                {
                    "chapter_id": task.chapter_id,
                    "work": task.name,
                    "qhash": question_hash(q),
                    "type": q.type.value,
                    "stem": q.stem,
                    "options": [{"label": o.label, "text": o.text} for o in q.options],
                }
            )
    payload = json.dumps(out, ensure_ascii=False, indent=1)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(payload)
        print(f"已写入 {len(out)} 题 -> {out_path}", file=sys.stderr)
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2] if len(sys.argv) > 2 else None))
