"""A transcript's turn groups and notes, each under a heading of its kind, before pandoc.

The rules are docs/reference/data-layout.md's, "The work log"; org's syntax is read by
``org``, turns by ``turns``.
"""

from __future__ import annotations

import copy
import itertools

from kb_mcp.sources.worklog.fetch.domain import org
from kb_mcp.sources.worklog.fetch.domain.worklog import Turn, turns

# A turn group's most characters of org text, line feeds counted, but a unit's longer alone:
# a window of 1,200 less the heading, each line's "> " and Markdown's escapes.
GROUP = 900
TRANSCRIPT = "Transcript"
NOTES = "Notes"
# A heading added, of notes at the level under none of the user's, and the deepest (H:6).
LEVEL, DEEPEST = 2, 6
ADDED = org.Heading(level=LEVEL, keyword=None, priority=None, comment=False, text=NOTES, tags=())


def headed(text: str) -> str:
    """Return a transcript's org text with a heading before each turn group and run of notes.

    A run, a quote block or, in a transcript without one, the lines of text between two
    headings, is cut into groups of whole units of ``turns``: a group ends before the
    unit that would take it past ``GROUP``. A block cut is closed and opened again by its
    own lines around each heading. With quote blocks, a line of text outside them takes
    ``Notes`` when the last heading before it is a group's or there is none. A heading
    goes one level below the user's before it, at most ``DEEPEST``, else at ``LEVEL``.
    Every line given stays, in order.
    """
    lines = text.split("\n")
    blocks = org.quote_blocks(lines)
    # Each run: the indices of its speech, where its first group's heading goes, and the
    # lines that close and open its block around any other group's heading.
    runs = [
        (range(start + 1, end), start, [lines[end]], [lines[start]])
        for start, end in blocks
        if end > start + 1
    ]
    if not blocks:
        headings = [index for index, line in enumerate(lines) if org.HEADING.fullmatch(line)]
        texts = [
            [
                index
                for index in range(after + 1, before)
                if not org.NOT_TEXT.fullmatch(lines[index])
            ]
            for after, before in itertools.pairwise([-1, *headings, len(lines)])
        ]
        runs = [(each, each[0], [], []) for each in texts if each]
    # Each group by where its heading goes: the lines before and after its heading, its units.
    groups: dict[int, tuple[list[str], list[str], list[Turn]]] = {}
    for speech, first, closing, opening in runs:
        size, at, key = 0, 0, first
        groups[key] = ([], [], [])
        for unit in turns(lines[index] for index in speech):
            length = sum(len(line) + 1 for line in unit.lines)
            if groups[key][2] and size + length > GROUP:
                size, key = 0, speech[at]
                groups[key] = (closing, opening, [])
            groups[key][2].append(unit)
            size, at = size + length, at + len(unit.lines)
    found: list[str] = []
    level, due = LEVEL, True  # the level of the next heading added; whether notes take one
    end = -1  # the closing line of the last block reached
    ends = dict(blocks)
    for index, line in enumerate(lines):
        end = ends.get(index, end)
        if index in groups:
            closing, opening, group = groups[index]
            time = next((f" {unit.time}" for unit in group if unit.time), "")
            names = ", ".join(dict.fromkeys(unit.speaker for unit in group if unit.speaker))
            title = f"{TRANSCRIPT}{time}: {names}" if names else TRANSCRIPT
            found += [*closing, copy.replace(ADDED, level=level, text=title).line, *opening]
            due = True
        elif index > end and (user := org.HEADING.fullmatch(line)):
            level, due = min(len(user[1]) + 1, DEEPEST), False
        elif blocks and index > end and due and not org.NOT_TEXT.fullmatch(line):
            found.append(copy.replace(ADDED, level=level).line)
            due = False
        found.append(line)
    return "\n".join(found)
