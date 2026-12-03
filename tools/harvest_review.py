"""把「已批阅」测验页里答对的题沉淀进本地题库。

一次跑完全部课程，能白捡的答案先捡起来：这些题以后在任何课程/任何一轮
出现，题库都能直接命中，不用再问模型。

用法：
    python tools/harvest_review.py            # 全部课程
    python tools/harvest_review.py 大学语文    # 只跑匹配的课程
"""
from __future__ import annotations

import sys

from cxrush import font
from cxrush.answer.bank import question_hash
from cxrush.api import course as course_api
from cxrush.api import quiz as quiz_api
from cxrush.models import TaskKind
from cxrush.session import CxSession
from cxrush.store import Store


def harvest(s: CxSession, store: Store, course, log=print) -> tuple[int, int]:
    """返回 (答对入库数, 待作答数)。"""
    tasks = [t for t in course_api.collect_taskpoints(s, course) if t.kind is TaskKind.WORK]
    saved = pending = 0
    for task in tasks:
        try:
            ref = quiz_api.resolve_work(s, course, task)
        except quiz_api.QuizError as exc:
            log(f"  [skip] {task.name}: {exc}")
            continue
        if "selectWorkQuestion" in ref.url or "myAnswer" in ref.html:
            mapping = font.load_map(ref.html, store.home) or {}
            items = quiz_api.parse_review(ref.html, decode=lambda t: font.decode(t, mapping))
            hit = 0
            for it in items:
                # 批阅页会把「正确答案」原样印出来 —— 答错的题也能拿到标准答案，
                # 所以优先收正确答案，只有拿不到时才退回「我的答案（且答对）」。
                answer = it.right_answer or (it.my_answer if it.correct else "")
                if not answer:
                    continue
                if it.question.type.value == "judge":
                    answer = "true" if answer in ("对", "√", "正确", "true", "T") else "false"
                store.bank_put(
                    question_hash(it.question),
                    it.question.normalized_stem(),
                    it.question.type.value,
                    answer,
                    "review-key" if it.right_answer else "review",
                )
                hit += 1
            saved += hit
            log(f"  [已批阅] {task.name}: 收答案 {hit}/{len(items)} 已入库")
        else:
            mapping = font.load_map(ref.html, store.home) or {}
            quiz = quiz_api.parse_quiz(ref.html, page_url=ref.url, decode=lambda t: font.decode(t, mapping))
            pending += len(quiz.questions)
            log(f"  [待作答] {task.name}: {len(quiz.questions)} 题")
    return saved, pending


def main(pattern: str = "") -> int:
    s = CxSession.load("default")
    store = Store()
    courses = [c for c in course_api.list_courses(s) if not pattern or pattern in c.name]
    total_saved = total_pending = 0
    for course in courses:
        print(f"[{course.key}] {course.name}")
        saved, pending = harvest(s, store, course)
        total_saved += saved
        total_pending += pending
    print(f"合计：答对入库 {total_saved} 题 · 待作答 {total_pending} 题 · 题库共 {store.stats()['bank']} 条")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
