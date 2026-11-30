"""Reranking measured: plan 022's bar on hand-built numbers, and eval --depth end to end."""

from __future__ import annotations

import contextlib
import functools
import json
import re
from statistics import fmean
from string import Template
from typing import TYPE_CHECKING

import pytest

from kb_mcp.cli.main import main
from kb_mcp.config.settings import Settings
from kb_mcp.evaluation import measures as rules
from kb_mcp.evaluation import rankings as measuring
from kb_mcp.evaluation.golden import Question, read_golden
from kb_mcp.evaluation.measures import RULES, Measures, Verdict, verdict
from kb_mcp.evaluation.rankings import Counted, EvaluatedIndex, evaluate
from kb_mcp.kernel.names import ExitStatus
from kb_mcp.mcp.app.tools import Library
from kb_mcp.observability.progress import drawn
from kb_mcp.search.adapters import vector_cache
from kb_mcp.search.adapters.reranking import Reranked, RerankError
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.indexing import build_index
from kb_mcp.search.app.meaning import Meaning
from tests.endpoint import (
    Reranks,
    Scripted,
    connect_scripted,
    nothing_listening,
    serving,
    tiny,
)
from tests.mirrors import MOMENT, fillers, page, write
from tests.reference import Emitted, undocumented
from tests.test_evaluate import (
    GOLDEN,
    GOLDEN_MISSING,
    GOLDEN_REFUSALS,
    MEASURED_NOTHING,
    READERS,
    REFUSED_OPTIONS,
    Refusal,
    data,
    golden,
    read_by,
    refused_by,
    ticking,
)
from tests.test_observed import said
from tests.test_progress import Recorded
from tests.test_reranked import AGREEING, DISAGREEING, GATED

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch

    from kb_mcp.evaluation.measures import Quoted
    from tests.conftest import InMemory

__all__ = ["data"]  # the fixture of test_evaluate, used here

QUESTIONS = 30
SAMPLE = 2  # of the golden file's three questions
GROUPS = {"identifier": 0.600, "keyword": 0.800}
# Plan 022's family, and the level of an adjusted p-value.
FAMILY = ["10", "20", "30", "50"]
ALPHA_LEVEL = 0.05
# An arm as the default rule reads it: MRR@10 question by question, by group, and its time.
type Arm = tuple[tuple[float, ...], dict[str, float], int]
# Each arm that a command measured: search's and ask's measures by question, its times.
type ByArm = list[tuple[Mapping[str, Measures], Mapping[str, Quoted], tuple[float, float]]]


def arm(score: float, tail_ms: int = 900, **groups: float) -> Arm:
    """Make an arm whose every question scores ``score``, its groups as given or as GROUPS."""
    return (score,) * QUESTIONS, GROUPS | groups, tail_ms


PLAIN = arm(0.0)


def decided(plain: Arm, **arms: Arm) -> Verdict:
    """Apply the bar to the order not reranked and to depths given as ``d10=...``."""
    depths = {"none": plain, **{name[1:]: each for name, each in arms.items()}}
    return verdict(RULES["reranking depth"], "none", depths, {})


def test_every_depth_gaining_on_every_question_qualifies_and_the_smallest_is_kept() -> None:
    """A gain on all 30 questions is significant, times four; equal means: the smallest."""
    gaining = arm(1.0)
    found = decided(PLAIN, d10=gaining, d20=gaining, d30=gaining, d50=gaining)
    assert found.failed == dict.fromkeys(FAMILY, ())
    assert found.kept == "10"


@pytest.mark.parametrize("group", sorted(GROUPS))
@pytest.mark.parametrize(
    ("before", "after", "loss", "holding"),
    [(0.6004, 0.5496, 0.050, True), (0.6006, 0.5504, 0.051, False)],
)
def test_a_group_may_lose_0_05_as_reported_and_no_more(
    group: str, before: float, after: float, loss: float, *, holding: bool
) -> None:
    """The loss between the means as the table shows them: 0.600 to 0.550, 0.601 to 0.550."""
    lost = arm(1.0, **{group: after})
    found = decided(arm(0.0, **{group: before}), d10=lost, d20=lost, d30=lost, d50=lost)
    assert [found.losses[depth][group] for depth in FAMILY] == [loss] * 4
    assert [("guards" in found.failed[depth]) for depth in FAMILY] == [not holding] * 4
    assert found.kept == ("10" if holding else "none")


def test_a_depth_shown_lower_does_not_gain() -> None:
    """Significantly different, but worse at every depth: no gain, so no depth."""
    found = decided(arm(1.0), d10=PLAIN, d20=PLAIN, d30=PLAIN, d50=PLAIN)
    assert all(round(each, 4) < ALPHA_LEVEL for each in found.adjusted.values())
    assert [found.failed[depth] for depth in FAMILY] == [("gain",)] * 4
    assert found.kept == "none"


@pytest.mark.parametrize(("tail_ms", "kept"), [(5000, "10"), (5001, "none")])
def test_a_search_may_take_5_seconds_at_the_95th_percentile(tail_ms: int, kept: str) -> None:
    """The user's bound, in whole milliseconds; slower at every depth, no depth is kept."""
    timed = arm(1.0, tail_ms)
    found = decided(PLAIN, d10=timed, d20=timed, d30=timed, d50=timed)
    assert [("bound" in found.failed[depth]) for depth in FAMILY] == [kept == "none"] * 4
    assert found.kept == kept


def scripted_tests(monkeypatch: MonkeyPatch, pvalues: dict[tuple[float, float], float]) -> None:
    """Have the bar's paired test give these p-values, by the two arms' first scores."""

    def test(before: Sequence[float], after: Sequence[float]) -> float:
        return pvalues.get((before[0], after[0]), 1.0)

    monkeypatch.setattr(rules, "paired_test", test)


@pytest.mark.parametrize(("pvalue", "gains"), [(0.0125, False), (0.0124, True)])
def test_an_adjusted_p_of_0_05_is_no_gain(
    monkeypatch: MonkeyPatch, pvalue: float, *, gains: bool
) -> None:
    """Bonferroni multiplies each of the four by 4: 0.05 is no gain, 0.0496 is one."""
    scripted_tests(monkeypatch, {(0.0, 0.4): pvalue})
    found = decided(PLAIN, d10=arm(0.4), d20=arm(0.0), d30=arm(0.0), d50=arm(0.0))
    assert round(found.adjusted["10"], 4) == round(pvalue * len(FAMILY), 4)
    assert ("gain" not in found.failed["10"]) is gains
    assert found.kept == ("10" if gains else "none")


def test_a_depth_that_does_not_qualify_is_neither_the_best_nor_kept() -> None:
    """10 ranks highest and gains, but is too slow: 20, the best qualifying, is kept."""
    found = decided(PLAIN, d10=arm(0.7, 5001), d20=arm(0.6), d30=arm(0.55), d50=arm(0.52))
    assert [depth for depth in FAMILY if not found.failed[depth]] == ["20", "30", "50"]
    assert found.kept == "20"


def test_a_gain_too_small_to_show_is_no_gain(monkeypatch: MonkeyPatch) -> None:
    """Means of 0.0004 and 0 both read 0.000: no gain, however small the p-value."""
    scripted_tests(monkeypatch, {(0.0, 0.0004): 0.001})
    small = arm(0.0004)
    found = decided(PLAIN, d10=small, d20=small, d30=small, d50=small)
    assert [found.failed[depth] for depth in FAMILY] == [("gain",)] * 4


@pytest.mark.parametrize(
    ("run", "kept", "untested"),
    [
        (("10", "20", "30"), "10", ("50",)),
        (("20",), "20", ("10", "30", "50")),
        (("30", "50"), "30", ("10", "20")),
        (("10", "20", "30", "40", "50"), "10", ()),
    ],
)
def test_a_subset_of_depths_gets_a_verdict(
    run: tuple[str, ...], kept: str, untested: tuple[str, ...]
) -> None:
    """E1: the depths of the family run are weighed, any of them; one outside it is left out.

    Every depth run gains alike: the smallest of the family run is kept, and the depths
    of the family not run are named.
    """
    found = decided(PLAIN, **{f"d{depth}": arm(1.0) for depth in run})
    assert found.kept == kept
    assert found.untested == untested
    assert set(found.means) == {"none", *run} - {"40"}


def test_with_no_depth_qualifying_reranking_stays_off_each_clause_said() -> None:
    """No gain anywhere: every depth's clauses given, none qualifying; none is kept."""
    found = decided(PLAIN, d10=PLAIN, d20=PLAIN, d30=PLAIN, d50=PLAIN)
    assert list(found.failed) == FAMILY
    assert [found.failed[depth] for depth in FAMILY] == [("gain",)] * 4
    assert found.kept == "none"


def test_counted_asks_a_query_s_texts_once_and_sums_the_tokens() -> None:
    """Ask's request repeats search's: kept; tokens summed, None once an answer counts none."""
    answers = iter(
        [
            Reranked(scores=[1.0], tokens=3),
            Reranked(scores=[1.0, 0.0], tokens=None),
            Reranked(scores=[0.5], tokens=4),
        ]
    )
    asked: list[tuple[str, ...]] = []

    def score(_query: str, texts: Sequence[str]) -> Reranked:
        asked.append(tuple(texts))
        return next(answers)

    counted = Counted(score)
    assert counted("q", ["a"]) == counted("q", ["a"])
    assert (asked, counted.tokens) == ([("a",)], 3)
    counted("q", ["a", "b"])
    counted("r", ["a"])
    assert counted.tokens is None
    assert len(asked) == len(["a", "a b", "r"])


def depth_arm(
    depth: int, score: float, questions: Sequence[Question], failed: int = 0, *, gated: bool = False
) -> measuring.Arm:
    """Make a depth's arm whose every question scores ``score``, within the bound of time."""
    each = Measures(recall=score, reciprocal_rank=score, ndcg=score, success=score)
    return measuring.Arm(
        depth=depth,
        gated=gated,
        reranked=0,
        per={question.id: each for question in questions},
        groups={"all": each},
        asked={},
        ranks={},
        times=(0.1, 0.2),
        tokens=None,
        recall={},
        failed=failed,
    )


@pytest.mark.parametrize(("failed", "kept"), [(0, "10"), (1, "10"), (2, None)])
def test_too_many_failures_give_no_verdict(failed: int, kept: str | None) -> None:
    """D6: a depth whose reranking failed on more than 5% of 20 questions gives no verdict.

    One of 20 is 5%, which a verdict allows: every depth gains alike, and 10, the smallest,
    is kept. Two are more: no verdict, and the reason names the depth and the count.
    """
    questions = [Question(id=f"q{number}", text="", expected=("a.md",)) for number in range(20)]
    found = [
        depth_arm(0, 0.0, questions),
        depth_arm(10, 1.0, questions, failed),
        *(depth_arm(depth, 1.0, questions) for depth in (20, 30, 50)),
    ]
    ruled = measuring.depth_verdict(found, questions)
    assert ruled.kept == kept
    if kept is None:
        assert "more than 5% of the questions" in str(ruled.reason)
        assert "2 of 20 at depth 10" in str(ruled.reason)
        assert ruled.lines()[0].startswith("Reranking depth, by the default rule: no verdict")


def test_a_failing_gated_arm_leaves_the_verdict_as_without_it() -> None:
    """D4: the gated arm, failing on more than 5% of the questions, withholds no verdict."""
    questions = [Question(id=f"q{number}", text="", expected=("a.md",)) for number in range(20)]
    plain, depth_ten = depth_arm(0, 0.0, questions), depth_arm(10, 1.0, questions)
    failing = depth_arm(10, 1.0, questions, 5, gated=True)
    alone = measuring.depth_verdict([plain, depth_ten], questions)
    beside = measuring.depth_verdict([plain, failing, depth_ten], questions)
    assert alone.kept == "10"
    assert (beside.kept, beside.reason) == (alone.kept, alone.reason)


def test_a_failed_reranking_keeps_the_plain_order_and_is_counted(data: Path) -> None:
    """D6, E9: q1's reranking refused at depth 2; it keeps its order not reranked, counted.

    The others are reranked, here in reverse, so that q2's expected document moves; q1's
    texts are asked once, its search, ranking and answer all kept in the order not reranked.
    """
    questions = golden(data)
    asked: list[str] = []

    def score(query: str, texts: Sequence[str]) -> Reranked:
        asked.append(query)
        if query == questions[0].text:
            message = "the reranking server refused the request"
            raise RerankError(message, "refused")
        return Reranked(scores=[float(place) for place in range(len(texts))], tokens=len(texts))

    settings = Settings(data_dir=data, model="tiny", search_mode="hybrid")
    arms = measuring.Arms("hybrid", (2,), score, MOMENT)
    index = EvaluatedIndex(tiny(), "windows")
    _, (plain, reranked) = measuring.measured(index, settings, questions, arms, ticking())
    assert (plain.failed, reranked.failed) == (0, 1)
    assert reranked.per["q1"] == plain.per["q1"]
    assert reranked.ranks["q1"] == plain.ranks["q1"]
    assert reranked.ranks["q2"] != plain.ranks["q2"]
    assert asked.count(questions[0].text) == 1


def evaluated(data: Path, url: str, rerank_url: str, *more: str) -> int:
    """Run eval --depth on the golden file, by meaning and words, at depths 2 and 3."""
    golden = data / "golden.yaml"
    golden.write_text(GOLDEN, encoding="utf-8")
    config = data.parent / "config.toml"
    config.write_text(
        f'model = "tiny"\nembedding_url = "{url}"\nsearch_mode = "hybrid"\n'
        f'[rerank]\nurl = "{rerank_url}"\n',
        encoding="utf-8",
    )
    options = ["--config", str(config), "--data-dir", str(data), "--depth", "2", "--depth", "3"]
    return main(["eval", "--yes", str(golden), *options, *more])


def test_each_depth_asks_once_a_question_and_the_results_keep_no_question(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """One request a question and depth, sized by it; numbers and ids kept, no text."""
    answers = Reranks()
    with serving(Scripted()) as url, serving(answers) as rerank_url:
        assert evaluated(data, url, rerank_url) == 0
    out, err = capsys.readouterr()
    assert "reranking: depths 2, 3, in the hybrid mode" in err
    assert (
        "Reranking depth, by the default rule: no verdict, since no challenger of its family"
        " was run.\n  10, 20, 30, 50: not run, so cannot qualify\n"
    ) in out
    sizes = [len(request["documents"]) for request in answers.asked]
    assert sizes == [2, 2, 2, 3, 3, 3]
    [results] = (data / "eval" / "results").glob("*-rerank.json")
    kept = results.read_text(encoding="utf-8")
    assert "vacation" not in kept
    assert "release" not in kept
    record = json.loads(kept)
    assert [each["depth"] for each in record["arms"]] == [0, 2, 3]
    assert record["served"] == ["qwen3-reranker-0.6b"]
    assert "decision" not in record
    assert [verdict["kept"] for verdict in record["verdicts"]] == [None]
    assert record["sample"] is None
    assert all(each["tokens"] for each in record["arms"][1:])


def test_each_depth_sends_its_own_requests(data: Path, capsys: CaptureFixture[str]) -> None:
    """D5: by words, every ranking is shorter than 20, so depths 20 and 30 send the same texts.

    A second page on reverting a release gives q2 two documents to rerank. Each depth sends
    the same texts, in the same order, and its tokens are those of its own requests.
    """
    write(data / "docs", page("4004", "Again"), "revert the release\n")
    golden = data / "golden.yaml"
    golden.write_text(GOLDEN, encoding="utf-8")
    config = data.parent / "config.toml"
    answers = Reranks()
    with serving(Scripted()) as url, serving(answers) as rerank_url:
        config.write_text(
            f'model = "tiny"\nembedding_url = "{url}"\nsearch_mode = "lexical"\n'
            f'[rerank]\nurl = "{rerank_url}"\n',
            encoding="utf-8",
        )
        options = ["--config", str(config), "--data-dir", str(data), "--format", "json"]
        depths = ["--depth", "20", "--depth", "30"]
        assert main(["eval", "--yes", str(golden), *options, *depths]) == 0
    arms = json.loads(capsys.readouterr().out)["arms"]
    sent = [(each["query"], each["documents"]) for each in answers.asked]
    half = len(sent) // 2
    assert sent
    assert sent[:half] == sent[half:]
    assert [each["depth"] for each in arms] == [0, 20, 30]
    assert arms[1]["tokens"] == arms[2]["tokens"] > 0


# Two questions on GATED's mirror: q1's searches agree, q2's disagree.
GATED_GOLDEN = f"""
- id: q1
  question: "{AGREEING}"
  expected: ["4300"]
- id: q2
  question: "{DISAGREEING}"
  expected: ["4400"]
"""


@pytest.fixture
def gated(tmp_path: Path, monkeypatch: MonkeyPatch) -> Path:
    """Give a data directory with GATED's mirror and its index, and its golden file."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    docs = tmp_path / "data" / "docs"
    fillers(docs)
    for front, body in GATED:
        write(docs, front, body)
    build_index(docs, tmp_path / "data" / "index.sqlite", MOMENT)
    (tmp_path / "data" / "golden.yaml").write_text(GATED_GOLDEN, encoding="utf-8")
    return tmp_path / "data"


def at_depth_ten(data: Path, urls: tuple[str, str], mode: str, *more: str) -> int:
    """Run eval --depth 10 on GATED_GOLDEN in ``mode``, by the embedding and reranking urls."""
    url, rerank_url = urls
    config = data.parent / "config.toml"
    config.write_text(
        f'model = "tiny"\nembedding_url = "{url}"\nsearch_mode = "{mode}"\n'
        f'[rerank]\nurl = "{rerank_url}"\n',
        encoding="utf-8",
    )
    options = ["--config", str(config), "--data-dir", str(data), "--depth", "10", *more]
    return main(["eval", "--yes", str(data / "golden.yaml"), *options])


def test_a_gated_arm_is_measured_at_depth_ten_in_hybrid(
    gated: Path, capsys: CaptureFixture[str]
) -> None:
    """D4: after the order not reranked, depth 10 gated, then depth 10; by words, no gated arm.

    The gated arm asks the server for q2 alone, whose searches disagree, and ranks q1 as
    not reranked; depth 10, after it, asks once a text. q3 shares q2's text, asked once
    an arm, and each arm counts both questions reranked. The cost said counts its texts.
    """
    golden = gated / "golden.yaml"
    third = f'- id: q3\n  question: "{DISAGREEING}"\n  expected: ["4400"]\n'
    golden.write_text(GATED_GOLDEN + third, encoding="utf-8")
    answers = Reranks()
    with serving(Scripted()) as url, serving(answers) as rerank_url:
        assert at_depth_ten(gated, (url, rerank_url), "hybrid", "--format", "json") == 0
    out, err = capsys.readouterr()
    arms = json.loads(out)["arms"]
    assert [(each["depth"], each["gated"]) for each in arms] == [
        (0, False),
        (10, True),
        (10, False),
    ]
    assert [asked["query"] for asked in answers.asked] == [DISAGREEING, AGREEING, DISAGREEING]
    plain, gated_arm, _ = arms
    assert (gated_arm["ranks"]["q1"], gated_arm["per"]["q1"]) == (
        plain["ranks"]["q1"],
        plain["per"]["q1"],
    )
    assert [each["reranked"] for each in arms] == [0, 2, 3]
    assert "then at most 20 texts scored;" in err
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert at_depth_ten(gated, (url, rerank_url), "lexical", "--format", "json") == 0
    out, err = capsys.readouterr()
    lexical = json.loads(out)["arms"]
    assert [(each["depth"], each["gated"]) for each in lexical] == [(0, False), (10, False)]
    assert "then at most 10 texts scored;" in err


def test_the_gated_arm_stands_beside_the_verdict(gated: Path, capsys: CaptureFixture[str]) -> None:
    """D4: named 10 gated in the table and the results; the verdict's values and means unchanged.

    The verdict weighs depth 10 against none, the gated arm left out of its family; keyed
    apart, depth 10's mean is its own whichever of the two arms comes last.
    """
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert at_depth_ten(gated, (url, rerank_url), "hybrid") == 0
    rows = [line for line in capsys.readouterr().out.splitlines() if " | all | " in line]
    assert [row.split(" | ")[0] for row in rows] == ["| none", "| 10 gated", "| 10"]
    [results] = (gated / "eval" / "results").glob("*-rerank.json")
    record = json.loads(results.read_text(encoding="utf-8"))
    assert [each["gated"] for each in record["arms"]] == [False, True, False]
    [ruled] = record["verdicts"]
    ten = record["arms"][2]["groups"]["all"]["reciprocal_rank"]
    assert (set(ruled["means"]), ruled["means"]["10"]) == ({"none", "10"}, round(ten, 3))
    assert ruled["untested"] == ["20", "30", "50"]
    assert RULES["reranking depth"].values == ("none", "10", "20", "30", "50")
    questions = [Question(id=f"q{number}", text="", expected=("a.md",)) for number in range(20)]
    plain, depth_ten = depth_arm(0, 0.0, questions), depth_arm(10, 0.5, questions)
    gated_arm = depth_arm(10, 1.0, questions, gated=True)
    for found in ([plain, gated_arm, depth_ten], [plain, depth_ten, gated_arm]):
        means = measuring.depth_verdict(found, questions).means
        assert (means["10"], "10 gated" in means) == (0.5, False)


# What eval-rerank printed of GOLDEN at depths 2 and 3, by meaning and words, before
# eval --depth took its place (M5): its times and its results file's stamp aside.
RERANKED = """## Reranking, hybrid mode

| Depth | Group | Recall@10 | MRR@10 | nDCG@10 | Success@1 | Section@10 | Found@ask \
| Evidence@ask | Tokens | Search, median | Search, 95th |
|---|---|---|---|---|---|---|---|---|---|---|---|
| none | all | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0 | <ms> | <ms> |
| 2 | all | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 115 | <ms> | <ms> |
| 3 | all | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 242 | <ms> | <ms> |

Recall of the order not reranked: @2 1.000, @3 1.000

Reranking depth, by the default rule: no verdict, since no challenger of its family was run.
  10, 20, 30, 50: not run, so cannot qualify
Results: <data>/eval/results/<stamp>-rerank.json
"""


def test_eval_depth_measures_as_eval_rerank_did(data: Path, capsys: CaptureFixture[str]) -> None:
    """M5: eval --depth prints the table, the verdict and the results file that eval-rerank did."""
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url) == 0
    out = re.sub(r"\d+ ms", "<ms>", capsys.readouterr().out.replace(str(data), "<data>"))
    assert re.sub(r"\d{8}T\d{6}Z", "<stamp>", out) == RERANKED


def test_eval_rerank_is_refused_naming_eval_depth(data: Path, capsys: CaptureFixture[str]) -> None:
    """M5: the former command exits 2, saying what took its place and the command to run."""
    config = str(data.parent / "none.toml")
    with pytest.raises(SystemExit) as refused:
        main(["eval-rerank", "--yes", str(data / "golden.yaml"), "--config", config])
    assert refused.value.code == ExitStatus.REFUSED
    assert (
        "eval-rerank is now eval --depth: run kb-mcp eval <golden> --depth 10 --depth 20"
        " --depth 30 --depth 50\n"
    ) in capsys.readouterr().err


def test_rerank_results_hold_the_digest_costs_and_fingerprint(data: Path) -> None:
    """D5, E5: as eval's results keep them of the same index, the model's connection given.

    The documents indexed, by digest and by source and type; the index's costs, its bytes
    those of its file; the fingerprint of the tiny model, as its connection gives it.
    """
    command, results = READERS[0]
    assert read_by(data, command, GOLDEN) == 0
    [index] = json.loads(max(data.glob(results)).read_text("utf-8"))["indexes"]
    command, results = READERS[1]
    assert read_by(data, command, GOLDEN) == 0
    [kept] = [json.loads(path.read_text("utf-8")) for path in data.glob(results)]
    assert kept["documents_sha256"] == index["documents_sha256"]
    assert kept["documents"] == index["documents"]
    assert kept["fingerprint"] == index["fingerprint"] == tiny().fingerprint
    same = ("chunks", "characters", "estimated")
    assert {key: kept["costs"][key] for key in same} == {key: index["costs"][key] for key in same}
    built = data / "eval" / "indexes" / "windows" / "tiny.sqlite"
    assert kept["costs"]["bytes"] == built.stat().st_size
    assert "tokens" in kept["costs"]


def test_a_sample_measures_that_many_questions_the_same_at_each_depth(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """--sample 2 of the three questions: two requests a depth, for the same two; said so."""
    answers = Reranks()
    with serving(Scripted()) as url, serving(answers) as rerank_url:
        assert evaluated(data, url, rerank_url, "--sample", str(SAMPLE), "--seed", "5") == 0
    assert f"--sample {SAMPLE}" in capsys.readouterr().err
    queries = [request["query"] for request in answers.asked]
    assert len(set(queries)) == SAMPLE
    assert queries == queries[:SAMPLE] * 2  # depths 2 and 3
    [results] = (data / "eval" / "results").glob("*-rerank.json")
    record = json.loads(results.read_text(encoding="utf-8"))
    assert record["sample"] == {"questions": 2, "seed": 5}


def test_a_sample_without_a_seed_keeps_the_fixed_seed(data: Path) -> None:
    """--sample alone: the results keep the fixed seed that chose it, 11, not null."""
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url, "--sample", str(SAMPLE)) == 0
    [results] = (data / "eval" / "results").glob("*-rerank.json")
    record = json.loads(results.read_text(encoding="utf-8"))
    assert record["sample"] == {"questions": SAMPLE, "seed": 11}


def test_a_sample_larger_than_the_golden_file_is_refused_before_any_request(data: Path) -> None:
    """Three questions: a sample of four exits 2, and nothing is reranked."""
    answers = Reranks()
    with serving(Scripted()) as url, serving(answers) as rerank_url:
        assert evaluated(data, url, rerank_url, "--sample", "4") == ExitStatus.REFUSED
    assert answers.asked == []


def test_recall_at_n_is_the_share_of_expected_documents_in_the_first_stage_s_first_n(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """Recall@2 and @3 of the order not reranked: the first ranking, searched again alone."""
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url, "--format", "json") == 0
    record = json.loads(capsys.readouterr().out)
    questions, _ = read_golden(
        GOLDEN, Library(SqliteIndex(data / "index.sqlite"), data / "docs").resolve
    )
    index = data / "eval" / "indexes" / "windows" / "tiny.sqlite"
    plain = Library(SqliteIndex(index), data / "docs", Meaning(connect_scripted()), "hybrid")
    found = {
        size: [
            {shown.path for shown in plain.ranked(question.text, "hybrid", size)[0]}
            for question in questions
        ]
        for size in (2, 3)
    }
    expected = {
        str(size): sum(
            len(set(question.expected) & first) / len(question.expected)
            for question, first in zip(questions, found[size], strict=True)
        )
        / len(questions)
        for size in (2, 3)
    }
    assert record["arms"][0]["recall"] == pytest.approx(expected)


# The keys of a default rule's verdict, as its results file and its JSON keep it.
KEYS = {"rule", "fixed", "control", "kept", "reason", "untested", "means", "adjusted", "losses"}
KEYS |= {"spent", "failed"}


def test_eval_rerank_s_verdicts_have_no_modes(data: Path, capsys: CaptureFixture[str]) -> None:
    """093: each verdict of the results file and the JSON keeps its keys, ``modes`` not one.

    The embedding model's rule names each arm by its model and mode, so no verdict has a
    key of modes; the reranking's weighs every depth in one mode, hybrid.
    """
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url, "--format", "json") == 0
    document = json.loads(capsys.readouterr().out)
    [results] = (data / "eval" / "results").glob("*-rerank.json")
    record = json.loads(results.read_text(encoding="utf-8"))
    for verdicts in (record["verdicts"], document["verdicts"]):
        assert [set(verdict) for verdict in verdicts] == [KEYS]


@pytest.mark.parametrize(
    ("kept", "said"), [("20", "20, in place of none."), ("none", "none stays.")]
)
def test_eval_rerank_prints_and_records_the_verdict(
    data: Path, capsys: CaptureFixture[str], monkeypatch: MonkeyPatch, kept: str, said: str
) -> None:
    """The depth kept; each depth's clauses, a group's loss or n/a; the depths not run.

    The results file and the output as JSON keep the verdict as given, among the verdicts.
    """
    decision = Verdict(
        rule="reranking depth",
        fixed={},
        control="none",
        kept=kept,
        untested=("30", "50"),
        means={"none": 0.5, "10": 0.7, "20": 0.6},
        adjusted={"10": 0.004, "20": 0.004},
        losses={"10": {"keyword": 0.051}, "20": {"identifier": 0.0, "keyword": -0.012}},
        spent={"none": 300, "10": 5001, "20": 4200},
        failed={"10": ("guards", "bound"), "20": ()},
    )
    monkeypatch.setattr(measuring, "verdict", lambda *_: decision)
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url) == 0
    expected = [
        f"Reranking depth, by the default rule: {said}",
        (
            "  10: MRR@10 0.700 against 0.500, adjusted p = 0.0040, gains yes; MRR@10 lost:"
            " identifier n/a, keyword 0.051, holds no; 95th percentile 5,001 ms, at most"
            " 5,000 ms, within no"
        ),
        (
            "  20: MRR@10 0.600 against 0.500, adjusted p = 0.0040, gains yes; MRR@10 lost:"
            " identifier 0.000, keyword -0.012, holds yes; 95th percentile 4,200 ms, at most"
            " 5,000 ms, within yes"
        ),
        "  30, 50: not run, so cannot qualify",
    ]
    lines = capsys.readouterr().out.splitlines()
    assert lines[lines.index(expected[0]) :][: len(expected)] == expected
    [results] = (data / "eval" / "results").glob("*-rerank.json")
    kept_as = json.loads(results.read_text(encoding="utf-8"))["verdicts"]
    assert kept_as == [decision.model_dump(mode="json")]
    with serving(Scripted()) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url, "--format", "json") == 0
    document = json.loads(capsys.readouterr().out)
    assert "decision" not in document
    assert document["verdicts"] == [decision.model_dump(mode="json")]


def test_an_arm_that_falls_back_stops_the_run_naming_the_depth(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """By words, which would measure another arm: the endpoint refuses to embed q2's query."""
    with serving(Scripted(refused={"revert release"})) as url, serving(Reranks()) as rerank_url:
        assert evaluated(data, url, rerank_url) == ExitStatus.FAILED
    assert "depth 0, q2: Ranked by words alone" in capsys.readouterr().err
    assert not (data / "eval" / "results").exists()


def test_a_run_whose_reranking_failed_keeps_its_results_and_says_how_many(
    data: Path, capsys: CaptureFixture[str]
) -> None:
    """D6, E9: a refusal, which an evaluation does not retry, no longer stops the run.

    q1 at depth 2 is counted, in the output and the results; one of three questions is
    more than 5%, so there is no verdict, and the output says why.
    """
    with serving(Scripted()) as url, serving(Reranks(statuses=[400])) as rerank_url:
        assert evaluated(data, url, rerank_url) == 0
    out = capsys.readouterr().out
    assert "Questions not reranked, their reranking having failed: 1 at depth 2." in out
    assert (
        "Reranking depth, by the default rule: no verdict, since the reranking failed on more"
        " than 5% of the questions: 1 of 3 at depth 2."
    ) in out
    [results] = (data / "eval" / "results").glob("*-rerank.json")
    record = json.loads(results.read_text(encoding="utf-8"))
    assert [arm["failed"] for arm in record["arms"]] == [0, 1, 0]


def eval_arms(data: Path, clock: Callable[[], float]) -> ByArm:
    """Evaluate GOLDEN with windows; give each mode's measures, ask's and search's times."""
    settings = Settings(data_dir=data, model="tiny")
    [run] = evaluate(settings, golden(data), [EvaluatedIndex(tiny(), "windows")], clock, MOMENT)
    return [(run.per[mode], run.asked[mode], run.times[mode]) for mode in run.per]


def rerank_arms(data: Path, clock: Callable[[], float]) -> ByArm:
    """Measure GOLDEN at depth 2, in hybrid mode; give each arm's measures and times."""
    settings = Settings(data_dir=data, model="tiny", search_mode="hybrid")

    def score(_query: str, texts: Sequence[str]) -> Reranked:
        return Reranked(scores=[0.0] * len(texts), tokens=None)

    arms = measuring.Arms("hybrid", (2,), score, MOMENT)
    index = EvaluatedIndex(tiny(), "windows")
    _, found = measuring.measured(index, settings, golden(data), arms, clock)
    return [(arm.per, {}, arm.times) for arm in found]


# Seconds that a search takes by the test's clock, and a ranking read for the measures.
SERVED_S, DEEP_S = 0.25, 7.0
# Each command that measures questions arm by arm.
COMMANDS = pytest.mark.parametrize("measured_by", [eval_arms, rerank_arms], ids=["eval", "rerank"])


@COMMANDS
def test_a_search_is_timed_as_served(
    data: Path, monkeypatch: MonkeyPatch, measured_by: Callable[[Path, Callable[[], float]], ByArm]
) -> None:
    """D6, E17: a search's time is the search tool's, given the question alone, as served.

    So at its default limit; the deeper rankings read for the measures, Recall@N's and
    the replay's, are not timed: by the clock here, a search takes a quarter of a second,
    a ranking 7 s.
    """
    now = [0.0]
    asked: list[tuple[tuple[object, ...], dict[str, object]]] = []
    search, ranked = Library.search, Library.ranked

    @functools.wraps(search)
    def served(library: Library, *given: object, **named: object) -> str:
        asked.append((given, named))
        now[0] += SERVED_S
        return search(library, *given, **named)

    @functools.wraps(ranked)
    def deep(library: Library, *given: object, **named: object) -> object:
        now[0] += DEEP_S
        return ranked(library, *given, **named)

    monkeypatch.setattr(Library, "search", served)
    monkeypatch.setattr(Library, "ranked", deep)
    times = [times for _, _, times in measured_by(data, lambda: now[0])]
    assert times == [(SERVED_S, SERVED_S)] * len(times)
    assert asked
    assert all(len(given) == 1 and not named for given, named in asked)


@COMMANDS
def test_the_progress_names_carry_the_running_results(
    data: Path, measured_by: Callable[[Path, Callable[[], float]], ByArm]
) -> None:
    """D9: each question's name on the bar carries the results of the arm's questions done.

    Their MRR@10 and, in eval, their Evidence@ask, of those with evidence; before the
    first question of an arm is done, none.
    """
    recorded = Recorded()
    with drawn(recorded):
        arms = measured_by(data, ticking())
    begun = max(at for at, call in enumerate(recorded.calls) if call[:2] == ("begin", "questions"))
    shown = [call[2] for call in recorded.calls[begun:] if call[0] == "show"]
    questions = golden(data)
    names = iter(dict.fromkeys(shown))
    for per, asked, _ in arms:
        for done, question in enumerate(questions):
            name = next(names)
            ranks = [per[each.id].reciprocal_rank for each in questions[:done]]
            held = [
                evidence
                for each in questions[:done]
                if each.id in asked and (evidence := asked[each.id].evidence) is not None
            ]
            assert question.id in name
            assert f"MRR@10 {fmean(ranks):.3f}" in name if ranks else "MRR@10" not in name
            assert f"Evidence@ask {fmean(held):.3f}" in name if held else "Evidence" not in name
    assert next(names, None) is None


def test_eval_rerank_records_as_documented(telemetry: InMemory, data: Path) -> None:
    """Measured; a reranking refused, and counted; no reranking server; a golden file refused."""
    emitted = Emitted()
    with (
        serving(Scripted()) as url,
        serving(Reranks()) as rerank_url,
        emitted.gathering(telemetry, "eval"),
    ):
        assert evaluated(data, url, rerank_url) == 0
    with (
        serving(Scripted()) as url,
        serving(Reranks(statuses=[400])) as rerank_url,
        emitted.gathering(telemetry, "eval"),
    ):
        assert evaluated(data, url, rerank_url) == 0
    with (
        serving(Scripted()) as url,
        nothing_listening() as rerank_url,
        emitted.gathering(telemetry, "eval"),
    ):
        assert evaluated(data, url, rerank_url) == ExitStatus.FAILED
    (data / "golden.yaml").write_text("[]", encoding="utf-8")
    with emitted.gathering(telemetry, "eval"):
        refused = ["eval", "--yes", "--depth", "2", str(data / "golden.yaml")]
        assert main([*refused, "--data-dir", str(data)]) == ExitStatus.REFUSED
    assert undocumented("eval-rerank", emitted, root="eval") == []


# What each cause of a run that measures nothing says: the file and its remedy, or what to do.
NOT_EVALUATED = {
    "source": "confluence/_source.json: not JSON; `kb-mcp prepare` writes it again",
    "lock": "wait for the kb-mcp embed or the prune that holds it to end, or stop it",
}


@pytest.mark.parametrize(
    ("command", "cause"),
    [(READERS[1][0], "source"), (READERS[1][0], "lock"), (READERS[0][0], "lock")],
)
def test_eval_rerank_refuses_a_damaged_source_or_a_held_cache(
    data: Path,
    capsys: CaptureFixture[str],
    monkeypatch: MonkeyPatch,
    command: list[str],
    cause: str,
) -> None:
    """D5: as eval, exit 1 and eval.not_evaluated, saying what to do; no results written.

    A source's file of the mirror that does not read is named, with ``kb-mcp prepare``; the
    vector cache's lock, held by a prune past the wait, is named with what to do, in both
    commands.
    """
    monkeypatch.setattr(vector_cache, "WAIT_S", 0)
    if cause == "source":
        (data / "docs" / "confluence" / "_source.json").write_text("{not json", encoding="utf-8")
    store = data / "vectors.sqlite"
    with vector_cache.exclusive(store) if cause == "lock" else contextlib.nullcontext():
        assert read_by(data, command, GOLDEN) == ExitStatus.FAILED
    err = capsys.readouterr().err
    assert ("error", "eval.not_evaluated") in said(err)
    assert NOT_EVALUATED[cause] in err
    assert not (data / "eval" / "results").exists()


# What eval --depth refuses, cannot do, or cannot rule on, beside the golden files refused.
RERANK_REFUSALS = [
    *(Refusal(said, golden) for golden, said in GOLDEN_REFUSALS),
    Refusal(("$golden: not a file",), GOLDEN_MISSING, events=REFUSED_OPTIONS),
    Refusal(("--sample: 1 to 3", "the golden file's questions"), given=("--sample", "4")),
    Refusal(
        ("depth 0, q2: Ranked by words alone",),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        answers=Scripted(refused={"revert release"}),
    ),
    Refusal(
        ("no answer from the embedding endpoint", "is it running?", "ollama serve"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        answers=None,
    ),
    Refusal(
        ("no answer from the reranking server", "is it running?", "llama-server"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        reranks=None,
    ),
    Refusal(
        ("confluence/_source.json: not JSON", "kb-mcp prepare"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        damaged={"confluence/_source.json": "{not json"},
    ),
    Refusal(
        ("vectors.sqlite.lock", "wait for the kb-mcp embed or the prune that holds it to end"),
        status=ExitStatus.FAILED,
        events=MEASURED_NOTHING,
        locked=True,
    ),
    Refusal(
        ("Reranking depth", "no verdict", "no challenger of its family was run"),
        status=ExitStatus.OK,
        events=(),
    ),
    Refusal(
        ("Reranking depth", "no verdict", "the reranking failed on more than 5% of the questions"),
        status=ExitStatus.OK,
        events=(),
        reranks=Reranks(statuses=[400]),
    ),
    *(
        Refusal(
            (
                f"in the settings file, or KB_MCP_{flag[2:].upper()}",
                f"{flag}: not with --depth",
                "the setting's model and chunking",
                f"drop {flag}",
            ),
            events=REFUSED_OPTIONS,
            given=(flag, value),
        )
        for flag, value in [("--model", "tiny"), ("--chunking", "windows")]
    ),
]


@pytest.mark.parametrize("case", RERANK_REFUSALS, ids=lambda case: case.said[-1])
def test_eval_rerank_refusals_keep_their_substance(
    data: Path, capsys: CaptureFixture[str], monkeypatch: MonkeyPatch, case: Refusal
) -> None:
    """R7: each says what was wrong and where, the value or the valid ones, what to do.

    Refused, exit 2, or unable to measure, exit 1, it writes no results; the default rule
    without a verdict says why, and the run goes on to its results. Depth 2 alone.
    """
    monkeypatch.setattr(vector_cache, "WAIT_S", 0)
    assert refused_by(data, READERS[1][0], case) == case.status
    out, err = capsys.readouterr()
    golden = {"golden": str(data / "golden.yaml")}
    expected = [Template(each).substitute(golden) for each in case.said]
    assert [each for each in expected if each not in out + err] == []
    assert set(case.events) <= set(said(err))
    assert (data / "eval" / "results").exists() is (case.status == ExitStatus.OK)
