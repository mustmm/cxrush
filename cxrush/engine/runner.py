"""任务编排：视频任务点 -> 章节测验。

CLI 只负责解析参数，所有"跑"的逻辑在这里，方便以后挂多账号队列。

视频侧的核心在 `engine.watcher`。实测结论是：服务端接受的 playingTime 跃迁
不直接换来完成，真正决定 isPassed 的是按时长累计的观看量，速率约等于墙钟
1x。所以这里不再追求"单任务点超速"，而是把任务点铺开并行 —— 并行度就是总
时长的除数。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urljoin

from .. import font
from ..answer.resolver import Resolver
from ..api import course as course_api
from ..api import doc as doc_api
from ..api import quiz as quiz_api
from ..constants import HOST, PASS_SCORE
from ..models import Course, TaskKind, TaskPoint
from ..session import CxSession
from ..store import Store
from . import watcher
from .watcher import WatchConfig


@dataclass
class RunStats:
    done: int = 0
    skipped: int = 0
    failed: int = 0
    notes: list[str] = field(default_factory=list)

    def line(self) -> str:
        return f"完成 {self.done} / 跳过 {self.skipped} / 失败 {self.failed}"


class Runner:
    def __init__(
        self,
        session: CxSession,
        course: Course,
        store: Store,
        console,
        *,
        speed: float = 8.0,
        dry_run: bool = False,
        limit: int = 0,
        parallel: int = 8,
        jump: float = 60.0,
        interval: float = 45.0,
    ) -> None:
        self.s = session
        self.course = course
        self.store = store
        self.console = console
        self.speed = speed
        self.dry_run = dry_run
        self.limit = limit
        self.parallel = parallel
        self.watch_cfg = WatchConfig(
            jump=jump, interval=interval, jitter=4.0, dry_run=dry_run
        )

    # ---- 视频 -----------------------------------------------------------
    def _playable(self, chapter: str | None) -> list[TaskPoint]:
        tasks = course_api.collect_taskpoints(self.s, self.course, chapter)
        tasks = [t for t in tasks if t.playable and not t.finished]
        return tasks[: self.limit] if self.limit else tasks

    def video(self, chapter: str | None = None) -> RunStats:
        stats = RunStats()
        tasks = self._playable(chapter)
        if not tasks:
            self.console.print("[green]没有待完成的视频任务点[/]")
            self.docs(chapter, stats=stats)
            self.console.print(stats.line())
            return stats

        total_seconds = sum(t.duration for t in tasks)
        longest = max(t.duration for t in tasks)
        workers = max(1, min(self.parallel, len(tasks)))
        eta = longest / 60 if not self.dry_run else 0
        self.console.print(
            f"[cyan]待刷 {len(tasks)} 个任务点 / 共 {total_seconds / 3600:.2f}h[/] "
            f"并行 {workers} · {self.watch_cfg.interval:.0f}s/拍 "
            f"· 预计 {eta:.0f} 分钟（最长的任务点决定墙钟）"
        )

        results = watcher.run_parallel(
            self.s,
            self.course,
            tasks,
            self.watch_cfg,
            workers=workers,
            log=lambda msg: self.console.print(msg),
        )

        for res in sorted(results, key=lambda r: r.task.chapter_id):
            label = res.task.name or res.task.object_id
            if res.passed:
                stats.done += 1
                self.store.set_progress(
                    self.course.key,
                    res.task.object_id,
                    clip=res.duration,
                    status="done",
                    chapter_id=res.task.chapter_id,
                    kind=res.task.kind.value,
                )
                self.console.print(f"[green]通过[/] {label}（{res.beats} 拍 / {res.seconds / 60:.1f} 分钟）")
            else:
                stats.failed += 1
                stats.notes.append(f"{label} 未确认完成")
                detail = res.errors[0] if res.errors else "未拿到 isPassed"
                self.console.print(f"[yellow]未过[/] {label} {detail}")
        self.docs(chapter, stats=stats)
        self.console.print(stats.line())
        return stats

    def docs(self, chapter: str | None = None, *, stats: RunStats | None = None) -> RunStats:
        """文档 / PPT 任务点：每个一次 GET 就完成，串行发，跟着限速走。"""
        own = stats is None
        stats = stats or RunStats()
        tasks = [
            t
            for t in course_api.collect_taskpoints(self.s, self.course, chapter)
            if t.readable and not t.finished
        ]
        if self.limit:
            tasks = tasks[: self.limit]
        if not tasks:
            return stats
        self.console.print(f"[cyan]待读 {len(tasks)} 个文档 / PPT 任务点[/]")
        for task in tasks:
            label = task.name or task.job_id
            if self.dry_run:
                self.console.print(f"[dim]（演练）会标记为已读：{label}[/]")
                continue
            try:
                result = doc_api.complete(self.s, self.course, task)
            except Exception as exc:  # 网络抖动不打断整批
                stats.failed += 1
                stats.notes.append(f"{label} 请求失败：{exc}")
                self.console.print(f"[red]失败[/] {label} {exc}")
                continue
            if doc_api.ok(result):
                stats.done += 1
                self.store.set_progress(
                    self.course.key,
                    task.job_id or task.object_id or label,
                    clip=0.0,
                    status="done",
                    chapter_id=task.chapter_id,
                    kind=task.kind.value,
                )
                self.console.print(f"[green]已读[/] {label}")
            else:
                stats.failed += 1
                msg = result.get("msg") or result.get("raw") or "未知响应"
                stats.notes.append(f"{label} 未标记成功：{msg}")
                self.console.print(f"[yellow]未成[/] {label} {msg}")
        if own:
            self.console.print(stats.line())
        return stats

    # ---- 测验 -----------------------------------------------------------
    def quizzes(self, chapter: str | None = None, resolver=None, verify: bool = True) -> RunStats:
        """章节测验：api/work 解析 id → 拉作答页 → 字体反混淆 → 答题 → validate → 交卷 → 看分数。"""
        stats = RunStats()
        tasks = [
            t
            for t in course_api.collect_taskpoints(self.s, self.course, chapter)
            if t.kind == TaskKind.WORK and t.work_id
        ]
        skipped_done = sum(1 for t in tasks if t.finished)
        tasks = [t for t in tasks if not t.finished]
        if skipped_done:
            self.console.print(f"[dim]已完成的测验 {skipped_done} 个，跳过[/]")
        if self.limit:
            tasks = tasks[: self.limit]
        if not tasks:
            self.console.print("[green]没有待做的章节测验[/]")
            return stats

        for index, task in enumerate(tasks, 1):
            label = task.name or task.work_id
            self.console.print(f"[cyan]{index}/{len(tasks)}[/] 测验 {label}")
            cards_ref = course_api.cards_url(self.course, task.chapter_id)
            try:
                ref = quiz_api.resolve_work(self.s, self.course, task, referer=cards_ref)
            except Exception as exc:
                stats.failed += 1
                self.console.print(f"    [red]解析测验入口失败: {exc}[/]")
                continue

            # cards 里作业节点看不出交没交过（isPassed 恒为空），只能看落地页：
            # 已批阅页会带 myAnswer / selectWorkQuestion，题目已经没有选项了。
            already = ("myAnswer" in ref.html) or ("selectWorkQuestion" in ref.url) or (
                "重新提交" in ref.html and "num_option" not in ref.html
            )
            if already:
                stats.skipped += 1
                self.console.print("    [dim]该测验已交过卷（批阅页），跳过[/]")
                continue

            # 作业页把正文换成生僻字再用自定义字体画回来，先建字形映射表
            try:
                mapping = font.load_map(ref.html, self.store.home)
            except Exception as exc:
                mapping = {}
                self.console.print(f"    [yellow]字体反混淆跳过: {exc}[/]")
            quiz = quiz_api.parse_quiz(
                ref.html, page_url=ref.url, decode=lambda text: font.decode(text, mapping)
            )
            if not quiz.questions:
                stats.skipped += 1
                self.console.print("    [yellow]页面没解析出题目，跳过[/]")
                continue
            self.console.print(
                f"    题量 {len(quiz.questions)} · 满分 {quiz.total_score:g} · "
                f"workId {ref.work_id}/{ref.answer_id}"
            )

            if resolver is None:
                stats.failed += 1
                self.console.print("    [red]没有配置答题器（--llm 或已有题库）[/]")
                continue

            report = resolver.solve(quiz.questions, verify=verify)
            self.console.print(f"    {report.summary()}")
            for q in quiz.questions:
                picked = report.answers.get(q.index, "")
                self.console.print(f"      [{q.index}] {picked or '—'} :: {q.stem[:46]}")
            if report.unresolved:
                self.console.print(f"    [yellow]未解题目: {report.unresolved}[/]")
            if report.conflicts:
                self.console.print(f"    [yellow]两次作答不一致: {report.conflicts}[/]")

            if self.dry_run or not report.answers:
                continue

            check = quiz_api.validate(self.s, self.course, task.chapter_id, referer=ref.url)
            status = str(check.get("status"))
            if status == "1":
                stats.failed += 1
                self.console.print("    [red]交卷前置校验：账号异常，需要重新登录[/]")
                continue
            if status == "2":
                stats.failed += 1
                self.console.print("    [red]交卷前置校验：需要图形验证码，本工具不处理[/]")
                continue

            result = quiz_api.submit(self.s, quiz, report.answers, referer=ref.url)
            if not quiz_api.submit_ok(result):
                msg = str(result.get("msg") or "")
                if any(word in msg for word in ("过期", "已结束", "已截止", "关闭")):
                    # 截止时间已过：卡片里还挂着任务点，但服务端不接受提交，重试也没用
                    stats.skipped += 1
                    self.console.print(f"    [yellow]无法提交：{msg}（任务点已过期，跳过）[/]")
                    continue
                stats.failed += 1
                self.console.print(f"    [red]交卷失败: {result}[/]")
                continue

            score = None
            if result.get("url"):
                try:
                    page = quiz_api.fetch_result(
                        self.s, quiz, url_override=urljoin(HOST["mooc1"], result["url"]),
                        referer=ref.url,
                    )
                    score = quiz_api.parse_score(page.get("html", ""))
                except Exception as exc:
                    self.console.print(f"    [yellow]回读分数失败: {exc}[/]")
            elif result.get("html") and result.get("raw"):
                # 交卷响应本身就是结果页
                score = quiz_api.parse_score(str(result.get("raw")))

            stats.done += 1
            self.store.set_progress(
                self.course.key,
                task.work_id,
                status="done",
                chapter_id=task.chapter_id,
                kind="work",
            )
            if score is not None:
                self.console.print(f"    [green]交卷成功[/] 本次成绩 {score:g}")
                if score >= PASS_SCORE and isinstance(resolver, Resolver):
                    resolver.remember(quiz.questions, report.answers)
            else:
                self.console.print("    [green]交卷成功[/]（分数未回读到）")
        self.console.print(stats.line())
        return stats
