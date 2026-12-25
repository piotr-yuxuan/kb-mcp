"""Moments: written as text that sorts in their order, and told as somebody reads them."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from kb_mcp.shared.refused import RefusedError

# How `told` writes a moment, for whoever looks for one in a text.
TOLD = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}"
SPAN = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")


def written(moment: datetime | None) -> str | None:
    """Give a moment as text, in UTC and to the second, such as 2026-12-24T18:30:00Z."""
    if moment is None:
        return None
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def told(moment: datetime) -> str:
    """Give a moment as a person reads it, to the minute, such as 2026-12-24 18:30."""
    return f"{moment:%Y-%m-%d %H:%M}"


def read(text: str | None) -> datetime | None:
    """Give the moment that a text of ISO 8601 says; one without a zone is in UTC."""
    if text is None:
        return None
    moment = datetime.fromisoformat(text)
    try:
        return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    except OverflowError:
        message = "in UTC, the moment is before the first year or after the last"
        raise ValueError(message) from None


def span(said: str) -> tuple[datetime, datetime]:
    """Give when a day, a month or a year begins and ends, said as 2026-10-19, 2026-10 or 2026."""
    found = SPAN.fullmatch(said.strip())
    groups = found.groups() if found else ("0", None, None)
    try:
        year, month, day = (int(one) if one else None for one in groups)
        begins = datetime(year, month or 1, day or 1, tzinfo=UTC)
        if day:
            return begins, begins + timedelta(days=1)
        months = year * 12 + (month or 12)
        return begins, datetime(months // 12, months % 12 + 1, 1, tzinfo=UTC)
    except ValueError, OverflowError:
        message = f"{said} is no day, month nor year: write it as 2026-10-19, 2026-10 or 2026."
        raise RefusedError(message) from None
