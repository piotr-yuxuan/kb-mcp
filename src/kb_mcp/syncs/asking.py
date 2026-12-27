"""Asking: what the copy holds is quoted in an answer."""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import asdict, astuple, dataclass, fields, replace
from itertools import islice
from typing import TYPE_CHECKING

from kb_mcp.answer import START, Answer, Behind, Item, marked
from kb_mcp.copy import ROLES
from kb_mcp.search import Meaning, Narrowing, see_askable
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import SCOPE, WHO, tag_who

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from kb_mcp.copy import Held
    from kb_mcp.search import Found, Passage
    from kb_mcp.syncs import Run


# What may be said to ask, for whoever types it and for an agent alike.
REF = "the ref of a document, its address, or its number or key, such as ENG-12"
PLACE = "a scope, such as wiki/ENG, or the ref of a document"
WHERE = "a source or a scope, such as wiki or wiki/ENG, or the ref of a document"
FACT = "a fact that a document has, such as status=Done or label=api"
WHEN = "a day, a month or a year in UTC, taken whole: 2026-10-19, 2026-10 or 2026"


@dataclass(frozen=True, slots=True)
class Narrowed:
    """What I narrow a question to, as I say it: places, somebody, in one role, a time, facts."""

    within: Sequence[str] = ()
    who: str = ""
    role: str = ""
    since: str = ""
    until: str = ""
    having: Sequence[str] = ()

    @classmethod
    def of(cls, said: object) -> Narrowed:
        """Read what a file of mine says, where one place or fact may stand without a list."""
        given = dict(said) if isinstance(said, dict) else {"": said}
        for name in ("within", "having"):
            if isinstance(one := given.get(name), str):
                given[name] = [one] if one else []
        right = {one.name: list if one.default == () else str for one in fields(cls)}
        if (
            not all(isinstance(value, right.get(name, ())) for name, value in given.items())
            or not all(isinstance(one, str) for value in given.values() for one in value)
            or given.get("role", "") not in ("", *ROLES)
        ):
            message = (
                f"it needs narrowed, a table of {', '.join(right)}, each a text; within and having"
                f" may be lists, and role is one of {', '.join(ROLES)}."
            )
            raise RefusedError(message)
        return cls(**given)

    @classmethod
    def read(cls, written: str) -> Narrowed:
        """Read what `written` gave."""
        return cls(**json.loads(written or "{}"))

    def said(self) -> dict[str, object]:
        """Give what there is of it, alike in whatever order places and facts were said."""
        return {
            name: value if isinstance(value, str) else sorted(set(value))
            for name, value in asdict(self).items()
            if value
        }

    def written(self) -> str:
        """Write it as a question is kept with it: nothing, where it narrows nothing."""
        return json.dumps(self.said()) if self.said() else ""

    def __str__(self) -> str:
        """Say it in a line, such as who Ada Example, since 2026-10."""
        return ", ".join(
            f"{name} {one}"
            for name, value in self.said().items()
            for one in ([value] if isinstance(value, str) else value)
        )


def ask(run: Run, question: str, narrowed: Narrowed, behind: Behind = START) -> str:
    """Quote the passages that answer a question, the best first, after those already given."""
    see_askable(question)
    run.evaluation.keep(question, narrowed.written())
    means, notes = None, []
    try:
        means = meaning(run, question)
    except RefusedError as error:
        notes.append(f"Only passages that share words with the question were looked for: {error}")
    with begun(run, narrowed.within, behind.much) as answer:
        narrowing, open_names = narrow(run, narrowed)
        found = run.search.ask(question, means, narrowing)
        quote(run, answer, found)
    return told(answer, found, notes + open_names, behind)


def told(answer: Answer, found: Found, notes: Sequence[str] = (), behind: Behind = START) -> str:
    """Write an answer, with what its search left out and how to go on from there."""
    notes = [*notes, *behind.notes(_given(found.passages[: behind.much]))]
    if found.undated:
        notes.append(
            f"{found.undated} passages were left out, whatever they speak of, since nothing says"
            " when they were written."
        )
    if found.not_learnt:
        notes.append(
            f"{found.not_learnt} passages were looked for by their words alone: what they mean"
            " is not known, which `kb-mcp refresh` learns as far as the model can say it."
        )
    given = found.passages[: behind.much + len(answer.quoted)]
    return answer.give(
        notes,
        more=f"Ask again with skip {Behind.of(_given(given))}.",
        beyond="A search goes no deeper than this: ask something narrower." if found.deeper else "",
    )


def _given(passages: Sequence[Passage]) -> list[str]:
    return [f"{one.ref} {one.start} {one.words}" for one in passages]


@contextmanager
def begun(run: Run, within: Sequence[str] = (), already: int = 0) -> Iterator[Answer]:
    """Begin an answer about these scopes, or all, as they stand at one moment.

    A refusal in here says too which could not be looked at: what was not found may be there.
    """
    with run.still():
        answer = _about(run, within, already)
        try:
            yield answer
        except RefusedError as error:
            message = "\n".join((*answer.unseen(), error.message))
            raise RefusedError(message, error.among) from None


def _about(run: Run, within: Sequence[str], already: int) -> Answer:
    ages = run.copy.ages(within)
    oldest = min((age for age in ages if age.as_of), key=lambda age: age.as_of, default=None)
    known = f"{oldest.whole} or later" if oldest else ""
    answer = Answer(tuple(age.place for age in ages), known, already)
    for age in ages:
        if age.broken and age.followed:
            answer.miss(age.place, age.whole, age.broken)
        elif age.as_of is None:
            then = "refresh` reads it" if age.followed else f"forget {age.scope}` removes it"
            answer.miss(age.place, f"{age.whole}: `kb-mcp {then}")
    return answer


def meaning(run: Run, question: str) -> Meaning:
    """Have the model say what a question means, as far as I let its words go to the server."""
    model = run.allowed_model()
    return Meaning(model.made_by(), model.meaning_of_question(question))


def quote(run: Run, answer: Answer, found: Found) -> None:
    """Quote what was found, the best first, until the answer is full."""
    for passage in found.passages[answer.already :]:
        answer.quote(
            *(
                _item(run.copy.open(one.ref), one.words, one.heading, one.start)
                for one in (passage, *passage.also)
            )
        )
        if answer.over:
            break


def refused(error: RefusedError) -> str:
    """Say why something cannot be done; the words of others are marked there too."""
    return "\n".join(filter(None, (error.message, error.among and marked("\n".join(error.among)))))


def read(run: Run, ref: str, behind: Behind = START) -> str:
    """Quote a whole document, from the character where the answer before this one stopped."""
    with begun(run):
        held = run.copy.open(ref)
    answer = Answer((ref,), _item(held, "").age, already=min(behind.much, 1))
    text, at = held.document.text, behind.much
    if text[at:] or not at:
        at += answer.quote(_item(held, text[at:], start=at, facts=held.document.facts))
    return answer.give(
        behind.notes(text[: behind.much]),
        more=f"Read {held.document.ref} again with start {Behind.of(text[:at])}.",
    )


def browse(run: Run, place: str, narrowed: Narrowed, behind: Behind = START) -> str:
    """Name documents, the newest first: what stands right at a place, or all there that fits."""
    with begun(run):
        above = run.copy.ref(place) if ":" in place else ""
        # What stands below a document may be in any scope of its source.
        within = [run.copy.open(above).scope.source if above else place] if place else []
        ages = run.copy.ages(within)
        answer = _about(run, within, behind.much)
        narrowing, notes = narrow(run, narrowed)
        among = None
        if not place or any(astuple(narrowed)):
            among = run.search.texts(replace(narrowing, since=None, until=None))
        listing = run.copy.list(
            above or [age.scope for age in ages], among, narrowing.since, narrowing.until
        )
        for ref, below in islice(listing.below.items(), behind.much, None):
            held = run.copy.open(ref)
            item, kind = _item(held, ""), held.document.kind
            kind = f"{kind}, {below} below" if below else kind
            answer.quote(replace(item, about=(kind, *item.about)))
            if answer.over:
                break
    if place:
        answer.places = (place,)
    for age in ages:
        if age.place not in answer.missed:
            notes.append(f"{age.place} is {age.whole}.")
            if age.broken:
                notes.append(f"Its last reading did not end.\n{marked(age.broken)}")
    if listing.undated:
        notes.append(f"{listing.undated} left out: nothing says when they last changed.")
    if listing.later:
        notes.append(f"{listing.later} left out: they changed after that time, and may be older.")
    refs = list(listing.below)
    return answer.give(
        notes + behind.notes(refs[: behind.much]),
        more=f"Ask again with skip {Behind.of(refs[: behind.much + len(answer.quoted)])}.",
    )


def status(run: Run) -> str:
    """Say how old each scope is, and why one could not be read to its end."""
    ages = run.copy.ages()
    lines = [
        f"{age.place}: {age.documents} documents,"
        + (f" {age.documents_gone} of them gone," if age.documents_gone else "")
        + f" {age.whole}"
        + ("" if age.followed else ", no longer followed")
        + (". Its last reading did not end." if age.broken else "")
        for age in ages
    ]
    if broken := [f"Why, for {age.scope}: {age.broken}" for age in ages if age.broken]:
        lines.append(marked(*broken))
    return "\n".join(lines) or "The copy is empty: follow a source, then refresh."


def narrow(run: Run, narrowed: Narrowed) -> tuple[Narrowing, list[str]]:
    """Say what every passage must fit, and note whose words that cannot tell."""
    tags = []
    notes = []
    if narrowed.within:
        tags.append((SCOPE, frozenset(str(age.scope) for age in run.copy.ages(narrowed.within))))
    for said in narrowed.having:
        name, _, value = said.partition("=")
        tags.append((name, run.search.tagged(name, value, apart=(SCOPE, WHO))))
    if narrowed.role and not narrowed.who:
        message = f"Say who is the {narrowed.role}: a role alone narrows nothing."
        raise RefusedError(message)
    if narrowed.who:
        person = run.persons.one(narrowed.who)
        tags.append((WHO, frozenset(tag_who(one, narrowed.role) for one in person.known_by)))
        if person.perhaps:
            notes.append(
                f"Left out: what is said under {len(person.perhaps)} names that may be"
                f" {narrowed.who} or somebody else; `kb-mcp person` gives them."
            )
    since = moments.span(narrowed.since)[0] if narrowed.since else None
    until = moments.span(narrowed.until)[1] if narrowed.until else None
    return Narrowing(tags, since, until), notes


def _item(
    held: Held,
    words: str,
    heading: str = "",
    start: int = 0,
    facts: Sequence[tuple[str, str]] | None = None,
) -> Item:
    """Give words of a document to quote, with what is known of them; of its facts, its status."""
    document = held.document
    if facts is None:
        facts = [one for one in document.facts if one[0] == "status"]
    roles: dict[str, list[str]] = {}
    author = document.alone and document.alone.by
    for one in dict.fromkeys((*filter(None, [author]), *document.mentions)):
        roles.setdefault(one.role, []).append(one.shown)
    told: dict[str, list[str]] = {}
    for name, value in facts:
        told.setdefault(name, []).append(value)
    amid = document.spoken_at(start)
    return Item(
        ref=document.ref,
        title=document.title,
        words=words,
        as_of=held.as_of,
        gone=held.gone,
        about=tuple(
            filter(
                None,
                (
                    *(f"{role} {', '.join(names)}" for role, names in roles.items()),
                    document.dated and f"dated {document.dated:%Y-%m-%d}",
                    *(f"{name} {', '.join(values)}" for name, values in told.items()),
                ),
            )
        ),
        where=(
            heading,
            f"from character {start} on{f', under {amid.whose}' if amid else ''}" if start else "",
        ),
        address=document.address or "",
    )
