"""Folders that I name, and the files of one that is read in place, and never written to."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from os import stat_result

LARGEST_FILE_BYTES = 32 * 2**20


def folder(said: str, home: Path) -> Path:
    """Give the folder that I typed, where ~ is my home."""
    path = Path(said)
    if path.parts and path.parts[0] == "~":
        path = home.joinpath(*path.parts[1:])
    return path.absolute()


def see_new(path: Path) -> None:
    """Refuse to write over a file, or in a folder that is not there."""
    if path.exists(follow_symlinks=False):
        message = f"{path} is there already: name a new file, since none is ever written over."
        raise RefusedError(message)
    if not path.parent.is_dir():
        message = f"{path.parent} is no folder: name a file in one that is there."
        raise RefusedError(message)


def write_new(path: Path, said: str) -> None:
    """Write a file that was not there, or say that it cannot be written."""
    try:
        with path.open("x", encoding="utf-8") as written:
            written.write(said)
    except OSError as error:
        message = f"{path} cannot be written ({type(error).__name__})."
        raise RefusedError(message) from None


def read(root: Path, path: Path) -> str:
    """Give the text of a file, or say by its path, and with none of its words, what is wrong."""
    named = path.relative_to(root)
    try:
        if not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            message = f"{named} is a link that leads out of {root}, and is not followed"
            raise RefusedError(message)
        if path.stat().st_size > LARGEST_FILE_BYTES:
            message = f"{named} is larger than {LARGEST_FILE_BYTES // 2**20} MiB"
            raise RefusedError(message)
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        message = f"{named} is not in UTF-8"
        raise RefusedError(message) from None
    except (OSError, RuntimeError) as error:
        message = f"{named} cannot be read in {root} ({type(error).__name__}): is its disk there?"
        raise RefusedError(message) from None


def seen(root: Path, path: Path) -> stat_result:
    """Give when a file was saved, and how long it is."""
    try:
        return path.stat()
    except (OSError, RuntimeError) as error:
        message = f"{path.relative_to(root)} cannot be seen in {root} ({type(error).__name__})"
        raise RefusedError(message) from None


def digest(said: bytes) -> str:
    """Give what changes when these bytes do."""
    return hashlib.sha256(said).hexdigest()[:16]


def under(root: Path, names: tuple[str, ...], suffix: str) -> list[Path]:
    """List the files with this ending below some folders, in the order of their paths.

    A folder that cannot be listed is a fault, and never one that holds nothing.
    """
    found: list[Path] = []

    def fail(error: OSError) -> None:
        message = f"{error.filename} cannot be listed ({type(error).__name__})"
        raise RefusedError(message)

    if not root.is_dir():
        message = f"{root} is not there, or is no folder: is its disk there?"
        raise RefusedError(message)
    for name in names:
        if (root / name).is_dir():
            for folder, _, files in (root / name).walk(on_error=fail):
                found.extend(folder / one for one in files if one.endswith(suffix))
    return sorted(one for one in found if not _passed_over(one.relative_to(root).parts))


def _passed_over(parts: tuple[str, ...]) -> bool:
    """Say whether an editor or a system left this here for itself."""
    return any(part.startswith((".", "#")) or part.endswith("~") for part in parts)
