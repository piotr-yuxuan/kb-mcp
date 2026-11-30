"""``search``, ``ask`` and ``read`` on the command line: what their tools answer, as text.

Plan 092: each command takes its tool's arguments as options and prints the very text
that the tool returns, then a newline; with ``--format json``, the tool and that text. A
refusal of the tool exits 2 with its message, a missing index 1, saying to build it.
The expectations come from the tools themselves, a ``Library`` over the same index.
"""

from __future__ import annotations

import inspect
import json
import typing
from typing import TYPE_CHECKING

import pytest

from kb_mcp.cli.main import main, parser
from kb_mcp.config.load import default_log_folder
from kb_mcp.kernel.names import EMBEDDINGS, ExitStatus
from kb_mcp.mcp.app.tools import Library, UnanswerableError
from kb_mcp.search.adapters.embedding import connect
from kb_mcp.search.adapters.model_api import endpoint
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.indexing import Embedding, build_index
from kb_mcp.search.app.meaning import Meaning
from kb_mcp.search.domain.search import Sort
from tests.answers import continuation
from tests.endpoint import Reranks, Scripted, connect_scripted, nothing_listening, serving, tiny
from tests.mirrors import LOREM, MOMENT, fillers, issue, page, write
from tests.reference import Emitted, undocumented

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from _pytest.capture import CaptureFixture

    from kb_mcp.config.settings import SearchMode
    from tests.conftest import InMemory

TOOLS = ("search", "ask", "read")
# What each command is given in a run that answers, and in one that its tool refuses.
ANSWERED = {"search": ["lorem vacation"], "ask": ["lorem vacation"], "read": ["PROJ-7"]}
REFUSED = {
    "search": ["kafka", "--cursor", "x"],
    "ask": ["kafka", "--cursor", "x"],
    "read": ["PROJ-7", "--section", "99"],
}
# The parameter of each tool that its command takes as its positional argument.
POSITIONAL = {"search": "query", "ask": "question", "read": "ref"}
# Stands for the cursor, or the offset, that the answer to the same call without it ends
# with: the call of its footer.
FOOTER = object()
# A value of each option, on the command line, that is not its default.
GIVEN = {
    "filters": "scope=space:ENG",
    "sort": "updated",
    "limit": "3",
    "cursor": "8@0",
    "max_passages": "2",
    "section": "1",
    "offset": "10",
    "find": "rollback",
    "max_chars": "40",
}
# Each tool's arguments, each option at a value not its default, a footer's call among
# them, and an unknown ref, which is an answer, not a refusal.
CALLS: list[tuple[str, dict[str, object]]] = [
    ("search", {"query": "kafka"}),
    ("search", {"query": "vacation lunch"}),
    ("search", {"query": "lorem", "limit": 3}),
    ("search", {"query": "lorem", "sort": "updated"}),
    ("search", {"sort": "created"}),
    ("search", {"query": "lorem", "filters": {"scope": "space:ENG", "source": "confluence"}}),
    ("search", {"query": "lorem", "cursor": FOOTER}),
    ("ask", {"question": "vacation lunch"}),
    ("ask", {"question": "lorem", "max_passages": 2}),
    ("ask", {"question": "kafka", "filters": {"source": "jira"}}),
    ("ask", {"question": "lorem", "cursor": FOOTER}),
    ("read", {"ref": "PROJ-7"}),
    ("read", {"ref": "confluence:4002", "section": 1}),
    ("read", {"ref": "confluence:4002", "max_chars": 40}),
    ("read", {"ref": "confluence:4002", "max_chars": 40, "offset": FOOTER}),
    ("read", {"ref": "jira:NOPE-1"}),
]


def command_line(tool: str, arguments: dict[str, object]) -> list[str]:
    """Write a call of a tool as its command's arguments, as the how-to says to."""
    line = [tool]
    for name, value in arguments.items():
        if name == POSITIONAL[tool]:
            line.insert(1, str(value))
        elif name == "filters":
            assert isinstance(value, dict)
            line += [each for key, said in value.items() for each in ("--filter", f"{key}={said}")]
        else:
            line += [f"--{name.replace('_', '-')}", str(value)]
    return line


class Mirror:
    """A data directory with an index by words and by meaning, its settings file, its endpoint."""

    def __init__(self, root: Path, url: str) -> None:
        """Write the mirror under ``root``, and index it; the tiny model is served at ``url``."""
        self.data, self.config, self.url = root / "data", root / "config.toml", url
        docs = self.data / "docs"
        fillers(docs)
        write(docs, page("4002", "Holiday canteen"), f"Leave for a meal.\n\n{LOREM}\n")
        write(docs, issue("PROJ-7", "Kafka upgrade"))
        build_index(docs, self.data / "index.sqlite", MOMENT, Embedding(tiny(), self.data / "v.db"))

    def settings(
        self, mode: SearchMode, url: str | None = None, reranking: str | None = None
    ) -> list[str]:
        """Write the settings of a run in ``mode`` through the endpoint at ``url``; give options.

        Without ``url``, the endpoint is the tiny model's, served; reranking through the
        server at ``reranking``, else none.
        """
        url = url or self.url
        reranked = (
            f"rerank.enabled = true\nrerank.url = {json.dumps(reranking)}\nrerank.depth = 4\n"
            if reranking
            else "rerank.enabled = false\n"
        )
        self.config.write_text(
            f'model = "tiny"\nsearch_mode = "{mode}"\nembedding_url = {json.dumps(url)}\n'
            + reranked,
            encoding="utf-8",
        )
        return ["--config", str(self.config), "--data-dir", str(self.data)]

    def library(self, mode: SearchMode) -> Library:
        """Give the tools over the same index, by meaning through the scripted endpoint."""
        meaning = Meaning(connect_scripted())
        return Library(SqliteIndex(self.data / "index.sqlite"), self.data / "docs", meaning, mode)


@pytest.fixture(scope="module")
def mirror(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Mirror]:
    """Give one mirror to every test of the module, which none changes, its model served."""
    with serving(Scripted()) as url:
        yield Mirror(tmp_path_factory.mktemp("mirror"), url)


def resolved(library: Library, tool: str, arguments: dict[str, object]) -> dict[str, object]:
    """Give the arguments, a footer's cursor or offset read from the answer without it."""
    footed = [name for name, value in arguments.items() if value is FOOTER]
    if not footed:
        return arguments
    first = {name: value for name, value in arguments.items() if value is not FOOTER}
    found = continuation(getattr(library, tool)(**first))
    assert found is not None
    assert found[0] == tool
    return {**first, footed[0]: found[1][footed[0]]}


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
@pytest.mark.parametrize(("tool", "arguments"), CALLS)
def test_each_command_prints_what_its_tool_returns(
    mirror: Mirror,
    mode: SearchMode,
    tool: str,
    arguments: dict[str, object],
    capsys: CaptureFixture[str],
) -> None:
    """Its standard output is the tool's answer for the same arguments, then a newline."""
    library = mirror.library(mode)
    given = resolved(library, tool, arguments)
    expected = getattr(library, tool)(**given)
    line = [*command_line(tool, given), *mirror.settings(mode)]
    capsys.readouterr()  # what the library logged here, before any configuration
    assert main(line) == ExitStatus.OK
    assert capsys.readouterr().out == f"{expected}\n"


def test_read_opens_no_server(mirror: Mirror, capsys: CaptureFixture[str]) -> None:
    """Reading neither embeds nor reranks: a remote endpoint, never allowed, refuses it not.

    Nor does a reranker that does not answer; nor is the consent to a remote endpoint
    taken.
    """
    with nothing_listening() as reranking:
        settings = mirror.settings("hybrid", "https://example.invalid/v1", reranking)
        expected = mirror.library("lexical").read("PROJ-7")
        capsys.readouterr()
        assert main(["read", "PROJ-7", *settings]) == ExitStatus.OK
    assert capsys.readouterr().out == f"{expected}\n"
    with pytest.raises(SystemExit):
        main(["read", "PROJ-7", "--allow-remote-embeddings", *settings])
    capsys.readouterr()


def test_the_commands_take_their_tools_parameters(capsys: CaptureFixture[str]) -> None:
    """Each parameter of a tool is an option of its command, by default the tool's default.

    Each is given a value of ``GIVEN``, so that a parameter added to a tool without its
    option, or its value here, fails. ``sort`` takes the sorts that the tool takes, and
    no other; the positional is required, but ``search``'s query, which the tool lets be
    empty.
    """
    program = parser()
    for tool in TOOLS:
        parameters = inspect.signature(getattr(Library, tool)).parameters
        taken = [name for name in parameters if name not in {"self", POSITIONAL[tool]}]
        parsed = program.parse_args([tool, "x"])
        for name in taken:
            default = parameters[name].default
            assert getattr(parsed, name, default) == default, (tool, name)
            # Each filter is one --filter, as the plan names it; else the parameter's name.
            option = "--filter" if name == "filters" else f"--{name.replace('_', '-')}"
            given = program.parse_args([tool, "x", option, GIVEN[name]])
            assert getattr(given, name) not in (None, default), (tool, name)
        if tool != "search":
            with pytest.raises(SystemExit):
                program.parse_args([tool])
    assert getattr(program.parse_args(["search"]), "query", "") == ""
    for each in typing.get_args(Sort):
        assert program.parse_args(["search", "--sort", each]).sort == each
    with pytest.raises(SystemExit):
        program.parse_args(["search", "--sort", "newest"])
    capsys.readouterr()


def test_format_json_gives_the_tool_and_its_text(
    mirror: Mirror, capsys: CaptureFixture[str]
) -> None:
    """One JSON document of two keys: the tool's name and its answer, for each command."""
    library = mirror.library("lexical")
    settings = mirror.settings("lexical")
    for tool, arguments in (
        ("search", {"query": "kafka"}),
        ("ask", {"question": "kafka"}),
        ("read", {"ref": "PROJ-7"}),
    ):
        expected = getattr(library, tool)(**arguments)
        assert main([*command_line(tool, arguments), "--format", "json", *settings]) == 0
        assert json.loads(capsys.readouterr().out) == {"tool": tool, "text": expected}


def test_filters_are_the_tools_and_refused_in_its_words(
    mirror: Mirror, capsys: CaptureFixture[str]
) -> None:
    """A filter misspelt, a source or a scope that no document has: the tool's refusal.

    A key given twice is refused naming it, and a filter without its value saying how
    to write one, both exit 2, as the tool's refusals do.
    """
    library = mirror.library("lexical")
    settings = mirror.settings("lexical")
    for filters in ({"spaec": "ENG"}, {"source": "nope"}, {"scope": "space:NOPE"}):
        with pytest.raises(UnanswerableError) as refused:
            library.search("kafka", filters)
        line = command_line("search", {"query": "kafka", "filters": filters})
        assert main([*line, *settings]) == ExitStatus.REFUSED
        said = capsys.readouterr()
        assert said.out == ""
        assert str(refused.value) in said.err
    twice = ["search", "kafka", "--filter", "scope=space:ENG", "--filter", "scope=project:PROJ"]
    assert main([*twice, *settings]) == ExitStatus.REFUSED
    assert "--filter: scope given twice" in capsys.readouterr().err
    with pytest.raises(SystemExit) as parsed:
        main(["search", "kafka", "--filter", "scope", *settings])
    assert parsed.value.code == ExitStatus.REFUSED
    assert "'scope' has no '=': write KEY=VALUE" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search", {"query": "kafka", "cursor": "not-a-cursor"}),
        ("search", {"query": "kafka " * 200}),
        ("ask", {"question": "kafka", "cursor": "8@0"}),
        ("read", {"ref": "PROJ-7", "section": 99}),
    ],
)
def test_a_refusal_of_the_tool_exits_2_with_its_message(
    mirror: Mirror,
    tool: str,
    arguments: dict[str, object],
    capsys: CaptureFixture[str],
) -> None:
    """What the tool cannot answer as asked: exit 2, its message on stderr, nothing on stdout."""
    with pytest.raises(UnanswerableError) as refused:
        getattr(mirror.library("lexical"), tool)(**arguments)
    line = [*command_line(tool, arguments), *mirror.settings("lexical")]
    assert main(line) == ExitStatus.REFUSED
    said = capsys.readouterr()
    assert said.out == ""
    assert f"{tool}.refused" in said.err
    assert str(refused.value) in said.err


def test_a_refusal_s_message_is_on_stderr_alone(
    mirror: Mirror, capsys: CaptureFixture[str]
) -> None:
    """The message, which quotes a filter's value, is said on stderr, never in the log file.

    It is said at ``--log-level error`` too, which the how-to gives a subagent.
    """
    scope = "space:PRIVATESCOPE"
    line = ["search", "kafka", "--filter", f"scope={scope}", *mirror.settings("lexical")]
    assert main(line) == ExitStatus.REFUSED
    assert scope in capsys.readouterr().err
    assert main([*line, "--log-level", "error"]) == ExitStatus.REFUSED
    assert scope in capsys.readouterr().err
    logs = default_log_folder()
    written = [path.read_text("utf-8") for path in logs.glob("search-*.jsonl")]
    assert written
    assert all('"search.refused"' in each and scope not in each for each in written)


@pytest.mark.parametrize("tool", TOOLS)
def test_no_index_exits_1_saying_to_index(
    tmp_path: Path, tool: str, capsys: CaptureFixture[str]
) -> None:
    """No index in the data directory: exit 1, saying to run ``kb-mcp index``, nothing printed.

    A file there that is no index, or that cannot be read: exit 1 too, its reason saying
    which, and for the second to check its permissions.
    """
    data = tmp_path / "data"
    settings = ["--config", str(tmp_path / "none.toml"), "--data-dir", str(data)]
    assert main([tool, "kafka", *settings]) == ExitStatus.FAILED
    said = capsys.readouterr()
    assert said.out == ""
    assert f"{tool}.index_unavailable" in said.err
    assert "no index at" in said.err
    assert "kb-mcp index" in said.err
    data.mkdir()
    (data / "index.sqlite").write_text("not a database", encoding="utf-8")
    assert main([tool, "kafka", *settings]) == ExitStatus.FAILED
    said = capsys.readouterr()
    assert said.out == ""
    assert f"{tool}.index_unavailable" in said.err
    assert "is not an index that this version reads" in said.err
    (data / "index.sqlite").chmod(0)
    try:
        assert main([tool, "kafka", *settings]) == ExitStatus.FAILED
    finally:
        (data / "index.sqlite").chmod(0o600)
    said = capsys.readouterr()
    assert said.out == ""
    assert "cannot be read" in said.err
    assert "check its permissions" in said.err
    assert "no index at" not in said.err


@pytest.mark.parametrize("tool", ["search", "ask"])
def test_an_endpoint_that_fails_ranks_by_words_and_warns_on_stderr(
    mirror: Mirror, tool: str, capsys: CaptureFixture[str]
) -> None:
    """Hybrid, nothing listening: the answer by words, its note saying so; the warning on stderr."""
    with nothing_listening() as url:
        settings = mirror.settings("hybrid", url)
        with endpoint(url, None, EMBEDDINGS, remote_allowed=False) as opened:
            meaning = Meaning(lambda model: connect(opened, model))
            library = Library(
                SqliteIndex(mirror.data / "index.sqlite"), mirror.data / "docs", meaning, "hybrid"
            )
            expected = getattr(library, tool)("vacation lunch")
        capsys.readouterr()
        assert main([tool, "vacation lunch", *settings]) == ExitStatus.OK
    said = capsys.readouterr()
    assert "Ranked by words alone" in expected
    assert said.out == f"{expected}\n"
    assert "search.fallback" in said.err


def test_the_query_the_question_and_the_filters_are_not_logged(mirror: Mirror) -> None:
    """Their runs' starts read ``[not logged]`` in their places, a mirror's queries being private.

    A filter is left out whole, given spaced from its option or after an ``=``; a ref
    too, which may be a page's address and title. A query that a later argument
    repeats, or ends after an ``=``, is left out too, as is that argument, but the
    command's name, which the log always names.
    """
    settings = mirror.settings("lexical")
    filters = ["--filter", "scope=space:ENG", "--filter=source=confluence"]
    assert main(["search", "kafka", *filters, *settings]) == 0
    assert main(["ask", "kafka upgrade", *settings]) == 0
    assert main(["read", "PROJ-7", *settings]) == 0
    assert main(["search", "ENG", "--filter", "scope=ENG", *settings]) == 0
    assert main(["search", "3", "--limit", "3", *settings]) == 0
    assert main(["search", "search", *settings]) == 0
    logs = default_log_folder()
    starts = [
        json.loads(line)["arguments"]
        for path in logs.glob("*.jsonl")
        for line in path.read_text("utf-8").splitlines()
        if '"run.start"' in line
    ]
    hidden = "[not logged]"
    assert sorted(starts) == sorted(
        [
            ["search", hidden, "--filter", hidden, hidden, *settings],
            ["ask", hidden, *settings],
            ["read", hidden, *settings],
            ["search", hidden, "--filter", hidden, *settings],
            ["search", hidden, "--limit", hidden, *settings],
            ["search", hidden, *settings],
        ]
    )


def recorded(tool: str, mirror: Mirror, telemetry: InMemory, root: Path) -> Emitted:
    """Gather what runs of a command record: by meaning and reranked, then neither answering.

    Then a call that its tool refuses, and a data directory without an index.
    """
    emitted = Emitted()
    for answering in (True, False):
        with (
            serving(Scripted()) if answering else nothing_listening() as url,
            serving(Reranks()) if answering else nothing_listening() as reranking,
        ):
            settings = mirror.settings("hybrid", url, reranking)
            with emitted.gathering(telemetry, tool):
                assert main([tool, *ANSWERED[tool], *settings]) == ExitStatus.OK
    with emitted.gathering(telemetry, tool):
        assert main([tool, *REFUSED[tool], *mirror.settings("lexical")]) == ExitStatus.REFUSED
    empty = ["--config", str(root / "none.toml"), "--data-dir", str(root / "data")]
    with emitted.gathering(telemetry, tool):
        assert main([tool, "x", *empty]) == ExitStatus.FAILED
    return emitted


def test_search_records_as_documented(mirror: Mirror, telemetry: InMemory, tmp_path: Path) -> None:
    """Its page lists what its runs record, and they record what it lists."""
    assert undocumented("search", recorded("search", mirror, telemetry, tmp_path)) == []


def test_ask_records_as_documented(mirror: Mirror, telemetry: InMemory, tmp_path: Path) -> None:
    """Its page lists what its runs record, and they record what it lists."""
    assert undocumented("ask", recorded("ask", mirror, telemetry, tmp_path)) == []


def test_read_records_as_documented(mirror: Mirror, telemetry: InMemory, tmp_path: Path) -> None:
    """Its page lists what its runs record, and they record what it lists."""
    assert undocumented("read", recorded("read", mirror, telemetry, tmp_path)) == []
