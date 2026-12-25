"""A whole name says who gave it, as in wiki:600 or atlassian:acc-1: two may give one name."""

from __future__ import annotations


def whole_name(giver: str, name: str) -> str:
    """Give a name with whoever gave it, so that it is known among those of others."""
    return f"{giver}:{name}"


def parted(said: str) -> tuple[str, str]:
    """Give who gave a whole name, and the name that it is there."""
    giver, _, name = said.partition(":")
    return giver, name
