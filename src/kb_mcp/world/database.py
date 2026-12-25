"""The two files that everything is kept in, readable by me alone.

SQLite answers what each store would else decide for itself: who writes while others read, how
long a second writer waits, and that a change is whole or did not happen. Each statement is kept
at once, and those of `together` as one: so nothing is held back from others while a server is
waited for.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import TYPE_CHECKING

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

KNOWLEDGE = "kb.sqlite"
SIGN_INS = "sign-in.sqlite"
# Raised when a table changes in a way that its concept cannot read.
FORMAT = 1
WAIT_S = 30
# What stops a file from being used, by SQLite's codes; any other error is a fault of the program.
TROUBLES = {
    sqlite3.SQLITE_BUSY: "another kb-mcp is writing there; ask again once it has ended",
    sqlite3.SQLITE_FULL: "the disk is full; make room, then do the same again",
    sqlite3.SQLITE_READONLY: "nothing can be written there; see who may",
    sqlite3.SQLITE_IOERR: "the disk does not answer; see that it is connected",
    sqlite3.SQLITE_CANTOPEN: "a file of it cannot be opened; see who may write there",
    sqlite3.SQLITE_CORRUPT: "a file of it is damaged; name another, and read your sources again",
    sqlite3.SQLITE_NOTADB: "a file in it is not kb-mcp's; name another folder",
}
# What the program before this one kept in its data directory.
OLD = ("raw", "docs", "index.sqlite", "vectors.sqlite", "runs", "conversions.sqlite")


def refuse_another_s(folder: Path) -> None:
    """Refuse a folder that holds something, and nothing of this program's."""
    if not folder.exists() or (folder / KNOWLEDGE).exists():
        return
    if not folder.is_dir():
        message = f"{folder} is a file: name a folder with --data-dir."
        raise RefusedError(message)
    if any((folder / name).exists() for name in OLD):
        message = (
            f"{folder} holds the copy that kb-mcp made before version 0.2, which this version"
            " neither reads nor changes. Keep it, and name another folder with --data-dir or"
            " KB_MCP_DATA_DIR; then follow your sources again and refresh."
        )
        raise RefusedError(message)
    if any(folder.iterdir()):
        message = f"{folder} holds files that are not kb-mcp's: name an empty folder, or a new one."
        raise RefusedError(message)


def followed_by_git(folder: Path) -> Path | None:
    """Give the working tree that a folder lies in, if it lies in one."""
    return next((one for one in (folder, *folder.parents) if (one / ".git").exists()), None)


@contextmanager
def opened(folder: Path, name: str) -> Iterator[sqlite3.Connection]:
    """Open one of the two files, making it where there is none."""
    path = folder / name
    try:
        refuse_another_s(folder)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.chmod(0o600)
    except OSError as error:
        message = f"{folder} cannot be used ({error.strerror}): name another with --data-dir."
        raise RefusedError(message) from None
    kept = sqlite3.connect(
        path,
        timeout=WAIT_S,
        autocommit=True,
        check_same_thread=False,
        # Those who read a site at once share its sign-in: a statement kept for the next one would
        # be given to two of them, and each would take rows that are the other's.
        cached_statements=0,
    )
    try:
        found = kept.execute("PRAGMA user_version").fetchone()[0]
        if found not in (0, FORMAT):
            message = (
                f"{path} has the format {found}, and this version of kb-mcp reads {FORMAT}:"
                " run the version that wrote it, or name another folder with --data-dir."
            )
            raise RefusedError(message)
        if not found:
            kept.execute("PRAGMA journal_mode = WAL")
            kept.execute(f"PRAGMA user_version = {FORMAT}")
        kept.execute("PRAGMA synchronous = NORMAL")
        kept.execute("PRAGMA foreign_keys = ON")
        # What is removed is written over, and not only passed over by whoever reads.
        kept.execute("PRAGMA secure_delete = ON")
        yield kept
    except sqlite3.DatabaseError as error:
        # The code says what happened in its last eight bits, and where in those before.
        trouble = TROUBLES.get(getattr(error, "sqlite_errorcode", 0) & 0xFF)
        if trouble is None:
            raise
        # Whoever has both files open may hear of the other one here: they stand in one folder.
        message = f"{folder} cannot be used: {trouble}."
        raise RefusedError(message) from error
    finally:
        kept.close()


@contextmanager
def together(kept: sqlite3.Connection, begin: str = "BEGIN IMMEDIATE") -> Iterator[None]:
    """Have all that is written in here be kept, or none of it: no server is waited for in it."""
    kept.execute(begin)
    try:
        yield
    except BaseException:
        # A disk that is full has made SQLite undo it all by itself.
        if kept.in_transaction:
            kept.execute("ROLLBACK")
        raise
    kept.execute("COMMIT")


@contextmanager
def for_good(kept: sqlite3.Connection) -> Iterator[None]:
    """Have what is removed in here leave the files as well, once whoever reads them has done."""
    with together(kept):
        yield
    # Beside the file stands another, of what was written last: it would hold the words still.
    kept.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def still(kept: sqlite3.Connection) -> AbstractContextManager[None]:
    """Have all that is read in here be as at one moment, whatever another run writes meanwhile."""
    return together(kept, "BEGIN")
