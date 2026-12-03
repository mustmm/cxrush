"""本地题库：题干归一化 → md5 去重 → 命中即答。"""
from __future__ import annotations

import hashlib
import re

from ..models import Question, QuestionType
from ..store import Store

_CHOICE_RE = re.compile(r"^[A-Z]{1,6}$")


def question_hash(question: Question) -> str:
    raw = f"{question.type.value}|{question.normalized_stem()}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def valid_for(question: Question, answer: str | None) -> bool:
    """库里的答案能不能直接用在题型上。

    题库早期被「模型答不出来时回的自然语言」污染过（把
    「The video is not available, so the blanks cannot be filled in.」当成填空答案存了下来），
    所以命中前必须按题型校验一次，否则会把错答案当权威答案交上去。
    """
    if not answer:
        return False
    value = answer.strip()
    if question.type is QuestionType.SINGLE:
        return bool(_CHOICE_RE.match(value)) and (
            not question.options or value in {o.label for o in question.options}
        )
    if question.type is QuestionType.MULTI:
        return bool(_CHOICE_RE.match(value)) and all(
            ch in {o.label for o in question.options} for ch in value
        ) if question.options else bool(_CHOICE_RE.match(value))
    if question.type is QuestionType.JUDGE:
        return value.lower() in {"true", "false"}
    # 填空/简答：只挡掉明显的「我答不出来」话术
    lowered = value.lower()
    bad_markers = (
        "not available", "cannot be filled", "cannot be written", "not provided",
        "please provide", "please supply", "无法作答", "无法确定", "缺少",
    )
    if len(value) > 12 and any(marker in lowered for marker in bad_markers):
        return False
    return True


class BankAnswerer:
    name = "bank"

    def __init__(self, store: Store) -> None:
        self.store = store

    def answer(self, question: Question) -> str | None:
        raw = self.store.bank_lookup(question_hash(question))
        if raw is None:
            return None
        return raw if valid_for(question, raw) else None

    def remember(self, question: Question, answer: str, source: str) -> None:
        if not valid_for(question, answer):
            return
        self.store.bank_put(
            question_hash(question),
            question.normalized_stem(),
            question.type.value,
            answer,
            source,
        )
