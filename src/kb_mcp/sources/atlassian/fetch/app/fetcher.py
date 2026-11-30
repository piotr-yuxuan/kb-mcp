"""Confluence's and Jira's fetcher: one source's scopes fetched into the raw store.

Both connectors name this module, a ``Fetcher``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from kb_mcp.kernel.fields import RepresentationError
from kb_mcp.kernel.names import StoreBusyError
from kb_mcp.kernel.records import Outcome, Problem
from kb_mcp.sources.atlassian import (
    DEFAULT_MAX_FILE_MB,
    MAX_FILE_MB_FLAG,
    SINCE_FLAG,
    SPACE,
    UNTIL_FLAG,
    PeriodError,
    moment,
)
from kb_mcp.sources.atlassian.fetch.adapters.raw_store import RawStore
from kb_mcp.sources.atlassian.fetch.adapters.sign_in import choose_sign_in
from kb_mcp.sources.atlassian.fetch.app.fetching import FetchConfiguration, plan_fetch, run_fetch
from kb_mcp.sources.atlassian.fetch.domain.content import Space
from kb_mcp.sources.atlassian.fetch.domain.coverage import Scope
from kb_mcp.sources.atlassian.fetch.domain.files import MEBIBYTE

if TYPE_CHECKING:
    from kb_mcp.sources.atlassian.fetch.app.fetching import FetchCounts
    from kb_mcp.sources.stages import SourceRun

# What to do while another run writes the raw store.
BUSY = "another run is writing it; try again once that run ends"


def configuration_of(run: SourceRun) -> FetchConfiguration:
    """Read what ``run`` fetches: each key of each scope type that its table lists, its period.

    The list is the setting that the scope type's option replaces. Raises KeyError for an
    option that ``run.options`` does not hold, so that a flag renamed cannot read as not given.
    """
    options, now = run.options, run.now()
    since, until = options[SINCE_FLAG], options[UNTIL_FLAG]
    return FetchConfiguration(
        scopes=[
            Scope(source=run.source.name, type=scope_type, key=key)
            for scope_type in run.source.connector.scope_types
            if scope_type.option is not None and scope_type.option.setting is not None
            for key in getattr(run.source_table, scope_type.option.setting)
        ],
        max_file_bytes=(options[MAX_FILE_MB_FLAG] or DEFAULT_MAX_FILE_MB) * MEBIBYTE,
        since=moment(since, now, SINCE_FLAG) if since else None,
        until=moment(until, now, UNTIL_FLAG) if until else None,
    )


def preflight(run: SourceRun) -> str | None:
    """Say why the fetch cannot start: an --until before --since, or a store's record not read.

    It reads what is covered and, for a source of spaces, what answered as gone and the
    joined documents still to fetch of each space that the fetch lists, so that a damaged
    record of another space stops nothing.
    """
    store = RawStore(run.settings.raw, run.source.name)
    try:
        configuration = configuration_of(run)
        configuration.windows(store.coverage(), run.now())
        if SPACE in run.source.connector.scope_types:
            store.tombstones()
            keys = {scope.key for scope in configuration.scopes}
            for space in store.spaces():
                if isinstance(space, Space) and space.key in keys:
                    store.pending(space.id)
    except (PeriodError, RepresentationError) as error:
        return str(error)
    return None


def fetch(run: SourceRun) -> Outcome[FetchCounts]:
    """Fetch what changed of the run's source, or in a dry run plan it; say what went wrong.

    What ``preflight`` refuses may still come once the run began: a period read at a
    later fetch's start, a record damaged since, or one that ``preflight`` leaves to the
    run. It fails this fetch alone, a problem by the source, as another run writing the
    raw store fails it before it starts, a problem by the raw store.
    """
    try:
        configuration = configuration_of(run)
        source = configuration.source
        signing = choose_sign_in(run.settings, source)
        if not run.dry_run:
            signing.adopt_former()
        act = plan_fetch if run.dry_run else run_fetch
        outcome = act(run.settings, configuration, run.now, run.sleep)
    except StoreBusyError:
        structlog.get_logger().error(
            "fetch.store_busy", source=run.source.name, store=str(run.settings.raw), hint=BUSY
        )
        return Outcome.of(problems=(Problem(where="raw store", reason=BUSY),))
    except (PeriodError, RepresentationError) as error:
        structlog.get_logger().error("fetch.refused", source=run.source.name, reason=str(error))
        return Outcome.of(problems=(Problem(where=run.source.name, reason=str(error)),))
    if outcome.ending == "sign in again":
        structlog.get_logger().error("fetch.sign_in_needed", source=source, hint=signing.again)
    return outcome
