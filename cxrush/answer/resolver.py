"""题库 → LLM → 复核 的三级答题链。

题库命中的题不再花钱；没命中的整页一次请求交给模型；
开了 --verify 的题（一般是高分模式下的全部题）会用第二个温度再答一遍，
两次不一致的题标出来，交卷前人工/再审一次。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..models import Question, QuestionType
from ..store import Store
from .bank import BankAnswerer
from .base import normalize
from .llm import LLMAnswerer

_OBJECTIVE = {QuestionType.SINGLE, QuestionType.MULTI, QuestionType.JUDGE}


@dataclass
class SolveReport:
    answers: dict[int, str] = field(default_factory=dict)
    from_bank: int = 0
    from_llm: int = 0
    conflicts: list[int] = field(default_factory=list)
    unresolved: list[int] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"题库命中 {self.from_bank} / 模型作答 {self.from_llm} / "
            f"冲突 {len(self.conflicts)} / 未解 {len(self.unresolved)}"
        )


class Resolver:
    def __init__(self, store: Store, llm: LLMAnswerer | None = None) -> None:
        self.store = store
        self.bank = BankAnswerer(store)
        self.llm = llm

    def solve(self, questions: list[Question], *, verify: bool = False) -> SolveReport:
        report = SolveReport()

        def try_bank(question: Question) -> str:
            raw = self.bank.answer(question)
            return normalize(question, raw or "")

        for question in questions:
            value = try_bank(question)
            if value:
                report.answers[question.index] = value
                report.from_bank += 1

        misses = [q for q in questions if q.index not in report.answers]
        if misses and self.llm:
            raw = self.llm.answer_batch(misses)
            for question in misses:
                value = normalize(question, raw.get(question.index, ""))
                if value:
                    report.answers[question.index] = value
                    report.from_llm += 1
                    self.bank.remember(question, value, source=f"llm:{self.llm.model}")

        if verify and self.llm:
            # 只复核客观题：主观题（名词解释/翻译/简答）模型每次措辞都不同，
            # 拿两次文本比对只会刷出一堆假冲突。
            targets = [
                q for q in questions if q.index in report.answers and q.type in _OBJECTIVE
            ]
            second = self.llm.answer_batch(targets)
            disputed: list[Question] = []
            for question in targets:
                again = normalize(question, second.get(question.index, ""))
                if again and again != report.answers[question.index]:
                    disputed.append(question)
            if disputed:
                # 两票不一致的客观题再问一次，三票取多数；没有多数就保留第一次的答案
                third = self.llm.answer_batch(disputed)
                for question in disputed:
                    votes = [
                        report.answers[question.index],
                        normalize(question, second.get(question.index, "")),
                        normalize(question, third.get(question.index, "")),
                    ]
                    counts = {v: votes.count(v) for v in votes if v}
                    best = max(counts, key=counts.get) if counts else ""
                    if best and counts.get(best, 0) >= 2:
                        report.answers[question.index] = best
                    else:
                        report.conflicts.append(question.index)

        report.unresolved = [q.index for q in questions if q.index not in report.answers]
        return report

    def remember(
        self, questions: list[Question], answers: dict[int, str], *, source: str = "verified"
    ) -> int:
        """交卷拿到高分后，把这页答案写回题库 —— 下次同题直接命中，不再花 token。"""
        saved = 0
        for question in questions:
            value = answers.get(question.index)
            if value:
                self.bank.remember(question, value, source=source)
                saved += 1
        return saved
