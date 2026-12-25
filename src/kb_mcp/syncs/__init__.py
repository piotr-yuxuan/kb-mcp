"""What ties the concepts together: each file calls what they decide, and decides nothing."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from kb_mcp.consent import Consent, is_here, keep
from kb_mcp.copy import Copy
from kb_mcp.search import Search
from kb_mcp.world import database, http
from kb_mcp.world.model import Model

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterator

    from kb_mcp.world.settings import Machine, Settings


LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Run:
    """One start of the program: the concepts that it works on, and the one file that holds them."""

    machine: Machine
    settings: Settings
    kept: sqlite3.Connection
    copy: Copy
    search: Search
    model: Model
    consent: Consent
    tell: Callable[[str], None]


@contextmanager
def opened(
    machine: Machine,
    settings: Settings,
    yes: frozenset[str] = frozenset(),
    tell: Callable[[str], None] = LOG.info,
) -> Iterator[Run]:
    """Open what a run works on; `yes` names the servers to which I let text go during it."""
    folder = settings.folder.resolve()
    keep(folder, machine.home.resolve(), database.followed_by_git(folder))
    here = is_here(settings.model_url)
    with (
        database.opened(folder, database.KNOWLEDGE) as kept,
        http.client(here=here, transport=machine.transport) as asking,
    ):
        yield Run(
            machine=machine,
            settings=settings,
            kept=kept,
            copy=Copy(kept),
            search=Search(kept, settings.model),
            model=Model(
                settings.model_url, settings.model, asking, settings.model_key, machine.wait
            ),
            consent=Consent(yes),
            tell=tell,
        )
