"""The words index and the vector index: only what search needs of a backend.

Types alone, with no effect. A class satisfies one of these protocols by having its
methods, without inheriting, as ``search.adapters.sqlite_index.SqliteIndex`` satisfies
them all; callers type against them, so that only where an index is made names its
backend. ``tests/test_index_contract.py`` holds every backend to these docstrings.

A use is opened once: ``reading()`` opens one and gives its reader, and no other method
opens one, so that all that a call reads comes through one reader. A search reads words
and vectors in one use, hence ``SearchIndex``, the two interfaces together, whose
reader reads both. ``Put`` and ``Skipped`` say what an index takes of each file of the
mirror; ``Held`` what it holds of them, ``Change`` what an update changes, all of it or
none, and ``IndexCounts`` what a build did. ``IndexedBody`` is a document as the index holds
it.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from pydantic import ConfigDict, Field

from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import FrontMatter, SourceFile
from kb_mcp.search.domain.people import JoinOutcome
from kb_mcp.search.domain.search import Chunk, Section

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping
    from contextlib import AbstractContextManager

    import numpy as np
    from numpy.typing import NDArray

    from kb_mcp.kernel.names import Detail
    from kb_mcp.kernel.records import Outcome
    from kb_mcp.search.domain.search import (
        Activity,
        Embedded,
        Filters,
        IndexedDocument,
        IndexStatus,
        Matched,
        Passage,
        Score,
        Sort,
    )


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


class IndexedBody(Record):
    """A document as an index holds it: its path, its front matter and its body."""

    path: str
    front: FrontMatter
    body: str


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


class WordsReader(Protocol):
    """One use's reads of the documents: what the server and ranking ask.

    A document is named by its path. Its body is the text after its front matter, cut
    into sections as ``search.sections`` cuts it, numbered from 1. An expression is what
    ``search.quote`` writes, and a match such expressions joined with OR.
    """

    def scores(
        self, expression: str, filters: Filters, *, every: bool = False
    ) -> tuple[dict[str, Score], bool]:
        """Score each document passing the filters by its best section for one expression.

        Only the best documents are kept, unless ``every`` is asked; the flag says whether
        every document that matches is there.
        """

    def snippet(self, path: str, match: str) -> Passage | None:
        """Find the section of a document that best matches, with a snippet of its body.

        Sections are judged by their heading and body alone: a match on the title alone
        gives the first section. None when the document does not match.
        """

    def indexed_documents(
        self,
        *,
        paths: Iterable[str] = (),
        refs: Iterable[str] = (),
        filters: Filters | None = None,
    ) -> list[IndexedDocument]:
        """Find the documents of these paths and refs, by path.

        A ref is a document's key or id, alone or after its source and a colon, as
        ``jira:PRB-12``: alone, it finds that key or id in every source.
        """

    def recent(
        self, filters: Filters, by: Sort, offset: int, limit: int
    ) -> tuple[int, list[IndexedDocument]]:
        """Count the documents that pass the filters, and list a page of them, newest first.

        Newest by created date, or else by update; ties go to the newest update, then the
        path. A document of no section, a container, is never one of them.
        """

    def listing(self, filters: Filters) -> list[IndexedDocument]:
        """List every document that passes the filters, by path."""

    def settling(self, paths: Iterable[str]) -> tuple[dict[str, str], set[str]]:
        """Give, of these documents, what settles their ranking: their twins and the archived.

        Each path whose twin key (``search.twin_key``) another of them holds, with that
        key; then the paths whose status is archived, without regard to case. An index
        built before twin keys gives no key.
        """

    def bounds(self, path: str) -> list[tuple[int, int]]:
        """Give where each section of a document starts and ends in its body, in order."""

    def text(self, path: str, start: int, end: int) -> str:
        """Give the characters of a document's body from ``start`` to ``end``."""

    def heading(self, path: str, number: int) -> str:
        """Give the heading of a document's section; empty when it has no such section.

        Empty too for the first section's heading when it is the document's title.
        """

    def values(self, name: str) -> list[tuple[str, int]]:
        """Give each value that a filter or count can take, the most used first."""

    def persons(
        self, key: str, joined: str | None = None, *, identified: bool = False
    ) -> list[str]:
        """Give the ids of the persons with a name of this key, as ``name_key`` gives it, sorted.

        ``joined``, if given, keeps the names that joined so, such as ``people.BY_IDENTITY``;
        ``identified`` keeps those that a mention with an identity writes, however it joined.
        """

    def person(self, person: str) -> Activity | None:
        """Give the person of this id, with their documents by role and by source; else None.

        Their spellings in the order that ``people.Person`` has them.
        """

    def roles(
        self, person: str, paths: Iterable[str]
    ) -> dict[str, list[tuple[str, int, datetime | None]]]:
        """Give a person's roles on each of these documents where they hold one, by path.

        Each role with the count of its rows, a commenter's being their comments, and the
        time of the last comment, None for any other role.
        """

    def index_status(self) -> IndexStatus:
        """Say what the index holds and when it was built."""

    def held(self) -> Held:
        """Say what the index holds of the mirror's files, by path, and what wrote it.

        Raises DamagedIndexError when a table of it cannot be read.
        """

    def documents(self) -> list[IndexedBody]:
        """Give every document with its front matter and its body as put, by path."""

    def built_at(self) -> datetime:
        """Say when the index was built."""

    def build(self) -> str:
        """Name this build of the index, unlike any other, even one of the same second."""


class VectorReader(Protocol):
    """One use's reads of the chunks and their vectors: what search by meaning asks."""

    def embedded(self) -> Embedded | None:
        """Name the model of the index's vectors, or None when it has no model."""

    def chunks(self) -> list[Chunk]:
        """Give every chunk that has its vector, by path, section number and start."""

    def keys(self) -> set[str]:
        """Give the vector cache's keys of the chunks' vectors: what the index reads of it.

        Raises UnavailableIndexError for an index that cannot say which vectors it reads,
        such as one with no model: a prune must then keep them all.
        """

    def nearest(
        self, vector: NDArray[np.float32], filters: Filters, depth: int
    ) -> dict[str, tuple[Score, Matched]]:
        """Give at most ``depth`` documents passing the filters, nearest a unit vector first.

        A document is as near as its best chunk, of chunks tied the first by section
        number and start. Each path comes with its score, the cosine of that chunk, then
        the chunk. Ties go to the newest update, then the path, before the cut.
        """


class SearchReader(WordsReader, VectorReader, Protocol):
    """One use's reads of words and vectors together, as a search asks them."""


class WordsIndex(Protocol):
    """The documents of a mirror, by their words, and what they hold."""

    def reading(self) -> AbstractContextManager[WordsReader]:
        """Open one use, and give its reader.

        Raises UnavailableIndexError when there is no index, or one this version cannot
        read.
        """

    def update(self, change: Change, expected_build: str | None) -> Outcome[IndexCounts] | None:
        """Change the index, all of it or none; give what it did, or None if it changed meanwhile.

        Unless the change is whole, the index must still be the build ``expected_build``
        read. A document replaced or removed takes its chunks with it; each copied keeps
        its own. Of two documents of one source and id, the first by the parts of its
        path is held, and the other skipped. Raises DamagedIndexError when a table of the
        index in place cannot be read, and TimeoutError when another run's change holds
        the index too long.
        """


class VectorIndex(Protocol):
    """The chunks of the words index's documents, by their vectors."""

    def reading(self) -> AbstractContextManager[VectorReader]:
        """Open one use, and give its reader.

        Raises UnavailableIndexError when there is no index, or one this version cannot
        read.
        """

    def fill(
        self,
        expected_build: str,
        model: Embedded,
        add: Mapping[Chunk, NDArray[np.float32]],
        remove: Collection[Chunk],
    ) -> str | None:
        """Add chunks with their vectors and remove others, all or none, naming the model.

        Give the new build, or None when the index is no longer the build
        ``expected_build`` read. Each chunk names its section by its document's path and
        number; one that names none is a defect, and raises ValueError. Raises
        DamagedIndexError and TimeoutError as ``WordsIndex.update`` does.
        """


class SearchIndex(WordsIndex, VectorIndex, Protocol):
    """The two interfaces together: what a search reads in one use."""

    def reading(self) -> AbstractContextManager[SearchReader]:
        """Open one use, and give the reader of both.

        Raises UnavailableIndexError when there is no index, or one this version cannot
        read.
        """
