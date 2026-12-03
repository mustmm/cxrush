"""本地 Web 控制台：把 CLI 的能力搬到浏览器里。

设计取舍：
- 只用标准库 http.server，不引入 fastapi/flask —— 这个项目的依赖已经够多了，
  而且图形界面只是本地单人用，一个 ThreadingHTTPServer + 轮询接口足够。
- 日志用「游标轮询」而不是 SSE：断线重连、多标签页都不会丢消息，实现也短。
- 全局同一时刻只允许一个作业。服务端对同一账号的并发上报很敏感（实测并发越高
  越容易被静默丢弃），从入口就堵住比事后调参可靠。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import __version__, config
from .answer import LLMAnswerer, Resolver
from .api import course as course_api
from .models import Course, TaskKind
from .session import CxSession
from .store import Store

WEBUI_DIR = Path(__file__).with_name("webui")

_MARKUP_RE = re.compile(r"\[/?[a-zA-Z][^\]]*\]")


def strip_markup(text: str) -> str:
    """把 rich 的 [cyan]…[/] 标记剥掉，浏览器里不需要这些。"""
    return _MARKUP_RE.sub("", str(text)).replace("[/]", "")


# --- 作业管理 ---------------------------------------------------------------


@dataclass
class Job:
    id: str
    mode: str
    course: str
    status: str = "running"  # running | done | failed | cancelled
    started: float = field(default_factory=time.time)
    finished: float | None = None
    lines: list[str] = field(default_factory=list)
    error: str = ""
    summary: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def log(self, message: str) -> None:
        text = strip_markup(message).rstrip()
        if not text:
            return
        with self._lock:
            self.lines.append(text)

    def snapshot(self, after: int = 0) -> dict[str, Any]:
        with self._lock:
            lines = self.lines[after:]
            total = len(self.lines)
        return {
            "id": self.id,
            "mode": self.mode,
            "course": self.course,
            "status": self.status,
            "started": self.started,
            "finished": self.finished,
            "error": self.error,
            "summary": self.summary,
            "next": total,
            "lines": lines,
        }


class ConsoleShim:
    """冒充 rich.Console：Runner 只用到 .print()。"""

    def __init__(self, job: Job) -> None:
        self.job = job

    def print(self, *args: Any, **_: Any) -> None:  # noqa: A003 - 对齐 rich 接口
        if args:
            self.job.log(" ".join(str(a) for a in args))


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._active: str = ""
        self._counter = 0

    def active(self) -> Job | None:
        with self._lock:
            job = self._jobs.get(self._active)
            return job if job and job.status == "running" else None

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = list(self._jobs.values())
        jobs.sort(key=lambda j: j.started, reverse=True)
        return [j.snapshot(after=len(j.lines)) for j in jobs][:20]

    def start(self, mode: str, course: str, target) -> Job:
        with self._lock:
            current = self._jobs.get(self._active)
            if current and current.status == "running":
                raise RuntimeError("已有作业在跑，等它结束或先取消")
            self._counter += 1
            job = Job(id=f"{int(time.time())}-{self._counter}", mode=mode, course=course)
            self._jobs[job.id] = job
            self._active = job.id

        thread = threading.Thread(target=self._run, args=(job, target), daemon=True)
        thread.start()
        return job

    def _run(self, job: Job, target) -> None:
        try:
            stats = target(ConsoleShim(job))
            job.summary = stats.line() if hasattr(stats, "line") else ""
            job.status = "done"
        except Exception as exc:  # 作业线程不能把整个服务带崩
            job.error = f"{type(exc).__name__}: {exc}"
            job.log(traceback.format_exc())
            job.status = "failed"
        finally:
            job.finished = time.time()


JOBS = JobManager()

# --- 数据读取（带短缓存，避免每次刷新都把整门课抓一遍） --------------------


class Cache:
    def __init__(self, ttl: float = 90.0) -> None:
        self.ttl = ttl
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            item = self._data.get(key)
        if not item:
            return None
        stamp, value = item
        return value if time.time() - stamp < self.ttl else None

    def put(self, key: str, value: Any) -> Any:
        with self._lock:
            self._data[key] = (time.time(), value)
        return value

    def drop(self, prefix: str = "") -> None:
        with self._lock:
            for key in [k for k in self._data if k.startswith(prefix)]:
                self._data.pop(key, None)


CACHE = Cache()


def load_courses(session_name: str) -> list[Course]:
    cached = CACHE.get(f"courses:{session_name}")
    if cached is not None:
        return cached
    s = CxSession.load(session_name)
    return CACHE.put(f"courses:{session_name}", course_api.list_courses(s))


def course_view(session_name: str, key: str, force: bool = False) -> dict[str, Any]:
    cache_key = f"tasks:{session_name}:{key}"
    if not force:
        cached = CACHE.get(cache_key)
        if cached is not None:
            return cached

    s = CxSession.load(session_name)
    course = next((c for c in load_courses(session_name) if c.key == key), None)
    if course is None:
        raise KeyError(f"没有这门课程: {key}")
    tasks = course_api.collect_taskpoints(s, course)
    videos = [t for t in tasks if t.playable]
    docs = [t for t in tasks if t.readable]
    works = [t for t in tasks if t.kind is TaskKind.WORK]
    # cards 里看不出作业交没交（isPassed 恒为空），只能靠自己交卷时记下的本地进度补上
    store = Store()
    local = store.get_progress(course.key)
    store.close()

    def work_done(task) -> bool:
        row = local.get(f"work:{task.work_id}") or local.get(task.work_id)
        return bool(task.finished or (row and row.get("status") == "done"))

    payload = {
        "course": {
            "key": course.key,
            "name": course.name,
            "course_id": course.course_id,
            "class_id": course.class_id,
            "cpi": course.cpi,
        },
        "summary": {
            "video_done": sum(1 for t in videos if t.finished),
            "video_total": len(videos),
            "video_seconds": sum(t.duration for t in videos if not t.finished),
            "doc_done": sum(1 for t in docs if t.finished),
            "doc_total": len(docs),
            "work_done": sum(1 for t in works if work_done(t)),
            "work_total": len(works),
        },
        "videos": [
            {
                "object_id": t.object_id,
                "name": t.name,
                "chapter_id": t.chapter_id,
                "duration": round(t.duration, 1),
                "play_time": round(t.play_time, 1),
                "finished": t.finished,
                "kind": t.kind.value,
            }
            for t in videos
        ],
        "docs": [
            {
                "object_id": t.job_id or t.object_id,
                "name": t.name,
                "chapter_id": t.chapter_id,
                "finished": t.finished,
                "kind": t.kind.value,
            }
            for t in docs
        ],
        "works": [
            {
                "work_id": t.work_id,
                "name": t.name,
                "chapter_id": t.chapter_id,
                "finished": work_done(t),
            }
            for t in works
        ],
    }
    return CACHE.put(cache_key, payload)


def make_target(session_name: str, body: dict[str, Any]):
    """把请求参数翻译成一个 (console) -> RunStats 的可执行体。"""
    from .engine.runner import Runner

    key = str(body.get("course") or "")
    mode = str(body.get("mode") or "video")
    dry_run = bool(body.get("dry_run"))
    parallel = int(body.get("parallel") or 8)
    jump = float(body.get("jump") or 60.0)
    interval = float(body.get("interval") or 30.0)
    limit = int(body.get("limit") or 0)
    verify = bool(body.get("verify", True))

    s = CxSession.load(session_name)
    course = next((c for c in load_courses(session_name) if c.key == key), None)
    if course is None:
        raise KeyError(f"没有这门课程: {key}")
    store = Store()

    def target(console):
        runner = Runner(
            s, course, store, console,
            dry_run=dry_run, limit=limit,
            parallel=parallel, jump=jump, interval=interval,
        )
        if mode == "quiz":
            try:
                resolver = Resolver(store, llm=LLMAnswerer())
            except RuntimeError as exc:
                console.print(f"[yellow]{exc}[/]")
                resolver = Resolver(store, llm=None)
            return runner.quizzes(resolver=resolver, verify=verify)
        return runner.video()

    return target


def status_view(session_name: str) -> dict[str, Any]:
    cfg = config.summary(session_name)
    info: dict[str, Any] = {
        "version": __version__,
        "session": session_name,
        "cookie_path": cfg["cookie_path"],
        "cookie_ready": cfg["cookie_ready"],
        "uid": cfg["uid"],
        "fid": "",
        "llm": {
            "model": cfg["llm_model"],
            "base": cfg["llm_base"],
            "key": cfg["llm_key"],
            "configured": cfg["llm_ready"],
        },
        "home": cfg["home"],
        "env_path": cfg["env_path"],
    }
    if cfg["cookie_ready"]:
        try:
            info["fid"] = CxSession.load(session_name).fid
        except Exception:  # 文件在但读不出来
            pass
    store = Store()
    info["store"] = str(store.path)
    info["bank"] = store.stats()
    store.close()
    return info


_LOGIN_LOCK = threading.Lock()
_LOGIN_STATE: dict[str, Any] = {"running": False, "message": "", "ok": None}


def _set_login(**kw: Any) -> None:
    with _LOGIN_LOCK:
        _LOGIN_STATE.update(kw)


def login_view() -> dict[str, Any]:
    with _LOGIN_LOCK:
        return dict(_LOGIN_STATE)


def start_login(body: dict[str, Any]) -> dict[str, Any]:
    """登录：password 走账号密码直连，browser 拉起浏览器后后台等登录。"""
    from . import login as login_api

    session_name = str(body.get("session") or "default")
    mode = str(body.get("mode") or "password").lower()
    if login_view().get("running"):
        raise RuntimeError("上一次登录还没结束，等一下")

    if mode == "browser":
        def _work() -> None:
            _set_login(running=True, message="正在等你在浏览器窗口里登录…", ok=None)
            try:
                res = login_api.browser_login(
                    name=session_name,
                    log=lambda m: _set_login(running=True, message=m),
                )
                _set_login(running=False, message=res.message, ok=res.ok)
                if res.ok:
                    CACHE.drop()
            except Exception as exc:  # noqa: BLE001 报给界面看
                _set_login(running=False, message=f"浏览器登录失败：{exc}", ok=False)

        threading.Thread(target=_work, daemon=True).start()
        return {"ok": True, "message": "已打开浏览器窗口，请在里面完成登录（扫码或账号密码都行）"}

    account = str(body.get("account") or "").strip()
    password = str(body.get("password") or "")
    _set_login(running=True, message="正在登录…", ok=None)
    try:
        res = login_api.password_login(account, password, name=session_name)
    finally:
        _set_login(running=False)
    _set_login(message=res.message, ok=res.ok)
    if res.ok:
        CACHE.drop()
    return res.as_dict()


def apply_setup(body: dict[str, Any]) -> dict[str, Any]:
    """保存登录态与模型配置。空字段一律「保持原样」。"""
    session_name = str(body.get("session") or "default")
    saved: dict[str, Any] = {"session": session_name, "cookie": "", "env": ""}

    cookie = str(body.get("cookie") or "").strip()
    if cookie:
        saved["cookie"] = str(config.save_cookies(cookie, session_name))

    api_key = str(body.get("api_key") or "").strip()
    base = str(body.get("base") or "").strip()
    model = str(body.get("model") or "").strip()
    if api_key or base or model:
        path = config.save_env(
            {"CXRUSH_LLM_KEY": api_key, "CXRUSH_LLM_BASE": base, "CXRUSH_LLM_MODEL": model}
        )
        saved["env"] = str(path)
        # 让当前进程立刻生效，不必重启 GUI
        if api_key:
            os.environ["CXRUSH_LLM_KEY"] = api_key
        if base:
            os.environ["CXRUSH_LLM_BASE"] = base
        if model:
            os.environ["CXRUSH_LLM_MODEL"] = model

    CACHE.drop()
    return saved


# --- HTTP 层 ---------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = f"cxrush/{__version__}"

    def log_message(self, fmt: str, *args: Any) -> None:  # 静音 access log
        return

    # -- helpers --
    def _json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        suffix = path.suffix.lower()
        types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", types.get(suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _query(self, raw: str) -> dict[str, str]:
        parsed = parse_qs(raw)
        return {k: v[0] for k, v in parsed.items() if v}

    # -- routes --
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = self._query(parsed.query)
        path = parsed.path
        try:
            if path in ("/", "/index.html"):
                return self._file(WEBUI_DIR / "index.html")
            if path.startswith("/static/"):
                return self._file(WEBUI_DIR / path[len("/static/"):])
            if path == "/api/status":
                return self._json(status_view(query.get("session", "default")))
            if path == "/api/setup":
                data = config.summary(query.get("session", "default"))
                data["login"] = login_view()
                return self._json(data)
            if path == "/api/courses":
                courses = load_courses(query.get("session", "default"))
                return self._json(
                    [
                        {"index": i, "key": c.key, "name": c.name,
                         "course_id": c.course_id, "class_id": c.class_id}
                        for i, c in enumerate(courses)
                    ]
                )
            if path.startswith("/api/course/"):
                key = path[len("/api/course/"):]
                force = query.get("force") == "1"
                return self._json(
                    course_view(query.get("session", "default"), key, force=force)
                )
            if path == "/api/jobs":
                return self._json(JOBS.list())
            if path.startswith("/api/job/"):
                rest = path[len("/api/job/"):]
                job_id, _, action = rest.partition("/")
                job = JOBS.get(job_id)
                if job is None:
                    return self._json({"error": "no such job"}, 404)
                if action == "events":
                    after = int(query.get("after") or 0)
                    return self._json(job.snapshot(after=after))
                return self._json(job.snapshot())
            return self._json({"error": f"unknown path {path}"}, 404)
        except KeyError as exc:
            return self._json({"error": str(exc)}, 404)
        except FileNotFoundError as exc:
            return self._json({"error": str(exc)}, 400)
        except Exception as exc:
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = self._query(parsed.query)
        body = self._body()
        try:
            if path == "/api/run":
                mode = str(body.get("mode") or "video")
                session_name = str(body.get("session") or "default")
                target = make_target(session_name, body)
                job = JOBS.start(mode, str(body.get("course") or ""), target)
                CACHE.drop(f"tasks:{session_name}:")
                return self._json({"job": job.snapshot()})
            if path.startswith("/api/job/") and path.endswith("/cancel"):
                job_id = path[len("/api/job/"):-len("/cancel")]
                job = JOBS.get(job_id)
                if job is None:
                    return self._json({"error": "no such job"}, 404)
                if job.status == "running":
                    job.status = "cancelled"
                    job.finished = time.time()
                    job.log("[yellow]已请求取消（当前拍会先跑完）[/]")
                return self._json(job.snapshot())
            if path == "/api/refresh":
                CACHE.drop()
                return self._json({"ok": True})
            if path == "/api/setup":
                return self._json(apply_setup(body))
            if path == "/api/login":
                return self._json(start_login(body))
            return self._json({"error": f"unknown path {path}"}, 404)
        except KeyError as exc:
            return self._json({"error": str(exc)}, 404)
        except RuntimeError as exc:
            return self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
        except ValueError as exc:
            return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except FileNotFoundError as exc:
            return self._json({"error": str(exc)}, 400)
        except Exception as exc:
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)


def serve(host: str = "127.0.0.1", port: int = 8899) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd
