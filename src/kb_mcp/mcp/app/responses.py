"""How answers are written: compact Markdown within a budget of tokens.

Nothing here reads the index.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
from itertools import takewhile
from typing import TYPE_CHECKING

from kb_mcp.mirror.markdown import RELATIONS, ROLES
from kb_mcp.search.domain.search import MAX_WORDS, tree_key
from kb_mcp.search.persons import BY_ALIAS, BY_ATTENDANCE, BY_IDENTITY, BY_NAME

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime
    from pathlib import Path

    from kb_mcp.mcp.app.tools import Ranking
    from kb_mcp.search.domain.search import Place, Plan
    from kb_mcp.search.index import IndexedDocument, IndexStatus, Passage
    from kb_mcp.search.persons import Activity

BUDGET = 4_000  # estimated tokens of an answer to arguments at or below their defaults
CEILING = 10_000  # estimated tokens of any answer
FIELD = 200  # characters of a one-line field or a heading, as shown
LABEL = 60
LABELS = 10
NAMES = 10  # names of one role that a read shows, then how many more
TWINS_NAMED = 3  # refs of a text's twins that a hit names, then how many more
SHARED = 5  # names of several identities that status shows, then how many more
SNIPPET = 300
DEPTH = 10  # levels of indentation, at most
CHILDREN = 20  # children of a container that its read lists, then the call of browse
# Estimated tokens kept for an answer's header and the markers of its block.
RESERVE = 100
DROPPED = f" Only the first {MAX_WORDS} words of the query were searched."
NO_STRONG = (
    "No strong match: rephrase in the words the documents would use, or check the live site."
)
# The line between the two quotes of ask's first hit, which passages fills.
ALSO = "Also section {number}{heading}:"
SPACES = re.compile(r"\s+")
# How each name of a person joined them, as a person's answer says it.
JOINED = {
    BY_IDENTITY: "by its identity",
    BY_ALIAS: "by an alias",
    BY_NAME: "by name",
    BY_ATTENDANCE: "by attendance",
}


def tokens(text: str) -> int:
    """Estimate the tokens of a text: one per 3 ASCII characters, one per other one."""
    other = sum(not char.isascii() for char in text)
    return -(-(len(text) + 2 * other) // 3)


def short(text: str, limit: int = FIELD) -> str:
    """Show a text from the site on one line, shortened to ``limit`` characters."""
    flat = SPACES.sub(" ", text).strip()
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def stamp(moment: datetime) -> str:
    """Show a time to the minute, in UTC."""
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def answer(header: str, content: str = "", footer: str = "") -> str:
    """Put an answer together: the server's header, the block if any, then the footer."""
    boundary = hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    block = (
        f'<untrusted-reference-data boundary="{boundary}">\n{content}\n'
        f'</untrusted-reference-data boundary="{boundary}">'
    )
    return "\n".join(part for part in (header, content and block, footer) if part)


def call(tool: Callable[..., str], **arguments: object) -> str:
    """Write a call of a tool, with the arguments that differ from its defaults.

    Values are JSON, which reads as Python too; a name that the tool does not take fails here.
    """
    parameters = inspect.signature(tool).parameters
    given = (
        f"{name}={json.dumps(value, ensure_ascii=False)}"
        for name, value in arguments.items()
        if value is not None and value != parameters[name].default
    )
    return f"{tool.__name__}({', '.join(given)})"


def budget(asked: int, default: int) -> int:
    """Give an answer's budget: the default one, unless more than the default was asked."""
    return BUDGET if asked <= default else CEILING


def page(
    items: Sequence[str], left: int, allowed: int, more: Callable[[int], str]
) -> tuple[int, str]:
    """Choose how many items, from the first, fit in a budget, one at least.

    ``left`` counts the items from the first to the end of the whole list, and
    ``more(count)`` writes the call that continues after ``count`` of them. Return the
    count, and the footer that ends a truncated answer, or "" when nothing is left.
    """
    room = allowed - RESERVE - tokens(more(len(items)))
    used, count = 0, len(items)
    for index, item in enumerate(items):
        used += tokens(item) + 1
        if used > room and index:
            count = index
            break
    return count, (f"More: {more(count)}" if count < left else "")


def span(offset: int, count: int, built_at: datetime) -> str:
    """Say which items of a list an answer shows, and when the index was built."""
    shown = f"{offset + 1} to {offset + count} below" if count else f"none from {offset + 1}"
    return f"{shown}. Index built {stamp(built_at)}."


def notes(ranked: Ranking, planned: Plan, *, first: bool) -> str:
    """Write a header's notes: ``ranked``'s, then DROPPED, then NO_STRONG.

    NO_STRONG goes on the first page of a search by words whose top hit is not a strong
    match, or that holds none.
    """
    weak = first and ranked.searched and not any(map(ranked.strength, ranked.paths[:1]))
    return ranked.note + (DROPPED if planned.dropped else "") + (f"\n{NO_STRONG}" if weak else "")


def found(ranked: Ranking, words_searched: int, total: int, shown: str) -> str:
    """Write an answer's header: what each search found, then ``shown``, its span and notes.

    ``words_searched`` counts the query's searched words, none for a listing of ``total`` documents.
    """
    if not words_searched:
        return f"Listed: {total}; {shown}"
    named = f"{ranked.pinned} named, " if ranked.pinned else ""
    nearest = f"the nearest {len(ranked.by_meaning)} by meaning"
    if ranked.mode == "semantic":
        return f"Found: {named}{nearest}; {shown}"
    least = "" if ranked.whole else "at least "
    count = len(ranked.by_words) if ranked.searched else total - ranked.pinned
    also = f", {nearest}" if ranked.mode == "hybrid" else ""
    return f"Found: {named}{least}{count} by words ({words_searched} searched){also}; {shown}"


def cut(text: str, budget: int) -> int:
    """Choose where a slice of a body ends, within the budget.

    The slice ends after a line break when one falls in the second half of what fits,
    and holds one character at least, so that reading always moves on.
    """
    thirds, fits = 0, len(text)
    for index, char in enumerate(text):
        thirds += 1 if char.isascii() else 3
        if thirds > 3 * budget:
            fits = index
            break
    fits = fits or min(1, len(text))
    if fits == len(text):
        return fits
    newline = text.rfind("\n", fits // 2, fits)
    return newline + 1 if newline >= 0 else fits


def refusal(message: str, values: Sequence[str], total: int) -> str:
    """Refuse a value, listing the valid ones, which come from the site."""
    more = f"\n({total - len(values)} more are not shown.)" if total > len(values) else ""
    return answer(message, ", ".join(short(value, LABEL) for value in values), more.strip())


def activity(found: Activity) -> str:
    """Say who a person is and what they did, on one line."""
    roles = ", ".join(f"{role} {count}" for role, count in found.roles.items())
    sources = ", ".join(f"{source} {count}" for source, count in found.sources.items())
    return (
        f"{short(found.person.name, LABEL)}, {found.person.id}: {roles}; {sources};"
        f" last updated {found.last:%Y-%m-%d}"
    )


def person(found: Activity, alike: Sequence[tuple[str, str]]) -> str:
    """Write the person that an answer is narrowed to, before its documents, on a few lines."""
    order = list(JOINED)
    names = sorted(found.person.spellings, key=lambda each: order.index(each.how))
    ways = [
        (said, [short(each.name, LABEL) for each in names[:NAMES] if each.how == how])
        for how, said in JOINED.items()
    ]
    more = f"; {len(names) - NAMES} more" if len(names) > NAMES else ""
    written = "; ".join(f"{', '.join(spelt)} {said}" for said, spelt in ways if spelt)
    lines = [f"Person: {activity(found)}.", f"Names: {written}{more}."]
    lines += [
        f"Perhaps the same, not joined: {other}; the alias"
        f" {json.dumps(short(name, LABEL), ensure_ascii=False)}"
        f" = {json.dumps(found.person.id)} would join them."
        for name, other in alike[:NAMES]
    ]
    return "\n".join(lines)


def roles(name: str, held: Sequence[tuple[str, int, datetime | None]]) -> str:
    """Say a person's roles on one document, in the order of the roles."""
    shown = (
        role if last is None else f"{role} {count} (last {last:%Y-%m-%d})"
        for role, count, last in sorted(held, key=lambda each: ROLES.index(each[0]))
    )
    return f"{short(name, LABEL)}: {', '.join(shown)}"


def as_of(entry: IndexedDocument) -> str:
    """Say the day that a document is as of, its scope's as-of time, else that none is known."""
    return "as of: unknown" if entry.as_of is None else f"as of {entry.as_of:%Y-%m-%d}"


def as_of_days(entries: Sequence[IndexedDocument]) -> str:
    """Say the as-of day of each scope that these documents come from, then a blank line.

    Nothing for no document.
    """
    days: dict[str, set[str]] = {}
    for entry in entries:
        day = "unknown" if entry.as_of is None else f"{entry.as_of:%Y-%m-%d}"
        days.setdefault(day, set()).add(entry.front.scope)
    said = "; ".join(f"{day} for {', '.join(sorted(each))}" for day, each in sorted(days.items()))
    return said and f"As of: {said}.\n\n"


def hit(
    number: int, entry: IndexedDocument, passage: Passage, ranked: Ranking, held: str | None
) -> str:
    """Write one hit of search or ask: where it is, how it was found, what it is, its text.

    Its place, ref, section, heading and title; how ``ranked`` found it, its update's
    day, its facts (its subtype, its status unless current, its assignee, or
    ``unassigned`` for a type that takes one, its author, its creator when not its
    author), its breadcrumb, its twins' refs, TWINS_NAMED at most, then how many more,
    and ``held``, a person's roles there, unless None; then ``passage.text`` as given,
    whose heading's line, if it opens it, says the heading alone.
    """
    front, path = entry.front, entry.path
    (place, words_found), meant = ranked.by_words.get(path, (0, 0)), ranked.by_meaning.get(path)
    ways = [f"words #{place} ({words_found})"] if place else []
    ways += [f"meaning #{meant}"] if meant else []
    # The documents named come first; a ranking by a date, which places none, says nothing.
    named = number <= ranked.pinned and (ranked.searched or ranked.mode == "semantic")
    unassigned = "unassigned" if "assignee" in entry.type_roles else ""
    creator = front.creator if front.creator != front.author else ""
    twins = ranked.twins.get(path, ())
    more = f" and {len(twins) - TWINS_NAMED} more" if len(twins) > TWINS_NAMED else ""
    said = (
        "named" if named else ", ".join(ways),
        f"updated {front.updated:%Y-%m-%d}",
        short(front.subtype, LABEL) if front.subtype else "",
        "" if front.status == "current" else short(front.status, LABEL),
        f"assignee {short(front.assignee, LABEL)}" if front.assignee else unassigned,
        f"author {short(front.author, LABEL)}" if front.author else "",
        f"creator {short(creator, LABEL)}" if creator else "",
        f"in {short(' / '.join(front.breadcrumb), LABEL)}" if front.breadcrumb else "",
        f"same text: {', '.join(twins[:TWINS_NAMED])}{more}" if twins else "",
        held or "",
    )
    heading = headed(passage)
    first = f"{number}. {front.ref} | section {passage.number}{heading} | {short(front.title)}"
    second = " | ".join(part for part in said if part)
    return "\n".join(line for line in (first, second, passage.text) if line)


def headed(passage: Passage) -> str:
    """Write ``: <heading>`` after a passage's section; nothing when its heading's line opens it."""
    opening = passage.text.partition("\n")[0].lstrip("#").strip()
    return f": {short(passage.heading)}" if passage.heading not in {"", opening} else ""


def metadata(entry: IndexedDocument, refs: Mapping[str, str], *, whole: bool) -> str:
    """Write a document's front matter as one-line ``key: value`` lines.

    ``whole`` gives every key that a reader needs, else the title and path alone. A role's
    or a relation's line is not cut as a value is, so that the count of the rest stays; each
    name or ref in it is, so that a name that a hit cuts comes whole.
    """
    front = entry.front
    rows = [("title", front.title), ("path", entry.path)]
    if whole:
        labels = ", ".join(short(label, LABEL) for label in front.labels[:LABELS])
        rows += [
            ("ref", front.ref),
            ("type", front.type),
            ("scope", front.scope),
            ("subtype", front.subtype),
            ("status", front.status),
            ("labels", labels),
            ("parent", front.parent and refs.get(front.parent, front.parent)),
            ("breadcrumb", " / ".join(front.breadcrumb)),
        ]
        for role in ROLES:
            held = [person for person in front.people if person.role == role]
            names = [
                short(person.name)
                + (f" ({len(person.at)}, last {person.at[-1]:%Y-%m-%d})" if person.at else "")
                for person in held[:NAMES]
            ]
            more = f"; {len(held) - NAMES} more" if len(held) > NAMES else ""
            rows.append((role, "; ".join(names) + more))
        for relation in RELATIONS:
            linked = [
                short(refs.get(link.document, link.document))
                for link in front.links
                if link.relation == relation
            ]
            more = f"; {len(linked) - LABELS} more" if len(linked) > LABELS else ""
            rows.append((relation, "; ".join(linked[:LABELS]) + more))
        rows += [
            ("created", stamp(front.created)),
            ("updated", stamp(front.updated)),
            ("as of", "unknown" if entry.as_of is None else stamp(entry.as_of)),
            ("url", front.url),
        ]
    uncut = {*ROLES, *RELATIONS}
    return "\n".join(
        f"{key}: {value if key in uncut else short(value)}" for key, value in rows if value
    )


def tree(pairs: Sequence[tuple[Place, IndexedDocument]], base: int) -> list[str]:
    """Write each document of a tree as one item, indented by its depth below ``base``.

    Ancestors not listed before it in this list come first as one context line in brackets,
    by their titles; for the first item, those listed on an earlier page as well.
    """
    items: list[str] = []
    previous: Place = ()
    for place, entry in pairs:
        ancestors = place[base:-1]
        shared = zip(previous, ancestors, strict=False)
        common = sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], shared))
        front = entry.front
        line = (
            f"{'  ' * min(len(ancestors), DEPTH)}- {short(front.title)}"
            f" ({front.ref}, updated {front.updated:%Y-%m-%d}, {as_of(entry)})"
        )
        if missing := [title for title, _ in ancestors[common:]]:
            line = f"{'  ' * min(common, DEPTH)}- [{short(' / '.join(missing))}]\n{line}"
        items.append(line)
        previous = place[base:]
    return items


def children(listed: Sequence[IndexedDocument], more: str) -> str:
    """Write a container's children by title, as browse does: CHILDREN at most, then ``more``."""
    ordered = sorted(listed, key=lambda each: (tree_key((each.front.title,)), each.path))
    lines = tree([(((each.front.title, each.path),), each) for each in ordered[:CHILDREN]], 0)
    rest = [f"More: {more}"] if len(ordered) > CHILDREN else []
    return "\n".join([f"Children: {len(ordered)}", *lines, *rest])


def status(state: IndexStatus, docs: Path) -> str:
    """Say what the index holds, and when it was built."""

    def counts(values: dict[str, int]) -> str:
        return ", ".join(f"{name} {count}" for name, count in values.items()) or "none"

    persons = state.persons
    shared = ", ".join(
        f"{json.dumps(short(name, LABEL), ensure_ascii=False)} ({count})"
        for name, count in persons.shared[:SHARED]
    )
    rest = len(persons.shared) - SHARED
    scopes = ", ".join(
        f"{name} {count} (as of {stamp(state.as_of[name])})"
        if name in state.as_of
        else f"{name} {count} (as of: unknown)"
        for name, count in state.scopes.items()
    )

    lines = [
        f"built: {stamp(state.built_at)}",
        f"documents: {counts(state.types)}; sections: {state.sections}",
        (
            f"search by meaning: {state.model}, {state.chunks} chunks cut by {state.chunking}"
            if state.model
            else "search by meaning: off, the index holds no vectors; run kb-mcp embed"
        ),
        f"scopes: {scopes or 'none'}",
        (
            f"persons: {persons.count}, {persons.across} in more than one source,"
            f" {persons.alone} by name alone"
            + (f"; names of several identities: {shared}" if shared else "")
            + (f", and {rest} more" if rest > 0 else "")
        ),
        f"files skipped at build: {state.skipped}",
        f"mirror files: {docs}",
    ]
    return answer("The index of the offline mirror.", "\n".join(lines))
