"""Step 1: copy new matching posts from the channels into the database."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from .config import Config
from .db import JobStore
from .filters import is_junk, keyword_match
from .telegram_reader import ChannelReader, ChannelUnavailable, FloodWait

log = logging.getLogger(__name__)

MAX_POSTS_PER_CHANNEL = 500


@dataclass
class CollectResult:
    added: int = 0
    skipped_channels: list[str] = field(default_factory=list)


def channel_name(raw: str) -> str:
    """Accept 'name', '@name' and 'https://t.me/name'."""
    return raw.strip().rstrip("/").rsplit("/", 1)[-1].lstrip("@")


async def collect(
    reader: ChannelReader, store: JobStore, config: Config, now: datetime | None = None
) -> CollectResult:
    backfill_from = (now or datetime.now(UTC)) - timedelta(days=config.backfill_days)
    result = CollectResult()
    before = store.counts().collected
    for raw_name in config.channels:
        name = channel_name(raw_name)
        try:
            added = await _collect_channel(reader, store, config, name, backfill_from)
        except FloodWait as error:
            log.warning("[%s] skipped: %s; the next run will retry it", name, error)
            result.skipped_channels.append(name)
        except ChannelUnavailable as error:
            log.warning("[%s] skipped: channel is unavailable (%s)", name, error)
            result.skipped_channels.append(name)
        else:
            log.info("[%s] new posts: %d", name, added)
    # Counted in the database, so posts saved before an interruption are included.
    result.added = store.counts().collected - before
    return result


async def _collect_channel(
    reader: ChannelReader, store: JobStore, config: Config, name: str, backfill_from: datetime
) -> int:
    min_id = store.last_message_id(name)
    newest_id, seen, added = min_id, 0, 0

    async for post in reader.iter_posts(name, min_id, MAX_POSTS_PER_CHANNEL):
        seen += 1
        newest_id = max(newest_id, post.message_id)
        if min_id == 0 and post.date < backfill_from:
            break
        if is_junk(post.text, config.junk):
            continue
        if not keyword_match(post.text, config.include, config.exclude):
            continue
        added += store.add_job(name, post.message_id, post.date, post.text, post.url)

    if seen == MAX_POSTS_PER_CHANNEL:
        log.warning("[%s] hit the limit of %d posts, older ones were not read", name, seen)

    # Saved only after a complete pass. Posts arrive newest first, so saving after an
    # interrupted pass would skip the older posts forever; re-reading is harmless because
    # add_job ignores duplicates.
    if newest_id > min_id:
        store.save_last_message_id(name, newest_id)
    return added
