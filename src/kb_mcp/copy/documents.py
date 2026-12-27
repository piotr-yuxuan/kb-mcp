"""What a copy is made of: documents, the sources that hold them, and how old each part is."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from kb_mcp.copy.seen import line, words
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from datetime import datetime

# Between two parts of a text.
BETWEEN = "\n\n"
# A line between brackets, as those that say who speaks. Where one part stands alone, only one
# that ends in a moment can pass for these: any other is as likely to be a line of code.
# Spaces before it change nothing of what it looks like.
SPEAKER = re.compile(r"^([^\S\n]*)(?=\[.*\]\s*$)", re.MULTILINE)
SPEAKER_AT = re.compile(rf"^([^\S\n]*)(?=\[.*{moments.TOLD}\]\s*$)", re.MULTILINE)
SET_OFF = r"\1\\"


@dataclass(frozen=True, slots=True)
class Source:
    """A place outside the program that holds documents, under the name that I gave it."""

    name: str
    kind: str
    location: str


@dataclass(frozen=True, slots=True)
class Scope:
    """A part of one source that is read, and grows old, as one."""

    source: str
    key: str

    def __str__(self) -> str:
        """Give its name in commands and answers, such as wiki/ENG."""
        return f"{self.source}/{self.key}"


# What somebody can be to a text, whichever its source.
ROLES = ("author", "editor", "assignee", "commenter", "participant", "speaker")


@dataclass(frozen=True, slots=True)
class Mention:
    """Somebody as the source names them there, and which of these roles they have in the text.

    Some are a `program` that writes by itself, where the source says so.
    """

    name: str
    identity: str | None = None
    role: str = "author"
    program: bool = False

    @property
    def shown(self) -> str:
        """Give the name as an answer shows it: whoever reads it knows that no human wrote."""
        return f"{self.name} (a program)" if self.program else self.name


@dataclass(frozen=True, slots=True)
class Part:
    """A part of a text, which one person wrote or said at one moment, as far as is known."""

    text: str
    by: Mention | None = None
    at: datetime | None = None

    @property
    def whose(self) -> str:
        """Say who wrote or said it and when, as a line of the text says it above the words."""
        when = f", {moments.told(self.at)}" if self.at else ""
        return f"[{self.by.shown if self.by else 'not said by whom'}{when}]"


@dataclass(frozen=True, slots=True)
class Document:
    """A unit of text as its source shows it, known by its ref.

    `dated` is when it last changed or, for what tells of one day, that day.
    """

    ref: str
    title: str
    kind: str
    revision: str
    parts: tuple[Part, ...] = ()
    above: str | None = None
    address: str | None = None
    dated: datetime | None = None
    facts: tuple[tuple[str, str], ...] = ()
    mentions: tuple[Mention, ...] = ()
    received: bytes | None = field(default=None, repr=False)
    made_by: str = ""

    def as_seen(self) -> Document:
        """Give it as somebody sees it at its source: with nothing hidden in it, or forged by it.

        One without words has an empty part all the same: it is by a part that a document is found
        by its scope, its date and its facts.
        """

        def mention(one: Mention) -> Mention:
            identity = one.identity and line(one.identity)
            return replace(one, name=line(one.name), identity=identity)

        return replace(
            self,
            title=line(self.title),
            parts=tuple(
                replace(part, text=words(part.text), by=part.by and mention(part.by))
                for part in self.parts or (Part(""),)
            ),
            above=self.above and line(self.above),
            address=self.address and line(self.address),
            facts=tuple((name, line(value)) for name, value in self.facts),
            mentions=tuple(map(mention, self.mentions)),
        )

    @property
    def alone(self) -> Part | None:
        """The part that is the whole text, in which nothing says whose it is."""
        return self.parts[0] if len(self.parts) == 1 else None

    @property
    def said(self) -> tuple[str, ...]:
        """The words of each part; where there are several, a line before each says whose they are.

        A line of the source that looks like one of these is set off, so that nobody can write
        words and have them pass for somebody else's. The search keeps what this gives: whoever
        changes it raises `made_by` in every reader, and so with `concerned`.
        """
        if self.alone:
            return (SPEAKER_AT.sub(SET_OFF, self.alone.text),)
        return tuple(f"{part.whose}\n{SPEAKER.sub(SET_OFF, part.text)}" for part in self.parts)

    @property
    def text(self) -> str:
        """The whole text, a blank line between two parts."""
        return BETWEEN.join(self.said)

    def spoken_at(self, character: int) -> Part | None:
        """Give the part in whose midst a character stands, below the line that says whose it is."""
        for part, said in zip(self.parts, self.said, strict=True):
            if character < len(said):
                return part if character > 0 and not self.alone else None
            character -= len(said) + len(BETWEEN)
        return None

    def concerned(self, part: Part) -> tuple[Mention, ...]:
        """Name who has to do with a part: who wrote or said it, and who with the whole document.

        Its author is no author of what somebody else says there.
        """
        if part.by is None:
            return self.mentions
        return (part.by, *(one for one in self.mentions if one.role != "author"))


@dataclass(frozen=True, slots=True)
class Shown:
    """All that a scope shows: the revision of each document, by its ref.

    A source that is itself a copy says as of when it shows them so, and from when on it has all.
    """

    revisions: Mapping[str, str]
    as_of: datetime | None = None
    whole_from: datetime | None = None


# So many documents that cannot be read, one after the other, are the fault of their source.
MOST_FAILURES = 20


@dataclass(slots=True)
class Reading:
    """One reading of a scope, from its beginning to its end: what is wanted of it, what failed.

    `number` is that of the scope, which one that I forgot and follow again has not, and `known` as
    of when it was known whole as this began. The scope shows what it does up to the moment `as_of`
    and, where it says so, from `whole_from` on; `moved` are the documents that stood in another
    scope until now.
    """

    scope: Scope
    source: Source
    number: int
    known: datetime | None
    as_of: datetime
    whole_from: datetime | None = None
    shown: Collection[str] = ()
    wanted: list[str] = field(default_factory=list)
    moved: list[str] = field(default_factory=list)
    _failed: list[str] = field(default_factory=list)
    _in_a_row: int = 0

    def came(self) -> None:
        """Take note that a document came."""
        self._in_a_row = 0

    def fail(self, ref: str, reason: str) -> None:
        """Take note that a document did not come, and go on, until too many in a row have not."""
        self._failed.append(f"{ref}: {reason}")
        self._in_a_row += 1
        if self._in_a_row == MOST_FAILURES:
            self.see_whole()

    def see_whole(self) -> None:
        """Refuse to call the scope read whole when some of its documents did not come."""
        if self._failed:
            message = (
                f"{len(self._failed)} of its documents could not be read,"
                f" such as {min(self._failed)}"
            )
            raise RefusedError(message)


@dataclass(frozen=True, slots=True)
class Held:
    """A document as the copy has it: where it stands, how old it is, since when it is gone."""

    document: Document
    scope: Scope
    as_of: datetime
    gone: datetime | None


@dataclass(frozen=True, slots=True)
class Listing:
    """The refs of some documents, the newest first, each with how many stand right below it.

    A list of some time leaves out the `undated`, of which nothing says when they last changed, and
    those that changed `later`: what they were at that time, the copy no longer knows.
    """

    below: Mapping[str, int]
    undated: int = 0
    later: int = 0


@dataclass(frozen=True, slots=True)
class Age:
    """As of when a scope is known whole and, when its last reading broke off, why.

    `whole_from` is given where its source does not have it from its beginning.
    """

    scope: Scope
    followed: bool
    as_of: datetime | None
    whole_from: datetime | None
    broken: str | None
    documents: int
    documents_gone: int

    @property
    def place(self) -> str:
        """Name the scope and, where its source lacks its beginning, say from when on it has it."""
        if self.whole_from is None:
            return str(self.scope)
        return f"{self.scope} from {moments.told(self.whole_from)} UTC on"

    @property
    def whole(self) -> str:
        """Say as of when it is known whole, or that it never was."""
        if self.as_of is None:
            return "never read whole"
        return f"known whole as of {moments.told(self.as_of)} UTC"
