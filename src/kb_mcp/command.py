"""The command line: what I type, and what it says back."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass
from functools import partial
from importlib.metadata import metadata, version
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import argcomplete

from kb_mcp.answer import START, Behind
from kb_mcp.copy import ROLES, Scope, Source
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking, evaluating, forgetting, opened, refreshing, signing_in
from kb_mcp.world import files, judgements, names, site, sources
from kb_mcp.world.settings import Machine, load

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from typing import TextIO

    from kb_mcp.syncs import Run

# What a program that Ctrl-C ended gives to a shell.
STOPPED = 130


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
        print(answer, file=self.out, flush=True)

    def agree(self, what: str) -> None:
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
    location = sources.location(given.kind, given.location, run.machine.home)
    source = Source(given.name or given.kind, given.kind, location)
    keys = sources.keys(given.kind, location, given.scope)
    with run.together():
        for key in keys:
            run.copy.follow(source, key)
    followed = ", ".join(str(Scope(source.name, key)) for key in keys)
    run.tell(f"Following {followed}: kb-mcp refresh reads it.")


def serve(_: argparse.Namespace, run: Run, __: Terminal) -> None:
    """Answer the questions of an agent, over MCP, until it leaves."""
    # Every other command, and each Tab of a shell, would wait for it to load.
    from kb_mcp import server  # noqa: PLC0415

    server.made(run).run()


def refresh(_: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Read every scope that is followed, and say which could not be read whole."""
    if broken := refreshing.refresh(run):
        names = ", ".join(str(age.scope) for age in broken)
        message = f"{names}: not read whole. The same refresh takes them up again."
        raise RefusedError(message, among=[f"Why, for {age.scope}: {age.broken}" for age in broken])
    terminal.print("Every scope that is followed was read whole: kb-mcp status says as of when.")


def ask(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Print the passages that answer a question."""
    narrowed = asking.Narrowed(
        given.within, given.who, given.role, given.since, given.until, given.having
    )
    terminal.print(asking.ask(run, given.question, narrowed, given.skip))


def read(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Print one document."""
    terminal.print(asking.read(run, given.ref, given.start))


def browse(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """List documents, the newest first: what fits or, of a place alone, what is right there."""
    narrowed = asking.Narrowed((), given.who, given.role, given.since, given.until, given.having)
    terminal.print(asking.browse(run, given.place, narrowed, given.skip))


def status(_: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Say how old each scope is, and why one could not be read to its end."""
    terminal.print(asking.status(run))


def unfollow(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Read a scope no more; its documents stay, and grow old."""
    run.copy.unfollow(run.copy.scope(given.scope))
    terminal.tell(f"{given.scope} is read no more. To remove it: kb-mcp forget {given.scope}")


def forget(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Remove a scope with all its documents, or one, and what you judged by them."""
    terminal.tell(f"Removed: {forgetting.forget(run, given.place)} documents.")


def _take_in[One](
    said: Sequence[tuple[str, One]],
    take: Callable[[One], Iterable[str] | None],
    what: str,
    terminal: Terminal,
) -> None:
    """Take in each thing that a file of mine says, by its name; tell which cannot be, and why."""
    left_out = 0
    for name, one in said:
        try:
            for note in take(one) or ():
                terminal.tell(f"{name.capitalize()}: {note}")
        except RefusedError as error:
            left_out += 1
            terminal.tell(f"Left out: {name}: {error}")
    terminal.tell(f"{len(said) - left_out} {what} taken in.")
    if left_out:
        message = f"{left_out} {what} were left out. The same command takes them up again."
        raise RefusedError(message)


def person(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Say who a name is; without one, what you said of names, and whom you may join."""
    if given.name and given.toml:
        message = "Give a name, or --toml for all that you said of names, and not both."
        raise RefusedError(message)
    if given.name:
        with asking.begun(run):
            found = run.persons.ask(given.name) or [run.persons.one(given.name)]
        for one in found:
            also = (
                f"; perhaps also who is only called {', '.join(one.perhaps)}" if one.perhaps else ""
            )
            terminal.print(f"{one}: {', '.join(one.names)}{also}")
        return
    joined, meant = run.persons.said()
    if given.toml:
        terminal.print(names.written([*joined, *meant]))
        return
    for one, other in joined:
        terminal.print(f"{one} and {other} are one person")
    for name, whom in meant:
        terminal.print(f"{name} means {whom}")
    for one, other, by in run.persons.propose():
        terminal.print(f"Perhaps one person: {one} and {other}. If so: kb-mcp join {' '.join(by)}")


def join(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Say that two identities are one person, or take in what a file says of names."""
    typed = (given.one, given.other)
    if any(typed) if given.file else not all(typed):
        message = "Give two identities, or --file with a file of names, and not both."
        raise RefusedError(message)
    if given.file:
        said = [(" = ".join(one), one) for one in names.read(given.file)]
        before: set[str] = set()
        _take_in(said, lambda one: run.persons.take_in(*one, before), "lines", terminal)
        return
    run.persons.join(given.one, given.other)


def mean(given: argparse.Namespace, run: Run, _: Terminal) -> None:
    """Say whom a name means where a source gives nothing but the name."""
    run.persons.mean(given.name, given.whom)


def take_back(given: argparse.Namespace, run: Run, _: Terminal) -> None:
    """Take back what you said of a name, or of two identities."""
    run.persons.take_back(given.name, given.other)


def questions(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """List the questions that were asked, and what you said answers each."""
    if given.yaml:
        terminal.print(evaluating.written(run))
        return
    for one in run.evaluation.questions():
        said = "; ".join(f"{ref} says: {words}" for ref, words in one.expected or ())
        unkept = f"not judged{one.unkept and f': {one.unkept}'}"
        judged = unkept if one.expected is None else said or "nothing answers it"
        narrowed = asking.Narrowed.read(one.narrowed)
        looked = f"\n   narrowed to {narrowed}" if one.narrowed else ""
        terminal.print(f"{one}. {one.words}{looked}\n   {judged}")


def judge(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Say which words of which documents answer a question, or that nothing does."""
    if given.file:
        written = judgements.read(given.file)
        said = [(f"question {number}", one) for number, one in enumerate(written, 1)]
        _take_in(said, partial(evaluating.take_in, run, before=set()), "questions", terminal)
        return
    question, *said = given.said or [""]
    if not question or len(said) % 2 or bool(said) == given.nothing:
        message = "Give a question, then for each document that answers it REF WORDS, or --nothing."
        raise RefusedError(message)
    asked, narrowed = run.evaluation.called(question)
    expected = list(batched(said, 2, strict=True))
    for note in evaluating.judge(run, asked, asking.Narrowed.read(narrowed), expected):
        terminal.tell(note)


def evaluate(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Try ways of searching on the questions that you judged, and say which gives more."""
    if given.figures:
        sources.never_written_to(given.figures, run.copy.sources())
        files.see_new(given.figures)
    if given.against:
        run.evaluation.trial(given.against)
    coming, left_out = evaluating.evaluate(run, given.way or evaluating.USUAL)
    tried = []
    for one in coming:
        # At once: the next one may be refused, such as by a model that is not there.
        terminal.print("\n".join(map(str, (one.trial, *one.more))))
        tried.append(one)
    numbers = [one.trial.number for one in tried]
    for one in evaluating.compare(run, given.against or numbers[0], numbers):
        terminal.print(str(one))
    for question, why in left_out:
        terminal.print(f"Left out: question {question}, as {why}.")
    if given.figures:
        measured = evaluating.figures(version("kb-mcp"), tried, left_out)
        files.write_new(given.figures, json.dumps(measured))


def compare(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Compare two trials made before, by what you said last of their questions."""
    if given.one == given.other:
        message = f"Name two trials: {given.one} is one, and `kb-mcp evaluate` makes another."
        raise RefusedError(message)
    for one in evaluating.compare(run, given.one, [given.other]):
        terminal.print(f"{one.one}\n{one.other}\n{one}")


def sign_in(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Sign in to a site yourself, in a window of your browser that opens there."""
    address = site.address(given.site)
    terminal.tell(f"Sign in to {address} in the window that opens; it closes by itself.")
    signing_in.sign_in(run, address)
    terminal.tell(f"Signed in to {address}.")


def sign_out(given: argparse.Namespace, run: Run, terminal: Terminal) -> None:
    """Remove the sign-in that is kept for a site; your browser stays as it is."""
    address = site.address(given.site)
    was = signing_in.sign_out(run, address)
    terminal.tell(f"Signed out of {address}." if was else f"No sign-in was kept for {address}.")


def completion(_: argparse.Namespace, __: Run | None, terminal: Terminal) -> None:
    """Print what makes your shell, bash or zsh, complete what you type of kb-mcp."""
    terminal.print(argcomplete.shellcode(["kb-mcp"]))


def behind(said: str) -> Behind:
    """Read what an answer said to go on with."""
    try:
        return Behind.read(said)
    except RefusedError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _option(*names: str, **how: object) -> tuple[tuple[str, ...], dict[str, Any]]:
    return names, how


DATA_DIR = _option("--data-dir", metavar="FOLDER", help="where the copy is kept")
YES = _option(
    "-y", "--yes", action="store_true", default=False, help="write without asking you first"
)
SENDS = _option(
    "--send-text-to",
    metavar="SERVER",
    action="append",
    default=[],
    help="let text go to this model's server, which is elsewhere, during this run alone",
)
SITE = _option("site", help="its address, such as example.atlassian.net")
SKIP = _option(
    "--skip", type=behind, default=START, help="what an answer said, such as 16-ab12cd34"
)

# What narrows a question, or a list of documents.
NARROWS = (
    _option(
        "--who", default="", metavar="WHO", help="what this person wrote, said or took part in"
    ),
    _option("--as", dest="role", default="", choices=ROLES, help="what WHO is to the text"),
    _option("--since", default="", metavar="WHEN", help=f"from the beginning of {asking.WHEN}"),
    _option("--until", default="", metavar="WHEN", help="to the end of such a day, month or year"),
    _option(
        "--having",
        action="append",
        default=[],
        metavar="FACT",
        help=asking.FACT,
    ),
)

# Each command with its options; its first line says what it does.
COMMANDS = {
    follow: (
        _option("kind", choices=sources.KINDS, help="what kind of source it is"),
        _option("location", help="its site, such as example.atlassian.net, or its folder"),
        _option(
            "scope", nargs="*", help="what to follow: spaces, projects; in a folder, all of it"
        ),
        _option("--name", help="what to call this source; its kind, unless you say"),
        YES,
    ),
    refresh: (YES, SENDS),
    ask: (
        _option("question"),
        _option(
            "--in",
            dest="within",
            action="append",
            default=[],
            help="look in this source or scope alone",
        ),
        *NARROWS,
        SKIP,
        SENDS,
    ),
    read: (
        _option("ref", help=asking.REF),
        _option(
            "--start", type=behind, default=START, help="what an answer said, such as 9000-ab12cd34"
        ),
    ),
    browse: (
        _option("place", nargs="?", default="", help=f"{asking.WHERE}; all, unless you say"),
        *NARROWS,
        SKIP,
    ),
    status: (),
    unfollow: (_option("scope", help="such as wiki/ENG"), YES),
    forget: (_option("place", help=asking.PLACE), YES),
    person: (
        _option("name", nargs="?", help="a name or an identity"),
        _option(
            "--toml",
            action="store_true",
            help="print all that you said of names, as a file that `kb-mcp join` takes in",
        ),
    ),
    join: (
        _option("one", nargs="?", help="an identity, as `kb-mcp person NAME` gives it"),
        _option("other", nargs="?", help="another one of the same person"),
        _option("--file", type=Path, help="take in what this TOML file says of names instead"),
        YES,
    ),
    mean: (
        _option("name", help="a name as a source writes it"),
        _option("whom", help="the identity, or the full name, of who it is"),
        YES,
    ),
    take_back: (
        _option("name", help="the name, or one of the two identities"),
        _option("other", nargs="?", help="the other identity"),
        YES,
    ),
    questions: (
        _option(
            "--yaml",
            action="store_true",
            help="print them as a file that `kb-mcp judge` takes in",
        ),
    ),
    judge: (
        _option(
            "said",
            nargs="*",
            metavar="QUESTION REF WORDS",
            help="the number of a question, or its words, which mean the one that is narrowed to"
            " nothing; then each document with the words that answer",
        ),
        _option("--nothing", action="store_true", help="say that nothing answers it"),
        _option("--file", type=Path, help="take the questions of this YAML file instead"),
        YES,
    ),
    evaluate: (
        _option(
            "--way",
            action="append",
            choices=evaluating.WAYS,
            help=f"how to search; {' and then '.join(evaluating.USUAL)}, unless you say",
        ),
        _option("--against", type=int, metavar="TRIAL", help="compare with this earlier trial"),
        _option(
            "--figures",
            type=Path,
            metavar="FILE",
            help="write a new file, in JSON, of what each question was given; it holds no word"
            " of them",
        ),
        YES,
        SENDS,
    ),
    compare: (
        _option("one", type=int, metavar="TRIAL", help="the number of a trial"),
        _option("other", type=int, metavar="OTHER", help="the number of another"),
    ),
    sign_in: (SITE, YES),
    sign_out: (SITE, YES),
    serve: (),
    completion: (),
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kb-mcp", description=metadata("kb-mcp")["Summary"])
    parser.add_argument("--version", action="version", version=f"kb-mcp {version('kb-mcp')}")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    for do, options in COMMANDS.items():
        said = (do.__doc__ or "").strip()
        command = commands.add_parser(
            do.__name__.replace("_", "-"), help=said, description=said, allow_abbrev=False
        )
        # Nobody is asked before a command that changes nothing of theirs: `ask` alone writes, and
        # keeps the question. One that sends no text has no server to name.
        command.set_defaults(do=do, yes=True, send_text_to=[], figures=None)
        for flags, how in options if do is completion else (DATA_DIR, *options):
            command.add_argument(*flags, **how)
    return parser


def main(
    said: Sequence[str] | None = None,
    machine: Machine | None = None,
    terminal: Terminal | None = None,
) -> int:
    """Do what a command line says, and give the status that the program ends with."""
    machine = machine or Machine(os.environ, Path.home())
    terminal = terminal or Terminal(sys.stdin, sys.stdout, sys.stderr)
    parser = _parser()
    argcomplete.autocomplete(parser)
    given = parser.parse_args(said)
    if given.do is completion:
        completion(given, None, terminal)
        return 0
    # Libraries log the addresses that they ask; this program says less, and never a credential.
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    logging.getLogger("kb_mcp").setLevel(logging.INFO)
    try:
        settings = load(machine, given.data_dir)
        if given.do is follow:
            # Before the folder of the copy is made: it may not lie in what is to be read.
            read = sources.location(given.kind, given.location, machine.home)
            sources.never_written_to(settings.folder, [Source("", given.kind, read)])
        if not given.yes:
            also = f", and to {given.figures}" if given.figures else ""
            terminal.agree(f"This writes to {settings.folder}{also}.")
        with opened(machine, settings, frozenset(given.send_text_to), terminal.tell) as run:
            given.do(given, run, terminal)
    except RefusedError as error:
        terminal.tell(f"kb-mcp: {asking.refused(error)}")
        return 1
    except BrokenPipeError:
        # Whoever read the answer, such as head, has had enough of it; nothing is left to say.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        terminal.tell("kb-mcp: stopped. What came before that is kept.")
        return STOPPED
    return 0


def started(machine: Machine | None = None) -> NoReturn:
    """Do what was typed, and leave with the status of it."""
    status = main(machine=machine)
    if status == STOPPED:
        # A busy site may have asked its readers to wait for minutes, which nobody wants now.
        os._exit(status)
    sys.exit(status)
