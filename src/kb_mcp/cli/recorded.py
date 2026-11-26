"""A run recorded under ``runs/<run id>/``, which it alone reads and writes, importing no source."""

from __future__ import annotations

import fcntl
import os
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING

import structlog
from opentelemetry import trace
from pydantic import ValidationError

from kb_mcp.cli.commands._embedding import indexing_of, open_endpoint
from kb_mcp.cli.domain.command import FETCH, INDEX, PREPARE, WHOLE
from kb_mcp.cli.runs import (
    Configuration,
    Done,
    Ended,
    Outcomes,
    Planned,
    Progress,
    attempted,
    followed,
    keyed,
    resumable,
    units_of,
)
from kb_mcp.config.settings import SettingsError, with_secrets, without_secrets
from kb_mcp.kernel.fields import RepresentationError
from kb_mcp.kernel.names import PROGRAM, ExitStatus, RefusedError, folded
from kb_mcp.kernel.records import Outcome, Problem, refused_fields
from kb_mcp.search.app.indexing import fill_and_prune, update_index

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from pydantic import JsonValue

    from kb_mcp.cli.domain.command import Stage
    from kb_mcp.cli.runs import Recorded, Unit
    from kb_mcp.config.settings import Loaded, Settings
    from kb_mcp.kernel.names import Detail

TRACER = trace.get_tracer(__name__)
# The record's files, and its lock, in the run's folder.
CONFIGURATION, OUTCOMES, LOCK = "configuration.json", "outcomes.json", ".lock"
# What each stage per source records, by name, written out so that a search for an event
# finds it: its start, each source's unit, Ctrl-C, its end.
EVENTS = {
    FETCH: ("fetch.start", "fetch.source", "fetch.interrupted", "fetch.end"),
    PREPARE: ("prepare.start", "prepare.source", "prepare.interrupted", "prepare.end"),
}
# What each stage per source calls a refusal: of the run, or of one source's unit.
REFUSED = {FETCH: "fetch.refused", PREPARE: "prepare.refused"}
# What to do while another invocation holds the run.
BUSY = "another invocation holds this run; try again once it ends"


class SourcesRefusedError(ValueError):
    """What a run of ``stage`` cannot go on with, before its first unit."""

    def __init__(self, message: str, stage: Stage) -> None:
        """Name what is refused, and of which stage."""
        super().__init__(message)
        self.stage = stage


class RunRecord:
    """One run's record: the folder ``<runs>/<run id>/``, or None to keep its files in memory."""

    def __init__(self, folder: Path | None) -> None:
        """Use ``folder``, which ``holding`` makes."""
        self.folder = folder
        self._kept: dict[str, bytes] = {}

    @contextmanager
    def holding(self) -> Iterator[bool]:
        """Hold the run's lock, its folder made; yield whether it does, false while another does."""
        if self.folder is None:
            yield True
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        handle = os.open(self.folder / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = True
        except BlockingIOError:
            held = False
        try:
            yield held
        finally:
            os.close(handle)  # closing the descriptor releases the lock

    def where(self, name: str) -> str:
        """Name one of its files as a refusal does: by its path from the data directory."""
        return name if self.folder is None else f"runs/{self.folder.name}/{name}"

    def write(self, record: Configuration | Outcomes) -> None:
        """Replace its file whole, inside ``holding``, through a hidden file renamed into place."""
        name = CONFIGURATION if isinstance(record, Configuration) else OUTCOMES
        data = record.model_dump_json(indent=1).encode()
        if self.folder is None:
            self._kept[name] = data
            return
        handle, hidden = tempfile.mkstemp(prefix=f".{name}.", dir=self.folder)
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            Path(hidden).replace(self.folder / name)
        finally:
            Path(hidden).unlink(missing_ok=True)

    def read[R: (Configuration, Outcomes)](self, kind: type[R]) -> R:
        """Read its configuration, or its entries; refuse a file by its field, never its value."""
        name = CONFIGURATION if kind is Configuration else OUTCOMES
        where = self.where(name)
        try:
            data = self._kept[name] if self.folder is None else (self.folder / name).read_bytes()
        except KeyError, FileNotFoundError:
            if kind is Outcomes:
                return kind()
            raise
        except OSError as error:
            message = f"{where}: not read: {type(error).__name__}"
            raise RepresentationError(message) from None
        try:
            read = kind.model_validate_json(data, strict=True)
        except ValidationError as error:
            message = f"{where}: {refused_fields(error)}"
            raise RepresentationError(message) from None
        if isinstance(read, Configuration) and self.folder and read.run != self.folder.name:
            message = f"{where}: run: not the id that its folder names"
            raise RepresentationError(message)
        return read

    def read_back[R](
        self, secrets: Settings, check: Callable[[Configuration, Settings], R]
    ) -> tuple[Configuration, Settings, R, tuple[Recorded, ...]]:
        """Read the configuration, its settings and secrets, ``check``'s result and the entries."""
        configuration = self.read(Configuration)
        try:
            settings = with_secrets(configuration.settings, secrets)
            checked = check(configuration, settings)
        except (SettingsError, RefusedError) as error:
            field = "settings: " if isinstance(error, SettingsError) else ""
            message = f"{self.where(CONFIGURATION)}: {field}{error}"
            raise RepresentationError(message) from None
        return configuration, settings, checked, self.read(Outcomes).units


def whole_planned(
    arguments: argparse.Namespace, unit: Unit, configuration: Configuration, settings: Settings
) -> Planned:
    """Give index, by words alone, rebuilt as the configuration says; or embed, then its prune."""
    if unit.stage == INDEX:
        rebuild = configuration.options[INDEX]["--rebuild"] is True
        return Planned(
            unit=unit,
            act=lambda: update_index(
                indexing_of(settings, None), datetime.now(UTC), rebuild=rebuild
            ),
        )
    opening = partial(open_endpoint, arguments, settings)
    return Planned(unit=unit, act=lambda: fill_and_prune(indexing_of(settings, opening)))


def run_stage(stage: Stage, taken: Sequence[Planned], progress: Progress, *, dry_run: bool) -> bool:
    """Run a stage's units that an invocation takes; give False once Ctrl-C ends it, interrupted."""
    log = structlog.get_logger()
    events = EVENTS.get(stage)  # None over the whole, whose use cases record their own
    if events:
        log.info(events[0], sources=[each.unit.source for each in taken], dry_run=dry_run)
    try:
        for each in taken:
            progress.acting = each.unit
            if events is None:
                progress.end({each.unit: each.act()})
                continue
            source = each.unit.source
            attributes = {"kb_mcp.source": source}
            with TRACER.start_as_current_span(events[1], attributes=attributes) as span:
                if not all(
                    before in progress.entries and progress.entries[before].ending == "done"
                    for before in followed(each.unit, progress.units)
                ):
                    outcome = Outcome(ending="not run")
                elif said := each.refused or (each.preflight and each.preflight()):
                    log.error(REFUSED[stage], source=source, reason=said)
                    outcome = Outcome.of(problems=(Problem(where=str(source), reason=said),))
                else:
                    outcome = each.act()
                span.set_attribute("kb_mcp.ending", outcome.ending)
                log.info(events[1], source=source, ending=outcome.ending)
                progress.end({each.unit: outcome})
    except KeyboardInterrupt:
        if events:
            acting = progress.acting
            log.warning(events[2], source=None if acting is None else acting.source)
        progress.stopped("interrupted", None)
        return False
    except Exception as error:
        progress.stopped("failed", f"stopped by {type(error).__name__}, which nothing caught")
        raise
    finally:
        if events:
            ended = [
                progress.entries[each.unit] for each in taken if each.unit in progress.outcomes
            ]
            status = int(folded([*progress.own, *(entry.ending for entry in ended)]))
            log.info(events[3], status=status, sources=[f"{e.source}: {e.ending}" for e in ended])
    return True


def run_units(
    configuration: Configuration,
    planned: Sequence[Planned],
    last: Sequence[Recorded],
    invocation: datetime,
    write: Callable[[Outcomes], None] | None,
) -> Done:
    """Run each unit not last done, and each after one; ``write`` is None for a run not recorded."""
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
            if not run_stage(stage, tuple(group), progress, dry_run=configuration.dry_run):
                break
    finally:
        ended = tuple(progress.entries[each] for each in units if each in progress.entries)
        settled = {each.unit for each in planned if each.refused is not None}
        if write is not None and resumable(ended, settled):
            resume = f"{PROGRAM} refresh --resume {configuration.run}"
            structlog.get_logger().warning("run.resumable", resume=resume)
    return Done(
        run=configuration.run,
        exit_status=folded([*progress.own, *(entry.ending for entry in ended)]),
        units=ended,
        outcomes={unit: progress.outcomes[unit] for unit in units if unit in progress.outcomes},
        recorded=write is not None,
    )


def recorded(
    loaded: Loaded,
    run: str,
    started: datetime,
    configuration: Configuration | None,
    planned: Callable[[Configuration, Settings], Sequence[Planned]],
) -> tuple[ExitStatus, Done | None]:
    """Record ``configuration``, or resume the run when None, then run it as read back once held.

    A dry run, or index or embed on no data directory, is recorded in memory alone.
    """
    unrecorded = configuration is not None and (
        configuration.dry_run
        or (set(configuration.stages) <= WHOLE and not loaded.settings.data_dir.is_dir())
    )
    record = RunRecord(None if unrecorded else loaded.settings.runs / run)
    try:
        if configuration is not None:
            planned(configuration, loaded.settings)
        with record.holding() as held:
            if not held:
                structlog.get_logger().error("run.busy", hint=BUSY)
                return ExitStatus.REFUSED, None
            try:
                if configuration is not None:
                    record.write(configuration)
                fixed, _, units, last = record.read_back(loaded.settings, planned)
            except (FileNotFoundError, RepresentationError) as error:
                structlog.get_logger().error("run.refused", reason=f"run {run}: {error}")
                return ExitStatus.REFUSED, None
            done = run_units(fixed, units, last, started, None if unrecorded else record.write)
    except SourcesRefusedError as error:
        structlog.get_logger().error(REFUSED[error.stage], reason=str(error))
        return ExitStatus.REFUSED, None
    return done.exit_status, done


def whole_run(
    arguments: argparse.Namespace,
    loaded: Loaded,
    run: str,
    started: datetime,
    options: Mapping[str, JsonValue],
) -> tuple[ExitStatus, Ended | None]:
    """Run the command's stage over the whole, with its ``options``, as a run recorded."""
    stage = arguments.command.name
    configuration = Configuration(
        run=run,
        command=stage,
        started=started,
        stages=(stage,),
        options={stage: options} if options else {},
        settings=without_secrets(loaded.settings),
    )
    status, done = recorded(
        loaded,
        run,
        started,
        configuration,
        lambda fixed, settings: [
            whole_planned(arguments, unit, fixed, settings) for unit in units_of(fixed, {})
        ],
    )
    if done is None:
        return status, None
    (outcome,) = done.outcomes.values()
    return status, Ended(run=run, recorded=done.recorded, **dict(outcome))


def ended_text(ended: Ended, detail: Detail) -> str:
    """Write the run's id, ``not recorded`` after it if so, then its one unit's outcome."""
    return f"run {ended.run}{'' if ended.recorded else ', not recorded'}\n{ended.text(detail)}"
