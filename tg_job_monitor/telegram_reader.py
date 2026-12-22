"""Reading channels. The collector only knows ChannelReader; Telethon stays in this file."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from telethon import TelegramClient
from telethon.errors import ApiIdInvalidError, FloodWaitError, RPCError

from .config import ConfigError


@dataclass(frozen=True)
class Post:
    message_id: int
    date: datetime
    text: str
    url: str


class ChannelUnavailable(Exception):
    """The channel is private, renamed or does not exist."""


class FloodWait(Exception):
    """Telegram asked for a pause that is too long to wait inside a run."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"Telegram asks to wait {seconds} seconds")
        self.seconds = seconds


class ChannelReader(Protocol):
    def iter_posts(self, channel: str, min_id: int, limit: int) -> AsyncIterator[Post]:
        """Yield posts with id > min_id, newest first.

        Raises ChannelUnavailable or FloodWait.
        """
        ...


class TelethonReader:
    """Reads channels as the logged-in user. Use as `async with TelethonReader(...)`."""

    def __init__(self, session_path: Path, api_id: int, api_hash: str) -> None:
        # Telethon itself sleeps through flood waits of up to 60 seconds (its default)
        # and raises FloodWaitError only for longer ones.
        self._client = TelegramClient(str(session_path), api_id, api_hash)

    async def __aenter__(self) -> TelethonReader:
        try:
            await self._client.start()  # asks for phone and code on the very first run
        except ApiIdInvalidError:
            raise ConfigError("Telegram rejected TELEGRAM_API_ID / TELEGRAM_API_HASH") from None
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._client.disconnect()

    async def iter_posts(self, channel: str, min_id: int, limit: int) -> AsyncIterator[Post]:
        try:
            entity = await self._client.get_entity(channel)
            async for message in self._client.iter_messages(entity, min_id=min_id, limit=limit):
                url = f"https://t.me/{channel}/{message.id}"
                yield Post(message.id, message.date, message.text or "", url)
        except FloodWaitError as error:
            raise FloodWait(error.seconds) from error
        except (RPCError, ValueError) as error:  # ValueError: Telethon found no such username
            raise ChannelUnavailable(str(error)) from error

    async def list_channels(self) -> list[tuple[str, str]]:
        """(username or private id, title) for every channel the account is subscribed to."""
        rows = []
        async for dialog in self._client.iter_dialogs():
            if dialog.is_channel:
                username = getattr(dialog.entity, "username", None)
                rows.append((username or f"(private, id={dialog.id})", dialog.title or ""))
        return sorted(rows, key=lambda row: row[0].lower())
