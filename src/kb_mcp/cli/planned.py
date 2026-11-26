"""Each unit of a run as its stage does it, with its sources, and whether a run may resume.

A fetcher or a preparer is loaded by its path for the run that uses it, never for --help.
"""

from __future__ import annotations

import pkgutil
import time
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import FETCH, PREPARE
from kb_mcp.cli.domain.sources import fetch_flags, refusals
from kb_mcp.cli.recorded import RunRecord, SourcesRefusedError, whole_planned
from kb_mcp.cli.runs import Planned, keyed, resume_refused, resume_said, units_of
from kb_mcp.config.settings import values_of, without_secrets
from kb_mcp.kernel.fields import RepresentationError
from kb_mcp.kernel.names import RefusedError
from kb_mcp.sources.stages import Fetcher, Preparer, SourceRun

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping, Sequence

    from kb_mcp.cli.runs import Configuration, Unit
    from kb_mcp.config.settings import Loaded, Settings
    from kb_mcp.sources.declaration import Source


def loaded[R: (Fetcher, Preparer)](source: Source, path: str, interface: type[R]) -> R:
    """Load a fetcher or a preparer by its path; refuse one that does not load or lacks a method."""
    stage = FETCH if interface is Fetcher else PREPARE
    try:
        found = pkgutil.resolve_name(path)
    except Exception as error:
        message = f"source {source.name!r}: {path}: does not load: {error}"
        raise SourcesRefusedError(message, stage) from error
    if not isinstance(found, interface):
        message = f"source {source.name!r}: {path}: not a {interface.__name__}"
        raise SourcesRefusedError(message, stage)
    return found


def source_planned(unit: Unit, run: SourceRun) -> Planned:
    """Give a source's unit; a fetch is ``refused`` what its light check refuses without secrets."""
    connector = run.source.connector
    if unit.stage == FETCH:
        fetcher = loaded(run.source, str(connector.fetcher), Fetcher)
        secretless = type(run.settings).model_validate(without_secrets(run.settings))
        return Planned(
            unit=unit,
            act=partial(fetcher.fetch, run),
            refused=run.source.refusal(values_of(secretless)),
            preflight=lambda: run.source.refusal(values_of(run.settings)) or fetcher.preflight(run),
        )
    preparer = loaded(run.source, connector.preparers[unit.part], Preparer)
    return Planned(
        unit=unit, act=partial(preparer.prepare, run), preflight=partial(preparer.preflight, run)
    )


def require_configured(
    configuration: Configuration, configured: Mapping[str, Source]
) -> tuple[Unit, ...]:
    """Give a configuration's units; refuse a source no longer ``configured``, or a fetch option."""
    gone = [
        name for names in configuration.sources.values() for name in names if name not in configured
    ]
    if gone:
        message = f"source {gone[0]}: no longer configured"
        raise RefusedError(message)
    fetched = configuration.options.get(FETCH, {})
    declared = fetch_flags(configured[name] for name in configuration.sources.get(FETCH, ()))
    missing = [
        flag for flag, option in declared.items() if option.setting is None and flag not in fetched
    ]
    if missing:
        message = f"options.fetch.{missing[0]}: missing"
        raise RefusedError(message)
    parts = {name: len(each.connector.preparers) for name, each in configured.items()}
    return units_of(configuration, parts)


def planned(
    arguments: argparse.Namespace, configuration: Configuration, settings: Settings
) -> list[Planned]:
    """Give each unit of a configuration as its stage does it, refused as its sources refuse it."""
    by_name = {each.name: each for each in arguments.sources}
    options = configuration.options.get(FETCH, {})
    return [
        whole_planned(arguments, unit, configuration, settings)
        if unit.source is None
        else source_planned(
            unit,
            SourceRun(
                source=by_name[unit.source],
                sources=arguments.sources,
                settings=settings,
                source_table=getattr(settings.sources, unit.source),
                options=(
                    {flag: options.get(flag) for flag in by_name[unit.source].connector.flags}
                    if unit.stage == FETCH
                    else {}
                ),
                now=lambda: datetime.now(UTC),
                sleep=time.sleep,
                dry_run=configuration.dry_run,
            ),
        )
        for unit in require_configured(configuration, by_name)
    ]


def resumption(
    run: str, loaded: Loaded, sources: Sequence[Source], *, remote_allowed: bool
) -> tuple[str | None, str]:
    """Say why a run may not be resumed, by its record, None if it may; then what a resume does."""
    configured = {each.name: each for each in sources}
    try:
        configuration, settings, units, last = RunRecord(loaded.settings.runs / run).read_back(
            loaded.settings, lambda fixed, _: require_configured(fixed, configured)
        )
    except FileNotFoundError:
        return f"run {run}: no record under {loaded.settings.runs}", ""
    except RepresentationError as error:
        return f"run {run}: {error}", ""
    endings = {unit: entry.ending for unit, entry in keyed(last).items()}
    refusal = resume_refused(
        settings, units, endings, data_dir=loaded.settings.data_dir, remote_allowed=remote_allowed
    )
    fetched = [configured[name] for name in configuration.sources.get(FETCH, ())]
    refused = refusals(fetched, values_of(settings))
    return refusal and f"run {run}: {refusal}", resume_said(configuration, units, endings, refused)
