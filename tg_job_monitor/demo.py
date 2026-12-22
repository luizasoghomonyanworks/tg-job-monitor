"""Runs the real pipeline on the fictional posts from examples/, without reading Telegram."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .telegram_reader import Post

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_POSTS = PROJECT_ROOT / "examples" / "sample_posts.jsonl"
# The demo uses the example settings, so it needs no config.yaml.
DEMO_CONFIG = PROJECT_ROOT / "config.example.yaml"
DEMO_CHANNEL = "demo_jobs"
DEMO_DIR = "demo_output"


class SampleReader:
    """A ChannelReader over a JSONL file. Dates are relative, so the posts never get too old."""

    def __init__(self, path: Path = SAMPLE_POSTS) -> None:
        self._rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    async def iter_posts(self, channel: str, min_id: int, limit: int) -> AsyncIterator[Post]:
        now = datetime.now(UTC)
        newest_first = sorted(self._rows, key=lambda row: row["message_id"], reverse=True)
        for row in newest_first[:limit]:
            if row["message_id"] > min_id:
                yield Post(
                    message_id=row["message_id"],
                    date=now - timedelta(hours=row["hours_ago"]),
                    text=row["text"],
                    url=f"https://example.com/{channel}/{row['message_id']}",
                )
