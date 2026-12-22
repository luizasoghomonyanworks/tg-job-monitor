"""SQLite storage. Every pipeline step reads its input from here and writes its result back."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel     TEXT NOT NULL,
    message_id  INTEGER NOT NULL,
    posted_at   TEXT NOT NULL,
    text        TEXT NOT NULL,
    url         TEXT,
    score       INTEGER,             -- NULL = not scored yet
    score_note  TEXT,
    status      TEXT DEFAULT 'new',  -- new / applied / skipped, set by hand
    created_at  TEXT DEFAULT (datetime('now')),
    scored_at   TEXT,
    score_model TEXT,
    notified_at TEXT,                -- NULL = no notification sent
    UNIQUE(channel, message_id)
);
CREATE TABLE IF NOT EXISTS state (
    channel      TEXT PRIMARY KEY,
    last_msg_id  INTEGER NOT NULL
);
"""

# Columns that databases created by the first version of this tool do not have.
ADDED_COLUMNS = ("scored_at", "score_model", "notified_at")

JOB_COLUMNS = "id, channel, posted_at, text, url, score, score_note"


@dataclass(frozen=True)
class Job:
    id: int
    channel: str
    posted_at: str
    text: str
    url: str
    score: int | None
    score_note: str | None

    @property
    def headline(self) -> str:
        """First line of the post without Telegram bold/italic markers, up to 100 characters."""
        first_line = self.text.strip().split("\n", 1)[0]
        return first_line.replace("**", "").replace("__", "").strip()[:100]


@dataclass(frozen=True)
class Counts:
    collected: int
    scored: int
    notified: int


class JobStore:
    def __init__(self, path: Path | str) -> None:
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        existing = {row[1] for row in self.conn.execute("PRAGMA table_info(jobs)")}
        for column in ADDED_COLUMNS:
            if column not in existing:
                self.conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # --- collect ---

    def last_message_id(self, channel: str) -> int:
        row = self.conn.execute(
            "SELECT last_msg_id FROM state WHERE channel = ?", (channel,)
        ).fetchone()
        return row[0] if row else 0

    def save_last_message_id(self, channel: str, message_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO state (channel, last_msg_id) VALUES (?, ?) "
                "ON CONFLICT(channel) DO UPDATE SET last_msg_id = excluded.last_msg_id",
                (channel, message_id),
            )

    def add_job(
        self, channel: str, message_id: int, posted_at: datetime, text: str, url: str
    ) -> bool:
        """Insert a post; returns False if it is already stored."""
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO jobs (channel, message_id, posted_at, text, url) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(channel, message_id) DO NOTHING",
                (channel, message_id, posted_at.isoformat(), text, url),
            )
        return cursor.rowcount == 1

    # --- score ---

    def unscored(self, limit: int) -> list[Job]:
        return self._jobs("WHERE score IS NULL ORDER BY posted_at DESC LIMIT ?", limit)

    def save_score(self, job_id: int, score: int, note: str, model: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE jobs SET score = ?, score_note = ?, scored_at = ?, score_model = ? "
                "WHERE id = ?",
                (score, note, _now(), model, job_id),
            )

    # --- notify ---

    def to_notify(self, min_score: int) -> list[Job]:
        return self._jobs(
            "WHERE score >= ? AND notified_at IS NULL AND status = 'new' "
            "ORDER BY score DESC, posted_at DESC",
            min_score,
        )

    def mark_notified(self, job_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE jobs SET notified_at = ? WHERE id = ?", (_now(), job_id))

    # --- report ---

    def for_report(self, min_score: int, limit: int = 50) -> list[Job]:
        return self._jobs(
            "WHERE status = 'new' AND (score IS NULL OR score >= ?) "
            "ORDER BY COALESCE(score, -1) DESC, posted_at DESC LIMIT ?",
            min_score,
            limit,
        )

    def counts(self) -> Counts:
        # COUNT(column) ignores NULLs, which is exactly "how many rows passed this step".
        row = self.conn.execute(
            "SELECT COUNT(*), COUNT(score), COUNT(notified_at) FROM jobs"
        ).fetchone()
        return Counts(*row)

    def _jobs(self, where: str, *params: int) -> list[Job]:
        rows = self.conn.execute(f"SELECT {JOB_COLUMNS} FROM jobs {where}", params)
        return [Job(*row) for row in rows]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
