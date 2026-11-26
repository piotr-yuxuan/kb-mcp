"""A source's part in the stages: its fetcher, if any, and its preparers, one interface each.

A declaration names each by module path: a module whose functions take the run by position.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, InstanceOf

from kb_mcp.config.settings import Settings
from kb_mcp.kernel.records import Record
from kb_mcp.sources.declaration import Source

if TYPE_CHECKING:
    from kb_mcp.kernel.records import Outcome


class Check(Record):
    """One check: what it looked at, what it found, and what that means.

    ``state`` says that all is well, that the user must sign in again, or that something fails.
    """

    name: str
    found: str
    state: Literal["well", "sign in again", "failed"] = "well"


class SourceRun(Record):
    """What a fetcher or a preparer runs with: its source, the settings, table, options, a dry run.

    ``sources`` are every source configured; ``source_table``, its ``[sources.<name>]``;
    ``options``, its fetch's values by flag, None when not given, and empty for a preparer;
    ``now`` and ``sleep``, the clock and the pause between requests.
    """

    source: InstanceOf[Source]
    sources: tuple[InstanceOf[Source], ...]
    settings: Settings
    source_table: BaseModel
    options: Mapping[str, object]
    now: Callable[[], datetime]
    sleep: Callable[[float], None]
    dry_run: bool


@runtime_checkable
class Fetcher(Protocol):
    """A source's fetcher: it brings a system's changes into the store that it owns."""

    def preflight(self, run: SourceRun, /) -> str | None:
        """Say what the fetch cannot go on with, read from disk: its unit then fails alone."""

    def fetch(self, run: SourceRun, /) -> Outcome:
        """Fetch what changed, or in a dry run say what it would fetch; say how it ended."""


@runtime_checkable
class Preparer(Protocol):
    """A source's preparer: it writes the source's documents through the mirror."""

    def preflight(self, run: SourceRun, /) -> str | None:
        """Say what the preparer cannot go on with, read from disk: its unit then fails alone."""

    def prepare(self, run: SourceRun, /) -> Outcome:
        """Write the source's documents, or count what a dry run would; say how it ended."""
