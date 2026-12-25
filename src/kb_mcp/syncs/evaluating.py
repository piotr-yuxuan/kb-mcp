"""Evaluating: my own questions are asked in several ways, and it is said which gives more."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.answer import ROOM, Answer
from kb_mcp.evaluation import Comparison, holds
from kb_mcp.search import TUNED
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking

if TYPE_CHECKING:
    from collections.abc import Sequence

    from kb_mcp.evaluation import Question, Trial
    from kb_mcp.syncs import Run

# The ways that can be tried, and which of its two ways of finding a search then takes.
WAYS = {"words": (True, False), "meaning": (False, True), "both": (True, True)}


def judge(run: Run, question: str, expected: Sequence[tuple[str, str]]) -> None:
    """Keep what answers a question, once each document was seen to hold the words."""
    with run.together():
        found = [(run.copy.open(said).document, words) for said, words in expected]
        for document, words in found:
            if not holds(document.text, words):
                message = f"{document.ref} does not hold the words that you gave for it."
                raise RefusedError(message)
            # No search gives more than a passage.
            if not any(holds(one, words) for one in run.search.passages(document.ref)):
                message = (
                    f"No passage of {document.ref} holds all the words that you gave for it, so"
                    " none could ever answer: give fewer of them."
                )
                raise RefusedError(message)
        number = run.evaluation.keep(question)
        run.evaluation.judge(number, [(document.ref, words) for document, words in found])


def evaluate(run: Run, ways: Sequence[str]) -> tuple[list[Trial], list[Question]]:
    """Ask every golden question in each way, and give the trials and what was left out."""
    golden = [question for question in run.evaluation.questions() if question.golden]
    asked = [
        question
        for question in golden
        if all(holds(run.copy.open(ref).document.text, words) for ref, words in question.expected)
    ]
    if not asked:
        message = (
            "There is no question of which you said what answers it, in words that its document"
            " still holds: see `kb-mcp questions`, then `kb-mcp judge`."
        )
        raise RefusedError(message)
    left_out = [question for question in golden if question not in asked]
    return [_try(run, way, asked) for way in ways], left_out


def compare(one: Trial, others: Sequence[Trial]) -> list[Comparison]:
    """Compare one trial with each of the others."""
    return [Comparison(one, other) for other in others if other.number != one.number]


def _try(run: Run, way: str, asked: Sequence[Question]) -> Trial:
    """Ask in one way, and keep of each question what the first answer to it quotes."""
    by_words, by_meaning = WAYS[way]
    chosen = way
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
            chosen = f"{way}, by {meaning.made_by}"
            if found.not_learnt:
                chosen += f", which does not know what {found.not_learnt} passages mean"
        came[question.number] = [
            ([one.ref for one in (item, *item.also)], item.words) for item in answer.quoted
        ]
        if number % 10 == 0:
            run.tell(f"{way}: {number} of {len(asked)} questions asked")
    with run.together():
        tuned = (*TUNED, f"{ROOM} characters to an answer", run.search.texts())
        return run.evaluation.tried(chosen, tuned, run.machine.now(), came)
