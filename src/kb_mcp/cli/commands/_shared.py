"""The entry of every observed run: it loads the settings, runs the command, writes its result."""

from __future__ import annotations

import importlib
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import structlog
from pydantic_core import to_json, to_jsonable_python

from kb_mcp.cli.adapters.confirmation import ask
from kb_mcp.cli.domain.echo import before, ignored_lines
from kb_mcp.cli.planned import resumption
from kb_mcp.config.load import load_settings
from kb_mcp.config.settings import SettingsError, settings_model, values_of
from kb_mcp.kernel.names import ExitStatus
from kb_mcp.kernel.records import Invocation
from kb_mcp.observability.observed import observed
from kb_mcp.sources.registry import tables

# What run.start names in place of an argument's value that the command keeps out of logs.
UNLOGGED = "[not logged]"

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence

    from kb_mcp.cli.domain.command import Command
    from kb_mcp.sources.declaration import Source


def enter(arguments: argparse.Namespace, given: Sequence[str], sources: Sequence[Source]) -> int:
    """Load the settings, run the chosen command, write its result; return the exit status.

    The settings are loaded with the flags given, by the model of ``sources``, those
    that the settings configure. Before the command's module is imported,
    the run ends refused, 2, for refused settings, ``settings.refused``, and for what the
    command refuses of them or of its arguments, a program missing from PATH or a file
    that it reads missing or a folder, ``run.refused``, after the values that the settings
    ignored: each on stderr alone, as such a run has no log file. A command that writes
    then says its echo and asks, unless given --yes: declined, the run ends 1; with no
    terminal to ask on, refused, 2. A run resumed by --resume, ``refresh``'s, is refused
    alike for what its record refuses (``resumption``), and its echo says what the resume
    will do in place of the settings, which are the run's as recorded.

    The run is then ``observed``, its start naming the arguments ``given``, each of the
    command's ``unlogged`` ones as ``[not logged]``, the settings, secrets masked, and the
    layer of telemetry's endpoint; a run resumed keeps its id. The module's ``run``,
    given the run's id and start too when its command enables a stage, gives its status
    and its result, None when it has none to write, such as ``serve``'s: the result goes
    to stdout as one JSON document, secrets masked, or as the module's ``text`` writes
    it, unless -q. An exception or Ctrl-C ends the run as ``observed`` says.
    """
    command: Command = arguments.command
    flags = {
        option: (setting, getattr(arguments, dest))
        for dest, (option, setting) in command.setting_flags(arguments).items()
    }
    try:
        model = settings_model(tables(sources))
        loaded = load_settings(arguments.config, flags, Path.home().resolve(), model)
    except SettingsError as error:
        structlog.get_logger().error("settings.refused", reason=str(error))
        return ExitStatus.REFUSED
    resume = getattr(arguments, "resume", None)
    # Each unlogged argument is a string, or a list of them, as given; one not given, none.
    # Every token after the command's own words equal to one, or ending with it after an
    # =, as --filter=k=v does, is hidden: one that merely coincides with one is hidden too.
    values = [getattr(arguments, dest, None) for dest in command.unlogged]
    private = {
        each for value in values for each in ([value] if isinstance(value, str) else value or ())
    }
    named = len(command.name.split())
    hidden = {
        at
        for at, token in enumerate(given[named:], start=named)
        if any(token == each or token.endswith(f"={each}") for each in private)
    }
    invocation = Invocation(
        # A step, such as eval-agents' call, is observed as its command: their log files,
        # root spans and kb_mcp.command share its name, as its pattern has it.
        command=command.name.partition(" ")[0],
        level=arguments.level,
        detail=arguments.detail,
        format=arguments.format,
        quiet=arguments.quiet,
        stdin_terminal=sys.stdin.isatty(),
        stderr_terminal=sys.stderr.isatty(),
        dry_run=command.dry_run and arguments.dry_run,
        traced=command.traced,
        commands=arguments.commands,
        run=resume,
        described={
            "arguments": [UNLOGGED if at in hidden else each for at, each in enumerate(given)],
            "settings": to_jsonable_python(loaded),
            "telemetry_layer": loaded.layer("telemetry.endpoint"),
        },
    )
    refusal = command.refused(arguments, values_of(loaded.settings)) if command.refused else None
    refusal = refusal or next(
        (f"{name}: not found on PATH" for name in command.programs if not shutil.which(name)),
        None,
    )
    refusal = refusal or next(
        (
            f"{path}: not a file but a directory; name a file in it, or another"
            if path.is_dir()
            else f"{path}: not a file; name one that exists"
            for path in (Path(getattr(arguments, dest)) for dest in command.files)
            if not path.exists() or path.is_dir()
        ),
        None,
    )
    refused, resumed = (
        resumption(resume, loaded, sources, remote_allowed=arguments.allow_remote_embeddings)
        if refusal is None and resume
        else (None, None)
    )
    refusal = refusal or refused
    if refusal is not None:
        sys.stderr.write(ignored_lines(loaded.ignored if invocation.level != "error" else ()))
        structlog.get_logger().error("run.refused", reason=refusal)
        return ExitStatus.REFUSED
    said, then = before(
        arguments,
        loaded,
        invocation,
        lambda path: path.expanduser().absolute(),
        resumed,
    )
    sys.stderr.write(said)
    stopped = ask(then, sys.stdin, sys.stderr)
    if stopped is not None:
        return stopped
    with observed(
        invocation, loaded.settings.logs.dir, loaded.settings.telemetry.endpoint
    ) as running:
        module = importlib.import_module(command.run)
        status, result = (
            module.run(arguments, loaded, running.id, running.started)
            if command.stages
            else module.run(arguments, loaded)
        )
        if result is not None and invocation.format == "json":
            sys.stdout.write(f"{to_json(result, indent=2, inf_nan_mode='null').decode()}\n")
        elif result is not None and not invocation.quiet:
            sys.stdout.write(module.text(result, invocation.detail))
        running.status = int(status)
    return running.status
