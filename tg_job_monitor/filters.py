"""Cheap text filters that run before any LLM call."""

from __future__ import annotations

from collections.abc import Iterable

MIN_LENGTH = 80


def keyword_match(text: str, include: Iterable[str], exclude: Iterable[str]) -> bool:
    """True if the text has at least one include word (when any are set) and no exclude word."""
    low = text.lower()
    include = [word.lower() for word in include]
    if include and not any(word in low for word in include):
        return False
    return not any(word.lower() in low for word in exclude)


def is_junk(text: str, junk: Iterable[str]) -> bool:
    """True for posts that are too short to be a vacancy or look like course ads."""
    low = text.lower()
    return len(text) < MIN_LENGTH or any(word.lower() in low for word in junk)
