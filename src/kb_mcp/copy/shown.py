"""What a source shows to somebody who reads there, and nothing else that it sends."""

from __future__ import annotations

import re
import unicodedata

# Two halves of one character, written out: some sites send an emoji so.
HALVES = re.compile(r"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})")
# What shows nothing, or changes the order of what is shown: an order to an agent hides there.
UNSEEN = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})


def words(said: str) -> str:
    """Leave out the characters that nobody sees, and join the halves of an emoji."""
    said = HALVES.sub(
        lambda half: (bytes.fromhex(half[1]) + bytes.fromhex(half[2])).decode("utf-16-be"), said
    )
    said = said.replace("\u2028", " ").replace("\u2029", " ")
    return "".join(one for one in said if one in "\n\t" or unicodedata.category(one) not in UNSEEN)


def line(said: str) -> str:
    """Give a title or a name as one line, so that it cannot pass for the line after it."""
    return " ".join(words(said).split())
