"""Asking: what the copy holds is quoted in an answer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.answer import Answer, Item
from kb_mcp.search import Meaning, Narrowing
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from kb_mcp.copy import Held
    from kb_mcp.syncs import Run


def ask(run: Run, question: str, within: Sequence[str] = (), skip: int = 0) -> str:
    """Quote the passages that answer a question, the best first, but for the first `skip`."""
    answer = _begin(run, within, skip)
    notes = []
    meaning = None
    try:
        run.consent.ask(run.model.server, run.model.hands_on_to)
        meaning = Meaning(run.model.made_by(), run.model.meaning_of_question(question))
    except RefusedError as error:
        notes.append(f"Only passages that share words with the question were looked for. {error}")
    narrowing = Narrowing({"scope": frozenset(answer.places)} if within else {})
    found = run.search.ask(question, meaning, narrowing)
    if found.not_learnt:
        notes.append(
            f"{found.not_learnt} passages were looked for by their words alone: what they mean"
            " is not learnt yet, which `kb-mcp refresh` does."
        )
    for passage in found.passages[skip:]:
        answer.quote(_item(run.copy.open(passage.text), passage.words, passage.heading))
        if answer.over:
            break
    return answer.give(
        notes,
        more=f"Ask again with skip {skip + len(answer.quoted)}.",
        beyond="A search goes no deeper than this: ask something narrower." if found.cut else "",
    )


def read(run: Run, ref: str, start: int = 0) -> str:
    """Quote a whole document, from the character where the answer before this one stopped."""
    held = run.copy.open(ref)
    answer = Answer((ref,), already=min(start, 1))
    text = held.document.text[start:]
    if text or not start:
        start += answer.quote(_item(held, text))
    return answer.give(more=f"Read {held.document.ref} again with start {start}.")


def _begin(run: Run, within: Sequence[str], already: int) -> Answer:
    """Begin an answer about the scopes that were asked for, or all, and say what they lack."""
    ages = run.copy.ages()
    wanted = [age for age in ages if {str(age.scope), age.scope.source}.intersection(within)]
    known = sorted({name for age in ages for name in (str(age.scope), age.scope.source)})
    if unknown := sorted(set(within).difference(known)):
        message = f"The copy has no {', '.join(unknown)}; it has {', '.join(known) or 'nothing'}."
        raise RefusedError(message)
    ages = wanted if within else ages
    answer = Answer(tuple(str(age.scope) for age in ages), already)
    for age in ages:
        if age.broken or age.as_of is None:
            whole = f"as of {age.as_of:%Y-%m-%d}" if age.as_of else "never"
            answer.miss(str(age.scope), f"known whole {whole}. {age.broken or 'Refresh the copy'}")
    return answer


def _item(held: Held, words: str, heading: str = "") -> Item:
    document = held.document
    alone = document.parts[0] if len(document.parts) == 1 else None
    by = alone.by.name if alone and alone.by else ""
    changed = f"{document.changed:%Y-%m-%d}" if document.changed else ""
    return Item(
        ref=document.ref,
        title=document.title,
        words=words,
        as_of=held.as_of,
        gone=held.gone,
        facts=tuple(filter(None, (by, changed, heading, document.address))),
    )
