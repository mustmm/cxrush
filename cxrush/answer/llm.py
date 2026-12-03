"""OpenAI 兼容接口答题。一次请求答一整页题，省往返。"""
from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from ..models import Question, QuestionType

SYSTEM = """你是网课答题器。输入是一个 JSON 数组，每项含 id/stem/type/options。
按题型给答案，只输出 JSON 对象 {"answers":[{"id":0,"a":"..."}]}，不要解释。
规约：
- single：一个选项字母，如 "B"
- multi：多个选项字母，按字母升序，如 "ABD"
- judge："true" 或 "false"
- fill：按空顺序给出内容，用 "||" 分隔
- essay：给 3 句以内的要点答案
不确定也要给最可能的一个，禁止留空。"""


class LLMAnswerer:
    name = "llm"

    def __init__(
        self,
        *,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        temperature: float = 0.1,
        timeout: float = 90.0,
    ) -> None:
        base = base_url or os.getenv("CXRUSH_LLM_BASE") or "https://api.deepseek.com/v1"
        self.base_url = base.rstrip("/")
        default_model = "deepseek-chat" if "deepseek" in self.base_url else "gpt-4o-mini"
        self.model = model or os.getenv("CXRUSH_LLM_MODEL") or default_model
        self.api_key = api_key or os.getenv("CXRUSH_LLM_KEY", "")
        self.temperature = temperature
        self.timeout = timeout
        if not self.api_key:
            raise RuntimeError("缺少 API Key：设置 CXRUSH_LLM_KEY")

    def _payload(self, questions: list[Question]) -> dict[str, Any]:
        items = [
            {
                "id": q.index,
                "stem": q.stem,
                "type": q.type.value,
                "options": [{"l": o.label, "t": o.text} for o in q.options],
            }
            for q in questions
        ]
        return {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(items, ensure_ascii=False)},
            ],
        }

    @staticmethod
    def _parse(content: str) -> dict[int, str]:
        text = content.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", text).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}|\[.*\]", text, re.S)
            if not match:
                return {}
            data = json.loads(match.group(0))
        if isinstance(data, dict):
            data = data.get("answers", [])
        return {int(item["id"]): str(item.get("a", "")) for item in data if "id" in item}

    def answer_batch(self, questions: list[Question]) -> dict[int, str]:
        if not questions:
            return {}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                resp = httpx.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=self._payload(questions),
                    timeout=self.timeout,
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = self._parse(content)
                if parsed:
                    return parsed
            except Exception as exc:  # 网络 / 限流 / 解析失败统一重试
                last_error = exc
        if last_error:
            raise RuntimeError(f"LLM 答题失败: {last_error}")
        return {}

    def answer(self, question: Question) -> str | None:
        return self.answer_batch([question]).get(question.index)
