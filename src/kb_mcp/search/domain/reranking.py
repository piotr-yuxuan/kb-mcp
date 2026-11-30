"""The pure rules of reranking: the text a document is scored by, an order in a cursor, a gate.

A cursor carries a reranked page's order, one character a document, so that its next
pages are not scored again.
"""

from __future__ import annotations

import string
from typing import TYPE_CHECKING

from kb_mcp.kernel.names import LONGEST_TEXT

if TYPE_CHECKING:
    from collections.abc import Mapping

# The text that a document is scored by: its title and the heading of its section, each
# cut to these, a line each, then this much of the section about its best place.
TITLE_CHARS = 150
HEADING_CHARS = 150
BODY_CHARS = LONGEST_TEXT - TITLE_CHARS - HEADING_CHARS - 2
# Base64url's alphabet: one character for each place, as many as MOST_TEXTS.
PLACES = string.ascii_uppercase + string.ascii_lowercase + string.digits + "-_"
# A gated reranking reranks searches sharing at most GATE_SHARED documents in their first
# GATE_TOP: chosen on a real run's 100 questions, provisional until a larger golden set.
GATE_SHARED = 1
GATE_TOP = 10


def written(order: tuple[int, ...]) -> str:
    """Write an order as a cursor ends with it: a dot, then each place; nothing for none."""
    return "." + "".join(PLACES[place] for place in order) if order else ""


def split_order(cursor: str | None) -> tuple[str | None, tuple[int, ...] | None]:
    """Part a cursor into what every cursor holds, offset and build, and the order it carries.

    No cursor gives None, for a first page, which reranks; a cursor without an order, an
    empty one, as its first page was not reranked. Raises ValueError for an order that is
    not one: a character not a place, or a place repeated or past the others.
    """
    if cursor is None:
        return None, None
    base, _, places = cursor.partition(".")
    order = tuple(PLACES.find(each) for each in places)
    if sorted(order) != list(range(len(order))):
        message = "an order of places that is not one"
        raise ValueError(message)
    return base, order


def disagree(pinned: int, by_words: Mapping[str, int], by_meaning: Mapping[str, int]) -> bool:
    """Say whether two searches share at most GATE_SHARED documents in their first GATE_TOP.

    Places count from 1 after the ``pinned`` documents, which both searches place first
    and so share. A search alone, the other placing none, has nothing to agree with.
    """
    if not by_words or not by_meaning:
        return True
    named = min(pinned, GATE_TOP)
    words = {path for path, place in by_words.items() if place <= GATE_TOP - named}
    meant = {path for path, place in by_meaning.items() if place <= GATE_TOP - named}
    return named + len(words & meant) <= GATE_SHARED
