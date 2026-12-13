"""知到测验作答：文本投票 + 自检 + 本地题库缓存。

平台不给「查看正确答案」，所以准确率只能靠模型和校验。踩过的坑：
**判断题的选项顺序是随机的（有时「错」在前），让模型直接给字母会被顺序带偏**。
因此这里统一让模型输出**选项原文**，再由「原文 → 选项」映射回平台要的 id，
顺序怎么变都不会错；同一份卷子不同温度采样 3 次取多数，分歧题再用低温仲裁一次。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field

import httpx

from ..store import Store
from .cexec import match_option, run_c
from .exam import Question

SYSTEM = """你是中国高校网课答题助手，题目来自《C语言程序设计》等公共课。
输入是 JSON 数组，每项含 id/stem/type/options（选项按顺序编号 A、B、C…）。

输出 JSON：{"answers":[{"id":0,"a":"<答案原文>"}]}
- 单选题 / 判断题：a 必须是**某个选项的完整原文**（逐字照抄，不要写字母、不要改写）
- 多选题：a 是若干选项原文，用 "||" 连接
- 填空题：a 是按空顺序的答案，用 "||" 连接
- 简答题：a 是 3 句以内要点

要求：逐题作答、禁止留空；判断题请先判断正误，再找内容对应的那个选项原文；
不要被选项排列顺序影响。"""

LABELS = "ABCDEFGH"
_SPACE = re.compile(r"[\s\u3000]+")


def _norm(text: str) -> str:
    t = _SPACE.sub("", str(text or ""))
    return t.replace("，", ",").replace("。", ".").replace("（", "(").replace("）", ")")


def fingerprint(q: Question) -> str:
    raw = q.stem + "|" + "|".join(q.options[i].text for i in range(len(q.options)))
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def question_fp(q: Question) -> str:
    """只按题干指纹：选项顺序变了也能命中。"""
    return hashlib.md5(_norm(q.stem).encode("utf-8")).hexdigest()


@dataclass
class Solved:
    answers: dict[int, str] = field(default_factory=dict)      # index -> 选项原文 / 填空文本
    letters: dict[int, str] = field(default_factory=dict)      # index -> A/B/C…
    votes: dict[int, Counter] = field(default_factory=dict)
    from_bank: int = 0
    from_llm: int = 0
    from_exec: int = 0
    disputed: list[int] = field(default_factory=list)

    def summary(self) -> str:
        return (f"真跑代码 {self.from_exec} / 题库命中 {self.from_bank} / "
                f"模型作答 {self.from_llm} / 有争议 {len(self.disputed)}")


class ZhsSolver:
    def __init__(self, *, store: Store | None = None, model: str | None = None,
                 base_url: str | None = None, api_key: str | None = None,
                 samples: int = 3, timeout: float = 180.0, run_code: bool = True) -> None:
        base = base_url or os.getenv("CXRUSH_LLM_BASE") or "https://api.deepseek.com/v1"
        self.base_url = base.rstrip("/")
        self.model = model or os.getenv("CXRUSH_LLM_MODEL") or (
            "deepseek-reasoner" if "deepseek" in self.base_url else "gpt-4o-mini")
        self.api_key = api_key or os.getenv("CXRUSH_LLM_KEY", "")
        if not self.api_key:
            raise RuntimeError("缺少 API Key：设置 CXRUSH_LLM_KEY")
        self.store = store or Store()
        self.samples = max(1, samples)
        self.timeout = timeout
        self.run_code = run_code

    # ---------- LLM ----------
    def _ask(self, questions: list[Question], temperature: float) -> dict[int, str]:
        items = [{
            "id": q.index,
            "stem": q.stem,
            "type": q.type_name,
            "options": [f"{LABELS[i]}. {o.text}" for i, o in enumerate(q.options)],
        } for q in questions]
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(items, ensure_ascii=False)},
            ],
        }
        if "reasoner" not in self.model:
            payload["temperature"] = temperature
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        last: Exception | None = None
        for _ in range(3):
            try:
                resp = httpx.post(f"{self.base_url}/chat/completions", headers=headers,
                                  json=payload, timeout=self.timeout)
                resp.raise_for_status()
                return self._parse(resp.json()["choices"][0]["message"]["content"])
            except Exception as exc:
                last = exc
        raise RuntimeError(f"LLM 调用失败: {last}")

    @staticmethod
    def _parse(content: str) -> dict[int, str]:
        text = (content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", text).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}|\[.*\]", text, re.S)
            if not m:
                return {}
            data = json.loads(m.group(0))
        if isinstance(data, dict):
            data = data.get("answers") or []
        out: dict[int, str] = {}
        for item in data:
            if "id" not in item:
                continue
            ans = str(item.get("a") or item.get("answer") or "").strip()
            if ans:
                out[int(item["id"])] = ans
        return out

    # ---------- 文本 → 选项 ----------
    @staticmethod
    def to_letter(q: Question, text: str) -> str:
        """把模型给的答案原文映射成选项字母；不是选项题就原样返回。"""
        if not q.options:
            return text
        target = _norm(text)
        if len(target) <= 2 and target.upper() in LABELS[:len(q.options)]:
            return target.upper()          # 模型还是给了字母
        for i, o in enumerate(q.options):
            if _norm(o.text) == target:
                return LABELS[i]
        for i, o in enumerate(q.options):
            a, b = _norm(o.text), target
            if a and (a in b or b in a) and abs(len(a) - len(b)) <= 2:
                return LABELS[i]
        for i, o in enumerate(q.options):   # 判断题兜底：对/错、√/×
            a = _norm(o.text)[:1]
            if a and target[:1] == a:
                return LABELS[i]
        return ""

    # ---------- 主流程 ----------
    def solve(self, questions: list[Question]) -> Solved:
        result = Solved()
        pending: list[Question] = []
        for q in questions:
            if q.options and self.run_code:
                # 题干里自带可编译代码时，真跑一遍最准，直接压过模型
                out = run_c(q.stem)
                if out:
                    hit = match_option(out, [o.text for o in q.options])
                    if hit:
                        result.answers[q.index] = hit
                        result.letters[q.index] = self.to_letter(q, hit)
                        result.from_exec += 1
                        continue
            hit = self.store.bank_lookup(question_fp(q))
            if hit:
                result.answers[q.index] = hit
                if q.options:
                    letter = self.to_letter(q, hit)
                    if letter:
                        result.letters[q.index] = letter
                result.from_bank += 1
            else:
                pending.append(q)
        if not pending:
            return result

        rounds = [self._ask(pending, t) for t in (0.2, 0.7, 1.0)]

        for q in pending:
            votes: Counter = Counter()
            raw_votes: dict[str, str] = {}
            for r in rounds:
                text = r.get(q.index)
                if not text:
                    continue
                if q.options:
                    letter = self.to_letter(q, text)
                    if letter:
                        votes[letter] += 1
                        raw_votes.setdefault(letter, text)
                else:
                    votes[text] += 1
            result.votes[q.index] = votes
            if not votes:
                continue
            ranked = votes.most_common()
            if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
                result.disputed.append(q.index)
                continue
            top = ranked[0][0]
            if q.options:
                result.letters[q.index] = top
                result.answers[q.index] = q.options[LABELS.index(top)].text if top in LABELS else top
            else:
                result.answers[q.index] = top
            result.from_llm += 1

        if result.disputed:  # 低温仲裁
            tie_qs = [q for q in pending if q.index in set(result.disputed)]
            tie = self._ask(tie_qs, 0.0)
            for q in tie_qs:
                text = tie.get(q.index)
                if not text:
                    continue
                if q.options:
                    letter = self.to_letter(q, text)
                    if letter:
                        result.letters[q.index] = letter
                        result.answers[q.index] = q.options[LABELS.index(letter)].text
                else:
                    result.answers[q.index] = text
                result.from_llm += 1

        for q in pending:
            ans = result.answers.get(q.index)
            if ans:
                self.store.bank_put(question_fp(q), q.stem, f"zhs-{q.qtype}", ans, self.model)
        return result
