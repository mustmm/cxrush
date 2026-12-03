"""答题器接口。

所有答题器只做一件事：给它一道题，返回「可直接写进表单的值」。
归一化（A / AB / true / 文本）在 resolver 里统一做，答题器不关心表单细节。
"""
from __future__ import annotations

from typing import Protocol

from ..models import Question


class Answerer(Protocol):
    name: str

    def answer(self, question: Question) -> str | None:
        """答不出返回 None，由下一级兜底。"""
        ...


def normalize(question: Question, raw: str) -> str:
    """把模型/题库的输出压成学习通表单认的值。"""
    from ..models import QuestionType

    value = (raw or "").strip()
    if not value:
        return ""

    if question.type in (QuestionType.SINGLE, QuestionType.MULTI):
        letters = "".join(sorted(set(ch for ch in value.upper() if "A" <= ch <= "Z")))
        if letters:
            return letters if question.type == QuestionType.MULTI else letters[0]
        # 模型可能直接回选项全文，反查一次
        for option in question.options:
            if option.text and option.text in value:
                return option.label
        return ""

    if question.type == QuestionType.JUDGE:
        lowered = value.lower()
        if lowered in ("true", "t", "对", "正确", "√", "yes", "是"):
            return "true"
        if lowered in ("false", "f", "错", "错误", "×", "no", "否"):
            return "false"
        return "true" if "对" in value or "正确" in value else ("false" if value else "")

    return value
