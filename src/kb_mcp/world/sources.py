"""The kinds of source that can be read, each by the one module that knows it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world import site
from kb_mcp.world.confluence import Confluence

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from kb_mcp.copy import Document, Source
    from kb_mcp.world.site import Site


class Reader(Protocol):
    """What reads one source; it lists a scope whole, or raises."""

    made_by: str

    def list(self, key: str, held: Collection[str]) -> dict[str, str]:
        """Give the revision of each document that the scope shows, by its ref.

        `held` are the refs that it showed the last time, for a source whose lists leave some out.
        """

    def fetch(self, ref: str) -> Document:
        """Read one document that the last list named."""

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the source sent for it."""


SITES = {"confluence": Confluence}


def place(kind: str, said: str) -> str:
    """Give the place of a source as it is kept, from what I typed."""
    if kind not in SITES:
        message = f"There is no kind of source {kind}: it is one of {', '.join(SITES)}."
        raise RefusedError(message)
    return site.address(said)


def key(kind: str, said: str) -> str:
    """Give the key of a scope as it is kept, from what I typed."""
    return SITES[kind].key(said)


def reader(source: Source, at: Callable[[str], Site]) -> Reader:
    """Give what reads this source; `at` opens a site by its address."""
    return SITES[source.kind](source.name, at(source.place))
