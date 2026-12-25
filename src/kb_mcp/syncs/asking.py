"""Asking: what the copy holds is quoted in an answer."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from kb_mcp.answer import Answer, Item, marked
from kb_mcp.search import Meaning, Narrowing
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from kb_mcp.copy import Held
    from kb_mcp.search import Found
    from kb_mcp.syncs import Run


@dataclass(frozen=True, slots=True)
class Question:
    """A question, and what I narrow it to: places, somebody, in one role, a time, a fact."""

    words: str
    within: Sequence[str] = ()
    who: str = ""
    role: str = ""
    since: str = ""
    until: str = ""
    having: Sequence[str] = ()
    skip: int = 0


def ask(run: Run, question: Question) -> str:
    """Quote the passages that answer a question, the best first, but for the first few."""
    known, notes = None, []
    try:
        known = meaning(run, question.words)
    except RefusedError as error:
        notes.append(f"Only passages that share words with the question were looked for: {error}")
    with run.still():
        answer = _begin(run, question.within, question.skip)
        narrowing, open_names = _narrow(run, question, answer.places)
        found = quote(run, answer, question.words, known, narrowing)
    run.evaluation.keep(question.words)
    notes += open_names
    if found.not_learnt:
        notes.append(
            f"{found.not_learnt} passages were looked for by their words alone: what they mean"
            " is not known, which `kb-mcp refresh` learns as far as the model can say it."
        )
    return answer.give(
        notes,
        more=f"Ask again with skip {question.skip + len(answer.quoted)}.",
        beyond="A search goes no deeper than this: ask something narrower." if found.cut else "",
    )


def meaning(run: Run, question: str) -> Meaning:
    """Have the model say what a question means, as far as I let its words go to the server."""
    run.consent.ask(run.model.server, run.model.hands_on_to)
    return Meaning(run.model.made_by(), run.model.meaning_of_question(question))


def quote(
    run: Run,
    answer: Answer,
    question: str,
    known: Meaning | None,
    narrowing: Narrowing | None = None,
) -> Found:
    """Search, and quote what is found, the best first, until the answer is full."""
    found = run.search.ask(question, known, narrowing)
    for passage in found.passages[answer.already :]:
        item = _item(run.copy.open(passage.text), passage.words, passage.heading, passage.start)
        answer.quote(replace(item, also=passage.also))
        if answer.over:
            break
    return found


def refused(error: RefusedError) -> str:
    """Say to an agent why something cannot be done; the words of others are marked there too."""
    return "\n".join(filter(None, (error.message, error.among and marked("\n".join(error.among)))))


def read(run: Run, ref: str, start: int = 0) -> str:
    """Quote a whole document, from the character where the answer before this one stopped."""
    with run.still():
        held = run.copy.open(ref)
    answer = Answer((ref,), already=min(start, 1))
    text = held.document.text[start:]
    if text or not start:
        start += answer.quote(_item(held, text, start=start))
    return answer.give(more=f"Read {held.document.ref} again with start {start}.")


def browse(run: Run, place: str, skip: int = 0) -> str:
    """Name what stands at the top of a scope, or right below a document."""
    below = ":" in place
    with run.still():
        scope = run.copy.open(place).scope if below else run.copy.scope(place)
        listed = run.copy.list(place if below else scope)
        answer = _begin(run, (str(scope),), skip, place)
    for one in listed[skip:]:
        kind = f"{one.kind}, {one.below} below" if one.below else one.kind
        answer.quote(Item(one.ref, one.title, "", one.as_of, one.gone, (kind,)))
    return answer.give(more=f"Ask again with skip {skip + len(answer.quoted)}.")


def status(run: Run) -> str:
    """Say how old each scope is, and what a refresh would still have to do."""
    lines = []
    for age in run.copy.ages():
        whole = f"known whole as of {age.as_of:%Y-%m-%d %H:%M}" if age.as_of else "never read whole"
        lines.append(
            f"{age.scope}: {age.documents} documents, {whole}"
            + ("" if age.followed else ", no longer followed")
            + (f". Its last reading broke off: {age.broken}" if age.broken else "")
        )
    return "\n".join(lines) or "The copy is empty: follow a source, then refresh."


def _narrow(run: Run, question: Question, places: Sequence[str]) -> tuple[Narrowing, list[str]]:
    """Say what every passage must fit, and note whose words that cannot tell."""
    tags = {}
    notes = []
    if question.within:
        tags["scope"] = frozenset(places)
    for said in question.having:
        name, _, value = said.partition("=")
        tags[name] = run.search.tagged(name, value)
    if question.role and not question.who:
        message = f"Say who is the {question.role}: a role alone narrows nothing."
        raise RefusedError(message)
    if question.who:
        somebody = run.persons.one(question.who)
        role = f"{question.role} " if question.role else ""
        tags["who"] = frozenset(f"{role}{mark}" for mark in somebody.marks)
        if somebody.open:
            notes.append(
                f"Left out: what is said under {len(somebody.open)} names that may be"
                f" {question.who} or somebody else; `kb-mcp person` gives them."
            )
    since = moments.span(question.since)[0] if question.since else None
    until = moments.span(question.until)[1] if question.until else None
    return Narrowing(tags, since, until), notes


def _begin(run: Run, within: Sequence[str], already: int, place: str = "") -> Answer:
    """Begin an answer about the scopes that were asked for, or all, and say what they lack."""
    ages = run.copy.ages()
    wanted = [age for age in ages if {str(age.scope), age.scope.source}.intersection(within)]
    known = sorted({name for age in ages for name in (str(age.scope), age.scope.source)})
    if unknown := sorted(set(within).difference(known)):
        message = f"The copy has no {', '.join(unknown)}; it has {', '.join(known) or 'nothing'}."
        raise RefusedError(message)
    ages = wanted if within else ages
    answer = Answer((place,) if place else tuple(str(age.scope) for age in ages), already)
    for age in ages:
        if age.broken or age.as_of is None:
            whole = f"known whole as of {age.as_of:%Y-%m-%d}" if age.as_of else "never read whole"
            why = age.broken or "Refresh the copy"
            answer.miss(str(age.scope), f"it was {whole}. {why}")
    return answer


def _item(held: Held, words: str, heading: str = "", start: int = 0) -> Item:
    document = held.document
    roles: dict[str, list[str]] = {}
    if len(document.parts) == 1 and (author := document.parts[0].by):
        roles["by"] = [author.name]
    for one in document.named:
        if one.name not in roles.get("by", ()):
            roles.setdefault(one.role, []).append(one.name)
    status = dict(document.facts).get("status")
    changed = f"{document.changed:%Y-%m-%d}" if document.changed else ""
    begun = document.spoken_at(start)
    return Item(
        ref=document.ref,
        title=document.title,
        words=words,
        as_of=held.as_of,
        gone=held.gone,
        facts=tuple(
            filter(
                None,
                (
                    *(f"{role} {', '.join(names)}" for role, names in roles.items()),
                    changed and f"changed {changed}",
                    status and f"status {status}",
                    heading,
                    start and f"from character {start} on",
                    begun and f"{begun.by.name if begun.by else 'somebody'} is speaking",
                    document.address,
                ),
            )
        ),
    )
