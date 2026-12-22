import json

import httpx
import pytest

from tg_job_monitor.notifier import (
    BotApi,
    NotifyError,
    TelegramNotifier,
    format_message,
    notify_pending,
)

TOKEN = "123:secret-token"
OK = httpx.Response(200, json={"ok": True, "result": {}})


def failure(status, description="simulated", retry_after=None):
    body = {"ok": False, "error_code": status, "description": description}
    if retry_after is not None:
        body["parameters"] = {"retry_after": retry_after}
    return httpx.Response(status, json=body)


class FakeTelegram:
    """Replies with the given responses in order; the last one repeats."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.sleeps = []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response

    def api(self):
        client = httpx.Client(transport=httpx.MockTransport(self))
        return BotApi(TOKEN, client=client, sleep=self.sleeps.append)

    def notifier(self):
        return TelegramNotifier(self.api(), "42")


def test_message_format_and_escaping(store, add_job):
    add_job(1, text="Python <b>& SQL\nmore", score=9, note="5 < 6")
    assert format_message(store.to_notify(8)[0]) == (
        "<b>9/10</b> Python &lt;b&gt;&amp; SQL\n"
        "5 &lt; 6\n"
        'jobs · <a href="https://t.me/jobs/1">Open post</a>'
    )


def test_request_payload():
    telegram = FakeTelegram(OK)
    telegram.notifier().send("hello")
    request = telegram.requests[0]
    assert request.url.path == f"/bot{TOKEN}/sendMessage"
    assert json.loads(request.content) == {
        "chat_id": "42",
        "text": "hello",
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }


def test_rate_limit_waits_as_long_as_telegram_asks():
    telegram = FakeTelegram(failure(429, retry_after=7), OK)
    telegram.notifier().send("hello")
    assert telegram.sleeps == [7]
    assert len(telegram.requests) == 2


@pytest.mark.parametrize(("retry_after", "requests"), [(1, 3), (3600, 1)])
def test_rate_limit_gives_up(retry_after, requests):
    telegram = FakeTelegram(failure(429, retry_after=retry_after))
    with pytest.raises(NotifyError, match="429"):
        telegram.notifier().send("hello")
    assert len(telegram.requests) == requests


@pytest.mark.parametrize(
    "response",
    [failure(403), httpx.ConnectError("no route"), httpx.Response(502, text="<html>")],
)
def test_errors_never_contain_the_token(response):
    with pytest.raises(NotifyError) as caught:
        FakeTelegram(response).notifier().send("hello")
    assert TOKEN not in str(caught.value)


def test_second_run_sends_nothing(store, add_job):
    add_job(1, score=9)
    add_job(2, score=7)
    telegram = FakeTelegram(OK)
    assert notify_pending(store, telegram.notifier(), min_score=8).sent == 1
    assert store.counts().notified == 1
    assert notify_pending(store, telegram.notifier(), min_score=8).sent == 0
    assert len(telegram.requests) == 1


def test_failed_message_is_sent_on_the_next_run(store, add_job):
    add_job(1, score=9)
    result = notify_pending(store, FakeTelegram(failure(400)).notifier(), min_score=8)
    assert (result.sent, result.errors) == (0, 1)
    assert notify_pending(store, FakeTelegram(OK).notifier(), min_score=8).sent == 1


def test_stops_after_three_errors_in_a_row(store, add_job):
    for message_id in range(1, 6):
        add_job(message_id, score=9)
    telegram = FakeTelegram(failure(403))
    assert notify_pending(store, telegram.notifier(), min_score=8).aborted
    assert len(telegram.requests) == 3


def test_recent_chats():
    updates = [
        {"update_id": 1, "message": {"chat": {"id": 5, "type": "private", "first_name": "Ann"}}},
        {"update_id": 2, "message": {"chat": {"id": 5, "type": "private", "first_name": "Ann"}}},
        {"update_id": 3, "channel_post": {"chat": {"id": -7, "type": "channel", "title": "Jobs"}}},
        {"update_id": 4, "poll": {}},
    ]
    telegram = FakeTelegram(httpx.Response(200, json={"ok": True, "result": updates}))
    assert telegram.api().recent_chats() == {5: "Ann (private)", -7: "Jobs (channel)"}
