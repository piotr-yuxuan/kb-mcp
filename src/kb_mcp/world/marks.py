"""The marks of Markdown that every reader writes alike."""

from __future__ import annotations

import re

DEEPEST = 6


def heading(level: int, said: str) -> str:
    """Write a heading; Markdown knows six levels, and one that is deeper stands at the sixth."""
    return f"{'#' * min(level, DEEPEST)} {said}"


def fenced(said: str, language: str = "") -> str:
    """Write a block of code in a fence that nothing in it can close."""
    said = said.strip("\n")
    ticks = max((len(run) for run in re.findall(r"`+", said)), default=0)
    fence = "`" * max(3, ticks + 1)
    return f"{fence}{language}\n{said}\n{fence}"
