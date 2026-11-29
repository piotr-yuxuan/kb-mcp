"""Confluence's and Jira's preparer: one source's documents written into the mirror."""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from kb_mcp.kernel.records import Outcome, OutcomeWarning, Problem
from kb_mcp.mirror import conversions
from kb_mcp.mirror.conversions import Pandoc, PandocError
from kb_mcp.sources.atlassian.fetch.adapters.raw_store import RawStore
from kb_mcp.sources.atlassian.fetch.domain.content import DOCUMENT_CLASSES, Page
from kb_mcp.sources.atlassian.fetch.domain.names import PROJECT, SPACE
from kb_mcp.sources.atlassian.prepare.app.prepare import prepare_atlassian

if TYPE_CHECKING:
    from collections.abc import Mapping

    from kb_mcp.config.settings import Settings
    from kb_mcp.sources.atlassian.prepare.app.prepare import AtlassianCounts, Classes
    from kb_mcp.sources.stages import SourceRun

# What a dry run says of these sources: a count needs a lookup without converting.
NOT_COUNTED = "not counted: a dry run of this source converts nothing, and cannot tell"


def prepared_here(run: SourceRun) -> tuple[dict[str, Classes], dict[str, str | None]]:
    """Give each source that this module prepares its document classes, then its site, by name.

    The run's source among them.
    """
    prepared = [each for each in run.sources if __name__ in each.connector.preparers]
    return (
        {
            each.name: tuple(
                known
                for known in DOCUMENT_CLASSES
                if known.document_type in each.connector.document_types
            )
            for each in prepared
        },
        {each.name: getattr(run.settings.sources, each.name).site for each in prepared},
    )


def preflight(run: SourceRun) -> str | None:
    """Refuse a connector whose scope types are not a space's or a project's, by name.

    A site of two sources of pages is refused too, naming them.
    """
    unknown = [
        each.name for each in run.source.connector.scope_types if each not in (SPACE, PROJECT)
    ]
    sources, sites = prepared_here(run)
    site = sites[run.source.name]
    spaced = [name for name, each in sources.items() if Page in each and sites[name] == site]
    if unknown:
        return f"scope types {', '.join(unknown)}: not a space's or a project's, whole"
    if len(spaced) > 1:
        return f"sources {', '.join(spaced)}: two sources of the pages of one site"
    return None


def prepare(run: SourceRun) -> Outcome[AtlassianCounts]:
    """Prepare the document types of the run's source, unless a dry run, with the pandoc found now.

    A dry run ends not run, with no counts, and a warning that says why.
    """
    if run.dry_run:
        return Outcome(
            ending="not run", warnings=(OutcomeWarning(where=run.source.name, reason=NOT_COUNTED),)
        )
    try:
        pandoc = Pandoc.find()
    except PandocError as error:
        structlog.get_logger().error("prepare.pandoc_missing", reason=str(error))
        return Outcome.of(problems=(Problem(where="pandoc", reason=str(error)),))
    sources, sites = prepared_here(run)
    return prepare_source(run.settings, sites, pandoc, run.source.name, sources)


def prepare_source(
    settings: Settings,
    sites: Mapping[str, str | None],
    pandoc: Pandoc,
    source: str,
    sources: Mapping[str, Classes],
) -> Outcome[AtlassianCounts]:
    """Prepare a source's documents from the raw store, among those of ``sources``; say why not.

    The data folder's cache of pandoc's conversions is open for this mirror alone, on the
    rows of ``source``.
    """
    log = structlog.get_logger()
    with conversions.opened(
        settings.conversions,
        pandoc.html_converter,
        pandoc.markdown,
        source=source,
        adopted=tuple(sources),
    ) as cache:
        outcome = prepare_atlassian(
            RawStore(settings.raw, source), settings.docs, sites, cache, sources
        )
    for each in (*outcome.problems, *outcome.warnings):
        log.warning("prepare.not_mirrored", source=source, where=each.where, reason=each.reason)
    if outcome.problems:
        log.warning("prepare.nothing_removed", source=source, problems=len(outcome.problems))
    return outcome
