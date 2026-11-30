"""The vectors embedded so far, kept across index builds, in one SQLite file, and its prune.

A vector is keyed by its model's fingerprint and its text, never reused for another model.
Its lock, beside it, is held shared by each build and exclusive by a prune; ``flock``
releases it when its file is closed or its process ends, killed included.

The prune keeps what the indexes on disk read, after an index by meaning. The files are
the truth: deleting an evaluation's index lets the next prune drop its vectors. A prune
holds the store's lock exclusive, which no build in progress holds, so that it never
deletes what a build embeds.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import itertools
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from copy import replace
from typing import TYPE_CHECKING

import structlog
from opentelemetry import metrics, trace

from kb_mcp.kernel.records import Record
from kb_mcp.mirror.conversions import WAIT_S
from kb_mcp.observability.progress import task
from kb_mcp.search.index import BUILDING, LAYOUT, Pruned, UnavailableIndexError
from kb_mcp.search.reader import reading

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    import numpy as np
    from numpy.typing import NDArray
    from opentelemetry.trace import Span

    from kb_mcp.search.index import Filled


# Texts embedded, then committed, at a time: what an interruption may lose at most.
BATCH = 256


# How often a build waiting for a prune asks for the lock again, in seconds.
POLL_S = 0.1


CREATE = "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL)"


# The auto_vacuum mode in which a store gives free pages back when told: a new store's.
INCREMENTAL = 2


# The store's size as its pages count it, its WAL aside.
SIZE = "SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()"


def vector_key(fingerprint: str, text: str) -> str:
    """Name the vector of a text embedded by the model of this fingerprint."""
    return hashlib.sha256(f"{fingerprint}\0{text}".encode()).hexdigest()


def as_bytes(vector: NDArray[np.float32]) -> bytes:
    """Write a vector as the store and the index hold it."""
    return vector.astype(LAYOUT).tobytes()


class Swept(Record):
    """What a prune of the store did: the vectors deleted and those left, and its size.

    ``shrinks`` says whether the store gives freed pages back at all; ``unreclaimed``, why
    this prune's stayed in the file, empty when they did not.
    """

    deleted: int
    kept: int
    bytes_before: int
    bytes_after: int
    shrinks: bool
    converted: bool = False
    unreclaimed: str = ""


class VectorCache:
    """Vectors by key, in an open store."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Use an open connection whose table exists."""
        self._connection = connection

    def get(self, keys: Iterable[str]) -> dict[str, bytes]:
        """Give the vectors that the store holds for these keys."""
        rows = self._connection.execute(
            "SELECT key, vector FROM vectors WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(list(keys)),),
        )
        return dict(rows.fetchall())

    def put(self, vectors: Mapping[str, bytes]) -> None:
        """Keep these vectors, and commit them at once."""
        self._connection.executemany(
            "INSERT OR REPLACE INTO vectors (key, vector) VALUES (?, ?)", vectors.items()
        )
        self._connection.commit()

    def vectors(
        self,
        texts: Mapping[str, str],
        embed: Callable[[Sequence[str]], Sequence[NDArray[np.float32] | None]],
    ) -> tuple[dict[str, bytes], int]:
        """Give the vector of each text, by key, embedding and keeping those the store lacks.

        Texts are embedded BATCH at a time, each batch committed before the next; a text
        that ``embed`` gives None for has no vector. Also return how many were embedded.
        """
        found = self.get(texts)
        missing = sorted((each for each in texts if each not in found), key=lambda k: len(texts[k]))
        embedded = 0
        with task("texts to embed", len(missing)) as embedding:
            for start in range(0, len(missing), BATCH):
                chosen = missing[start : start + BATCH]
                vectors = embed([texts[each] for each in chosen])
                batch = {
                    each: as_bytes(vector)
                    for each, vector in zip(chosen, vectors, strict=True)
                    if vector is not None
                }
                self.put(batch)
                found |= batch
                embedded += len(batch)
                embedding.advance(len(chosen))
        return found, embedded

    def prune(self, kept: Iterable[str]) -> Swept:
        """Delete every vector whose key is not kept, then give the pages freed back.

        The deletions commit first, as no vacuum runs in a transaction: when they fail,
        sqlite3.Error is raised and nothing is deleted. A store of another mode is converted
        once, by a ``VACUUM`` that needs about the kept vectors' size free.
        ``incremental_vacuum`` is read to its end, as each of its steps frees one page. A
        vacuum that fails leaves the deletions standing, and says why.
        """
        connection = self._connection
        before = connection.execute(SIZE).fetchone()[0]
        deleted = connection.execute(
            "DELETE FROM vectors WHERE key NOT IN (SELECT value FROM json_each(?))",
            (json.dumps(list(kept)),),
        ).rowcount
        connection.commit()
        converted, unreclaimed = False, ""
        try:
            if connection.execute("PRAGMA auto_vacuum").fetchone()[0] != INCREMENTAL:
                connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
                connection.execute("VACUUM")
                converted = True
            connection.execute("PRAGMA incremental_vacuum").fetchall()
        except sqlite3.Error as error:
            unreclaimed = str(error)
        kept = connection.execute("SELECT count(*) FROM vectors").fetchone()[0]
        after = connection.execute(SIZE).fetchone()[0]
        shrinks = connection.execute("PRAGMA auto_vacuum").fetchone()[0] == INCREMENTAL
        return Swept(
            deleted=deleted,
            kept=kept,
            bytes_before=before,
            bytes_after=after,
            shrinks=shrinks,
            converted=converted,
            unreclaimed=unreclaimed,
        )

    def count(self, keys: Iterable[str]) -> int:
        """Count the vectors that the store holds for these keys."""
        return self._connection.execute(
            "SELECT count(*) FROM vectors WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(list(keys)),),
        ).fetchone()[0]


@contextmanager
def opened(path: Path) -> Iterator[VectorCache]:
    """Open the store at ``path``, creating it when there is none; close it after use.

    In WAL mode two runs may use it at once, a write waiting for the other's. Setting its
    mode takes the write lock: opening waits for another run's write, and refuses a
    read-only file, which every run that opens the store writes to anyway. Only a
    ``VACUUM`` changes an existing store's mode, which its first prune runs.
    """
    connection = sqlite3.connect(path, timeout=WAIT_S)
    try:
        # Before WAL, whose first write fixes a new store's mode for good.
        connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(CREATE)
        connection.commit()
        yield VectorCache(connection)
    finally:
        connection.close()


def lock_of(store: Path) -> Path:
    """Name the lock of the store at ``store``, beside it; an index's lock is named alike."""
    return store.with_name(f"{store.name}.lock")


@contextmanager
def locked(lock: Path, operation: int, event: str, holder: str) -> Iterator[None]:
    """Hold a lock file by ``flock``'s ``operation``, shared or exclusive, waiting for it.

    A lock found held is logged once as ``event``; raise TimeoutError, naming the lock and
    ``holder``, after WAIT_S seconds.
    """
    with lock.open("a") as file:
        for attempt in itertools.count():
            try:
                fcntl.flock(file, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                if attempt == 0:
                    structlog.get_logger().info(event, lock=str(lock))
                if attempt * POLL_S >= WAIT_S:
                    message = f"{lock}: {holder} held it for {WAIT_S} s"
                    raise TimeoutError(message) from None
                time.sleep(POLL_S)
            else:
                break
        yield


@contextmanager
def shared(store: Path) -> Iterator[None]:
    """Hold the store's lock shared, as a build does from its start until its index is in.

    Wait for a prune; raise TimeoutError, naming the lock, after WAIT_S seconds.
    """
    with locked(lock_of(store), fcntl.LOCK_SH, "vectors.lock_wait", "a prune of the vector cache"):
        yield


@contextmanager
def exclusive(store: Path) -> Iterator[bool]:
    """Hold the store's lock exclusive, as a prune does, unless a build holds it.

    Never wait: say whether the lock is held.
    """
    with lock_of(store).open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held = False
        else:
            held = True
        yield held


# Why a link among indexes is not followed: a cycle of them would not end.
LINK = "a link, which is not followed"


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


TRACER = trace.get_tracer(__name__)


METER = metrics.get_meter(__name__)


VECTORS = METER.create_counter(
    "kb_mcp.vectors", unit="{vector}", description="A prune's vectors, kept or pruned"
)


STORE_SIZE = METER.create_gauge(
    "kb_mcp.vectors.bytes", unit="By", description="The vector cache's size after a prune"
)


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


def shown(path: Path | str) -> str:
    """Write a path as text that every output takes, its bytes not UTF-8 as U+FFFD."""
    return os.fsencode(path).decode(errors="replace")


def said(pruned: Pruned, span: Span, started: float) -> Pruned:
    """Record a prune's outcome on its span and as its event; give it with its seconds."""
    pruned = replace(pruned, seconds=round(time.monotonic() - started, 3))
    span.set_attribute("kb_mcp.outcome", pruned.outcome)
    span.set_attribute("kb_mcp.deleted", pruned.deleted)
    log = structlog.get_logger()
    if pruned.outcome == "pruned":
        log.info("index.pruned", **pruned.model_dump(exclude={"outcome", "file"}))
    elif pruned.outcome == "deferred":
        log.info("index.prune_deferred", reason=pruned.reason)
    else:
        log.warning(
            "index.prune_skipped", outcome=pruned.outcome, reason=pruned.reason, file=pruned.file
        )
    return pruned


def prune(store: Path, index: Path, evaluation_indexes: Path, filled: Filled) -> Pruned:
    """Delete from the store every vector that neither the index nor the evaluation reads.

    Nor any of ``filled.kept``, which the index that the run wrote reads. A file skipped,
    no document, an index that cannot say which vectors it reads, or a folder of the
    evaluation's that cannot be listed holds it back; a build holding the store's lock
    defers it; the store's own failure fails it, nothing deleted.
    """
    started = time.monotonic()
    with TRACER.start_as_current_span("index.prune") as span:
        if filled.skipped or not filled.documents:
            reason = SKIPPED if filled.skipped else NO_DOCUMENT
            return said(Pruned(outcome="held back", reason=reason), span, started)
        with exclusive(store) as held:
            if not held:
                return said(Pruned(outcome="deferred", reason=DEFERRED), span, started)
            keys: dict[Path, set[str]] = {}
            path = evaluation_indexes  # what the listing reads, before any index
            try:
                for path in [index, *indexes_in(evaluation_indexes)]:
                    with reading(path) as reader:
                        keys[path] = reader.keys()
            except OSError as error:
                unlisted = Pruned(
                    outcome="held back", reason=UNLISTED, file=shown(error.filename or path)
                )
                return said(unlisted, span, started)
            except UnavailableIndexError, sqlite3.DatabaseError:
                held_back = Pruned(outcome="held back", reason=UNREADABLE, file=shown(path))
                return said(held_back, span, started)
            read = keys.pop(index) | filled.kept
            evaluation = set().union(*keys.values()) - read
            kept = read | evaluation
            try:
                with opened(store) as cache:
                    alone = cache.count(evaluation)
                    swept = cache.prune(kept)
            except sqlite3.Error as error:
                return said(Pruned(outcome="failed", reason=str(error)), span, started)
        VECTORS.add(swept.kept, {"kb_mcp.outcome": "kept"})
        VECTORS.add(swept.deleted, {"kb_mcp.outcome": "pruned"})
        STORE_SIZE.set(swept.bytes_after)
        pruned = Pruned(
            outcome="pruned",
            kept=swept.kept,
            kept_for_evaluation=alone,
            deleted=swept.deleted,
            bytes_before=swept.bytes_before,
            bytes_after=swept.bytes_after,
            shrinks=swept.shrinks,
            converted=swept.converted,
            reclaimed=swept.shrinks and not swept.unreclaimed,
            reason=swept.unreclaimed,
        )
        return said(pruned, span, started)
