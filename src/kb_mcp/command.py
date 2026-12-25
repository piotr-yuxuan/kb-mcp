"""The command line: what I type, and what it says back."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import dataclass
from importlib.metadata import metadata, version
from pathlib import Path
from typing import TYPE_CHECKING

from kb_mcp import server
from kb_mcp.copy import Source
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking, opened, refreshing
from kb_mcp.world import sources
from kb_mcp.world.settings import Machine, load

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import TextIO

    from kb_mcp.syncs import Run


@dataclass(frozen=True, slots=True)
class Terminal:
    """Where the command is typed, and where it speaks: answers on one, all else on the other."""

    typed: TextIO
    out: TextIO
    aside: TextIO

    def tell(self, line: str) -> None:
        """Say how things go."""
        print(line, file=self.aside, flush=True)

    def print(self, answer: str) -> None:
        """Say what was asked for."""
        print(answer, file=self.out)

    def allow(self, what: str) -> None:
        """Say what is about to be written, and go on only when I agree."""
        self.tell(what)
        if not self.typed.isatty():
            message = "Nobody is there to agree: give --yes to go on without being asked."
            raise RefusedError(message)
        print("Go on? [y/N] ", end="", file=self.aside, flush=True)
        if self.typed.readline().strip().lower() not in {"y", "yes"}:
            message = "Nothing was done."
            raise RefusedError(message)


def follow(given: argparse.Namespace, run: Run, _: Terminal) -> None:
    """Follow the scopes of a source; the first refresh reads them."""
    place = sources.place(given.kind, given.place)
    source = Source(given.name or given.kind, given.kind, place)
    keys = sources.keys(given.kind, place, given.scope)
    with run.together():
        for key in keys:
            run.copy.follow(source, key)
    run.tell(
        f"Following {', '.join(f'{source.name}/{key}' for key in keys)}: kb-mcp refresh reads it."
    )


def serve(_: argparse.Namespace, run: Run, __: Terminal) -> None:
    """Answer the questions of an agent, over MCP, until it leaves."""
    server.made(run).run()


def refresh(_: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Read every scope that is followed, and say which could not be read whole."""
    refreshing.refresh(run)
    broken = [str(age.scope) for age in run.copy.ages() if age.followed and age.broken]
    if broken:
        message = f"{', '.join(broken)}: not read whole. The same refresh takes them up again."
        raise RefusedError(message)
    terminal.print("The copy is up to date.")


def ask(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Print the passages that answer a question."""
    question = asking.Question(
        given.question,
        given.within,
        given.who,
        given.since,
        given.until,
        given.having,
        given.skip,
    )
    terminal.print(asking.ask(run, question))


def read(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Print one document."""
    terminal.print(asking.read(run, given.ref, given.start))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kb-mcp", description=metadata("kb-mcp")["Summary"])
    parser.add_argument("--version", action="version", version=f"kb-mcp {version('kb-mcp')}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", metavar="FOLDER", help="where the copy is kept")
    # A command that writes nothing has nothing to ask me, and one that sends no text, no server.
    common.set_defaults(yes=True, send_text_to=[])
    asks = argparse.ArgumentParser(add_help=False)
    asks.add_argument(
        "--yes", action="store_true", default=False, help="write without asking me first"
    )
    sends = argparse.ArgumentParser(add_help=False)
    sends.add_argument(
        "--send-text-to",
        metavar="SERVER",
        action="append",
        default=[],
        help="let text go to this model's server, which is elsewhere, during this run alone",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    def command(
        do: Callable[..., None], *parents: argparse.ArgumentParser
    ) -> argparse.ArgumentParser:
        said = (do.__doc__ or "").strip()
        made = commands.add_parser(
            do.__name__.replace("_", "-"), parents=[common, *parents], help=said, description=said
        )
        made.set_defaults(do=do)
        return made

    made = command(follow, asks)
    made.add_argument("kind", choices=sources.KINDS, help="what kind of source it is")
    made.add_argument("place", help="its site, such as example.atlassian.net, or its folder")
    made.add_argument(
        "scope", nargs="*", help="what to follow there: spaces, projects; in a folder, all of it"
    )
    made.add_argument("--name", help="what to call this source; its kind, unless you say")
    command(refresh, asks, sends)
    made = command(ask, sends)
    made.add_argument("question")
    made.add_argument(
        "--in",
        dest="within",
        action="append",
        default=[],
        help="look in this source or scope alone",
    )
    made.add_argument("--who", default="", help="what this person wrote, said or took part in")
    made.add_argument("--since", default="", metavar="WHEN", help="2026-10-19, 2026-10 or 2026")
    made.add_argument("--until", default="", metavar="WHEN", help="the last day, month or year")
    made.add_argument(
        "--having",
        action="append",
        default=[],
        metavar="FACT",
        help="a fact that a document has, such as status=Done or label=api",
    )
    made.add_argument("--skip", type=int, default=0, help="how many passages you were given before")
    made = command(read)
    made.add_argument("ref", help="the ref of a document, as answers give it between brackets")
    made.add_argument("--start", type=int, default=0, help="the character to go on from")
    command(serve)
    return parser


def main(
    said: Sequence[str] | None = None,
    machine: Machine | None = None,
    terminal: Terminal | None = None,
) -> int:
    """Do what a command line says, and give the status that the program ends with."""
    machine = machine or Machine(os.environ, Path.home())
    terminal = terminal or Terminal(sys.stdin, sys.stdout, sys.stderr)
    given = _parser().parse_args(said)
    # Libraries log the addresses that they ask; this program says less, and never a credential.
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    logging.getLogger("kb_mcp").setLevel(logging.INFO)
    try:
        settings = load(machine, given.data_dir)
        if not given.yes:
            terminal.allow(f"This writes to {settings.folder}.")
        with opened(machine, settings, frozenset(given.send_text_to), terminal.tell) as run:
            given.do(given, run, terminal)
    except RefusedError as error:
        terminal.tell(f"kb-mcp: {error}")
        return 1
    except KeyboardInterrupt:
        terminal.tell("kb-mcp: stopped. What came before that is kept.")
        return 130
    return 0
