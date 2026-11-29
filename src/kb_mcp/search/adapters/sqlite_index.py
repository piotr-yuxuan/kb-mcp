"""The search index: one SQLite file with FTS5, its schema, its build and its queries.

Only this module knows SQL. ``SqliteIndex`` is one file, the one index: callers type
against it and its ``Reader``.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import sqlite3
import tempfile
import threading
import uuid
from collections import Counter
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, cast

import numpy as np
from opentelemetry import trace

from kb_mcp.kernel.names import CHUNKINGS
from kb_mcp.kernel.records import Outcome, Problem
from kb_mcp.mirror.conversions import damaged
from kb_mcp.mirror.markdown import FrontMatter, Link, Mention, SourceFile
from kb_mcp.search.adapters import vector_cache
from kb_mcp.search.domain import people
from kb_mcp.search.domain.chunking import CHUNKERS
from kb_mcp.search.domain.indexes import (
    DamagedIndexError,
    Held,
    IndexCounts,
    Put,
    Skipped,
    UnavailableIndexError,
    sources_digest,
)
from kb_mcp.search.domain.search import (
    WORDS,
    Activity,
    Chunk,
    ChunkVectors,
    Embedded,
    Filters,
    IndexedDocument,
    IndexStatus,
    Passage,
    PersonCounts,
    Score,
    sections,
    twin_key,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator, Mapping

    from numpy.typing import NDArray

    from kb_mcp.kernel.names import Chunking
    from kb_mcp.search.domain.indexes import Change
    from kb_mcp.search.domain.search import Matched, Sort

TRACER = trace.get_tracer(__name__)
# What the file of a build begins with, beside its index, until it is renamed into place.
BUILDING = ".index-"
# Why a link among indexes is not followed: a cycle of them would not end.
LINK = "a link, which is not followed"
# Why a file is skipped whose document's source and id an earlier file by path holds.
DUPLICATE = "another document has the same source and id"
# Who holds the lock of an index that an update waits for.
WRITER = "another kb-mcp index or kb-mcp embed"
# The one schema written and read; what each one added, under The index of the data layout.
SCHEMA = "10"
COLUMNS = ("title", "labels", "breadcrumb", "heading", "body")
# Weights of bm25 per full-text column, to score documents, then to find the best
# section of one, by its own words alone.
WEIGHTS = dict(zip(COLUMNS, (10.0, 3.0, 2.0, 5.0, 1.0), strict=True))
SECTION_WEIGHTS = dict(zip(COLUMNS, (0.0, 0.0, 0.0, 5.0, 1.0), strict=True))
# The best documents that one expression scores, after filters.
PER_EXPRESSION = 5000
SNIPPET_TOKENS = 24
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


class DuplicateDocumentError(ValueError):
    """A document whose source and id the index holds already."""


def moment(value: datetime) -> str:
    """Write a time as the index stores it: ISO 8601 in UTC, to the second, so it sorts."""
    return value.astimezone(UTC).isoformat(timespec="seconds")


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


class Writer:
    """Adds documents to an index being built."""

    def __init__(self, connection: sqlite3.Connection, embedded: Embedded | None = None) -> None:
        """Write through a connection whose schema is created; ``embedded`` names its model."""
        self._connection = connection
        self._next_section = 1
        self.embedded = embedded
        self.aliases = people.aliases_digest({})  # what the join read: no alias, yet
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
    def join(self, aliases: Mapping[str, str]) -> people.JoinOutcome:
        """Join the people of the documents added into persons, as ``people.joined`` rules.

        Call once the last document is added. ``aliases`` gives each alias's name and
        value, as the alias file's reader checks them. Documents go to the join by the
        order of their paths, so that its ties go as in a whole build, whichever file was
        edited last. Give back how many persons there
        are, and what the join left apart: the names that could be several persons, the
        aliases that changed nothing and, by path, the summaries that it drops; each row's
        person stays here.
        """
        self.aliases = people.aliases_digest(aliases)
        numbered = self._connection.execute(BY_PATH).fetchall()
        places = {rowid: place for rowid, place, _ in numbered}
        rows = {
            rowid: people.PersonRow(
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
        found = people.joined(rows.values(), summaries, aliases)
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
        return people.JoinOutcome(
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


def indexes_in(folder: Path) -> list[Path]:
    """List the indexes under a folder, at any depth, in order; none if it does not exist.

    A folder that cannot be reached or listed, an entry below the folder that is a link,
    which is not followed, and a parent that is a dangling link raise OSError naming it;
    the folder itself and its parent may be links. Only regular files are indexes, and
    the file of a build is none.
    """
    try:
        folder.lstat()
    except FileNotFoundError:
        if folder.parent.is_symlink() and not folder.parent.exists():
            raise
        return []
    errors: list[OSError] = []
    found: list[Path] = []
    for root, _folders, names in folder.walk(on_error=errors.append):
        paths = [root / name for name in names]
        errors += [OSError(errno.ELOOP, LINK, str(path)) for path in paths if path.is_symlink()]
        found += [path for path in paths if path.suffix == ".sqlite" and path.is_file()]
    if errors:
        raise errors[0]
    return sorted(path for path in found if not path.name.startswith(BUILDING))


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


def indexed_document(row: sqlite3.Row) -> IndexedDocument:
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
        spellings = tuple(
            people.Spelling(name=name, name_key=key, how=how) for name, key, how in rows
        )
        roles = self._connection.execute(PERSON_ROLES, {"person": person})
        sources = self._connection.execute(PERSON_SOURCES, {"person": person}).fetchall()
        return Activity(
            person=people.Person(id=person, name=name[0], spellings=spellings),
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
        dimensions = len(rows[0]["vector"]) // vector_cache.LAYOUT.itemsize if rows else 0
        matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=vector_cache.LAYOUT)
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
        self._path = path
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
            with reading(self._path, self._vectors) as reader:
                yield reader
        except sqlite3.DatabaseError as error:
            if not damaged(error):
                raise
            message = f"{self._path} is damaged ({error}): rebuild it with `kb-mcp index --rebuild`"
            raise DamagedIndexError(message) from None

    def update(self, change: Change, expected_build: str | None) -> Outcome[IndexCounts] | None:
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
        lock = vector_cache.lock_of(self._path)
        with vector_cache.locked(lock, fcntl.LOCK_EX, "index.lock_wait", WRITER):
            embedded = None
            if not change.whole:
                try:
                    with reading(self._path) as reader:
                        if reader.build() != expected_build:
                            return None
                        embedded = reader.embedded()
                except UnavailableIndexError:
                    return None
            try:
                with building(self._path, change.built_at, embedded) as writer:
                    updated = writer.update(change, self._path)
            except sqlite3.DatabaseError as error:
                # A whole update reads no index in place: its error is its own.
                if change.whole or not damaged(error):
                    raise
                message = f"{self._path} is damaged ({error}): it is rebuilt whole"
                raise DamagedIndexError(message) from None
            return updated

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
        DamagedIndexError and TimeoutError as ``update`` does. In a copy, renamed into
        place, under its lock, as an update: the copy removes and adds the chunks, each
        resolving its section to a rowid, and names the model and a new build; the index's
        time stays its update's.
        """
        lock = vector_cache.lock_of(self._path)
        with vector_cache.locked(lock, fcntl.LOCK_EX, "index.lock_wait", WRITER):
            try:
                with reading(self._path) as reader:
                    if reader.build() != expected_build:
                        return None
            except UnavailableIndexError:
                return None
            build = uuid.uuid4().hex
            source = f"{self._path.as_uri()}?mode=ro"
            try:
                with (
                    aside(self._path) as temporary,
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
                            chunk.model_dump() | {"vector": vector_cache.as_bytes(vector)}
                            for chunk, vector in add.items()
                        ],
                    ).rowcount
                    if (removed, added) != (len(remove), len(add)):
                        message = f"{self._path}: a chunk names a section that the index lacks"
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
                message = (
                    f"{self._path} is damaged ({error}): rebuild it with `kb-mcp index --rebuild`"
                )
                raise DamagedIndexError(message) from None
            return build

    def _vectors(self, reader: Reader) -> ChunkVectors:
        """Give the vectors of the build that ``reader`` reads, from memory once read."""
        with self._lock:
            build = reader.build()
            if self._kept is None or self._kept[0] != build:
                self._kept = (build, reader.vectors())
            return self._kept[1]
