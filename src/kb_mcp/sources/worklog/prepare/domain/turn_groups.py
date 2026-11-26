"""A transcript's turn groups and notes, each under a heading of its kind, before pandoc.

The rules are docs/reference/data-layout.md's, "The work log"; org's syntax is read by
``org``, a transcript's speech by ``org.speech`` and its turns by ``turns``.
"""

from __future__ import annotations

import copy

from kb_mcp.sources.worklog.fetch.domain import org
from kb_mcp.sources.worklog.fetch.domain.worklog import Turn, turns

# A turn group's most characters of org text, line feeds counted, but a turn's longer alone:
# a window of 1,200 less the heading, each line's "> " and Markdown's escapes.
GROUP = 900
TRANSCRIPT = "Transcript"
NOTES = "Notes"
# A heading added, of notes at the level under none of the user's.
LEVEL = 2
ADDED = org.Heading(level=LEVEL, keyword=None, priority=None, comment=False, text=NOTES, tags=())


def headed(text: str) -> str:
    """Return a transcript's org text with a heading before each turn group and its notes.

    Each stretch of speech is cut into groups of whole turns: a group ends before the turn
    that would take it past ``GROUP``, but where no heading may go, inside a block or a
    drawer, or after a line of ``org.AFFILIATED``. A quote block cut is closed and opened
    again by its own lines around each heading. With quote blocks, a line of text outside
    them takes ``Notes`` when the last heading before it is a group's or there is none. A
    heading goes one level below the user's before it, else at ``LEVEL``. Every line given
    stays, in order.
    """
    lines = text.split("\n")
    quotes, stretches = org.speech(lines)
    ends = dict(quotes)
    inside = {
        index
        for start, end, _ in org.blocks(lines)
        if ends.get(start) != end
        for index in range(start + 1, end + 1)
    } | {index + 1 for index, line in enumerate(lines) if org.AFFILIATED.match(line)}
    # Each group by where its heading goes: the lines before and after its heading, its turns.
    groups: dict[int, tuple[list[str], list[str], list[Turn]]] = {}
    for speech in stretches:
        first, closing, opening = (
            (speech[0] - 1, [lines[speech[-1] + 1]], [lines[speech[0] - 1]])
            if quotes
            else (speech[0], [], [])
        )
        size, at, key = 0, 0, None
        for turn in turns(lines[index] for index in speech):
            length = sum(len(line) + 1 for line in turn.lines)
            place = speech[at] if at else first
            if place not in inside and (key is None or size + length > GROUP):
                wrap = (closing, opening) if key is not None else ([], [])
                size, key, groups[place] = 0, place, (*wrap, [])
            if key is not None:
                size += length
                groups[key][2].append(turn)
            at += len(turn.lines)
    found: list[str] = []
    level, due = LEVEL, True  # the level of the next heading added; whether notes take one
    end = -1  # the closing line of the last block reached
    for index, line in enumerate(lines):
        end = ends.get(index, end)
        if index in groups:
            closing, opening, group = groups[index]
            time = next((f" {turn.time}" for turn in group if turn.time), "")
            names = ", ".join(dict.fromkeys(turn.speaker for turn in group if turn.speaker))
            title = f"{TRANSCRIPT}{time}: {names}" if names else TRANSCRIPT
            found += [*closing, copy.replace(ADDED, level=level, text=title).line, *opening]
            due = True
        elif index > end and (user := org.HEADING.fullmatch(line)):
            level, due = len(user[1]) + 1, False
        elif quotes and index > end and due and index not in inside:
            if not org.NOT_TEXT.fullmatch(line):
                found.append(copy.replace(ADDED, level=level).line)
                due = False
        found.append(line)
    return "\n".join(found)
