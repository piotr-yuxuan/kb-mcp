"""What Evaluation claims, by its interface and by the commands that I type."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from importlib.metadata import version
from typing import TYPE_CHECKING

import pytest

from kb_mcp.evaluation import Comparison, Evaluation, Trial, holds
from kb_mcp.search import Part
from kb_mcp.shared.refused import RefusedError
from tests.office import SITE

if TYPE_CHECKING:
    from tests.office import Office


NOW = datetime(2026, 12, 1, tzinfo=UTC)
KEPT = "How long are bills retained?"
TEN_YEARS = "each invoice for ten years"
TUNED = ("passages of 3 words", "2 passages to search")


@pytest.fixture
def evaluation() -> Evaluation:
    """Give an evaluation of which nothing is known yet."""
    kept = sqlite3.connect(":memory:", autocommit=True)
    kept.execute("PRAGMA foreign_keys = ON")
    return Evaluation(kept)


def test_a_question_is_kept_for_good(evaluation: Evaluation) -> None:
    """QuestionsAreKeptForGood: in the words of whoever asked, once, judged or not."""
    first = evaluation.keep("Who pays?")
    assert evaluation.keep("Who pays?") == first
    assert [(one.words, one.expected) for one in evaluation.questions()] == [("Who pays?", None)]

    evaluation.judge(first, [("wiki:1", "Ada pays")])
    evaluation.judge(first, [])

    (one,) = evaluation.questions()
    assert one.expected == ()
    assert not one.golden


def test_the_same_words_narrowed_otherwise_are_another_question(evaluation: Evaluation) -> None:
    """NarrowedOtherwiseIsAnother, and KeptWithWhatItWasNarrowedTo: each has its own answer."""
    of_all = evaluation.keep("Who pays?")
    of_ada, of_bo = evaluation.keep("Who pays?", "of Ada"), evaluation.keep("Who pays?", "of Bo")
    assert evaluation.keep("Who pays?", "of Ada") == of_ada
    evaluation.judge(of_ada, [("wiki:1", "Ada pays")])
    evaluation.judge(of_bo, [])

    kept = [(one.number, one.narrowed, one.expected) for one in evaluation.questions()]

    assert kept == [
        (of_all, "", None),
        (of_ada, "of Ada", (("wiki:1", "Ada pays"),)),
        (of_bo, "of Bo", ()),
    ]
    assert evaluation.called("Who pays?") == ("Who pays?", "")
    assert evaluation.called(str(of_bo)) == ("Who pays?", "of Bo")


def test_a_trial_is_measured_by_what_i_said_last(evaluation: Evaluation) -> None:
    """JudgingAgainChangesNoTrial, and NothingToExpectIsNotTried: what came is measured anew."""
    number = evaluation.keep("Who pays?")
    evaluation.judge(number, [("wiki:1", "Ada pays"), ("wiki:2", "Bo pays")])
    came = [(["wiki:9"], "Ada pays, it says here."), (["wiki:1"], "In the end **Ada** pays.")]
    trial = evaluation.tried("words", TUNED, NOW, {number: came}, lambda _: True)
    assert (trial.shares, trial.first) == ({number: 0.5}, {number: 2})

    evaluation.judge(number, [("wiki:9", "it says here")])
    assert evaluation.trial(trial.number).first == {number: 1}

    # Of a question that nothing answers, no trial tells anything.
    evaluation.judge(number, [])
    assert evaluation.trial(trial.number).shares == {}


def test_what_is_taken_out_is_kept_nowhere(evaluation: Evaluation) -> None:
    """TakenOutIsKeptNowhere, EachTrialForgetsAlike and NoTrialCountsWhatItLost, found or not."""
    first, second = evaluation.keep("Who pays?"), evaluation.keep("Who else?")
    evaluation.judge(first, [("wiki:1", "Ada pays"), ("wiki:2", "Bo pays")])
    evaluation.judge(second, [("wiki:2", "Bo pays")])
    evaluation.know(second, "q-2", [], ["wiki:1", "wiki:3"])
    bo = (["wiki:2"], "Bo pays")
    trial = evaluation.tried(
        "words",
        TUNED,
        NOW,
        {first: [(["wiki:1"], "Ada pays"), bo], second: [bo]},
        lambda _: True,
    )

    missed = evaluation.tried("both", TUNED, NOW, {first: [bo], second: [bo]}, lambda _: True)

    evaluation.take_out("wiki:1")

    assert [one.expected for one in evaluation.questions()] == [None, (("wiki:2", "Bo pays"),)]
    assert evaluation.questions()[1].helps == ("wiki:3",)
    evaluation.judge(first, [("wiki:1", "Ada pays")])
    for one in (trial, missed):
        assert evaluation.trial(one.number).shares == {second: 1.0}
    evaluation.take_out("wiki:2")
    assert "none of its questions can be measured now" in str(evaluation.trial(trial.number))


def test_what_left_during_a_trial_does_not_count_as_asked(evaluation: Evaluation) -> None:
    """EachTrialForgetsAlike: a question that the document answered, and one that came to it."""
    first, second, third = map(evaluation.keep, ("Who pays?", "Who else?", "Who then?"))
    ada, bo = (["wiki:1"], "Ada pays"), (["wiki:2"], "Bo pays")
    evaluation.judge(first, [("wiki:1", "Ada pays")])
    for number in (second, third):
        evaluation.judge(number, [("wiki:2", "Bo pays")])
    evaluation.take_out("wiki:1")

    trial = evaluation.tried(
        "words",
        TUNED,
        NOW,
        {first: [], second: [bo, ada], third: [bo]},
        lambda ref: ref != "wiki:1",
    )

    evaluation.judge(first, [("wiki:1", "Ada pays")])
    assert evaluation.trial(trial.number).shares == {third: 1.0}


@pytest.mark.parametrize(
    ("text", "words", "held"),
    [
        ("Keep it for **ten  years**,\nthen [burn](x:1) it.", "ten years, then burn it", True),
        ("Restart it", "art", False),
        ("It costs $50.", "$5", False),
        ("Straße 1", "STRASSE 1", True),
        (r"Use a \* here", "a * here", True),
        ("Anything", "**", False),
        ("Ask in the ~~old~~ way", "the old way", True),
        ("| kept ten<br>years |", "ten years", True),
        ("Until the 25^th of May", "25th of May", True),
    ],
)
def test_words_are_found_however_they_are_set(text: str, words: str, *, held: bool) -> None:
    """The purpose: what is judged is the words, whole, and neither their stars nor their case."""
    assert holds(text, words) is held


def trials(one: list[float], other: list[float]) -> Comparison:
    """Compare two trials that gave these shares to the same questions."""
    made = [
        Trial(
            number,
            "words",
            TUNED,
            NOW,
            dict(enumerate(given)),
            dict.fromkeys(range(len(given)), 1),
            dict.fromkeys(range(len(given)), 100),
        )
        for number, given in enumerate((one, other), 1)
    ]
    return Comparison(*made)


def test_chance_is_told_from_a_gain() -> None:
    """The operational principle: whether the difference is larger than chance would make it."""
    # Of six coins that all fall alike, 2 of 64 do: under one time in twenty. Of five, 2 of 32.
    six, five = trials([0] * 6, [1] * 6), trials([0] * 5, [1] * 5)

    assert six.chance() == pytest.approx(2 / 64, abs=0.01)
    assert five.chance() == pytest.approx(2 / 32, abs=0.01)
    assert "trial 2 gave 1.000 more, too much to be chance" in str(six)
    assert "which can be chance" in str(five)
    assert "trial 1 gave" in str(trials([1] * 6, [0] * 6))
    assert "neither gave more, over 3 questions" in str(trials([1, 0, 1], [1, 0, 1]))


def test_i_am_told_what_else_differed() -> None:
    """The state, the way that was tried: a new version of the program may search otherwise."""
    comparison = trials([1, 1], [0, 1])
    other = replace(comparison.other, tuned=("passages of 4 words", "2 passages to search"))

    assert "passages of" not in str(comparison)
    told = str(replace(comparison, other=other))
    assert told.endswith("Trial 1 had passages of 3 words. Trial 2 had passages of 4 words.")
    alike = str(replace(trials([1, 1], [1, 1]), other=replace(other, shares={0: 1, 1: 1})))
    assert "neither gave more, over 2 questions. Trial 1 had passages of 3 words." in alike


def test_a_trial_says_how_documents_are_introduced(office: Office) -> None:
    """The state, the way that was tried: a trial from before is told from one of today."""
    bank = office.home / "bank.yaml"
    bank.write_text(BANK)
    office.run("refresh", "--yes")
    office.run("judge", "--file", str(bank), "--yes")
    came = {1: [(("wiki:2",), "Pause the queue, then undo.")]}
    before = ("14000 characters to an answer",)
    with office.opened() as run:
        run.evaluation.tried("words", before, NOW, came, lambda _: True)

    said = office.run("evaluate", "--way", "words", "--against", "1", "--yes").out

    assert "Trial 1 had 14000 characters to an answer. Trial 2 had" in said
    assert "14000 characters to an answer, each document introduced once" in said


def test_only_what_both_asked_is_compared() -> None:
    """The action compare: a question that one trial left out says nothing of either."""
    comparison = trials([1, 1, 0], [1, 1])

    assert "neither gave more, over 2 questions" in str(comparison)


def test_a_trial_that_is_not_there_is_refused(evaluation: Evaluation) -> None:
    """The refusal names those that there are."""
    evaluation.tried("words", TUNED, NOW, {}, lambda _: True)

    with pytest.raises(RefusedError, match="no trial 7; there is 1, words, on 2026-12-01"):
        evaluation.trial(7)


def test_i_am_told_which_way_gives_more(office: Office) -> None:
    """OnlyJudgedQuestionsAreTried: one that shares no word with its answer needs meaning."""
    office.run("refresh", "--yes")
    office.run("ask", KEPT)
    office.run("ask", "Who undoes a payout?")
    assert f"1. {KEPT}\n   not judged" in office.run("questions").out

    assert office.run("judge", "1", "wiki:1", TEN_YEARS, "--yes").status == 0
    said = office.run("evaluate", "--yes").out

    assert f"wiki:1 says: {TEN_YEARS}" in office.run("questions").out
    assert "Trial 1, words: 0.000 of what you expected came, over 1 questions" in said
    assert re.search(r"Trial 2, both, by qwen3-embedding:0.6b@\w+\+\w+: 1.000 of what", said)
    assert "trial 2 gave 1.000 more, which can be chance" in said
    again = office.run("evaluate", "--way", "both", "--against", "1", "--yes").out
    assert "Between trial 3 and trial 1: trial 3 gave 1.000 more" in again


def test_trials_are_compared_by_what_i_said_last(office: Office) -> None:
    """TwoTrialsInARowAskTheSame: also when I judge meanwhile, and what I said last counts."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:2", "Undo", "--yes")
    means = office.model.meaning

    def judges(text: str) -> list[float]:
        office.model.meaning = means
        office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
        return means(text)

    office.model.meaning = judges

    said = office.run("evaluate", "--yes").out

    assert said.count("over 1 questions") == 2
    assert "trial 2 gave 1.000 more" in said


def test_figures_that_cannot_be_written_cost_no_answer(office: Office) -> None:
    """The action compare: hours of trials are told, whatever becomes of the file."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    closed = office.home / "closed"
    closed.mkdir(mode=0o500)

    said = office.run("evaluate", "--figures", str(closed / "new.json"), "--yes")

    assert said.status == 1
    assert "Between trial 2 and trial 1" in said.out
    assert "cannot be written (PermissionError)" in said.aside


def test_the_figures_hold_no_question(office: Office) -> None:
    """What I may hand on to somebody holds numbers, and no words of mine nor of a page."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    figures = office.home / "figures.json"

    said = office.run("evaluate", "--figures", str(figures), "--yes")

    assert "Trial 2" in said.out
    for told in (said.out, said.aside, figures.read_text()):
        assert "bills" not in told
        assert "invoice" not in told


# As `printf wiki:1 | sha256sum | cut -c1-16` gives them.
PAGE_1, PAGE_2 = "657b048bdfec9070", "d7c5e5e70f81a72d"
BANK = """
- {id: q-1, question: 'When do we pause the queue?', groups: [ops, en], expected: ['2'],
   evidence: {'2': Pause the queue}, partial: ['1', '77']}
- {id: q-2, question: 'How long are bills retained?', expected: ['1'], evidence: {'1': ten years}}
- {id: none-1, question: 'Who won the queue?', expected: []}
- {id: lost-1, question: 'Where?', groups: [ops], expected: ['77'], evidence: {'77': s3cr3t}}
- {id: lost-2, question: 'Whence?', expected: ['1'], evidence: {'1': s3cr3t}}
- {id: lost-3, question: 'Whither?', expected: ['1']}
"""


def measured(office: Office, *said: str) -> dict:
    """Try ways of searching, and give what the file of figures says."""
    path = office.home / f"figures-{len(list(office.home.iterdir()))}.json"
    assert office.run("evaluate", *said, "--figures", str(path), "--yes").status == 0
    return json.loads(path.read_text())


def test_the_figures_say_where_each_answer_stood(office: Office) -> None:
    """The action explain, as docs/reference/evaluation-figures.md gives the form of the file."""
    bank = office.home / "bank.yaml"
    bank.write_text(BANK)
    office.run("refresh", "--yes")
    told = office.run("judge", "--file", str(bank), "--yes").aside
    assert "Question 1: 77, which helps in part, is not in the copy." in told

    figures = measured(office, "--way", "words", "--way", "both")

    assert (figures["format"], figures["program"]) == (1, version("kb-mcp"))
    words, both = figures["trials"]
    assert (words["number"], words["chosen"], words["at"][:10]) == (1, "words", "2026-12-01")
    assert "14000 characters to an answer, each document introduced once" in words["tuned"]
    first, second, nothing = words["questions"]
    assert first["quoted"][0].pop("characters") == len("## Steps\n\nPause the queue, then undo.")
    assert first.pop("characters") > 200
    assert first == {
        "number": 1,
        "name": "q-1",
        "groups": ["ops", "en"],
        "expected": [{"ref_sha256": PAGE_2, "document": 1, "words": 1}],
        "partial": [{"ref_sha256": PAGE_1, "document": 0}],
        "narrowed": False,
        "found": 1,
        "quoted": [
            {"refs_sha256": [PAGE_2], "holds": [{"expected": 0, "ends": pytest.approx(25, abs=2)}]}
        ],
        "model_s": 0.25,
        "search_s": 0.25,
    }
    assert second["expected"] == [{"ref_sha256": PAGE_1, "document": 0, "words": 0}]
    assert (second["found"], second["quoted"]) == (0, [])
    assert (nothing["name"], nothing["expected"], nothing["found"]) == ("none-1", [], 1)
    assert nothing["quoted"][0]["holds"] == []
    assert both["questions"][1]["expected"][0]["words"] > 0
    assert both["questions"][0]["partial"] == [{"ref_sha256": PAGE_1, "document": 2}]
    assert figures["left_out"] == [
        {"number": number, "name": f"lost-{lost}", "groups": groups, "why": why}
        for number, lost, groups, why in (
            (4, 1, ["ops"], "the copy does not know a document that your file names"),
            (5, 2, [], "a document does not hold the words that your file gives"),
            (6, 3, [], "your file does not say what answers it"),
        )
    ]


def test_all_that_i_judged_outlives_the_copy(office: Office) -> None:
    """MyFileSaysAllIJudged: taken in by a new copy, each question is as it was."""
    office.run("refresh", "--yes")
    bank = office.home / "bank.yaml"
    bank.write_text(BANK)
    office.run("judge", "--file", str(bank), "--yes")
    for odd in ("- Is 'it': \"so\"? # \\ é \U0001f600 {yes}", "Is it\x85so,\u2028é\n\x85there?"):
        office.run("ask", odd)
    office.run("judge", "Who keeps what?", "wiki:1", "each invoice", "wiki:1", "ten years", "--yes")
    of_ada = ("--in", "wiki/ENG", "--who", "Ada Example", "--as", "author", "--until", "2026")
    office.run("ask", "Who keeps what?", *of_ada, "--having", "status=current")
    office.run("ask", "Who keeps what?", *of_ada)
    office.run("judge", "11", "wiki:1", "ten years", "--yes")
    file = office.home / "mine.yaml"
    file.write_text(office.run("questions", "--yaml").out)

    def known() -> list[tuple[object, ...]]:
        with office.opened() as run:
            return sorted(
                (one.words, one.narrowed, one.name, one.groups, one.helps, one.expected or ())
                for one in run.evaluation.questions()
            )

    before = known()
    assert len(before) == 11
    office.environ["KB_MCP_DATA_DIR"] = str(office.home / "new")
    office.run("follow", "confluence", SITE, "ENG", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    taken = office.run("judge", "--file", str(file), "--yes")

    assert taken.status == 0, taken.aside
    assert taken.aside.count("the file does not say yet what answers it") == 6
    assert "11 questions taken in" in taken.aside
    assert known() == before
    assert "Left out" not in office.run("evaluate", "--way", "words", "--yes").out


def test_a_file_that_does_not_say_what_answers_takes_nothing_back(office: Office) -> None:
    """AFileThatSaysNothingTakesNothingBack: what I said last of it is what I said before."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    file = office.home / "mine.yaml"
    file.write_text(f"- question: {KEPT}\n")

    office.run("judge", "--file", str(file), "--yes")

    assert f"wiki:1 says: {TEN_YEARS}" in office.run("questions").out


def test_what_a_file_does_not_say_of_a_question_stands(office: Office) -> None:
    """AFileThatSaysNothingTakesNothingBack: its name, groups and helps too, until I say others."""
    office.run("refresh", "--yes")
    file = office.home / "mine.yaml"

    def known_after(said: str) -> tuple[object, ...]:
        file.write_text(f"- question: Who?\n{said}")
        office.run("judge", "--file", str(file), "--yes")
        with office.opened() as run:
            (one,) = run.evaluation.questions()
            return one.name, one.groups, one.helps

    said = known_after("  id: q-1\n  groups: [ops]\n  partial: ['wiki:2']\n")
    assert said == ("q-1", ("ops",), ("wiki:2",))
    assert known_after("") == said
    assert known_after("  groups: [en]\n") == ("q-1", ("en",), ("wiki:2",))
    assert known_after("  id:\n  groups: []\n  partial: []\n") == (None, (), ())


def test_why_a_question_was_left_out_stands_until_it_is_judged(office: Office) -> None:
    """The action judge: each trial names what a file could not judge, unless I judged it."""
    office.run("refresh", "--yes")
    file = office.home / "mine.yaml"
    file.write_text(BANK)
    office.run("judge", "--file", str(file), "--yes")
    left_out = "Left out: question 4 (lost-1), as the copy does not know a document"

    file.write_text("- question: Where?\n")
    office.run("judge", "--file", str(file), "--yes")
    assert left_out in office.run("evaluate", "--way", "words", "--yes").out

    office.run("judge", "Where?", "wiki:1", "ten years", "--yes")
    assert left_out not in office.run("evaluate", "--way", "words", "--yes").out


def test_one_odd_question_leaves_the_others_plain(office: Office) -> None:
    """The action write down: I write in this file by hand, so it is to be read as it was said."""
    assert office.run("questions", "--yaml").out.strip() == "[]"
    office.run("ask", "Is it\x85so?")
    office.run("ask", "Où ça ?")

    assert "- question: Où ça ?" in office.run("questions", "--yaml").out


def test_what_nothing_answers_is_counted_apart(office: Office) -> None:
    """WhatHelpsAnswersNothing: such a question changes no share, and what came is kept nowhere."""
    bank = office.home / "bank.yaml"
    bank.write_text(BANK)
    office.run("refresh", "--yes")
    office.run("judge", "--file", str(bank), "--yes")

    said = office.run("evaluate", "--way", "words", "--yes").out

    assert "Trial 1, words: 0.500 of what you expected came, over 2 questions" in said
    assert re.search(r"Trial 1, for 1 questions that nothing answers: an answer quoted \d+", said)
    assert "Left out: question 4 (lost-1), as the copy does not know a document" in said
    with office.opened() as run:
        assert set(run.evaluation.trial(1).shares) == {1, 2}


def test_a_name_is_the_same_in_every_copy(office: Office) -> None:
    """The state, the name by which I know a question: a number is that of one copy alone."""
    asked = {"q-1": ("Who pauses?", "queue", 2), "q-2": ("Who keeps bills?", "invoice", 1)}
    found = []
    for order in (("q-1", "q-2"), ("q-2", "q-1")):
        office.environ["KB_MCP_DATA_DIR"] = str(office.home / f"copy-{order[0]}")
        bank = office.home / f"{order[0]}.yaml"
        bank.write_text(
            "".join(
                f"- {{id: {one}, question: '{words}', expected: ['{page}'],"
                f" evidence: {{'{page}': {held}}}}}\n"
                for one, (words, held, page) in ((one, asked[one]) for one in order)
            )
        )
        office.run("follow", "confluence", SITE, "ENG", "--name", "wiki", "--yes")
        office.run("refresh", "--yes")
        office.run("judge", "--file", str(bank), "--yes")
        (tried,) = measured(office, "--way", "both")["trials"]
        found.append(
            {one["name"]: (one["number"], one["expected"][0]) for one in tried["questions"]}
        )

    first, second = found
    assert [first["q-1"][0], second["q-1"][0]] == [1, 2]
    for name, page in (("q-1", PAGE_2), ("q-2", PAGE_1)):
        assert first[name][1] == second[name][1]
        assert first[name][1]["ref_sha256"] == page


def test_a_name_goes_with_what_the_file_says_last(office: Office) -> None:
    """The action judge: what I say last counts, and the question of before is still asked."""
    office.run("refresh", "--yes")
    bank = office.home / "bank.yaml"
    for words in ("Who pauses?", "Who halts?"):
        bank.write_text(
            f"- {{id: q-1, question: '{words}', groups: [ops], expected: ['2'],"
            " evidence: {'2': queue}}"
        )
        office.run("judge", "--file", str(bank), "--yes")

    before, after = measured(office, "--way", "words")["trials"][0]["questions"]

    assert (before["name"], before["groups"]) == (None, ["ops"])
    assert (after["name"], after["groups"]) == ("q-1", ["ops"])


@pytest.mark.parametrize(
    "again",
    ["id: q-1, question: b", "id: q-2, question: a", "id: q-2, question: a, narrowed: {who: ''}"],
)
def test_a_file_says_no_question_twice(office: Office, again: str) -> None:
    """The action judge, by a file: the second would take the name of the first, unseen."""
    bank = office.home / "bank.yaml"
    bank.write_text(f"- {{id: q-1, question: a, expected: []}}\n- {{{again}, expected: []}}\n")

    said = office.run("judge", "--file", str(bank), "--yes")

    assert "1 questions taken in" in said.aside
    assert "Left out: question 2: An earlier question of this file has the same id" in said.aside
    assert office.run("questions").out == "1 (q-1). a\n   nothing answers it\n"


def test_what_a_file_says_wrong_changes_no_judgement(office: Office) -> None:
    """The action judge: words that their document does not hold are refused, and I am told."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    bank = office.home / "bank.yaml"
    bank.write_text(f"- {{question: '{KEPT}', expected: ['1'], evidence: {{'1': twelve years}}}}")

    said = office.run("judge", "--file", str(bank), "--yes")

    assert "What you judged of it before still counts." in said.aside
    assert f"wiki:1 says: {TEN_YEARS}" in office.run("questions").out


def test_the_figures_hold_no_word_of_a_title(office: Office) -> None:
    """The action explain: the ref of a meeting is made of its title, and is not given."""
    office.run("follow", "worklog", "tests/fixtures/worklog", "--name", "log", "--yes")
    office.run("refresh", "--yes")
    with office.opened() as run:
        refs = {one.ref for one in run.search.ask("meeting notes").passages}
    office.run("judge", "What did the meeting say?", "--nothing", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")

    figures = measured(office, "--way", "both")

    quoted = [one["quoted"] for one in figures["trials"][0]["questions"]]
    assert all(quoted)
    assert refs
    assert not [ref for ref in refs if ref.partition(":")[2] in json.dumps(figures)]


def test_a_question_is_left_out_until_i_judge_it(office: Office) -> None:
    """The action judge: what I say last counts, whether by a file or not."""
    bank = office.home / "bank.yaml"
    bank.write_text(BANK)
    office.run("refresh", "--yes")
    office.run("judge", "--file", str(bank), "--yes")
    assert "Whence?\n   not judged: a document does not hold" in office.run("questions").out

    office.run("judge", "5", "wiki:1", "each invoice", "--yes")

    said = office.run("evaluate", "--way", "words", "--yes").out
    assert "lost-1" in said
    assert "lost-2" not in said


def test_a_copy_from_before_takes_names(office: Office) -> None:
    """The state: what was kept before questions had names is kept, and none is asked for."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    with contextlib.closing(sqlite3.connect(office.folder / "kb.sqlite")) as kept, kept:
        kept.execute("DROP TABLE evaluation_known")
        kept.execute("DROP TABLE evaluation_helps")

    (asked,) = measured(office, "--way", "words")["trials"][0]["questions"]

    assert (asked["name"], asked["groups"], asked["partial"]) == (None, [], [])


def test_a_page_that_changed_leaves_its_question_out(office: Office) -> None:
    """The operational principle: one whose document no longer holds the words is told, not lost."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("judge", "What is a rollback?", "wiki:2", "queue", "--yes")
    office.site.write("1", "Invoices", "<p>We keep each invoice for nine years.</p>")
    office.run("refresh", "--yes")

    said = office.run("evaluate", "--way", "words", "--yes").out

    assert "over 1 questions" in said
    assert "Left out: question 1, as a document no longer holds the words that you gave." in said


def test_a_question_too_long_to_ask_is_not_judged(office: Office) -> None:
    """The action judge: one that no search takes would stop every trial."""
    office.run("refresh", "--yes")

    said = office.run("judge", "invoice " * 300, "wiki:1", TEN_YEARS, "--yes")

    assert said.status == 1
    assert "2000 characters at most" in said.aside
    assert office.run("questions").out == ""


def test_a_question_that_is_refused_is_kept(office: Office) -> None:
    """The action keep: somebody asked it, though of a person whom nobody knows."""
    assert office.run("ask", KEPT, "--who", "Nobody").status == 1

    assert KEPT in office.run("questions").out


def test_what_i_forget_leaves_my_questions(office: Office) -> None:
    """TakenOutIsKeptNowhere, and WhatItAnsweredIsNotTriedAgain: nor what came of it stays."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("evaluate", "--way", "words", "--yes")

    office.run("forget", "wiki:1", "--yes")

    assert "not judged" in office.run("questions").out
    assert not office.on_disk("ten years")
    assert "There is no question of which you said" in office.run("evaluate", "--yes").aside


def test_what_i_forget_during_a_trial_stays_forgotten(office: Office) -> None:
    """TakenOutIsKeptNowhere: also what was quoted before, and would be written down after."""
    office.site.write("3", "Leave", "<p>Whoever wants a holiday asks Kim.</p>")
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("judge", "Who grants a holiday?", "wiki:3", "asks Kim", "--yes")
    means = office.model.meaning

    def forgets(text: str) -> list[float]:
        if "holiday" in text:
            office.run("forget", "wiki:1", "--yes")
        return means(text)

    office.model.meaning = forgets
    said = office.run("evaluate", "--way", "both", "--yes").out

    assert "came, over 1 questions" in said
    assert not office.on_disk("ten years")


def test_i_am_told_that_the_texts_changed(office: Office) -> None:
    """The action compare: what one trial found may be there for the other alone."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("evaluate", "--way", "words", "--yes")
    again = ("evaluate", "--way", "both", "--against", "1", "--yes")
    alike = office.run(*again).out
    office.site.write("3", "Bills", "<p>Bills are kept in a drawer.</p>")
    office.run("refresh", "--yes")

    said = office.run(*again).out

    assert "to search" not in alike
    assert re.search(r"Trial 1 had 2 passages to search \(\w+\)\. Trial 3 had 3 passages", said)


def test_i_am_told_how_the_passages_tried_were_cut(office: Office) -> None:
    """The state, the way that was tried: a new version tries what an older one cut, till I refresh.

    So the trial says how the passages were cut that it searched, and not how new ones would be.
    """
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("evaluate", "--way", "words", "--yes")
    with contextlib.closing(sqlite3.connect(office.folder / "kb.sqlite")) as kept, kept:
        kept.execute("UPDATE search_passage SET cut_by = 'passages of an older version'")

    said = office.run("evaluate", "--way", "words", "--against", "1", "--yes").out

    assert "Trial 1 had paragraphs under their headings" in said
    assert "Trial 2 had passages of an older version." in said


def test_two_trials_are_compared_again_once_i_judged_otherwise(office: Office) -> None:
    """JudgingAgainChangesNoTrial: what I said last counts, and nothing is asked anew for it."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("evaluate", "--yes")
    asked = len(office.model.texts)
    before = office.run("compare", "1", "2").out
    office.run("judge", KEPT, "--nothing", "--yes")

    said = office.run("compare", "1", "2").out

    assert before.startswith("Trial 1, words: 0.000 of what you expected came")
    assert "\nTrial 2, both, by " in before
    assert "\nBetween trial 2 and trial 1: trial 2 gave 1.000 more" in before
    assert "\nBetween trial 2 and trial 1: no question that both asked." in said
    assert len(office.model.texts) == asked
    assert "Name two trials: 1 is one" in office.run("compare", "1", "1").aside
    assert "There is no trial 9; there is 1, words, on" in office.run("compare", "1", "9").aside


def test_a_cut_that_parts_an_answer_is_counted_against_it(office: Office) -> None:
    """The action try: a document that holds the words still is asked for, however it is cut."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    with office.opened() as run:
        run.search.put("wiki:1", "Invoices", [Part("We keep bills " * 80), Part(TEN_YEARS[5:])])

    said = office.run("evaluate", "--way", "words", "--yes").out

    assert "0.000 of what you expected came, over 1 questions" in said
    assert "Left out" not in said


def test_words_that_no_document_holds_are_refused(office: Office) -> None:
    """The action judge: a slip of my hand would make every trial wrong in silence."""
    office.run("refresh", "--yes")

    said = office.run("judge", KEPT, "wiki:1", "for ever", "--yes")

    assert "wiki:1 does not hold the words that you gave" in said.aside
    assert "There is no question 12" in office.run("judge", "12", "--nothing", "--yes").aside
    assert office.run("questions").out == ""
    assert "or --nothing" in office.run("judge", KEPT, "--yes").aside
    assert "or --nothing" in office.run("judge", KEPT, "wiki:1", "--yes").aside
    assert "no question of which you said" in office.run("evaluate", "--yes").aside


def test_words_are_judged_as_somebody_sees_them(office: Office) -> None:
    """The action judge: what is copied from a page may hold a sign that nobody sees there."""
    office.site.write("3", "Rota", "<p>Kim has the night\u00adshift.</p>")
    office.run("refresh", "--yes")

    said = office.run("judge", "Who is up?", "wiki:3", "Kim has the night\u00adshift", "--yes")

    assert said.status == 0, said.aside


def test_words_that_no_passage_gives_count_as_missed(office: Office) -> None:
    """The action try: how a text is cut belongs to the way, and to leave them out would hide it."""
    office.site.write("3", "Rota", "".join(f"<p>Day {day} is for Kim.</p>" for day in range(200)))
    office.run("refresh", "--yes")
    long = " ".join(f"Day {day} is for Kim." for day in range(150))

    said = office.run("judge", "Who is next?", "wiki:3", long, "--yes")

    assert said.status == 0
    assert "No passage of wiki:3 holds all the words" in said.aside
    tried = office.run("evaluate", "--way", "words", "--yes").out
    assert "0.000 of what you expected came, over 1 questions" in tried


def test_a_difference_that_adds_up_to_nothing_has_no_winner() -> None:
    """The operational principle: a third, three times, is no more than a whole."""
    assert "neither gave more" in str(trials([1 / 3, 1 / 3, 1 / 3], [0, 0, 1.0]))


def test_a_model_that_has_learnt_nothing_is_not_judged(office: Office) -> None:
    """A model that was pulled again has learnt nothing yet: to try it now would slander it."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.model.digest = "another-one-under-the-same-name"

    said = office.run("evaluate", "--way", "both", "--yes")

    assert said.status == 1
    assert re.search(r"qwen3-embedding:0.6b@another-one-\+\w+ has learnt nothing yet", said.aside)
    # Nor can a meaning be compared with those that are said in more numbers, or in fewer.
    office.run("refresh", "--yes")
    means = office.model.meaning
    office.model.meaning = lambda text: [*means(text), 1.0]
    assert "has learnt nothing yet" in office.run("evaluate", "--way", "both", "--yes").aside
    office.model.up = False
    assert "Trial" not in office.run("evaluate", "--way", "both", "--yes").out
    assert "Trial 1, words: 0.000 of what" in office.run("evaluate", "--yes").out


def test_a_file_of_questions_is_taken_in(office: Office) -> None:
    """A bank from before names a document by its own name, and says more than is needed."""
    office.run("refresh", "--yes")
    path = office.home / "golden.yaml"
    path.write_text(
        f"- {{id: a, question: '{KEPT}', groups: [x],"
        f" expected: ['1'], evidence: {{1: {TEN_YEARS}}}}}"
        "\n- {id: b, question: 'Who won?', expected: []}"
        "\n- {id: c, question: 'Where?', expected: ['77'], evidence: {'77': s3cr3t}}\n"
    )

    said = office.run("judge", "--file", str(path), "--yes")

    assert "2 questions taken in" in said.aside
    assert "Left out: question 3: The copy holds no document 77" in said.aside
    assert "s3cr3t" not in said.aside
    listed = office.run("questions").out
    assert f"wiki:1 says: {TEN_YEARS}" in listed
    assert "Who won?\n   nothing answers it" in listed


@pytest.mark.parametrize(
    ("written", "told"),
    [
        ("- question: s3cr3t\n  - x: [", "is not in YAML, from line 2 on"),
        ("question: s3cr3t", "is not a list of questions"),
        ("- s3cr3t", "question 1: it needs question, a text."),
        ("- {question: s3cr3t, expected: ['1']}", "question 1: it needs evidence, words for"),
        (
            "- {question: a, expected: ['1', '2'], evidence: {'1': b}}",
            "words for each of these refs",
        ),
        ("- {question: a, expected: ['1'], evidence: {'9': b}}", "words for each of these refs"),
        ("- !!int s3cr3t", "question 1: it needs question, a text"),
        ("- " + "[" * 5000, "is not in YAML"),
        ("- {question: s3cr3t, expected: [], evidence: {'1': x}}", "it needs evidence"),
        ("- {question: a, expected: ['1'], evidence: s3cr3t}", "it needs evidence"),
        ("- {question: a, expected: [], id: [s3cr3t]}", "it needs id, a line of 64 characters"),
        ("- {question: a, expected: [], id: '" + "s3cr3t" * 11 + "'}", "it needs id, a line"),
        ("- {question: a, expected: [], groups: s3cr3t}", "it needs groups, a list"),
        ("- {question: a, expected: [], partial: {s3cr3t: a}}", "it needs partial, a list"),
        ("- {question: a, expected: [], narrowed: s3cr3t}", "it needs narrowed, a table of"),
        ("- {question: a, expected: [], narrowed: {s3cr3t: b}}", "it needs narrowed, a table of"),
        ("- {question: a, expected: [], narrowed: {who: [s3cr3t]}}", "it needs narrowed, a table"),
        ("- {question: a, expected: [], narrowed: {having: {s3cr3t: b}}}", "it needs narrowed, a"),
        ("- {question: a, expected: [], narrowed: {who: b, role: s3cr3t}}", "it needs narrowed, a"),
    ],
)
def test_a_file_that_is_wrong_is_told_by_its_place(office: Office, written: str, told: str) -> None:
    """What stands in it is mine alone, and is never said back."""
    path = office.home / "golden.yaml"
    path.write_text(written)

    said = office.run("judge", "--file", str(path), "--yes")

    assert said.status == 1
    assert told in said.aside
    assert "s3cr3t" not in said.aside


DECIDED = "What did they decide?"


@pytest.fixture
def decided(office: Office) -> Office:
    """Give an office where Ada and Bo each decided something, which two agents asked about."""
    office.site.people["acc-2"] = "Bo Example"
    office.site.write("3", "Cheques", "<p>They decide to pay by cheque.</p>")
    office.site.write("4", "Cards", "<p>They decide to pay by card.</p>", authorId="acc-2")
    office.run("refresh", "--yes")
    office.run("ask", DECIDED, "--who", "Ada Example", "--since", "2026-10")
    office.call("ask", question=DECIDED, who="Bo Example", role="author")
    return office


def test_each_question_is_asked_again_where_it_was_asked(decided: Office) -> None:
    """KeptWithWhatItWasNarrowedTo: I say what is right for each, and a trial looks there alone."""
    listed = decided.run("questions").out
    assert f"1. {DECIDED}\n   narrowed to who Ada Example, since 2026-10\n   not judged" in listed
    assert f"2. {DECIDED}\n   narrowed to who Bo Example, role author\n   not judged" in listed
    decided.run("judge", "1", "wiki:3", "by cheque", "--yes")
    decided.run("judge", "2", "wiki:4", "by card", "--yes")
    # The words alone are of the question that is asked of all.
    decided.run("judge", DECIDED, "wiki:3", "by cheque", "wiki:4", "by card", "--yes")

    for way in ("words", "both"):
        figures = measured(decided, "--way", way)
        of_ada, of_bo, of_all = figures["trials"][0]["questions"]
        assert [one["narrowed"] for one in (of_ada, of_bo, of_all)] == [True, True, False]
        assert [one["expected"][0]["words"] for one in (of_ada, of_bo)] == [1, 1]
        by_ada, by_bo = (
            {ref for quote in one["quoted"] for ref in quote["refs_sha256"]}
            for one in (of_ada, of_bo)
        )
        assert by_ada
        assert by_bo
        assert not by_ada & by_bo
        assert not [one for one in ("Example", "author", '2026-10"') if one in str(figures)]


def test_the_order_of_a_limit_makes_no_other_question(office: Office) -> None:
    """The word question: the same words, narrowed alike, are one."""
    office.site.write("1", "Invoices", "<p>Each invoice.</p>", labels=["a", "b"])
    office.run("refresh", "--yes")
    for having in (["label=a", "label=b"], ["label=b", "label=a", "label=b"]):
        office.call("ask", question=KEPT, having=having, within=["wiki"])
    office.call("ask", question=KEPT, having=[], within=[])

    listed = office.run("questions").out

    assert listed.count(KEPT) == 2
    assert "narrowed to within wiki, having label=a, having label=b\n" in listed


def test_what_cannot_be_looked_for_is_left_out(office: Office) -> None:
    """WhatCannotBeLookedForIsLeftOut: until a source mentions them; and the others are asked."""
    office.run("refresh", "--yes")
    office.run("ask", KEPT, "--who", "Bo Example")
    office.run("ask", KEPT, "--in", "attic")
    told = office.run("judge", "1", "wiki:1", TEN_YEARS, "--yes").aside
    assert "Each trial leaves this question out: No source says that a person known as" in told
    assert office.run("judge", "2", "--nothing", "--yes").status == 0
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")

    said = office.run("evaluate", "--way", "words", "--yes").out

    left_out = (
        "Left out: question {}, as what it was narrowed to cannot be looked for in this copy."
    )
    assert "over 1 questions" in said
    assert left_out.format(1) in said
    assert left_out.format(2) in said
    office.site.people["acc-2"] = "Bo Example"
    office.site.write(
        "1", "Invoices", "<p>We keep each invoice for ten years.</p>", authorId="acc-2"
    )
    office.run("refresh", "--yes")
    said = office.run("evaluate", "--way", "words", "--yes").out
    assert "over 2 questions" in said
    assert left_out.format(1) not in said


@pytest.mark.parametrize(
    ("said", "why"),
    [
        (("--since", "soon"), "soon is no day, month nor year"),
        (("--having", "kind=memo"), "No text has the kind memo, but one of 1 others. There is"),
        (("--who", "Ada"), "There is Ada Example"),
    ],
)
def test_whatever_cannot_be_looked_for_is_told_with_what_can(
    decided: Office, said: tuple[str, str], why: str
) -> None:
    """WhatCannotBeLookedForIsLeftOut: a time or a fact as well; and I am told what will do."""
    decided.run("ask", KEPT, *said)
    decided.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")

    assert why in decided.run("judge", "3", "wiki:1", TEN_YEARS, "--yes").aside
    tried = decided.run("evaluate", "--way", "words", "--yes").out

    assert "over 1 questions" in tried
    assert "Left out: question 3, as what it was narrowed to cannot be looked for" in tried
    assert said[1] not in tried


def test_what_goes_during_a_trial_leaves_one_question_out(decided: Office) -> None:
    """The action try: the others are asked, and those of the next trial too."""
    decided.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    decided.run("judge", "2", "wiki:3", "by cheque", "--yes")
    means = decided.model.meaning

    def forgets(text: str) -> list[float]:
        decided.model.meaning = means
        decided.run("forget", "wiki:4", "--yes")
        return means(text)

    decided.model.meaning = forgets

    said = decided.run("evaluate", "--way", "both", "--way", "words", "--yes")

    assert said.status == 0, said.aside
    assert said.out.count("over 1 questions") == 2
    for trial in (1, 2):
        gone = f"Trial {trial} left out question 2: what it was narrowed to went meanwhile."
        assert gone in said.out


def test_a_trial_is_given_what_whoever_asked_was_given(decided: Office) -> None:
    """The operational principle: narrowed as it was, down to the places that the answer names."""
    # An answer about all of the copy would name this one, which nobody has read yet.
    decided.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    asked = decided.run("ask", DECIDED, "--in", "wiki/ENG", "--who", "Ada Example").out
    decided.run("judge", "3", "wiki:3", "by cheque", "--yes")

    (tried,) = measured(decided, "--way", "both")["trials"]

    assert tried["questions"][0]["characters"] == len(asked.removesuffix("\n"))


def test_words_outside_what_a_question_is_narrowed_to_count_as_missed(decided: Office) -> None:
    """The action judge: they are taken, since their document holds them, and I am told."""
    said = decided.run("judge", "1", "wiki:4", "by card", "--yes")

    assert said.status == 0
    assert (
        "narrowed to leaves out the words that you gave for wiki:4, so they count as" in said.aside
    )
    tried = decided.run("evaluate", "--way", "words", "--yes").out
    assert "0.000 of what you expected came, over 1 questions" in tried


def test_a_question_that_finds_nothing_stops_no_trial(decided: Office) -> None:
    """The action try: a limit that nothing fits says nothing of what the model has learnt."""
    decided.site.write("5", "Odd", "<p>There is no text holds these words.</p>")
    decided.run("refresh", "--yes")
    decided.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    decided.run("ask", KEPT, "--until", "2001")
    decided.run("judge", "4", "--nothing", "--yes")

    (tried,) = measured(decided, "--way", "both")["trials"]

    assert tried["questions"][1]["found"] == 0
    assert "1 passages of which the model had not said the meaning" in tried["tuned"]


def test_a_file_says_what_a_question_is_narrowed_to(decided: Office) -> None:
    """The action judge, by a file: its words, with what it is narrowed to, say which it is."""
    bank = decided.home / "bank.yaml"
    bank.write_text(
        f"- {{question: '{DECIDED}', narrowed: {{role: author, who: Bo Example}},"
        " expected: ['4'], evidence: {'4': by card}}\n"
        f"- {{question: '{DECIDED}', narrowed: {{within: wiki}}, expected: []}}\n"
        f"- {{question: '{DECIDED}', expected: []}}\n"
    )

    assert "3 questions taken in" in decided.run("judge", "--file", str(bank), "--yes").aside

    with decided.opened() as run:
        assert [one.expected for one in run.evaluation.questions()] == [
            None,
            (("wiki:4", "by card"),),
            (),
            (),
        ]


# How the table of questions stood before each was kept with what it was narrowed to.
BEFORE = """
PRAGMA foreign_keys = OFF;
CREATE TABLE before AS SELECT number, words, judged FROM evaluation_question;
DROP TABLE evaluation_question;
CREATE TABLE evaluation_question (
    number INTEGER PRIMARY KEY, words TEXT NOT NULL UNIQUE, judged INTEGER NOT NULL DEFAULT 0
) STRICT;
INSERT INTO evaluation_question SELECT * FROM before;
DROP TABLE before;
"""


def test_a_copy_from_before_loses_nothing(office: Office) -> None:
    """QuestionsAreKeptForGood: what I judged, and each trial, stand in the same copy as before."""
    office.run("refresh", "--yes")
    bank = office.home / "bank.yaml"
    bank.write_text(BANK)
    office.run("judge", "--file", str(bank), "--yes")
    office.run("ask", "Who else?")
    office.run("evaluate", "--way", "both", "--yes")
    listed, judged = office.run("questions").out, office.run("questions", "--yaml").out
    path = office.folder / "kb.sqlite"
    with contextlib.closing(sqlite3.connect(path)) as kept:
        kept.executescript(BEFORE)

    # An agent's server and others may be the first to open it, all at once.
    def asks(number: int) -> int:
        return office.run("ask", KEPT, "--until", str(2001 + number)).status

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(asks, range(8))) == {0}

    now = office.run("questions").out
    assert now.startswith(listed)
    assert now.count(KEPT) == 9
    assert office.run("questions", "--yaml").out.startswith(judged.rstrip())
    with contextlib.closing(sqlite3.connect(path)) as kept:
        assert kept.execute("PRAGMA foreign_key_check").fetchall() == []
        assert kept.execute("PRAGMA user_version").fetchone() == (2,)
    assert "trial 2 gave" in office.run("evaluate", "--way", "words", "--against", "1", "--yes").out
