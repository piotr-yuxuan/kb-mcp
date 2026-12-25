"""The two files that everything is kept in, readable by me alone.

SQLite answers what each store would else decide for itself: who writes while others read, how
long a second writer waits, and that a change is whole or did not happen.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import TYPE_CHECKING

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

KNOWLEDGE = "kb.sqlite"
SIGN_INS = "sign-in.sqlite"
# Raised when a table changes in a way that its concept cannot read.
FORMAT = 1
WAIT_S = 30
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
    """Open one of the two files, making it where there is none; what is not committed is undone."""
    refuse_another_s(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / name
    path.touch(mode=0o600)
    path.chmod(0o600)
    kept = sqlite3.connect(path, timeout=WAIT_S, check_same_thread=False)
    try:
        found = kept.execute("PRAGMA user_version").fetchone()[0]
        if found not in (0, FORMAT):
            message = (
                f"{path} has the format {found}, and this version of kb-mcp reads {FORMAT}:"
                " run the version that wrote it, or name another folder with --data-dir."
            )
            raise RefusedError(message)
        kept.execute(f"PRAGMA user_version = {FORMAT}")
        kept.execute("PRAGMA journal_mode = WAL")
        kept.execute("PRAGMA foreign_keys = ON")
        yield kept
    finally:
        kept.close()
