"""The index's model: its schema, its sections and chunks, what it holds and what it did.

Types and pure rules alone, as ``reader`` and ``builds`` read and write them: the schema;
how a body is cut into sections and a document into chunks, by each chunking of
``kernel.names`` that ``CHUNKERS`` gives by its name; what an index takes of the mirror's
files (``Put``, ``Skipped``), holds of them (``Held``), what an update changes
(``Change``), and what a build, a fill and a prune did. Nothing here reads a file or the
index.
"""

from __future__ import annotations

import bisect
import functools
import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import ConfigDict, Field

from kb_mcp.kernel.names import CHARACTERS_PER_TOKEN, Chunking
from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import FrontMatter, Link, Mention, SourceFile
from kb_mcp.search.persons import JoinOutcome

if TYPE_CHECKING:
    from collections.abc import Collection

    from kb_mcp.kernel.names import Detail


HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*")


FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


# The version of what a whole build writes from the same files: how ``sections`` cuts a
# body, how words are tokenized, a document's rows, how people are joined. It changes
# with any of them, as an update copies the rows of the build before, ``embed`` numbers
# its chunks by this code's cut, and a run with nothing changed keeps the old persons.
# ``tests/test_index.py`` pins what it writes, and names it in its failure.
WORDS = "2"


# The characters of a text below which two documents share it by chance, not by copying.
TWIN_FLOOR = 200


# How a search orders what it finds: by relevance, or by a date, newest first.
Sort = Literal["relevance", "updated", "created"]


class Section(Record):
    """A part of a body: a heading line and the text up to the next one."""

    number: int  # 1 for the first
    heading: str  # the heading's words; empty for text before the first heading
    start: int  # the offset of its first character in the body
    head: str  # the heading line with its line break; empty before the first heading
    body: str

    @property
    def text(self) -> str:
        """Give the section as the body holds it."""
        return self.head + self.body

    @property
    def body_start(self) -> int:
        """Give the offset in the document's body where this section's body starts."""
        return self.start + len(self.head)


class Chunk(Record):
    """A chunk of a document that a vector stands for, as a chunker of ``CHUNKERS`` cuts it."""

    path: str  # the document's
    number: int  # the section holding its middle, numbered from 1
    start: int  # its range in the document's body
    end: int
    vector_key: str  # its vector's in the vector cache


class Matched(Record):
    """A document's best chunk by meaning: its section and its range in the body."""

    number: int  # the section holding its middle, numbered from 1
    start: int
    end: int


class Score(Record):
    """How well a document matches one expression, by its best section."""

    relevance: float  # higher is better
    updated: datetime
    created: datetime | None = None  # by words; a score by meaning has none


class Filters(Record):
    """What narrows a search, each value as the index holds it; None does not narrow.

    A scope, as ``space:ENG``, or by its key alone, in any scope type. A person, by their
    id: ``person`` in any role, each other in the role it names. The comment dates narrow
    by one comment: the commenter's, when one is given.
    """

    source: str | None = None
    scope: str | None = None
    status: str | None = None
    label: str | None = None
    subtype: str | None = None
    person: str | None = None
    author: str | None = None
    creator: str | None = None
    assignee: str | None = None
    commenter: str | None = None
    participant: str | None = None
    updated_after: datetime | None = None
    updated_before: datetime | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None
    commented_after: datetime | None = None
    commented_before: datetime | None = None


class IndexedDocument(Record):
    """A document as the index holds it, with the roles that its type takes, if declared.

    And its scope's as-of time, None when unknown.
    """

    path: str  # relative to <data>/docs, with /
    front: FrontMatter
    length: int  # characters of the body
    sections: int
    type_roles: tuple[str, ...] = ()
    as_of: datetime | None = None


class Passage(Record):
    """A section of a document, as a search shows it: its number, heading and snippet."""

    number: int
    heading: str
    text: str


class PersonCounts(Record):
    """The persons that an index joined, and the names that several identities hold."""

    count: int
    across: int  # persons with documents in more than one source
    alone: int  # persons by name alone, of no identity
    # Each name whose key the identities of two persons or more hold, as one of them writes
    # it, with the persons holding that key, the most first, ties by name.
    shared: tuple[tuple[str, int], ...]


class IndexStatus(Record):
    """What an index holds, and when it was built."""

    built_at: datetime
    skipped: int  # files of the mirror that could not be read
    types: dict[str, int]  # documents per type: page, blogpost, issue
    scopes: dict[str, int]  # documents per scope, as space:ENG
    as_of: dict[str, datetime]  # each scope's as-of time, where known
    sections: int
    persons: PersonCounts
    model: str | None = None  # the model of the vectors, if any
    chunks: int = 0
    chunking: Chunking | None = None  # how the chunks were cut, if there are vectors
    awaiting: int = 0  # documents that want a chunk by its chunking and hold none


class Embedded(Record):
    """The model that embedded an index's chunks, and how they were cut, as the index records it."""

    model: str
    fingerprint: str
    dimensions: int
    chunking: Chunking = "sections"


class ChunkVectors(Record):
    """Every chunk of an index with its unit vector: what a search by meaning looks through."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    # By identity, as before: an array has no truth value to compare by.
    __eq__ = object.__eq__
    __hash__ = object.__hash__

    # Columns beside the matrix, one row per chunk, rather than a record per chunk: a
    # serving process keeps them for every chunk of the index.
    documents: tuple[int, ...]  # each chunk's document, by rowid
    sections: tuple[int, ...]  # each chunk's section number
    starts: tuple[int, ...]  # where each chunk starts in its document's body
    ends: tuple[int, ...]  # where each chunk ends in its document's body
    matrix: NDArray[np.float32]  # one row per chunk
    paths: Mapping[int, str]  # each document's path, by rowid
    updated: Mapping[str, datetime]  # each document's update, by path

    def nearest(
        self, query: NDArray[np.float32], kept: Collection[int] | None, limit: int
    ) -> dict[str, tuple[Score, Matched]]:
        """Score the documents nearest a query by their best chunk, at most ``limit``.

        Only the documents in ``kept`` count, when it is given. Each path comes with its
        score, the cosine of its best chunk, and that chunk. Ties, as between documents
        of one text, go to the newest update, then the path, before the cut.
        """
        best: dict[str, int] = {}  # each document's best chunk, by its row
        similarity = self.matrix @ query.reshape(-1) if self.documents else np.empty(0)
        for index in np.argsort(-similarity, kind="stable"):
            document = self.documents[index]
            if kept is None or document in kept:
                best.setdefault(self.paths[document], int(index))
        chosen = sorted(
            best.items(),
            key=lambda item: (-similarity[item[1]], -self.updated[item[0]].timestamp(), item[0]),
        )[:limit]
        return {
            path: (
                Score(relevance=float(similarity[index]), updated=self.updated[path]),
                Matched(
                    number=self.sections[index], start=self.starts[index], end=self.ends[index]
                ),
            )
            for path, index in chosen
        }


def sections(body: str) -> list[Section]:
    """Cut a Markdown body before each ATX heading outside fenced code.

    The sections' texts, in order, give back the body exactly.
    """
    cuts: list[tuple[int, str, int]] = []  # where, the heading, the heading line's length
    fence = ""
    offset = 0
    for line in body.split("\n"):
        content = line.removesuffix("\r")
        opening = FENCE.match(content)
        if fence:
            if opening and opening[1].startswith(fence) and not opening[2].strip():
                fence = ""
        elif opening:
            fence = opening[1]
        elif heading := HEADING.fullmatch(content):
            cuts.append((offset, (heading[2] or "").strip(), len(line) + 1))
        offset += len(line) + 1
    if not cuts or cuts[0][0]:
        cuts.insert(0, (0, "", 0))
    ends = [start for start, _, _ in cuts[1:]] + [len(body)]
    return [
        Section(
            number=number,
            heading=heading,
            start=start,
            head=body[start : start + head],
            body=body[start + head : end],
        )
        for number, ((start, heading, head), end) in enumerate(zip(cuts, ends, strict=True), 1)
    ]


def twin_key(title: str, cut: Sequence[Section]) -> str | None:
    """Give a document's twin key: the SHA-256 of its text, None below TWIN_FLOOR characters.

    Its text is its body past the first section's heading line where that heading is the
    title, as the index leaves it uncounted.
    """
    text = "".join(section.text for section in cut)
    text = text[len(cut[0].head) :] if cut and cut[0].heading == title else text
    return hashlib.sha256(text.encode()).hexdigest() if len(text) >= TWIN_FLOOR else None


# Each chunk of a document: the index in its sections of the one holding its middle, its
# range in the body, and the text embedded.
type Cut = list[tuple[int, int, int, str]]


# The characters of a chunk of a section that one vector stands for, at most: under the
# 512 tokens of the smaller models' window, with the title, in English and French.
CHUNK = 1200


BLANK_LINE = re.compile(r"\n[ \t]*\n")


NOT_SPACE = re.compile(r"\S")


# A backslash escape of Markdown, before any ASCII punctuation.
ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")


# Characters of a document's title that each embedded chunk begins with.
EMBEDDED_TITLE = 200


# Characters of the breadcrumb, and of the heading path, that a chunk is embedded with.
EMBEDDED_PATH = 200


# A window: its length, how far each starts after the last one's start, and the end of
# it where it may stop at a white space instead.
WINDOW = 300 * CHARACTERS_PER_TOKEN


STEP = 240 * CHARACTERS_PER_TOKEN


TENTH = WINDOW // 10


WHITE_SPACE = re.compile(r"\s")


# A chunk of small-to-big, at most, and the unit returned for it, at most.
SMALL = 128 * CHARACTERS_PER_TOKEN


PASSAGE_CHARS = 2400


def chunks(text: str, limit: int = CHUNK) -> list[tuple[int, int]]:
    """Cut a section's text into chunks of at most ``limit`` characters, as ranges.

    A chunk ends at the last blank line that fits; a paragraph longer than the limit is
    cut at its last line break that fits, else its last space, else at the limit. A
    chunk starts at its first character that is not white space, so none is blank.
    """
    breaks = [found.end() for found in BLANK_LINE.finditer(text)]
    ranges: list[tuple[int, int]] = []
    start = 0
    while found := NOT_SPACE.search(text, start):
        start = found.start()
        end = min(start + limit, len(text))
        if end < len(text):
            # The last blank line that fits, found by halves: a long section stays linear.
            at = bisect.bisect_right(breaks, end) - 1
            fitting = breaks[at] if at >= 0 else 0
            # A line break or space just past the limit ends a chunk that fits it exactly.
            line, space = (text.rfind(each, start + 1, end + 1) for each in ("\n", " "))
            cuts = (fitting, line, space) if fitting > start else (line, space)
            end = next((cut for cut in cuts if cut > start), end)
        ranges.append((start, end))
        start = end
    return ranges


def section_chunks(title: str, cut: Sequence[Section]) -> list[tuple[int, int, int, str]]:
    """Give the text to embed for each chunk of a document's sections.

    Each is the section's index in ``cut``, the chunk's range in the body, and the text:
    the title (cut to EMBEDDED_TITLE characters), the section's heading when it is not
    the title, and the chunk, one per line. A section without a body has no chunk.
    """
    found: list[tuple[int, int, int, str]] = []
    for index, section in enumerate(cut):
        heading = section.heading if section.heading != title else ""
        offset = section.body_start
        found += [
            (index, offset + start, offset + end, "\n".join(line for line in lines if line))
            for start, end in chunks(section.body)
            for lines in [(title[:EMBEDDED_TITLE], heading, section.body[start:end].strip())]
        ]
    return found


def windows(front: FrontMatter, cut: Sequence[Section]) -> Cut:
    """Cut a document's whole body into windows, each embedded with the title.

    A window holds WINDOW characters and starts STEP after the last one's start, so that
    two in a row overlap; when the WINDOW - TENTH characters from there, which a window
    holds at least, are white space alone, it starts instead at the first character after
    the last one's end that is not. One that does not reach the body's end stops instead
    at its last white space within its last TENTH or just past it, when it has one there.
    The first starts at the body's first character that is not white space, the last
    leaves only white space after it, and none is blank.
    """
    body = "".join(section.text for section in cut)
    starts = [section.start for section in cut]
    found: Cut = []
    first = NOT_SPACE.search(body)
    start = first.start() if first else len(body)
    while start < len(body):
        end = min(start + WINDOW, len(body))
        if end < len(body):
            # A white space just past the window ends it at its whole length.
            spaces = WHITE_SPACE.finditer(body, start + WINDOW - TENTH, end + 1)
            end = max((space.start() for space in spaces), default=end)
        index = bisect.bisect_right(starts, (start + end) // 2) - 1
        lines = (front.title[:EMBEDDED_TITLE], body[start:end].strip())
        text = "\n".join(line for line in lines if line)
        found.append((index, start, end, text))
        following = NOT_SPACE.search(body, end)
        if following is None:
            break
        held = NOT_SPACE.search(body, start + STEP, start + STEP + WINDOW - TENTH)
        start = start + STEP if held else following.start()
    return found


def section_paths(front: FrontMatter, cut: Sequence[Section], limit: int = CHUNK) -> Cut:
    """Give each chunk of a document's sections, embedded with where the chunk sits.

    Chunks are cut as ``chunks`` cuts them, of at most ``limit`` characters. The text is
    the title, the breadcrumb joined by " / ", the section's heading path, each cut to
    EMBEDDED_TITLE or EMBEDDED_PATH characters, and the chunk, one per line; an empty
    line is left out. A section's heading path joins by " > " its heading and those it
    sits under: the nearest heading before it with fewer #, that one's own, and so on.
    The title is left out of every path: a
    body's first heading of level 1, when it reads as the title once its escapes are
    undone and its white space collapsed.
    """
    place = " / ".join(front.breadcrumb)[:EMBEDDED_PATH]
    title = " ".join(front.title.split())
    above: list[tuple[int, str]] = []  # the headings that the next one may sit under
    found: Cut = []
    for index, section in enumerate(cut):
        heading = HEADING.fullmatch(section.head.removesuffix("\n").removesuffix("\r"))
        level = len(heading[1]) if heading else 0
        while above and above[-1][0] >= level:
            above.pop()
        first = section.start == 0 and level == 1
        said = first and " ".join(ESCAPE.sub(r"\1", section.heading).split()) == title
        above.append((level, "" if said else section.heading))
        path = " > ".join(words for _, words in above if words)
        context = (front.title[:EMBEDDED_TITLE], place, path[:EMBEDDED_PATH])
        offset = section.body_start
        found += [
            (index, offset + start, offset + end, "\n".join(line for line in lines if line))
            for start, end in chunks(section.body, limit)
            for lines in [(*context, section.body[start:end].strip())]
        ]
    return found


def around(
    chunk: tuple[int, int], section: tuple[int, int], size: int = PASSAGE_CHARS
) -> tuple[int, int]:
    """Give a chunk's section whole when it fits ``size`` characters, else ``size`` about it.

    The ``size`` characters are centred on the chunk's middle, then moved to stay within
    the section. Every range, given or returned, is in the document's body.
    """
    first, last = section
    start = max(first, min((chunk[0] + chunk[1]) // 2 - size // 2, last - size))
    return section if last - first <= size else (start, start + size)


class Chunker(Record):
    """A chunking: the chunks it cuts a document into, and the unit returned for one."""

    cut: Callable[[FrontMatter, Sequence[Section]], Cut]
    # From a chunk's range and that of the section holding it, both in the body, the range
    # that ``ask`` returns.
    quoted: Callable[[tuple[int, int], tuple[int, int]], tuple[int, int]]


CHUNKERS: Mapping[Chunking, Chunker] = {
    "sections": Chunker(
        cut=lambda front, cut: section_chunks(front.title, cut), quoted=lambda chunk, _: chunk
    ),
    "windows": Chunker(cut=windows, quoted=lambda chunk, _: chunk),
    "section-paths": Chunker(cut=section_paths, quoted=lambda chunk, _: chunk),
    "small-to-big": Chunker(cut=functools.partial(section_paths, limit=SMALL), quoted=around),
}


# What the file of a build begins with, beside its index, until it is renamed into place.
BUILDING = ".index-"


# The one schema written and read; what each one added, under The index of the data layout.
SCHEMA = "10"


CREATE = """
CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE documents (
  rowid INTEGER PRIMARY KEY,
  path TEXT NOT NULL UNIQUE, digest TEXT NOT NULL,
  source TEXT NOT NULL, type TEXT NOT NULL, id TEXT NOT NULL, key TEXT,
  title TEXT NOT NULL, scope TEXT NOT NULL, status TEXT NOT NULL, subtype TEXT,
  labels TEXT NOT NULL, people TEXT NOT NULL, parent TEXT, links TEXT NOT NULL,
  created TEXT NOT NULL, updated TEXT NOT NULL, version INTEGER, revision TEXT NOT NULL,
  url TEXT, breadcrumb TEXT NOT NULL,
  length INTEGER NOT NULL, first_section INTEGER NOT NULL, last_section INTEGER NOT NULL,
  twin_key TEXT, UNIQUE (source, id)
);
CREATE INDEX documents_key ON documents (key);
CREATE INDEX documents_id ON documents (id);
CREATE TABLE types (
  source TEXT NOT NULL, type TEXT NOT NULL, roles TEXT NOT NULL, PRIMARY KEY (source, type)
);
CREATE TABLE scopes (
  source TEXT NOT NULL, scope TEXT NOT NULL, as_of TEXT NOT NULL, PRIMARY KEY (source, scope)
);
CREATE VIEW typed AS
SELECT d.*, t.roles AS type_roles, s.as_of AS as_of FROM documents d
LEFT JOIN types t ON t.source = d.source AND t.type = d.type
LEFT JOIN scopes s ON s.source = d.source AND s.scope = d.scope;
CREATE TABLE skipped (path TEXT PRIMARY KEY, digest TEXT, reason TEXT NOT NULL);
CREATE TABLE labels (document INTEGER NOT NULL, label TEXT NOT NULL);
CREATE TABLE people (
  document INTEGER NOT NULL, role TEXT NOT NULL, name TEXT NOT NULL, identity TEXT, at TEXT,
  person TEXT
);
CREATE INDEX people_role_name ON people (role, name);
CREATE INDEX people_person_role ON people (person, role);
CREATE TABLE persons (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE person_names (
  person TEXT NOT NULL, name TEXT NOT NULL, key TEXT NOT NULL, joined TEXT NOT NULL
);
CREATE INDEX person_names_key ON person_names (key);
CREATE TABLE sections (
  rowid INTEGER PRIMARY KEY,
  document INTEGER NOT NULL, number INTEGER NOT NULL, start INTEGER NOT NULL,
  head TEXT NOT NULL, title TEXT NOT NULL, labels TEXT NOT NULL, breadcrumb TEXT NOT NULL,
  heading TEXT NOT NULL, body TEXT NOT NULL
);
CREATE INDEX sections_document ON sections (document, number);
CREATE VIRTUAL TABLE section_words USING fts5(
  title, labels, breadcrumb, heading, body,
  content = 'sections', content_rowid = 'rowid',
  tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE chunks (
  rowid INTEGER PRIMARY KEY,
  section INTEGER NOT NULL, start INTEGER NOT NULL, "end" INTEGER NOT NULL,
  key TEXT NOT NULL, vector BLOB NOT NULL
);
"""


class DuplicateDocumentError(ValueError):
    """A document whose source and id the index holds already."""


def moment(value: datetime) -> str:
    """Write a time as the index stores it: ISO 8601 in UTC, to the second, so it sorts."""
    return value.astimezone(UTC).isoformat(timespec="seconds")


def indexed_document(row: Mapping[str, Any]) -> IndexedDocument:
    """Read a row of ``typed`` back: its front matter, its type's roles, its scope's as-of."""
    front = FrontMatter(
        source=row["source"],
        type=row["type"],
        id=row["id"],
        key=row["key"],
        title=row["title"],
        scope=row["scope"],
        status=row["status"],
        subtype=row["subtype"],
        labels=tuple(json.loads(row["labels"])),
        people=tuple(
            Mention(
                role=person["role"],
                name=person["name"],
                identity=person["identity"],
                at=tuple(datetime.fromisoformat(at) for at in person["at"]),
            )
            for person in json.loads(row["people"])
        ),
        parent=row["parent"],
        links=tuple(
            Link(relation=link["relation"], document=link["document"])
            for link in json.loads(row["links"])
        ),
        created=datetime.fromisoformat(row["created"]),
        updated=datetime.fromisoformat(row["updated"]),
        version=row["version"],
        revision=row["revision"],
        url=row["url"],
        breadcrumb=tuple(json.loads(row["breadcrumb"])),
    )
    sections = row["last_section"] - row["first_section"] + 1
    return IndexedDocument(
        path=row["path"],
        front=front,
        length=row["length"],
        sections=sections,
        type_roles=tuple(json.loads(row["type_roles"] or "[]")),
        as_of=None if row["as_of"] is None else datetime.fromisoformat(row["as_of"]),
    )


# Vectors are stored as little-endian float32.
LAYOUT = np.dtype("<f4")


# Why an update keeps nothing of the index in place: none that this version reads, one
# written by another version of ``search.WORDS`` or before it was recorded, one
# damaged, or the run's --rebuild.
type Whole = Literal["unavailable", "another version", "damaged", "--rebuild"]


# Why an update kept nothing of the index in place, as the detailed text says it.
WHOLE = {
    "unavailable": "there being none that this version reads",
    "another version": "written by another version",
    "damaged": "it being damaged",
    "--rebuild": "as --rebuild asks",
}


# The outcomes of an update's documents, as its counts and ``kb_mcp.index.files`` count them.
OUTCOMES = ("copied", "added", "replaced", "removed")


class UnavailableIndexError(Exception):
    """No index to read, or one that this version cannot read; the message says why."""


class DamagedIndexError(UnavailableIndexError):
    """An index that this version reads, but one of whose tables cannot be read."""


class Put(Record):
    """A file of the mirror, read: the document that an index takes of it."""

    path: str  # relative to the mirror, which names the document
    digest: str  # the SHA-256 of the file's bytes
    front: FrontMatter
    sections: tuple[Section, ...]  # its body, as ``search.sections`` cuts it


class Skipped(Record):
    """A file of the mirror that an index could not take, and why."""

    path: str  # relative to the mirror
    digest: str | None  # the SHA-256 of its bytes; None for a file that could not be read
    reason: str  # holding nothing of the file's content


def sources_digest(sources: Mapping[str, SourceFile]) -> str:
    """Give the digest of what the sources' files of the mirror say, by source, in order."""
    said = {name: sources[name].model_dump(mode="json") for name in sorted(sources)}
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()


class Held(Record):
    """What a words index holds of the mirror's files: what an update compares them with."""

    build: str
    words: str | None  # the ``search.WORDS`` of the code that wrote it; None if unrecorded
    aliases: str | None  # what the alias file meant, as ``people.aliases_digest`` gives it
    sources: str | None  # what the sources' files said, as ``sources_digest`` gives it
    documents: dict[str, str]  # each document's path, and its file's digest
    skipped: dict[str, Skipped]  # each file skipped, by path
    typed: dict[str, tuple[str, str]]  # each document's path, and its source and type
    containers: frozenset[str]  # the paths of the documents held with no section


class Change(Record):
    """What an update changes of a words index, all of it or none.

    The documents of ``removed`` go, those of ``put`` come, replacing any of their path,
    and the index holds no other skipped file than those of ``skipped`` and those that
    two of one source and id leave out. A ``whole`` update keeps nothing of the index in
    place. Persons are joined again over every document, through ``aliases``, and the
    index holds what ``sources``, every source's file of the mirror, say, and no more.
    """

    removed: frozenset[str]  # the paths of documents to remove
    put: tuple[Put, ...]
    skipped: tuple[Skipped, ...]
    aliases: dict[str, str]  # each alias's name and value, in the file's order
    sources: dict[str, SourceFile]  # by source
    built_at: datetime
    whole: bool = False


class IndexCounts(Record):
    """What a build indexed, whom it joined, and, for an update, what it changed.

    ``persons`` is the join's whole outcome, what it left apart the build's warnings too;
    ``index`` is the index written.
    """

    model_config = ConfigDict(frozen=False)

    index: Path
    types: Counter[str] = Field(default_factory=Counter)  # documents indexed per type
    sections: int = 0
    chunks: int = 0  # chunks with a vector
    embedded: int = 0  # texts that the model embedded, the vector cache lacking them
    characters: int = 0  # of the texts that the chunks embed, whatever the vector cache held
    persons: JoinOutcome = Field(default_factory=JoinOutcome)  # that the documents' people make
    # An update's documents: kept from the index in place, new to it, put in place of
    # its own, or gone; those awaiting vectors, of an index that names a model.
    copied: int = 0
    added: int = 0
    replaced: int = 0
    removed: int = 0
    awaiting: int | None = None
    unchanged: bool = False  # nothing written, the index holding the mirror as it is
    rebuilt: Whole | None = None  # why an update kept nothing of the index in place

    def text(self, detail: Detail) -> str:
        """Write what the index holds and what changed of it: a line each, or one in detail."""
        if detail == "short":
            lines = [f"documents: {self.types.total()}", f"sections: {self.sections}"]
            lines += (
                ["nothing written"]
                if self.unchanged
                else [f"{name}: {getattr(self, name)}" for name in OUTCOMES]
            )
            lines += [f"rebuilt whole: {self.rebuilt}"] if self.rebuilt else []
            lines += [] if self.awaiting is None else [f"awaiting vectors: {self.awaiting}"]
            return "".join(f"{line}\n" for line in lines)
        types = ", ".join(f"{name}: {count}" for name, count in sorted(self.types.items()))
        holds = f"{self.types.total()} documents ({types or 'none'}), {self.sections} sections"
        done = ", ".join(f"{getattr(self, name)} {name}" for name in OUTCOMES)
        if self.unchanged:
            written = f"nothing changed: {self.index} holds {holds}"
        elif self.rebuilt:
            written = f"rebuilt {self.index} whole, {WHOLE[self.rebuilt]}: {holds}"
        else:
            written = f"updated {self.index}: documents {done}; it holds {holds}"
        if self.awaiting is not None:
            written += f"; {self.awaiting} await vectors from kb-mcp embed"
        return f"{written}\n"


class Prefixes(Record):
    """What a model's card asks to put before a query, and before a document."""

    query: str
    document: str


GEMMA = Prefixes(query="task: search result | query: ", document="title: none | text: ")


NOMIC = Prefixes(query="search_query: ", document="search_document: ")


# Each known family's prefixes, from its model card; a model of another family, such as
# bge-m3, whose card asks for none, embeds texts as they are.
PREFIXES = {
    "qwen3-embedding": Prefixes(
        query="Instruct: Given a web search query, retrieve relevant passages that answer the query"
        "\nQuery:",
        document="",
    ),
    "embeddinggemma": GEMMA,
    "embeddinggemma-2": GEMMA,
    "nomic-embed-text": NOMIC,
    "nomic-embed-text-v2-moe": NOMIC,
    "snowflake-arctic-embed2": Prefixes(query="query: ", document=""),
}


def prefixes(model: str) -> Prefixes | None:
    """Give the prefixes that a model's card asks for, or None for a model not known."""
    return PREFIXES.get(ollama_name(model).partition(":")[0])


def ollama_name(name: str) -> str:
    """Write a model's name as Ollama resolves it, to compare two.

    In lower case, tagged ``latest`` when untagged, without the default registry and namespace.
    """
    lower = name.lower()
    tagged = lower if ":" in lower.rpartition("/")[2] else f"{lower}:latest"
    # Ollama refuses a default registry without a namespace; so does the embedding then.
    host = tagged.removeprefix("registry.ollama.ai/").removeprefix("ollama.com/")
    return host.removeprefix("library/")


type PruneOutcome = Literal["pruned", "deferred", "held back", "failed"]


# Bytes in a megabyte, as the text says the vector cache's size.
MB = 1_000_000


# A vector cache made by an earlier version, converted to give freed space back.
CONVERTED = "; converted, as made by an earlier version, so that it gives freed space back"


# One whose conversion failed, its reason given, which the next prune tries again.
SHRINKS_NOT = (
    "; made by an earlier version, it is not yet converted to give freed space back ({}):"
    " the next prune tries again, given about the vector cache's size free on disk"
)


class Pruned(Record):
    """What a prune did: its outcome, the vectors kept and deleted, and the store's size.

    ``kept`` counts the vectors left in the store, ``kept_for_evaluation`` those of them
    that the evaluation's indexes alone read. ``shrinks`` says whether the store gives
    freed pages back at all; ``reason`` and ``file``, why it did not prune, or why the
    space stayed.
    """

    outcome: PruneOutcome
    kept: int = 0
    kept_for_evaluation: int = 0
    deleted: int = 0
    bytes_before: int = 0
    bytes_after: int = 0
    seconds: float = 0.0
    shrinks: bool = False
    converted: bool = False
    reclaimed: bool = False
    reason: str = ""
    file: str | None = None

    def text(self, detail: Detail) -> str:
        """Say what the prune did, or why it did not prune."""
        if detail == "short":
            if self.outcome != "pruned":
                return f"vectors pruned: none, {self.outcome}\n"
            return f"vectors pruned: {self.deleted}\nvector cache: {self.bytes_after / MB:.1f} MB\n"
        if self.outcome != "pruned":
            place = f" ({self.file})" if self.file else ""
            return f"vector cache not pruned, {self.outcome}: {self.reason}{place}\n"
        written = (
            f"kept {self.kept} vectors ({self.kept_for_evaluation} for the evaluation"
            f" alone), pruned {self.deleted}; the vector cache from"
            f" {self.bytes_before / MB:.1f} to {self.bytes_after / MB:.1f} MB in"
            f" {self.seconds:.1f} s"
        )
        if self.converted:
            written += CONVERTED
        if not self.shrinks:
            written += SHRINKS_NOT.format(self.reason)
        elif not self.reclaimed:
            written += f"; space not reclaimed: {self.reason}"
        return f"{written}\n"


class Filled(Record):
    """What ``embed`` did to the index's chunks, then what the prune that followed did.

    ``kept`` holds the keys of the chunks that the index then holds, which the prune keeps
    whatever an ``index`` renamed meanwhile; it is not shown.
    """

    index: Path
    model: str
    chunks: int
    documents: int
    skipped: int = 0
    added: int = 0
    removed: int = 0
    embedded: int = 0
    found: int = 0
    unchanged: bool = False
    kept: frozenset[str] = Field(default_factory=frozenset, exclude=True)
    pruned: Pruned | None = None

    def text(self, detail: Detail) -> str:
        """Write the chunks that the index holds and what changed of them, then the prune."""
        if detail == "short":
            written = f"chunks: {self.chunks}\n"
            written += (
                "nothing written\n"
                if self.unchanged
                else f"added: {self.added}\nremoved: {self.removed}\n"
            )
            written += f"embedded now: {self.embedded}\n"
        else:
            model = f"{self.model} ({prefixes_said(self.model)})"
            holds = f"{self.index} holds {self.chunks} chunks by meaning, with {model}"
            written = (
                f"nothing changed: {holds}\n"
                if self.unchanged
                else f"{self.chunks} chunks by meaning in {self.index}, with {model}:"
                f" {self.added} added, {self.removed} removed; {self.embedded} texts embedded"
                f" now, {self.found} found in the vector cache\n"
            )
        return written + ("" if self.pruned is None else self.pruned.text(detail))


def prefixes_said(model: str) -> str:
    """Say whether the prefixes that a model's card asks for are known here."""
    return "its prefixes known" if prefixes(model) else "no prefixes known: texts as they are"
