"""How a text is cut into passages: which cut is best is measured, and may change here alone."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from datetime import datetime

# About 300 tokens. The next passage says the last paragraphs again that fit in a fifth of them, and
# none that is longer: a paragraph is never said by half.
SIZE = 1_200
SAID_AGAIN = 240
# Of a title or a heading, no more goes with each passage that stands below it.
LONGEST_HEADING = 200

HEADING = re.compile(r"(#{1,6})\s+(\S.*)")
FENCE = re.compile(r"\s*(```+|~~~+)")
# Where a paragraph too long for one passage may end, the best first: after a line, such as a row of
# a table, whose cells may hold sentences; after a sentence, with what closes it; between two words.
ENDS = (re.compile(r"\n"), re.compile(r"""[.!?][)\]"'*_]*\s+"""), re.compile(r"\s"))


def with_titles(title: str, heading: str, words: str) -> str:
    """Give what a model reads of a passage: its words, under where they stand."""
    return "\n".join(filter(None, (title, heading, words)))


# How this file cuts, as kept with each passage: texts that were cut otherwise are cut again. Raise
# the number at the end whenever a change that nothing else here tells of makes other passages.
CUT_BY = (
    f"paragraphs under their headings of {LONGEST_HEADING} characters at most, in passages of"
    f" {SIZE}, up to {SAID_AGAIN} of them said again, each read as"
    f" {with_titles('title', 'heading', 'words')!r} (cut 2)"
)


@dataclass(frozen=True, slots=True)
class Part:
    """A part of a text, with the tags that a question may be narrowed by."""

    words: str
    tags: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Cut:
    """A passage as it is cut: its words, where they begin, their heading and their parts."""

    words: str
    start: int
    heading: str
    parts: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _Block:
    """A paragraph, a table, a list or a block of code, which is cut only when it is too long."""

    start: int
    end: int
    heading: str
    part: int


def cut(parts: Sequence[Part], between: str) -> list[Cut]:
    """Cut a text, whose parts stand with this between them, into passages in their order.

    Every text has one at least, though it may hold no words.
    """
    text = between.join(part.words for part in parts)
    blocks = []
    start = 0
    for number, part in enumerate(parts):
        blocks.extend(_blocks(part.words, start, number))
        start += len(part.words) + len(between)
    if not blocks:
        # Such as an issue that is all in its title, by which it is to be found.
        return [Cut("", 0, "", tuple(range(len(parts))))]
    cuts = []
    first = 0
    while first < len(blocks):
        last = first
        while last + 1 < len(blocks) and blocks[last + 1].end - blocks[first].start <= SIZE:
            last += 1
        taken = blocks[first : last + 1]
        cuts.append(
            Cut(
                words=text[taken[0].start : taken[-1].end],
                start=taken[0].start,
                heading=taken[0].heading,
                parts=tuple(dict.fromkeys(block.part for block in taken)),
            )
        )
        if last + 1 == len(blocks):
            break
        again = last + 1
        while again - 1 > first and taken[-1].end - blocks[again - 1].start <= SAID_AGAIN:
            again -= 1
        first = again
    return cuts


def _blocks(words: str, offset: int, part: int) -> Iterator[_Block]:
    for start, end, heading in _headed(words):
        rest = start
        while end - rest > SIZE:
            # In its second half alone, else a passage would be too short to say much.
            half, full = rest + SIZE // 2, rest + SIZE
            places = ([one.end() for one in best.finditer(words, half, full)] for best in ENDS)
            at = next((some[-1] for some in places if some), full)
            yield _Block(offset + rest, offset + at, heading, part)
            rest = at
        yield _Block(offset + rest, offset + end, heading, part)


def _headed(words: str) -> Iterator[tuple[int, int, str]]:
    """Give each paragraph with the headings right above it, which tell nothing alone.

    With it goes the path of its heading. A heading that has nothing below it stands for itself.
    """
    path: list[tuple[int, str]] = []
    waiting = None
    said = ""
    for start, end in _paragraphs(words):
        first, _, rest = words[start:end].partition("\n")
        heading = HEADING.match(first)
        if heading is not None:
            level = len(heading[1])
            if waiting is not None and level <= path[-1][0]:
                yield *waiting, said
                waiting = None
            title = heading[2].rstrip()[:LONGEST_HEADING]
            path = [*(above for above in path if above[0] < level), (level, title)]
            said = " > ".join(title for _, title in path)
        begins = start if waiting is None else waiting[0]
        if heading is not None and not rest:
            waiting = begins, end
        else:
            yield begins, end, said
            waiting = None
    if waiting is not None:
        yield *waiting, said


def _paragraphs(words: str) -> Iterator[tuple[int, int]]:
    """Give where each run of lines without a blank one begins and ends; a fence is one run."""
    start = None
    end = 0
    at = 0
    fence = None
    for line in words.splitlines(keepends=True):
        mark = FENCE.match(line)
        if fence is None and mark is not None:
            fence = mark[1]
        elif fence is not None and mark is not None and line.strip() == fence:
            fence = None
        if line.strip() or fence is not None:
            start = at if start is None else start
            end = at + len(line.rstrip())
        elif start is not None:
            yield start, end
            start = None
        at += len(line)
    if start is not None:
        yield start, end
