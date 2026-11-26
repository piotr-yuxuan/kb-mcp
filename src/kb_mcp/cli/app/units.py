"""A run's units, run in their order, each one's last entry written as it ends.

Each unit of a stage per source is a span, ``fetch.source`` or ``prepare.source``, naming
its source, within which its fetcher's or preparer's own spans and events are recorded,
as ``docs/reference/telemetry/fetch.md`` and ``prepare.md`` say; a unit over the whole
records what its use case does. ``run_units`` says the rest.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from itertools import groupby
from typing import TYPE_CHECKING

import structlog
from opentelemetry import trace
from pydantic import AwareDatetime, ConfigDict, Field, InstanceOf
from pydantic_core import to_jsonable_python

from kb_mcp.cli.domain.command import FETCH, PREPARE, WHOLE
from kb_mcp.cli.domain.runs import Recorded, Unit, attempted, followed, keyed
from kb_mcp.kernel.names import Ending, ExitStatus, folded
from kb_mcp.kernel.records import Outcome, Problem, Record

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from kb_mcp.cli.domain.command import Stage
    from kb_mcp.cli.domain.runs import Configuration

TRACER = trace.get_tracer(__name__)
# What each stage per source records, by name, written out so that a search for an event
# finds it: its start, each source's unit, Ctrl-C, its end.
EVENTS = {
    FETCH: ("fetch.start", "fetch.source", "fetch.interrupted", "fetch.end"),
    PREPARE: ("prepare.start", "prepare.source", "prepare.interrupted", "prepare.end"),
}
# What each stage per source calls a refusal: of the run, or of one source's unit.
REFUSED = {FETCH: "fetch.refused", PREPARE: "prepare.refused"}


class SourcesRefusedError(ValueError):
    """What a run cannot go on with, found before its first unit; the message names it.

    ``stage`` is the stage whose fetcher or preparer does not load.
    """

    def __init__(self, message: str, stage: Stage) -> None:
        """Name what is refused, and of which stage."""
        super().__init__(message)
        self.stage = stage


class Planned(Record):
    """A unit as an invocation runs it: the unit, its work, its refusal and preflight, if any.

    ``refused`` is what the run's settings, as recorded, refuse of the unit whatever the
    secrets, such as a site not set, which every invocation of the run would refuse
    alike, as each takes its secrets from its own environment; ``preflight`` says what
    the unit cannot go on with in this invocation, before its work, such as what its
    secrets refuse or what it reads from disk. Either fails the unit alone.
    """

    unit: Unit
    act: Callable[[], InstanceOf[Outcome]]
    refused: str | None = None
    preflight: Callable[[], str | None] | None = None


class Done(Record):
    """What an invocation of a run did: its run id, its exit status, each unit's last entry.

    ``units`` are every unit's last entry, in their order, those of earlier invocations
    included; ``outcomes``, which JSON leaves out, this invocation's, by unit, in their
    order. ``recorded``, which JSON leaves out too, says whether the run is recorded
    under ``runs/``, which a dry run is not, nor an index or an embed whose data
    directory does not exist.
    """

    run: str
    exit_status: ExitStatus
    units: tuple[Recorded, ...]
    outcomes: Mapping[Unit, InstanceOf[Outcome]] = Field(exclude=True)
    recorded: bool = Field(default=True, exclude=True)


class Progress(Record):
    """An invocation's units as they end, every unit's last entry written at each end.

    ``taken`` are the units that it runs; ``write`` is given every unit's last entry, in
    their order. ``acting`` is the unit at work, if any; ``own``, the invocation's own
    ending, if any: interrupted, or failed by an error that no unit caught.
    """

    model_config = ConfigDict(frozen=False)

    units: tuple[Unit, ...]
    taken: frozenset[Unit]
    entries: dict[Unit, Recorded]
    invocation: AwareDatetime
    write: Callable[[tuple[Recorded, ...]], None]
    outcomes: dict[Unit, InstanceOf[Outcome]] = Field(default_factory=dict)
    acting: Unit | None = None
    own: tuple[Ending, ...] = ()

    def ready(self, unit: Unit) -> bool:
        """Say whether a unit per source may run: each unit that it follows last ended done."""
        return all(
            each in self.entries and self.entries[each].ending == "done"
            for each in followed(unit, self.units)
        )

    def end(self, ended: Mapping[Unit, Outcome]) -> None:
        """Keep how each unit ended, as this invocation's entry, then write every unit's last."""
        for unit, outcome in ended.items():
            self.outcomes[unit] = outcome
            self.entries[unit] = Recorded(
                stage=unit.stage,
                source=unit.source,
                ending=outcome.ending,
                counts=to_jsonable_python(outcome.counts),
                problems=outcome.problems,
                warnings=outcome.warnings,
                invocation=self.invocation,
            )
        self.acting = None
        self.write(tuple(self.entries[each] for each in self.units if each in self.entries))

    def stopped(self, ending: Ending, reason: str | None = None) -> None:
        """End the invocation as ``ending`` says: the unit at work so, each other taken not run.

        ``reason``, if any, is the problem of the unit at work, by its source, or its stage
        over the whole. Once: Ctrl-C, or an error, stops an invocation once, however many
        units it reaches; every unit's last entry is then written once.
        """
        if self.own:
            return
        self.own = (ending,)
        ended = {
            unit: Outcome(ending="not run")
            for unit in self.units
            if unit in self.taken and unit not in self.outcomes
        }
        if self.acting is not None:
            where = self.acting.source or self.acting.stage
            problems = () if reason is None else (Problem(where=where, reason=reason),)
            ended[self.acting] = Outcome(ending=ending, problems=problems)
        self.end(ended)

    def failed(self, error: Exception) -> None:
        """End the invocation failed by an error that no unit caught, as ``stopped`` says.

        The problem of the unit at work names the error's type alone, never its message,
        which may hold a value.
        """
        self.stopped("failed", f"stopped by {type(error).__name__}, which nothing caught")

    def done(self, run: str) -> Done:
        """Give what the invocation of ``run`` did: its status folds its ending and each last."""
        entries = tuple(self.entries[each] for each in self.units if each in self.entries)
        return Done(
            run=run,
            exit_status=folded([*self.own, *(entry.ending for entry in entries)]),
            units=entries,
            outcomes={unit: self.outcomes[unit] for unit in self.units if unit in self.outcomes},
        )


def run_sources(
    stage: Stage, taken: Sequence[Planned], progress: Progress, *, dry_run: bool
) -> None:
    """Run the units of a stage per source that an invocation takes, in their order.

    A unit whose source's unit before it did not last end done ends not run, and does
    nothing; what its settings or a ``preflight`` refuse (``Planned``) fails its unit
    alone, a problem by its source and an error, ``fetch.refused`` or ``prepare.refused``,
    naming the source; a unit that
    failed stops no other. The stage says at INFO its ``start``, the sources taken and
    whether a dry run, its ``source`` as each unit ends, and its ``end``, the status that
    its units' endings fold and how each ended; Ctrl-C, its ``interrupted``, a warning
    naming the source of the unit that it stopped, none once that unit ended, and passes.
    Ctrl-C, or an error that no unit caught, ends the invocation, as ``run_units`` says,
    before the stage's ``end``, which so counts the unit that it stopped.
    """
    log = structlog.get_logger()
    started, ended, interrupted, finished = EVENTS[stage]
    log.info(started, sources=[each.unit.source for each in taken], dry_run=dry_run)
    try:
        for each in taken:
            source = each.unit.source
            with TRACER.start_as_current_span(ended, attributes={"kb_mcp.source": source}) as span:
                progress.acting = each.unit
                if not progress.ready(each.unit):
                    outcome = Outcome(ending="not run")
                elif said := each.refused or (each.preflight and each.preflight()):
                    log.error(REFUSED[stage], source=source, reason=said)
                    outcome = Outcome.of(problems=(Problem(where=str(source), reason=said),))
                else:
                    outcome = each.act()
                span.set_attribute("kb_mcp.ending", outcome.ending)
                log.info(ended, source=source, ending=outcome.ending)
                progress.end({each.unit: outcome})
    except KeyboardInterrupt:
        acting = progress.acting
        log.warning(interrupted, source=None if acting is None else acting.source)
        progress.stopped("interrupted")
        raise
    except Exception as error:
        progress.failed(error)
        raise
    finally:
        entries = [progress.entries[each.unit] for each in taken if each.unit in progress.outcomes]
        status = folded([*progress.own, *(entry.ending for entry in entries)])
        log.info(
            finished,
            status=int(status),
            sources=[f"{each.source}: {each.ending}" for each in entries],
        )


def run_units(
    configuration: Configuration,
    planned: Sequence[Planned],
    last: Sequence[Recorded],
    invocation: datetime,
    write: Callable[[tuple[Recorded, ...]], None],
) -> Done:
    """Run the units that this invocation takes, in their order; give what it did.

    It takes each unit whose last entry, among ``last``, did not end done, and each that
    follows one that it takes; the others keep their entries; ``configuration`` names the
    run and says whether it is a dry run. A unit over the whole runs
    whatever the endings before it. ``write`` is given every unit's last entry, in their
    order, as each unit ends, those of this invocation started at ``invocation``. Ctrl-C
    ends the unit that it stops interrupted, each later one taken not run, and the
    invocation interrupted, even once every unit ended. Any other error passes, once it
    has ended the unit that it stops failed, a problem naming the error's type alone,
    never its message, which may hold a value, and each later one taken not run, so that
    a resume runs them. The status is the most severe of the invocation's own ending and
    each unit's last, as ``folded`` gives it.
    """
    units = tuple(each.unit for each in planned)
    known = keyed(last)
    entries = {unit: known[unit] for unit in units if unit in known}
    taken = attempted(units, {unit: entry.ending for unit, entry in entries.items()})
    progress = Progress(
        units=units, taken=taken, entries=entries, invocation=invocation, write=write
    )
    try:
        for stage, group in groupby(
            (each for each in planned if each.unit in taken), key=lambda each: each.unit.stage
        ):
            if stage not in WHOLE:
                run_sources(stage, tuple(group), progress, dry_run=configuration.dry_run)
                continue
            for each in group:
                progress.acting = each.unit
                progress.end({each.unit: each.act()})
    except KeyboardInterrupt:
        progress.stopped("interrupted")
    except Exception as error:
        progress.failed(error)
        raise
    return progress.done(configuration.run)
