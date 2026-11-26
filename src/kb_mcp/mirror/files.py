"""The mirror's files under ``<data>/docs/``: its documents, each source's file, their writer.

This is the only code that writes there: a file only when its bytes differ, through a
hidden file renamed into place, so that a reader never sees half of it. A prepare's counts
and the instruments of the documents that it builds are here too.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from opentelemetry import metrics

from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.kernel.names import ASSETS
from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import SourceFile

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping

    from kb_mcp.kernel.names import Detail

# Each source's file beside its documents, whose name no reader takes for a document's.
SOURCE_FILE = "_source.json"
KEYS = list(SourceFile.model_fields)
# The keys of a file written before containers were declared.
FORMER_KEYS = [key for key in KEYS if key != "containers"]
DOCUMENT_GLOBS = ("**/*.md",)
METER = metrics.get_meter(__name__)
# A span each would make a run's trace too large.
DOCUMENTS = METER.create_counter(
    "kb_mcp.prepare.documents", unit="{document}", description="Documents built, by outcome"
)
CONVERSION_DURATION = METER.create_histogram(
    "kb_mcp.prepare.conversion.duration", unit="s", description="How long a document's file took"
)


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


def documents(docs: Path, patterns: Iterable[str] = DOCUMENT_GLOBS) -> Iterator[Path]:
    """Yield, sorted, each file under ``docs`` that the patterns find, but under ``assets/``.

    No name on the way to one begins with ``_`` or ``.``.
    """
    for path in sorted({path for pattern in patterns for path in docs.glob(pattern)}):
        names = path.relative_to(docs).parts
        if (
            path.is_file()
            and names[0] != ASSETS
            and not any(name.startswith(("_", ".")) for name in names)
        ):
            yield path


def regular_files(docs: Path, found: Iterable[Path]) -> set[PurePosixPath]:
    """Return the regular files found, relative to ``docs``."""
    return {PurePosixPath(path.relative_to(docs).as_posix()) for path in found if path.is_file()}


def dumped(source_file: SourceFile) -> bytes:
    """Write a source's file: JSON, indented, its keys in order, so that it reads in a diff."""
    return (json.dumps(source_file.model_dump(mode="json"), indent=2) + "\n").encode()


def source_file(docs: Path, source: str) -> SourceFile | None:
    """Read the file of ``source`` of the mirror at ``docs``, None when it has none.

    Raises RepresentationError naming the file and ``kb-mcp prepare`` for one off its
    format, and OSError for one that cannot be read.
    """
    path = f"{source}/{SOURCE_FILE}"
    try:
        data = (docs / path).read_bytes()
    except FileNotFoundError:
        return None
    try:
        fields = Fields(json.loads(data), path)
        if list(fields.value) not in (KEYS, FORMER_KEYS):
            message = f"{path}: keys other than {', '.join(KEYS)}"
            raise RepresentationError(message)
        roles, as_of = fields.object("roles"), fields.object("as_of")
        containers = fields.texts("containers") if "containers" in fields.value else ()
        with fields.refusals():
            return SourceFile(
                roles={name: roles.texts(name) for name in roles.value},
                containers=containers,
                as_of={scope: as_of.time(scope) for scope in as_of.value},
            )
    except ValueError as error:
        # Not UTF-8 or not JSON, whose messages may quote the file; or its own refusal.
        reason = str(error) if isinstance(error, RepresentationError) else f"{path}: not JSON"
        message = f"{reason}; `kb-mcp prepare` writes it again"
        raise RepresentationError(message) from None


def source_files(docs: Path) -> dict[str, SourceFile]:
    """Read the file of each source of the mirror at ``docs`` that has one, by its folder."""
    names = [file.parent.name for file in sorted(docs.glob(f"*/{SOURCE_FILE}"))]
    found = {name: source_file(docs, name) for name in names}
    return {name: each for name, each in found.items() if each is not None}


def write_changed(
    docs: Path,
    wanted: Mapping[PurePosixPath, bytes | Path],
    owner: Callable[[Path], set[PurePosixPath]],
    *,
    remove: bool,
    retired: Iterable[PurePosixPath] = (),
) -> Changes:
    """Write each wanted file whose bytes differ, given or copied from a path; then remove.

    Of the files that ``owner`` finds under ``docs``, those not wanted go; without
    ``remove``, those of ``retired`` alone. A folder left empty goes too.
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
