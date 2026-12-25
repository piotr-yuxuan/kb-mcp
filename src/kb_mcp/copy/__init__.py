"""Copy: what I can read in different sources, on my own machine, and how old each part is.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterator
    from datetime import datetime

# A line that is one name between brackets, as those that say who speaks.
SPEAKER = re.compile(r"^\[(?=[^\]\n]*\]\s*$)", re.MULTILINE)

# A name begins every ref of its source, and is typed in commands.
NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")

TABLES = """
CREATE TABLE IF NOT EXISTS copy_source (
    name TEXT PRIMARY KEY, kind TEXT NOT NULL, place TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS copy_scope (
    source TEXT NOT NULL REFERENCES copy_source, key TEXT NOT NULL,
    followed INTEGER NOT NULL, as_of TEXT, broken TEXT,
    PRIMARY KEY (source, key)
) STRICT;
CREATE TABLE IF NOT EXISTS copy_document (
    ref TEXT PRIMARY KEY, source TEXT NOT NULL, scope TEXT NOT NULL,
    title TEXT NOT NULL, kind TEXT NOT NULL, revision TEXT NOT NULL,
    above TEXT, address TEXT, changed TEXT, facts TEXT NOT NULL, named TEXT NOT NULL,
    parts TEXT NOT NULL, received BLOB, made_by TEXT NOT NULL, as_of TEXT NOT NULL, gone TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS copy_document_scope ON copy_document (source, scope);
CREATE INDEX IF NOT EXISTS copy_document_above ON copy_document (above);
"""


@dataclass(frozen=True, slots=True)
class Source:
    """A place outside the program that holds documents, under the name that I gave it."""

    name: str
    kind: str
    place: str


@dataclass(frozen=True, slots=True, order=True)
class Scope:
    """A part of one source that is read, and grows old, as one."""

    source: str
    key: str

    def __str__(self) -> str:
        """Give its name in commands and answers, such as wiki/ENG."""
        return f"{self.source}/{self.key}"


@dataclass(frozen=True, slots=True)
class Named:
    """Somebody as the source names them there, and what they are to the text."""

    name: str
    identity: str | None = None
    role: str = "author"


@dataclass(frozen=True, slots=True)
class Part:
    """A piece of a text that one person wrote or said at one moment, as far as is known."""

    text: str
    by: Named | None = None
    at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Document:
    """A unit of text as its source shows it, known by its ref."""

    ref: str
    title: str
    kind: str
    revision: str
    parts: tuple[Part, ...] = ()
    above: str | None = None
    address: str | None = None
    changed: datetime | None = None
    facts: tuple[tuple[str, str], ...] = ()
    named: tuple[Named, ...] = ()
    received: bytes | None = field(default=None, repr=False)
    made_by: str = ""

    @property
    def said(self) -> tuple[str, ...]:
        """The words of each part; where there are several, a line before each says whose they are.

        A line of the source that looks like one of these is set off, so that nobody can write
        words and have them pass for somebody else's.
        """
        if len(self.parts) < 2:  # noqa: PLR2004 - one part needs no line to tell it from others
            return tuple(part.text for part in self.parts)
        return tuple(
            f"[{part.by.name if part.by else 'unknown'}"
            f"{f', {part.at:%Y-%m-%d %H:%M}' if part.at else ''}]\n"
            + SPEAKER.sub(r"\\\g<0>", part.text)
            for part in self.parts
        )

    @property
    def text(self) -> str:
        """The whole text, a blank line between two parts."""
        return "\n\n".join(self.said)


@dataclass(frozen=True, slots=True)
class Held:
    """A document as the copy has it: where it stands, how old it is, since when it is gone."""

    document: Document
    scope: Scope
    as_of: datetime
    gone: datetime | None


@dataclass(frozen=True, slots=True)
class Listed:
    """A line of the list of a scope."""

    ref: str
    title: str
    kind: str
    above: str | None
    changed: datetime | None
    gone: datetime | None


@dataclass(frozen=True, slots=True)
class Age:
    """As of when a scope is known whole and, when its last reading broke off, why."""

    scope: Scope
    followed: bool
    as_of: datetime | None
    broken: str | None
    documents: int


class Copy:
    """The documents that were brought together, kept in the tables of a database."""

    def __init__(self, kept: sqlite3.Connection) -> None:
        """Take the database, which the caller opens, and commits to."""
        self._kept = kept
        kept.executescript(TABLES)

    def follow(self, source: Source, key: str) -> None:
        """Make this scope one of those that a refresh reads."""
        if not NAME.fullmatch(source.name):
            message = (
                f"{source.name} cannot name a source: use a to z, digits and dashes, as my-wiki."
            )
            raise RefusedError(message)
        known = self.source(source.name)
        if known is not None and known != source:
            message = (
                f"{source.name} already names the {known.kind} source at {known.place}: "
                "choose another name for this one."
            )
            raise RefusedError(message)
        self._kept.execute(
            "INSERT OR IGNORE INTO copy_source VALUES (?, ?, ?)",
            (source.name, source.kind, source.place),
        )
        self._kept.execute(
            "INSERT INTO copy_scope VALUES (?, ?, 1, NULL, NULL)"
            " ON CONFLICT DO UPDATE SET followed = 1",
            (source.name, key),
        )

    def unfollow(self, scope: Scope) -> None:
        """Read the scope no more; its documents stay, and grow old."""
        self._known(scope)
        self._kept.execute(
            "UPDATE copy_scope SET followed = 0 WHERE source = ? AND key = ?",
            (scope.source, scope.key),
        )

    def forget_scope(self, scope: Scope) -> list[str]:
        """Remove the scope with all its documents, and give the refs of these."""
        self._known(scope)
        refs = [line.ref for line in self.list(scope)]
        place = (scope.source, scope.key)
        self._kept.execute("DELETE FROM copy_document WHERE source = ? AND scope = ?", place)
        self._kept.execute("DELETE FROM copy_scope WHERE source = ? AND key = ?", place)
        self._kept.execute(
            "DELETE FROM copy_source WHERE name = ?"
            " AND NOT EXISTS (SELECT 1 FROM copy_scope WHERE source = name)",
            (scope.source,),
        )
        return refs

    def forget_document(self, ref: str) -> None:
        """Remove one document; a scope that still shows it brings it back."""
        if self._kept.execute("DELETE FROM copy_document WHERE ref = ?", (ref,)).rowcount == 0:
            raise RefusedError(self._no_such(ref))

    def source(self, name: str) -> Source | None:
        """Give the source that I call so."""
        row = self._kept.execute("SELECT * FROM copy_source WHERE name = ?", (name,)).fetchone()
        return None if row is None else Source(*row)

    def ages(self) -> list[Age]:
        """Say how old each scope is, in the order of their names."""
        rows = self._kept.execute(
            "SELECT s.source, s.key, s.followed, s.as_of, s.broken, count(d.ref)"
            " FROM copy_scope s"
            " LEFT JOIN copy_document d ON d.source = s.source AND d.scope = s.key"
            " GROUP BY s.source, s.key ORDER BY s.source, s.key"
        )
        return [
            Age(Scope(source, key), bool(followed), moments.read(as_of), broken, documents)
            for source, key, followed, as_of, broken, documents in rows
        ]

    def revisions(self, source: str) -> dict[str, str]:
        """Give the revision of each document held of a source, by its ref."""
        rows = self._kept.execute(
            "SELECT ref, revision FROM copy_document WHERE source = ?", (source,)
        )
        return dict(rows.fetchall())

    def begin(self, scope: Scope) -> None:
        """Count a reading of the scope as broken off until it is known to have ended."""
        self.break_off(scope, "the reading was stopped before its end")

    def bring(self, scope: Scope, document: Document, at: datetime) -> None:
        """Take a document that a reading of the scope showed at this moment."""
        self._kept.execute(
            "INSERT OR REPLACE INTO copy_document"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                document.ref,
                scope.source,
                scope.key,
                document.title,
                document.kind,
                document.revision,
                document.above,
                document.address,
                moments.written(document.changed),
                json.dumps(document.facts),
                json.dumps([(one.name, one.identity, one.role) for one in document.named]),
                json.dumps(
                    [
                        (
                            part.text,
                            part.by and (part.by.name, part.by.identity, part.by.role),
                            moments.written(part.at),
                        )
                        for part in document.parts
                    ]
                ),
                document.received,
                document.made_by,
                moments.written(at),
            ),
        )

    def show_again(self, scope: Scope, refs: Collection[str], at: datetime) -> None:
        """Take note that a reading of the scope showed these documents, as they are held."""
        self._kept.executemany(
            "UPDATE copy_document SET scope = ?, as_of = ?, gone = NULL WHERE ref = ?",
            [(scope.key, moments.written(at), ref) for ref in refs],
        )

    def read_whole(self, scope: Scope, shown: Collection[str], at: datetime) -> None:
        """End a reading that showed these documents and no other."""
        absent = [
            (moments.written(at), line.ref)
            for line in self.list(scope)
            if line.gone is None and line.ref not in shown
        ]
        self._kept.executemany("UPDATE copy_document SET gone = ? WHERE ref = ?", absent)
        self._kept.execute(
            "UPDATE copy_scope SET as_of = ?, broken = NULL WHERE source = ? AND key = ?",
            (moments.written(at), scope.source, scope.key),
        )

    def break_off(self, scope: Scope, reason: str) -> None:
        """End a reading that failed; what it brought is kept, and the scope is no younger."""
        self._kept.execute(
            "UPDATE copy_scope SET broken = ? WHERE source = ? AND key = ?",
            (reason, scope.source, scope.key),
        )

    def made_otherwise(self, source: str, made_by: str) -> Iterator[tuple[str, Scope, bytes]]:
        """Give what was received for each document that another version of its reader made."""
        rows = self._kept.execute(
            "SELECT ref, scope, received FROM copy_document"
            " WHERE source = ? AND made_by <> ? AND received IS NOT NULL",
            (source, made_by),
        ).fetchall()
        for ref, key, received in rows:
            yield ref, Scope(source, key), received

    def make_again(self, document: Document) -> None:
        """Take the same document as its reader now makes it; it is no younger for that."""
        held = self.open(document.ref)
        self.bring(held.scope, document, held.as_of)
        self._kept.execute(
            "UPDATE copy_document SET gone = ? WHERE ref = ?",
            (moments.written(held.gone), document.ref),
        )

    def open(self, ref: str) -> Held:
        """Give a document as the copy has it."""
        row = self._kept.execute(
            "SELECT ref, title, kind, revision, parts, above, address, changed, facts, named,"
            " received, made_by, source, scope, as_of, gone FROM copy_document WHERE ref = ?",
            (ref,),
        ).fetchone()
        if row is None:
            raise RefusedError(self._no_such(ref))
        document = Document(
            ref=row[0],
            title=row[1],
            kind=row[2],
            revision=row[3],
            parts=tuple(
                Part(text, Named(*by) if by else None, moments.read(at))
                for text, by, at in json.loads(row[4])
            ),
            above=row[5],
            address=row[6],
            changed=moments.read(row[7]),
            facts=tuple((name, value) for name, value in json.loads(row[8])),
            named=tuple(Named(*one) for one in json.loads(row[9])),
            received=row[10],
            made_by=row[11],
        )
        return Held(document, Scope(row[12], row[13]), moments.read(row[14]), moments.read(row[15]))

    def list(self, scope: Scope) -> list[Listed]:
        """Name the documents of a scope, by their titles."""
        self._known(scope)
        rows = self._kept.execute(
            "SELECT ref, title, kind, above, changed, gone FROM copy_document"
            " WHERE source = ? AND scope = ? ORDER BY title, ref",
            (scope.source, scope.key),
        )
        return [
            Listed(ref, title, kind, above, moments.read(changed), moments.read(gone))
            for ref, title, kind, above, changed, gone in rows
        ]

    def _known(self, scope: Scope) -> None:
        names = [str(age.scope) for age in self.ages()]
        if str(scope) not in names:
            message = f"The copy has no scope {scope}; it has {', '.join(names) or 'none'}."
            raise RefusedError(message)

    def _no_such(self, ref: str) -> str:
        names = [row[0] for row in self._kept.execute("SELECT name FROM copy_source ORDER BY name")]
        return (
            f"The copy holds no document {ref}. A ref is the name of a source, a colon and the "
            f"document's own name there; the sources are {', '.join(names) or 'none yet'}."
        )
