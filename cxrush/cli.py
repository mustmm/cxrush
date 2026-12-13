"""命令行入口。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from . import config
from .answer import LLMAnswerer, Resolver
from .api import course as course_api
from .crypto import detect_calibration  # noqa: F401  （保留给二次开发时自检签名族）
from .engine.runner import Runner
from .env import load_env
from .models import Course
from .session import CxSession, parse_cookie_string
from .store import Store
from .zhs import cli as zhs_cli

app = typer.Typer(no_args_is_help=True, add_completion=False, help="超星学习通课程自动化 CLI")
bank_app = typer.Typer(no_args_is_help=True, help="本地题库：导入已确认答案、查看命中情况")
app.add_typer(bank_app, name="bank")
app.add_typer(zhs_cli.app, name="zhs", help="知到 / 智慧树：登录、看课程、刷课时")
console = Console()
load_env()


def _load(name: str) -> CxSession:
    try:
        return CxSession.load(name)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(2)


def _pick(courses: list[Course], selector: str) -> Course:
    if selector in (".", "0") and courses:
        return courses[0]
    if selector.isdigit() and int(selector) < len(courses):
        return courses[int(selector)]
    hits = [c for c in courses if selector in c.name or selector == c.key]
    if not hits:
        raise typer.BadParameter(f"没匹配到课程: {selector}")
    if len(hits) > 1:
        names = ", ".join(f"{i}:{c.name}" for i, c in enumerate(hits))
        raise typer.BadParameter(f"匹配到多门课程，请用序号: {names}")
    return hits[0]


def _resolver(store: Store, use_llm: bool) -> Resolver | None:
    if not use_llm:
        return Resolver(store, llm=None)
    try:
        return Resolver(store, llm=LLMAnswerer())
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/]")
        return None


@app.command()
def version() -> None:
    """打印版本。"""
    console.print(f"cxrush {__version__}")


@app.command()
def doctor() -> None:
    """检查登录态、模型与本地目录（第一次用先跑这个）。"""
    info = config.summary()
    table = Table(title="环境自检")
    table.add_column("项目")
    table.add_column("状态")
    table.add_row("python", sys.version.split()[0])
    table.add_row("数据目录", info["home"])
    table.add_row(
        "登录态",
        f"[green]已登录 · uid {info['uid']}[/]"
        if info["cookie_ready"]
        else f"[yellow]未登录，执行 cxrush login 导入 Cookie[/]",
    )
    table.add_row(
        "答题模型",
        f"[green]{info['llm_model']} @ {info['llm_base']} · key {info['llm_key']}[/]"
        if info["llm_ready"]
        else "[yellow]未配置 CXRUSH_LLM_KEY（可以只靠题库刷题，但新题会留空）[/]",
    )
    table.add_row("配置文件", info["env_path"])
    console.print(table)
    if not info["cookie_ready"]:
        console.print("\n[yellow]下一步：cxrush setup （一条命令配好 Cookie 和模型）[/]")


@app.command()
def setup(
    name: str = typer.Option("default", "--name", help="账号档案名（多账号就用不同名字）"),
    account: str = typer.Option(None, "--account", help="手机号（不填就交互询问）"),
    password: str = typer.Option(None, "--password", help="密码（不填就交互询问）"),
    browser: bool = typer.Option(False, "--browser", help="改用浏览器登录（扫码/验证码时用）"),
) -> None:
    """一次配好登录态和答题模型（可重复执行，只补没填的）。"""
    import typer as _typer

    from . import login as login_api

    console.print("[bold]第一步：登录[/]")
    console.print(
        "  直接用学习通手机号 + 密码登录，不需要打开浏览器、也不需要复制 Cookie。\n"
        "  如果账号被要求图形验证码，加 --browser 换用浏览器登录。"
    )
    if browser:
        result = login_api.browser_login(name=name, log=lambda m: console.print(f"[dim]{m}[/]"))
    else:
        uname = account or _typer.prompt("手机号（直接回车=跳过登录）", default="", show_default=False)
        if not uname.strip():
            console.print("[yellow]已跳过登录，沿用现有登录态[/]")
            result = None
        else:
            pwd = password or _typer.prompt("密码", hide_input=True)
            result = login_api.password_login(uname.strip(), pwd, name=name)
    if result is not None:
        if not result.ok:
            console.print(f"[red]{result.message}[/]")
            console.print("[dim]提示：被要求验证码时改用 `cxrush setup --browser`[/]")
            raise _typer.Exit(2)
        console.print(f"[green]{result.message}[/] uid={result.uid}")

    console.print("\n[bold]第二步：答题模型（可跳过）[/]")
    console.print("  没有 key 也能刷视频、做题库里已有的题；只是遇到新题会空着。")
    key = _typer.prompt("API Key（回车=跳过）", default="", show_default=False)
    base = _typer.prompt(
        "接口地址（兼容 OpenAI 格式）",
        default=os.getenv("CXRUSH_LLM_BASE", config.DEFAULTS["CXRUSH_LLM_BASE"]),
    )
    model = _typer.prompt("模型名", default=os.getenv("CXRUSH_LLM_MODEL", config.DEFAULTS["CXRUSH_LLM_MODEL"]))
    if key.strip() or base or model:
        path = config.save_env(
            {
                "CXRUSH_LLM_KEY": key.strip(),
                "CXRUSH_LLM_BASE": base.strip(),
                "CXRUSH_LLM_MODEL": model.strip(),
            }
        )
        console.print(f"[green]模型配置已写入[/] -> {path}")
        console.print("[dim]新的 key 需要重开终端（或重开 GUI）才会生效[/]")

    console.print("")
    doctor()


@app.command()
def login(
    account: str = typer.Option(None, "--account", "-u", help="手机号"),
    password: str = typer.Option(None, "--password", "-p", help="密码"),
    browser: bool = typer.Option(False, "--browser", help="打开浏览器登录，登录完自动读取（扫码/验证码时用）"),
    cookie: str = typer.Option(None, "--cookie", help="也可以直接贴一段浏览器 Cookie"),
    cookie_file: Path = typer.Option(None, "--cookie-file", help="从文件读取 Cookie"),
    name: str = typer.Option("default", "--name", help="账号档案名"),
) -> None:
    """登录并保存登录态（默认手机号+密码，不需要浏览器）。"""
    from . import login as login_api

    raw = cookie or (cookie_file.read_text("utf-8") if cookie_file else None)
    if raw:
        try:
            path = config.save_cookies(raw, name)
            jar = parse_cookie_string(raw)
        except ValueError as exc:
            console.print(f"[red]{exc}[/]")
            raise typer.Exit(2) from exc
        console.print(f"已保存 {len(jar)} 个 cookie -> {path}")
        return

    if browser:
        result = login_api.browser_login(name=name, log=lambda m: console.print(f"[dim]{m}[/]"))
    else:
        uname = account or typer.prompt("手机号")
        pwd = password or typer.prompt("密码", hide_input=True)
        result = login_api.password_login(uname, pwd, name=name)

    if not result.ok:
        console.print(f"[red]{result.message}[/]")
        raise typer.Exit(2)
    console.print(f"[green]{result.message}[/] uid={result.uid} fid={result.fid}")


@app.command()
def courses(name: str = typer.Option("default", "--name")) -> None:
    """列出账号下的课程。"""
    items = course_api.list_courses(_load(name))
    table = Table(title=f"课程 {len(items)} 门")
    table.add_column("#", width=3)
    table.add_column("课程")
    table.add_column("courseid_classid")
    for i, c in enumerate(items):
        table.add_row(str(i), c.name, c.key)
    console.print(table)


@app.command()
def chapters(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    name: str = typer.Option("default", "--name"),
) -> None:
    """列出章节。"""
    session = _load(name)
    target = _pick(course_api.list_courses(session), course)
    for c in course_api.list_chapters(session, target):
        console.print(f"[cyan]{c.index:>2}[/] {c.chapter_id}  {c.name}")


@app.command()
def video(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    chapter: str = typer.Option(None, "--chapter", help="只跑某一章"),
    speed: float = typer.Option(8.0, "--speed", help="倍速：每秒真实时间推进多少秒素材"),
    limit: int = typer.Option(0, "--limit", help="最多跑几个任务点，0=不限"),
    parallel: int = typer.Option(8, "--parallel", "-p", help="同时跑几个任务点"),
    jump: float = typer.Option(60.0, "--jump", help="单拍往前推多少秒"),
    interval: float = typer.Option(1.5, "--interval", help="两次心跳间隔（秒），每拍最多计 60s，间隔越小越快"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只打印心跳计划"),
    name: str = typer.Option("default", "--name"),
) -> None:
    """刷视频任务点。"""
    session = _load(name)
    target = _pick(course_api.list_courses(session), course)
    console.print(f"[bold]{target.name}[/] ({target.key})")
    store = Store()
    runner = Runner(
        session,
        target,
        store,
        console,
        speed=speed,
        dry_run=dry_run,
        limit=limit,
        parallel=parallel,
        jump=jump,
        interval=interval,
    )
    stats = runner.video(chapter)
    console.print(f"[bold]{stats.line()}[/]")
    for note in stats.notes:
        console.print(f"  [yellow]{note}[/]")
    store.close()


@app.command()
def doc(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    chapter: str = typer.Option(None, "--chapter", help="只跑某一章"),
    limit: int = typer.Option(0, "--limit", help="最多跑几个任务点，0=不限"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只列出会标记哪些，不发请求"),
    name: str = typer.Option("default", "--name"),
) -> None:
    """把文档 / PPT 任务点标记为已读。"""
    session = _load(name)
    target = _pick(course_api.list_courses(session), course)
    console.print(f"[bold]{target.name}[/] ({target.key})")
    store = Store()
    runner = Runner(session, target, store, console, dry_run=dry_run, limit=limit)
    stats = runner.docs(chapter)
    console.print(f"[bold]{stats.line()}[/]")
    for note in stats.notes:
        console.print(f"  [yellow]{note}[/]")
    store.close()


@app.command()
def quiz(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    chapter: str = typer.Option(None, "--chapter"),
    llm: bool = typer.Option(True, "--llm/--no-llm", help="题库未命中时调用模型"),
    verify: bool = typer.Option(True, "--verify/--no-verify", help="二次作答一致性校验"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只答题不交卷"),
    limit: int = typer.Option(0, "--limit"),
    name: str = typer.Option("default", "--name"),
) -> None:
    """做章节测验。"""
    session = _load(name)
    target = _pick(course_api.list_courses(session), course)
    store = Store()
    resolver = _resolver(store, llm)
    if resolver is None:
        raise typer.Exit(2)
    runner = Runner(session, target, store, console, dry_run=dry_run, limit=limit)
    stats = runner.quizzes(chapter, resolver=resolver, verify=verify)
    console.print(f"[bold]{stats.line()}[/]")
    store.close()


@app.command()
def run(
    course: str = typer.Argument(..., help="课程序号或名称片段"),
    chapter: str = typer.Option(None, "--chapter"),
    speed: float = typer.Option(8.0, "--speed"),
    parallel: int = typer.Option(8, "--parallel", "-p"),
    jump: float = typer.Option(60.0, "--jump"),
    interval: float = typer.Option(1.5, "--interval"),
    llm: bool = typer.Option(True, "--llm/--no-llm"),
    verify: bool = typer.Option(True, "--verify/--no-verify"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    name: str = typer.Option("default", "--name"),
) -> None:
    """一条命令跑完：视频 -> 测验。"""
    session = _load(name)
    target = _pick(course_api.list_courses(session), course)
    console.print(f"[bold]{target.name}[/] ({target.key})")
    store = Store()
    resolver = _resolver(store, llm)
    runner = Runner(
        session,
        target,
        store,
        console,
        speed=speed,
        dry_run=dry_run,
        parallel=parallel,
        jump=jump,
        interval=interval,
    )

    video_stats = runner.video(chapter)
    console.print(f"任务点: {video_stats.line()}")
    if resolver is not None:
        quiz_stats = runner.quizzes(chapter, resolver=resolver, verify=verify)
        console.print(f"测验: {quiz_stats.line()}")
    store.close()


@app.command()
def status() -> None:
    """本地进度与题库统计。"""
    store = Store()
    console.print(store.stats())
    store.close()


@app.command()
def gui(
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址（默认只本机可访问）"),
    port: int = typer.Option(8899, "--port", help="监听端口"),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="启动后自动打开浏览器"),
) -> None:
    """打开本地图形界面：浏览器里的课程列表 / 进度 / 一键刷课控制台。"""
    import webbrowser

    from .web import serve

    try:
        httpd = serve(host=host, port=port)
    except OSError as exc:
        console.print(f"[red]端口 {port} 起不来：{exc}[/]")
        raise typer.Exit(2) from exc

    url = f"http://{host}:{port}/"
    console.print(f"控制台已启动：[bold]{url}[/]  （Ctrl+C 结束）")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        console.print("\n[dim]已退出[/]")
    finally:
        httpd.shutdown()
        httpd.server_close()


@bank_app.command("import")
def bank_import(
    path: Path = typer.Argument(..., help="JSON 数组，元素含 qhash/stem/qtype/answer"),
    source: str = typer.Option("manual", "--source", help="来源标记，便于区分人工/模型/官方"),
) -> None:
    """批量导入题库（qhash 来自 `tools/dump_quizzes.py` 的导出）。"""
    items = json.loads(path.read_text("utf-8"))
    if not isinstance(items, list):
        raise typer.BadParameter("文件内容必须是 JSON 数组")
    store = Store()
    count = 0
    for it in items:
        if not it.get("qhash") or not it.get("answer"):
            continue
        store.bank_put(it["qhash"], it.get("stem", ""), it.get("qtype", ""), str(it["answer"]), source)
        count += 1
    console.print(f"已导入 [bold]{count}[/] 条，现有 {store.stats()['bank']} 条")
    store.close()


@bank_app.command("list")
def bank_list(limit: int = typer.Option(20, "--limit"), pattern: str = typer.Option("", "--grep")) -> None:
    """查看题库条目。"""
    store = Store()
    sql = "SELECT qhash, qtype, answer, source, substr(stem,1,48) FROM bank"
    args: list = []
    if pattern:
        sql += " WHERE stem LIKE ?"
        args.append(f"%{pattern}%")
    sql += " ORDER BY updated_at DESC LIMIT ?"
    args.append(limit)
    table = Table(title="题库")
    for col in ("qhash", "题型", "答案", "来源", "题干"):
        table.add_column(col)
    for row in store.conn.execute(sql, args):
        table.add_row(row[0][:8], row[1], row[2], row[3], row[4])
    console.print(table)
    store.close()


if __name__ == "__main__":
    app()
