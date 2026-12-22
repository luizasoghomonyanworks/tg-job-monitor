"""TelethonReader with its Telethon client replaced: checks mapping of posts and errors."""

import asyncio
from types import SimpleNamespace

import pytest
from conftest import NOW
from telethon.errors import ChannelPrivateError, FloodWaitError

from tg_job_monitor.telegram_reader import ChannelUnavailable, FloodWait, Post, TelethonReader


class FakeTelethon:
    def __init__(self, messages=(), error=None):
        self.messages = messages
        self.error = error

    async def get_entity(self, name):
        if self.error:
            raise self.error
        return name

    async def iter_messages(self, entity, min_id, limit):
        for message in self.messages:
            yield message


def read(client):
    reader = object.__new__(TelethonReader)  # skips creating a real client and session file
    reader._client = client

    async def fetch():
        return [post async for post in reader.iter_posts("jobs", 0, 10)]

    return asyncio.run(fetch())


def test_messages_become_posts():
    messages = [
        SimpleNamespace(id=2, date=NOW, text="hello"),
        SimpleNamespace(id=1, date=NOW, text=None),  # a photo without a caption
    ]
    assert read(FakeTelethon(messages)) == [
        Post(2, NOW, "hello", "https://t.me/jobs/2"),
        Post(1, NOW, "", "https://t.me/jobs/1"),
    ]


def test_flood_wait_keeps_the_number_of_seconds():
    with pytest.raises(FloodWait) as caught:
        read(FakeTelethon(error=FloodWaitError(request=None, capture=90)))
    assert caught.value.seconds == 90


@pytest.mark.parametrize("error", [ChannelPrivateError(request=None), ValueError("no such user")])
def test_unavailable_channel(error):
    with pytest.raises(ChannelUnavailable):
        read(FakeTelethon(error=error))
