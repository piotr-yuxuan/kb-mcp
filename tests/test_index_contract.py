"""What the words and vector index must do, as plan 035 asks.

Each test holds the index to what its readers, its updates and its fills promise, through
its interface, on made-up documents, and reads by SQL what no read of it gives.
Snapshots, all or nothing, the lock and the rename are in ``test_index.py``.
"""

from __future__ import annotations

import functools
import hashlib
from annotationlib import Format
from copy import replace
from datetime import timedelta
from inspect import signature
from typing import TYPE_CHECKING

import numpy as np
import pytest

from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import FrontMatter, Mention
from kb_mcp.search import persons as persons_module
from kb_mcp.search import reader as reader_module
from kb_mcp.search.builds import fill, update
from kb_mcp.search.domain.search import quote
from kb_mcp.search.index import (
    WORDS,
    Change,
    Chunk,
    Embedded,
    Filled,
    Filters,
    Put,
    Skipped,
    sections,
)
from kb_mcp.search.indexing import Indexing, update_index
from kb_mcp.search.vectors import prune
from tests.mirrors import MOMENT, issue, location, page, worklog_document, write
from tests.test_vectors import chunks_of, read_by

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from numpy.typing import NDArray

    from kb_mcp.kernel.names import Chunking
    from kb_mcp.search.index import Held
    from kb_mcp.search.reader import SqliteIndex

# What writes documents, and a model if any, into a new index.
type Writes = Callable[..., SqliteIndex]
EMBEDDED = Embedded(model="made-up", fingerprint="f1", dimensions=3, chunking="sections")
NORTH = (1.0, 0.0, 0.0)
EAST = (0.0, 1.0, 0.0)
UP = (0.0, 0.0, 1.0)
# North with a little east: its cosine with north is 0.8.
NORTHISH = (0.8, 0.6, 0.0)
NORTHISH_COSINE = 0.8
EPSILON = 1e-6


class FilledChunk(Record):
    """A chunk of a document to fill: its section's number, range, key and vector."""

    number: int
    start: int  # in the document's body
    end: int
    key: str
    vector: tuple[float, ...]


class FilledDocument(Record):
    """A document to write, with its chunks, if any; a container's has no section."""

    front: FrontMatter
    body: str
    chunks: tuple[FilledChunk, ...] = ()
    container: bool = False


def digest(body: str) -> str:
    """Give the digest that a document's file has here: that of its body."""
    return hashlib.sha256(body.encode()).hexdigest()


def put_of(document: FilledDocument) -> Put:
    """Give a document as an update puts it, its file named as the data layout names it."""
    return Put(
        path=location(document.front),
        digest=digest(document.body),
        front=document.front,
        sections=() if document.container else tuple(sections(document.body)),
    )


def change(
    *,
    put: Sequence[FilledDocument] = (),
    removed: Sequence[str] = (),
    skipped: Sequence[Skipped] = (),
    whole: bool = False,
) -> Change:
    """Give a change of these documents put, these paths removed and files skipped."""
    return Change(
        removed=frozenset(removed),
        put=tuple(put_of(document) for document in put),
        skipped=tuple(skipped),
        aliases={},
        sources={},
        built_at=MOMENT,
        whole=whole,
    )


def filled(documents: Sequence[FilledDocument]) -> dict[Chunk, NDArray[np.float32]]:
    """Give the documents' parts as a fill takes them: each chunk, by path, with its vector."""
    return {
        Chunk(
            path=location(document.front),
            number=part.number,
            start=part.start,
            end=part.end,
            vector_key=part.key,
        ): np.array(part.vector, dtype=np.float32)
        for document in documents
        for part in document.chunks
    }


def sqlite(
    folder: Path, documents: Sequence[FilledDocument], embedded: Embedded | None = None
) -> SqliteIndex:
    """Write the documents into a new SQLite index by a whole update; then fill their chunks."""
    index = reader_module.SqliteIndex(folder / "index.sqlite")
    update(index, change(put=documents, whole=True), None)
    if embedded is not None:
        fill(index, build_of(index), embedded, filled(documents), ())
        with index.reading() as reader:
            assert reader.embedded() == embedded
    return index


@pytest.fixture
def written(tmp_path: Path) -> Writes:
    """Give what writes documents into a new index in the test's folder."""
    return functools.partial(sqlite, tmp_path)


def chunk_of(body: str, text: str, key: str, vector: tuple[float, ...]) -> FilledChunk:
    """Name the chunk holding ``text``, by where the first section holding it has it."""
    section = next(each for each in sections(body) if text in each.body)
    start = section.body_start + section.body.index(text)
    return FilledChunk(
        number=section.number, start=start, end=start + len(text), key=key, vector=vector
    )


def query(vector: tuple[float, ...]) -> NDArray[np.float32]:
    """Give a vector as a query's embedding comes."""
    return np.array(vector, dtype=np.float32)


RUNBOOK = page("1001", "Rollback runbook", labels=("ops",), breadcrumb=("Guides",))
RUNBOOK_BODY = "# Rollback runbook\n\nWhy we restore.\n\n## Restore\n\nRestore the ledger.\n"
RUNBOOK_PATH = location(RUNBOOK)
UPGRADE = issue("PROJ-7", "Kafka upgrade", updated=MOMENT - timedelta(days=1))
UPGRADE_BODY = "# Kafka upgrade\n\nThe broker moves on.\n"
UPGRADE_PATH = location(UPGRADE)
BOTH = (
    FilledDocument(front=RUNBOOK, body=RUNBOOK_BODY),
    FilledDocument(front=UPGRADE, body=UPGRADE_BODY),
)


def test_a_document_is_ranked_by_its_words(written: Writes) -> None:
    """A word that one document holds finds it alone, with its dates; another word, nothing."""
    with written(BOTH).reading() as reader:
        found, whole = reader.scores(quote("ledger"), Filters())
        assert list(found) == [RUNBOOK_PATH]
        assert whole
        assert found[RUNBOOK_PATH].updated == RUNBOOK.updated
        assert found[RUNBOOK_PATH].created == RUNBOOK.created
        assert reader.scores(quote("ledger"), Filters(), every=True) == (found, True)
        assert reader.scores(quote("absent"), Filters()) == ({}, True)


def test_more_of_a_word_ranks_higher(written: Writes) -> None:
    """Of two documents holding a word, the one holding more of it scores higher."""
    more = page("1002", "Dense")
    less = page("1003", "Sparse")
    index = written(
        [
            FilledDocument(front=more, body="# Dense\n\nbroker broker broker\n"),
            FilledDocument(front=less, body=f"# Sparse\n\nbroker {'filler ' * 40}\n"),
        ]
    )
    with index.reading() as reader:
        found, _ = reader.scores(quote("broker"), Filters())
    assert found[location(more)].relevance > found[location(less)].relevance


def test_a_document_is_read_back(written: Writes) -> None:
    """Its front matter, length and sections come back, its text by any range of its body."""
    with written(BOTH).reading() as reader:
        (entry,) = reader.indexed_documents(paths=[RUNBOOK_PATH])
        assert entry.path == RUNBOOK_PATH
        assert entry.front == RUNBOOK
        assert entry.length == len(RUNBOOK_BODY)
        assert entry.sections == len(sections(RUNBOOK_BODY))
        bounds = reader.bounds(RUNBOOK_PATH)
        assert bounds == [
            (section.start, section.start + len(section.text)) for section in sections(RUNBOOK_BODY)
        ]
        assert reader.text(RUNBOOK_PATH, 0, len(RUNBOOK_BODY)) == RUNBOOK_BODY
        assert reader.text(RUNBOOK_PATH, *bounds[1]) == "## Restore\n\nRestore the ledger.\n"
        assert reader.text(RUNBOOK_PATH, 3, 11) == RUNBOOK_BODY[3:11]
        assert reader.heading(RUNBOOK_PATH, 2) == "Restore"
        assert reader.heading(RUNBOOK_PATH, 1) == ""  # its title again
        assert reader.heading(RUNBOOK_PATH, 3) == ""


def test_a_document_is_found_by_its_key_or_id_alone_or_after_its_source(
    written: Writes,
) -> None:
    """A ref is a key or an id, of any source alone, of its source after it and a colon."""
    with written(BOTH).reading() as reader:

        def found(*refs: str) -> list[str]:
            return [each.path for each in reader.indexed_documents(refs=refs)]

        assert found("PROJ-7") == found(UPGRADE.id) == found(f"jira:{UPGRADE.id}") == [UPGRADE_PATH]
        assert found("1001") == found("confluence:1001") == [RUNBOOK_PATH]
        assert found("jira:PROJ-7") == [UPGRADE_PATH]
        assert found("confluence:PROJ-7") == found("jira:1001") == found("PROJ-8") == []
        assert reader.indexed_documents(paths=["jira/PROJ/PROJ-8.md"]) == []


def test_documents_found_come_by_path_whatever_order_they_were_written_in(
    written: Writes,
) -> None:
    """Of two documents of one key, the first by path comes first, as the tools take it."""
    other = page("1002", "Another upgrade", key=UPGRADE.key)
    index = written(
        [FilledDocument(front=UPGRADE, body=UPGRADE_BODY), FilledDocument(front=other, body="")]
    )
    with index.reading() as reader:
        found = [each.path for each in reader.indexed_documents(refs=["PROJ-7"])]
    assert found == sorted((location(other), UPGRADE_PATH))


def test_the_passage_is_the_section_that_best_matches(written: Writes) -> None:
    """By its heading and body, with a snippet of its body; a title alone gives the first."""
    with written(BOTH).reading() as reader:
        passage = reader.snippet(RUNBOOK_PATH, quote("ledger"))
        assert passage is not None
        assert (passage.number, passage.heading) == (2, "Restore")
        assert "ledger" in passage.text
        titled = reader.snippet(RUNBOOK_PATH, quote("runbook"))
        assert titled is not None
        assert titled.number == 1
        assert reader.snippet(RUNBOOK_PATH, quote("absent")) is None


def test_the_documents_are_listed_and_counted(written: Writes) -> None:
    """By path, or newest first by a page of them; each value counted, the most used first."""
    with written(BOTH).reading() as reader:
        paths = sorted([RUNBOOK_PATH, UPGRADE_PATH])
        assert [each.path for each in reader.listing(Filters())] == paths
        total, newest = reader.recent(Filters(), "updated", 0, 1)
        assert total == len(BOTH)
        assert [each.path for each in newest] == [RUNBOOK_PATH]
        total, older = reader.recent(Filters(), "updated", 1, 1)
        assert total == len(BOTH)
        assert [each.path for each in older] == [UPGRADE_PATH]
        # Created at one moment, so by the newest update.
        assert [each.path for each in reader.recent(Filters(), "created", 0, 1)[1]] == [
            RUNBOOK_PATH
        ]
        assert reader.values("scope") == [("project:PROJ", 1), ("space:ENG", 1)]
        assert reader.values("label") == [("ops", 1)]
        assert reader.values("source") == [("confluence", 1), ("jira", 1)]


def test_a_container_has_no_section_and_is_never_listed_by_date(written: Writes) -> None:
    """Plan 061: a container is read back and listed by its scope, never newest first."""
    folder = page("1002", "Guides", type="folder")
    path = location(folder)
    container = FilledDocument(front=folder, body="", container=True)
    with written((*BOTH, container)).reading() as reader:
        [held] = reader.indexed_documents(paths=[path])
        assert (held.front, held.sections, held.length) == (folder, 0, 0)
        assert reader.bounds(path) == []
        assert path in [each.path for each in reader.listing(Filters())]
        total, newest = reader.recent(Filters(), "updated", 0, 10)
        assert (total, [each.path for each in newest]) == (2, [RUNBOOK_PATH, UPGRADE_PATH])


def test_the_summary_says_what_the_index_holds(written: Writes) -> None:
    """Its documents by type and scope, its sections, and when it was built."""
    with written(BOTH).reading() as reader:
        summary = reader.index_status()
        assert reader.built_at() == MOMENT
        assert reader.build()
    assert summary.built_at == MOMENT
    assert summary.types == {"page": 1, "issue": 1}
    assert summary.scopes == {"space:ENG": 1, "project:PROJ": 1}
    assert summary.sections == len(sections(RUNBOOK_BODY)) + len(sections(UPGRADE_BODY))
    assert summary.persons.count == 1  # one author of both
    assert (summary.model, summary.chunks, summary.chunking) == (None, 0, None)


ACCOUNT = "acct-0001"
ADA = "Ada Example"
BO = "Bo Sample"
COMMENTED = MOMENT - timedelta(days=4)
# Two documents alike in words and vector, unlike in all that a filter reads.
INSIDE = page(
    "1001",
    "Alike",
    scope="space:OPS",
    status="archived",
    labels=("kept",),
    created=MOMENT - timedelta(days=9),
    updated=MOMENT - timedelta(days=2),
    people=(
        Mention(role="author", name=ADA, identity=f"atlassian:{ACCOUNT}"),
        Mention(role="creator", name=ADA, identity=f"atlassian:{ACCOUNT}"),
        Mention(role="assignee", name=ADA, identity=f"atlassian:{ACCOUNT}"),
        Mention(
            role="commenter",
            name=ADA,
            identity=f"atlassian:{ACCOUNT}",
            at=(COMMENTED, COMMENTED + timedelta(hours=1)),
        ),
    ),
)
OUTSIDE = issue(
    "PROJ-8",
    "Alike",
    status="Done",
    subtype="Bug",
    created=MOMENT,
    updated=MOMENT,
    people=(Mention(role="commenter", name=BO, at=(COMMENTED - timedelta(days=1),)),),
)
ALIKE_BODY = "# Alike\n\nThe same words here.\n"
SAME_CHUNK = (chunk_of(ALIKE_BODY, "same words", "k", NORTH),)
ALIKE = tuple(
    FilledDocument(front=front, body=ALIKE_BODY, chunks=SAME_CHUNK) for front in (INSIDE, OUTSIDE)
)
# The one role that goes alone, on a meeting of the same words, by her name alone.
MEETING = replace(
    worklog_document("meeting", "m-20261020-review", "Alike", (ADA,)),
    updated=MOMENT - timedelta(days=1),
)
ATTENDED = (*ALIKE, FilledDocument(front=MEETING, body=ALIKE_BODY, chunks=SAME_CHUNK))


@pytest.mark.parametrize(
    ("filters", "front"),
    [
        (Filters(source="confluence"), INSIDE),
        (Filters(source="jira"), OUTSIDE),
        (Filters(scope="space:OPS"), INSIDE),
        (Filters(scope="project:PROJ"), OUTSIDE),
        (Filters(status="archived"), INSIDE),
        (Filters(label="kept"), INSIDE),
        (Filters(subtype="Bug"), OUTSIDE),
        (Filters(updated_after=MOMENT), OUTSIDE),
        (Filters(updated_before=MOMENT), INSIDE),
        (Filters(created_after=MOMENT), OUTSIDE),
        (Filters(created_before=MOMENT), INSIDE),
        (Filters(commented_after=COMMENTED), INSIDE),
        (Filters(commented_before=COMMENTED), OUTSIDE),
    ],
)
def test_filters_narrow_words_and_vectors_alike(
    written: Writes, filters: Filters, front: FrontMatter
) -> None:
    """Whichever way a document is sought, a filter leaves it or takes it out; an edge counts."""
    path = location(front)
    with written(ALIKE, EMBEDDED).reading() as reader:
        assert list(reader.scores(quote("words"), filters)[0]) == [path]
        assert list(reader.nearest(query(NORTH), filters, 10)) == [path]
        assert [each.path for each in reader.listing(filters)] == [path]
        assert reader.recent(filters, "updated", 0, 10)[0] == 1
        both = [location(INSIDE), location(OUTSIDE)]
        assert [each.path for each in reader.indexed_documents(paths=both, filters=filters)] == [
            path
        ]


@pytest.mark.parametrize(
    ("role", "fronts"),
    [
        ("person", (INSIDE, MEETING)),
        ("author", (INSIDE,)),
        ("creator", (INSIDE,)),
        ("assignee", (INSIDE,)),
        ("commenter", (INSIDE,)),
        ("participant", (MEETING,)),
    ],
)
def test_a_person_narrows_words_and_vectors_alike(
    written: Writes, role: str, fronts: tuple[FrontMatter, ...]
) -> None:
    """By the id of the person, in any role or in the one that the filter names."""
    paths = {location(front) for front in fronts}
    with written(ATTENDED, EMBEDDED).reading() as reader:
        (ada,) = reader.persons(persons_module.name_key(ADA))
        hers = Filters(**{role: ada})
        assert set(reader.scores(quote("words"), hers)[0]) == paths
        assert set(reader.nearest(query(NORTH), hers, 10)) == paths


def test_a_person_in_another_role_narrows_to_nothing(written: Writes) -> None:
    """A commenter alone is found as one, and as no author."""
    with written(ALIKE, EMBEDDED).reading() as reader:
        (bo,) = reader.persons(persons_module.name_key(BO))
        assert list(reader.scores(quote("words"), Filters(commenter=bo))[0]) == [location(OUTSIDE)]
        assert reader.scores(quote("words"), Filters(author=bo))[0] == {}
        assert reader.nearest(query(NORTH), Filters(author=bo), 10) == {}


def test_a_person_is_read_back(written: Writes) -> None:
    """By a name's key, how it joined, their documents by role and source, their last update."""
    with written(ATTENDED).reading() as reader:
        key = persons_module.name_key(ADA)
        (ada,) = reader.persons(key)
        assert reader.persons(key, persons_module.BY_IDENTITY) == [ada]
        # The meeting's, by her name alone.
        assert reader.persons(key, persons_module.BY_NAME) == [ada]
        assert reader.persons("nobody") == []
        activity = reader.person(ada)
        assert activity is not None
        assert activity.person.name == ADA
        assert activity.roles == dict.fromkeys(
            ("assignee", "author", "commenter", "creator", "participant"), 1
        )
        assert activity.sources == {"confluence": 1, "worklog": 1}
        assert activity.last == MEETING.updated
        assert reader.person("p-nobody") is None
        rows = reader.roles(ada, [location(INSIDE)])[location(INSIDE)]
        held = {role: (count, last) for role, count, last in rows}
        assert held["author"] == (1, None)
        assert held["commenter"] == (2, COMMENTED + timedelta(hours=1))
        assert reader.roles(ada, [location(OUTSIDE)]) == {}


NEAR_BODY = (
    "# Compass\n\nnorth text\n\n## Turning\n\neast text\n\nmore words\n\n## Rising\n\nup text\n"
)


def test_nearest_gives_a_document_its_best_chunk(written: Writes) -> None:
    """Its score is that chunk's cosine; its section and its range in the body say where."""
    compass = page("2001", "Compass")
    chunks = (
        chunk_of(NEAR_BODY, "north text", "k-north", NORTH),
        chunk_of(NEAR_BODY, "east text", "k-east", EAST),
        chunk_of(NEAR_BODY, "more words", "k-more", NORTHISH),
        chunk_of(NEAR_BODY, "up text", "k-up", UP),
    )
    path = location(compass)
    index = written([FilledDocument(front=compass, body=NEAR_BODY, chunks=chunks)], EMBEDDED)
    with index.reading() as reader:
        found = reader.nearest(query(EAST), Filters(), 10)
        assert list(found) == [path]
        score, chunk = found[path]
        assert score.relevance == pytest.approx(1.0, abs=EPSILON)
        assert score.updated == compass.updated
        assert (chunk.number, reader.text(path, chunk.start, chunk.end)) == (2, "east text")
        _, chunk = reader.nearest(query(UP), Filters(), 10)[path]
        assert (chunk.number, reader.text(path, chunk.start, chunk.end)) == (3, "up text")


def test_of_a_document_s_tied_chunks_the_first_in_its_body_is_its_best(written: Writes) -> None:
    """By section number, then start, whatever order the chunks were written in."""
    compass = page("2001", "Compass")
    chunks = tuple(
        chunk_of(NEAR_BODY, text, f"k-{text}", NORTH)
        for text in ("up text", "more words", "east text")
    )
    path = location(compass)
    index = written([FilledDocument(front=compass, body=NEAR_BODY, chunks=chunks)], EMBEDDED)
    with index.reading() as reader:
        _, chunk = reader.nearest(query(NORTH), Filters(), 10)[path]
        assert (chunk.number, reader.text(path, chunk.start, chunk.end)) == (2, "east text")


def test_nearest_orders_documents_and_cuts_at_its_depth(
    written: Writes,
) -> None:
    """The nearest first, each as near as its best chunk; the rest cut at the depth."""
    fronts = [page("2001", "Near"), page("2002", "Less"), page("2003", "Far")]
    body = "# Same\n\nthe text\n"
    documents = [
        FilledDocument(front=front, body=body, chunks=(chunk_of(body, "the text", key, vector),))
        for front, key, vector in zip(
            fronts, ("k1", "k2", "k3"), (NORTH, NORTHISH, EAST), strict=True
        )
    ]
    near, less, far = (location(front) for front in fronts)
    with written(documents, EMBEDDED).reading() as reader:
        found = reader.nearest(query(NORTH), Filters(), 10)
        assert list(found) == [near, less, far]
        assert found[less][0].relevance == pytest.approx(NORTHISH_COSINE, abs=EPSILON)
        assert list(reader.nearest(query(NORTH), Filters(), 2)) == [near, less]


def test_a_tie_by_meaning_goes_to_the_newest_then_the_path(
    written: Writes,
) -> None:
    """Two documents of one text: the newest first, before the cut; then the path."""
    older = page("2001", "Older", updated=MOMENT - timedelta(days=1))
    newer = page("2002", "Newer")
    same = page("2003", "Same")
    body = "# Tied\n\nthe text\n"
    documents = [
        FilledDocument(front=front, body=body, chunks=(chunk_of(body, "the text", "k", NORTH),))
        for front in (older, newer, same)
    ]
    with written(documents, EMBEDDED).reading() as reader:
        found = reader.nearest(query(NORTH), Filters(), 10)
        assert list(found) == [location(newer), location(same), location(older)]
        assert list(reader.nearest(query(NORTH), Filters(), 1)) == [location(newer)]


def test_nothing_is_near_in_an_index_without_chunks(written: Writes, tmp_path: Path) -> None:
    """A model named and no chunk: no document, no key, and the model still named.

    It says that it reads no vector, unlike one by words alone, so that a prune prunes.
    """
    with written(BOTH, EMBEDDED).reading() as reader:
        assert reader.embedded() == EMBEDDED
        assert reader.nearest(query(NORTH), Filters(), 10) == {}
    index = tmp_path / "index.sqlite"
    assert read_by(index) == set()
    counts = Filled(index=index, model=EMBEDDED.model, chunks=0, documents=len(BOTH))
    pruned = prune(tmp_path / "vectors.sqlite", index, tmp_path / "eval", counts)
    assert (pruned.outcome, pruned.file) == ("pruned", None)


def test_an_index_names_its_model_and_the_keys_of_its_chunks(
    written: Writes, tmp_path: Path
) -> None:
    """Each key once, whatever chunks share it; the summary counts them with the model."""
    other = (chunk_of(UPGRADE_BODY, "broker", "k-broker", EAST),)
    index = written(
        (*ALIKE, FilledDocument(front=UPGRADE, body=UPGRADE_BODY, chunks=other)), EMBEDDED
    )
    with index.reading() as reader:
        assert reader.embedded() == EMBEDDED
        summary = reader.index_status()
    assert read_by(tmp_path / "index.sqlite") == {"k", "k-broker"}
    assert (summary.model, summary.chunks, summary.chunking) == (EMBEDDED.model, 3, "sections")


def test_an_index_by_words_alone_names_no_model_and_no_keys(
    written: Writes, tmp_path: Path
) -> None:
    """It cannot say which vectors it reads, so that a prune keeps them all."""
    with written(BOTH).reading() as reader:
        assert reader.embedded() is None
    index = tmp_path / "index.sqlite"
    counts = Filled(index=index, model=EMBEDDED.model, chunks=0, documents=len(BOTH))
    pruned = prune(tmp_path / "vectors.sqlite", index, tmp_path / "eval", counts)
    assert (pruned.outcome, pruned.file) == ("held back", str(index))


# Each read of a reader that ranking, ``cli`` and the evaluation call, as plan 080 lists
# them in its interface (D2), by its signature as written today.
READS = {
    "scores": (
        "(expression: str, filters: Filters, *, every: bool = False)"
        " -> tuple[dict[str, Score], bool]"
    ),
    "snippet": "(path: str, match: str) -> Passage | None",
    "indexed_documents": (
        "(*, paths: Iterable[str] = (), refs: Iterable[str] = (), filters: Filters | None = None)"
        " -> list[IndexedDocument]"
    ),
    "recent": (
        "(filters: Filters, by: Sort, offset: int, limit: int) -> tuple[int, list[IndexedDocument]]"
    ),
    "listing": "(filters: Filters) -> list[IndexedDocument]",
    "bounds": "(path: str) -> list[tuple[int, int]]",
    "text": "(path: str, start: int, end: int) -> str",
    "heading": "(path: str, number: int) -> str",
    "values": "(name: str) -> list[tuple[str, int]]",
    "persons": "(key: str, joined: str | None = None, *, identified: bool = False) -> list[str]",
    "person": "(person: str) -> Activity | None",
    "roles": (
        "(person: str, paths: Iterable[str]) -> dict[str, list[tuple[str, int, datetime | None]]]"
    ),
    "index_status": "() -> IndexStatus",
    "built_at": "() -> datetime",
    "build": "() -> str",
    "embedded": "() -> Embedded | None",
    "nearest": (
        "(vector: NDArray[np.float32], filters: Filters, depth: int)"
        " -> dict[str, tuple[Score, Matched]]"
    ),
    "held": "() -> Held",
}


def test_the_reader_offers_the_reads_of_its_interface(written: Writes) -> None:
    """Each read of plan 080's interface, by its parameters, their kinds and defaults.

    And what it gives, its annotations read as text, as they are written.
    """
    with written(BOTH).reading() as reader:
        offered = {
            name: str(signature(getattr(reader, name), annotation_format=Format.STRING))
            for name in READS
        }
    assert {name: text.replace("'", "") for name, text in offered.items()} == READS


def build_of(index: SqliteIndex) -> str:
    """Name the build that the index holds now."""
    with index.reading() as reader:
        return reader.build()


def held_of(index: SqliteIndex) -> Held:
    """Say what the index holds now of the mirror's files, with its build."""
    with index.reading() as reader:
        return reader.held()


def document_counts(
    before: Mapping[str, str], after: Mapping[str, str]
) -> tuple[int, int, int, int]:
    """Count an update's documents by the digests that the index held before and after it.

    The counts of ``index``'s JSON of those names: of those held before, each is copied,
    its digest the same; replaced, its path held with another; or removed. Each path held
    after alone is added. Every document put again here changes, so that its digest tells
    a copy from a replacement.
    """
    copied = sum(after.get(path) == digest for path, digest in before.items())
    removed = len(before.keys() - after.keys())
    return copied, len(after.keys() - before.keys()), len(before) - copied - removed, removed


EDITED = replace(RUNBOOK, labels=("ops", "revert"))
EDITED_BODY = "# Rollback runbook\n\nWhy we revert.\n"


def test_a_document_put_again_is_replaced(written: Writes) -> None:
    """Its new words find it, its old ones nothing; it reads back as put, the other as it was."""
    index = written(BOTH)
    before = held_of(index)
    update(index, change(put=[FilledDocument(front=EDITED, body=EDITED_BODY)]), before.build)
    assert document_counts(before.documents, held_of(index).documents) == (1, 0, 1, 0)
    with index.reading() as reader:
        assert reader.build() != before.build
        assert reader.scores(quote("ledger"), Filters()) == ({}, True)
        assert list(reader.scores(quote("revert"), Filters())[0]) == [RUNBOOK_PATH]
        (entry,) = reader.indexed_documents(paths=[RUNBOOK_PATH])
        assert entry.front == EDITED
        assert reader.text(RUNBOOK_PATH, 0, len(EDITED_BODY)) == EDITED_BODY
        assert reader.values("label") == [("ops", 1), ("revert", 1)]
        assert list(reader.scores(quote("broker"), Filters())[0]) == [UPGRADE_PATH]
        assert reader.held().documents[RUNBOOK_PATH] == digest(EDITED_BODY)


LONE = page(
    "1003",
    "Lone page",
    scope="space:OPS",
    labels=("alone",),
    people=(Mention(role="author", name=BO),),
)
LONE_BODY = "# Lone page\n\nA solitary word.\n"


def test_a_document_removed_leaves_no_trace(written: Writes) -> None:
    """In ranking, entries, the listing, values, persons, the summary and what is held."""
    index = written([*BOTH, FilledDocument(front=LONE, body=LONE_BODY)])
    path = location(LONE)
    before = held_of(index)
    update(index, change(removed=[path]), before.build)
    assert document_counts(before.documents, held_of(index).documents) == (2, 0, 0, 1)
    with index.reading() as reader:
        assert reader.scores(quote("solitary"), Filters(), every=True) == ({}, True)
        assert reader.snippet(path, quote("solitary")) is None
        assert reader.indexed_documents(paths=[path], refs=[LONE.id]) == []
        assert [each.path for each in reader.listing(Filters())] == sorted(
            [RUNBOOK_PATH, UPGRADE_PATH]
        )
        assert reader.recent(Filters(), "updated", 0, 10)[0] == len(BOTH)
        assert reader.values("scope") == [("project:PROJ", 1), ("space:ENG", 1)]
        assert ("alone", 1) not in reader.values("label")
        assert reader.values("author") == [("A Person", 2)]
        assert reader.persons(persons_module.name_key(BO)) == []
        summary = reader.index_status()
        assert summary.types == {"page": 1, "issue": 1}
        assert summary.sections == len(sections(RUNBOOK_BODY)) + len(sections(UPGRADE_BODY))
        assert summary.scopes == {"project:PROJ": 1, "space:ENG": 1}
        assert path not in reader.held().documents


def test_held_gives_each_document_s_digest_and_each_file_skipped(written: Writes) -> None:
    """With what wrote the index: its build, the code's cut and the meaning of no alias file."""
    index = written(BOTH)
    with index.reading() as reader:
        held = reader.held()
        assert held.build == reader.build()
    assert held.documents == {
        RUNBOOK_PATH: digest(RUNBOOK_BODY),
        UPGRADE_PATH: digest(UPGRADE_BODY),
    }
    assert held.skipped == {}
    assert (held.words, held.aliases) == (WORDS, persons_module.aliases_digest({}))
    refused = Skipped(path="confluence/ENG/1-broken.md", digest="d1", reason="no front matter")
    unread = Skipped(path="confluence/ENG/2-unread.md", digest=None, reason="not readable")
    update(index, change(skipped=[unread, refused]), held.build)
    with index.reading() as reader:
        assert reader.held().skipped == {refused.path: refused, unread.path: unread}
        assert reader.index_status().skipped == len((refused, unread))
    update(index, change(), build_of(index))
    assert held_of(index).skipped == {}


def test_an_update_of_a_build_no_longer_held_changes_nothing(written: Writes) -> None:
    """Another run wrote the index meanwhile: nothing changes; a whole update checks nothing.

    And copies nothing, as the data layout's ``copied`` says: a document put again under
    the digest that the index holds, its body edited, is held as put, not as it was.
    """
    index = written(BOTH)
    build = build_of(index)
    update(index, change(removed=[RUNBOOK_PATH]), "another build")
    with index.reading() as reader:
        assert reader.build() == build
        assert len(reader.listing(Filters())) == len(BOTH)
    before = held_of(index)
    same = before.documents[RUNBOOK_PATH]
    edited = replace(put_of(FilledDocument(front=EDITED, body=EDITED_BODY)), digest=same)
    update(index, replace(change(whole=True), put=(edited,)), "another build")
    after = held_of(index)
    assert (after.build != before.build, after.documents) == (True, {RUNBOOK_PATH: same})
    with index.reading() as reader:
        assert [each.path for each in reader.listing(Filters())] == [RUNBOOK_PATH]
        assert list(reader.scores(quote("revert"), Filters())[0]) == [RUNBOOK_PATH]
        assert reader.scores(quote("ledger"), Filters())[0] == {}


def test_of_two_files_of_one_source_and_id_the_first_by_its_path_s_parts_is_held(
    written: Writes,
) -> None:
    """Put after the one held by path, a file is skipped; put before, it takes its place.

    By the parts of each path, not its text: ``1000/1.md`` comes before ``1000-1.md``.
    """
    index = written(BOTH)
    later = replace(
        put_of(FilledDocument(front=EDITED, body=EDITED_BODY)), path="confluence/ENG/1001-zzz.md"
    )
    before = held_of(index)
    update(index, replace(change(), put=(later,)), before.build)
    after = held_of(index)
    assert [(each.path, each.digest) for each in after.skipped.values()] == [
        (later.path, later.digest)
    ]
    assert document_counts(before.documents, after.documents) == (2, 0, 0, 0)
    nested = replace(later, path="confluence/ENG/1000/1.md")
    flat = replace(later, path="confluence/ENG/1000-1.md")
    update(index, replace(change(), put=(flat, nested)), after.build)
    last = held_of(index)
    assert sorted((each.path, each.digest) for each in last.skipped.values()) == sorted(
        [(RUNBOOK_PATH, digest(RUNBOOK_BODY)), (flat.path, flat.digest)]
    )
    assert document_counts(after.documents, last.documents) == (1, 1, 0, 1)
    with index.reading() as reader:
        (entry,) = reader.indexed_documents(refs=[RUNBOOK.id])
        assert entry.path == nested.path
        assert reader.held().documents.keys() == {nested.path, UPGRADE_PATH}


def test_a_document_replaced_or_removed_takes_its_chunks_with_it(
    written: Writes, tmp_path: Path
) -> None:
    """Search by meaning no longer finds it, nor names its keys; the other keeps its own."""
    other = (chunk_of(UPGRADE_BODY, "broker", "k-broker", EAST),)
    index = written(
        (*ALIKE, FilledDocument(front=UPGRADE, body=UPGRADE_BODY, chunks=other)), EMBEDDED
    )
    replaced = FilledDocument(front=INSIDE, body="# Alike\n\nOther words now.\n")
    update(index, change(put=[replaced], removed=[location(OUTSIDE)]), build_of(index))
    with index.reading() as reader:
        assert reader.embedded() == EMBEDDED
        assert list(reader.nearest(query(NORTH), Filters(), 10)) == [UPGRADE_PATH]
        summary = reader.index_status()
    assert read_by(tmp_path / "index.sqlite") == {"k-broker"}
    assert (summary.chunks, summary.awaiting) == (1, 1)


SAM = "Sam Sample"
SYNC = worklog_document("meeting", "m-20261020-sync", "Sync", (SAM,))
SYNC_PATH = location(SYNC)


def sam_of(account: str, key: str) -> FilledDocument:
    """Give an issue authored by an identity of Sam Sample's name."""
    front = issue(
        key,
        f"Issue {key}",
        people=(Mention(role="author", name=SAM, identity=f"atlassian:{account}"),),
    )
    return FilledDocument(front=front, body=f"# Issue {key}\n")


def test_a_person_s_rows_follow_an_identity_put_or_removed_in_another_document(
    tmp_path: Path,
) -> None:
    """A meeting's name alone joins the one identity of its name; with two, neither, said.

    The meeting's file is never written again: each update joins every document whole,
    and says the names that could be several persons.
    """
    docs = tmp_path / "docs"
    indexing = Indexing(
        docs=docs,
        index=tmp_path / "index.sqlite",
        vectors=tmp_path / "vectors.sqlite",
        evaluation_indexes=tmp_path / "eval",
        aliases=tmp_path / "aliases.toml",
        model=EMBEDDED.model,
        chunking="sections",
        endpoint=None,
    )
    index = reader_module.SqliteIndex(indexing.index)
    key = persons_module.name_key(SAM)

    def participant() -> list[str]:
        with index.reading() as reader:
            return [each for each in reader.persons(key) if reader.roles(each, [SYNC_PATH])]

    def update() -> list[str]:
        """Update the index to the mirror; give the names that could be several persons."""
        outcome = update_index(indexing, MOMENT)
        assert outcome.counts is not None
        return [each.name for each in outcome.counts.persons.ambiguous]

    write(docs, SYNC, "# Sync\n")
    update()
    (alone,) = participant()
    first, second = sam_of("acct-0002", "PROJ-2"), sam_of("acct-0003", "PROJ-3")
    write(docs, first.front, first.body)
    assert update() == []
    (joined,) = participant()
    with index.reading() as reader:
        assert reader.persons(key) == reader.persons(key, persons_module.BY_IDENTITY) == [joined]
    write(docs, second.front, second.body)
    assert update() == [SAM]
    assert participant() == [alone]
    (docs / location(second.front)).unlink()
    update()
    assert participant() == [joined]
    (docs / location(first.front)).unlink()
    update()
    assert participant() == [alone]


def test_documents_come_back_with_their_front_matter_and_body(written: Writes) -> None:
    """Each as put, by path: its body exactly, as its sections' heading lines and bodies give it."""
    with written(BOTH).reading() as reader:
        held = [
            (each.path, each.front, reader.text(each.path, 0, each.length))
            for each in reader.listing(Filters())
        ]
    assert held == [(RUNBOOK_PATH, RUNBOOK, RUNBOOK_BODY), (UPGRADE_PATH, UPGRADE, UPGRADE_BODY)]


COMPASS = page("2001", "Compass")
COMPASS_PATH = location(COMPASS)
NORTHERN = chunk_of(NEAR_BODY, "north text", "k-north", NORTH)
EASTERN = chunk_of(NEAR_BODY, "east text", "k-east", EAST)


def test_a_fill_adds_and_removes_chunks_and_names_the_model(
    written: Writes, tmp_path: Path
) -> None:
    """Search by meaning finds what it added, not what it removed; the chunks and keys too.

    A fill of a build no longer held changes nothing.
    """
    index = written([FilledDocument(front=COMPASS, body=NEAR_BODY)])
    build = build_of(index)
    north, east = filled(
        [FilledDocument(front=COMPASS, body=NEAR_BODY, chunks=(NORTHERN, EASTERN))]
    ).items()
    fill(index, build, EMBEDDED, dict([north, east]), ())
    with_chunks = build_of(index)
    assert with_chunks != build
    with index.reading() as reader:
        assert reader.embedded() == EMBEDDED
        assert list(reader.nearest(query(EAST), Filters(), 10)) == [COMPASS_PATH]
    assert chunks_of(tmp_path / "index.sqlite") == [north[0], east[0]]
    assert read_by(tmp_path / "index.sqlite") == {"k-north", "k-east"}
    fill(index, build, EMBEDDED, {}, [north[0]])
    assert (build_of(index), chunks_of(tmp_path / "index.sqlite")) == (
        with_chunks,
        [north[0], east[0]],
    )
    other = replace(EMBEDDED, chunking="windows")
    fill(index, with_chunks, other, {}, [north[0]])
    with index.reading() as reader:
        assert reader.build() != with_chunks
        assert reader.embedded() == other
        _, chunk = reader.nearest(query(NORTH), Filters(), 10)[COMPASS_PATH]
        assert (chunk.number, reader.text(COMPASS_PATH, chunk.start, chunk.end)) == (2, "east text")
    assert chunks_of(tmp_path / "index.sqlite") == [east[0]]
    assert read_by(tmp_path / "index.sqlite") == {"k-east"}


def test_a_chunk_that_names_no_section_is_refused(written: Writes, tmp_path: Path) -> None:
    """A fill of a section that the document lacks raises, and leaves the index as it was."""
    index = written([FilledDocument(front=COMPASS, body=NEAR_BODY)])
    build = build_of(index)
    stray = Chunk(path=COMPASS_PATH, number=9, start=0, end=1, vector_key="k")
    with pytest.raises(ValueError, match="names a section"):
        fill(index, build, EMBEDDED, {stray: query(NORTH)}, ())
    with index.reading() as reader:
        assert (reader.build(), reader.embedded()) == (build, None)
    assert chunks_of(tmp_path / "index.sqlite") == []


def test_a_document_replaced_has_no_chunks_until_filled(written: Writes, tmp_path: Path) -> None:
    """Its chunks go with it; filled again, they come back, the other's as they were."""
    parts = (NORTHERN,)
    index = written(
        [
            FilledDocument(front=COMPASS, body=NEAR_BODY, chunks=parts),
            FilledDocument(
                front=UPGRADE,
                body=UPGRADE_BODY,
                chunks=(chunk_of(UPGRADE_BODY, "broker", "k-broker", EAST),),
            ),
        ],
        EMBEDDED,
    )
    held = chunks_of(tmp_path / "index.sqlite")
    update(index, change(put=[FilledDocument(front=COMPASS, body=NEAR_BODY)]), build_of(index))
    assert [chunk.path for chunk in chunks_of(tmp_path / "index.sqlite")] == [UPGRADE_PATH]
    assert read_by(tmp_path / "index.sqlite") == {"k-broker"}
    again = filled([FilledDocument(front=COMPASS, body=NEAR_BODY, chunks=parts)])
    fill(index, build_of(index), EMBEDDED, again, ())
    assert chunks_of(tmp_path / "index.sqlite") == held
    assert read_by(tmp_path / "index.sqlite") == {"k-north", "k-broker"}


BLANK = page("3001", "Blank")
TITLED = page("3002", "Titled")


@pytest.mark.parametrize(("chunking", "waiting"), [("sections", 1), ("windows", 2)])
def test_a_document_that_wants_no_chunk_never_awaits(
    written: Writes, chunking: Chunking, waiting: int
) -> None:
    """Of the documents with no chunk, those that the chunking cuts some text from await.

    White space alone gives none; a title alone, none cut by sections, one by windows.
    Filled, the runbook awaits no more.
    """
    documents = [
        FilledDocument(front=BLANK, body="\n"),
        FilledDocument(front=TITLED, body="# Titled\n"),
        FilledDocument(front=RUNBOOK, body=RUNBOOK_BODY),
    ]
    index = written(documents, replace(EMBEDDED, chunking=chunking))
    with index.reading() as reader:
        assert reader.index_status().awaiting == waiting
        build = reader.build()
    parts = filled([replace(documents[2], chunks=(chunk_of(RUNBOOK_BODY, "ledger", "k", NORTH),))])
    fill(index, build, replace(EMBEDDED, chunking=chunking), parts, ())
    with index.reading() as reader:
        assert reader.index_status().awaiting == waiting - 1
    update(index, change(put=[documents[2]]), build_of(index))
    with index.reading() as reader:
        assert reader.index_status().awaiting == waiting
