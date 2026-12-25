"""Evaluating: my own questions are asked in several ways, and it is said which gives more."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from kb_mcp import evaluation
from kb_mcp.answer import ROOM, Answer
from kb_mcp.copy import seen
from kb_mcp.evaluation import Comparison, see_held
from kb_mcp.search import TUNED, Limits, see_askable
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from kb_mcp.copy import Held
    from kb_mcp.evaluation import Came, Question, Shorter, Trial
    from kb_mcp.search import Found
    from kb_mcp.syncs import Run

# The ways that can be tried, and which of its two ways of finding a search then takes.
WAYS = {"words": (True, False), "meaning": (False, True), "both": (True, True)}
# Those that are tried where I name none.
USUAL = ("words", "both")
# The limits that are tried, none first. Meanings lie closer together than words do: a small share
# of the best one would leave nothing out.
WORDS_TRIED = tuple(tenth / 10 for tenth in range(10))
MEANING_TRIED = (0, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.975)


def judge(run: Run, question: str, expected: Sequence[tuple[str, str]]) -> None:
    """Keep what answers a question, once each document was seen to hold the words."""
    see_askable(question)
    with run.together():
        found = [(run.copy.open(said).document, seen.words(words)) for said, words in expected]
        for document, words in found:
            see_held(document.ref, words, document.text, run.search.passages(document.ref))
        number = run.evaluation.keep(question)
        run.evaluation.judge(number, [(document.ref, words) for document, words in found])


def evaluate(
    run: Run, ways: Sequence[str]
) -> tuple[Iterator[tuple[Trial, list[Shorter]]], list[Question]]:
    """Ask each golden question in each way, and give what was left out.

    Each trial comes as it ends, with the limits that would have shortened its answers.
    """
    asked, left_out = run.evaluation.to_ask(lambda ref: run.copy.open(ref).document.text)
    return (_try(run, way, asked) for way in ways), left_out


def compare(run: Run, number: int, others: Sequence[int]) -> list[Comparison]:
    """Compare one trial with others, all by what I said last: I may judge while they are tried."""
    with run.still():
        one = run.evaluation.trial(number)
        return [Comparison(one, run.evaluation.trial(other)) for other in others if other != number]


def _try(run: Run, way: str, asked: Sequence[Question]) -> tuple[Trial, list[Shorter]]:
    """Ask in one way, and keep of each question what the first answer to it quotes.

    What was found is quoted again within other limits, and kept nowhere.
    """
    by_words, by_meaning = WAYS[way]
    tried = [
        Limits(words, meaning)
        for words in (WORDS_TRIED if by_words else (0,))
        for meaning in (MEANING_TRIED if by_meaning else (0,))
    ]
    chosen, not_learnt = way, 0
    came = []
    within: dict[Limits, list[Came]] = {limits: [] for limits in tried}
    for number, question in enumerate(asked, 1):
        meaning = asking.meaning(run, question.words) if by_meaning else None
        with run.still():
            found = run.search.ask(question.words if by_words else "", meaning)
            opened = cache(run.copy.open)
            came.append(_came(found.limited(run.limits), opened))
            for limits in tried:
                within[limits].append(_came(found.limited(limits), opened))
        if meaning:
            if not any(one.by_meaning for one in found.passages):
                message = f"{meaning.made_by} has learnt nothing yet: run `kb-mcp refresh` first."
                raise RefusedError(message)
            chosen, not_learnt = f"{way}, by {meaning.made_by}", found.not_learnt
        if number % 10 == 0:
            run.tell(f"{way}: {number} of {len(asked)} questions asked")
    shorter = evaluation.shorter({str(one): quoted for one, quoted in within.items()}, asked)
    # What was forgotten meanwhile is written and taken out again: no byte of it may stay.
    with run.for_good():
        tuned = (
            *run.search.stock(),
            *TUNED,
            f"{ROOM} characters to an answer",
            *([f"limits {run.limits}"] if run.limits != Limits() else []),
            f"{not_learnt} passages of which the model had not said the meaning",
        )
        by_number = {question.number: one for question, one in zip(asked, came, strict=True)}
        trial = run.evaluation.tried(chosen, tuned, run.machine.now(), by_number, run.copy.has)
    return trial, shorter


def _came(found: Found, opened: Callable[[str], Held]) -> Came:
    """Give what a first answer quotes: some words each time, and the refs that hold them."""
    answer = Answer(())
    asking.quote(answer, found, opened)
    return [([one.ref for one in (item, *item.also)], item.words) for item in answer.quoted]
