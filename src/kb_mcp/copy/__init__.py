"""Copy: what I can read in different sources, on my own machine, and how old each part is.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import astuple
from typing import TYPE_CHECKING

from kb_mcp.copy import seen
from kb_mcp.copy.documents import (
    BETWEEN,
    ROLES,
    Age,
    Document,
    Held,
    Listing,
    Mention,
    Part,
    Reading,
    Scope,
    Shown,
    Source,
)
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import whole_name

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection
    from datetime import datetime

__all__ = [
    "BETWEEN",
    "ROLES",
    "Age",
    "Copy",
    "Document",
    "Held",
    "Listing",
    "Mention",
    "OvertakenError",
    "Part",
    "Reading",
    "Scope",
    "Shown",
    "Source",
]

# A name begins every ref of its source, and is typed in commands.
NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")
# The key of a scope goes after it, and stands among the words of the program.
KEY = re.compile(r"[^\s:]{1,255}")

TABLES = """
CREATE TABLE IF NOT EXISTS copy_source (
    name TEXT PRIMARY KEY, kind TEXT NOT NULL, location TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS copy_scope (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL REFERENCES copy_source, key TEXT NOT NULL,
    followed INTEGER NOT NULL, as_of TEXT, whole_from TEXT, broken TEXT,
    UNIQUE (source, key)
) STRICT;
CREATE TABLE IF NOT EXISTS copy_document (
    ref TEXT PRIMARY KEY, source TEXT NOT NULL, scope TEXT NOT NULL,
    title TEXT NOT NULL, kind TEXT NOT NULL, revision TEXT NOT NULL,
    above TEXT, address TEXT, dated TEXT, facts TEXT NOT NULL, mentions TEXT NOT NULL,
    parts TEXT NOT NULL, received BLOB, made_by TEXT NOT NULL, as_of TEXT NOT NULL, gone TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS copy_document_scope ON copy_document (source, scope);
CREATE INDEX IF NOT EXISTS copy_document_above ON copy_document (above);
"""
# The document above another, in the scope of both, and all that stand below one, at any depth.
ABOVE = """
SELECT 1 FROM copy_document a
WHERE a.ref = d.above AND a.source = d.source AND a.scope = d.scope
"""
UNDER = """
WITH RECURSIVE under (ref) AS (
    SELECT ref FROM copy_document WHERE above = ?
    UNION SELECT c.ref FROM copy_document c JOIN under ON c.above = under.ref
) SELECT ref FROM under
"""


class OvertakenError(Exception):
    """What happened to a scope since a reading of it began leaves that reading nothing to do."""


class Copy:
    """The documents that were brought together, kept in the tables of a database."""

    def __init__(self, kept: sqlite3.Connection) -> None:
        """Take the database, which the caller opens."""
        self._kept = kept
        kept.executescript(TABLES)

    def follow(self, source: Source, key: str) -> None:
        """Make this scope one of those that a refresh reads."""
        if not NAME.fullmatch(source.name):
            message = (
                f"{source.name} cannot name a source: use a to z, digits and dashes, as my-wiki."
            )
            raise RefusedError(message)
        if not KEY.fullmatch(key):
            message = (
                f"{seen.line(key)} cannot name a scope: it has a blank, a colon or nothing in it."
            )
            raise RefusedError(message)
        known = self.source(source.name)
        if known is not None and known != source:
            message = (
                f"{source.name} already names the {known.kind} source at {known.location}: "
                "choose another name for this one."
            )
            raise RefusedError(message)
        self._kept.execute(
            "INSERT OR IGNORE INTO copy_source VALUES (?, ?, ?)",
            (source.name, source.kind, source.location),
        )
        self._kept.execute(
            "INSERT INTO copy_scope (source, key, followed) VALUES (?, ?, 1)"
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
        its_own = (scope.source, scope.key)
        rows = self._kept.execute(
            "DELETE FROM copy_document WHERE source = ? AND scope = ? RETURNING ref", its_own
        )
        refs = [ref for (ref,) in rows]
        self._kept.execute("DELETE FROM copy_scope WHERE source = ? AND key = ?", its_own)
        self._kept.execute(
            "DELETE FROM copy_source WHERE name = ?"
            " AND NOT EXISTS (SELECT 1 FROM copy_scope WHERE source = name)",
            (scope.source,),
        )
        return refs

    def forget_document(self, called: str) -> str:
        """Remove one document, and give its ref; a scope that still shows it brings it back."""
        ref = self.ref(called)
        self._kept.execute("DELETE FROM copy_document WHERE ref = ?", (ref,))
        return ref

    def source(self, name: str) -> Source | None:
        """Give the source that I call so."""
        row = self._kept.execute("SELECT * FROM copy_source WHERE name = ?", (name,)).fetchone()
        return None if row is None else Source(*row)

    def sources(self) -> list[Source]:
        """Give all that I follow something of, or followed."""
        return [Source(*row) for row in self._kept.execute("SELECT * FROM copy_source")]

    def ages(self, within: Collection[str] = ()) -> list[Age]:
        """Say how old each scope is, in the order of their names.

        `within` names those that are wanted, each by its own name or by that of its source.
        """
        rows = self._kept.execute(
            "SELECT s.source, s.key, s.followed, s.as_of, s.whole_from, s.broken, count(d.ref),"
            " count(d.gone)"
            " FROM copy_scope s"
            " LEFT JOIN copy_document d ON d.source = s.source AND d.scope = s.key"
            " GROUP BY s.source, s.key ORDER BY s.source, s.key"
        )
        ages = [
            Age(
                Scope(source, key),
                bool(followed),
                moments.read(as_of),
                moments.read(whole_from),
                broken,
                *documents,
            )
            for source, key, followed, as_of, whole_from, broken, *documents in rows
        ]
        _see_known(within, {name for age in ages for name in (str(age.scope), age.scope.source)})
        return [
            age for age in ages if not within or {str(age.scope), age.scope.source} & set(within)
        ]

    def begin(self, scope: Scope, now: datetime) -> Reading:
        """Begin to read a scope; this counts as broken off until it is known to have ended."""
        row = self._kept.execute(
            "SELECT number, as_of FROM copy_scope WHERE source = ? AND key = ? AND followed = 1",
            (scope.source, scope.key),
        ).fetchone()
        if row is None:
            message = f"{scope} is no longer followed, and was not read"
            raise OvertakenError(message)
        number, known = row
        source = self.source(scope.source)
        reading = Reading(scope, source, number, moments.read(known), now)
        self.break_off(reading, "it is being read now, or was stopped before its end")
        return reading

    def bring(self, reading: Reading, sent: Document) -> Document:
        """Take a document that a reading showed, and give it back as it is kept."""
        self._see_current(reading)
        document = self._keep(reading.scope, sent, reading.as_of)
        reading.came()
        return document

    def _keep(self, scope: Scope, sent: Document, at: datetime) -> Document:
        try:
            document = sent.as_seen()
        except TypeError:
            message = f"what came for {sent.ref} holds something else than text where text must be"
            raise RefusedError(message) from None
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
                moments.written(document.dated),
                json.dumps(document.facts),
                json.dumps([astuple(one) for one in document.mentions]),
                json.dumps(
                    [
                        (
                            part.text,
                            part.by and astuple(part.by),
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
        return document

    def show(self, reading: Reading, shown: Shown, made_by: str) -> None:
        """Take note of what a scope shows, and say which documents are to be read.

        These are new, or changed, or were made by another version of the reader. None that is
        shown is gone, but only those that are the same are known as of now.
        """
        self._see_current(reading)
        scope, known = reading.scope, reading.known
        reading.as_of = at = shown.as_of or reading.as_of
        if known is not None and at < known:
            message = (
                f"its source shows it as of {moments.told(at)}, and the copy already had it as of"
                f" {moments.told(known)}: see whether it was put back to an earlier state. To"
                f" take it as it is now, forget {scope} and follow it again"
            )
            raise RefusedError(message)
        rows = self._kept.execute(
            "SELECT ref, revision, made_by, scope FROM copy_document WHERE source = ?",
            (scope.source,),
        )
        held = {ref: row for ref, *row in rows if ref in shown.revisions}
        same = {
            ref
            for ref, (revision, by, _) in held.items()
            if (revision, by) == (shown.revisions[ref], made_by)
        }
        reading.shown, reading.whole_from = shown.revisions.keys(), shown.whole_from
        reading.moved = [ref for ref, (*_, stood) in held.items() if stood != scope.key]
        self._kept.executemany(
            "UPDATE copy_document SET scope = ?, gone = NULL WHERE ref = ?",
            [(scope.key, ref) for ref in shown.revisions],
        )
        self._kept.executemany(
            "UPDATE copy_document SET as_of = ? WHERE ref = ?",
            [(moments.written(at), ref) for ref in same],
        )
        # In another order each time: else those that never come would hide the same ones behind.
        reading.wanted = sorted(
            shown.revisions.keys() - same,
            key=lambda ref: hashlib.sha256(f"{at} {ref}".encode()).digest(),
        )

    def read_whole(self, reading: Reading) -> None:
        """End a reading that showed these documents and no other, if all that is new has come."""
        self._see_current(reading)
        reading.see_whole()
        at = moments.written(reading.as_of)
        absent = [(at, ref) for ref in self.refs(reading.scope) if ref not in reading.shown]
        # Another refresh may meanwhile have brought what this one could not know of.
        self._kept.executemany(
            "UPDATE copy_document SET gone = ?1 WHERE ref = ?2 AND as_of <= ?1", absent
        )
        self._kept.execute(
            "UPDATE copy_scope SET as_of = ?, whole_from = ?, broken = NULL WHERE number = ?",
            (at, moments.written(reading.whole_from), reading.number),
        )

    def break_off(self, reading: Reading, reason: str) -> None:
        """End a reading that failed; what it brought is kept, and the scope is no younger."""
        self._see_current(reading)
        self._kept.execute(
            "UPDATE copy_scope SET broken = ? WHERE number = ?",
            (seen.line(reason), reading.number),
        )

    def made_otherwise(self, source: str, made_by: str) -> list[tuple[str, bytes]]:
        """Give what was received for each document that another version of its reader made."""
        return self._kept.execute(
            "SELECT ref, received FROM copy_document"
            " WHERE source = ? AND made_by <> ? AND received IS NOT NULL",
            (source, made_by),
        ).fetchall()

    def make_again(self, sent: Document, received: bytes) -> None:
        """Take the same document as its reader now makes it of this; it is no younger for that."""
        held = self.open(sent.ref)
        if held.document.received != received:
            message = f"{sent.ref} was read anew meanwhile, and what came then is kept"
            raise RefusedError(message)
        document = self._keep(held.scope, sent, held.as_of)
        self._kept.execute(
            "UPDATE copy_document SET gone = ? WHERE ref = ?",
            (moments.written(held.gone), document.ref),
        )

    def has(self, ref: str) -> bool:
        """Say whether the copy has a document by this ref, gone from its source or not."""
        row = self._kept.execute("SELECT 1 FROM copy_document WHERE ref = ?", (ref,)).fetchone()
        return row is not None

    def ref(self, called: str) -> str:
        """Give the ref of a document called by its ref, its address, or as its source knows it."""
        known = self._kept.execute("SELECT ref FROM copy_document WHERE ref = ?", (called,))
        # An address may go on, after what stands for the document, with its title or a comment.
        address = re.split(r"[?#]", called)[0].rstrip("/") + "/"
        mine = [whole_name(one.name, called) for one in self.sources()]
        found = known.fetchall() or self._kept.execute(
            "SELECT ref FROM copy_document WHERE ref IN (SELECT value FROM json_each(?))"
            " OR instr(?, rtrim(address, '/') || '/') = 1 ORDER BY ref",
            (json.dumps(mine), address),
        )
        refs = [ref for (ref,) in found]
        if len(refs) == 1:
            return refs[0]
        if refs:
            message = f"{called} may be any of {', '.join(refs)}: name one of these."
            raise RefusedError(message)
        names = [row[0] for row in self._kept.execute("SELECT name FROM copy_source ORDER BY name")]
        message = (
            f"The copy holds no document {called}. A ref is the name of a source, a colon and what"
            " that source knows the document by, such as its number, and never its title, by which"
            f" `kb-mcp ask` finds one. The sources are {', '.join(names) or 'none yet'}."
        )
        raise RefusedError(message)

    def open(self, called: str) -> Held:
        """Give a document as the copy has it."""
        row = self._kept.execute(
            "SELECT ref, title, kind, revision, parts, above, address, dated, facts, mentions,"
            " received, made_by, source, scope, as_of, gone FROM copy_document WHERE ref = ?",
            (self.ref(called),),
        ).fetchone()
        document = Document(
            ref=row[0],
            title=row[1],
            kind=row[2],
            revision=row[3],
            parts=tuple(
                Part(text, Mention(*by) if by else None, moments.read(at))
                for text, by, at in json.loads(row[4])
            ),
            above=row[5],
            address=row[6],
            dated=moments.read(row[7]),
            facts=tuple((name, value) for name, value in json.loads(row[8])),
            mentions=tuple(Mention(*one) for one in json.loads(row[9])),
            received=row[10],
            made_by=row[11],
        )
        return Held(document, Scope(row[12], row[13]), moments.read(row[14]), moments.read(row[15]))

    def list(
        self,
        place: Collection[Scope] | str,
        among: Collection[str] | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> Listing:
        """Name the documents at the top of these scopes, or right below this one.

        With `among`, name those of them that stand there at any depth. A time goes by the date of
        each document.
        """
        if isinstance(place, str):
            where = "d.above = ?" if among is None else f"d.ref IN ({UNDER})"
            values = self.ref(place)
        else:
            where = "(d.source, d.scope) IN (SELECT value ->> 0, value ->> 1 FROM json_each(?))"
            if among is None:
                where += f" AND NOT EXISTS ({ABOVE})"
            values = json.dumps([(scope.source, scope.key) for scope in place])
        rows = self._kept.execute(
            "SELECT ref, dated, (SELECT count(*) FROM copy_document b WHERE b.above = d.ref)"  # noqa: S608
            f" FROM copy_document d WHERE {where} ORDER BY dated DESC, title, ref",
            (values,),
        )
        first, end = moments.written(since), moments.written(until)
        below, undated, later = {}, 0, 0
        for ref, dated, under in rows:
            if among is not None and ref not in among:
                continue
            if dated is None and (first or end):
                undated += 1
            elif end and dated >= end:
                later += 1
            elif not first or dated >= first:
                below[ref] = under
        return Listing(below, undated, later)

    def refs(self, scope: Scope) -> list[str]:
        """Give the refs of the documents that a scope showed at its last reading."""
        rows = self._kept.execute(
            "SELECT ref FROM copy_document WHERE source = ? AND scope = ? AND gone IS NULL",
            (scope.source, scope.key),
        )
        return [ref for (ref,) in rows]

    def place(self, said: str) -> Scope | str:
        """Give the scope that I call so, or the ref of the document.

        A colon tells the two apart: a ref and an address have one, and the name of no scope.
        """
        return self.ref(said) if ":" in said else self.scope(said)

    def scope(self, said: str) -> Scope:
        """Give the scope that I call so, such as wiki/ENG."""
        source, _, key = said.partition("/")
        self._known(Scope(source, key))
        return Scope(source, key)

    def _see_current(self, reading: Reading) -> None:
        """Refuse what a reading brings once I follow its scope no more, or it was read since."""
        row = self._kept.execute(
            "SELECT as_of, followed FROM copy_scope WHERE number = ?", (reading.number,)
        ).fetchone()
        if row is None:
            message = f"{reading.scope} was forgotten meanwhile, and nothing of it is kept"
            raise OvertakenError(message)
        as_of, followed = row
        if not followed:
            message = f"{reading.scope} is no longer followed, and was not read to its end"
            raise OvertakenError(message)
        known = moments.read(as_of)
        if known != reading.known and known > reading.as_of:
            message = f"{reading.scope} was read whole meanwhile, by another refresh"
            raise OvertakenError(message)

    def _known(self, scope: Scope) -> None:
        _see_known([str(scope)], {str(age.scope) for age in self.ages()})


def _see_known(asked: Collection[str], known: Collection[str]) -> None:
    """Refuse a name that is not among those known, and give these."""
    if unknown := sorted(set(asked).difference(known)):
        there = ", ".join(sorted(known)) or "nothing"
        message = f"The copy has no {', '.join(unknown)}; it has {there}."
        raise RefusedError(message)
