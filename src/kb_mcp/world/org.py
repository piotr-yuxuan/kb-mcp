"""Text in org mode: its headings as a tree, and its words as Markdown, none of them lost."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import takewhile
from typing import TYPE_CHECKING

from kb_mcp.world import marks

if TYPE_CHECKING:
    from collections.abc import Iterator

HEADING = re.compile(r"(\*+) +(.*)")
TAGS = re.compile(r"(?:^|\s+):([\w@#%:]+):\s*$")
COOKIE = re.compile(r"\s*\[(?:\d*/\d*|\d*%)\]")
LEAD = re.compile(r"(?:\[#\w\]|COMMENT)(?:\s+|$)")
PROPERTY = re.compile(r"\s*:([\w-]+):\s*(.*?)\s*$")
# The words of org itself that stand before a date, below a heading.
DATES = ("SCHEDULED", "DEADLINE", "CLOSED")
PLANNED = re.compile(rf"\s*(?:{'|'.join(DATES)}):")
WORDS_OF_STATE = re.compile(r"#\+(?:SEQ_|TYP_)?TODO:(.*)", re.IGNORECASE)
KEYWORD = re.compile(r"#\+(\w+):\s*(.*)")
CODE = re.compile(r"\s*#\+begin_(?:src|example)\b\s*([\w+#-]*)", re.IGNORECASE)
CODE_END = re.compile(r"\s*#\+end_(?:src|example)\b", re.IGNORECASE)


@dataclass(slots=True)
class Heading:
    """A heading: what it says, what its drawer says of it, its own lines, and what is below it.

    `title` is what stays when the heading is closed, ticked or tagged; `written` is all of it.
    """

    level: int
    state: str
    title: str
    written: str
    tags: tuple[str, ...]
    properties: dict[str, str] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    below: list[Heading] = field(default_factory=list)

    def whole(self) -> Iterator[Heading]:
        """Give this heading and all below it, in their order."""
        yield self
        for one in self.below:
            yield from one.whole()


@dataclass(slots=True)
class Text:
    """A file of org: its keywords, the lines before any heading, and the headings at its top.

    `states` are the words, such as TODO, that say where a heading stands.
    """

    states: frozenset[str]
    keywords: dict[str, str]
    lines: list[str]
    top: list[Heading]


def parse(said: str, states: frozenset[str] = frozenset()) -> Text:
    """Read a file; `states` are those of the file that its headings came from, if any."""
    lines = [line.removesuffix("\r") for line in said.split("\n")]
    declared = {
        re.sub(r"\(.*?\)", "", word)
        for line in lines
        if (found := WORDS_OF_STATE.match(line))
        for word in found[1].replace("|", " ").split()
    }
    states = frozenset(declared) or states or frozenset({"TODO", "DONE"})
    text = Text(states, {}, [], [])
    above: list[Heading] = []
    for line in lines:
        if found := HEADING.fullmatch(line):
            heading = _heading(len(found[1]), found[2], states)
            while above and above[-1].level >= heading.level:
                above.pop()
            (above[-1].below if above else text.top).append(heading)
            above.append(heading)
        else:
            (above[-1].lines if above else text.lines).append(line)
    for line in text.lines:
        if found := KEYWORD.fullmatch(line):
            text.keywords.setdefault(found[1].upper(), found[2].strip())
    for heading in (one for top in text.top for one in top.whole()):
        _take_drawer(heading)
    return text


def is_heading(line: str) -> bool:
    """Say whether a line is a heading."""
    return HEADING.fullmatch(line) is not None


def markdown(heading: Heading, level: int = 1) -> str:
    """Write a heading, and all below it, with its words as they stand."""
    said = [marks.heading(level, heading.written), words(heading.lines)]
    said += [markdown(one, level + 1) for one in heading.below]
    return "\n\n".join(filter(None, said))


def words(lines: list[str]) -> str:
    """Write lines that hold no heading; only what Markdown would misread is written otherwise."""
    written = []
    rest = iter(lines)
    for line in rest:
        if found := CODE.match(line):
            # A block that nothing ends goes on to the last line.
            code = takewhile(lambda one: not CODE_END.match(one), rest)
            written.append(marks.fenced("\n".join(code), found[1]))
        else:
            written.append(f"\\{line}" if line.startswith("# ") else line)
    return "\n".join(written).strip("\n")


def _heading(level: int, said: str, states: frozenset[str]) -> Heading:
    written = " ".join(said.split())
    tags = TAGS.search(written)
    title = written[: tags.start()] if tags else written
    first, _, rest = title.partition(" ")
    state = first if first in states else ""
    title = rest.lstrip() if state else title
    while lead := LEAD.match(title):
        title = title[lead.end() :]
    return Heading(
        level=level,
        state=state,
        title=" ".join(COOKIE.sub("", title).split()),
        written=written,
        tags=tuple(tags[1].split(":")) if tags else (),
    )


def _take_drawer(heading: Heading) -> None:
    """Take the drawer of properties off a heading's lines: it is about the text, and not of it."""
    lines = heading.lines
    first = 1 if lines and PLANNED.match(lines[0]) else 0
    if len(lines) <= first or lines[first].strip().upper() != ":PROPERTIES:":
        return
    for at in range(first + 1, len(lines)):
        if lines[at].strip().upper() == ":END:":
            heading.lines = lines[:first] + lines[at + 1 :]
            return
        if found := PROPERTY.fullmatch(lines[at]):
            heading.properties[found[1].upper()] = found[2]
    heading.properties.clear()
