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
from kb_mcp.syncs import asking, forgetting, opened, refreshing, signing_in
from kb_mcp.world import site, sources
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


def browse(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Name the documents at the top of a scope, or right below a document."""
    terminal.print(asking.browse(run, given.place, given.skip))


def status(_: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Say how old each scope is, and why one could not be read to its end."""
    terminal.print(asking.status(run))


def unfollow(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Read a scope no more; its documents stay, and grow old."""
    run.copy.unfollow(run.copy.scope(given.scope))
    terminal.tell(f"{given.scope} is read no more. To remove it: kb-mcp forget {given.scope}")


def forget(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Remove a scope with all its documents, or one document, from the copy."""
    terminal.tell(f"Removed: {forgetting.forget(run, given.place)} documents.")


def person(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Say who a name is; without one, what you said of names, and whom you may join."""
    if given.name:
        for one in run.persons.ask(given.name) or [run.persons.one(given.name)]:
            also = f"; perhaps also {', '.join(one.open)}" if one.open else ""
            terminal.print(f"{one}: {', '.join(one.names)}{also}")
        return
    joined, meant = run.persons.said()
    for one, other in joined:
        terminal.print(f"{one} and {other} are one person")
    for name, whom in meant:
        terminal.print(f"{name} means {whom}")
    for some in run.persons.propose():
        terminal.print(f"Perhaps one person: {' and '.join(map(str, some))}. If so: kb-mcp join")


def join(given: argparse.Namespace, run: Run, _: Terminal) -> None:
    """Say that two identities are one person."""
    run.persons.join(given.one, given.other)


def mean(given: argparse.Namespace, run: Run, _: Terminal) -> None:
    """Say whom a name means where a source gives nothing but the name."""
    run.persons.mean(given.name, given.whom)


def take_back(given: argparse.Namespace, run: Run, _: Terminal) -> None:
    """Take back what you said of a name, or of two identities."""
    run.persons.take_back(given.name, given.other)


def sign_in(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Sign in to a site yourself, in a window of your browser that opens there."""
    place = site.address(given.site)
    terminal.tell(f"Sign in to {place} in the window that opens; it closes by itself.")
    signing_in.sign_in(run, place)
    terminal.tell(f"Signed in to {place}.")


def sign_out(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Remove the sign-in that is kept for a site; your browser stays as it is."""
    place = site.address(given.site)
    was = signing_in.sign_out(run, place)
    terminal.tell(f"Signed out of {place}." if was else f"No sign-in was kept for {place}.")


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
    made = command(browse)
    made.add_argument("place", help="a scope, such as wiki/ENG, or the ref of a document")
    made.add_argument("--skip", type=int, default=0, help="how many documents you were given")
    command(status)
    command(unfollow, asks).add_argument("scope", help="such as wiki/ENG")
    command(forget, asks).add_argument("place", help="a scope, or the ref of a document")
    command(person).add_argument("name", nargs="?", help="a name or an identity")
    made = command(join, asks)
    made.add_argument("one", help="an identity, as `kb-mcp person NAME` gives it")
    made.add_argument("other", help="another one of the same person")
    made = command(mean, asks)
    made.add_argument("name", help="a name as a source writes it")
    made.add_argument("whom", help="the identity, or the full name, of who it is")
    made = command(take_back, asks)
    made.add_argument("name", help="the name, or one of the two identities")
    made.add_argument("other", nargs="?", help="the other identity")
    command(sign_in, asks).add_argument("site", help="its address, such as example.atlassian.net")
    command(sign_out, asks).add_argument("site", help="its address")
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
