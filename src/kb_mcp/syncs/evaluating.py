"""Evaluating: my own questions are asked in several ways, and it is said which gives more."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.answer import ROOM, Answer
from kb_mcp.copy import seen
from kb_mcp.evaluation import Comparison, see_held
from kb_mcp.search import TUNED, see_askable
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from kb_mcp.evaluation import Question, Trial
    from kb_mcp.syncs import Run

# The ways that can be tried, and which of its two ways of finding a search then takes.
WAYS = {"words": (True, False), "meaning": (False, True), "both": (True, True)}
# Those that are tried where I name none.
USUAL = ("words", "both")


def judge(run: Run, question: str, expected: Sequence[tuple[str, str]]) -> None:
    """Keep what answers a question, once each document was seen to hold the words."""
    see_askable(question)
    with run.together():
        found = [(run.copy.open(said).document, seen.words(words)) for said, words in expected]
        for document, words in found:
            see_held(document.ref, words, document.text, run.search.passages(document.ref))
        number = run.evaluation.keep(question)
        run.evaluation.judge(number, [(document.ref, words) for document, words in found])


def evaluate(run: Run, ways: Sequence[str]) -> tuple[Iterator[Trial], list[Question]]:
    """Ask each golden question in each way: give each trial as it ends, and what was left out."""
    asked, left_out = run.evaluation.to_ask(lambda ref: run.copy.open(ref).document.text)
    return (_try(run, way, asked) for way in ways), left_out


def compare(run: Run, number: int, others: Sequence[int]) -> list[Comparison]:
    """Compare one trial with others, all by what I said last: I may judge while they are tried."""
    with run.still():
        one = run.evaluation.trial(number)
        return [Comparison(one, run.evaluation.trial(other)) for other in others if other != number]


def _try(run: Run, way: str, asked: Sequence[Question]) -> Trial:
    """Ask in one way, and keep of each question what the first answer to it quotes."""
    by_words, by_meaning = WAYS[way]
    chosen, not_learnt = way, 0
    came = {}
    for number, question in enumerate(asked, 1):
        meaning = asking.meaning(run, question.words) if by_meaning else None
        answer = Answer(())
        with run.still():
            found = asking.quote(run, answer, question.words if by_words else "", meaning)
        if meaning:
            if not any(one.by_meaning for one in found.passages):
                message = f"{meaning.made_by} has learnt nothing yet: run `kb-mcp refresh` first."
                raise RefusedError(message)
            chosen, not_learnt = f"{way}, by {meaning.made_by}", found.not_learnt
        came[question.number] = [
            ([one.ref for one in (item, *item.also)], item.words) for item in answer.quoted
        ]
        if number % 10 == 0:
            run.tell(f"{way}: {number} of {len(asked)} questions asked")
    # What was forgotten meanwhile is written and taken out again: no byte of it may stay.
    with run.for_good():
        tuned = (
            *run.search.stock(),
            *TUNED,
            f"{ROOM} characters to an answer",
            f"{not_learnt} passages of which the model had not said the meaning",
        )
        return run.evaluation.tried(chosen, tuned, run.machine.now(), came, run.copy.has)
