"""Step 3: send the best matches to Telegram through the Bot API."""

from __future__ import annotations

import html
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .db import Job, JobStore

log = logging.getLogger(__name__)

API_URL = "https://api.telegram.org"
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER = 60
MAX_CONSECUTIVE_ERRORS = 3


class NotifyError(Exception):
    """A Bot API call failed. The message never includes the URL: it contains the token."""


class BotApi:
    """The two Bot API methods this tool needs."""

    def __init__(
        self,
        token: str,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._base = f"{API_URL}/bot{token}"
        self._client = client or httpx.Client(timeout=20.0)
        self._sleep = sleep

    def send_message(self, chat_id: str, text: str) -> None:
        self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        )

    def recent_chats(self) -> dict[int, str]:
        """Chat id -> readable name, for chats that wrote to the bot recently."""
        chats = {}
        for update in self._call("getUpdates", {}):
            message = update.get("message") or update.get("channel_post")
            if message:
                chat = message["chat"]
                name = chat.get("title") or chat.get("username") or chat.get("first_name") or ""
                chats[chat["id"]] = f"{name} ({chat['type']})"
        return chats

    def _call(self, method: str, payload: dict[str, Any]) -> Any:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.post(f"{self._base}/{method}", json=payload)
                data = response.json()
            except httpx.HTTPError as error:
                raise NotifyError(f"{method}: {type(error).__name__}") from None
            except ValueError:
                raise NotifyError(f"{method}: HTTP {response.status_code}, not JSON") from None

            if data.get("ok"):
                return data["result"]
            retry_after = data.get("parameters", {}).get("retry_after")
            can_wait = retry_after is not None and retry_after <= MAX_RETRY_AFTER
            if response.status_code != 429 or not can_wait or attempt == MAX_ATTEMPTS:
                break
            log.info("Telegram rate limit, waiting %d s", retry_after)
            self._sleep(retry_after)
        raise NotifyError(f"{method}: HTTP {response.status_code}: {data.get('description')}")


class Notifier(Protocol):
    def send(self, text: str) -> None:
        """Raises NotifyError."""
        ...


class TelegramNotifier:
    def __init__(self, api: BotApi, chat_id: str) -> None:
        self._api = api
        self._chat_id = chat_id

    def send(self, text: str) -> None:
        self._api.send_message(self._chat_id, text)


class ConsoleNotifier:
    """Prints messages instead of sending them (demo --dry-run)."""

    def send(self, text: str) -> None:
        print(f"\n--- notification ---\n{text}")


def format_message(job: Job) -> str:
    # Post text and note come from outside, so they are escaped before going into HTML.
    return (
        f"<b>{job.score}/10</b> {html.escape(job.headline)}\n"
        f"{html.escape(job.score_note or '')}\n"
        f'{html.escape(job.channel)} · <a href="{html.escape(job.url)}">Open post</a>'
    )


@dataclass
class NotifyResult:
    sent: int = 0
    errors: int = 0
    aborted: bool = False


def notify_pending(store: JobStore, notifier: Notifier, min_score: int) -> NotifyResult:
    """Send every match that was not sent before. A failed one is retried on the next run."""
    result = NotifyResult()
    errors_in_a_row = 0
    for job in store.to_notify(min_score):
        try:
            notifier.send(format_message(job))
        except NotifyError as error:
            log.warning("Not sent %s: %s", job.url, error)
            result.errors += 1
            errors_in_a_row += 1
            if errors_in_a_row == MAX_CONSECUTIVE_ERRORS:
                log.error("Notifications stopped after %d errors in a row", errors_in_a_row)
                result.aborted = True
                break
            continue
        errors_in_a_row = 0
        store.mark_notified(job.id)
        result.sent += 1
    return result
