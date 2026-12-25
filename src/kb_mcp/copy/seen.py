"""What somebody sees who reads a text at its source, and nothing else that it holds.

The copy keeps what this gives: whoever changes it raises `made_by` in every reader.
"""

from __future__ import annotations

import re
import unicodedata

# Two halves of one character, written out: some sites send an emoji so.
HALVES = re.compile(r"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})")
# What shows nothing, or changes the order of what is shown: an order to an agent hides there.
UNSEEN = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
# What looks like a space, or ends a line, though a pattern takes it for neither.
SPACES = dict.fromkeys((0x2028, 0x2029, 0x2800), " ")
# Signs that show nothing either, though Unicode counts them as letters or accents.
BLANK = (
    r"\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u3164\ufe00-\ufe0f\uffa0"
    r"\U000e0100-\U000e01ef"
)
BLANKS = re.compile(f"[{BLANK}]")
# Some change how the signs beside them look, as in an emoji or in Persian. One of these in its
# place is seen; a row of them could spell out what nobody sees.
SIGN = rf"[^\x00-\xa0\u2000-\u206f\ufeff{BLANK}]"
CHANGING = re.compile(rf"(?<={SIGN})(?:\ufe0f?[\u200c\u200d](?={SIGN})|[\ufe0e\ufe0f])")


def words(said: str) -> str:
    """Leave out the characters that nobody sees, and join the halves of an emoji."""
    said = HALVES.sub(
        lambda half: (bytes.fromhex(half[1]) + bytes.fromhex(half[2])).decode("utf-16-be"), said
    )
    said = said.translate(SPACES)
    seen = {at for found in CHANGING.finditer(said) for at in range(*found.span())}
    return "".join(
        one
        for at, one in enumerate(said)
        if one in "\n\t"
        or at in seen
        or not (unicodedata.category(one) in UNSEEN or BLANKS.match(one))
    )


def line(said: str) -> str:
    """Give a title or a name as one line, so that it cannot pass for the line after it."""
    return " ".join(words(said).split())
