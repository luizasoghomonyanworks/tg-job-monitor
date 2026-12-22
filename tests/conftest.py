from datetime import UTC, datetime, timedelta

import pytest

from tg_job_monitor.config import Config, load_config
from tg_job_monitor.db import JobStore

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
LONG = "Hiring a Python developer to build a Telegram bot for a small shop. Remote, contract. "


@pytest.fixture
def store():
    store = JobStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def config(tmp_path) -> Config:
    path = tmp_path / "config.yaml"
    path.write_text(
        "channels: [jobs]\n"
        "backfill_days: 7\n"
        "keywords: {include: [python], exclude: [team lead]}\n"
        "claude: {profile: Python developer, min_score: 6}\n"
    )
    return load_config(path, env={})


@pytest.fixture
def add_job(store):
    """Adds a post and returns its database id; higher message_id means a newer post."""

    def add(message_id: int, text: str = LONG, score: int | None = None, note: str = "ok") -> int:
        posted_at = NOW + timedelta(minutes=message_id)
        url = f"https://t.me/jobs/{message_id}"
        assert store.add_job("jobs", message_id, posted_at, text, url)
        job_id = store.conn.execute("SELECT max(id) FROM jobs").fetchone()[0]
        if score is not None:
            store.save_score(job_id, score, note, "test-model")
        return job_id

    return add
