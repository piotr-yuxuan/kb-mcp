"""Pruning the vector cache to what the indexes on disk read (plan 023)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from copy import replace
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

import numpy as np
import pytest
from pydantic_core import to_json
from structlog.testing import capture_logs

from kb_mcp.cli.main import main
from kb_mcp.config.settings import Settings
from kb_mcp.evaluation.app.evaluation import EvaluatedIndex, evaluate
from kb_mcp.kernel.names import ExitStatus
from kb_mcp.search.adapters import vector_cache
from kb_mcp.search.adapters.sqlite_index import reading
from kb_mcp.search.app import pruning
from kb_mcp.search.app.indexing import (
    Embedding,
    Filled,
    Indexing,
    build_index,
    fill_and_prune,
    update_index,
)
from kb_mcp.search.app.pruning import Pruned, prune
from tests.endpoint import DIGEST, DIMENSIONS, Scripted, scripted, serving, tiny, vector
from tests.mirrors import MOMENT, fillers, issue, page, write
from tests.test_evaluate import GOLDEN, golden, ticking
from tests.test_observed import said
from tests.test_vectors import BODY, Counting, as_schema_6

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, MutableMapping, Sequence

    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch
    from numpy.typing import NDArray

    from kb_mcp.kernel.names import Chunking
    from kb_mcp.kernel.records import Outcome
    from kb_mcp.search.adapters.embedding import Embedder
    from tests.conftest import InMemory

FILLER_PAGES = 5
# SQLite's auto_vacuum mode in which a store gives free pages back when told to.
INCREMENTAL = 2
# How long a test waits for another thread or process to reach a point, in seconds.
PATIENCE_S = 10.0
# Why a prune deletes nothing, or what it says of the space, written out.
DEFERRED = "a build, or another prune, is using the vector cache; the next embed prunes it"
SKIPPED = "the index skipped a file, so it lacks documents of the mirror"
NO_DOCUMENT = "the index holds no document"
UNREADABLE = (
    "it cannot say which vectors it reads, built by words alone or by an earlier version, or"
    " damaged: rebuild the index with index --rebuild, then embed, an evaluation's with"
    " eval and its model and chunking, or delete it"
)
UNLISTED = (
    "it cannot be reached or listed, or it is a link below the evaluation's folder, which"
    " is not followed: make it readable, or put what it points to in its place; deleting it"
    " would let the next prune delete the vectors of the indexes it holds"
)
CONVERTED = "; converted, as made by an earlier version, so that it gives freed space back"
SHRINKS_NOT = (
    "; made by an earlier version, it is not yet converted to give freed space back ({}):"
    " the next prune tries again, given about the vector cache's size free on disk"
)


def test_the_indexes_under_a_folder_leave_builds_out(data: Path) -> None:
    """Indexes at any depth, in order; a build's empty file, a WAL and others are not.

    Through the prune, which reads the indexes listed in order and is held back by the
    first that is no index, naming it: each empty file listed in turn, then none.
    """
    done = filled(data)
    store, index = data / "vectors.sqlite", data / "index.sqlite"
    folder = data / "eval" / "indexes"
    wanted = [folder / "sections" / "tiny.sqlite", folder / "tiny.sqlite"]
    others = [folder / "windows" / ".index-1234.sqlite", folder / "windows" / "tiny.sqlite-wal"]
    for path in [*wanted, *others, folder / "notes.txt"]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
    named = []
    for path in sorted(wanted):
        named.append(prune(store, index, folder, done).file)
        path.unlink()
    assert named == [str(path) for path in sorted(wanted)]
    assert prune(store, index, folder, done).outcome == "pruned"
    assert prune(store, index, data / "missing", done).outcome == "pruned"


@pytest.mark.parametrize("target", ["sections", "sections/tiny.sqlite", "gone"])
def test_a_link_below_the_folder_is_named_and_not_followed(data: Path, target: str) -> None:
    """To a folder, to an index, dangling: each raises, naming the link, lest a cycle not end.

    Through the prune, held back by the link, before the empty file that it lists.
    """
    done = filled(data)
    folder = data / "eval" / "indexes"
    (folder / "sections").mkdir(parents=True)
    (folder / "sections" / "tiny.sqlite").write_bytes(b"")
    (folder / "linked").symlink_to(folder / target)
    linked = prune(data / "vectors.sqlite", data / "index.sqlite", folder, done)
    assert (linked.outcome, linked.file, linked.reason) == (
        "held back",
        str(folder / "linked"),
        UNLISTED,
    )


def test_the_folder_and_its_parent_may_be_links_but_not_dangling_ones(data: Path) -> None:
    """Reached through links, the indexes are listed; a parent whose target is gone raises.

    Through the prune, held back by the empty file that it lists, named by the links; then
    by the folder, which it cannot list.
    """
    done = filled(data)
    store, index = data / "vectors.sqlite", data / "index.sqlite"
    disk = data.parent / "disk"
    (disk / "indexes" / "sections").mkdir(parents=True)
    (disk / "indexes" / "sections" / "tiny.sqlite").write_bytes(b"")
    (data / "eval").symlink_to(disk)
    listed = data / "eval" / "indexes" / "sections" / "tiny.sqlite"
    assert prune(store, index, data / "eval" / "indexes", done).file == str(listed)
    (data / "top").symlink_to(disk / "indexes")
    top = prune(store, index, data / "top", done)
    assert top.file == str(data / "top" / "sections" / "tiny.sqlite")
    (disk / "indexes").rename(disk / "elsewhere")
    assert prune(store, index, data / "eval" / "indexes", done).outcome == "pruned"
    disk.rename(data.parent / "away")
    away = prune(store, index, data / "eval" / "indexes", done)
    assert (away.outcome, away.file, away.reason) == (
        "held back",
        str(data / "eval" / "indexes"),
        UNLISTED,
    )


def test_only_regular_files_are_indexes(data: Path) -> None:
    """A FIFO named as an index is none: reading it would block the prune, and the lock.

    Listed, it would be read first of its folder: the prune, in a thread lest it block the
    test, is held back by the empty file after it alone.
    """
    done = filled(data)
    folder = data / "eval" / "indexes"
    folder.mkdir(parents=True)
    os.mkfifo(folder / "a.sqlite")
    (folder / "tiny.sqlite").write_bytes(b"")
    found: list[Pruned] = []
    store, index = data / "vectors.sqlite", data / "index.sqlite"
    thread = threading.Thread(
        target=lambda: found.append(prune(store, index, folder, done)), daemon=True
    )
    thread.start()
    thread.join(PATIENCE_S)
    assert [each.file for each in found] == [str(folder / "tiny.sqlite")]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Give a data directory whose mirror has a few pages."""
    fillers(tmp_path / "data" / "docs", FILLER_PAGES)
    return tmp_path / "data"


def built(data: Path, embedder: Embedder | None = None) -> None:
    """Build the data directory's index by meaning, with its vector cache."""
    embedding = Embedding(embedder or tiny(), data / "v.db")
    build_index(data / "docs", data / "index.sqlite", MOMENT, embedding)


def prune_now(store: Path) -> str:
    """Prune the store at once, as embed does after the index beside it; say what became of it.

    "deferred" while a build, or another prune, holds the store's lock.
    """
    index = store.with_name("index.sqlite")
    done = Filled(index=index, model="tiny", chunks=0, documents=1)
    return prune(store, index, store.with_name("eval") / "indexes", done).outcome


def events_named(events: list[MutableMapping[str, Any]], name: str) -> list[dict[str, Any]]:
    """Give the captured events of this name, each without its event."""
    named = (each for each in events if each["event"] == name)
    return [{key: value for key, value in each.items() if key != "event"} for each in named]


def test_a_build_holds_the_lock_until_its_index_is_in_place(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """While the build renames its index in, no prune takes the lock; once it is in, one can."""
    rename = Path.replace
    at_rename: list[str] = []

    def watched(self: Path, target: Path) -> Path:
        at_rename.append(prune_now(data / "v.db"))
        return rename(self, target)

    monkeypatch.setattr(Path, "replace", watched)
    built(data)
    assert at_rename == ["deferred"]
    assert prune_now(data / "v.db") == "pruned"


def test_a_build_started_during_a_prune_waits_then_embeds_nothing_kept(data: Path) -> None:
    """It says it waits for the lock, then builds from the vectors that the store kept."""
    built(data)
    embedder = Counting(tiny())
    with capture_logs() as events:
        with vector_cache.exclusive(data / "v.db"):
            assert prune_now(data / "v.db") == "deferred"
            build = threading.Thread(target=built, args=(data, embedder))
            build.start()
            deadline = time.monotonic() + PATIENCE_S
            while not events_named(events, "vectors.lock_wait") and time.monotonic() < deadline:
                time.sleep(0.01)
        build.join(PATIENCE_S)
    assert not build.is_alive()
    lock = str(data / "v.db.lock")
    assert events_named(events, "vectors.lock_wait") == [{"lock": lock, "log_level": "info"}]
    assert events_named(events, "index.built")
    assert embedder.texts == []


def test_a_build_waits_for_a_prune_at_most_wait_s_then_names_the_lock(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """Past the wait, the build gives up, its index not built, naming the lock it waited on."""
    monkeypatch.setattr(vector_cache, "WAIT_S", 0.3)
    lock = re.escape(str(data / "v.db.lock"))
    with vector_cache.exclusive(data / "v.db"):
        assert prune_now(data / "v.db") == "deferred"
        with pytest.raises(TimeoutError, match=lock):
            built(data)
    assert not (data / "index.sqlite").exists()


def test_a_build_killed_while_it_holds_the_lock_leaves_it_free(data: Path) -> None:
    """The kernel releases a killed process's lock: no stale holder defers a prune.

    Beside an index built by meaning, so that a prune that takes the lock prunes.
    """
    built(data)
    # A build's process, in the data directory, holding the lock of the store v.db shared.
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-c",
            (
                "import fcntl, time; file = open('v.db.lock', 'a');"
                " fcntl.flock(file, fcntl.LOCK_SH); print('held', flush=True); time.sleep(60)"
            ),
        ],
        stdout=subprocess.PIPE,
        text=True,
        cwd=data,
    ) as child:
        assert child.stdout is not None
        assert child.stdout.readline() == "held\n"
        assert prune_now(data / "v.db") == "deferred"
        child.kill()
        child.wait(PATIENCE_S)
    assert prune_now(data / "v.db") == "pruned"


def modes(path: Path) -> tuple[int, str]:
    """Give a store's auto_vacuum mode and journal mode, as SQLite numbers and names them."""
    with closing(sqlite3.connect(path)) as connection:
        vacuum = connection.execute("PRAGMA auto_vacuum").fetchone()[0]
        return vacuum, connection.execute("PRAGMA journal_mode").fetchone()[0]


def made_before_023(path: Path) -> None:
    """Make an empty store as ``opened`` made one before plan 023: WAL, then the table."""
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(vector_cache.CREATE)
        connection.commit()


def test_a_new_store_gives_space_back_and_an_older_one_keeps_its_mode(tmp_path: Path) -> None:
    """Incremental for a store made now, WAL either way; one made before 023 stays as it was."""
    with vector_cache.opened(tmp_path / "new.db"):
        pass
    made_before_023(tmp_path / "old.db")
    with vector_cache.opened(tmp_path / "old.db"):
        pass
    assert modes(tmp_path / "new.db") == (INCREMENTAL, "wal")
    assert modes(tmp_path / "old.db") == (0, "wal")


def seeded(path: Path, count: int) -> list[str]:
    """Fill a store with vectors the size of 1,024 float32, whose pages a prune can free.

    The fakes' 16 dimensions fit inside B-tree pages, so that deleting some of them frees
    no whole page. Return the keys, in the order put.
    """
    keys = [vector_cache.vector_key("fingerprint", f"text {number}") for number in range(count)]
    with vector_cache.opened(path) as store:
        store.put({key: os.urandom(4 * 1024) for key in keys})
    return keys


def keeping(done: Filled, store: Path, keys: Iterable[str]) -> Pruned:
    """Prune ``store`` as embed does after the fill ``done``, which says that it keeps ``keys``."""
    evaluation = done.index.parent / "eval" / "indexes"
    return prune(store, done.index, evaluation, replace(done, kept=frozenset(keys)))


@contextmanager
def opened_by(factory: type[sqlite3.Connection], path: Path) -> Iterator[vector_cache.VectorCache]:
    """Open a store whose table exists by a connection of ``factory``, for a prune to use."""
    with closing(sqlite3.connect(path, factory=factory)) as connection:
        yield vector_cache.VectorCache(connection)


def freelist(path: Path) -> int:
    """Give how many pages of a store are free, in its file and not given back."""
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("PRAGMA freelist_count").fetchone()[0]


def test_a_prune_deletes_what_is_not_kept_and_gives_its_pages_back(data: Path) -> None:
    """Half the vectors deleted give back about half the store; none of the kept is lost."""
    fill = filled(data)
    keys = seeded(data / "v.db", 2000)
    done = keeping(fill, data / "v.db", keys[::2])
    with vector_cache.opened(data / "v.db") as store:
        assert store.get(keys) == store.get(keys[::2])
        assert len(store.get(keys)) == len(keys[::2])
    assert (done.deleted, done.kept) == (len(keys[1::2]), len(keys[::2]))
    assert done.shrinks
    assert (done.reclaimed, done.reason) == (True, "")
    assert done.bytes_after < 0.6 * done.bytes_before
    assert freelist(data / "v.db") == 0
    assert not (data / "v.db-wal").exists()


def test_a_store_made_before_023_is_converted_at_its_first_prune(data: Path) -> None:
    """Its rows deleted, it is rewritten once to give space back; the next prune does not."""
    fill = filled(data)
    made_before_023(data / "v.db")
    keys = seeded(data / "v.db", 2000)
    done = keeping(fill, data / "v.db", keys[::2])
    again = keeping(fill, data / "v.db", keys[::2])
    assert (done.deleted, done.converted, done.shrinks) == (len(keys[1::2]), True, True)
    assert done.bytes_after < 0.6 * done.bytes_before
    assert (again.converted, again.deleted) == (False, 0)
    assert modes(data / "v.db") == (INCREMENTAL, "wal")
    assert freelist(data / "v.db") == 0


class FailingAtConversion(sqlite3.Connection):
    """A connection whose VACUUM fails, as one without the space for its copy would."""

    @override
    def execute(self, sql: str, parameters: object = (), /) -> sqlite3.Cursor:
        if sql == "VACUUM":
            message = "database or disk is full"
            raise sqlite3.OperationalError(message)
        return super().execute(sql, parameters)


def test_a_conversion_that_fails_keeps_the_deletions_and_is_tried_again(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """Not converted, the store says why; its deletions stand; the next prune converts it."""
    fill = filled(data)
    made_before_023(data / "v.db")
    keys = seeded(data / "v.db", 2000)
    with monkeypatch.context() as patch:
        patch.setattr(vector_cache, "opened", partial(opened_by, FailingAtConversion))
        done = keeping(fill, data / "v.db", keys[::2])
    assert (done.deleted, done.converted, done.shrinks) == (len(keys[1::2]), False, False)
    assert done.reason == "database or disk is full"
    with vector_cache.opened(data / "v.db") as store:
        assert len(store.get(keys)) == len(keys[::2])
    again = keeping(fill, data / "v.db", keys[::2])
    assert (again.deleted, again.converted, again.shrinks) == (0, True, True)


class InterruptedAtCommit(sqlite3.Connection):
    """A connection interrupted when it commits, as Ctrl-C could."""

    @override
    def commit(self) -> None:
        raise KeyboardInterrupt


class InterruptedAtVacuum(sqlite3.Connection):
    """A connection interrupted when it is told to give pages back, its deletions committed."""

    @override
    def execute(self, sql: str, parameters: object = (), /) -> sqlite3.Cursor:
        if sql == "PRAGMA incremental_vacuum":
            raise KeyboardInterrupt
        return super().execute(sql, parameters)


class FailingAtVacuum(sqlite3.Connection):
    """A connection whose vacuum fails, as a full disk could make it."""

    @override
    def execute(self, sql: str, parameters: object = (), /) -> sqlite3.Cursor:
        if sql == "PRAGMA incremental_vacuum":
            message = "database or disk is full"
            raise sqlite3.OperationalError(message)
        return super().execute(sql, parameters)


def test_a_prune_interrupted_before_its_commit_deletes_nothing(tmp_path: Path) -> None:
    """The deletions are one transaction: interrupted, it rolls back whole."""
    keys = seeded(tmp_path / "v.db", 200)
    with (
        closing(sqlite3.connect(tmp_path / "v.db", factory=InterruptedAtCommit)) as connection,
        pytest.raises(KeyboardInterrupt),
    ):
        vector_cache.VectorCache(connection).prune(keys[:10])
    with vector_cache.opened(tmp_path / "v.db") as store:
        assert len(store.get(keys)) == len(keys)


def test_a_prune_interrupted_before_its_vacuum_is_finished_by_the_next(data: Path) -> None:
    """Its deletions stand, their pages free; the next prune, deleting nothing, frees them."""
    fill = filled(data)
    keys = seeded(data / "v.db", 2000)
    with (
        closing(sqlite3.connect(data / "v.db", factory=InterruptedAtVacuum)) as connection,
        pytest.raises(KeyboardInterrupt),
    ):
        vector_cache.VectorCache(connection).prune(keys[::2])
    assert freelist(data / "v.db") > 0
    with vector_cache.opened(data / "v.db") as store:
        assert len(store.get(keys)) == len(keys[::2])
    assert keeping(fill, data / "v.db", keys[::2]).deleted == 0
    assert freelist(data / "v.db") == 0


def test_a_vacuum_that_fails_leaves_the_deletions_and_says_why(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """The space stays in the file; the vectors not kept are gone all the same."""
    fill = filled(data)
    keys = seeded(data / "v.db", 2000)
    with monkeypatch.context() as patch:
        patch.setattr(vector_cache, "opened", partial(opened_by, FailingAtVacuum))
        done = keeping(fill, data / "v.db", keys[::2])
    assert done.deleted == len(keys[1::2])
    assert done.reason == "database or disk is full"
    assert freelist(data / "v.db") > 0
    with vector_cache.opened(data / "v.db") as store:
        assert len(store.get(keys)) == len(keys[::2])


def test_a_reader_keeps_its_snapshot_while_a_prune_runs(tmp_path: Path) -> None:
    """A read transaction opened before sees the store as it was, others the deletions."""
    keys = seeded(tmp_path / "v.db", 2000)
    seen: list[int] = []
    count = "SELECT count(*) FROM vectors"
    with closing(sqlite3.connect(tmp_path / "v.db", autocommit=False)) as reader:
        before = reader.execute(count).fetchone()[0]

        class Watched(sqlite3.Connection):
            """A connection that lets the readers read just before it gives pages back."""

            @override
            def execute(self, sql: str, parameters: object = (), /) -> sqlite3.Cursor:
                if sql == "PRAGMA incremental_vacuum":
                    seen.append(reader.execute(count).fetchone()[0])
                    with closing(sqlite3.connect(tmp_path / "v.db")) as other:
                        seen.append(other.execute(count).fetchone()[0])
                return super().execute(sql, parameters)

        with closing(sqlite3.connect(tmp_path / "v.db", factory=Watched)) as connection:
            vector_cache.VectorCache(connection).prune(keys[::2])
        seen.append(reader.execute(count).fetchone()[0])
    assert seen == [before, len(keys[::2]), before]
    assert before == len(keys)


def indexing(data: Path) -> Indexing:
    """Say how index builds the data directory's index by meaning, with the scripted model."""
    return Indexing(
        docs=data / "docs",
        index=data / "index.sqlite",
        vectors=data / "vectors.sqlite",
        evaluation_indexes=data / "eval" / "indexes",
        aliases=data / "aliases.toml",
        model="tiny",
        chunking="sections",
        endpoint=scripted,
    )


def index_then_embed(indexing: Indexing) -> Outcome[Filled]:
    """Update the index, as ``kb-mcp index`` does; then fill and prune, as ``embed`` does."""
    update_index(indexing, MOMENT)
    return fill_and_prune(indexing)


def filled(data: Path) -> Filled:
    """Index the data directory by meaning, then fill it; give the fill, as a prune reads it."""
    indexed = index_then_embed(indexing(data))
    assert indexed.counts is not None
    return indexed.counts


def evaluated(data: Path, store: Path, chunking: Chunking) -> Path:
    """Build an evaluation's index of the mirror as eval lays it out, with ``store``."""
    index = data / "eval" / "indexes" / chunking / "tiny.sqlite"
    index.parent.mkdir(parents=True, exist_ok=True)
    build_index(data / "docs", index, MOMENT, Embedding(tiny(), store, chunking))
    return index


def stored(store: Path) -> set[str]:
    """Give the keys of the vectors that a store holds."""
    with closing(sqlite3.connect(store)) as connection:
        return {row[0] for row in connection.execute("SELECT key FROM vectors")}


def read_by(index: Path) -> set[str]:
    """Give the keys of the vectors that an index reads."""
    with closing(sqlite3.connect(index)) as connection:
        return {key for (key,) in connection.execute("SELECT key FROM chunks")}


def pruned(indexed: Outcome[Filled]) -> Pruned:
    """Give what the prune that followed a fill did; there must have been a fill."""
    assert indexed.counts is not None
    assert indexed.counts.pruned is not None
    return indexed.counts.pruned


# Two pages of two sections, whose second the test writes, under a page that only the
# chunking section-paths embeds, so that no evaluation's index shares their sections' texts.
GONE = "# Gone\n\nThe page to delete.\n\n## Why\n\n"
EDITED = "# Edited\n\nThe page to edit.\n\n## Change\n\n"
HOME = ("Home",)
# What then no index reads: another model's vector, the deleted page's two sections, the
# edited section's old text.
ORPHANS = 4


def test_a_prune_keeps_what_the_indexes_read_and_nothing_else(
    data: Path, telemetry: InMemory
) -> None:
    """The index's and two evaluation indexes' vectors stay; the others go, counted.

    The vectors kept equal those of the same three indexes built into a fresh store: the
    evaluation's from the mirror as it was, the index from the mirror as it is. Those
    deleted are another model's, and the texts of a deleted page and an edited one that
    no index reads any more.
    """
    gone = (
        data
        / "docs"
        / write(data / "docs", page("100", "Gone", breadcrumb=HOME), f"{GONE}It is old.\n")
    )
    write(data / "docs", page("200", "Edited", breadcrumb=HOME), f"{EDITED}The text before.\n")
    store, fresh = data / "vectors.sqlite", data.parent / "fresh.db"
    pruned(index_then_embed(indexing(data)))
    for each in (store, fresh):
        evaluated(data, each, "windows")
        evaluated(data, each, "section-paths")
    other = vector_cache.vector_key("another model", "a text")
    with vector_cache.opened(store) as opened:
        opened.put({other: bytes(64)})
    gone.unlink()
    write(data / "docs", page("200", "Edited", breadcrumb=HOME), f"{EDITED}The text after.\n")
    (data / "eval" / "indexes" / "windows" / ".index-1234.sqlite").write_bytes(b"")
    build_index(data / "docs", data.parent / "fresh.sqlite", MOMENT, Embedding(tiny(), fresh))
    before = stored(store)
    telemetry.spans.clear()
    telemetry.measured()
    indexed = index_then_embed(indexing(data))
    done = pruned(indexed)
    assert stored(store) == stored(fresh)
    alone = stored(fresh) - read_by(data / "index.sqlite")
    deleted = len(before | stored(fresh)) - len(stored(fresh))
    assert other not in stored(store)
    assert deleted == ORPHANS
    assert done == Pruned(
        outcome="pruned",
        kept=len(stored(fresh)),
        kept_for_evaluation=len(alone),
        deleted=deleted,
        bytes_before=done.bytes_before,
        bytes_after=done.bytes_after,
        seconds=done.seconds,
        shrinks=True,
        reclaimed=True,
    )
    assert done.bytes_after <= done.bytes_before
    [span] = [each for each in telemetry.spans.get_finished_spans() if each.name == "index.prune"]
    assert span.attributes == {"kb_mcp.outcome": "pruned", "kb_mcp.deleted": deleted}
    measured = telemetry.measured()
    points = measured["kb_mcp.vectors"].data.data_points
    counts = {
        point.attributes["kb_mcp.outcome"]: point.value for point in points if point.attributes
    }
    assert counts == {"kept": len(stored(fresh)), "pruned": deleted}
    [size] = measured["kb_mcp.vectors.bytes"].data.data_points
    assert size.value == done.bytes_after
    assert json.loads(to_json(indexed))["counts"]["pruned"] == done.model_dump()
    assert f"vectors pruned: {deleted}\nvector cache: " in indexed.text("short")
    detailed = indexed.text("detailed")
    assert f"kept {len(stored(fresh))} vectors ({len(alone)} for the evaluation alone)" in detailed
    assert f", pruned {deleted}; the vector cache from " in detailed


def test_a_second_index_with_nothing_changed_embeds_and_deletes_nothing(data: Path) -> None:
    """Then, an evaluation's index deleted, the next deletes the vectors that it alone read."""
    pruned(index_then_embed(indexing(data)))
    windows = evaluated(data, data / "vectors.sqlite", "windows")
    again = index_then_embed(indexing(data))
    assert again is not None
    assert (again.counts.embedded, again.counts.unchanged) == (0, True)
    assert pruned(again).deleted == 0
    alone = read_by(windows) - read_by(data / "index.sqlite")
    windows.unlink()
    assert pruned(index_then_embed(indexing(data))).deleted == len(alone) > 0


def test_a_real_evaluation_s_vectors_outlive_the_next_index(tmp_path: Path) -> None:
    """The evaluation writes its indexes where the prune looks: their vectors all stay."""
    data = tmp_path / "data"
    evaluable(data)
    settings = Settings(data_dir=data, model="tiny")
    chunkings: tuple[Chunking, ...] = ("windows", "section-paths")
    targets = [EvaluatedIndex(tiny(), chunking) for chunking in chunkings]
    evaluate(settings, golden(data), targets, ticking(), MOMENT)
    pruned(index_then_embed(indexing(data)))
    for chunking in chunkings:
        assert read_by(settings.evaluation_indexes / chunking / "tiny.sqlite") <= stored(
            settings.vectors
        )


def held_back(data: Path, capsys: CaptureFixture[str]) -> tuple[int, dict[str, Any], str]:
    """Index by meaning, as the command does; give its exit status, its prune, its stderr.

    A vector of another model is put in the store first, which no index reads.
    """
    with vector_cache.opened(data / "vectors.sqlite") as opened:
        opened.put({vector_cache.vector_key("another model", "a text"): bytes(64)})
    status, result, err = command(data, capsys)
    assert vector_cache.vector_key("another model", "a text") in stored(data / "vectors.sqlite")
    return status, result["counts"]["pruned"], err


def command(
    data: Path, capsys: CaptureFixture[str], mode: str = "hybrid"
) -> tuple[int, dict[str, Any], str]:
    """Run index in ``mode`` with the tiny model, then embed but in the lexical mode.

    Give the status, the JSON and the stderr of the last; what earlier steps of the test
    wrote is left out.
    """
    config = data.parent / "config.toml"
    with serving(Scripted()) as url:
        settings = f'model = "tiny"\nembedding_url = {json.dumps(url)}\nsearch_mode = "{mode}"\n'
        config.write_text(settings, encoding="utf-8")
        options = ["--yes", "--format", "json", "--config", str(config), "--data-dir", str(data)]
        main(["index", *options])
        capsys.readouterr()
        status = main(["index", *options]) if mode == "lexical" else main(["embed", *options])
    out, err = capsys.readouterr()
    return status, json.loads(out), err


def test_an_evaluation_index_of_schema_6_holds_the_prune_back(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Plan 054: an evaluated index of the former tables, until eval builds it again.

    Its vectors are not deleted, though this version cannot read which they are.
    """
    windows = evaluated(data, data / "vectors.sqlite", "windows")
    with closing(sqlite3.connect(windows)) as connection:
        keys = {row[0] for row in connection.execute("SELECT key FROM chunks")}
    as_schema_6(windows)
    status, result, err = held_back(data, capsys)
    assert (status, result["outcome"], result["file"]) == (0, "held back", str(windows))
    assert result["reason"] == UNREADABLE
    assert ("warning", "index.prune_skipped") in said(err)
    assert keys <= stored(data / "vectors.sqlite")


def test_a_file_that_is_no_index_holds_the_prune_back(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Random bytes named as an index under the evaluation's folder: nothing deleted."""
    stray = data / "eval" / "indexes" / "x.sqlite"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(os.urandom(512))
    status, result, err = held_back(data, capsys)
    assert (status, result["outcome"], result["file"]) == (0, "held back", str(stray))
    assert ("warning", "index.prune_skipped") in said(err)


def test_a_build_that_skipped_a_file_holds_the_prune_back(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Its index lacks a document of the mirror, whose vectors stay; a problem, exit 1."""
    broken = data / "docs" / "confluence" / "ENG" / "1-broken.md"
    broken.write_text("---\ntitle: no other key\n---\n", encoding="utf-8")
    status, result, err = held_back(data, capsys)
    assert (status, result["outcome"], result["file"], result["reason"]) == (
        1,
        "held back",
        None,
        SKIPPED,
    )
    assert ("warning", "index.prune_skipped") in said(err)


def test_a_mirror_with_no_document_holds_the_prune_back(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """An empty mirror would leave nothing to keep: the store stays whole; exit 0."""
    for file in (data / "docs").rglob("*.md"):
        file.unlink()
    status, result, err = held_back(data, capsys)
    assert (status, result["outcome"], result["reason"]) == (0, "held back", NO_DOCUMENT)
    assert ("warning", "index.prune_skipped") in said(err)


def test_words_alone_leave_the_store_untouched(data: Path, capsys: CaptureFixture[str]) -> None:
    """The lexical mode never opens the store: same bytes, same time, no prune, no line."""
    command(data, capsys)
    store = data / "vectors.sqlite"
    before = (store.read_bytes(), store.stat().st_mtime_ns)
    status, result, err = command(data, capsys, "lexical")
    assert (status, "pruned" in result["counts"]) == (0, False)
    assert (store.read_bytes(), store.stat().st_mtime_ns) == before
    assert "the vector cache keeps only" not in err


def test_the_summary_says_the_prune_before_the_question_by_meaning(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """By meaning, a line of the summary says that the store is then pruned."""
    _, result, err = command(data, capsys)
    assert "then: the vector cache keeps only the vectors that the index and eval's read" in err
    assert result["counts"]["pruned"]["outcome"] == "pruned"


@dataclass
class Paused(Counting):
    """A counting embedder that, once asked, waits until told to go on."""

    inside: threading.Event = field(default_factory=threading.Event)
    resume: threading.Event = field(default_factory=threading.Event)

    @override
    def documents(self, texts: Sequence[str]) -> list[NDArray[np.float32] | None]:
        self.inside.set()
        self.resume.wait(PATIENCE_S)
        return super().documents(texts)


def test_a_prune_during_a_build_is_deferred_and_done_by_the_next(data: Path) -> None:
    """While an evaluation's build embeds, nothing is deleted; once it is in, its vectors stay."""
    pruned(index_then_embed(indexing(data)))
    other = vector_cache.vector_key("another model", "a text")
    with vector_cache.opened(data / "vectors.sqlite") as opened:
        opened.put({other: bytes(64)})
    paused, windows = Paused(tiny()), data / "eval" / "indexes" / "windows" / "tiny.sqlite"
    windows.parent.mkdir(parents=True)
    embedding = Embedding(paused, data / "vectors.sqlite", "windows")
    build = threading.Thread(target=build_index, args=(data / "docs", windows, MOMENT, embedding))
    build.start()
    assert paused.inside.wait(PATIENCE_S)
    indexed = index_then_embed(indexing(data))
    paused.resume.set()
    build.join(PATIENCE_S)
    deferred = pruned(indexed)
    assert (deferred.outcome, deferred.deleted, deferred.reason) == ("deferred", 0, DEFERRED)
    assert indexed is not None
    assert indexed.text("short").endswith("vectors pruned: none, deferred\n")
    said_fully = indexed.text("detailed")
    assert said_fully.endswith(f"vector cache not pruned, deferred: {DEFERRED}\n")
    assert other in stored(data / "vectors.sqlite")
    done = pruned(index_then_embed(indexing(data)))
    assert (done.outcome, done.deleted) == ("pruned", 1)
    assert read_by(windows) <= stored(data / "vectors.sqlite")


def test_a_store_that_cannot_delete_fails_the_prune_not_the_index(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """Its error is the reason, nothing is deleted, and the index is in place."""

    def locked(*_: object) -> vector_cache.Swept:
        message = "database is locked"
        raise sqlite3.OperationalError(message)

    monkeypatch.setattr(vector_cache.VectorCache, "prune", locked)
    indexed = index_then_embed(indexing(data))
    assert indexed is not None
    assert indexed.ending == "done"
    assert pruned(indexed) == Pruned(
        outcome="failed", seconds=pruned(indexed).seconds, reason="database is locked"
    )


def test_an_index_interrupted_while_it_prunes_is_in_place(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """Ctrl-C during the prune: the filled index stays, as it was renamed in before."""
    pruned(index_then_embed(indexing(data)))
    write(data / "docs", page("200", "Edited", breadcrumb=HOME), f"{EDITED}The text after.\n")
    update_index(indexing(data), MOMENT)
    with reading(data / "index.sqlite") as reader:
        (updated, awaiting) = (reader.build(), reader.index_status().awaiting)

    def interrupted(*_: object) -> vector_cache.Swept:
        raise KeyboardInterrupt

    monkeypatch.setattr(vector_cache.VectorCache, "prune", interrupted)
    with pytest.raises(KeyboardInterrupt):
        fill_and_prune(indexing(data))
    assert awaiting == 1
    with reading(data / "index.sqlite") as reader:
        assert (reader.build() != updated, reader.index_status().awaiting) == (True, 0)


def kept_whole(data: Path) -> str:
    """Put in the store a vector that no index reads; give its key, which a prune deletes."""
    other = vector_cache.vector_key("another model", "a text")
    with vector_cache.opened(data / "vectors.sqlite") as opened:
        opened.put({other: bytes(64)})
    return other


def test_a_damaged_evaluation_index_holds_the_prune_back(data: Path) -> None:
    """A page of its chunks overwritten: the file is named, and nothing is deleted."""
    pruned(index_then_embed(indexing(data)))
    windows = evaluated(data, data / "vectors.sqlite", "windows")
    with closing(sqlite3.connect(windows)) as connection:
        root = connection.execute("SELECT rootpage FROM sqlite_master WHERE name = 'chunks'")
        page_number = root.fetchone()[0]
        size = connection.execute("PRAGMA page_size").fetchone()[0]
    with windows.open("r+b") as file:
        file.seek((page_number - 1) * size)
        file.write(b"\xff" * size)
    other = kept_whole(data)
    done = pruned(index_then_embed(indexing(data)))
    assert (done.outcome, done.file, done.reason) == ("held back", str(windows), UNREADABLE)
    assert other in stored(data / "vectors.sqlite")


def test_a_link_among_the_evaluation_s_indexes_holds_the_prune_back(data: Path) -> None:
    """Not followed, lest a cycle of links never end: it is named, and nothing is deleted."""
    pruned(index_then_embed(indexing(data)))
    elsewhere = data.parent / "elsewhere"
    windows = evaluated(data, data / "vectors.sqlite", "windows")
    elsewhere.mkdir()
    windows.parent.rename(elsewhere / "windows")
    windows.parent.symlink_to(elsewhere / "windows")
    other = kept_whole(data)
    done = pruned(index_then_embed(indexing(data)))
    assert (done.outcome, done.file, done.reason) == ("held back", str(windows.parent), UNLISTED)
    assert other in stored(data / "vectors.sqlite")


def test_a_dangling_link_among_the_evaluation_s_indexes_holds_the_prune_back(
    data: Path,
) -> None:
    """Its target gone, as an unmounted disk's: it is named, and nothing is deleted."""
    pruned(index_then_embed(indexing(data)))
    folder = data / "eval" / "indexes"
    folder.mkdir(parents=True)
    (folder / "windows").symlink_to(data.parent / "unmounted" / "windows")
    other = kept_whole(data)
    done = pruned(index_then_embed(indexing(data)))
    assert (done.outcome, done.file) == ("held back", str(folder / "windows"))
    assert other in stored(data / "vectors.sqlite")


def test_an_evaluation_folder_on_a_disk_away_holds_the_prune_back(data: Path) -> None:
    """<data>/eval a link whose target is gone: its indexes unseen, nothing is deleted."""
    pruned(index_then_embed(indexing(data)))
    evaluated(data, data / "vectors.sqlite", "windows")
    (data / "eval").rename(data.parent / "disk")
    (data / "eval").symlink_to(data.parent / "disk")
    pruned(index_then_embed(indexing(data)))
    (data.parent / "disk").rename(data.parent / "away")
    other = kept_whole(data)
    done = pruned(index_then_embed(indexing(data)))
    assert (done.outcome, done.file, done.reason) == (
        "held back",
        str(data / "eval" / "indexes"),
        UNLISTED,
    )
    assert other in stored(data / "vectors.sqlite")


@pytest.mark.skipif(os.geteuid() == 0, reason="root lists every folder")
@pytest.mark.parametrize("closed", ["eval", "eval/indexes/windows"])
def test_a_folder_that_cannot_be_listed_holds_the_prune_back(data: Path, closed: str) -> None:
    """An index there would go unseen, and its vectors deleted: nothing is."""
    pruned(index_then_embed(indexing(data)))
    evaluated(data, data / "vectors.sqlite", "windows")
    other = kept_whole(data)
    (data / closed).chmod(0)
    try:
        done = pruned(index_then_embed(indexing(data)))
    finally:
        (data / closed).chmod(0o700)
    unseen = data / "eval" / "indexes" if closed == "eval" else data / closed
    assert (done.outcome, done.file, done.reason) == ("held back", str(unseen), UNLISTED)
    assert other in stored(data / "vectors.sqlite")


def test_an_evaluation_index_without_a_model_holds_the_prune_back(data: Path) -> None:
    """Its meta lacks the model: it cannot say what it reads, and the prune does not fail."""
    pruned(index_then_embed(indexing(data)))
    windows = evaluated(data, data / "vectors.sqlite", "windows")
    with closing(sqlite3.connect(windows)) as connection:
        connection.execute("DELETE FROM meta WHERE name IN ('model', 'fingerprint')")
        connection.commit()
    other = kept_whole(data)
    done = pruned(index_then_embed(indexing(data)))
    assert (done.outcome, done.file, done.reason) == ("held back", str(windows), UNREADABLE)
    assert other in stored(data / "vectors.sqlite")


def test_each_outcome_is_said_short_and_in_detail() -> None:
    """Deferred, held back with its file, failed: the outcome, and in detail why."""
    file = "/data/eval/indexes/x.sqlite"
    cases = {
        Pruned(outcome="deferred", reason=DEFERRED): f"deferred: {DEFERRED}",
        Pruned(
            outcome="held back", reason=UNREADABLE, file=file
        ): f"held back: {UNREADABLE} ({file})",
        Pruned(outcome="failed", reason="database is locked"): "failed: database is locked",
    }
    for done, why in cases.items():
        assert done.text("short") == f"vectors pruned: none, {done.outcome}\n"
        assert done.text("detailed") == f"vector cache not pruned, {why}\n"


def test_an_index_by_words_alone_in_place_holds_the_prune_back(data: Path) -> None:
    """Renamed in by a lexical build since: it names no vector, so none is deleted."""
    pruned(index_then_embed(indexing(data)))
    other = kept_whole(data)
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    evaluation = data / "eval" / "indexes"
    filled = Filled(index=data / "index.sqlite", model="tiny", chunks=0, documents=1)
    done = prune(data / "vectors.sqlite", data / "index.sqlite", evaluation, filled)
    assert (done.outcome, done.file) == ("held back", str(data / "index.sqlite"))
    assert other in stored(data / "vectors.sqlite")


def test_the_vectors_counted_kept_are_those_left_in_the_store(data: Path) -> None:
    """The store deleted since an evaluation: the index's vectors come back, not its own.

    They come back once the index is rebuilt whole, which holds none of them.
    """
    pruned(index_then_embed(indexing(data)))
    evaluated(data, data / "vectors.sqlite", "windows")
    (data / "vectors.sqlite").unlink()
    update_index(indexing(data), MOMENT, rebuild=True)
    done = pruned(fill_and_prune(indexing(data)))
    assert (done.kept, done.kept_for_evaluation) == (len(stored(data / "vectors.sqlite")), 0)
    assert done.kept == len(read_by(data / "index.sqlite"))


def test_a_store_made_before_023_is_converted_and_said_so_once(data: Path) -> None:
    """The first prune converts it and says so; the next one has nothing to convert."""
    made_before_023(data / "vectors.sqlite")
    indexed = index_then_embed(indexing(data))
    done = pruned(indexed)
    assert (done.outcome, done.converted, done.shrinks, done.reclaimed) == (
        "pruned",
        True,
        True,
        True,
    )
    assert indexed is not None
    assert indexed.text("detailed").endswith(f"{CONVERTED}\n")
    assert not pruned(index_then_embed(indexing(data))).converted


def test_a_store_not_yet_converted_is_said_so_with_the_reason(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """Its conversion failed for want of space: the summary says why, and that it is retried."""
    pruned(index_then_embed(indexing(data)))
    swept = vector_cache.Swept(
        deleted=1,
        kept=10,
        bytes_before=8192,
        bytes_after=8192,
        shrinks=False,
        unreclaimed="disk is full",
    )
    monkeypatch.setattr(vector_cache.VectorCache, "prune", lambda *_: swept)
    indexed = index_then_embed(indexing(data))
    assert indexed is not None
    said_fully = indexed.text("detailed")
    assert said_fully.endswith(f"{SHRINKS_NOT.format('disk is full')}\n")


def test_a_vacuum_that_fails_is_said_with_its_reason(data: Path, monkeypatch: MonkeyPatch) -> None:
    """Pruned, the space not reclaimed: the outcome holds why, and so does the summary."""
    pruned(index_then_embed(indexing(data)))
    swept = vector_cache.Swept(
        deleted=1,
        kept=10,
        bytes_before=8192,
        bytes_after=8192,
        shrinks=True,
        unreclaimed="disk is full",
    )
    monkeypatch.setattr(vector_cache.VectorCache, "prune", lambda *_: swept)
    indexed = index_then_embed(indexing(data))
    done = pruned(indexed)
    assert (done.outcome, done.reclaimed, done.reason) == ("pruned", False, "disk is full")
    assert indexed is not None
    assert "; space not reclaimed: disk is full\n" in indexed.text("detailed")


def test_chunks_that_the_endpoint_refused_do_not_hold_the_prune_back(data: Path) -> None:
    """They have no vector to keep: the build is whole enough, and the prune runs."""
    path = write(data / "docs", page("196845", "Rollback"), BODY)
    refused = Scripted(refused={"Rollback\nRelease\nThe deploy of the seller service."})
    indexed = index_then_embed(replace(indexing(data), endpoint=lambda: scripted(refused)))
    assert indexed is not None
    assert [each.where for each in indexed.problems] == [path]
    assert pruned(indexed).outcome == "pruned"


def test_a_prune_gives_the_space_of_what_it_deleted_back(data: Path) -> None:
    """2,000 vectors the size of 1,024 float32 that no index reads: the store shrinks."""
    pruned(index_then_embed(indexing(data)))
    orphans = seeded(data / "vectors.sqlite", 2000)
    done = pruned(index_then_embed(indexing(data)))
    assert done.deleted == len(orphans)
    assert done.bytes_after < done.bytes_before
    assert (done.shrinks, done.reclaimed) == (True, True)


def evaluable(data: Path) -> None:
    """Write the documents that the evaluation's golden questions name, and index them."""
    fillers(data / "docs", FILLER_PAGES)
    canteen = "# Holiday canteen\n\nLeave for a **meal**.\n"
    write(data / "docs", page("4002", "Holiday canteen"), canteen)
    write(data / "docs", page("4003", "Words"), "revert release\n")
    write(data / "docs", issue("PROJ-7", "Kafka upgrade"))
    build_index(data / "docs", data / "index.sqlite", MOMENT)


def test_an_evaluation_that_waits_too_long_for_a_prune_is_not_evaluated(
    tmp_path: Path, capsys: CaptureFixture[str], monkeypatch: MonkeyPatch
) -> None:
    """Its build gives up on the lock past the wait: eval says so and exits 1."""
    data = tmp_path / "data"
    evaluable(data)
    golden_file = tmp_path / "golden.yaml"
    golden_file.write_text(GOLDEN, encoding="utf-8")
    monkeypatch.setattr(vector_cache, "WAIT_S", 0.3)
    config = tmp_path / "config.toml"
    with serving(Scripted()) as url, vector_cache.exclusive(data / "vectors.sqlite"):
        assert prune_now(data / "vectors.sqlite") == "deferred"
        config.write_text(f'model = "tiny"\nembedding_url = {json.dumps(url)}\n', encoding="utf-8")
        arguments = ["eval", str(golden_file), "--yes", "--chunking", "sections"]
        status = main([*arguments, "--config", str(config), "--data-dir", str(data)])
    assert status == ExitStatus.FAILED
    assert ("error", "eval.not_evaluated") in said(capsys.readouterr().err)


@pytest.mark.skipif(sys.platform == "darwin", reason="APFS refuses names that are not UTF-8")
def test_a_file_named_in_bytes_that_are_not_utf_8_is_said_all_the_same(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Held back by it, the prune names it, those bytes as U+FFFD, and the JSON is written."""
    folder = data / "eval" / "indexes"
    folder.mkdir(parents=True)
    (folder / os.fsdecode(b"w\xff\xfe.sqlite")).write_bytes(b"not an index")
    status, result, _ = held_back(data, capsys)
    assert (status, result["outcome"]) == (0, "held back")
    assert result["file"] == f"{folder}/w\ufffd\ufffd.sqlite"


# A model without a prefix, and one whose card asks for one before a query and before each
# text embedded: EmbeddingGemma's, as its card writes them.
PREFIXED = [
    pytest.param("tiny", "", "", id="no prefix"),
    pytest.param(
        "embeddinggemma:300m",
        "task: search result | query: ",
        "title: none | text: ",
        id="prefixed",
    ),
]


@pytest.mark.parametrize(("model", "query", "document"), PREFIXED)
def test_vectors_sqlite_is_the_data_layout_s(
    data: Path, capsys: CaptureFixture[str], model: str, query: str, document: str
) -> None:
    """The vector cache as embed writes it, as the data layout's "The vector cache" says.

    One table, ``vectors``: ``key``, the primary key, and ``vector``, never null; in WAL
    mode, giving freed pages back (``auto_vacuum = INCREMENTAL``). Each key the SHA-256,
    in hex, of the fingerprint, a NUL and a text embedded, without the prefix that the
    endpoint was asked it with; each vector that of the prefixed text, of unit length, as
    little-endian float32, four bytes a dimension. The fingerprint is the index's meta
    row, and the texts those the endpoint was asked to embed, its probe aside. The
    index's ``chunks`` hold those keys, each with the same bytes, as the prune leaves
    the vectors that the index reads.
    """
    answers = Scripted({"tiny:latest": DIGEST, "embeddinggemma:300m": DIGEST})
    config = data.parent / "config.toml"
    with serving(answers) as url:
        settings = f"model = {json.dumps(model)}\nembedding_url = {json.dumps(url)}\n"
        config.write_text(settings, encoding="utf-8")
        options = ["--yes", "--config", str(config), "--data-dir", str(data)]
        assert main(["index", *options]) == 0
        assert main(["embed", *options]) == 0
    capsys.readouterr()
    with closing(sqlite3.connect(data / "index.sqlite")) as connection:
        meta = "SELECT value FROM meta WHERE name = 'fingerprint'"
        (fingerprint,) = connection.execute(meta).fetchone()
        chunks = connection.execute("SELECT key, vector FROM chunks").fetchall()
    with closing(sqlite3.connect(data / "vectors.sqlite")) as connection:
        tables = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        assert [name for (name,) in tables] == ["vectors"]
        columns = connection.execute("PRAGMA table_info(vectors)").fetchall()
        assert [(name, primary) for _, name, _, _, _, primary in columns] == [
            ("key", 1),
            ("vector", 0),
        ]
        assert [name for _, name, _, never_null, _, _ in columns if never_null] == ["vector"]
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert connection.execute("PRAGMA auto_vacuum").fetchone() == (INCREMENTAL,)
        stored = dict(connection.execute("SELECT key, vector FROM vectors").fetchall())
    asked = [text for each in answers.asked if each != [f"{query}probe"] for text in each]
    assert asked
    assert all(text.startswith(document) for text in asked)
    unit = {
        hashlib.sha256(f"{fingerprint}\0{text.removeprefix(document)}".encode()).hexdigest(): (
            np.array(vector(text)) / np.linalg.norm(vector(text))
        )
        for text in asked
    }
    assert set(stored) == set(unit)
    for key, written in stored.items():
        assert len(written) == 4 * DIMENSIONS
        assert np.allclose(np.frombuffer(written, dtype="<f4"), unit[key])
    assert chunks
    assert {key for key, _ in chunks} == set(stored)
    assert [key for key, held in chunks if held != stored[key]] == []


def test_what_a_prune_says_to_run_is_what_prunes_and_what_has_vectors() -> None:
    """Plans 031 and 035: ``embed`` prunes; ``index --rebuild`` rebuilds, then ``embed`` fills."""
    assert "the next embed prunes it" in pruning.DEFERRED
    assert "rebuild the index with index --rebuild, then embed," in pruning.UNREADABLE
    assert "index prunes" not in pruning.DEFERRED
