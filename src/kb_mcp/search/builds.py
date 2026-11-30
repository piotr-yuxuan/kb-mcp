"""Each write of the search index: a build, an update and a fill, each all or none.

A build writes a new file beside the index, renamed into place; ``update`` and ``fill``
take the ``SqliteIndex`` that they write, under its lock.
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import tempfile
import uuid
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from opentelemetry import trace

from kb_mcp.kernel.records import Outcome, Problem
from kb_mcp.mirror.conversions import damaged
from kb_mcp.mirror.markdown import FrontMatter, SourceFile
from kb_mcp.search.index import (
    BUILDING,
    CREATE,
    SCHEMA,
    WORDS,
    Chunk,
    DamagedIndexError,
    DuplicateDocumentError,
    Embedded,
    IndexCounts,
    Put,
    Skipped,
    UnavailableIndexError,
    moment,
    sources_digest,
    twin_key,
)
from kb_mcp.search.persons import JoinOutcome, PersonRow, aliases_digest, joined
from kb_mcp.search.reader import VALUES, SqliteIndex, awaiting, reading
from kb_mcp.search.vectors import as_bytes, lock_of, locked

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping

    import numpy as np
    from numpy.typing import NDArray

    from kb_mcp.search.index import Change


TRACER = trace.get_tracer(__name__)


# Why a file is skipped whose document's source and id an earlier file by path holds.
DUPLICATE = "another document has the same source and id"


# Who holds the lock of an index that an update waits for.
WRITER = "another kb-mcp index or kb-mcp embed"


# What a fill writes into its copy: a chunk, its section named by path and number, which
# the copy resolves to a rowid; or the removal of one.
FILL_ADD = """
INSERT INTO chunks (section, start, "end", key, vector)
SELECT s.rowid, :start, :end, :vector_key, :vector
FROM sections s JOIN documents d ON d.rowid = s.document
WHERE d.path = :path AND s.number = :number
"""


FILL_REMOVE = """
DELETE FROM chunks WHERE rowid IN (
  SELECT p.rowid FROM chunks p JOIN sections s ON s.rowid = p.section
  JOIN documents d ON d.rowid = s.document
  WHERE d.path = :path AND s.number = :number AND p.start = :start AND p."end" = :end
    AND p.key = :vector_key
)
"""


# The documents of the index in place, attached as ``old``, that an update would copy
# and whose source and id one of :keys, a JSON list of pairs, holds.
HOLDERS = """
SELECT path, source, id FROM old.documents
WHERE path NOT IN (SELECT value FROM json_each(:left))
  AND (source, id) IN (SELECT value ->> 0, value ->> 1 FROM json_each(:keys))
"""


# What an update copies from the index in place, attached as ``old``, which has this
# schema and ``WORDS``: every document but those of :left, with its labels, people,
# sections and chunks, their rowids kept, so that each chunk still names its section.
# Each row's person is joined again.
COPY = (
    """
    INSERT INTO main.documents SELECT * FROM old.documents
    WHERE path NOT IN (SELECT value FROM json_each(:left))
    """,
    """
    INSERT INTO main.labels SELECT * FROM old.labels
    WHERE document IN (SELECT rowid FROM main.documents)
    """,
    """
    INSERT INTO main.people (document, role, name, identity, at)
    SELECT document, role, name, identity, at FROM old.people
    WHERE document IN (SELECT rowid FROM main.documents)
    """,
    """
    INSERT INTO main.sections SELECT * FROM old.sections
    WHERE document IN (SELECT rowid FROM main.documents)
    """,
    """
    INSERT INTO main.chunks SELECT p.* FROM old.chunks p
    JOIN main.sections s ON s.rowid = p.section
    """,
)


# What the join reads: each row of people, with when its document was updated; and the
# documents that each document's summary links name in its source, by rowid. CROSS JOIN
# keeps SQLite's order, each document, its links, then the one linked by its source and
# id, so that the work grows with the links, not with the square of one source's
# documents.
PEOPLE_ROWS = """
SELECT p.rowid, p.document, p.role, p.name, p.identity, d.updated
FROM people p JOIN documents d ON d.rowid = p.document
"""


# Each document's place by its path's text, which numbers it for the join: ties go to the
# first row, and by rowid to whichever file was not edited last.
BY_PATH = "SELECT rowid, row_number() OVER (ORDER BY path), path FROM documents"


SUMMARY_LINKS = """
SELECT t.rowid, m.rowid
FROM documents t CROSS JOIN json_each(t.links) l CROSS JOIN documents m
WHERE json_extract(l.value, '$.relation') = 'summary'
  AND m.source = substr(l.value ->> '$.document', 1, instr(l.value ->> '$.document', ':') - 1)
  AND m.id = substr(l.value ->> '$.document', instr(l.value ->> '$.document', ':') + 1)
"""


class Writer:
    """Adds documents to an index being built."""

    def __init__(self, connection: sqlite3.Connection, embedded: Embedded | None = None) -> None:
        """Write through a connection whose schema is created; ``embedded`` names its model."""
        self._connection = connection
        self._next_section = 1
        self.embedded = embedded
        self.aliases = aliases_digest({})  # what the join read: no alias, yet
        self.sources = sources_digest({})  # what the sources' files said: none, yet
        self.build = uuid.uuid4().hex  # unlike any other build

    def add(self, put: Put) -> int:
        """Add a document and its sections; refuse a source and id held already.

        Return the rowid of its first section; the others follow it.
        """
        path, front, sections = put.path, put.front, put.sections
        values = {name: getattr(front, name) for name in FrontMatter.model_fields}
        values |= {
            "labels": json.dumps(front.labels, ensure_ascii=False),
            "people": json.dumps(
                [person.model_dump() for person in front.people], ensure_ascii=False, default=moment
            ),
            "links": json.dumps([link.model_dump() for link in front.links], ensure_ascii=False),
            "breadcrumb": json.dumps(front.breadcrumb, ensure_ascii=False),
            "created": moment(front.created),
            "updated": moment(front.updated),
            "path": path,
            "digest": put.digest,
            "length": sum(len(section.text) for section in sections),
            "first_section": self._next_section,
            "last_section": self._next_section + len(sections) - 1,
            "twin_key": twin_key(front.title, sections),
        }
        try:
            cursor = self._connection.execute(
                "INSERT INTO documents (path, digest, source, type, id, key, title, scope,"
                " status, subtype, labels, people, parent, links, created, updated, version,"
                " revision, url, breadcrumb, length, first_section, last_section, twin_key)"
                " VALUES (:path, :digest, :source, :type, :id, :key, :title, :scope, :status,"
                " :subtype, :labels, :people, :parent, :links, :created, :updated, :version,"
                " :revision, :url, :breadcrumb, :length, :first_section, :last_section,"
                " :twin_key)",
                values,
            )
        except sqlite3.IntegrityError:
            message = f"{path}: {DUPLICATE}"
            raise DuplicateDocumentError(message) from None
        document = cursor.lastrowid
        self._connection.executemany(
            "INSERT INTO labels (document, label) VALUES (?, ?)",
            [(document, label) for label in front.labels],
        )
        # One row per person and role, and a commenter's one per comment.
        self._connection.executemany(
            "INSERT INTO people (document, role, name, identity, at) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    document,
                    person.role,
                    person.name,
                    person.identity,
                    None if at is None else moment(at),
                )
                for person in front.people
                for at in person.at or (None,)
            ],
        )
        # The title, labels and breadcrumb go with the first section alone, so that FTS5,
        # which counts rows, counts a document's words once; the first section's heading,
        # when it is the title, is not counted again.
        about = (front.title, " ".join(front.labels), " / ".join(front.breadcrumb))
        rows = [
            (
                self._next_section + index,
                *(about if index == 0 else ("", "", "")),
                "" if index == 0 and section.heading == front.title else section.heading,
                section.body,
            )
            for index, section in enumerate(sections)
        ]
        self._connection.executemany(
            "INSERT INTO sections (rowid, document, number, start, head, title, labels,"
            " breadcrumb, heading, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (row[0], document, section.number, section.start, section.head, *row[1:])
                for row, section in zip(rows, sections, strict=True)
            ],
        )
        self._connection.executemany(
            "INSERT INTO section_words (rowid, title, labels, breadcrumb, heading, body)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        first = self._next_section
        self._next_section += len(sections)
        return first

    def describe(self, sources: Mapping[str, SourceFile]) -> None:
        """Hold what the sources' files of the mirror say: each type's roles, each scope's as-of.

        Called once a build; the build records their digest.
        """
        self.sources = sources_digest(sources)
        self._connection.executemany(
            "INSERT INTO types (source, type, roles) VALUES (?, ?, ?)",
            [
                (source, name, json.dumps(roles))
                for source, said in sources.items()
                for name, roles in said.roles.items()
            ],
        )
        self._connection.executemany(
            "INSERT INTO scopes (source, scope, as_of) VALUES (?, ?, ?)",
            [
                (source, scope, moment(at))
                for source, said in sources.items()
                for scope, at in said.as_of.items()
            ],
        )

    def add_chunks(self, chunks: Iterable[tuple[int, int, int, str, bytes]]) -> None:
        """Add chunks: each its section's rowid, its range in the body, its vector.

        Each vector comes with its key in the vector cache, which only pruning reads.
        """
        self._connection.executemany(
            'INSERT INTO chunks (section, start, "end", key, vector) VALUES (?, ?, ?, ?, ?)',
            chunks,
        )

    def skip(self, skipped: Skipped) -> None:
        """Record a file of the mirror that could not be indexed, with its digest and why."""
        self._connection.execute(
            "INSERT INTO skipped (path, digest, reason) VALUES (?, ?, ?)",
            (skipped.path, skipped.digest, skipped.reason),
        )

    @TRACER.start_as_current_span("index.join")
    def join(self, aliases: Mapping[str, str]) -> JoinOutcome:
        """Join the people of the documents added into persons, as ``people.joined`` rules.

        Call once the last document is added. ``aliases`` gives each alias's name and
        value, as the alias file's reader checks them. Documents go to the join by the
        order of their paths, so that its ties go as in a whole build, whichever file was
        edited last. Give back how many persons there
        are, and what the join left apart: the names that could be several persons, the
        aliases that changed nothing and, by path, the summaries that it drops; each row's
        person stays here.
        """
        self.aliases = aliases_digest(aliases)
        numbered = self._connection.execute(BY_PATH).fetchall()
        places = {rowid: place for rowid, place, _ in numbered}
        rows = {
            rowid: PersonRow(
                document=places[document],
                role=role,
                name=name,
                identity=identity,
                updated=datetime.fromisoformat(updated),
            )
            for rowid, document, role, name, identity, updated in self._connection.execute(
                PEOPLE_ROWS
            )
        }
        summaries: dict[int, set[int]] = {}
        for document, summary in self._connection.execute(SUMMARY_LINKS):
            summaries.setdefault(places[document], set()).add(places[summary])
        found = joined(rows.values(), summaries, aliases)
        self._connection.executemany(
            "UPDATE people SET person = ? WHERE rowid = ?",
            [(found.of[row], rowid) for rowid, row in rows.items()],
        )
        self._connection.executemany(
            "INSERT INTO persons (id, name) VALUES (?, ?)",
            [(person.id, person.name) for person in found.persons],
        )
        self._connection.executemany(
            "INSERT INTO person_names (person, name, key, joined) VALUES (?, ?, ?, ?)",
            [
                (person.id, spelling.name, spelling.name_key, spelling.how)
                for person in found.persons
                for spelling in person.spellings
            ],
        )
        return JoinOutcome(
            count=len(found.persons),
            ambiguous=found.ambiguous,
            unused=found.unused,
            chained=tuple(sorted(path for _, place, path in numbered if place in found.chained)),
        )

    def update(self, change: Change, index: Path) -> Outcome[IndexCounts]:
        """Write a change into this new index of ``index``, copying from the one in place.

        Unless the change is whole, every document of the index in place is copied but
        those that the change removes, puts or skips, and one whose source and id a file
        put earlier by the parts of its path holds, which is skipped. The documents put are
        added in that order, so that of two of one source and id the first is held, and
        their sections are numbered after the largest copied. Persons are joined last, over
        every document. Its problems are every file that the index lacks, by path: a file
        skipped, a put whose source and id an earlier file by path holds, and a copied
        document so pushed out.
        """
        connection = self._connection
        puts = sorted(change.put, key=lambda put: PurePosixPath(put.path))
        left = {
            *change.removed,
            *(put.path for put in puts),
            *(each.path for each in change.skipped),
        }
        skipped = list(change.skipped)
        held: dict[str, str] = {}  # each document of the index in place, and its digest
        if not change.whole:
            connection.execute("ATTACH DATABASE ? AS old", (f"{index.as_uri()}?mode=ro",))
            held = dict(connection.execute("SELECT path, digest FROM old.documents"))
            keys = json.dumps([[put.front.source, put.front.id] for put in puts])
            parameters = {"keys": keys, "left": json.dumps(sorted(left))}
            holders = {(row[1], row[2]): row[0] for row in connection.execute(HOLDERS, parameters)}
            for put in puts:
                holder = holders.pop((put.front.source, put.front.id), None)
                if holder is not None and PurePosixPath(put.path) < PurePosixPath(holder):
                    left.add(holder)
                    skipped.append(Skipped(path=holder, digest=held[holder], reason=DUPLICATE))
            for statement in COPY:
                connection.execute(statement, {"left": json.dumps(sorted(left))})
            connection.execute("INSERT INTO section_words (section_words) VALUES ('rebuild')")
            self._next_section += (
                connection.execute("SELECT max(rowid) FROM sections").fetchone()[0] or 0
            )
        copied = connection.execute("SELECT count(*) FROM documents").fetchone()[0]
        taken: set[str] = set()
        for put in puts:
            try:
                self.add(put)
            except DuplicateDocumentError:
                skipped.append(Skipped(path=put.path, digest=put.digest, reason=DUPLICATE))
            else:
                taken.add(put.path)
        for each in skipped:
            self.skip(each)
        self.describe(change.sources)
        persons = self.join(change.aliases)
        replaced = len(taken & held.keys())
        wanting = None if self.embedded is None else awaiting(connection, self.embedded.chunking)
        counts = IndexCounts(
            index=index,
            types=Counter(dict(connection.execute(VALUES["type"]).fetchall())),
            sections=connection.execute("SELECT count(*) FROM sections").fetchone()[0],
            persons=persons,
            copied=copied,
            added=len(taken) - replaced,
            replaced=replaced,
            removed=len(held) - copied - replaced,
            awaiting=wanting,
        )
        lacks = sorted(skipped, key=lambda each: each.path)
        return Outcome.of(counts, (Problem(where=each.path, reason=each.reason) for each in lacks))


@contextmanager
def aside(path: Path) -> Iterator[Path]:
    """Give a new, empty file beside ``path``, which replaces it once the block ends.

    On any failure the file at ``path`` stays, and the new file is removed. Its name
    begins with BUILDING, which readers and the prune skip.
    """
    descriptor, name = tempfile.mkstemp(prefix=BUILDING, suffix=".sqlite", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        yield temporary
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


@contextmanager
def building(path: Path, built_at: datetime, embedded: Embedded | None = None) -> Iterator[Writer]:
    """Build a new index at ``path``, in one transaction, into a file beside it.

    ``embedded`` names the model of its chunks' vectors, if any. On any failure the
    index already at ``path`` stays.
    """
    with aside(path) as temporary:
        # By its address, so that an update can attach the index in place read-only.
        connection = sqlite3.connect(temporary.as_uri(), autocommit=False, uri=True)
        try:
            connection.executescript(CREATE)
            writer = Writer(connection, embedded)
            yield writer
            connection.execute("INSERT INTO section_words (section_words) VALUES ('optimize')")
            skipped = connection.execute("SELECT count(*) FROM skipped").fetchone()[0]
            connection.executemany(
                "INSERT INTO meta (name, value) VALUES (?, ?)",
                [
                    ("schema", SCHEMA),
                    ("built_at", moment(built_at)),
                    ("skipped", str(skipped)),
                    ("words", WORDS),
                    ("aliases", writer.aliases),
                    ("sources", writer.sources),
                    ("build", writer.build),
                    ("model", embedded.model if embedded else ""),
                    ("fingerprint", embedded.fingerprint if embedded else ""),
                    ("dimensions", str(embedded.dimensions) if embedded else ""),
                    ("chunking", embedded.chunking if embedded else ""),
                ],
            )
            connection.commit()
        finally:
            connection.close()


def update(
    index: SqliteIndex, change: Change, expected_build: str | None
) -> Outcome[IndexCounts] | None:
    """Change the index, all of it or none; give what it did, or None if it changed meanwhile.

    Unless the change is whole, the index must still be the build ``expected_build``
    read. A document replaced or removed takes its chunks with it; each copied keeps
    its own. Of two documents of one source and id, the first by the parts of its path
    is held, and the other skipped. A new file, renamed into place: its lock, beside
    it, is held exclusive from the check of the build until the rename. Raises
    DamagedIndexError when a table of the index in place cannot be read, and
    TimeoutError when another run's change holds the index too long. A failure leaves
    the index in place.
    """
    lock = lock_of(index.path)
    with locked(lock, fcntl.LOCK_EX, "index.lock_wait", WRITER):
        embedded = None
        if not change.whole:
            try:
                with reading(index.path) as reader:
                    if reader.build() != expected_build:
                        return None
                    embedded = reader.embedded()
            except UnavailableIndexError:
                return None
        try:
            with building(index.path, change.built_at, embedded) as writer:
                updated = writer.update(change, index.path)
        except sqlite3.DatabaseError as error:
            # A whole update reads no index in place: its error is its own.
            if change.whole or not damaged(error):
                raise
            message = f"{index.path} is damaged ({error}): it is rebuilt whole"
            raise DamagedIndexError(message) from None
        return updated


def fill(
    index: SqliteIndex,
    expected_build: str,
    model: Embedded,
    add: Mapping[Chunk, NDArray[np.float32]],
    remove: Collection[Chunk],
) -> str | None:
    """Add chunks with their vectors and remove others, all or none, naming the model.

    Give the new build, or None when the index is no longer the build
    ``expected_build`` read. Each chunk names its section by its document's path and
    number; one that names none is a defect, and raises ValueError. Raises
    DamagedIndexError and TimeoutError as ``update`` does. In a copy, renamed into
    place, under its lock, as an update: the copy removes and adds the chunks, each
    resolving its section to a rowid, and names the model and a new build; the index's
    time stays its update's.
    """
    lock = lock_of(index.path)
    with locked(lock, fcntl.LOCK_EX, "index.lock_wait", WRITER):
        try:
            with reading(index.path) as reader:
                if reader.build() != expected_build:
                    return None
        except UnavailableIndexError:
            return None
        build = uuid.uuid4().hex
        source = f"{index.path.as_uri()}?mode=ro"
        try:
            with (
                aside(index.path) as temporary,
                closing(sqlite3.connect(source, uri=True)) as old,
                closing(sqlite3.connect(temporary)) as copy,
            ):
                old.backup(copy)
                removed = copy.executemany(
                    FILL_REMOVE, [chunk.model_dump() for chunk in remove]
                ).rowcount
                added = copy.executemany(
                    FILL_ADD,
                    [
                        chunk.model_dump() | {"vector": as_bytes(vector)}
                        for chunk, vector in add.items()
                    ],
                ).rowcount
                if (removed, added) != (len(remove), len(add)):
                    message = f"{index.path}: a chunk names a section that the index lacks"
                    raise ValueError(message)
                copy.executemany(
                    "UPDATE meta SET value = ? WHERE name = ?",
                    [
                        (model.model, "model"),
                        (model.fingerprint, "fingerprint"),
                        (str(model.dimensions), "dimensions"),
                        (model.chunking, "chunking"),
                        (build, "build"),
                    ],
                )
                copy.commit()
        except sqlite3.DatabaseError as error:
            if not damaged(error):
                raise
            message = f"{index.path} is damaged ({error}): rebuild it with `kb-mcp index --rebuild`"
            raise DamagedIndexError(message) from None
        return build
