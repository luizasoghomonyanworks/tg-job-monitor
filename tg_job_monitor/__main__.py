"""Command line interface: python -m tg_job_monitor <command>."""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import logging
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

from .collector import CollectResult, collect
from .config import Config, ConfigError, load_bot_token, load_config
from .db import JobStore
from .demo import DEMO_CHANNEL, DEMO_CONFIG, DEMO_DIR, SampleReader
from .notifier import (
    BotApi,
    ConsoleNotifier,
    Notifier,
    NotifyError,
    TelegramNotifier,
    notify_pending,
)
from .report import write_report
from .scoring import ClaudeScorer, FakeScorer, Scorer, make_client, score_pending
from .telegram_reader import TelethonReader


def make_reader(config: Config) -> TelethonReader:
    api_id, api_hash = config.telegram_credentials()
    return TelethonReader(config.session_path, api_id, api_hash)


def make_scorer(config: Config) -> Scorer:
    if not config.anthropic_api_key:
        raise ConfigError("ANTHROPIC_API_KEY is not set, scoring needs it")
    if not config.profile:
        raise ConfigError("claude.profile is empty: describe what you are looking for")
    return ClaudeScorer(
        make_client(config.anthropic_api_key),
        config.model,
        config.profile,
        config.note_language,
        config.max_chars,
    )


def make_notifier(config: Config) -> Notifier | None:
    if not config.notify_enabled:
        print("Notify: skipped, notify.enabled is false")
        return None
    if not config.bot_token or not config.notify_chat_id:
        print("Notify: skipped, TELEGRAM_BOT_TOKEN or TELEGRAM_NOTIFY_CHAT_ID is not set")
        return None
    return TelegramNotifier(BotApi(config.bot_token), config.notify_chat_id)


# --- steps: each prints its result and returns False if it had to stop early ---


async def _collect_from_telegram(store: JobStore, config: Config) -> CollectResult:
    async with make_reader(config) as reader:
        return await collect(reader, store, config)


def collect_step(store: JobStore, config: Config) -> bool:
    if not config.channels:
        raise ConfigError("'channels' is empty: add at least one channel")
    result = asyncio.run(_collect_from_telegram(store, config))
    _print_collected(result)
    return True


def _print_collected(result: CollectResult) -> None:
    skipped = f", channels skipped: {len(result.skipped_channels)}"
    print(f"Collect: {result.added} new posts{skipped if result.skipped_channels else ''}")


def score_step(store: JobStore, scorer: Scorer, max_per_run: int) -> bool:
    result = score_pending(store, scorer, max_per_run)
    print(f"Score: {result.scored} scored, {result.errors} errors (model: {scorer.model})")
    return not result.aborted


def notify_step(store: JobStore, notifier: Notifier | None, min_score: int) -> bool:
    if notifier is None:
        return True
    result = notify_pending(store, notifier, min_score)
    verb = "printed, not sent" if isinstance(notifier, ConsoleNotifier) else "sent"
    print(f"\nNotify: {result.sent} {verb}, {result.errors} errors")
    return not result.aborted


def report_step(store: JobStore, config: Config) -> bool:
    print(f"Report: {write_report(store, config.report_path, config.min_score)}")
    return True


# --- commands ---


def run_all(store: JobStore, config: Config) -> bool:
    ok = collect_step(store, config)
    # Without scoring the tool is still useful as a keyword filter, so `run` goes on.
    if not config.claude_enabled:
        print("Score: skipped, claude.enabled is false")
    elif not config.anthropic_api_key:
        print("Score: skipped, ANTHROPIC_API_KEY is not set")
    else:
        ok &= score_step(store, make_scorer(config), config.max_per_run)
    ok &= notify_step(store, make_notifier(config), config.notify_min_score)
    ok &= report_step(store, config)
    return ok


def print_channels(config: Config, name_filter: str | None) -> None:
    async def fetch() -> list[tuple[str, str]]:
        async with make_reader(config) as reader:
            return await reader.list_channels()

    needle = (name_filter or "").lower()
    rows = [row for row in asyncio.run(fetch()) if needle in f"{row[1]} {row[0]}".lower()]
    for username, title in rows:
        print(f'  - "{username}"   # {title}')
    print(f"{len(rows)} channels. Copy the lines you need into config.yaml -> channels")


def print_chat_ids(bot_token: str) -> None:
    if not bot_token:
        raise ConfigError("TELEGRAM_BOT_TOKEN is not set. Create a bot with @BotFather")
    chats = BotApi(bot_token).recent_chats()
    if not chats:
        print("No recent messages. Send /start to your bot and run this command again")
    for chat_id, name in chats.items():
        print(f"{chat_id}  {name}")


def run_demo(out_dir: Path, fake_llm: bool, dry_run: bool) -> bool:
    config = load_config(DEMO_CONFIG)
    scorer = FakeScorer() if fake_llm else make_scorer(config)
    notifier = ConsoleNotifier() if dry_run else make_notifier(config)

    out_dir.mkdir(exist_ok=True)
    config = dataclasses.replace(
        config,
        channels=[DEMO_CHANNEL],
        db_path=out_dir / "demo.db",
        report_path=out_dir / "demo_report.md",
    )
    config.db_path.unlink(missing_ok=True)  # every demo run starts from an empty database
    store = JobStore(config.db_path)
    try:
        _print_collected(asyncio.run(collect(SampleReader(), store, config)))
        ok = score_step(store, scorer, config.max_per_run)
        ok &= notify_step(store, notifier, config.notify_min_score)
        ok &= report_step(store, config)
    finally:
        store.close()
    return ok


def run_command(args: argparse.Namespace) -> bool:
    if args.command == "demo":
        return run_demo(Path.cwd() / DEMO_DIR, args.fake_llm, args.dry_run)

    if args.command == "chat-id":  # needs only the bot token, not config.yaml
        print_chat_ids(load_bot_token(args.config))
        return True

    config = load_config(args.config)
    if args.command == "channels":
        print_channels(config, args.filter)
        return True

    store = JobStore(config.db_path)
    try:
        if args.command == "collect":
            return collect_step(store, config)
        if args.command == "score":
            return score_step(store, make_scorer(config), config.max_per_run)
        if args.command == "notify":
            return notify_step(store, make_notifier(config), config.notify_min_score)
        if args.command == "report":
            return report_step(store, config)
        return run_all(store, config)
    finally:
        store.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tg_job_monitor", description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"), help="settings file")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="collect, score, notify and report")
    commands.add_parser("collect", help="read new posts from the channels")
    commands.add_parser("score", help="score collected posts with Claude")
    commands.add_parser("notify", help="send the best matches to Telegram")
    commands.add_parser("report", help="write the Markdown report")
    channels = commands.add_parser("channels", help="list the channels of your account")
    channels.add_argument("--filter", metavar="TEXT", help="only names or titles with TEXT")
    commands.add_parser("chat-id", help="show chat ids of recent messages to your bot")
    demo = commands.add_parser("demo", help="run the pipeline on fictional sample posts")
    demo.add_argument("--fake-llm", action="store_true", help="offline scorer, no API key needed")
    demo.add_argument("--dry-run", action="store_true", help="print notifications, do not send")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    # At INFO level httpx logs request URLs, and a Bot API URL contains the bot token.
    for name in ("httpx", "httpx2", "httpcore", "telethon"):
        logging.getLogger(name).setLevel(logging.WARNING)

    args = build_parser().parse_args(argv)
    try:
        return 0 if run_command(args) else 1
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    except (NotifyError, sqlite3.Error, OSError) as error:  # OSError covers lost connections
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
