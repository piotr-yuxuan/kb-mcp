"""A run's configuration, units and entries, and what its invocations give: the pure rules."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Self

from pydantic import (
    AwareDatetime,
    ConfigDict,
    Field,
    InstanceOf,
    JsonValue,
    model_serializer,
    model_validator,
)
from pydantic_core import to_jsonable_python

from kb_mcp.cli.domain.command import EMBED, FETCH, INDEX, PREPARE, STAGES, WHOLE, Stage
from kb_mcp.kernel.names import (
    EMBEDDINGS,
    RUN_ID,
    Ending,
    ExitStatus,
    RefusedError,
    refused_endpoint,
)
from kb_mcp.kernel.records import Outcome, OutcomeWarning, Problem, Record

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import SerializerFunctionWrapHandler

    from kb_mcp.config.settings import Settings


class Unit(Record):
    """A stage over one source, or over the whole; ``part``, its preparer's position, else 0."""

    stage: Stage
    source: str | None = None
    part: int = 0

    @property
    def name(self) -> str:
        """Name it as a person reads it: its stage, then its source, if any."""
        return self.stage if self.source is None else f"{self.stage} {self.source}"


class Configuration(Record):
    """What decides a run, resolved as it starts, relative values made absolute, no secret."""

    run: str
    command: str
    started: AwareDatetime
    stages: tuple[Stage, ...]
    dry_run: bool = False
    sources: Mapping[Stage, tuple[str, ...]] = Field(default_factory=dict)
    options: Mapping[Stage, Mapping[str, JsonValue]] = Field(default_factory=dict)
    settings: Mapping[str, JsonValue]

    @model_validator(mode="after")
    def check_configuration(self) -> Self:
        """Refuse another run id, stages out of order, sources or options of no stage.

        Fetch and index, when enabled, have their options, and only they: ``--rebuild``, a bool.
        """
        if not RUN_ID.fullmatch(self.run):
            message = f"run: not a run id, {RUN_ID.pattern}"
            raise RefusedError(message)
        if not self.stages or list(self.stages) != [each for each in STAGES if each in self.stages]:
            message = f"stages: some of {', '.join(STAGES)}, in that order, each once"
            raise RefusedError(message)
        if set(self.sources) != {each for each in self.stages if each not in WHOLE}:
            message = "sources: those of each stage enabled per source, and only those"
            raise RefusedError(message)
        rebuild = self.options.get(INDEX, {}).get("--rebuild")
        taking = {each for each in self.stages if each in {FETCH, INDEX}}
        if set(self.options) != taking or (INDEX in taking and not isinstance(rebuild, bool)):
            message = (
                "options: fetch's and index's, when enabled, and only those; --rebuild, a boolean"
            )
            raise RefusedError(message)
        return self


class Recorded(Record):
    """A unit's last entry; ``invocation``, the start of the one that gave it, names its log."""

    stage: Stage
    source: str | None
    ending: Ending
    counts: JsonValue = None
    problems: tuple[Problem, ...] = ()
    warnings: tuple[OutcomeWarning, ...] = ()
    invocation: AwareDatetime


class Outcomes(Record):
    """Each unit's last entry, in the order of the units."""

    units: tuple[Recorded, ...] = ()


class Row(Outcome):
    """A source's row: the name of its source, then its outcome."""

    source: str

    @model_serializer(mode="wrap")
    def source_first(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        """Write the source before the outcome's fields, which a subclass's come after."""
        written = handler(self)
        return {"source": written.pop("source"), **written}


class Ran(Record):
    """What a run of sources did; ``recorded``, which JSON leaves out, is false for a dry run."""

    run: str
    exit_status: ExitStatus
    sources: tuple[Row, ...]
    recorded: bool = Field(default=True, exclude=True)


class Ended(Outcome):
    """What a run of one unit over the whole did; ``recorded`` as ``Done`` has it."""

    run: str
    recorded: bool = Field(default=True, exclude=True)

    @model_serializer(mode="wrap")
    def run_first(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        """Write the run id before the outcome's fields."""
        written = handler(self)
        return {"run": written.pop("run"), **written}


class Done(Record):
    """What an invocation did: every unit's last entry, earlier ones' too, and its own outcomes.

    ``recorded`` says whether the run is recorded under ``runs/``, which a dry run is not, nor
    an index or an embed whose data directory does not exist; JSON leaves it out, and ``outcomes``.
    """

    run: str
    exit_status: ExitStatus
    units: tuple[Recorded, ...]
    outcomes: Mapping[Unit, InstanceOf[Outcome]] = Field(exclude=True)
    recorded: bool = Field(default=True, exclude=True)


class Planned(Record):
    """A unit's work; ``refused``, whatever the secrets, or its ``preflight`` fails it alone."""

    unit: Unit
    act: Callable[[], InstanceOf[Outcome]]
    refused: str | None = None
    preflight: Callable[[], str | None] | None = None


class Progress(Record):
    """An invocation's units as they end; ``taken``, those it runs; ``acting``, the one at work.

    ``own`` is the invocation's own ending, if any: interrupted, or failed by an error that no
    unit caught; ``write`` is given every unit's last entry, in their order, as each ends.
    """

    model_config = ConfigDict(frozen=False)

    units: tuple[Unit, ...]
    taken: frozenset[Unit]
    entries: dict[Unit, Recorded]
    invocation: AwareDatetime
    write: Callable[[Outcomes], None] | None
    outcomes: dict[Unit, InstanceOf[Outcome]] = Field(default_factory=dict)
    acting: Unit | None = None
    own: tuple[Ending, ...] = ()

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
        if self.write is not None:
            last = tuple(self.entries[each] for each in self.units if each in self.entries)
            self.write(Outcomes(units=last))

    def stopped(self, ending: Ending, reason: str | None) -> None:
        """End the invocation so: the unit at work, by ``reason`` if any; the others, not run.

        Once: Ctrl-C, or an error, stops an invocation once, however many units it reaches.
        """
        if self.own:
            return
        self.own = (ending,)
        unrun = self.taken.difference(self.outcomes)
        ended = {unit: Outcome(ending="not run") for unit in self.units if unit in unrun}
        if self.acting is not None:
            where = self.acting.source or self.acting.stage
            problems = () if reason is None else (Problem(where=where, reason=reason),)
            ended[self.acting] = Outcome(ending=ending, problems=problems)
        self.end(ended)


def units_of(configuration: Configuration, parts: Mapping[str, int]) -> tuple[Unit, ...]:
    """Give a configuration's units in their order, a prepare's one per preparer, by ``parts``."""
    return tuple(
        Unit(stage=stage, source=name, part=part)
        for stage in configuration.stages
        for name in ((None,) if stage in WHOLE else configuration.sources[stage])
        for part in range(parts[name] if stage == PREPARE and name else 1)
    )


def followed(unit: Unit, units: Sequence[Unit]) -> tuple[Unit, ...]:
    """Give the units that ``unit`` runs after: those of the stage enabled before its own.

    A unit per source follows its own source's alone; a unit over the whole, every one.
    """
    stages = list(dict.fromkeys(each.stage for each in units))
    at = stages.index(unit.stage)
    before = stages[at - 1] if at else None
    return tuple(
        each for each in units if each.stage == before and unit.source in {None, each.source}
    )


def attempted(units: Sequence[Unit], last: Mapping[Unit, Ending]) -> frozenset[Unit]:
    """Give the units that an invocation runs: each not last ended done, and each after one.

    So a unit done runs again when one that it follows does: an index done, after a fetch.
    """
    chosen: set[Unit] = set()
    for unit in units:
        if last.get(unit) != "done" or any(each in chosen for each in followed(unit, units)):
            chosen.add(unit)
    return frozenset(chosen)


def resumable(entries: Mapping[Unit, Recorded], settled: Collection[Unit]) -> bool:
    """Say whether a resume could do more: a unit not done, neither ``settled`` nor after one.

    ``settled`` are the units that the settings recorded refuse whatever the secrets, which a
    resume, run by them with the secrets of its own environment, refuses again.
    """
    return any(
        entry.ending != "done"
        and unit not in settled
        and not (entry.ending == "not run" and set(followed(unit, tuple(entries))) & set(settled))
        for unit, entry in entries.items()
    )


def keyed(entries: Iterable[Recorded]) -> dict[Unit, Recorded]:
    """Give each entry by its unit, its position among its stage and source's being its part."""
    seen: Counter[tuple[Stage, str | None]] = Counter()
    found: dict[Unit, Recorded] = {}
    for entry in entries:
        place = (entry.stage, entry.source)
        found[Unit(stage=entry.stage, source=entry.source, part=seen[place])] = entry
        seen[place] += 1
    return found


def resume_refused(
    settings: Settings,
    units: Sequence[Unit],
    last: Mapping[Unit, Ending],
    *,
    data_dir: Path,
    remote_allowed: bool,
) -> str | None:
    """Say why this invocation may not resume a run of these settings, or None when it may.

    ``settings`` are the run's, as recorded; ``data_dir``, where its record was found,
    which must be its own. An embedding endpoint off this machine needs this invocation's
    consent, ``remote_allowed``, when embed runs again.
    """
    if settings.data_dir != data_dir:
        return f"recorded for the data directory {settings.data_dir}"
    embeds = any(unit.stage == EMBED for unit in attempted(units, last))
    refusal = refused_endpoint(settings.embedding_url, EMBEDDINGS, remote_allowed=remote_allowed)
    return f"{EMBEDDINGS.setting}: {refusal}" if embeds and refusal else None


def resume_said(
    configuration: Configuration,
    units: Sequence[Unit],
    last: Mapping[Unit, Ending],
    refused: Mapping[str, str],
) -> str:
    """Say what a resume will do: its units done, those that it runs, those ``refused`` stops.

    A unit after a fetch done runs whatever ``refused`` says of that fetch's source.
    """
    chosen = attempted(units, last)
    done = [unit.name for unit in units if unit not in chosen]
    runs = [f"{unit.name} ({last.get(unit, 'none yet')})" for unit in units if unit in chosen]
    refusing = {unit for unit in chosen if unit.stage == FETCH and unit.source in refused}
    unrun = [
        f"  {unit.name}: will not run, by the settings that the run recorded:"
        f" {refused[unit.source]}\n"
        if unit in refusing
        else f"  {unit.name}: will not run, as its fetch will not\n"
        for unit in units
        if unit in refusing or refusing & set(followed(unit, units))
    ]
    return (
        f"refresh --resume {configuration.run}: the run of {configuration.command}, started"
        f" {configuration.started.isoformat()}\n"
        f"  done: {', '.join(done) or 'none'}\n"
        f"  to run: {', '.join(runs) or 'none'}\n" + "".join(dict.fromkeys(unrun))
    )
