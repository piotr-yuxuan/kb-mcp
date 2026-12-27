"""Evaluating: my own questions are asked in several ways, and it is said which gives more."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from kb_mcp import evaluation
from kb_mcp.answer import ROOM
from kb_mcp.copy import seen
from kb_mcp.evaluation import Comparison, UnheldError, see_held
from kb_mcp.search import TUNED, see_askable
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking
from kb_mcp.syncs.asking import Narrowed
from kb_mcp.world import judgements

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from kb_mcp.evaluation import Came, Question, Trial
    from kb_mcp.search import Meaning
    from kb_mcp.syncs import Run

# The ways that can be tried, and which of its two ways of finding a search then takes.
WAYS = {"words": (True, False), "meaning": (False, True), "both": (True, True)}
# Those that are tried where I name none.
USUAL = ("words", "both")

# The number of the form of the figures: `docs/reference/evaluation-figures.md` gives the form.
FIGURES = 1


@dataclass(frozen=True, slots=True)
class Tried:
    """A trial, what else is said of it, and its figures: numbers and refs, and nobody's words."""

    trial: Trial
    more: Sequence[str]
    figures: dict[str, object]


def judge(
    run: Run, question: str, narrowed: Narrowed, expected: Sequence[tuple[str, str]]
) -> list[str]:
    """Keep what answers a question, once each document was seen to hold the words.

    Give what should be known of it: that no passage holds these words, or that what the question
    is narrowed to leaves them out, or cannot be looked for.
    """
    see_askable(question)
    with run.together():
        narrowing, notes = None, []
        try:
            narrowing, _ = asking.narrow(run, narrowed)
        except RefusedError as error:
            notes.append(f"Each trial leaves this question out: {error}")
        found = [(run.copy.open(said).document, seen.words(words)) for said, words in expected]
        notes += [
            see_held(
                document.ref,
                words,
                document.text,
                run.search.passages(document.ref),
                run.search.passages(document.ref, narrowing),
            )
            for document, words in found
        ]
        number = run.evaluation.keep(question, narrowed.written())
        run.evaluation.judge(number, [(document.ref, words) for document, words in found])
    return list(filter(None, notes))


def take_in(run: Run, one: object, before: set[tuple[str | None, ...]]) -> list[str]:
    """Keep what a file of mine says of one question, and judge the question by it.

    Where it cannot be judged so, that is refused, and each trial says that it was left out, unless
    I judged it earlier. `before` holds the ids and the questions that the file has given so far.
    """
    given = judgements.question(one)
    narrowed = Narrowed.of(given.narrowed)
    see_askable(given.words)
    its_own = {("id", given.name or None), ("question", given.words, narrowed.written())}
    its_own -= {("id", None)}
    if its_own & before:
        message = (
            "An earlier question of this file has the same id, or the same words, narrowed alike."
            " Give this one its own, or take it out of the file."
        )
        raise RefusedError(message)
    before |= its_own
    notes, known = [], []
    for said in given.helps or ():
        try:
            known.append(run.copy.ref(said))
        except RefusedError:
            notes.append(f"{said}, which helps in part, is not in the copy.")
    with run.together():
        number = run.evaluation.keep(given.words, narrowed.written())
        run.evaluation.know(
            number, given.name, given.groups, None if given.helps is None else known
        )
    # The refusal itself is told now, and not kept: it may name a site.
    why = "your file does not say what answers it"
    try:
        answers = judgements.expected(one)
        if answers is None:
            return [*notes, "the file does not say yet what answers it."]
        why = "the copy does not know a document that your file names"
        return notes + judge(run, given.words, narrowed, answers)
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


def written(run: Run) -> str:
    """Write every question that was asked, and what I said of it, as a file to take in."""
    return judgements.written(
        (
            judgements.Filed(
                words=one.words,
                narrowed=Narrowed.read(one.narrowed).said(),
                name=one.name,
                groups=one.groups,
                helps=one.helps,
            ),
            one.expected,
        )
        for one in run.evaluation.questions()
    )


def evaluate(run: Run, ways: Sequence[str]) -> tuple[Iterator[Tried], list[tuple[Question, str]]]:
    """Ask each question that I judged in each way, and give those left out, each with why.

    Each trial comes as it ends.
    """

    def can_narrow(narrowed: str) -> bool:
        try:
            asking.narrow(run, Narrowed.read(narrowed))
        except RefusedError:
            return False
        return True

    asked, left_out = run.evaluation.to_ask(
        lambda ref: run.copy.open(ref).document.text, can_narrow
    )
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
    """Ask in one way, and keep of each golden question what the first answer to it quotes."""
    by_words, by_meaning = WAYS[way]
    known: Meaning | None = None
    came: dict[int, Came] = {}
    measured, for_nothing, gone = [], [], []
    for number, question in enumerate(asked, 1):
        begun = run.machine.clock()
        meaning = asking.meaning(run, question.words) if by_meaning else None
        meant = run.machine.clock()
        if meaning and not (known and known.made_by == meaning.made_by):
            known = meaning
            if not run.search.learnt(known)[0]:
                message = f"{known.made_by} has learnt nothing yet: run `kb-mcp refresh` first."
                raise RefusedError(message)
        narrowed = Narrowed.read(question.narrowed)
        try:
            with asking.begun(run, narrowed.within) as answer:
                narrowing, notes = asking.narrow(run, narrowed)
                found = run.search.ask(question.words if by_words else "", meaning, narrowing)
                asking.quote(run, answer, found)
                written = asking.told(answer, found, notes)
                ended = run.machine.clock()
                quoted = [
                    ([one.ref for one in (item, *item.also)], item.words) for item in answer.quoted
                ]
        except RefusedError:
            # It could be looked for when the trials began: a refresh, or I, took it out since.
            gone.append(question)
            continue
        if question.golden:
            came[question.number] = quoted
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
        if number % 10 == 0:
            run.tell(f"{way}: {number} of {len(asked)} questions asked")
    # What was forgotten meanwhile is written and taken out again: no byte of it may stay.
    with run.for_good():
        not_learnt = run.search.learnt(known)[1] if known else 0
        chosen = f"{way}, by {known.made_by}" if known else way
        tuned = (
            *run.search.stock(),
            *TUNED,
            f"{ROOM} characters to an answer, each document introduced once",
            f"{not_learnt} passages of which the model had not said the meaning",
        )
        trial = run.evaluation.tried(chosen, tuned, run.machine.now(), came, run.copy.has)
    return Tried(
        trial,
        [
            *evaluation.for_nothing(trial, for_nothing),
            *(
                f"Trial {trial.number} left out question {one}: what it was narrowed to went"
                " meanwhile."
                for one in gone
            ),
        ],
        {
            "number": trial.number,
            "chosen": trial.chosen,
            "tuned": trial.tuned,
            "at": moments.written(trial.at),
            "questions": measured,
        },
    )
