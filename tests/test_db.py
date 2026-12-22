import sqlite3

from conftest import NOW

from tg_job_monitor.db import JobStore

# The schema of the first version, copied verbatim (without comments).
OLD_SCHEMA = """
CREATE TABLE jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel     TEXT NOT NULL,
    message_id  INTEGER NOT NULL,
    posted_at   TEXT NOT NULL,
    text        TEXT NOT NULL,
    url         TEXT,
    score       INTEGER,
    score_note  TEXT,
    status      TEXT DEFAULT 'new',
    created_at  TEXT DEFAULT (datetime('now')),
    UNIQUE(channel, message_id)
);
CREATE TABLE state (
    channel      TEXT PRIMARY KEY,
    last_msg_id  INTEGER NOT NULL
);
"""


def test_old_database_is_migrated_without_losing_data(tmp_path):
    path = tmp_path / "jobs.db"
    old = sqlite3.connect(path)
    old.executescript(OLD_SCHEMA)
    old.executemany(
        "INSERT INTO jobs (channel, message_id, posted_at, text, url, status) VALUES (?,?,?,?,?,?)",
        [
            ("jobs", i, NOW.isoformat(), f"post {i}", f"https://t.me/jobs/{i}", status)
            for i, status in enumerate(["new"] * 39 + ["applied"], start=1)
        ],
    )
    old.execute("INSERT INTO state VALUES ('jobs', 40)")
    old.commit()
    before = old.execute("SELECT * FROM jobs ORDER BY id").fetchall()
    old.close()

    JobStore(path).close()
    store = JobStore(path)  # opening again must not fail on existing columns

    rows = store.conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
    assert [row[:10] for row in rows] == before
    assert all(row[10:] == (None, None, None) for row in rows)
    assert store.last_message_id("jobs") == 40

    # The old rows can go through the new steps.
    assert len(store.unscored(limit=100)) == 40
    store.save_score(1, 9, "note", "model")
    assert [job.id for job in store.to_notify(8)] == [1]
    store.close()


def test_duplicate_post_is_ignored(store):
    assert store.add_job("jobs", 1, NOW, "text", "url")
    assert not store.add_job("jobs", 1, NOW, "text", "url")
    assert store.add_job("other", 1, NOW, "text", "url")
    assert store.counts().collected == 2


def test_state_is_stored_per_channel(store):
    assert store.last_message_id("jobs") == 0
    store.save_last_message_id("jobs", 5)
    store.save_last_message_id("jobs", 9)
    assert store.last_message_id("jobs") == 9
    assert store.last_message_id("other") == 0


def test_unscored_returns_newest_first_up_to_the_limit(store, add_job):
    first, second, third = add_job(1), add_job(2), add_job(3)
    store.save_score(second, 5, "note", "model")
    assert [job.id for job in store.unscored(limit=10)] == [third, first]
    assert [job.id for job in store.unscored(limit=1)] == [third]


def test_to_notify_skips_low_scores_and_handled_jobs(store, add_job):
    good, _low, applied = add_job(1, score=8), add_job(2, score=7), add_job(3, score=10)
    store.conn.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (applied,))
    assert [job.id for job in store.to_notify(8)] == [good]


def test_headline_is_the_first_line_without_markdown(store, add_job):
    add_job(1, text="\n**Python developer**\nSecond line")
    add_job(2, text="x" * 200)
    long, short = store.unscored(limit=2)
    assert short.headline == "Python developer"
    assert len(long.headline) == 100
