"""What an index takes of the mirror's files, holds of them and did: types alone.

No effect. ``Put`` and ``Skipped`` say what an index takes of each file of the mirror;
``Held`` what it holds of them, ``Change`` what an update changes, all of it or none, and
``IndexCounts`` what a build did.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import ConfigDict, Field

from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import FrontMatter, SourceFile
from kb_mcp.search.domain.people import JoinOutcome
from kb_mcp.search.domain.search import Section

if TYPE_CHECKING:
    from collections.abc import Mapping

    from kb_mcp.kernel.names import Detail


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
