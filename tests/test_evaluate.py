"""Evaluating the strategies on golden questions, with the tiny model (plans 011, 018)."""

from __future__ import annotations

import contextlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, override

import httpx
import pytest
import yaml
from structlog.testing import capture_logs

from kb_mcp.cli.main import main
from kb_mcp.config.settings import Settings
from kb_mcp.evaluation import measures as rules
from kb_mcp.evaluation import rankings
from kb_mcp.evaluation.golden import GoldenError, Question, read_golden
from kb_mcp.evaluation.measures import ASK_HEADER, HEADER, AgentAnswer, grade, table
from kb_mcp.evaluation.rankings import (
    EvaluatedIndex,
    EvaluationError,
    evaluate,
    record,
    verdicts,
)
from kb_mcp.kernel.names import CHARACTERS_PER_TOKEN, CHUNKINGS, ExitStatus
from kb_mcp.mcp.app.tools import SEARCH_LIMIT, Library
from kb_mcp.search import vectors as vectors_module
from kb_mcp.search.app.meaning import Meaning
from kb_mcp.search.embedding import ModelError
from kb_mcp.search.indexing import build_index
from kb_mcp.search.reader import SqliteIndex, reading
from tests.answers import NO_STRONG, hits_of
from tests.endpoint import (
    DIGEST,
    Reranks,
    Scripted,
    connect_scripted,
    listed,
    nothing_listening,
    serving,
    tiny,
)
from tests.mirrors import FILLERS, MOMENT, fillers, issue, page, write
from tests.test_cli import logged_as
from tests.test_observed import said

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch

    from kb_mcp.search.embedding import Embedder
    from tests.conftest import InMemory

GOLDEN = """
- id: q1
  question: "vacation lunch"
  expected: ["4002"]
  groups: [paraphrase, en]
  evidence: {"4002": "leave for a meal"}
- id: q2
  question: "revert release"
  expected: ["4003"]
  partial: ["https://example.atlassian.net/wiki/spaces/ENG/pages/4002/x"]
  groups: [keyword]
- id: q3
  question: "PROJ-7 upgrade"
  expected: [PROJ-7]
"""
REFUSED = 2
# Plan 002's golden set, whose keys a golden file takes as refs.
SANDBOX_SET = Path(__file__).parents[1] / "sandbox" / "golden.yaml"
# Seconds that connecting takes in the test of timing: beyond any query's.
LOADING = 1000


@pytest.fixture
def data(tmp_path: Path, monkeypatch: MonkeyPatch) -> Path:
    """Give a data directory with a mirror and its index."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    docs = tmp_path / "data" / "docs"
    fillers(docs)
    write(docs, page("4002", "Holiday canteen"), "# Holiday canteen\n\nLeave for a **meal**.\n")
    write(docs, page("4003", "Words"), "revert release\n")
    write(docs, issue("PROJ-7", "Kafka upgrade"))
    build_index(docs, tmp_path / "data" / "index.sqlite", MOMENT)
    return tmp_path / "data"


def options(data: Path, url: str = "http://127.0.0.1:11434/v1") -> list[str]:
    """Write settings naming the tiny model and an endpoint; give the options to read them."""
    config = data.parent / "config.toml"
    config.write_text(f'model = "tiny"\nembedding_url = "{url}"\n', encoding="utf-8")
    return ["--config", str(config), "--data-dir", str(data)]


def golden(data: Path, text: str = GOLDEN) -> list:
    """Read golden questions against the data directory's mirror, the skipped left aside."""
    return read_golden(text, Library(SqliteIndex(data / "index.sqlite"), data / "docs").resolve)[0]


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("- {id: q1, question: x, expected: ['4002'], weight: 2}", r"golden\[0\]: unknown field"),
        ("- {id: q1, question: x}", r"golden\[0\]\.expected"),
        (f"- {{id: q1, question: {'x' * 501}, expected: ['4002']}}", r"question: at most 500"),
        ("- {id: q1, question: x, expected: ['4002']}\n" * 2, "an id given twice"),
        ("[]", "golden: no question"),
        ("- {id: q1, question: x, expected: []}", r"No question left to measure.*expected ref"),
        (
            "- {id: q1, question: x, expected: [], partial: ['4002']}",
            r"golden\[0\]: partial: only beside an expected ref",
        ),
        (
            "- {id: q1, question: x, expected: ['4002'], evidence: {'4003': y}}",
            r"golden\[0\]: evidence: only for an expected ref",
        ),
        ("- {id: q1, question: x, expected: ['4002'], groups: [all]}", r"groups: each once"),
        ("- {id: q1, question: x, expected: ['4002'], groups: [en, en]}", r"groups: each once"),
        ("- {id: q1, question: x, expected: ['4002'], 7: x}", r"golden\[0\]: unknown field 7"),
        (
            "- {id: q1, question: x, expected: ['4002'], evidence: {'4002': '**'}}",
            r"evidence: a phrase of a word or more",
        ),
        (
            "- {id: q1, question: x, expected: ['4002'], evidence: {'4002': '.'}}",
            r"evidence: a phrase of a word or more",
        ),
        (
            "- {id: q1, question: x, expected: ['4002'], evidence: {4002: a phrase}}",
            r"evidence: refs as text, in quotes",
        ),
        ("{id: q1}", "golden: expected a list"),
        ("- [unclosed", "not a golden file"),
        ("- {id: 1, question: x, expected: ['4002']}", r"golden\[0\]\.id: expected a string"),
        ("- 3", r"golden\[0\]: expected an object"),
        (
            "- {id: q1, question: x, expected: ['4002'], partial: null}",
            r"golden\[0\]\.partial: expected a list",
        ),
        (
            "- {id: q1, question: x, expected: ['4002'], evidence: {'4002': 3}}",
            r"golden\[0\]\.evidence\.4002: expected a string",
        ),
        ("- {id: q1}", r"golden\[0\]\.question: missing; golden\[0\]\.expected: missing"),
    ],
)
def test_a_golden_file_is_refused_by_name(data: Path, text: str, named: str) -> None:
    """Each fault names where it is; nothing is half-read."""
    with pytest.raises(GoldenError, match=named):
        golden(data, text)


def test_the_sandbox_s_golden_set_reads_as_written() -> None:
    """Plan 002's set as a golden file, its overlap and language as groups, reads whole.

    Each question keeps its id, its text, its groups, and its refs and evidence, each
    ref as the path that the mirror gives it.
    """

    def path(ref: str) -> str:
        return f"mirror/{ref}.md"

    items = yaml.safe_load(SANDBOX_SET.read_text("utf-8"))
    written = [
        {
            "id": item["id"],
            "question": item["question"],
            "expected": item["expected"],
            "partial": item["partial"],
            "groups": [item["overlap"], item["lang"]],
            "evidence": item["evidence"],
        }
        for item in items
    ]
    assert read_golden(yaml.safe_dump(written, allow_unicode=True), path) == (
        [
            Question(
                id=item["id"],
                text=item["question"],
                expected=tuple(path(ref) for ref in item["expected"]),
                partial=tuple(path(ref) for ref in item["partial"]),
                groups=(item["overlap"], item["lang"]),
                evidence={path(ref): phrase for ref, phrase in item["evidence"].items()},
            )
            for item in items
        ],
        [],
    )


def test_refs_resolve_as_read_takes_them(data: Path) -> None:
    """A page id, an address and an issue key all name their path in the mirror."""
    q1, q2, q3 = golden(data)
    assert q1.expected == ("confluence/ENG/4002-holiday-canteen.md",)
    assert q2.partial == q1.expected
    assert q3.expected == ("jira/PROJ/PROJ-7.md",)
    assert q1.evidence == {q1.expected[0]: "leave for a meal"}


# GOLDEN, and a question whose expected ref names no document of the index.
STALE = GOLDEN + "- {id: q4, question: lost, expected: ['4003', '9999'], partial: ['4002']}\n"
# Each command that reads a golden file, and the results file that it writes, if any.
READERS = [
    (["eval", "--yes", "--chunking", "windows"], "eval/results/*.json"),
    (["eval", "--yes", "--depth", "2"], "eval/results/*-rerank.json"),
    (["eval-agents", "prepare", "--model", "haiku", "--out", "runs", "--dry-run"], None),
]


def read_by(data: Path, command: list[str], text: str) -> int:
    """Run a command on golden questions, with an endpoint of embeddings and a reranker.

    It runs beside the data directory, where a relative --out is outside any git tree.
    """
    (data / "golden.yaml").write_text(text, encoding="utf-8")
    with (
        contextlib.chdir(data.parent),
        serving(Scripted()) as url,
        serving(Reranks()) as rerank_url,
    ):
        given = options(data, url)
        config = data.parent / "config.toml"
        config.write_text(f'{config.read_text("utf-8")}[rerank]\nurl = "{rerank_url}"\n', "utf-8")
        return main([*command, str(data / "golden.yaml"), *given])


@pytest.mark.parametrize(("command", "results"), READERS)
def test_a_stale_expected_ref_skips_its_question_and_names_it(
    data: Path, capsys: CaptureFixture[str], command: list[str], results: str | None
) -> None:
    """D3: q4 expects a ref that names no document; the others are measured, as alone.

    Each command names q4 by its ref and why, in its output and its results file.
    """
    resolve = Library(SqliteIndex(data / "index.sqlite"), data / "docs").resolve
    questions, skipped = read_golden(STALE, resolve)
    assert questions == read_golden(GOLDEN, resolve)[0]
    assert [(each["id"], each["ref"]) for each in skipped] == [("q4", "9999")]
    assert read_by(data, command, STALE) == 0
    [line] = [line for line in capsys.readouterr().out.splitlines() if "q4" in line]
    assert "'9999'" in line
    assert "no document" in line
    if results:
        [kept] = data.glob(results)
        assert json.loads(kept.read_text("utf-8"))["skipped"] == skipped


@pytest.mark.parametrize(("command", "results"), READERS)
def test_a_golden_file_not_utf8_is_refused(
    data: Path, capsys: CaptureFixture[str], command: list[str], results: str | None
) -> None:
    """D5: exit 2, as any golden file refused, naming the file and saying to save it as UTF-8.

    Its question in Latin-1, as an editor may save it; nothing is evaluated.
    """
    golden_file = data / "golden.yaml"
    golden_file.write_bytes(
        GOLDEN.replace("vacation lunch", "vacances \u00e0 midi").encode("latin-1")
    )
    assert main([*command, str(golden_file), *options(data)]) == REFUSED
    err = capsys.readouterr().err
    event = "eval.agent.refused" if results is None else "eval.refused"
    assert ("error", event) in said(err)
    assert f"{golden_file}: not UTF-8" in err
    assert "save it as UTF-8" in err
    assert not (data / "eval").exists()


@pytest.mark.parametrize(("command", "results"), READERS)
def test_an_ambiguous_golden_ref_names_the_golden_file(
    data: Path, capsys: CaptureFixture[str], command: list[str], results: str | None
) -> None:
    """D5: 10007, a page's id and PROJ-7's, still refuses the run, exit 2, naming the file.

    The golden file comes first, then the refs to choose from; nothing is evaluated.
    """
    write(data / "docs", page("10007", "Namesake"), "# Namesake\n\nAnother upgrade.\n")
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    assert read_by(data, command, GOLDEN.replace("[PROJ-7]", "['10007']")) == REFUSED
    err = capsys.readouterr().err
    event = "eval.agent.refused" if results is None else "eval.refused"
    assert ("error", event) in said(err)
    named = re.search(rf"{re.escape(str(data / 'golden.yaml'))}: .*names several documents", err)
    assert named is not None
    assert "PROJ-7" in err[named.end() :]
    assert not (data / "eval").exists()


@dataclass(frozen=True)
class Golden:
    """A golden file: its text, written in its encoding, or no file at all; the pages it needs.

    The pages are added to the mirror, and the index built again, before it is read.
    """

    text: str | None
    encoding: str = "utf-8"
    pages: tuple[tuple[str, str, str], ...] = ()  # each page's id, title and body


# Each golden file that every command refuses, exit 2, and what the refusal says: what was
# wrong and where, the value or the valid ones, and what to do; $golden is the file's path.
GOLDEN_REFUSALS: list[tuple[Golden, tuple[str, ...]]] = [
    (Golden("- [unclosed"), ("not a golden file", "line 1")),
    (Golden("{id: q1}"), ("golden: expected a list",)),
    (Golden("- 3"), ("golden[0]: expected an object",)),
    (Golden("- {id: q1}"), ("golden[0].question: missing", "golden[0].expected: missing")),
    (Golden("- {id: 1, question: x, expected: ['4002']}"), ("golden[0].id: expected a string",)),
    (
        Golden("- {id: q1, question: x, expected: ['4002'], partial: null}"),
        ("golden[0].partial: expected a list",),
    ),
    (
        Golden("- {id: q1, question: x, expected: ['4002'], weight: 2}"),
        ("golden[0]: unknown field weight",),
    ),
    (
        Golden(f"- {{id: q1, question: {'x' * 501}, expected: ['4002']}}"),
        ("golden[0]", "question: at most 500 characters"),
    ),
    (
        Golden("- {id: q1, question: x, expected: []}"),
        ("No question left to measure", "expected: []", "add one with an expected ref"),
    ),
    (
        Golden("- {id: q1, question: x, expected: [], partial: ['4002']}"),
        ("golden[0]", "partial: only beside an expected ref"),
    ),
    (
        Golden("- {id: q1, question: x, expected: ['4002'], evidence: {'4003': y}}"),
        ("golden[0]", "evidence: only for an expected ref"),
    ),
    (
        Golden("- {id: q1, question: x, expected: ['4002'], evidence: {'4002': '**'}}"),
        ("golden[0]", "evidence: a phrase of a word or more"),
    ),
    (
        Golden("- {id: q1, question: x, expected: ['4002'], evidence: {4002: a phrase}}"),
        ("golden[0]", "evidence: refs as text, in quotes"),
    ),
    (
        Golden("- {id: q1, question: x, expected: ['4002'], groups: [all]}"),
        ("golden[0]", 'groups: each once, and not "all"'),
    ),
    (Golden("[]"), ("golden: no question, or an id given twice",)),
    (
        Golden("- {id: q1, question: x, expected: ['4002']}\n" * 2),
        ("golden: no question, or an id given twice",),
    ),
    (
        Golden("- {id: q1, question: x, expected: ['9999']}"),
        ("No question left to measure", "q1, for '9999'", "kb-mcp index"),
    ),
    (
        Golden(GOLDEN.replace("vacation lunch", "vacances à midi"), "latin-1"),
        ("$golden: not UTF-8", "at byte", "save it as UTF-8"),
    ),
    (
        Golden(
            "- {id: q1, question: x, expected: ['10007']}",
            pages=(("10007", "Namesake", "# Namesake\n\nAnother upgrade.\n"),),
        ),
        ("$golden", '"10007" names several documents', "give one", "PROJ-7"),
    ),
]
# A golden file that is not there, which the command's options refuse before it runs.
GOLDEN_MISSING = Golden(None)
REFUSED_OPTIONS = (("error", "run.refused"),)


@dataclass(frozen=True)
class Refusal:
    """A run that ``eval`` refuses, or cannot make, and what it says, by index or by depth.

    Run on ``golden`` with ``given``: the mirror's files ``damaged``, written so once the
    index is built, and ``removed``; the endpoint of embeddings answering as ``answers``,
    the reranking server as ``reranks``, or nothing listening for None; the vector cache's
    lock held when ``locked``. ``said`` is the substance, as in GOLDEN_REFUSALS, and
    ``events`` what the run logs.
    """

    said: tuple[str, ...]
    golden: Golden = Golden(GOLDEN)
    status: int = ExitStatus.REFUSED
    events: tuple[tuple[str, str], ...] = (("error", "eval.refused"),)
    given: tuple[str, ...] = ()
    damaged: Mapping[str, str] = field(default_factory=dict)
    removed: tuple[str, ...] = ()
    answers: Scripted | None = field(default_factory=Scripted)
    reranks: Reranks | None = field(default_factory=Reranks)
    locked: bool = False


def refused_by(data: Path, command: list[str], case: Refusal) -> int:
    """Run a command as a refusal's case says, beside the data directory; give its status."""
    golden_file = data / "golden.yaml"
    if case.golden.text is not None:
        golden_file.write_bytes(case.golden.text.encode(case.golden.encoding))
    for page_id, title, body in case.golden.pages:
        write(data / "docs", page(page_id, title), body)
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    for name, text in case.damaged.items():
        (data / "docs" / name).write_text(text, encoding="utf-8")
    for name in case.removed:
        (data / "docs" / name).unlink()
    store = data / "vectors.sqlite"
    with (
        contextlib.chdir(data.parent),
        serving(case.answers) if case.answers else nothing_listening() as url,
        serving(case.reranks) if case.reranks else nothing_listening() as rerank_url,
        vectors_module.exclusive(store) if case.locked else contextlib.nullcontext(),
    ):
        given = options(data, url)
        config = data.parent / "config.toml"
        config.write_text(f'{config.read_text("utf-8")}[rerank]\nurl = "{rerank_url}"\n', "utf-8")
        return main([*command, str(golden_file), *given, *case.given])


# What a run that measures nothing logs, exit 1.
MEASURED_NOTHING = (("error", "eval.not_evaluated"),)
WINDOWS = ("--chunking", "windows")
# What eval refuses, cannot do, or cannot rule on, beside the golden files refused.
EVAL_REFUSALS = [
    *(Refusal(said, golden) for golden, said in GOLDEN_REFUSALS),
    Refusal(("$golden: not a file",), GOLDEN_MISSING, events=REFUSED_OPTIONS),
    Refusal(
        ("tiny, semantic: Ranked by words alone",),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        given=WINDOWS,
        answers=Scripted(refused={"revert release"}),
    ),
    Refusal(
        ("tiny: q2: confluence/ENG/4003-words.md is not in its index", "run embed again"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        given=WINDOWS,
        removed=("confluence/ENG/4003-words.md",),
    ),
    Refusal(
        ("no answer from the embedding endpoint", "is it running?", "ollama serve"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        given=WINDOWS,
        answers=None,
    ),
    Refusal(
        ("confluence/_source.json: not JSON", "kb-mcp prepare"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        given=WINDOWS,
        damaged={"confluence/_source.json": "{not json"},
    ),
    Refusal(
        ("vectors.sqlite.lock", "wait for the kb-mcp embed or the prune that holds it to end"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        given=WINDOWS,
        locked=True,
    ),
    Refusal(
        ("Chunking for tiny", "no verdict", "its control, windows, was not run"),
        status=ExitStatus.OK,
        events=(),
        given=("--chunking", "sections"),
    ),
    Refusal(
        ("Chunking for tiny", "no verdict", "no challenger of its family was run"),
        status=ExitStatus.OK,
        events=(),
        given=WINDOWS,
    ),
    Refusal(
        ("Chunking for tiny", "no verdict", "no golden question has a measure of Evidence@ask"),
        golden=Golden(GOLDEN.replace('  evidence: {"4002": "leave for a meal"}\n', "")),
        status=ExitStatus.OK,
        events=(),
        given=("--chunking", "sections", *WINDOWS),
    ),
    *(
        Refusal(
            (f"{given[0]}: read only with --depth", f"add --depth, or drop {given[0]}"),
            events=REFUSED_OPTIONS,
            given=given,
        )
        for given in [("--sample", "2"), ("--seed", "5"), ("--seed", "11")]
    ),
    Refusal(
        ("--seed: read only with --sample", "add --sample N, or drop --seed"),
        events=REFUSED_OPTIONS,
        given=("--depth", "10", "--seed", "5"),
    ),
]


@pytest.mark.parametrize("case", EVAL_REFUSALS, ids=lambda case: case.said[-1])
def test_eval_refusals_keep_their_substance(
    data: Path, capsys: CaptureFixture[str], monkeypatch: MonkeyPatch, case: Refusal
) -> None:
    """R7: each says what was wrong and where, the value or the valid ones, what to do.

    Refused, exit 2, or unable to measure, exit 1, eval writes no results; a default rule
    without a verdict says why, and the run goes on to its results.
    """
    monkeypatch.setattr(vectors_module, "WAIT_S", 0)
    assert refused_by(data, ["eval", "--yes"], case) == case.status
    out, err = capsys.readouterr()
    golden = {"golden": str(data / "golden.yaml")}
    expected = [Template(each).substitute(golden) for each in case.said]
    assert [each for each in expected if each not in out + err] == []
    assert set(case.events) <= set(said(err))
    assert (data / "eval" / "results").exists() is (case.status == ExitStatus.OK)


def test_a_stale_partial_ref_is_dropped(data: Path) -> None:
    """D3: a partial ref that names no document leaves its question, which is measured."""
    [q1] = golden(data, "- {id: q1, question: x, expected: ['4002'], partial: [PROJ-8, '4003']}")
    assert q1.partial == ("confluence/ENG/4003-words.md",)


def test_a_skipped_question_says_how_to_bring_the_index_up_to_date(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """D3: an index older than the mirror misses documents; ``kb-mcp index`` updates it."""
    assert read_by(data, READERS[-1][0], STALE) == 0
    out = capsys.readouterr().out
    assert "older than the mirror misses documents" in out
    assert "kb-mcp index brings it up to date" in out


def test_two_refs_of_one_document_count_once(data: Path) -> None:
    """D3, E16: a page's id and its address name one document, expected or helping, once.

    Found, it is all that is expected: recall is whole, for search and for an agent alike.
    """
    address = "https://example.atlassian.net/wiki/spaces/ENG/pages"
    [q1] = golden(
        data,
        f"- {{id: q1, question: x, expected: ['4002', '{address}/4002/x'],"
        f" partial: ['4003', '{address}/4003/y']}}",
    )
    assert q1.expected == ("confluence/ENG/4002-holiday-canteen.md",)
    assert q1.partial == ("confluence/ENG/4003-words.md",)
    assert rules.measure(list(q1.expected), q1).recall == 1.0
    answer = AgentAnswer(found=True, answer="x", sources=("4002",))
    graded = grade(answer, q1, {"4002": q1.expected[0]}.get, lambda _: "", answered=1)
    assert graded.recall == 1.0


def test_no_question_left_refuses(data: Path, capsys: CaptureFixture[str]) -> None:
    """D3: with every question skipped, the run refuses, naming each and what to run."""
    text = "- {id: q1, question: x, expected: ['9999']}\n- {id: q2, question: y, expected: ['8']}"
    with pytest.raises(GoldenError, match=r"No question left.*q1, for '9999'.*q2, for '8'.*index"):
        golden(data, text)
    (data / "golden.yaml").write_text(text, encoding="utf-8")
    assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data)]) == REFUSED
    assert "No question left to measure" in capsys.readouterr().err
    assert not (data / "eval").exists()


# Three questions that the mirror holds no answer to: no word of n1 is in it, one of n2's two
# is, and the one of n3 is, so that words take it for a strong match.
NOT_HELD = """
- {id: n1, question: zebra crossing, expected: []}
- {id: n2, question: holiday allowance, expected: [], groups: [en]}
- {id: n3, question: canteen, expected: []}
"""


def test_a_question_the_mirror_does_not_hold_is_read(data: Path) -> None:
    """``expected: []``, written out: a question with no expected document, and not skipped."""
    resolve = Library(SqliteIndex(data / "index.sqlite"), data / "docs").resolve
    questions, skipped = read_golden(GOLDEN + NOT_HELD, resolve)
    assert skipped == []
    assert questions[:3] == golden(data)
    assert questions[3:] == [
        Question(id="n1", text="zebra crossing", expected=()),
        Question(id="n2", text="holiday allowance", expected=(), groups=("en",)),
        Question(id="n3", text="canteen", expected=()),
    ]


@pytest.mark.parametrize(
    ("more", "named"),
    [
        ("expected: [], evidence: {'4002': meal}", "evidence: only for an expected ref"),
        ("expected: [], partial: ['4002']", "partial: only beside an expected ref"),
        ("groups: [en]", r"golden\[3\]\.expected: missing"),
    ],
    ids=["evidence", "a helping ref", "the key forgotten"],
)
def test_a_question_not_held_takes_neither_evidence_nor_a_helping_ref(
    data: Path, more: str, named: str
) -> None:
    """Nor is one without the key ``expected`` taken for one: forgotten, it is refused."""
    with pytest.raises(GoldenError, match=named):
        golden(data, f"{GOLDEN}- {{id: n1, question: x, {more}}}\n")


@pytest.mark.parametrize(("command", "results"), READERS)
def test_a_golden_file_with_no_question_held_is_refused(
    data: Path, capsys: CaptureFixture[str], command: list[str], results: str | None
) -> None:
    """Exit 2, saying why and what to add, and naming the question skipped; nothing is measured."""
    stale = "- {id: q4, question: lost, expected: ['9999']}\n"
    assert read_by(data, command, NOT_HELD + stale) == REFUSED
    err = capsys.readouterr().err
    event = "eval.agent.refused" if results is None else "eval.refused"
    assert ("error", event) in said(err)
    for each in ("No question left to measure", "expected: []", "add one with", "q4, for '9999'"):
        assert each in err
    assert not (data / "eval").exists()


def measured_keys(data: Path, command: list[str], results: str, text: str) -> dict[str, object]:
    """Run ``eval`` on golden questions; give what its results file measures, the times aside."""
    for kept in data.glob(results):
        kept.unlink()
    assert read_by(data, command, text) == 0
    [kept] = data.glob(results)
    written = json.loads(kept.read_text("utf-8"))
    measures = ("per", "groups", "ranks", "asked", "asked_per", "aligned", "raw", "recall")
    return {
        "skipped": written["skipped"],
        "measured": [
            {key: each[key] for key in measures if key in each}
            for each in written.get("indexes", written.get("arms"))
        ],
        "verdicts": [
            {key: each[key] for key in ("control", "reason", "means", "adjusted", "losses")}
            for each in written["verdicts"]
        ],
    }


@pytest.mark.parametrize(
    ("command", "results"),
    [*READERS[:2], (["eval", "--yes", "--depth", "2", "--sample", "2"], READERS[1][1])],
    ids=["eval", "depth", "sample"],
)
def test_questions_not_held_change_no_measure_of_the_others(
    data: Path, capsys: CaptureFixture[str], command: list[str], results: str
) -> None:
    """With and without them, before and among the others: the same measures, sample, verdicts.

    ``eval --depth`` measures none of them, and says how many it left out.
    """
    stale = "- {id: q4, question: lost, expected: ['9999']}\n"
    alone = measured_keys(data, command, results, GOLDEN + stale)
    first, _, rest = NOT_HELD.partition("- {id: n2")
    q1, _, others = GOLDEN.partition("- id: q2")
    among = f"{first}{q1.lstrip()}- {{id: n2{rest}- id: q2{others}{stale}"
    capsys.readouterr()
    assert measured_keys(data, command, results, among) == alone
    left_out = "Left out, not held, expected: []: 3." in capsys.readouterr().out.splitlines()
    assert left_out is ("--depth" in command)


def test_eval_says_where_the_server_warns(data: Path, capsys: CaptureFixture[str]) -> None:
    """Three counts by mode: an expected document first, none first, and not held.

    By words, as the mirror is written: q1's are in no document, so it warns and nothing
    expected is first; q2's are all in its document and q3 names its own, so neither warns;
    n1 and n2 warn, and n3, whose word a page holds, does not. In every mode, the results
    say of each question what the second line of ``search``'s answer says, and by meaning
    alone, whose ranking judges none, null.
    """
    command = ["eval", "--yes", "--chunking", "windows"]
    assert read_by(data, command, GOLDEN + NOT_HELD) == 0
    out = capsys.readouterr().out.splitlines()
    said_by_mode = [line for line in out if line.startswith("Warned, windows, ")]
    assert [line.split(", ")[2].split(":")[0] for line in said_by_mode] == ["lexical", "hybrid"]
    assert said_by_mode[0] == (
        "Warned, windows, lexical: 0 of 2 with an expected document first, 1 of 1 without,"
        " 2 of 3 not held"
    )
    [results] = (data / "eval" / "results").glob("*.json")
    written = json.loads(results.read_text("utf-8"))
    assert written["not_held"] == ["n1", "n2", "n3"]
    [index] = written["indexes"]
    library = Library(
        SqliteIndex(data / "eval" / "indexes" / "windows" / "tiny.sqlite"),
        data / "docs",
        Meaning(connect_scripted()),
    )
    asked = {each["id"]: each["question"] for each in yaml.safe_load(GOLDEN + NOT_HELD)}
    for mode in ("lexical", "hybrid"):
        second = {
            name: library.in_mode(mode).search(text).splitlines()[1] for name, text in asked.items()
        }
        assert index["warned"][mode] == {name: line == NO_STRONG for name, line in second.items()}
    assert index["warned"]["semantic"] == dict.fromkeys(asked)


def test_without_a_question_not_held_eval_says_nothing_of_warnings(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """The results keep the others' warnings, and an empty list of those not held."""
    assert read_by(data, ["eval", "--yes", "--chunking", "windows"], GOLDEN) == 0
    assert "Warned" not in capsys.readouterr().out
    [results] = (data / "eval" / "results").glob("*.json")
    written = json.loads(results.read_text("utf-8"))
    assert written["not_held"] == []
    assert written["indexes"][0]["warned"]["lexical"] == {"q1": True, "q2": False, "q3": False}


def test_a_page_that_quotes_the_warning_is_no_warning(data: Path) -> None:
    """Only the header's second line warns: a page may hold the same words, on their own line."""
    write(data / "docs", page("4004", "Tips"), f"# Tips\n\nzanzibar\n\n{NO_STRONG}\n")
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    text = "- {id: q1, question: zanzibar, expected: ['4004']}\n"
    answer = Library(SqliteIndex(data / "index.sqlite"), data / "docs").search("zanzibar")
    assert NO_STRONG in answer
    settings = Settings(data_dir=data, model="tiny")
    [run] = evaluate(settings, golden(data, text), evaluated_indexes(tiny()), ticking(), MOMENT)
    assert run.warned["lexical"] == {"q1": False}


def test_a_fallback_on_a_question_not_held_stops_the_evaluation(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Exit 1, naming the mode: words under meaning's name would mislead there too."""
    (data / "golden.yaml").write_text(GOLDEN + NOT_HELD, encoding="utf-8")
    command = ["eval", "--yes", "--chunking", "windows", str(data / "golden.yaml")]
    with serving(Scripted(refused={"zebra crossing"})) as url:
        assert main([*command, *options(data, url)]) == ExitStatus.FAILED
    err = capsys.readouterr().err
    assert ("error", "eval.not_evaluated") in said(err)
    assert "tiny, semantic: Ranked by words alone" in err
    assert not (data / "eval" / "results").exists()


def test_meaning_answers_the_paraphrase_that_words_miss(data: Path) -> None:
    """Measured as search ranks: the paraphrase found by meaning only; the key first in all."""
    settings = Settings(data_dir=data, model="tiny")
    ticks = count()
    [run] = evaluate(
        settings, golden(data), evaluated_indexes(tiny()), lambda: float(next(ticks)), MOMENT
    )
    assert run.per["lexical"]["q1"].reciprocal_rank == 0.0
    assert run.per["semantic"]["q1"].reciprocal_rank == 1.0
    assert run.per["hybrid"]["q1"].section == 1.0
    assert all(run.per[mode]["q3"].success == 1.0 for mode in ("lexical", "semantic", "hybrid"))
    assert set(run.groups["semantic"]) == {"all", "paraphrase", "en", "keyword"}
    assert run.embedded > 0
    assert "| semantic | paraphrase | 1.000 | 1.000 |" in table([run])


def test_the_command_keeps_numbers_and_ids_but_no_question(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """``eval`` prints its tables, and its results file holds no question's text."""
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    with serving(Scripted()) as url:
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url)]) == 0
        out = capsys.readouterr().out
        assert "## tiny" in out
        [results] = (data / "eval" / "results").glob("*.json")
        kept = results.read_text(encoding="utf-8")
        assert "vacation" not in kept
        assert "release" not in kept
        assert "runs" not in json.loads(kept)
        assert json.loads(kept)["indexes"][0]["ranks"]["semantic"]["q1"] == [1]
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url)]) == 0
    second = max((data / "eval" / "results").glob("*.json"))
    assert json.loads(second.read_text(encoding="utf-8"))["indexes"][0]["embedded"] == 0


def test_the_command_in_short_shows_each_mode_on_all_questions_then_the_results_file(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Under each run's model and chunking, search's and ask's rows of the group all alone.

    Lexical search, which ignores the chunking, comes with the first run alone; then the
    default rules' verdicts, and the results file.
    """
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    two = ["--chunking", "sections", "--chunking", "windows"]
    with serving(Scripted()) as url:
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url), *two]) == 0
    [results] = (data / "eval" / "results").glob("*.json")
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[:2] == ["## tiny, sections", ""]
    assert lines[2].startswith("Index built in ")
    assert [line for line in lines if line.startswith("| Mode")] == [HEADER, ASK_HEADER] * 2
    rows = [line.split(" | ")[:2] for line in lines if re.match(r"\| [a-z]+ \| all", line)]
    modes = [["| lexical", "all"], ["| semantic", "all"], ["| hybrid", "all"]]
    assert rows == [*modes, *modes, *modes[1:], *modes[1:]]
    assert "\n## tiny, windows\n" in out
    assert "Chunking for tiny, by the default rule: " in out
    assert "  sections: Evidence@ask " in out
    assert out.endswith(f"Results: {results}\n")


def test_the_command_in_detail_shows_every_group_how_the_index_was_built_and_the_tests(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """The model's whole table, as ``table`` writes it, then the verdicts and the results file.

    No mode is tested against lexical search: the search mode's rule tests each against
    the setting's.
    """
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    with serving(Scripted()) as url:
        options_given = [*options(data, url), "--detail", "detailed"]
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options_given]) == 0
    [results] = (data / "eval" / "results").glob("*.json")
    out = capsys.readouterr().out
    assert "Index built in " in out
    assert "| semantic | paraphrase | 1.000 | 1.000 |" in out
    assert "against lexical" not in out
    assert "Search mode for tiny, sections, by the default rule: " in out
    assert out.endswith(f"\nResults: {results}\n")


def test_the_command_gives_each_model_s_run_and_the_results_file_as_json(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """One document, of ids and numbers: no question's text, as in the results file."""
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    with serving(Scripted()) as url:
        options_given = [*options(data, url), "--format", "json"]
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options_given]) == 0
    [results] = (data / "eval" / "results").glob("*.json")
    out = capsys.readouterr().out
    assert "vacation" not in out
    assert "release" not in out
    document = json.loads(out)
    assert document["results"] == str(results)
    assert "runs" not in document
    assert "choices" not in document
    assert [run["chunking"] for run in document["indexes"]] == list(CHUNKINGS)
    run = document["indexes"][0]
    assert run["model"] == "tiny"
    assert run["ranks"]["semantic"]["q1"] == [1]
    [chunking] = [each for each in document["verdicts"] if each["rule"] == "chunking"]
    assert chunking["kept"] in CHUNKINGS


# The verdicts' lines of a chunking tried against the setting's, and of a mode against
# hybrid, on GOLDEN: one question has evidence, three have ranks, and no p-value of so few
# questions is significant.
TRIED = re.compile(
    r"  sections: Evidence@ask \d\.\d{3} against \d\.\d{3}, adjusted p = 1\.0000, gains no;"
    r" MRR@10 lost: all -?\d\.\d{3}, identifier n/a, keyword -?\d\.\d{3},"
    r" paraphrase -?\d\.\d{3}, holds (yes|no); [\d,]+ tokens embedded, at most [\d,]+,"
    r" within (yes|no)"
)
MODED = re.compile(
    r"  (lexical|semantic): MRR@10 \d\.\d{3} against \d\.\d{3}, adjusted p = \d\.\d{4},"
    r" gains no; MRR@10 lost: identifier n/a, keyword -?\d\.\d{3}, holds (yes|no);"
    r" 95th percentile [\d,]+ ms, at most 500 ms, within (yes|no)"
)


def test_eval_prints_and_records_the_verdicts(data: Path, capsys: CaptureFixture[str]) -> None:
    """The search mode's verdict for each index, then the chunking's for each model.

    Each says the value kept, its challengers' clauses and the values not run. Against
    the settings, hybrid and windows by default, on three questions: each stays, since
    no gain can be shown. The results file keeps the verdicts, in the same order.
    """
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    two = ["--chunking", "sections", "--chunking", "windows"]
    with serving(Scripted()) as url:
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url), *two]) == 0
    [results] = (data / "eval" / "results").glob("*.json")
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert "against lexical" not in out
    for chunking in ("sections", "windows"):
        said = lines.index(f"Search mode for tiny, {chunking}, by the default rule: hybrid stays.")
        assert [bool(MODED.fullmatch(line)) for line in lines[said + 1 : said + 3]] == [True] * 2
    said = lines.index("Chunking for tiny, by the default rule: windows stays.")
    assert TRIED.fullmatch(lines[said + 1])
    assert lines[said + 2 :] == [
        "  section-paths, small-to-big: not run, so cannot qualify",
        f"Results: {results}",
    ]
    kept = json.loads(results.read_text(encoding="utf-8"))
    assert "chunking" not in kept
    assert [(each["rule"], each["fixed"], each["kept"]) for each in kept["verdicts"]] == [
        ("search mode", {"model": "tiny", "chunking": "sections"}, "hybrid"),
        ("search mode", {"model": "tiny", "chunking": "windows"}, "hybrid"),
        ("chunking", {"model": "tiny"}, "windows"),
    ]
    assert kept["verdicts"][2]["untested"] == ["section-paths", "small-to-big"]


@pytest.mark.parametrize(
    ("setting", "control"), [("", "windows"), ('chunking = "sections"\n', "sections")]
)
def test_the_chunking_control_is_the_setting(
    data: Path, capsys: CaptureFixture[str], setting: str, control: str
) -> None:
    """E2: plan 019's rule weighs the chunkings against the setting's, windows by default."""
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    two = ["--chunking", "sections", "--chunking", "windows", "--format", "json"]
    with serving(Scripted()) as url:
        given = options(data, url)
        config = data.parent / "config.toml"
        config.write_text(config.read_text("utf-8") + setting, "utf-8")
        assert main(["eval", "--yes", str(data / "golden.yaml"), *given, *two]) == 0
    document = json.loads(capsys.readouterr().out)
    [verdict] = [each for each in document["verdicts"] if each["rule"] == "chunking"]
    assert verdict["control"] == control
    assert set(verdict["means"]) == {"sections", "windows"}


# The embedding model's verdict on GOLDEN, a second model weighed in each mode by meaning
# against the setting's, tiny, in hybrid mode: its losses, and its search time against
# tiny's, each in its arm's mode.
WEIGHED = re.compile(
    r"  small, (semantic|hybrid): MRR@10 \d\.\d{3} against \d\.\d{3}; MRR@10 lost: all"
    r" -?\d\.\d{3}, identifier n/a, keyword -?\d\.\d{3}, paraphrase -?\d\.\d{3}, holds"
    r" (yes|no); 95th percentile [\d,]+ ms against [\d,]+ ms, cheaper (yes|no)"
)


def test_eval_prints_and_records_the_embedding_model_verdict(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """D3, D4: two models over a chunking: the verdicts end with the embedding model's.

    It asks no gain, so it gives no p-value; the results file and the JSON keep it, each
    arm named by its model and mode.
    """
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    answers = Scripted({"tiny:latest": DIGEST, "small:latest": DIGEST})
    two = ["--model", "tiny", "--model", "small", "--chunking", "windows"]
    with serving(answers) as url:
        given = [str(data / "golden.yaml"), *options(data, url), *two]
        assert main(["eval", "--yes", *given]) == 0
        lines = capsys.readouterr().out.splitlines()
        assert main(["eval", "--yes", *given, "--format", "json"]) == 0
    document = json.loads(capsys.readouterr().out)
    said = next(at for at, line in enumerate(lines) if line.startswith("Embedding model for"))
    assert re.fullmatch(
        r"Embedding model for windows, by the default rule: (tiny, hybrid stays|small,"
        r" (semantic|hybrid), in place of tiny, hybrid)\.",
        lines[said],
    )
    weighed_in = [WEIGHED.fullmatch(line) for line in lines[said + 1 : said + 3]]
    assert [each and each[1] for each in weighed_in] == ["semantic", "hybrid"]
    assert lines[said + 3].startswith("Results: ")
    kept = json.loads(Path(lines[said + 3].removeprefix("Results: ")).read_text("utf-8"))
    rules_run = ["search mode", "search mode", "chunking", "chunking", "embedding model"]
    for verdicts_kept in (kept["verdicts"], document["verdicts"]):
        assert [each["rule"] for each in verdicts_kept] == rules_run
        weighed = verdicts_kept[-1]
        assert weighed["fixed"] == {"chunking": "windows"}
        assert weighed["control"] == "tiny, hybrid"
        assert set(weighed["means"]) == {"tiny, hybrid", "small, semantic", "small, hybrid"}
        assert "modes" not in weighed
        assert (weighed["adjusted"], weighed["untested"]) == ({}, [])


def test_a_refused_golden_file_exits_2(data: Path, capsys: CaptureFixture[str]) -> None:
    """The command names the fault, by the error eval.refused, and evaluates nothing.

    The run's log file holds the error and its reason.
    """
    (data / "golden.yaml").write_text("- {id: q1}", encoding="utf-8")
    assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data)]) == REFUSED
    err = capsys.readouterr().err
    assert ("error", "eval.refused") in said(err)
    assert "golden[0].expected: missing" in err
    (refused,) = logged_as(data.parent / "home", "eval.refused")
    assert refused["level"] == "error"
    assert "golden[0].expected: missing" in str(refused["reason"])
    assert not (data / "eval").exists()


def test_an_endpoint_that_does_not_answer_evaluates_nothing(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Ollama not started: exit 1, the error eval.not_evaluated saying what to run.

    The run's log file holds it too, and no results are written.
    """
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    with nothing_listening() as url:
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url)]) == 1
    err = capsys.readouterr().err
    assert ("error", "eval.not_evaluated") in said(err)
    assert "ollama serve" in err
    (failed,) = logged_as(data.parent / "home", "eval.not_evaluated")
    assert failed["level"] == "error"
    assert "ollama serve" in str(failed["reason"])
    assert not (data / "eval").exists()


def test_a_source_file_of_the_mirror_that_does_not_read_evaluates_nothing(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """As index stops on it: exit 1, the error eval.not_evaluated naming it and prepare.

    The run's log file holds it too, and no results are written.
    """
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    (data / "docs" / "confluence" / "_source.json").write_text("{not json", encoding="utf-8")
    with serving(Scripted()) as url:
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url)]) == 1
    named = "confluence/_source.json: not JSON; `kb-mcp prepare` writes it again"
    err = capsys.readouterr().err
    assert ("error", "eval.not_evaluated") in said(err)
    assert named in err
    (failed,) = logged_as(data.parent / "home", "eval.not_evaluated")
    assert named in str(failed["reason"])
    assert not (data / "eval" / "results").exists()


def test_a_golden_file_is_read_from_a_pipe(data: Path, capsys: CaptureFixture[str]) -> None:
    """As a process substitution gives one, such as ``<(sops -d golden.sops.yaml)``.

    It is no regular file, yet the reader reads it, and names the fault it holds.
    """
    read, write = os.pipe()
    os.write(write, b"- {id: q1}")
    os.close(write)
    try:
        assert main(["eval", "--yes", f"/dev/fd/{read}", *options(data)]) == REFUSED
    finally:
        os.close(read)
    assert "golden[0].expected: missing" in capsys.readouterr().err


def test_an_endpoint_elsewhere_without_the_flag_exits_2(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """``eval`` always embeds: an endpoint off this machine needs the run's word."""
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    remote = options(data, "https://embeddings.example/v1")
    assert main(["eval", "--yes", str(data / "golden.yaml"), *remote]) == REFUSED
    err = capsys.readouterr().err
    assert said(err) == [("error", "run.refused")]
    assert "embedding_url: not an address of this machine" in err
    assert not (data / "eval").exists()


def test_the_record_names_its_test_and_golden_file() -> None:
    """The seed and samples of the test, and the golden file by hash, are kept."""
    kept = record([], "golden text", datetime(2026, 10, 21, tzinfo=UTC), [], [])
    assert kept["test"] == {
        "kind": "paired randomisation, two-sided",
        "samples": 10_000,
        "seed": 11,
    }
    assert re.fullmatch(r"[0-9a-f]{64}", str(kept["golden_sha256"]))


def evaluated_indexes(*embedders: Embedder) -> list[EvaluatedIndex]:
    """Evaluate each model with the chunking of sections alone."""
    return [EvaluatedIndex(embedder, "sections") for embedder in embedders]


def ticking() -> Callable[[], float]:
    """Return a clock that moves one second at each reading."""
    ticks = count()
    return lambda: float(next(ticks))


def test_a_model_reports_its_index_s_tasks_then_every_question_in_every_mode(
    data: Path,
) -> None:
    """Its files, its texts to embed, then the questions asked by words, meaning and both."""
    questions = golden(data)
    with capture_logs() as events:
        evaluate(
            Settings(data_dir=data, model="tiny"),
            questions,
            evaluated_indexes(tiny()),
            ticking(),
            MOMENT,
        )
    reported = [(each["task"], each["done"], each["total"]) for each in events if "task" in each]
    assert [task for task, _, _ in reported] == ["files", "texts to embed", "questions"]
    assert all(done == total for _, done, total in reported)
    assert reported[-1][1] == 3 * len(questions)  # lexical, semantic and hybrid


def test_a_ref_missing_from_the_index_evaluated_is_refused(data: Path) -> None:
    """Read against an index that holds a page, measured against one that lost it: refused."""
    questions = golden(data)
    (data / "docs" / "confluence" / "ENG" / "4003-words.md").unlink()
    settings = Settings(data_dir=data, model="tiny")
    with pytest.raises(
        EvaluationError,
        match=r"tiny: q2: confluence/ENG/4003-words\.md is not in its index; run embed again$",
    ):
        evaluate(settings, questions, evaluated_indexes(tiny()), ticking(), MOMENT)


def test_a_mode_by_meaning_that_falls_back_is_refused(data: Path, monkeypatch: MonkeyPatch) -> None:
    """Measuring words twice under another name would mislead: the run stops, naming why."""

    def broken(name: str) -> Embedder:
        message = f"{name}: no answer from the embedding endpoint (ConnectError)"
        raise ModelError(message)

    monkeypatch.setattr(rankings, "Meaning", lambda _connect: Meaning(broken))
    settings = Settings(data_dir=data, model="tiny")
    with pytest.raises(EvaluationError, match="tiny, semantic: Ranked by words alone"):
        evaluate(settings, golden(data), evaluated_indexes(tiny()), ticking(), MOMENT)


def test_a_partial_ref_missing_from_the_index_evaluated_is_refused(data: Path) -> None:
    """A document that only helps counts in nDCG: missing, it would lower it unseen."""
    write(data / "docs", page("4004", "Helper"), "revert\n")
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    questions = golden(data, "- {id: q1, question: x, expected: ['4003'], partial: ['4004']}")
    (data / "docs" / "confluence" / "ENG" / "4004-helper.md").unlink()
    settings = Settings(data_dir=data, model="tiny")
    with pytest.raises(EvaluationError, match=r"q1: confluence/ENG/4004-helper\.md is not"):
        evaluate(settings, questions, evaluated_indexes(tiny()), ticking(), MOMENT)


def test_the_first_search_by_meaning_is_not_timed_as_a_query(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """A thousand seconds of connecting land on the untimed first query, not the measures."""
    now = [0.0]

    def clock() -> float:
        now[0] += 1.0
        return now[0]

    def slow(name: str) -> Embedder:
        now[0] += 1000.0
        return tiny(model=name)

    monkeypatch.setattr(rankings, "Meaning", lambda _connect: Meaning(slow))
    settings = Settings(data_dir=data, model="tiny")
    [run] = evaluate(settings, golden(data), evaluated_indexes(tiny()), clock, MOMENT)
    assert all(tail < LOADING for _, tail in run.times.values())


def test_evaluation_leaves_the_served_index_and_builds_its_own(data: Path) -> None:
    """The server's index stays; the model's is in <data>/eval/indexes/<chunking>/.

    Its name's ``:`` and ``/`` are written ``_``, so that it stays one file there.
    """
    before = (data / "index.sqlite").read_bytes()
    settings = Settings(data_dir=data, model="tiny")
    answers = Scripted({"tiny:latest": DIGEST, "hf.co/someone/tiny:latest": DIGEST})
    embedders = evaluated_indexes(tiny(answers, "tiny:latest"), tiny(answers, "hf.co/someone/tiny"))
    evaluate(settings, golden(data), embedders, ticking(), MOMENT)
    assert (data / "index.sqlite").read_bytes() == before
    indexes = data / "eval" / "indexes" / "sections"
    assert sorted(path.name for path in indexes.iterdir()) == [
        "hf.co_someone_tiny.sqlite",
        "tiny_latest.sqlite",
    ]
    with reading(indexes / "tiny_latest.sqlite") as reader:
        assert reader.embedded() is not None


def test_documents_are_measured_to_the_tenth_and_tested_on_mrr(
    data: Path, monkeypatch: MonkeyPatch
) -> None:
    """Tenth by words still counts within ten; the search mode's tests compare reciprocal ranks.

    Each other mode is tested against the setting's, hybrid, question by question, on
    MRR@10's ranks.
    """
    for number in range(9):
        write(data / "docs", page(str(4100 + number), f"Zebra {number} zebra"), "zebra\n")
    write(data / "docs", page("4200", "Stripes"), "Some text, and zebra once.\n")
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    questions = golden(data, GOLDEN + "- {id: q4, question: zebra, expected: ['4200']}\n")
    tested: list[tuple[list[float], list[float]]] = []

    def recorded(before: list[float], after: list[float]) -> float:
        tested.append((list(before), list(after)))
        return 0.5

    monkeypatch.setattr(rules, "paired_test", recorded)
    settings = Settings(data_dir=data, model="tiny")
    [run] = evaluate(settings, questions, evaluated_indexes(tiny()), ticking(), MOMENT)
    assert run.per["lexical"]["q4"].recall == 1.0
    assert run.per["lexical"]["q4"].reciprocal_rank == pytest.approx(1 / 10)
    ranks = {
        mode: [run.per[mode][each.id].reciprocal_rank for each in questions] for mode in run.per
    }
    verdicts([run], questions, settings)
    assert tested == [
        (ranks["hybrid"], ranks["lexical"]),
        (ranks["hybrid"], ranks["semantic"]),
    ]
    assert ranks["semantic"] != ranks["lexical"]


# GOLDEN, its second question with evidence too: words find q2's, but not q1's.
BOTH = GOLDEN.replace(
    "  groups: [keyword]\n", '  groups: [keyword]\n  evidence: {"4003": "revert"}\n'
)
# What a results file keeps of each question, by mode: search's measures, then ask's.
PER = {"recall", "reciprocal_rank", "ndcg", "success", "section", "tokens"}
ASKED_PER = {"found", "evidence", "tokens", "per_kilotoken"}


def test_section_at_10_reads_the_questions_every_arm_found(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """D4, E7: lexical misses q1, so Section@10 reads q2 alone, in every mode, and says so.

    Each question's own Section@10 stays as it was measured.
    """
    (data / "golden.yaml").write_text(BOTH, encoding="utf-8")
    with serving(Scripted()) as url:
        command = ["eval", "--yes", str(data / "golden.yaml"), "--chunking", "windows"]
        assert main([*command, *options(data, url)]) == 0
    assert "Section@10 reads the questions whose expected document every arm found: 1." in (
        capsys.readouterr().out.splitlines()
    )
    [results] = (data / "eval" / "results").glob("*.json")
    [kept] = json.loads(results.read_text("utf-8"))["indexes"]
    assert kept["aligned"] == 1
    assert kept["per"]["lexical"]["q1"]["section"] is None
    assert kept["per"]["semantic"]["q1"]["section"] == 1.0
    for mode in ("lexical", "semantic", "hybrid"):
        assert kept["groups"][mode]["all"]["section"] == kept["per"][mode]["q2"]["section"]
        assert kept["groups"][mode]["keyword"]["section"] == kept["per"][mode]["q2"]["section"]
        assert kept["groups"][mode]["paraphrase"]["section"] is None


@dataclass
class Turned(Scripted):
    """The scripted endpoint, and a model ``blind`` that turns the page titled Words away.

    Its vector of a text holding the word points against the tiny model's, so that by
    meaning alone it ranks that page last; of any other text, it is the tiny model's.
    """

    @override
    def embed(self, request: httpx.Request) -> httpx.Response:
        """Embed as the tiny model; for blind, turn each text holding the word away."""
        answered = super().embed(request)
        asked = json.loads(request.content)
        if listed(asked["model"]) != listed("blind"):
            return answered
        body = answered.json()
        for each, text in zip(body["data"], asked["input"], strict=True):
            if "words" in text.lower():
                each["embedding"] = [-value for value in each["embedding"]]
        return httpx.Response(answered.status_code, json=body)


# q1 expects two documents with evidence: words find 4003 alone, the blind model by meaning
# 4006 alone. q2 expects 4003, which the blind model by meaning misses.
TWO_FOUND = """
- id: q1
  question: "revert release"
  expected: ["4003", "4006"]
  evidence: {"4003": "revert release", "4006": "undo the rollout"}
- id: q2
  question: "revert the release"
  expected: ["4003"]
  evidence: {"4003": "revert release"}
"""


def test_section_at_10_is_aligned_across_two_indexes(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """085, E7: a question is aligned when every arm, each index and mode, found one.

    One expected document whose evidence it shows, not necessarily the same: q1 is
    aligned, though no document is found by every arm; q2, which every arm of tiny's
    index found, is not, in either index. Section@10 averages q1 alone, in each.
    """
    write(data / "docs", page("4006", "Steps"), "Undo the rollout.\n")
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    (data / "golden.yaml").write_text(TWO_FOUND, encoding="utf-8")
    answers = Turned({"tiny:latest": DIGEST, "blind:latest": "b1" * 32})
    with serving(answers) as url:
        two = ["--model", "tiny", "--model", "blind", "--chunking", "windows"]
        assert main(["eval", "--yes", str(data / "golden.yaml"), *options(data, url), *two]) == 0
    assert "Section@10 reads the questions whose expected document every arm found: 1." in (
        capsys.readouterr().out.splitlines()
    )
    [results] = (data / "eval" / "results").glob("*.json")
    tiny_index, blind = json.loads(results.read_text("utf-8"))["indexes"]
    assert (tiny_index["model"], blind["model"]) == ("tiny", "blind")
    # No document of q1 is found by every arm: words miss 4006, blind by meaning 4003.
    assert blind["ranks"]["lexical"]["q1"][1] is None
    assert blind["ranks"]["semantic"]["q1"][0] is None
    assert blind["ranks"]["semantic"]["q2"] == [None]
    assert all(tiny_index["ranks"][mode]["q2"] == [1] for mode in MODES)
    for kept in (tiny_index, blind):
        assert kept["aligned"] == 1
        for mode in MODES:
            assert kept["groups"][mode]["all"]["section"] == kept["per"][mode]["q1"]["section"]
            assert kept["per"][mode]["q1"]["section"] is not None
    assert all(tiny_index["per"][mode]["q2"]["section"] is not None for mode in MODES)


def test_results_hold_every_measure_per_question(data: Path, capsys: CaptureFixture[str]) -> None:
    """D4, E10: each question's measures, search's and ask's, in each mode, as averaged.

    Their means over the questions are the group all's, but Section@10's, which the
    test above reads.
    """
    (data / "golden.yaml").write_text(BOTH, encoding="utf-8")
    with serving(Scripted()) as url:
        command = ["eval", "--yes", str(data / "golden.yaml"), "--chunking", "windows"]
        assert main([*command, *options(data, url)]) == 0
    capsys.readouterr()
    [results] = (data / "eval" / "results").glob("*.json")
    [kept] = json.loads(results.read_text("utf-8"))["indexes"]
    for mode in ("lexical", "semantic", "hybrid"):
        per, asked = kept["per"][mode], kept["asked_per"][mode]
        assert set(per) == set(asked) == {"q1", "q2", "q3"}
        assert all(set(each) >= PER for each in per.values())
        assert all(set(each) >= ASKED_PER for each in asked.values())
        for measure in PER - {"section"}:
            mean = sum(each[measure] for each in per.values()) / len(per)
            assert kept["groups"][mode]["all"][measure] == pytest.approx(mean)
        for measure in ("found", "tokens"):
            mean = sum(each[measure] for each in asked.values()) / len(asked)
            assert kept["asked"][mode]["all"][measure] == pytest.approx(mean)


# BOTH, and a question that words answer with more documents than a ranking keeps.
ZEBRAS = BOTH + "- {id: q4, question: zebra, expected: ['4100']}\n"
MODES = ("lexical", "semantic", "hybrid")
# The refs of each mode's ranking that the results keep, as plan 085 says.
RANKED = 30
# The documents whose evidence each question of ZEBRAS gives.
EVIDENCED = {"q1": {"confluence:4002"}, "q2": {"confluence:4003"}}


def raw_records(data: Path, capsys: CaptureFixture[str]) -> tuple[dict, dict[str, Library]]:
    """Evaluate ZEBRAS with windows, among 35 zebra pages; give the raw records, by mode.

    And a library over the index evaluated in each mode, as a server in that mode answers.
    """
    for number in range(35):
        write(data / "docs", page(str(4100 + number), f"Zebra {number}"), "zebra\n")
    build_index(data / "docs", data / "index.sqlite", MOMENT)
    (data / "golden.yaml").write_text(ZEBRAS, encoding="utf-8")
    with serving(Scripted()) as url:
        command = ["eval", "--yes", str(data / "golden.yaml"), "--chunking", "windows"]
        assert main([*command, *options(data, url)]) == 0
    capsys.readouterr()
    [results] = (data / "eval" / "results").glob("*.json")
    [kept] = json.loads(results.read_text("utf-8"))["indexes"]
    index = SqliteIndex(data / "eval" / "indexes" / "windows" / "tiny.sqlite")
    served = {
        mode: Library(index, data / "docs", Meaning(connect_scripted()), mode) for mode in MODES
    }
    return kept["raw"], served


def test_results_hold_the_hits_of_the_first_answer_with_read_tokens_and_evidence(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """D4: each hit of search's first answer, 8 by default: its ref and section, in order.

    With the tokens of reading that section as read answers, and whether its snippet and
    its section hold an expected document's evidence: q1's in 4002, q2's in 4003.
    """
    raw, served = raw_records(data, capsys)
    for mode, library in served.items():
        for question in golden(data, ZEBRAS):
            answer = library.search(question.text)
            hits = raw[mode][question.id]["hits"]
            shown = [(hit.ref, hit.section) for hit in hits_of(answer)]
            assert [(hit["ref"], hit["section"]) for hit in hits] == shown
            for hit in hits:
                read = library.read(hit["ref"], hit["section"])
                assert hit["read_tokens"] == len(read) // CHARACTERS_PER_TOKEN
            evidenced = {"q1": {"confluence:4002"}, "q2": {"confluence:4003"}}.get(
                question.id, set()
            )
            for flag in ("snippet_evidence", "section_evidence"):
                held = {hit["ref"] for hit in hits if hit[flag]}
                assert held == evidenced & {hit["ref"] for hit in hits}
    assert len(raw["semantic"]["q4"]["hits"]) == SEARCH_LIMIT
    assert {hit["ref"] for hit in raw["semantic"]["q1"]["hits"]} >= {"confluence:4002"}


def test_results_hold_the_passages_and_each_modes_first_30(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """D4: each passage of ask's first answer, by ref, with its characters and evidence.

    And the first 30 refs of each mode's ranking, which begins with the first answer's hits.
    """
    raw, served = raw_records(data, capsys)
    for mode, library in served.items():
        for question in golden(data, ZEBRAS):
            answer = library.ask(question.text)
            passages = raw[mode][question.id]["passages"]
            assert [each["ref"] for each in passages] == [hit.ref for hit in hits_of(answer)]
            assert all(each["characters"] > 0 for each in passages)
            held = {each["ref"] for each in passages if each["evidence"]}
            evidenced = {"q1": {"confluence:4002"}, "q2": {"confluence:4003"}}.get(
                question.id, set()
            )
            assert held == evidenced & {each["ref"] for each in passages}
            ranking = raw[mode][question.id]["ranking"]
            hits = [hit["ref"] for hit in raw[mode][question.id]["hits"]]
            assert ranking[: len(hits)] == hits
            assert len(set(ranking)) == len(ranking) <= RANKED
        assert len(raw[mode]["q4"]["ranking"]) == RANKED
    assert {each["ref"] for each in raw["semantic"]["q1"]["passages"]} >= {"confluence:4002"}


# Each evidence placed by hand, by question and ref, in its document's one section and its
# length: q1's "leave for a meal" in 4002's "# Holiday canteen\n\nLeave for a **meal**.\n",
# from "Leave" to the marks after "meal"; q2's "revert" in 4003's "revert release\n".
PLACED = {("q1", "confluence:4002", (19, 39), 41), ("q2", "confluence:4003", (0, 6), 15)}


def test_raw_results_place_each_evidence_phrase(data: Path, capsys: CaptureFixture[str]) -> None:
    """099, D3: where each hit's section, and each passage, holds its own document's evidence.

    Null exactly where it does not hold it, else a span within the text of the length given.
    Here each section and passage is its document's body whole: a zebra page's, the line "zebra".
    """
    raw, _ = raw_records(data, capsys)
    hits, passages = set(), set()
    for mode in MODES:
        for question, kept in raw[mode].items():
            for hit in kept["hits"]:
                at, length = hit["section_evidence_at"], hit["section_characters"]
                assert (at is not None) == hit["section_evidence"]
                assert at is None or 0 <= at[0] < at[1] <= length
                assert length == len("zebra\n") or not hit["ref"].startswith("confluence:41")
                hits |= {(question, hit["ref"], tuple(at), length)} if at else set()
            for passage in kept["passages"]:
                at, length = passage["evidence_at"], passage["characters"]
                assert (at is not None) == passage["evidence"]
                assert at is None or 0 <= at[0] < at[1] <= length
                passages |= {(question, passage["ref"], tuple(at), length)} if at else set()
    assert hits == passages == PLACED


def indexed(data: Path, command: list[str], results: str) -> dict:
    """Run a command of READERS on GOLDEN; give what its results file keeps of its index."""
    assert read_by(data, command, GOLDEN) == 0
    kept = json.loads(max(data.glob(results)).read_text("utf-8"))
    return kept["indexes"][0] if "indexes" in kept else kept


@pytest.mark.parametrize(
    ("change", "same"),
    [
        (None, True),
        (("4003", "Words", "revert the release\n"), False),
        (("4004", "New", None), False),
    ],
    ids=["unchanged", "a body edited", "a document added"],
)
def test_the_digest_changes_with_one_document(
    data: Path, change: tuple[str, str, str | None] | None, *, same: bool
) -> None:
    """D5: the results keep a digest of the documents indexed, each path with its digest.

    Two runs on the same mirror keep the same digest; with one document edited or added,
    another.
    """
    command, results = READERS[0]
    before = indexed(data, command, results)["documents_sha256"]
    if change:
        page_id, title, body = change
        write(data / "docs", page(page_id, title), body)
    after = indexed(data, command, results)["documents_sha256"]
    assert re.fullmatch(r"[0-9a-f]{64}", before)
    assert (after == before) is same


@pytest.mark.parametrize(("command", "results"), READERS[:2])
def test_counts_by_source_and_type(data: Path, command: list[str], results: str) -> None:
    """D5: the results of eval, by index and by depth, count the documents, by source and type.

    The mirror's fillers and two pages, a post, and two issues.
    """
    write(data / "docs", page("4005", "News", type="blogpost"), "# News\n\nA post.\n")
    write(data / "docs", issue("PROJ-8", "Kafka downgrade"))
    expected = {"confluence": {"page": FILLERS + 2, "blogpost": 1}, "jira": {"issue": 2}}
    assert indexed(data, command, results)["documents"] == expected


def test_ask_is_measured_beside_search_in_each_mode(data: Path) -> None:
    """The paraphrase: quoted with its evidence by meaning, missed by words; costs counted."""
    settings = Settings(data_dir=data, model="tiny")
    [run] = evaluate(settings, golden(data), evaluated_indexes(tiny()), ticking(), MOMENT)
    semantic, lexical = run.asked["semantic"]["q1"], run.asked["lexical"]["q1"]
    assert (semantic.found, semantic.evidence, lexical.found, lexical.evidence) == (1, 1, 0, 0)
    assert run.asked["lexical"]["q3"].found == 1.0
    assert set(run.ask_times) == {"lexical", "semantic", "hybrid"}
    assert run.costs.chunks > 0
    assert run.costs.estimated == run.costs.characters // 4
    assert (
        run.costs.bytes == (data / "eval" / "indexes" / "sections" / "tiny.sqlite").stat().st_size
    )


def test_answer_tokens_are_those_of_the_servers_answers(data: Path) -> None:
    """D4: search's and ask's first answers, as a server in each mode writes them.

    Their tokens are their characters at CHARACTERS_PER_TOKEN, the evaluation's estimate;
    a group's are their mean.
    """
    questions = golden(data)
    settings = Settings(data_dir=data, model="tiny")
    [run] = evaluate(settings, questions, evaluated_indexes(tiny()), ticking(), MOMENT)
    index = SqliteIndex(data / "eval" / "indexes" / "sections" / "tiny.sqlite")
    for mode in ("lexical", "semantic", "hybrid"):
        served = Library(index, data / "docs", Meaning(connect_scripted()), mode)
        searched = [len(served.search(each.text)) // CHARACTERS_PER_TOKEN for each in questions]
        asked = [len(served.ask(each.text)) // CHARACTERS_PER_TOKEN for each in questions]
        assert [run.per[mode][each.id].tokens for each in questions] == searched
        assert [run.asked[mode][each.id].tokens for each in questions] == asked
        assert run.groups[mode]["all"].tokens == pytest.approx(sum(searched) / len(searched))
        assert run.asked_groups[mode]["all"].tokens == pytest.approx(sum(asked) / len(asked))


def test_the_characters_embedded_are_the_same_with_the_store_warm_or_cold(data: Path) -> None:
    """Read from what the index embeds, not from what this run had to embed."""
    settings = Settings(data_dir=data, model="tiny")
    built = [evaluate(settings, golden(data), evaluated_indexes(tiny()), ticking(), MOMENT)[0]]
    built += [evaluate(settings, golden(data), evaluated_indexes(tiny()), ticking(), MOMENT)[0]]
    (data / "vectors.sqlite").unlink()
    built += [evaluate(settings, golden(data), evaluated_indexes(tiny()), ticking(), MOMENT)[0]]
    assert [run.embedded > 0 for run in built] == [True, False, True]
    assert len({run.costs.characters for run in built}) == 1


def test_a_chunking_not_named_exits_2_offering_the_kernel_s(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """``--chunking window``: the parser refuses it, naming every chunking."""
    (data / "golden.yaml").write_text(GOLDEN, encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        main(["eval", "--yes", str(data / "golden.yaml"), "--chunking", "window"])
    assert stopped.value.code == REFUSED
    refusal = capsys.readouterr().err.splitlines()[-1]
    assert set(CHUNKINGS) <= set(re.findall(r"[\w-]+", refusal))


def test_each_target_s_scores_are_measured_by_its_chunking_ask_s_among_them(
    data: Path, telemetry: InMemory
) -> None:
    """One model, two chunkings: each mode's measures as the results have them.

    One question of three has evidence, so that Evidence@ask is measured too.
    """
    settings = Settings(data_dir=data, model="tiny")
    indexes = [EvaluatedIndex(tiny(), "sections"), EvaluatedIndex(tiny(), "windows")]
    runs = evaluate(settings, golden(data), indexes, ticking(), MOMENT)
    points = {
        tuple(
            str(point.attributes[key])
            for key in ("kb_mcp.chunking", "kb_mcp.mode", "kb_mcp.measure")
        ): point.value
        for point in telemetry.measured()["kb_mcp.eval.score"].data.data_points
        if point.attributes
    }
    expected = {
        (run.chunking, mode, measure): value
        for run in runs
        for mode in ("lexical", "semantic", "hybrid")
        for measure, value in {
            "recall@10": run.groups[mode]["all"].recall,
            "mrr@10": run.groups[mode]["all"].reciprocal_rank,
            "ndcg@10": run.groups[mode]["all"].ndcg,
            "success@1": run.groups[mode]["all"].success,
            "found@ask": run.asked_groups[mode]["all"].found,
            "evidence@ask": run.asked_groups[mode]["all"].evidence,
        }.items()
    }
    assert points == pytest.approx(expected)


def test_each_target_s_span_events_and_question_times_name_its_chunking(
    data: Path, telemetry: InMemory
) -> None:
    """Its span and its events, and its questions' times, each question once a mode."""
    indexes = [EvaluatedIndex(tiny(), "sections"), EvaluatedIndex(tiny(), "windows")]
    questions = golden(data)
    with capture_logs() as events:
        evaluate(Settings(data_dir=data, model="tiny"), questions, indexes, ticking(), MOMENT)
    every = {
        (chunking, mode): len(questions)
        for chunking in ("sections", "windows")
        for mode in ("lexical", "semantic", "hybrid")
    }
    spans = [span for span in telemetry.spans.get_finished_spans() if span.name == "eval.model"]
    assert [(span.attributes or {})["kb_mcp.chunking"] for span in spans] == ["sections", "windows"]
    timed = {
        (
            str(point.attributes["kb_mcp.chunking"]),
            str(point.attributes["kb_mcp.mode"]),
        ): point.count
        for point in telemetry.measured()["kb_mcp.eval.question.duration"].data.data_points
        if point.attributes
    }
    assert timed == every
    asked = Counter(
        (each["chunking"], each["mode"]) for each in events if each["event"] == "eval.question"
    )
    assert asked == every
    evaluated = [each["chunking"] for each in events if each["event"] == "eval.evaluated"]
    assert evaluated == ["sections", "windows"]


def test_without_evidence_found_at_ask_is_measured_and_evidence_at_ask_is_not(
    data: Path, telemetry: InMemory
) -> None:
    """A golden file whose questions have no evidence: no point of Evidence@ask."""
    without = GOLDEN.replace('  evidence: {"4002": "leave for a meal"}\n', "")
    indexes = [EvaluatedIndex(tiny(), "sections")]
    evaluate(
        Settings(data_dir=data, model="tiny"), golden(data, without), indexes, ticking(), MOMENT
    )
    measures = {
        (point.attributes or {})["kb_mcp.measure"]
        for point in telemetry.measured()["kb_mcp.eval.score"].data.data_points
    }
    assert measures == {"recall@10", "mrr@10", "ndcg@10", "success@1", "found@ask"}
