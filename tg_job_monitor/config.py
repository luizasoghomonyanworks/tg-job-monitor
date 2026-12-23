"""Loads config.yaml (settings) and environment / .env (secrets) into one object."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_JUNK = ["курс", "вебинар", "розыгрыш", "скидка на обучение"]


class ConfigError(Exception):
    """A problem the user has to fix; the message is shown without a traceback."""


@dataclass(frozen=True)
class Config:
    session_path: Path
    channels: list[str]
    backfill_days: int
    include: list[str]
    exclude: list[str]
    junk: list[str]

    claude_enabled: bool
    model: str
    profile: str
    min_score: int
    notify_min_score: int
    max_per_run: int
    max_chars: int
    note_language: str

    notify_enabled: bool
    db_path: Path
    report_path: Path

    # Secrets are excluded from repr() so that they cannot end up in a log by accident.
    api_id: str = field(default="", repr=False)
    api_hash: str = field(default="", repr=False)
    anthropic_api_key: str = field(default="", repr=False)
    bot_token: str = field(default="", repr=False)
    notify_chat_id: str = field(default="", repr=False)

    def telegram_credentials(self) -> tuple[int, str]:
        if not self.api_id or not self.api_hash:
            raise ConfigError(
                "TELEGRAM_API_ID and TELEGRAM_API_HASH are not set. "
                "Get them at https://my.telegram.org and put them in .env"
            )
        try:
            return int(self.api_id), self.api_hash
        except ValueError:
            raise ConfigError("TELEGRAM_API_ID must be a number") from None


def load_config(path: Path, env: Mapping[str, str] | None = None) -> Config:
    """Read settings from `path`; relative paths inside it are resolved next to it."""
    raw = _read_yaml(path)
    base = path.resolve().parent
    if env is None:
        env = _read_env(base)

    telegram = _section(raw, "telegram")
    keywords = _section(raw, "keywords")
    claude = _section(raw, "claude")
    notify = _section(raw, "notify")
    output = _section(raw, "output")

    from_yaml: list[str] = []

    def secret(env_name: str, section: dict[str, Any], key: str) -> str:
        if value := env.get(env_name):
            return value
        if value := section.get(key):
            from_yaml.append(env_name)
            return str(value)
        return ""

    config = Config(
        session_path=base / str(telegram.get("session_name") or "job_monitor"),
        channels=_strings(raw, "channels"),
        backfill_days=_integer(raw, "backfill_days", 3),
        include=_strings(keywords, "include"),
        exclude=_strings(keywords, "exclude"),
        junk=_strings(keywords, "junk", DEFAULT_JUNK),
        claude_enabled=bool(claude.get("enabled", True)),
        model=str(claude.get("model") or DEFAULT_MODEL),
        profile=str(claude.get("profile") or "").strip(),
        min_score=_integer(claude, "min_score", 0),
        notify_min_score=_integer(claude, "notify_min_score", 8),
        max_per_run=_integer(claude, "max_per_run", 50),
        max_chars=_integer(claude, "max_chars", 4000),
        note_language=str(claude.get("note_language") or "English"),
        notify_enabled=bool(notify.get("enabled", True)),
        db_path=base / str(output.get("db_path") or "jobs.db"),
        report_path=base / str(output.get("report_path") or "report.md"),
        api_id=secret("TELEGRAM_API_ID", telegram, "api_id"),
        api_hash=secret("TELEGRAM_API_HASH", telegram, "api_hash"),
        anthropic_api_key=secret("ANTHROPIC_API_KEY", claude, "api_key"),
        bot_token=env.get("TELEGRAM_BOT_TOKEN") or "",
        notify_chat_id=env.get("TELEGRAM_NOTIFY_CHAT_ID") or "",
    )
    if from_yaml:
        log.warning(
            "Secrets found in %s; move them to .env as: %s", path.name, ", ".join(from_yaml)
        )
    return config


def load_bot_token(config_path: Path) -> str:
    """The bot token alone: `chat-id` needs nothing else, so it works before config.yaml exists."""
    return _read_env(config_path.resolve().parent).get("TELEGRAM_BOT_TOKEN") or ""


def _read_env(base: Path) -> Mapping[str, str | None]:
    # Real environment variables win over .env; empty ones do not hide .env values.
    return {**dotenv_values(base / ".env"), **{k: v for k, v in os.environ.items() if v}}


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} not found. Copy config.example.yaml to config.yaml") from None
    except yaml.YAMLError as error:
        # Only the position: the full YAML error quotes the line, which may hold a secret.
        mark = getattr(error, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise ConfigError(f"{path.name} is not valid YAML{where}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path.name} must contain key: value settings")
    return raw


def _section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key) or {}
    if not isinstance(value, dict):
        raise ConfigError(f"'{key}' must be a section with nested keys")
    return value


def _strings(section: dict[str, Any], key: str, default: list[str] | None = None) -> list[str]:
    value = section.get(key)
    if value is None:
        return list(default or [])
    if not isinstance(value, list):
        raise ConfigError(f"'{key}' must be a list")
    return [str(item) for item in value]


def _integer(section: dict[str, Any], key: str, default: int) -> int:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigError(f"'{key}' must be a non-negative whole number")
    return value
