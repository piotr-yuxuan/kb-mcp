"""Pandoc, which writes HTML and org as Markdown, and its conversions so far.

``--sandbox`` keeps pandoc from reading any file but its input, or fetching anything. The
cache's layout and its replacement: docs/reference/data-layout.md, "Pandoc's conversions".
A key holds the whole of pandoc's input, with the converter's name, so a row never stales;
a converter's name stands for one function, as two under one name would share rows.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
from contextlib import contextmanager
from typing import TYPE_CHECKING

import structlog

from kb_mcp.kernel.records import Record

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Sequence
    from pathlib import Path

# Without native divisions and spans, pandoc writes a div or a span as its content; org
# without raw HTML, so that a span of org's is its content too; a transcript's lines stay
# its own, one speaker's turn to a line.
ARGUMENTS = ("--sandbox", "--from=html-native_divs-native_spans", "--to=gfm", "--wrap=none")
ORG = ("--sandbox", "--from=org", "--to=gfm-raw_html", "--wrap=preserve")
VERSION = ("--version",)
TIMEOUT = 120  # seconds for one document
# How long a write to a store of SQLite waits for another run's, in seconds.
WAIT_S = 60
CREATE = (
    "CREATE TABLE IF NOT EXISTS conversions (source TEXT NOT NULL, key TEXT NOT NULL,"
    " markdown TEXT NOT NULL, PRIMARY KEY (source, key))"
)
# The columns of a file whose rows name no source, and how each becomes a row of each source.
FORMER = ["key", "markdown"]
ADOPT = (
    "INSERT INTO conversions (source, key, markdown)"
    " SELECT sources.value, former.key, former.markdown FROM former, json_each(?) AS sources"
)
# The columns that a run reads, so that a schema naming others fails at opening; the write
# lock first, which finds a file that SQLite may not write.
COLUMNS = "SELECT source, key, markdown FROM conversions LIMIT 0"
SETUP = (
    f"BEGIN IMMEDIATE; {CREATE}; {COLUMNS}; COMMIT; "
    "PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL"
)
# SQLite's primary codes of a damaged file; those, exactly, of one that it cannot read or
# may not write, whose extended codes, such as SQLITE_READONLY_DIRECTORY, say nothing of
# the file; the low byte of an extended code, its primary code.
DAMAGED = frozenset({sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB})
UNUSABLE = frozenset({sqlite3.SQLITE_ERROR, sqlite3.SQLITE_READONLY})
PRIMARY = 0xFF


class PandocError(RuntimeError):
    """Pandoc is not on PATH, or gave no Markdown; the message holds no content."""


class Pandoc(Record):
    """The pandoc found on PATH."""

    path: str

    @classmethod
    def find(cls) -> Pandoc:
        """Find pandoc on PATH, or raise ``PandocError`` naming it."""
        path = shutil.which("pandoc")
        if path is None:
            message = "pandoc: not found on PATH; install pandoc 3"
            raise PandocError(message)
        return cls(path=path)

    def markdown(self, html: str) -> str:
        """Write one document's HTML as Markdown."""
        return self.run(ARGUMENTS, html)

    def org_markdown(self, org: str) -> str:
        """Write one document's org as Markdown."""
        return self.run(ORG, org)

    def version(self) -> str:
        """Return the first line of pandoc's version, such as ``pandoc 3.7.0.2``."""
        return self.run(VERSION, "").partition("\n")[0]

    def html_converter(self) -> str:
        """Name how HTML is converted: pandoc's version, then the arguments, one a line."""
        return "\n".join([self.version(), *ARGUMENTS])

    def org_converter(self) -> str:
        """Name how org is converted: pandoc's version, then the arguments, one a line."""
        return "\n".join([self.version(), *ORG])

    def run(self, arguments: Sequence[str], text: str) -> str:
        """Run pandoc on ``text``; raise ``PandocError`` without its messages, which quote."""
        try:
            done = subprocess.run(  # noqa: S603 pandoc found on PATH, fixed arguments
                [self.path, *arguments],
                input=text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired:
            message = f"pandoc: no result within {TIMEOUT} seconds"
            raise PandocError(message) from None
        except OSError as error:
            message = f"pandoc: not run ({type(error).__name__})"
            raise PandocError(message) from None
        if done.returncode != 0:
            message = f"pandoc: exit status {done.returncode}"
            raise PandocError(message)
        return done.stdout


def damaged(error: sqlite3.DatabaseError) -> bool:
    """Say whether an error of SQLite's is that of a damaged file, not of its use or its disk."""
    # An error of the sqlite3 module's own, such as text that it cannot decode, has no code.
    return (getattr(error, "sqlite_errorcode", 0) & PRIMARY) in DAMAGED


class Conversions:
    """One source's Markdown by key, in an open file; ``converted`` and ``reused`` this run."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        source: str,
        converter: Callable[[], str],
        convert: Callable[[str], str],
    ) -> None:
        """Use an open file's rows of ``source``, ``convert`` named by ``converter``."""
        self._connection, self._source = connection, source
        self._converter, self._convert = converter, convert
        self._name: str | None = None
        self._used: set[str] = set()
        self.converted = self.reused = 0

    def markdown(self, html: str) -> str:
        """Give the Markdown of ``html``: from the file, or converted, kept and committed.

        The converter is named at a run's first conversion; when naming it raises, so does
        that conversion, and the next asks again. A conversion that raises keeps no row.
        """
        if self._name is None:
            self._name = self._converter()
        key = hashlib.sha256(f"{self._name}\0{html}".encode()).hexdigest()
        self._used.add(key)
        row = self._connection.execute(
            "SELECT markdown FROM conversions WHERE source = ? AND key = ?", (self._source, key)
        ).fetchone()
        if row is not None:
            self.reused += 1
            return row[0]
        markdown = self._convert(html)
        self._connection.execute(
            "INSERT OR REPLACE INTO conversions (source, key, markdown) VALUES (?, ?, ?)",
            (self._source, key, markdown),
        )
        self._connection.commit()
        self.converted += 1
        return markdown

    def drop_unused(self) -> int:
        """Delete the source's rows that this run did not use, no other's; return how many."""
        deleted = self._connection.execute(
            "DELETE FROM conversions"
            " WHERE source = ? AND key NOT IN (SELECT value FROM json_each(?))",
            (self._source, json.dumps(list(self._used))),
        ).rowcount
        self._connection.commit()
        return deleted


def delete(path: Path) -> None:
    """Delete the store at ``path``, with its ``-wal`` and ``-shm``."""
    for suffix in ("", "-wal", "-shm"):
        path.with_name(f"{path.name}{suffix}").unlink(missing_ok=True)


@contextmanager
def opened(
    path: Path,
    converter: Callable[[], str],
    convert: Callable[[str], str],
    *,
    source: str,
    adopted: Collection[str],
) -> Iterator[Conversions]:
    """Open the file at ``path`` for the rows of ``source``; close it after use.

    Rows that name no source become rows of each of ``adopted``. A damaged or unusable file
    is replaced with an empty one; damage found during use deletes it and re-raises.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=WAIT_S)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
            held = [row[1] for row in connection.execute("PRAGMA table_info(conversions)")]
            if held == FORMER:
                connection.execute("ALTER TABLE conversions RENAME TO former")
                connection.execute(CREATE)
                connection.execute(ADOPT, (json.dumps(list(adopted)),))
                taken = connection.execute("SELECT count(*) FROM former").fetchone()[0]
                connection.execute("DROP TABLE former")
                structlog.get_logger().info(
                    "prepare.cache_adopted", sources=list(adopted), rows=taken
                )
            connection.commit()
            connection.executescript(SETUP)
            checked = connection.execute("PRAGMA integrity_check").fetchall()
        except sqlite3.DatabaseError as error:
            if error.sqlite_errorcode not in UNUSABLE and not damaged(error):
                raise
            damage = error.sqlite_errorname
        except UnicodeDecodeError:
            # SQLite's report quotes a name of the schema that is no longer UTF-8.
            damage = "UnicodeDecodeError"
        else:
            damage = None if checked == [("ok",)] else "integrity_check"
        if damage is not None:
            connection.close()
            delete(path)
            structlog.get_logger().warning("prepare.cache_replaced", reason=damage)
            connection = sqlite3.connect(path, timeout=WAIT_S)
            connection.executescript(SETUP)
        try:
            yield Conversions(connection, source, converter, convert)
        except sqlite3.DatabaseError as error:
            if damaged(error):
                connection.close()
                delete(path)
            raise
    finally:
        connection.close()
