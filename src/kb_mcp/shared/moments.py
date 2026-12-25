"""Moments, written as text that sorts in their order."""

from __future__ import annotations

from datetime import UTC, datetime


def written(moment: datetime | None) -> str | None:
    """Give a moment as text, in UTC and to the second, such as 2026-12-24T18:30:00Z."""
    if moment is None:
        return None
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def read(text: str | None) -> datetime | None:
    """Give the moment that a text of ISO 8601 says; one without a zone is in UTC."""
    if text is None:
        return None
    moment = datetime.fromisoformat(text)
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
