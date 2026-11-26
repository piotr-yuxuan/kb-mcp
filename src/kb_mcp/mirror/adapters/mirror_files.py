"""The files of the Markdown mirror under ``<data>/docs/``, written only when they change.

This is the only code that writes there. A file is written through a hidden file
renamed into place, so that a reader never sees half of it, and only when its bytes
differ, so that a run that changes nothing leaves every file and its time as they were.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from kb_mcp.kernel.records import Record

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from kb_mcp.kernel.names import Detail


class Changes(Record):
    """How many files a run wrote, found unchanged, and removed."""

    written: int
    unchanged: int
    removed: int


class PrepareCounts(Record):
    """What a prepare did: documents prepared, conversions run and reused, files changed.

    ``converted`` counts the conversions pandoc ran, ``reused`` those the cache gave. A
    connector's counts extend it with what its own prepare counts, after these four.
    """

    documents: int
    converted: int
    reused: int
    changes: Changes

    def text(self, _detail: Detail) -> str:
        """Write the counts of documents, of conversions run and reused, of files."""
        return (
            f"documents: {self.documents}\n"
            f"converted by pandoc: {self.converted}\n"
            f"reused from the cache: {self.reused}\n"
            f"files written: {self.changes.written}\n"
            f"files unchanged: {self.changes.unchanged}\n"
            f"files removed: {self.changes.removed}\n"
        )


def regular_files(docs: Path, found: Iterable[Path]) -> set[PurePosixPath]:
    """Return the regular files found, relative to ``docs``."""
    return {PurePosixPath(path.relative_to(docs).as_posix()) for path in found if path.is_file()}


def write_changed(
    docs: Path,
    wanted: Mapping[PurePosixPath, bytes | Path],
    owner: Callable[[Path], set[PurePosixPath]],
    *,
    remove: bool,
    retired: Iterable[PurePosixPath] = (),
) -> Changes:
    """Write each wanted file whose bytes differ, then remove the files not wanted.

    Each wanted file is given by its bytes, or by the path of a file to copy. The files
    removed are among those that ``owner``, the files the caller owns, finds under
    ``docs``; without ``remove``, only the ``retired`` files not wanted are: those of
    documents known to be gone or moved. A folder left empty by a removal goes too.
    """
    written = unchanged = 0
    for relative, content in sorted(wanted.items()):
        target = docs / relative
        data = content.read_bytes() if isinstance(content, Path) else content
        if target.is_file() and target.read_bytes() == data:
            unchanged += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, hidden = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            Path(hidden).replace(target)
        finally:
            Path(hidden).unlink(missing_ok=True)
        written += 1
    unwanted = owner(docs) - set(wanted)
    stale = sorted(unwanted if remove else unwanted & set(retired))
    for relative in stale:
        (docs / relative).unlink()
        folder = (docs / relative).parent
        while folder != docs and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    return Changes(written=written, unchanged=unchanged, removed=len(stale))
