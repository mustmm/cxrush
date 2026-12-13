"""``cxrush zhs`` 子命令：知到 / 智慧树那一条线的入口。

设计上和学习通那条线互不干扰：Cookie 文件不同（``cookies_zhs.json``）、
密钥和加密不同、上报节奏不同。哪天门课换了平台，只在命令前缀上换一个字。
"""

from __future__ import annotations

import webbrowser

import typer
from rich.console import Console
from rich.table import Table

from . import api
from .engine import ZHS_PLATFORM_NAME, watch_course
from .models import ZhsCourse
from .session import PASSPORT, ZhsAuthError, ZhsError, ZhsSession, cookie_path, parse_cookie_string

app = typer.Typer(no_args_is_help=True, help="知到 / 智慧树：登录、看课程、刷课时")
console = Console()

LOGIN_URL = f"{PASSPORT}/login"


def _open_session(name: str) -> ZhsSession:
    session = ZhsSession.load(name)
    if not session.logged_in():
        console.print("[red]还没有知到 Cookie。先跑 `cxrush zhs login`（或加 --cookie）。[/]")
        raise typer.Exit(2)
    return session


def _pick(courses: list[ZhsCourse], selector: str) -> ZhsCourse:
    if selector in (".", "0") and courses:
        return courses[0]
    if selector.isdigit() and int(selector) < len(courses):
        return courses[int(selector)]
    hits = [c for c in courses if selector in c.name or selector == str(c.course_id)]
    if not hits:
        raise typer.BadParameter(f"没匹配到课程：{selector}")
    if len(hits) > 1:
        names = ", ".join(f"{i}:{c.name}" for i, c in enumerate(hits))
        raise typer.BadParameter(f"匹配到多门课程，请用序号：{names}")
    return hits[0]


@app.command("login")
def login(
    cookie: str = typer.Option("", "--cookie", "-c", help="浏览器里复制的 Cookie 整串（含 jt-cas）"),
    name: str = typer.Option("zhs", "--name", help="账号名，多账号用不同名字"),
    browser: bool = typer.Option(False, "--browser", "-b", help="开独立浏览器窗口登录，自动读走 Cookie"),
    open_browser: bool = typer.Option(False, "--open", help="先用系统默认浏览器打开登录页"),
    timeout: float = typer.Option(300.0, "--timeout", help="浏览器登录最多等多少秒"),
) -> None:
    """保存知到 Cookie 并立即验证。三种来源：--browser / --cookie / --open。"""
    if open_browser:
        webbrowser.open(LOGIN_URL)
        console.print(f"已在浏览器打开 {LOGIN_URL}")
        console.print("登录后按 F12 → Network → 刷新页面 → 任一请求的 Request Headers → Cookie 整串复制")

    if browser:
        from ..login import LoginError, browser_cookies

        try:
            jar = browser_cookies(
                start_url=LOGIN_URL,
                domain_hint="zhihuishu",
                ready_key="jt-cas",
                timeout=timeout,
                log=lambda text: console.print(text),
            )
        except LoginError as exc:
            console.print(f"[red]浏览器登录失败：{exc}[/]")
            raise typer.Exit(1)
        session = ZhsSession(jar, name=name)
    else:
        if not cookie:
            console.print("用法：cxrush zhs login --browser  或  --cookie \"jt-cas=...; CASLOGIN=...\"")
            raise typer.Exit(1)
        jar = parse_cookie_string(cookie)
        if "jt-cas" not in jar:
            console.print("[yellow]这串 Cookie 里没有 jt-cas，多半不是知到的登录态。[/]")
        session = ZhsSession(jar, name=name)

    try:
        me = api.whoami(session)
    except ZhsError as exc:
        console.print(f"[red]验证失败：{exc}[/]")
        raise typer.Exit(1)
    path = session.save()
    console.print(f"[green]已登录：{me.get('realName') or me.get('username') or '?'}[/]")
    console.print(f"Cookie 已保存到 {path}")


@app.command("status")
def status(name: str = typer.Option("zhs", "--name")) -> None:
    """看当前 Cookie 是谁、还有效吗。"""
    session = _open_session(name)
    try:
        me = api.whoami(session)
    except ZhsAuthError as exc:
        console.print(f"[red]Cookie 已失效：{exc}[/]")
        raise typer.Exit(1)
    console.print(f"平台：{ZHS_PLATFORM_NAME}")
    console.print(f"账号：{me.get('realName') or me.get('username')}  uuid={me.get('uuid')}")
    console.print(f"Cookie：{cookie_path(name)}")


@app.command("courses")
def courses(name: str = typer.Option("zhs", "--name")) -> None:
    """列出知到里的课程。"""
    session = _open_session(name)
    items = api.list_courses(session)
    if not items:
        console.print("[yellow]没取到课程，可能是 Cookie 权限不足或这学期没有共享课。[/]")
        raise typer.Exit(1)
    table = Table(title=f"{ZHS_PLATFORM_NAME} 课程 {len(items)} 门")
    table.add_column("#", justify="right")
    table.add_column("课程")
    table.add_column("courseId", justify="right")
    table.add_column("recruitAndCourseId")
    for index, course in enumerate(items):
        table.add_row(str(index), course.name, str(course.course_id), course.secret[:16] + "…")
    console.print(table)


@app.command("videos")
def videos(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    name: str = typer.Option("zhs", "--name"),
) -> None:
    """列出某门课的视频任务点与进度。"""
    session = _open_session(name)
    picked = _pick(api.list_courses(session), course)
    api.open_course(session, picked)
    lessons = api.lessons_of(session, picked)
    table = Table(title=f"{picked.name} · {len(lessons)} 个任务点")
    table.add_column("状态")
    table.add_column("任务点")
    table.add_column("时长", justify="right")
    table.add_column("已记录", justify="right")
    table.add_column("进度", justify="right")
    for item in lessons:
        if not item.playable:
            continue
        state = "[green]已完成[/]" if item.finished else "[yellow]待刷[/]"
        table.add_row(
            state,
            item.name[:46],
            f"{item.video_sec}s",
            f"{item.watched}s",
            f"{item.progress() * 100:.0f}%",
        )
    console.print(table)


@app.command("popups")
def popups(
    course: str = typer.Argument(...),
    name: str = typer.Option("zhs", "--name"),
) -> None:
    """只看这个课程有哪些视频带弹题、弹在第几秒（不刷课）。"""
    session = _open_session(name)
    picked = _pick(api.list_courses(session), course)
    api.open_course(session, picked)
    lessons = api.lessons_of(session, picked)
    total = 0
    for item in lessons:
        if not item.playable:
            continue
        try:
            points = api.popup_points(session, picked, item)
        except ZhsError as exc:
            console.print(f"[yellow]{item.name[:30]} 取弹题失败：{exc}[/]")
            continue
        if points:
            total += len(points)
            console.print(
                f"{item.name[:40]}：[cyan]{len(points)}[/] 个弹题点 · "
                + ", ".join(f"{p.time_sec}s" for p in points[:8])
            )
    if not total:
        console.print("这门课没有弹题点（或者服务端没返回）。")


@app.command("watch")
def watch(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    name: str = typer.Option("zhs", "--name"),
    speed: float = typer.Option(4.0, "--speed", help="倍速：越大上报间隔越短"),
    workers: int = typer.Option(1, "--workers", "-p", help="并发任务点数；知到只允许 1 个播放窗口，>1 会被判多窗口"),
    span: int = typer.Option(10, "--span", help="每段上报覆盖的秒数"),
    limit: int = typer.Option(0, "--limit", help="只刷前 N 个任务点（0=全部）"),
    popups: bool = typer.Option(True, "--popups/--no-popups", help="是否自动答弹题"),
    yes: bool = typer.Option(False, "--yes", "-y", help="跳过确认"),
) -> None:
    """刷完这门课所有没看完的视频。"""
    session = _open_session(name)
    picked = _pick(api.list_courses(session), course)
    api.open_course(session, picked)
    lessons = api.lessons_of(session, picked)
    todo = [item for item in lessons if item.playable and not item.finished]
    if not todo:
        console.print("[green]这门课的视频都已完成。[/]")
        return
    hours = sum(item.remain for item in todo) / 3600
    if workers > 1:
        console.print("[yellow]知到按账号统计同时播放的窗口数，--workers>1 大概率被判「疑是多窗口观看」（code -10），建议保持 1。[/]")
    console.print(
        f"{picked.name}：待刷 [cyan]{len(todo)}[/] 个任务点 / {hours:.2f}h · "
        f"并发 {workers} · {span}s/段 · {speed:g}x"
    )
    console.print(f"预计墙钟约 {hours * 3600 / max(1.0, speed) / 60:.0f} 分钟（不含风控退避）")
    if not yes and not typer.confirm("开始？", default=True):
        raise typer.Exit(1)

    outcomes = watch_course(
        session,
        picked,
        speed=speed,
        workers=workers,
        span=span,
        popups=popups,
        limit=limit or None,
        log=lambda text: console.print(text),
    )
    done = sum(1 for item in outcomes if item.ok)
    console.print(
        f"[bold]完成 {done} / 失败 {len(outcomes) - done}[/] · "
        f"弹题 {sum(item.popups for item in outcomes)} 次"
    )
