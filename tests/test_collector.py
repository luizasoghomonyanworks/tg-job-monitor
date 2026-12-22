import asyncio
import dataclasses
from datetime import timedelta

import pytest
from conftest import LONG, NOW

from tg_job_monitor.collector import channel_name, collect
from tg_job_monitor.telegram_reader import ChannelUnavailable, FloodWait, Post


class FakeReader:
    """Channel name -> list of (message_id, age, text); an exception in the list is raised."""

    def __init__(self, channels):
        self.channels = channels
        self.calls = []

    async def iter_posts(self, channel, min_id, limit):
        self.calls.append((channel, min_id))
        for item in self.channels[channel]:
            if isinstance(item, Exception):
                raise item
            message_id, age, text = item
            if message_id > min_id:
                yield Post(message_id, NOW - age, text, f"https://t.me/{channel}/{message_id}")


HOUR = timedelta(hours=1)


def run(reader, store, config):
    return asyncio.run(collect(reader, store, config, now=NOW))


def test_second_run_reads_only_new_posts(store, config):
    reader = FakeReader({"jobs": [(2, HOUR, LONG), (1, HOUR, LONG)]})
    assert run(reader, store, config).added == 2
    reader.channels["jobs"].insert(0, (3, HOUR, LONG))
    assert run(reader, store, config).added == 1
    assert reader.calls == [("jobs", 0), ("jobs", 2)]
    assert store.last_message_id("jobs") == 3


def test_first_run_stops_at_the_backfill_border(store, config):
    inside, outside = timedelta(days=6, hours=23), timedelta(days=7, hours=1)
    reader = FakeReader({"jobs": [(2, inside, LONG), (1, outside, LONG)]})
    assert run(reader, store, config).added == 1


def test_later_runs_ignore_the_backfill_border(store, config):
    store.save_last_message_id("jobs", 1)
    reader = FakeReader({"jobs": [(2, timedelta(days=30), LONG)]})
    assert run(reader, store, config).added == 1


def test_filters_are_applied_and_state_still_moves(store, config):
    reader = FakeReader(
        {
            "jobs": [
                (5, HOUR, "Python, short"),
                (4, HOUR, "вебинар: " + LONG),
                (3, HOUR, "Team Lead: " + LONG),
                (2, HOUR, "Java only. " * 10),
                (1, HOUR, ""),
            ]
        }
    )
    assert run(reader, store, config).added == 0
    assert store.last_message_id("jobs") == 5


def test_flood_wait_skips_the_channel_and_loses_nothing(store, config):
    config = dataclasses.replace(config, channels=["jobs", "@other"])
    reader = FakeReader(
        {"jobs": [(3, HOUR, LONG), FloodWait(90), (2, HOUR, LONG)], "other": [(7, HOUR, LONG)]}
    )
    result = run(reader, store, config)
    assert result.added == 2  # post 3 was saved before the interruption
    assert result.skipped_channels == ["jobs"]
    assert store.last_message_id("jobs") == 0

    reader.channels["jobs"].pop(1)
    assert run(reader, store, config).added == 1  # post 2; post 3 is not duplicated


def test_unavailable_channel_does_not_stop_the_others(store, config):
    config = dataclasses.replace(config, channels=["gone", "jobs"])
    reader = FakeReader({"gone": [ChannelUnavailable("private")], "jobs": [(1, HOUR, LONG)]})
    result = run(reader, store, config)
    assert (result.added, result.skipped_channels) == (1, ["gone"])


@pytest.mark.parametrize("raw", ["jobs", "@jobs", "https://t.me/jobs", "t.me/jobs/"])
def test_channel_name(raw):
    assert channel_name(raw) == "jobs"
