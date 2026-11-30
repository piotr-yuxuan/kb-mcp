"""The search index read: one SQLite file with FTS5, and its queries.

``SqliteIndex`` is one file, the one index: callers type against it and its ``Reader``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, cast

import numpy as np

from kb_mcp.kernel.names import CHUNKINGS
from kb_mcp.mirror.conversions import damaged
from kb_mcp.search.index import (
    CHUNKERS,
    LAYOUT,
    SCHEMA,
    Chunk,
    ChunkVectors,
    DamagedIndexError,
    Embedded,
    Filters,
    Held,
    IndexedDocument,
    IndexStatus,
    Passage,
    PersonCounts,
    Put,
    Score,
    Skipped,
    UnavailableIndexError,
    indexed_document,
    moment,
    sections,
)
from kb_mcp.search.persons import Activity, Person, Spelling

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator
    from pathlib import Path

    from numpy.typing import NDArray

    from kb_mcp.kernel.names import Chunking
    from kb_mcp.search.index import Matched, Sort


COLUMNS = ("title", "labels", "breadcrumb", "heading", "body")


# Weights of bm25 per full-text column, to score documents, then to find the best
# section of one, by its own words alone.
WEIGHTS = dict(zip(COLUMNS, (10.0, 3.0, 2.0, 5.0, 1.0), strict=True))


SECTION_WEIGHTS = dict(zip(COLUMNS, (0.0, 0.0, 0.0, 5.0, 1.0), strict=True))


# The best documents that one expression scores, after filters.
PER_EXPRESSION = 5000


SNIPPET_TOKENS = 24


# The documents that pass a search's filters, as a JSON list of rowids. A scope is given
# whole, or by its key alone, which matches it in every scope type. A person is given by
# their id, in any role or in the role of the filter.
KEPT = """
SELECT json_group_array(d.rowid) FROM documents d
WHERE (:source IS NULL OR d.source = :source)
  AND (:scope IS NULL OR :scope IN (d.scope, substr(d.scope, instr(d.scope, ':') + 1)))
  AND (:status IS NULL OR d.status = :status)
  AND (:label IS NULL
       OR EXISTS (SELECT 1 FROM labels l WHERE l.document = d.rowid AND l.label = :label))
  AND (:subtype IS NULL OR d.subtype = :subtype)
  AND (:person IS NULL OR d.rowid IN (SELECT p.document FROM people p WHERE p.person = :person))
  AND (:author IS NULL OR d.rowid IN
       (SELECT p.document FROM people p WHERE p.role = 'author' AND p.person = :author))
  AND (:creator IS NULL OR d.rowid IN
       (SELECT p.document FROM people p WHERE p.role = 'creator' AND p.person = :creator))
  AND (:assignee IS NULL OR d.rowid IN
       (SELECT p.document FROM people p WHERE p.role = 'assignee' AND p.person = :assignee))
  AND (:participant IS NULL OR d.rowid IN
       (SELECT p.document FROM people p
        WHERE p.role = 'participant' AND p.person = :participant))
  AND (:updated_after IS NULL OR d.updated >= :updated_after)
  AND (:updated_before IS NULL OR d.updated < :updated_before)
  AND (:created_after IS NULL OR d.created >= :created_after)
  AND (:created_before IS NULL OR d.created < :created_before)
  AND ((:commenter IS NULL AND :commented_after IS NULL AND :commented_before IS NULL)
       OR d.rowid IN (
         SELECT p.document FROM people p WHERE p.role = 'commenter'
           AND (:commenter IS NULL OR p.person = :commenter)
           AND (:commented_after IS NULL OR p.at >= :commented_after)
           AND (:commented_before IS NULL OR p.at < :commented_before)))
"""


# bm25 cannot be grouped where it is computed, hence the materialised subquery.
SCORES = """
WITH matched AS MATERIALIZED (
  SELECT rowid AS section,
         -bm25(section_words, :title, :labels, :breadcrumb, :heading, :body) AS relevance
  FROM section_words WHERE section_words MATCH :expression
)
SELECT d.path, d.updated, d.created, max(m.relevance) AS relevance
FROM matched m JOIN sections s ON s.rowid = m.section JOIN documents d ON d.rowid = s.document
WHERE :kept IS NULL OR d.rowid IN (SELECT value FROM json_each(:kept))
GROUP BY d.rowid ORDER BY relevance DESC, d.path LIMIT :limit
"""


PASSAGE = """
SELECT s.number, s.heading, snippet(section_words, 4, '', '', '…', :tokens) AS snippet
FROM section_words JOIN sections s ON s.rowid = section_words.rowid
WHERE section_words MATCH :match
  AND section_words.rowid BETWEEN (SELECT first_section FROM documents WHERE path = :path)
                       AND (SELECT last_section FROM documents WHERE path = :path)
ORDER BY bm25(section_words, :title, :labels, :breadcrumb, :heading, :body), s.number LIMIT 1
"""


# The documents of some paths and refs: each ref a key or id, alone or after its source,
# looked up by key and by id apart, so that each uses its index.
ENTRIES = """
WITH refs AS (
  SELECT CASE WHEN instr(value, ':') THEN substr(value, 1, instr(value, ':') - 1) END AS source,
         substr(value, instr(value, ':') + 1) AS local
  FROM json_each(:refs)
),
named AS (
  SELECT e.rowid FROM refs r JOIN documents e ON e.key = r.local
  WHERE r.source IS NULL OR e.source = r.source
  UNION
  SELECT e.rowid FROM refs r JOIN documents e ON e.id = r.local
  WHERE r.source IS NULL OR e.source = r.source
)
SELECT d.* FROM typed d
WHERE (d.path IN (SELECT value FROM json_each(:paths)) OR d.rowid IN named)
  AND (:kept IS NULL OR d.rowid IN (SELECT value FROM json_each(:kept)))
ORDER BY d.path
"""


RECENT = """
SELECT d.* FROM typed d
WHERE (:kept IS NULL OR d.rowid IN (SELECT value FROM json_each(:kept)))
  AND d.last_section >= d.first_section
ORDER BY CASE WHEN :by = 'created' THEN d.created ELSE d.updated END DESC, d.updated DESC, d.path
LIMIT :limit OFFSET :offset
"""


COUNT = """
SELECT count(*) FROM documents d
WHERE (:kept IS NULL OR d.rowid IN (SELECT value FROM json_each(:kept)))
  AND d.last_section >= d.first_section
"""


LISTING = """
SELECT d.* FROM typed d
WHERE :kept IS NULL OR d.rowid IN (SELECT value FROM json_each(:kept))
ORDER BY d.path
"""


# What settles a ranking of some paths: their twin keys, where the index holds them, and
# their statuses.
SETTLING = "SELECT * FROM documents WHERE path IN (SELECT value FROM json_each(:paths))"


BOUNDS = """
SELECT s.start, coalesce(lead(s.start) OVER (ORDER BY s.number), d.length) AS end
FROM sections s JOIN documents d ON d.rowid = s.document
WHERE d.path = :path
ORDER BY s.number
"""


# Every chunk, where it is, with the columns asked: by what no rowid changes, so that an
# updated index and a whole build give one matrix. What a search reads, and what
# ``embed`` compares.
CHUNKS = """
SELECT d.path, s.number, p.start, p."end", {columns}
FROM chunks p JOIN sections s ON s.rowid = p.section JOIN documents d ON d.rowid = s.document
ORDER BY d.path, s.number, p.start
"""


# Each section's heading line and body, which give a document's body back in order.
BODIES = """
SELECT d.path, s.head || s.body FROM sections s JOIN documents d ON d.rowid = s.document
ORDER BY d.path, s.number
"""


TEXT = """
SELECT s.start, s.head || s.body AS text FROM sections s JOIN documents d ON d.rowid = s.document
WHERE d.path = :path AND s.start < :end AND s.start + length(s.head) + length(s.body) > :start
ORDER BY s.number
"""


# What ``reading`` checks before it reads an index.
META = "SELECT name, value FROM meta WHERE name IN ('schema', 'chunking')"


# The documents that hold a section but no chunk: those that may await their vectors.
UNFILLED = """
SELECT d.* FROM typed d
WHERE d.last_section >= d.first_section
  AND d.rowid NOT IN (SELECT s.document FROM chunks p JOIN sections s ON s.rowid = p.section)
"""


# A document's body, as its sections' heading lines and bodies give it back in order.
BODY = "SELECT head || body FROM sections WHERE document = ? ORDER BY number"


# A person's documents per role, then per source with the newest update, the most first.
PERSON_ROLES = """
SELECT role, count(DISTINCT document) FROM people WHERE person = :person
GROUP BY 1 ORDER BY 2 DESC, 1
"""


PERSON_SOURCES = """
SELECT d.source, count(DISTINCT d.rowid), max(d.updated)
FROM people p JOIN documents d ON d.rowid = p.document WHERE p.person = :person
GROUP BY 1 ORDER BY 2 DESC, 1
"""


# A person's roles on each of some documents: the rows of each, a commenter's one per
# comment, and the time of the last comment.
PERSON_HELD = """
SELECT d.path, p.role, count(*), max(p.at)
FROM people p JOIN documents d ON d.rowid = p.document
WHERE p.person = :person AND d.path IN (SELECT value FROM json_each(:paths))
GROUP BY 1, 2 ORDER BY 1, 2
"""


# What status says of persons: how many, by name alone, of no identity, in more than one
# source; and each name that the identities of two persons or more write, however they
# joined, with the persons holding its key.
PERSON_COUNTS = """
SELECT count(*), count(*) FILTER (WHERE id NOT IN
  (SELECT person FROM people WHERE identity IS NOT NULL))
FROM persons
"""


ACROSS = """
SELECT count(*) FROM (
  SELECT p.person FROM people p JOIN documents d ON d.rowid = p.document
  GROUP BY p.person HAVING count(DISTINCT d.source) > 1
)
"""


SHARED = """
SELECT min(n.name), (SELECT count(DISTINCT m.person) FROM person_names m WHERE m.key = n.key)
FROM person_names n
WHERE EXISTS (
  SELECT 1 FROM people p
  WHERE p.person = n.person AND p.name = n.name AND p.identity IS NOT NULL
)
GROUP BY n.key HAVING count(DISTINCT n.person) > 1
ORDER BY 2 DESC, 1
"""


# What status says of scopes: each one's as-of time, the earliest of the sources that
# hold it, and none when one of its documents' sources knows none.
SCOPE_AS_OF = """
SELECT scope, min(as_of) FROM typed GROUP BY scope HAVING count(as_of) = count(*)
"""


# Each value that a filter can take, with how many documents have it, the most used first.
VALUES = {
    "source": "SELECT source, count(*) FROM documents GROUP BY 1 ORDER BY 2 DESC, 1",
    "scope": "SELECT scope, count(*) FROM documents GROUP BY 1 ORDER BY 2 DESC, 1",
    "scope key": "SELECT substr(scope, instr(scope, ':') + 1), count(*) FROM documents"
    " GROUP BY 1 ORDER BY 2 DESC, 1",
    "status": "SELECT status, count(*) FROM documents GROUP BY 1 ORDER BY 2 DESC, 1",
    "label": "SELECT label, count(*) FROM labels GROUP BY 1 ORDER BY 2 DESC, 1",
    "subtype": "SELECT subtype, count(*) FROM documents WHERE subtype IS NOT NULL"
    " GROUP BY 1 ORDER BY 2 DESC, 1",
    # By the documents other than transcripts first, as participant's below.
    "person": "SELECT p.name, count(DISTINCT p.document) FROM people p"
    " JOIN documents d ON d.rowid = p.document"
    " GROUP BY 1 ORDER BY count(DISTINCT p.document) FILTER (WHERE d.type <> 'transcript') DESC,"
    " 2 DESC, 1",
    "author": "SELECT name, count(DISTINCT document) FROM people WHERE role = 'author'"
    " GROUP BY 1 ORDER BY 2 DESC, 1",
    "creator": "SELECT name, count(DISTINCT document) FROM people WHERE role = 'creator'"
    " GROUP BY 1 ORDER BY 2 DESC, 1",
    "assignee": "SELECT name, count(DISTINCT document) FROM people WHERE role = 'assignee'"
    " GROUP BY 1 ORDER BY 2 DESC, 1",
    "commenter": "SELECT name, count(DISTINCT document) FROM people WHERE role = 'commenter'"
    " GROUP BY 1 ORDER BY 2 DESC, 1",
    # By the meetings naming them first: a transcript's speakers You and Unverified, the
    # caption tool's, would otherwise lead.
    "participant": "SELECT p.name, count(DISTINCT p.document) FROM people p"
    " JOIN documents d ON d.rowid = p.document WHERE p.role = 'participant'"
    " GROUP BY 1 ORDER BY count(DISTINCT p.document) FILTER (WHERE d.type = 'meeting') DESC,"
    " 2 DESC, 1",
    "type": "SELECT type, count(*) FROM documents GROUP BY 1 ORDER BY 2 DESC, 1",
}


def awaiting(connection: sqlite3.Connection, chunking: Chunking) -> int:
    """Count the documents that hold no chunk and want one, as ``chunking`` cuts them.

    One whose body gives no text to embed by that chunking, such as a page of a title
    alone cut by sections, or of white space alone, wants none, and never awaits.
    """
    rows = connection.cursor()
    rows.row_factory = sqlite3.Row
    wanting = 0
    for row in rows.execute(UNFILLED).fetchall():
        body = "".join(text for (text,) in connection.execute(BODY, (row["rowid"],)))
        wanting += bool(CHUNKERS[chunking].cut(indexed_document(row).front, sections(body)))
    return wanting


class Reader:
    """One use's reads of an open index: its documents, its chunks and their vectors.

    A document is named by its path. Its body is the text after its front matter, cut
    into sections as ``search.sections`` cuts it, numbered from 1. An expression is what
    ``search.quote`` writes, and a match such expressions joined with OR. A list is
    bounded by a limit, or else by what one scope or filter holds.
    """

    def __init__(
        self, connection: sqlite3.Connection, searched: Callable[[Reader], ChunkVectors]
    ) -> None:
        """Read through an open, read-only connection; ``searched`` gives what meaning searches."""
        self._connection = connection
        self._searched = searched
        self._kept: dict[Filters, str | None] = {}

    def kept(self, filters: Filters) -> str | None:
        """Name the documents that pass the filters, or None when nothing is filtered."""
        if filters == Filters():
            return None
        if filters not in self._kept:
            parameters = {
                name: moment(value) if isinstance(value, datetime) else value
                for name, value in filters.model_dump().items()
            }
            self._kept[filters] = self._connection.execute(KEPT, parameters).fetchone()[0]
        return self._kept[filters]

    def scores(
        self, expression: str, filters: Filters, *, every: bool = False
    ) -> tuple[dict[str, Score], bool]:
        """Score each document passing the filters by its best section for one expression.

        Only the PER_EXPRESSION best documents are kept, unless ``every`` is asked; the
        flag says whether every document that matches is there.
        """
        parameters = {
            **WEIGHTS,
            "expression": expression,
            "kept": self.kept(filters),
            "limit": -1 if every else PER_EXPRESSION,  # SQLite reads -1 as no limit
        }
        found = {
            row["path"]: Score(
                relevance=row["relevance"],
                updated=datetime.fromisoformat(row["updated"]),
                created=datetime.fromisoformat(row["created"]),
            )
            for row in self._connection.execute(SCORES, parameters)
        }
        return found, every or len(found) < PER_EXPRESSION

    def snippet(self, path: str, match: str) -> Passage | None:
        """Find the section of a document that best matches, with a snippet of its body.

        Sections are judged by their heading and body alone: a match on the title alone
        gives the first section. None when the document does not match.
        """
        parameters = {**SECTION_WEIGHTS, "match": match, "path": path, "tokens": SNIPPET_TOKENS}
        row = self._connection.execute(PASSAGE, parameters).fetchone()
        return (
            None
            if row is None
            else Passage(number=row["number"], heading=row["heading"], text=row["snippet"])
        )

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
        parameters = {
            "paths": json.dumps(list(paths)),
            "refs": json.dumps(list(refs)),
            "kept": self.kept(filters or Filters()),
        }
        return [indexed_document(row) for row in self._connection.execute(ENTRIES, parameters)]

    def recent(
        self, filters: Filters, by: Sort, offset: int, limit: int
    ) -> tuple[int, list[IndexedDocument]]:
        """Count the documents that pass the filters, and list a page of them, newest first.

        Newest by created date, or else by update; ties go to the newest update, then the
        path. A document of no section, a container, is never one of them.
        """
        kept = self.kept(filters)
        total = self._connection.execute(COUNT, {"kept": kept}).fetchone()[0]
        parameters = {"kept": kept, "by": by, "offset": offset, "limit": limit}
        return total, [
            indexed_document(row) for row in self._connection.execute(RECENT, parameters)
        ]

    def listing(self, filters: Filters) -> list[IndexedDocument]:
        """List every document that passes the filters, such as those of one scope, by path."""
        rows = self._connection.execute(LISTING, {"kept": self.kept(filters)})
        return [indexed_document(row) for row in rows]

    def settling(self, paths: Iterable[str]) -> tuple[dict[str, str], set[str]]:
        """Give, of these documents, what settles their ranking: their twins and the archived.

        Each path whose twin key (``search.twin_key``) another of them holds, with that
        key; then the paths whose status is archived, without regard to case. An index
        built before twin keys gives no key.
        """
        rows = self._connection.execute(SETTLING, {"paths": json.dumps(list(paths))}).fetchall()
        keys = {row["path"]: dict(row).get("twin_key") for row in rows}
        held = Counter(keys.values())
        archived = {row["path"] for row in rows if row["status"].casefold() == "archived"}
        return {path: key for path, key in keys.items() if key and held[key] > 1}, archived

    def bounds(self, path: str) -> list[tuple[int, int]]:
        """Give where each section of a document starts and ends in its body, in order."""
        rows = self._connection.execute(BOUNDS, {"path": path})
        return [(row["start"], row["end"]) for row in rows]

    def text(self, path: str, start: int, end: int) -> str:
        """Give the characters of a document's body from ``start`` to ``end``."""
        parameters = {"path": path, "start": start, "end": end}
        rows = self._connection.execute(TEXT, parameters).fetchall()
        if not rows:
            return ""
        joined = "".join(row["text"] for row in rows)
        first = rows[0]["start"]
        return joined[start - first : end - first]

    def values(self, name: str) -> list[tuple[str, int]]:
        """Give each value that a filter or count can take, the most used first."""
        return [(row[0], row[1]) for row in self._connection.execute(VALUES[name])]

    def persons(
        self, key: str, joined: str | None = None, *, identified: bool = False
    ) -> list[str]:
        """Give the ids of the persons with a name of this key, as ``name_key`` gives it, sorted.

        ``joined``, if given, keeps the names that joined so, such as ``people.BY_IDENTITY``;
        ``identified`` keeps those that a mention with an identity writes, however it joined.
        """
        rows = self._connection.execute(
            "SELECT DISTINCT person FROM person_names n"
            " WHERE key = :key AND (:joined IS NULL OR joined = :joined)"
            " AND (NOT :identified OR EXISTS (SELECT 1 FROM people p WHERE p.person = n.person"
            " AND p.name = n.name AND p.identity IS NOT NULL)) ORDER BY person",
            {"key": key, "joined": joined, "identified": identified},
        )
        return [row[0] for row in rows]

    def person(self, person: str) -> Activity | None:
        """Give the person of this id, with their documents by role and by source; else None.

        Their spellings in the order that ``people.Person`` has them.
        """
        found = self._connection.execute("SELECT name FROM persons WHERE id = ?", (person,))
        name = found.fetchone()
        if name is None:
            return None
        rows = self._connection.execute(
            "SELECT name, key, joined FROM person_names WHERE person = ?"
            " ORDER BY name, key, joined",
            (person,),
        )
        spellings = tuple(Spelling(name=name, name_key=key, how=how) for name, key, how in rows)
        roles = self._connection.execute(PERSON_ROLES, {"person": person})
        sources = self._connection.execute(PERSON_SOURCES, {"person": person}).fetchall()
        return Activity(
            person=Person(id=person, name=name[0], spellings=spellings),
            roles={row[0]: row[1] for row in roles},
            sources={row[0]: row[1] for row in sources},
            last=max(datetime.fromisoformat(row[2]) for row in sources),
        )

    def roles(
        self, person: str, paths: Iterable[str]
    ) -> dict[str, list[tuple[str, int, datetime | None]]]:
        """Give a person's roles on each of these documents where they hold one, by path.

        Each role with the count of its rows, a commenter's being their comments, and the
        time of the last comment, None for any other role.
        """
        parameters = {"person": person, "paths": json.dumps(list(paths))}
        held: dict[str, list[tuple[str, int, datetime | None]]] = {}
        for path, role, count, at in self._connection.execute(PERSON_HELD, parameters):
            last = None if at is None else datetime.fromisoformat(at)
            held.setdefault(path, []).append((role, count, last))
        return held

    def held(self) -> Held:
        """Say what the index holds of the mirror's files, by path, and what wrote it.

        One built before plan 035 records no ``words``, nor its files' digests: an update
        keeps nothing of it. A table of it that cannot be read raises DamagedIndexError
        through ``SqliteIndex.reading``.
        """
        meta = dict(self._connection.execute("SELECT name, value FROM meta").fetchall())
        if "words" not in meta:
            return Held(
                build=meta["build"],
                words=None,
                aliases=None,
                sources=None,
                documents={},
                skipped={},
                typed={},
                containers=frozenset(),
            )
        documents = self._connection.execute(
            "SELECT path, digest, source, type, last_section < first_section FROM documents"
        ).fetchall()
        skipped = self._connection.execute("SELECT path, digest, reason FROM skipped")
        return Held(
            build=meta["build"],
            words=meta["words"],
            aliases=meta["aliases"],
            sources=meta["sources"],
            documents={path: digest for path, digest, *_ in documents},
            skipped={
                path: Skipped(path=path, digest=digest, reason=reason)
                for path, digest, reason in skipped
            },
            typed={path: (source, kind) for path, _, source, kind, _ in documents},
            containers=frozenset(path for path, *_, bare in documents if bare),
        )

    def documents(self) -> list[Put]:
        """Give every document as put, its digest, front matter and body's sections, by path.

        The body is each section's heading line and body, in order, which give it back, cut
        again by ``sections``.
        """
        bodies: dict[str, list[str]] = {}
        for path, text in self._connection.execute(BODIES):
            bodies.setdefault(path, []).append(text)
        rows = self._connection.execute("SELECT * FROM typed ORDER BY path")
        return [
            Put(
                path=row["path"],
                digest=row["digest"],
                front=indexed_document(row).front,
                sections=tuple(sections("".join(bodies.get(row["path"], ())))),
            )
            for row in rows
        ]

    def built_at(self) -> datetime:
        """Say when the index was built."""
        row = self._connection.execute("SELECT value FROM meta WHERE name = 'built_at'").fetchone()
        return datetime.fromisoformat(row[0])

    def build(self) -> str:
        """Name this build of the index, unlike any other, even one of the same second."""
        row = self._connection.execute("SELECT value FROM meta WHERE name = 'build'").fetchone()
        return row[0]

    def embedded(self) -> Embedded | None:
        """Name the model of the index's vectors, or None when it was built without one."""
        meta = dict(self._connection.execute("SELECT name, value FROM meta").fetchall())
        if not meta["model"]:
            return None
        # Indexes of 011 and 018 have no chunking: their chunks were cut by sections.
        chunking = cast("Chunking", meta.get("chunking", "sections"))
        return Embedded(
            model=meta["model"],
            fingerprint=meta["fingerprint"],
            dimensions=int(meta["dimensions"]),
            chunking=chunking,
        )

    def keys(self) -> set[str]:
        """Give the vector cache's keys of the chunks' vectors: what the index reads of it.

        An index built by words alone names no vector, and cannot say which vectors a prune
        must keep: raise UnavailableIndexError, and a prune then keeps them all.
        """
        model = self._connection.execute("SELECT value FROM meta WHERE name = 'model'").fetchone()
        if not model or not model[0]:
            message = "built by words alone"
            raise UnavailableIndexError(message)
        return {row[0] for row in self._connection.execute("SELECT DISTINCT key FROM chunks")}

    def chunks(self) -> list[Chunk]:
        """Give every chunk that has its vector, by path, section number and start."""
        return [
            Chunk(path=path, number=number, start=start, end=end, vector_key=key)
            for path, number, start, end, key in self._connection.execute(
                CHUNKS.format(columns="p.key")
            )
        ]

    def vectors(self) -> ChunkVectors:
        """Read every chunk's vector, with where the chunk is: what meaning searches."""
        columns = "d.rowid AS document, d.updated, p.vector"
        rows = self._connection.execute(CHUNKS.format(columns=columns)).fetchall()
        dimensions = len(rows[0]["vector"]) // LAYOUT.itemsize if rows else 0
        matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=LAYOUT)
        return ChunkVectors(
            documents=tuple(row["document"] for row in rows),
            sections=tuple(row["number"] for row in rows),
            starts=tuple(row["start"] for row in rows),
            ends=tuple(row["end"] for row in rows),
            matrix=matrix.astype(np.float32).reshape(len(rows), dimensions),
            paths={row["document"]: row["path"] for row in rows},
            updated={row["path"]: datetime.fromisoformat(row["updated"]) for row in rows},
        )

    def nearest(
        self, vector: NDArray[np.float32], filters: Filters, depth: int
    ) -> dict[str, tuple[Score, Matched]]:
        """Give at most ``depth`` documents passing the filters, nearest a unit vector first.

        A document is as near as its best chunk, of chunks tied the first by section
        number and start. Each path comes with its score, the cosine of that chunk, then
        the chunk. Ties go to the newest update, then the path, before the cut.
        """
        kept = self.kept(filters)
        allowed = None if kept is None else set(json.loads(kept))
        return self._searched(self).nearest(vector, allowed, depth)

    def heading(self, path: str, number: int) -> str:
        """Give the heading of a document's section; empty when it has no such section.

        Empty too for the first section's heading when it is the document's title.
        """
        row = self._connection.execute(
            "SELECT s.heading FROM sections s JOIN documents d ON d.rowid = s.document"
            " WHERE d.path = :path AND s.number = :number",
            {"path": path, "number": number},
        ).fetchone()
        return "" if row is None else row[0]

    def index_status(self) -> IndexStatus:
        """Say what the index holds and when it was built."""
        meta = dict(self._connection.execute("SELECT name, value FROM meta").fetchall())
        sections = self._connection.execute("SELECT count(*) FROM sections").fetchone()[0]
        chunks = self._connection.execute("SELECT count(*) FROM chunks").fetchone()[0]
        persons, alone = self._connection.execute(PERSON_COUNTS).fetchone()
        across = self._connection.execute(ACROSS).fetchone()[0]
        shared = tuple((row[0], row[1]) for row in self._connection.execute(SHARED))
        embedded = self.embedded()
        wanting = awaiting(self._connection, embedded.chunking) if embedded else 0
        return IndexStatus(
            built_at=self.built_at(),
            skipped=int(meta["skipped"]),
            types=dict(self.values("type")),
            scopes=dict(self.values("scope")),
            as_of={
                scope: datetime.fromisoformat(at)
                for scope, at in self._connection.execute(SCOPE_AS_OF)
            },
            sections=sections,
            persons=PersonCounts(count=persons, across=across, alone=alone, shared=shared),
            model=meta["model"] or None,
            chunks=chunks,
            chunking=embedded.chunking if embedded else None,
            awaiting=wanting,
        )


@contextmanager
def reading(
    path: Path, searched: Callable[[Reader], ChunkVectors] = Reader.vectors
) -> Iterator[Reader]:
    """Open the index at ``path`` read-only, for one use; never write to it.

    ``searched`` gives ``Reader.nearest`` what it searches: by default, read at each search.
    Raise UnavailableIndexError when there is none, or when this version cannot read it.
    """
    unread = f"{path} is not an index that this version reads: rebuild it with"
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    except sqlite3.OperationalError:
        message = f"no index at {path}: build it with `kb-mcp index`"
        raise UnavailableIndexError(message) from None
    try:
        connection.row_factory = sqlite3.Row
        try:
            meta = dict(connection.execute(META).fetchall())
        except sqlite3.DatabaseError:
            meta = {}
        if meta.get("schema") != SCHEMA:
            message = (
                f"{unread} `kb-mcp prepare`, which writes the mirror again first, then"
                " `kb-mcp index`, then `kb-mcp embed`"
            )
            raise UnavailableIndexError(message)
        # A chunking that this version lacks would be cut as no table says.
        if meta.get("chunking", "") not in {"", *CHUNKINGS}:
            message = f"{unread} `kb-mcp index`, then `kb-mcp embed`"
            raise UnavailableIndexError(message)
        yield Reader(connection, searched)
    finally:
        connection.close()


class SqliteIndex:
    """One index file, in this process: the documents by their words, their chunks by vectors.

    A use is opened once: ``reading()`` opens one and gives its reader, and no other
    method opens one, so that all that a call reads comes through one reader. It keeps
    the vectors of the last build read, so that a search reads them once a build.
    ``tests/test_index_contract.py`` holds it to these docstrings.
    """

    def __init__(self, path: Path) -> None:
        """Name the index at ``path``, which need not be there yet."""
        self.path = path
        self._lock = threading.Lock()  # the SDK runs tools in worker threads
        self._kept: tuple[str, ChunkVectors] | None = None  # a build and its vectors

    @contextmanager
    def reading(self) -> Iterator[Reader]:
        """Open one use of the index, as ``reading`` does, its vectors kept here; give its reader.

        Raises UnavailableIndexError when there is no index, or one this version cannot
        read, and DamagedIndexError, naming ``kb-mcp index --rebuild``, when a read of the
        use finds a table damaged.
        """
        try:
            with reading(self.path, self._vectors) as reader:
                yield reader
        except sqlite3.DatabaseError as error:
            if not damaged(error):
                raise
            message = f"{self.path} is damaged ({error}): rebuild it with `kb-mcp index --rebuild`"
            raise DamagedIndexError(message) from None

    def _vectors(self, reader: Reader) -> ChunkVectors:
        """Give the vectors of the build that ``reader`` reads, from memory once read."""
        with self._lock:
            build = reader.build()
            if self._kept is None or self._kept[0] != build:
                self._kept = (build, reader.vectors())
            return self._kept[1]
