"""What Evaluation claims, by its interface and by the commands that I type."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from kb_mcp.evaluation import Comparison, Evaluation, Question, Trial, holds, shorter
from kb_mcp.search import Part
from kb_mcp.shared.refused import RefusedError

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

    assert [one["shares"] for one in json.loads(figures.read_text())] == [{"1": 0.0}, {"1": 1.0}]
    for told in (said.out, said.aside, figures.read_text()):
        assert "bills" not in told
        assert "invoice" not in told


def test_a_page_that_changed_leaves_its_question_out(office: Office) -> None:
    """The operational principle: one whose document no longer holds the words is told, not lost."""
    office.run("refresh", "--yes")
    office.run("judge", KEPT, "wiki:1", TEN_YEARS, "--yes")
    office.run("judge", "What is a rollback?", "wiki:2", "queue", "--yes")
    office.site.write("1", "Invoices", "<p>We keep each invoice for nine years.</p>")
    office.run("refresh", "--yes")

    said = office.run("evaluate", "--way", "words", "--yes").out

    assert "over 1 questions" in said
    assert "Left out, as their documents no longer hold your words: 1." in said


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


def test_limits_are_measured_on_questions_that_did_not_choose_them() -> None:
    """The action shorten: what was chosen on some questions is told as it does on the others."""
    asked = [Question(number, "Who pays?", (("wiki:1", "Ada pays"),)) for number in range(40)]
    answer, long = (["wiki:1"], "Ada pays"), (["wiki:2"], "x" * 992)
    came = {
        "0 0": [[answer, long]] * 40,
        # It loses nothing to the questions that choose, and all to half of the others.
        "0.5 0": [[answer], [answer], [answer], [long]] * 10,
        # It is the shortest, and loses more than I would accept.
        "0.9 0": [[]] * 40,
    }

    told = shorter(came, asked)

    assert [(one.limits, one.share, one.quoted) for one in told] == [
        ("0 0", 1.0, 1000),
        ("0.5 0", 0.5, 500),
    ]
    assert str(told[1]).startswith("Limits 0.5 0: 0.500 of what you expected came, over 20 quest")
    assert shorter({name: some[:19] for name, some in came.items()}, asked[:19]) == []


def test_i_am_told_what_shorter_answers_would_lose(office: Office) -> None:
    """The action shorten: each question is asked once, and what I set decides the trial alone."""
    for number in range(20):
        office.site.write(f"{number + 10}", f"Rota {number}", f"<p>Kim has week {number}.</p>")
    office.run("refresh", "--yes")
    for number in range(20):
        asks = (
            "judge",
            f"Who has week {number}?",
            f"wiki:{number + 10}",
            f"week {number}",
            "--yes",
        )
        assert office.run(*asks).status == 0
    asked = len(office.model.texts)

    said = office.run("evaluate", "--way", "both", "--yes").out
    assert len(office.model.texts) == asked + 20
    limits = re.findall(
        r"^Limits (\S+ \S+): (\S+) of .* over 10 .* quoted (\d+) ch", said, re.MULTILINE
    )
    assert limits[0][:2] == ("0 0", "1.000")
    assert int(limits[1][2]) < int(limits[0][2])

    office.environ["KB_MCP_LIMITS"] = limits[1][0]
    again = office.run("evaluate", "--way", "both", "--against", "1", "--yes").out
    assert f"Trial 2 had limits {limits[1][0]}." in again
    assert "Limits 0 0: 1.000" in again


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


def test_words_that_no_passage_could_give_are_refused(office: Office) -> None:
    """The purpose: a question that no way of searching could answer tells nothing of any."""
    office.site.write("3", "Rota", "".join(f"<p>Day {day} is for Kim.</p>" for day in range(200)))
    office.run("refresh", "--yes")
    long = " ".join(f"Day {day} is for Kim." for day in range(150))

    said = office.run("judge", "Who is next?", "wiki:3", long, "--yes")

    assert "No passage of wiki:3 holds all the words" in said.aside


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

    assert "2 questions judged" in said.aside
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
        ("- s3cr3t", "question 1: it needs question, a text; expected, a list"),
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
