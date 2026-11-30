"""A fetch of documented responses through the tests' fake site, at fixed times.

``fetched(data)`` points the home and the XDG folders under ``data``, and keeps none of
the variables that the settings read, so that it reads and writes nothing of the user's
when it runs as a script, outside pytest's fixtures. It seeds the formats of before: a
coverage entry without its scope type, a tombstone as plan 056 found them, and the
session kept before sessions were a site's; then it fetches Confluence's space, then
Jira's project, by the fetcher that the connectors name. Plan 078's digest compares
what it writes under ``data`` at two commits; the raw store's tests read it.
"""

from __future__ import annotations

import os
import pkgutil
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from kb_mcp.sources.atlassian.declared import CONFLUENCE, JIRA
from kb_mcp.sources.atlassian.fetch.adapters import http
from kb_mcp.sources.atlassian.fetch.adapters.raw_store import RawStore
from kb_mcp.sources.atlassian.fetch.adapters.session_file import COOKIES, write_cookies
from kb_mcp.sources.declaration import Source
from kb_mcp.sources.registry import SOURCES
from kb_mcp.sources.stages import SourceRun
from tests.composed import MODEL
from tests.conftest import OTEL, PREFIX
from tests.samples import v2_space
from tests.test_fetching import HOST, PAGES, POSTS, SITE, FakeSite

if TYPE_CHECKING:
    from pathlib import Path

    from kb_mcp.kernel.names import Ending

# When each fetch starts: Confluence's, then Jira's, an hour later.
STARTS = {
    CONFLUENCE: datetime(2026, 10, 22, 9, tzinfo=UTC),
    JIRA: datetime(2026, 10, 22, 10, tzinfo=UTC),
}
# The home and the XDG folders, under the data folder.
HOMES = {
    "HOME": "home",
    "XDG_CACHE_HOME": "home/.cache",
    "XDG_CONFIG_HOME": "home/.config",
    "XDG_DATA_HOME": "home/.local/share",
    "XDG_STATE_HOME": "home/.local/state",
}
# The space's entry as plan 056 found them: no scope type, no time but its period's.
FORMER_COVERAGE = (
    '[{"source": "confluence", "key": "MFS",'
    ' "start": "2026-10-15T09:00:00+00:00", "end": "2026-10-20T09:00:00+00:00"}]'
)
# A page of the space, by its id, gone from its listing, as plan 056 found them.
FORMER_TOMBSTONES = (
    '[{"kind": "pages", "id": "1004", "space": "196613", "first_gone": null, "confirmed": false}]'
)


def fetched(data: Path) -> list[Ending]:
    """Seed the formats of before under ``data``, fetch the space, then the project.

    Give each fetch's ending. The space was listed before without the page ``1001``,
    which then joins it.
    """
    endings: list[Ending] = []
    fake = FakeSite()
    with pytest.MonkeyPatch.context() as patch:
        for name, folder in HOMES.items():
            patch.setenv(name, str(data / folder))
        for name in [each for each in os.environ if each.upper().startswith((PREFIX, OTEL))]:
            patch.delenv(name)
        patch.setattr(http, "client", lambda *_: fake.client())
        settings = MODEL(
            data_dir=data,
            sources={
                "confluence": {"spaces": ["MFS"], "site": SITE},
                "jira": {"projects": ["PRB"], "site": SITE},
            },
        )
        store = RawStore(settings.raw, CONFLUENCE.name)
        with store.writing():
            store.put_space(v2_space(), [PAGES["1002"], PAGES["1003"]], [POSTS["1101"]], [])
        (settings.raw / "coverage.json").write_text(FORMER_COVERAGE, "utf-8")
        (settings.raw / "tombstones.json").write_text(FORMER_TOMBSTONES, "utf-8")
        write_cookies(settings.session / COOKIES, [{"name": "s", "value": "v", "domain": HOST}])
        for declared, start in STARTS.items():
            run = SourceRun(
                source=Source(name=declared.name, connector=declared),
                sources=SOURCES,
                settings=settings,
                source_table=getattr(settings.sources, declared.name),
                options=dict.fromkeys(declared.flags),
                now=lambda start=start: start,
                sleep=lambda _: None,
                dry_run=False,
            )
            fetcher = pkgutil.resolve_name(str(declared.fetcher))
            endings.append(fetcher.fetch(run).ending)
    return endings
