"""web 层测试：只测不依赖网络的纯逻辑（作业管理、日志游标、标记剥离）。"""

from __future__ import annotations

import time

import pytest

from cxrush.web import Job, JobManager, strip_markup


def test_strip_markup_removes_rich_tags() -> None:
    assert strip_markup("[bold cyan]完成[/] 3 / 5") == "完成 3 / 5"
    assert strip_markup("普通文本 100%") == "普通文本 100%"
    assert strip_markup("[warn]章节 x 解析失败[/]") == "章节 x 解析失败"


def test_job_snapshot_cursor() -> None:
    job = Job(id="1", mode="video", course="四史")
    job.log("[green]第一行[/]")
    job.log("第二行")
    job.log("   ")  # 空行被吞掉

    first = job.snapshot()
    assert first["lines"] == ["第一行", "第二行"]
    assert first["next"] == 2
    assert first["status"] == "running"

    job.log("第三行")
    tail = job.snapshot(after=first["next"])
    assert tail["lines"] == ["第三行"]
    assert tail["next"] == 3


def test_job_manager_runs_one_job_at_a_time() -> None:
    manager = JobManager()
    release = []

    def slow(console):
        console.print("开工")
        while not release:
            time.sleep(0.01)
        console.print("收工")
        return None

    job = manager.start("video", "四史", slow)
    assert manager.active() is not None

    with pytest.raises(RuntimeError):
        manager.start("video", "四史", slow)

    release.append(True)
    for _ in range(200):
        if manager.get(job.id).status != "running":
            break
        time.sleep(0.01)

    snap = manager.get(job.id).snapshot()
    assert snap["status"] == "done"
    assert snap["lines"] == ["开工", "收工"]
    assert manager.active() is None


def test_job_failure_is_recorded() -> None:
    manager = JobManager()

    def boom(_console):
        raise ValueError("坏掉了")

    job = manager.start("quiz", "大学语文", boom)
    for _ in range(200):
        if manager.get(job.id).status != "running":
            break
        time.sleep(0.01)

    snap = manager.get(job.id).snapshot()
    assert snap["status"] == "failed"
    assert "坏掉了" in snap["error"]
