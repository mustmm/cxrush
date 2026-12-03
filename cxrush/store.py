"""本地状态：断点续跑进度 + 题库缓存。"""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS progress (
    course_key TEXT NOT NULL,
    object_id  TEXT NOT NULL,
    chapter_id TEXT DEFAULT '',
    kind       TEXT DEFAULT '',
    clip       REAL DEFAULT 0,
    status     TEXT DEFAULT 'pending',
    updated_at REAL DEFAULT 0,
    PRIMARY KEY (course_key, object_id)
);
CREATE TABLE IF NOT EXISTS bank (
    qhash      TEXT PRIMARY KEY,
    stem       TEXT NOT NULL,
    qtype      TEXT DEFAULT '',
    answer     TEXT NOT NULL,
    source     TEXT DEFAULT '',
    hits       INTEGER DEFAULT 0,
    updated_at REAL DEFAULT 0
);
"""


def state_home() -> Path:
    """状态目录：优先 CXRUSH_HOME，其次 ~/.cxrush。

    某些沙箱/杀软会拦住用户主目录里的新建文件，把 CXRUSH_HOME 指到工作区即可绕开。
    """
    env = os.getenv("CXRUSH_HOME", "").strip()
    return Path(env) if env else (Path.home() / ".cxrush")


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (state_home() / "state.db")
        self.home = self.path.parent
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---- 进度 -----------------------------------------------------------
    def get_progress(self, course_key: str) -> dict[str, dict]:
        rows = self.conn.execute(
            "SELECT object_id, chapter_id, kind, clip, status FROM progress WHERE course_key=?",
            (course_key,),
        )
        return {
            r[0]: {"chapter_id": r[1], "kind": r[2], "clip": r[3], "status": r[4]} for r in rows
        }

    def set_progress(
        self,
        course_key: str,
        object_id: str,
        *,
        clip: float = 0.0,
        status: str = "pending",
        chapter_id: str = "",
        kind: str = "",
    ) -> None:
        self.conn.execute(
            "INSERT INTO progress(course_key, object_id, chapter_id, kind, clip, status, updated_at)"
            " VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(course_key, object_id) DO UPDATE SET"
            " chapter_id=excluded.chapter_id, kind=excluded.kind,"
            " clip=excluded.clip, status=excluded.status, updated_at=excluded.updated_at",
            (course_key, object_id, chapter_id, kind, clip, status, time.time()),
        )
        self.conn.commit()

    # ---- 题库 -----------------------------------------------------------
    def bank_lookup(self, qhash: str) -> str | None:
        row = self.conn.execute("SELECT answer FROM bank WHERE qhash=?", (qhash,)).fetchone()
        if row:
            self.conn.execute("UPDATE bank SET hits=hits+1 WHERE qhash=?", (qhash,))
            self.conn.commit()
            return row[0]
        return None

    def bank_put(self, qhash: str, stem: str, qtype: str, answer: str, source: str) -> None:
        self.conn.execute(
            "INSERT INTO bank(qhash, stem, qtype, answer, source, updated_at) VALUES(?,?,?,?,?,?)"
            " ON CONFLICT(qhash) DO UPDATE SET answer=excluded.answer,"
            " source=excluded.source, updated_at=excluded.updated_at",
            (qhash, stem, qtype, answer, source, time.time()),
        )
        self.conn.commit()

    def stats(self) -> dict[str, int]:
        prog = self.conn.execute("SELECT COUNT(*), SUM(status='done') FROM progress").fetchone()
        bank = self.conn.execute("SELECT COUNT(*) FROM bank").fetchone()
        return {"tasks": prog[0] or 0, "done": prog[1] or 0, "bank": bank[0] or 0}
