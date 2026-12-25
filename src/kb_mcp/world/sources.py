"""The kinds of source that can be read, each by the one module that knows it."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world import files, site
from kb_mcp.world.chat import Chat
from kb_mcp.world.confluence import Confluence
from kb_mcp.world.jira import Jira
from kb_mcp.world.worklog import WorkLog

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable

    from kb_mcp.copy import Document, Shown, Source
    from kb_mcp.world.site import Site


class Reader(Protocol):
    """What reads one source, and never writes to it."""

    made_by: str

    def list(self, key: str, held: Collection[str]) -> Shown:
        """Give all that the scope shows, or raise.

        `held` are the refs that it showed the last time, for a source whose lists leave some out.
        """

    def fetch(self, ref: str) -> Document:
        """Read one document that the last list named."""

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the source sent for it."""


# Those that are read over the network, as me, and those that lie in a folder of this machine.
SITES = {reader.kind: reader for reader in (Confluence, Jira)}
FOLDERS = {reader.kind: reader for reader in (WorkLog, Chat)}
KINDS = SITES | FOLDERS


def location(kind: str, said: str, home: Path) -> str:
    """Give the site or the folder of a source as it is kept, from what I typed."""
    if kind in SITES:
        return site.address(said)
    folder = files.folder(said, home)
    if not folder.is_dir():
        message = f"{folder} is no folder: give the one that holds the source."
        raise RefusedError(message)
    return str(folder)


def keys(kind: str, location: str, said: Collection[str]) -> list[str]:
    """Give the keys of scopes as they are kept, from what I typed; for a folder, all by default."""
    if said:
        return [KINDS[kind].key(one) for one in said]
    if kind in SITES:
        message = f"Name what to follow at {location}, such as {SITES[kind].SUCH_AS}."
        raise RefusedError(message)
    return FOLDERS[kind].keys(location)


def never_written_to(path: Path, read: Iterable[Source]) -> None:
    """Refuse to write in the folder of a source."""
    for source in read:
        if source.kind in FOLDERS and path.resolve().is_relative_to(
            Path(source.location).resolve()
        ):
            message = (
                f"{path} lies in {source.location}, a source, which is only ever read: name"
                " another place."
            )
            raise RefusedError(message)


def reader(source: Source, open_site: Callable[[str], Site]) -> Reader:
    """Give what reads this source; `open_site` opens a site by its address."""
    if source.kind in SITES:
        return SITES[source.kind](source.name, open_site(source.location))
    return FOLDERS[source.kind](source.name, source.location)
