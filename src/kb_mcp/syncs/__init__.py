"""What ties the concepts together: each file calls what they decide, and decides nothing."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any

from kb_mcp.consent import Consent, before_keeping, is_here
from kb_mcp.copy import Copy
from kb_mcp.evaluation import Evaluation
from kb_mcp.person import Persons
from kb_mcp.search import Limits, Search
from kb_mcp.world import database, http
from kb_mcp.world.model import Model

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

    from kb_mcp.world.settings import Machine, Settings


# The tags of a passage that say where it stands and whom it concerns, and no fact of its source.
SCOPE, WHO = "scope", "who"


def tag_who(known_by: str, role: str = "") -> str:
    """Write who somebody is, in one role or in any, for a passage and for a question alike."""
    return f"{role} {known_by}" if role else known_by


@dataclass(frozen=True, slots=True)
class Run:
    """One start of the program, and the concepts that it works on, all kept in one file.

    `together` has what is written within it be whole, or not be; `for_good` has what is removed
    leave the disk too; `still` has what is read within it be as at one moment.
    """

    machine: Machine
    settings: Settings
    limits: Limits
    together: Callable[[], AbstractContextManager[None]]
    for_good: Callable[[], AbstractContextManager[None]]
    still: Callable[[], AbstractContextManager[None]]
    copy: Copy
    search: Search
    persons: Persons
    evaluation: Evaluation
    tell: Callable[[str], None]
    _model: Model
    _consent: Consent

    def allowed_model(self) -> Model:
        """Give the model, once it is sure that I let text go to its server."""
        self._consent.before_sending(self._model.server, self._model.hands_on_to)
        return self._model

    @contextmanager
    def apart(self) -> Iterator[Run]:
        """Open the same file once more, for one of several who ask at the same time."""
        with _kept(self.settings.folder.resolve()) as kept:
            yield replace(self, **kept)


@contextmanager
def _kept(folder: Path) -> Iterator[dict[str, Any]]:
    """Open the file, and give the concepts that keep their state there."""
    with database.opened(folder, database.KNOWLEDGE) as kept:
        yield {
            "together": partial(database.together, kept),
            "for_good": partial(database.for_good, kept),
            "still": partial(database.still, kept),
            "copy": Copy(kept),
            "search": Search(kept),
            "persons": Persons(kept),
            "evaluation": Evaluation(kept),
        }


@contextmanager
def opened(
    machine: Machine,
    settings: Settings,
    yes: frozenset[str],
    tell: Callable[[str], None],
) -> Iterator[Run]:
    """Open what a run works on; `yes` names the servers to which I let text go during it."""
    folder = settings.folder.resolve()
    before_keeping(folder, machine.home.resolve(), database.followed_by_git(folder))
    here = is_here(settings.model_url)
    limits = Limits.read(settings.limits)
    with (
        _kept(folder) as kept,
        http.opened(here=here, transport=machine.transport) as client,
    ):
        yield Run(
            machine=machine,
            settings=settings,
            limits=limits,
            **kept,
            tell=tell,
            _model=Model(
                settings.model_url, settings.model, client, settings.model_key, machine.wait
            ),
            _consent=Consent(yes),
        )
