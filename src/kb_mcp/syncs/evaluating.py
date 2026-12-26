"""Evaluating: my own questions are asked in several ways, and it is said which gives more."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

from kb_mcp import evaluation
from kb_mcp.answer import ROOM, Answer
from kb_mcp.copy import seen
from kb_mcp.evaluation import Comparison, UnheldError, see_held
from kb_mcp.search import TUNED, Limits, see_askable
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking
from kb_mcp.world import judgements

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from kb_mcp.evaluation import Came, Question, Trial
    from kb_mcp.syncs import Run

# The ways that can be tried, and which of its two ways of finding a search then takes.
WAYS = {"words": (True, False), "meaning": (False, True), "both": (True, True)}
# Those that are tried where I name none.
USUAL = ("words", "both")
# The limits that are tried, none first. Meanings lie closer together than words do: a small share
# of the best one would leave nothing out.
WORDS_TRIED = tuple(tenth / 10 for tenth in range(10))
MEANING_TRIED = (0, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.975)


# The number of the form of the figures: `docs/reference/evaluation-figures.md` gives the form.
FIGURES = 1


@dataclass(frozen=True, slots=True)
class Tried:
    """A trial, what else is said of it, and its figures: numbers and refs, and nobody's words."""

    trial: Trial
    more: tuple[object, ...]
    figures: dict[str, object]


def judge(run: Run, question: str, expected: Sequence[tuple[str, str]]) -> list[str]:
    """Keep what answers a question, once each document was seen to hold the words.

    Give what should be known of these words: that no passage holds them.
    """
    see_askable(question)
    with run.together():
        found = [(run.copy.open(said).document, seen.words(words)) for said, words in expected]
        notes = [
            see_held(document.ref, words, document.text, run.search.passages(document.ref))
            for document, words in found
        ]
        number = run.evaluation.keep(question)
        run.evaluation.judge(number, [(document.ref, words) for document, words in found])
    return list(filter(None, notes))


def take_in(run: Run, one: object, before: set[tuple[str, str | None]]) -> list[str]:
    """Keep what a file of mine says of one question, and judge the question by it.

    Where it cannot be judged so, that is refused, and each trial says that it was left out, unless
    I judged it earlier. `before` holds the ids and the words that the file has given so far.
    """
    question, name, groups, helps = judgements.question(one)
    see_askable(question)
    its_own = {("id", name), ("question", question)} - {("id", None)}
    if its_own & before:
        message = (
            "An earlier question of this file has the same id or the same words. Give this one its"
            " own, or take it out of the file."
        )
        raise RefusedError(message)
    before |= its_own
    notes, known = [], []
    for said in helps:
        try:
            known.append(run.copy.ref(said))
        except RefusedError:
            notes.append(f"{said}, which helps in part, is not in the copy.")
    with run.together():
        number = run.evaluation.keep(question)
        run.evaluation.know(number, name, groups, known)
    # The refusal itself is told now, and not kept: it may name a site.
    why = "your file does not say what answers it"
    try:
        answers = judgements.expected(one)
        why = "the copy does not know a document that your file names"
        return notes + judge(run, question, answers)
    except RefusedError as error:
        if isinstance(error, UnheldError):
            why = "a document does not hold the words that your file gives"
        with run.together():
            run.evaluation.leave_out(number, why)
        asked = next(one for one in run.evaluation.questions() if one.number == number)
        if asked.expected is not None:
            message = f"{error} What you judged of it before still counts."
            raise RefusedError(message) from None
        raise


def evaluate(run: Run, ways: Sequence[str]) -> tuple[Iterator[Tried], list[tuple[Question, str]]]:
    """Ask each question that I judged in each way, and give those left out, each with why.

    Each trial comes as it ends, with the limits that would have shortened its answers.
    """
    asked, left_out = run.evaluation.to_ask(lambda ref: run.copy.open(ref).document.text)
    return (_try(run, way, asked) for way in ways), left_out


def figures(
    program: str, tried: Sequence[Tried], left_out: Sequence[tuple[Question, str]]
) -> dict[str, object]:
    """Give all that was measured, for a file that says by itself what was tried."""
    return {
        "format": FIGURES,
        "program": program,
        "trials": [one.figures for one in tried],
        "left_out": [
            {"number": one.number, "name": one.name, "groups": one.groups, "why": why}
            for one, why in left_out
        ],
    }


def compare(run: Run, number: int, others: Sequence[int]) -> list[Comparison]:
    """Compare one trial with others, all by what I said last: I may judge while they are tried."""
    with run.still():
        one = run.evaluation.trial(number)
        return [Comparison(one, run.evaluation.trial(other)) for other in others if other != number]


def _try(run: Run, way: str, asked: Sequence[Question]) -> Tried:
    """Ask in one way, and keep of each golden question what the first answer to it quotes.

    What was found is quoted again within other limits, and kept nowhere.
    """
    by_words, by_meaning = WAYS[way]
    tried = [
        Limits(words, meaning)
        for words in (WORDS_TRIED if by_words else (0,))
        for meaning in (MEANING_TRIED if by_meaning else (0,))
    ]
    chosen, not_learnt = way, 0
    came: dict[int, Came] = {}
    within: dict[Limits, list[Came]] = {limits: [] for limits in tried}
    measured, for_nothing = [], []
    for number, question in enumerate(asked, 1):
        begun = run.machine.clock()
        meaning = asking.meaning(run, question.words) if by_meaning else None
        meant = run.machine.clock()
        with asking.begun(run) as answer:
            all_found = run.search.ask(question.words if by_words else "", meaning)
            found = all_found.limited(run.limits)
            opened = cache(run.copy.open)
            asking.quote(answer, found, opened)
            written = asking.told(answer, found)
            ended = run.machine.clock()
            quoted = _came(answer)
            if question.golden:
                came[question.number] = quoted
                for limits in tried:
                    again = Answer(())
                    asking.quote(again, all_found.limited(limits), opened)
                    within[limits].append(_came(again))
            else:
                for_nothing.append(sum(len(words) for _, words in quoted))
        passages = [
            ([one.ref for one in (each, *each.also)], each.words) for each in found.passages
        ]
        measured.append(
            question.placed(passages, quoted)
            | {
                "characters": len(written),
                "model_s": round(meant - begun, 4),
                "search_s": round(ended - meant, 4),
            }
        )
        if meaning:
            if not any(one.by_meaning for one in found.passages):
                message = f"{meaning.made_by} has learnt nothing yet: run `kb-mcp refresh` first."
                raise RefusedError(message)
            chosen, not_learnt = f"{way}, by {meaning.made_by}", found.not_learnt
        if number % 10 == 0:
            run.tell(f"{way}: {number} of {len(asked)} questions asked")
    golden = [question for question in asked if question.golden]
    shorter = evaluation.shorter({str(one): quoted for one, quoted in within.items()}, golden)
    # What was forgotten meanwhile is written and taken out again: no byte of it may stay.
    with run.for_good():
        tuned = (
            *run.search.stock(),
            *TUNED,
            f"{ROOM} characters to an answer",
            *([f"limits {run.limits}"] if run.limits != Limits() else []),
            f"{not_learnt} passages of which the model had not said the meaning",
        )
        trial = run.evaluation.tried(chosen, tuned, run.machine.now(), came, run.copy.has)
    return Tried(
        trial,
        (*evaluation.for_nothing(trial, for_nothing), *shorter),
        {
            "number": trial.number,
            "chosen": trial.chosen,
            "tuned": trial.tuned,
            "at": moments.written(trial.at),
            "questions": measured,
        },
    )


def _came(answer: Answer) -> Came:
    """Give what an answer quotes: some words each time, and the refs that hold them."""
    return [([one.ref for one in (item, *item.also)], item.words) for item in answer.quoted]
