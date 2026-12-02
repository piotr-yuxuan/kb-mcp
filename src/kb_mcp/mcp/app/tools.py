"""The tools of the MCP server, as the methods of one library over the index.

A call that cannot be answered as asked raises ``UnanswerableError``. The documents that an
answer shows, each its ref and section, go in the list that the server sets in ``SHOWN``.
"""

from __future__ import annotations

import bisect
import json
import re
import typing
import unicodedata
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from copy import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, TypedDict

import structlog
from opentelemetry import metrics, trace
from pydantic import Field

from kb_mcp.config.settings import SearchMode as Mode
from kb_mcp.kernel.names import DEPTHS, DOCUMENT_ID, LONGEST_QUERY
from kb_mcp.kernel.records import Record
from kb_mcp.mcp.app import responses
from kb_mcp.mirror.markdown import ROLES, document_id
from kb_mcp.search.app.meaning import Nearest
from kb_mcp.search.domain.reranking import (
    BODY_CHARS,
    HEADING_CHARS,
    TITLE_CHARS,
    disagree,
    split_order,
    written,
)
from kb_mcp.search.domain.search import (
    Plan,
    fuse,
    identifiers,
    plan_query,
    rank,
    settle,
    strong,
    tree_order,
)
from kb_mcp.search.index import (
    CHUNKERS,
    PASSAGE_CHARS,
    Filters,
    Matched,
    Passage,
    Sort,
    UnavailableIndexError,
    around,
)
from kb_mcp.search.persons import BY_NAME, PERSON_ID, first_word, name_key, written_key

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

    from kb_mcp.search.app.meaning import Meaning
    from kb_mcp.search.app.reranking import Reranking
    from kb_mcp.search.index import IndexedDocument
    from kb_mcp.search.reader import Reader, SqliteIndex

SEARCH_LIMIT = 8
SEARCH_LIMITS = (1, 50)
ASK_PASSAGES = 8
ASK_PASSAGES_LIMITS = (1, 20)
BROWSE_LIMIT = 50
BROWSE_LIMITS = (1, 200)
READ_CHARS = 12_000
CHARS_LIMITS = (1, 40_000)
LONGEST = {"query": LONGEST_QUERY, "ref": 300, "value": 100, "cursor": 100}
VALUES_SHOWN = 100
# The hex digits of the index's build that a cursor names, as many as a time took: the
# whole id would take a reranking's deepest past LONGEST["cursor"], from an offset of 100.
CURSOR_BUILD = 16
NO_WORDS = (
    "The query has no words to search."
    ' Give words, or sort="updated" or "created" to list the newest by that date.'
)
NO_QUESTION = "The question has no words to search: ask it in words."
NOT_MIRRORED = (
    "Not mirrored: the mirror holds no such document. It holds what was downloaded;"
    " status() says which scopes, and search() finds by words."
)
SHOWN = ContextVar[list[dict[str, object]]]("shown")
TRACER = trace.get_tracer(__name__)
# The searches asked by meaning that ranked by words alone, by the mode asked.
FALLBACKS = metrics.get_meter(__name__).create_counter(
    "kb_mcp.serve.fallbacks", unit="{fallback}", description="Searches by meaning ranked by words"
)


class SearchFilters(TypedDict, total=False):
    """What narrows a search. Values match without regard to case; dates are ISO 8601.

    source worklog: the user's entries (notes, AI summaries) and transcripts (verbatim).
    scope: such as space:ENG, or its key alone, in any source.
    person: in any role, by any of their names or their id.
    author: an issue's reporter, a page's creator; creator: an issue's.
    commented_*: by commenter if given; _after included, _before excluded.
    participant: a meeting's, or a transcript's speaker.
    """

    source: str  # one of the sources that the server's settings name: search_filters
    scope: str
    status: str
    label: str
    subtype: str
    person: str
    author: str
    creator: str
    assignee: str
    commenter: str
    participant: str
    updated_after: str  # this moment included
    updated_before: str  # this moment excluded
    created_after: str  # this moment included
    created_before: str  # this moment excluded
    commented_after: str  # this moment included
    commented_before: str  # this moment excluded


def untitled(schema: object) -> None:
    """Drop each title that Pydantic writes in a schema, a name again: every request carries it.

    A title is a string; a property named ``title``, a schema, stays. No tool's default
    or example holds a ``title`` of its own, which this would drop too.
    """
    if isinstance(schema, list):
        for each in schema:
            untitled(each)
    elif isinstance(schema, dict):
        if isinstance(schema.get("title"), str):
            del schema["title"]
        untitled(list(schema.values()))


# Pydantic, which the SDK validates arguments with, then refuses a misspelt filter
# rather than drop it.
SearchFilters.__pydantic_config__ = {"extra": "forbid"}


def search_filters(sources: Sequence[str]) -> type[SearchFilters]:
    """Give ``SearchFilters`` as a server of these sources offers them: ``source`` one of them.

    Without a source, ``source`` takes any text, as ``SearchFilters`` has it.
    """
    if not sources:
        return SearchFilters
    hints = typing.get_type_hints(SearchFilters)
    offered = TypedDict("SearchFilters", {**hints, "source": Literal[*sources]}, total=False)
    offered.__doc__ = SearchFilters.__doc__
    offered.__pydantic_config__ = SearchFilters.__pydantic_config__
    return offered


NOT_SET_UP = "this server searches by words alone"
# What a search's note says, before why, when its reranking failed.
UNRERANKED = " Not reranked: "


class UnanswerableError(Exception):
    """A call that cannot be answered as asked; the message says what would do."""


class Ranking(Record):
    """The documents ranked for a query, best first, how they were ranked and found."""

    paths: list[str]
    whole: bool  # every document matching the words is counted
    # Each document that meaning placed, and the chunk that matched.
    matched: dict[str, Matched] = Field(default_factory=dict)
    # Each document that meaning found, those named too, and its best chunk.
    nearest: dict[str, Matched] = Field(default_factory=dict)
    note: str = ""  # the sentences saying why meaning, or reranking, was not used
    pinned: int = 0  # the documents that the query names, first, by identifier
    order: tuple[int, ...] = ()  # how the documents after those were reranked, by place
    # By relevance, each document that the query does not name: its place from 1 by
    # words, with how many searched words found it, and its place by meaning.
    by_words: dict[str, tuple[int, int]] = Field(default_factory=dict)
    by_meaning: dict[str, int] = Field(default_factory=dict)
    searched: int = 0  # how many words were searched, in a ranking that judges; else 0
    mode: Mode = "lexical"  # by words (a date's ranking too), by meaning, or both fused
    # Each document shown for a text that others hold too: their refs, in rank order.
    twins: dict[str, tuple[str, ...]] = Field(default_factory=dict)

    def strength(self, path: str) -> bool | None:
        """Judge a document a strong match, by ``strong``; None in a ranking that judges none."""
        if not self.searched:
            return None
        place, words_found = self.by_words.get(path, (0, 0))
        named, meant = path in self.paths[: self.pinned], self.by_meaning.get(path, 0)
        return strong(
            named=named,
            words_found=words_found,
            searched=self.searched,
            by_words=place,
            by_meaning=meant,
        )


class Asked(Record):
    """A search as asked: its query and plan, its filters, its order and its mode."""

    query: str
    planned: Plan
    filters: Filters
    sort: Sort
    mode: Mode
    order: tuple[int, ...] | None = None  # the order that a cursor carries: None, none yet


def ranking(reader: Reader, meaning: Meaning | None, asked: Asked) -> Ranking:
    """Rank the documents for a query in a mode; documents it names by identifier first.

    Lexical: by words, as 006 ranks. Semantic: the nearest by meaning. Hybrid: both,
    fused by reciprocal rank. Sorted by a date, or with no meaning to search, by words,
    with a note saying why, which is the warning ``search.fallback``, counted in
    ``kb_mcp.serve.fallbacks``. A document is shown by meaning when that ranks it higher.
    By relevance, each document not named keeps its place in each search, and how many
    searched words found it. The search by words is the span ``search.lexical``, by
    meaning ``search.semantic``. Then ``settle`` folds twins and, by relevance, lowers the archived.
    """
    planned, filters, by_date = asked.planned, asked.filters, asked.sort != "relevance"
    with TRACER.start_as_current_span("search.lexical"):
        found = [reader.scores(each, filters, every=by_date) for each in planned.expressions]
        # A ref holds a colon: a query without one needs no list of the index's sources.
        held = [source for source, _ in reader.values("source")] if ":" in asked.query else []
        named = identifiers(asked.query, held).named
        # Each document that the query names as it is cited: by its ref, else by its key,
        # else its id, alone; pinned in the order of its first name in the query, refs,
        # keys and ids alike. A container, with no section to show, is browsed and read,
        # never ranked.
        cited = {
            entry.path: [
                named.index(each)
                for each in (entry.front.ref, entry.front.key or entry.front.id)
                if each in named
            ]
            for entry in reader.indexed_documents(refs=named, filters=filters)
            if entry.sections
        }
        first = sorted((path for path, at in cited.items() if at), key=lambda p: min(cited[p]))
        words = rank((one for one, _ in found), first, sort=asked.sort)
        whole = all(every for _, every in found)
        # A word counts only where its scores kept the document among its best; a date judges none.
        counts = Counter(path for one, _ in found[: len(planned.words)] for path in one)
        after = enumerate(words[len(first) :], 1)
        lexical = Ranking(
            paths=words,
            whole=whole,
            pinned=len(first),
            by_words={} if by_date else {path: (at, counts[path]) for at, path in after},
            searched=0 if by_date else len(planned.words),
        )
    ranked = lexical
    if asked.mode != "lexical" and not by_date:
        with TRACER.start_as_current_span("search.semantic"):
            near = (
                meaning.nearest(reader, asked.query, filters)
                if meaning
                else Nearest(found={}, reason=NOT_SET_UP)
            )
        if near.reason:
            FALLBACKS.add(1, {"kb_mcp.mode": asked.mode})
            structlog.get_logger().warning("search.fallback", mode=asked.mode, reason=near.reason)
            ranked = replace(lexical, note=f" Ranked by words alone: {near.reason}.")
        else:
            scores = {path: score for path, (score, _) in near.found.items()}
            ordered = rank([scores], first, sort="relevance")
            matched = {path: chunk for path, (_, chunk) in near.found.items()}
            meant = {path: at for at, path in enumerate(ordered[len(first) :], 1)}
            if asked.mode == "semantic":
                ranked = Ranking(
                    paths=ordered,
                    whole=True,
                    matched=matched,
                    nearest=matched,
                    pinned=len(first),
                    by_meaning=meant,
                    mode="semantic",
                )
            else:
                updated = {path: s.updated for one, _ in found for path, s in one.items()}
                updated |= {path: score.updated for path, score in scores.items()}
                # Both lists begin with the documents named; the rest is fused.
                fused = [*first, *fuse([words[len(first) :], ordered[len(first) :]], updated)]
                # A document that words do not find is ranked by meaning alone: shown by meaning.
                higher = {
                    path: matched[path]
                    for path, at in meant.items()
                    if path not in lexical.by_words or at < lexical.by_words[path][0]
                }
                ranked = replace(
                    lexical,
                    paths=fused,
                    matched=higher,
                    nearest=matched,
                    by_meaning=meant,
                    mode="hybrid",
                )
    # One place per text; an archived document lower, by relevance alone.
    keys, archived = reader.settling(ranked.paths)
    strong_paths = {path for path in ranked.paths if ranked.strength(path)}
    drop = () if by_date else archived
    paths, folds = settle(ranked.paths, ranked.pinned, keys, drop, strong_paths)
    folded = [twin for each in folds.values() for twin in each]
    entries = reader.indexed_documents(paths=folded) if folded else []
    refs = {entry.path: entry.front.ref for entry in entries}
    # The document shown for a text trades places with its best-ranked twin, each way: it
    # shows that twin's places or none, and each way keeps its count from before folding.
    best = {path: min((path, *each), key=ranked.paths.index) for path, each in folds.items()}
    trade = best | {twin: path for path, twin in best.items()}
    by_words = {trade.get(path, path): at for path, at in ranked.by_words.items()}
    by_meaning = {trade.get(path, path): at for path, at in ranked.by_meaning.items()}
    twins = {path: tuple(refs[twin] for twin in each) for path, each in folds.items()}
    return replace(ranked, paths=paths, twins=twins, by_words=by_words, by_meaning=by_meaning)


def snippet_of(reader: Reader, entry: IndexedDocument, ranked: Ranking, planned: Plan) -> Passage:
    """Find the section to show for a document: by meaning or by words, as it was ranked.

    A document shown by words opens at its best section for the query's words; one
    without them, at its start, with a lead that leaves out the title's heading.
    """
    if chunk := ranked.matched.get(entry.path):
        end = min(chunk.end, chunk.start + 2 * responses.SNIPPET)
        lead = reader.text(entry.path, chunk.start, end)
        return Passage(
            number=chunk.number, heading=reader.heading(entry.path, chunk.number), text=lead
        )
    passage = reader.snippet(entry.path, planned.match) if planned.words else None
    lead = "" if passage else reader.text(entry.path, 0, 2 * responses.SNIPPET)
    return passage or Passage(number=1, heading="", text=lead.partition("\n")[2])


def folded(text: str) -> str:
    """Write a text without its accents, character for character, as the index compares.

    Each character is the first of its decomposition, so that offsets hold: a text
    written decomposed keeps its marks, and a Hangul syllable becomes its first jamo,
    where the index differs; a passage then falls back to its section's start.
    """
    return "".join(unicodedata.normalize("NFD", char)[0] for char in text)


def question_words(planned: Plan) -> re.Pattern[str]:
    """Match the question's words, as ``place_of`` finds them, in a text written by ``folded``."""
    alone = (rf"(?<![^\W_]){re.escape(folded(word))}(?![^\W_])" for word in planned.words)
    return re.compile("|".join(alone), re.IGNORECASE)


def place_of(
    reader: Reader,
    chunks: dict[str, Matched],
    planned: Plan,
    path: str,
    section: int | None = None,
) -> tuple[int, tuple[int, int]]:
    """Give a document's section, by its number, and its best place there, as a range of the body.

    A document that ``chunks`` holds gives its chunk there. Any other gives the
    occurrence of the question's rarest word with the most other words within UNIT / 2
    of it, in the section given, else in its best section for the question's words, else
    in its first; or the start of that section.
    Words are found as the index finds them: without regard to case or accents, between
    characters that are no letter nor digit. Candidates being the rarest word's
    occurrences, a section of many hits costs as many bisections.
    """
    if chunk := chunks.get(path):
        return chunk.number, (chunk.start, chunk.end)
    words = question_words(planned)
    best = reader.snippet(path, planned.match) if planned.words and section is None else None
    number = section or (best.number if best else 1)
    first, last = reader.bounds(path)[number - 1]
    spots: dict[str, list[int]] = {}  # where each word of the question is
    for each in words.finditer(folded(reader.text(path, first, last))):
        spots.setdefault(each[0].casefold(), []).append(each.start())
    hit = first + max(
        min(spots.values(), key=len, default=[0]),
        key=lambda at: sum(
            bisect.bisect_left(places, at - PASSAGE_CHARS // 2)
            < bisect.bisect_right(places, at + PASSAGE_CHARS // 2)
            for places in spots.values()
        ),
    )
    return number, (hit, hit + 1)


def quote_by_words(
    reader: Reader,
    path: str,
    place: tuple[int, int],
    section: tuple[int, int],
    size: int = PASSAGE_CHARS,
) -> tuple[int, int]:
    """Give the range that ask quotes by words of a section, about a place there.

    The section whole up to ``size`` characters, UNIT for ask, else ``size`` of it about
    the place, by ``around``, then cut to whole lines where a line break falls in the half
    that the cut shortens.
    """
    first, last = section
    start, end = around(place, section, size)
    text = reader.text(path, start, end)
    text = text if end == last else text[: text.rfind("\n", size // 2) + 1 or size]
    end = start + len(text)
    text = text if start == first else text[text.find("\n", 0, size // 2) + 1 :]
    return end - len(text), end


def passages(
    reader: Reader, ranked: Ranking, planned: Plan, paths: list[str], *, first_page: bool
) -> list[Passage]:
    """Give the passage that ask quotes of each document, verbatim, in the order given.

    On an answer's first page, the first document's passage adds its other candidate, by
    words or by its best chunk, after a blank line and ``responses.ALSO``, unless the two
    quotes share a character of the body.

    About each document's best place (``place_of``): by meaning, the unit of its best
    chunk, by the index's chunking; by words, as ``quote_by_words`` gives.
    """
    chunks = ranked.matched
    embedded = reader.embedded()
    quoted = CHUNKERS[embedded.chunking].quoted if embedded else None
    found = []

    def quote(path: str, by: dict[str, Matched]) -> tuple[Passage, int, int]:
        number, place = place_of(reader, by, planned, path)
        section = reader.bounds(path)[number - 1]
        if quoted and path in by:
            start, end = quoted(place, section)
        else:
            start, end = quote_by_words(reader, path, place, section)
        text = reader.text(path, start, end)
        return Passage(number=number, heading=reader.heading(path, number), text=text), start, end

    found.extend(quote(path, chunks) for path in paths)
    if first_page and paths:
        (passage, start, end), path = found[0], paths[0]
        by_chunk = bool(quoted) and path in chunks
        # Quoted by its chunk: its place by words, if words found it; else its best chunk.
        found_too, other = (ranked.by_words, {}) if by_chunk else (ranked.nearest, ranked.nearest)
        if path in found_too:
            also, after, before = quote(path, other)
            apart = max(start, after) >= min(end, before)
            # Words found by the title alone leave the place by words at the body's start.
            worded = not by_chunk or question_words(planned).search(folded(also.text))
            if apart and worded:
                same = also.number == passage.number
                line = responses.ALSO.format(
                    number=also.number, heading="" if same else responses.headed(also)
                )
                text = f"{passage.text.rstrip('\n')}\n\n{line}\n{also.text}"
                found[0] = (replace(passage, text=text), start, end)
    return [passage for passage, _, _ in found]


def reranked(reader: Reader, asked: Asked, ranked: Ranking, reranking: Reranking | None) -> Ranking:
    """Reorder the documents after those named, as many as the reranking's depth, by score.

    A page that continues another keeps the order that its cursor carries, reranked or
    not, and asks nothing. A first page asks the reranking server about the next
    documents, each by its title, the heading of its section and BODY characters about
    its best place (``place_of``); with fewer than two, or gated where the searches do
    not ``disagree``, it asks nothing and says nothing. A reranking that fails keeps the
    order given, and the note says why. Sorted by a date, nothing moves.
    Raises UnanswerableError for a cursor whose order passes the documents now found.
    """
    if asked.sort != "relevance" or (asked.order is None and reranking is None):
        return ranked
    start = ranked.pinned
    order = asked.order
    if order is None:
        candidates = ranked.paths[start : start + reranking.depth]
        agree = reranking.gated and not disagree(
            start, {path: at for path, (at, _) in ranked.by_words.items()}, ranked.by_meaning
        )
        if len(candidates) < DEPTHS.start or agree:
            return ranked
        indexed = {entry.path: entry for entry in reader.indexed_documents(paths=candidates)}
        texts = []
        for path in candidates:
            number, place = place_of(reader, ranked.matched, asked.planned, path)
            first, last = around(place, reader.bounds(path)[number - 1], BODY_CHARS)
            title, heading = indexed[path].front.title, reader.heading(path, number)
            texts.append(
                f"{title[:TITLE_CHARS]}\n{heading[:HEADING_CHARS]}\n"
                f"{reader.text(path, first, last)}"
            )
        reordering = reranking.reorder(asked.query, texts)
        if reordering.order is None:
            return replace(ranked, note=f"{ranked.note}{UNRERANKED}{reordering.reason}.")
        order = reordering.order
    if len(ranked.paths) < start + len(order):
        message = "cursor: the ranking changed since; call again without the cursor"
        raise UnanswerableError(message)
    moved = ranked.paths[start : start + len(order)]
    paths = [
        *ranked.paths[:start],
        *(moved[place] for place in order),
        *ranked.paths[start + len(order) :],
    ]
    return replace(ranked, paths=paths, order=order)


def checked(filters: SearchFilters | None) -> dict[str, str]:
    """Refuse a filter that is not one, or a value too long; give the filters given."""
    given: dict[str, str] = {**(filters or {})}
    if unknown := sorted(set(given) - SearchFilters.__optional_keys__):
        valid = ", ".join(sorted(SearchFilters.__optional_keys__))
        message = f"filters: no {', '.join(unknown)}; the filters are {valid}"
        raise UnanswerableError(message)
    bounded(**{name: (value, LONGEST["value"]) for name, value in given.items()})
    return given


def narrowed(reader: Reader, given: Mapping[str, str]) -> Filters:
    """Give the filters as the index holds their values, refusing one that no document has."""
    names = ("source", "status", "label", "subtype")
    dates = (
        *("updated_after", "updated_before", "created_after", "created_before"),
        *("commented_after", "commented_before"),
    )
    return Filters(
        scope=scope_of(reader, given.get("scope")),
        **{name: canonical(reader, name, given.get(name)) for name in names},
        **{name: who(reader, name, given.get(name)) for name in PERSON_FILTERS},
        **{name: instant(name, given.get(name)) for name in dates},
    )


# Each filter that names a person, and the role it keeps them in: person, any; then
# each role, by its name.
PERSON_FILTERS: dict[str, str | None] = {"person": None, **{role: role for role in ROLES}}


def who(reader: Reader, name: str, value: str | None) -> str | None:
    """Find the person whom a filter names, by their id or any name that a source writes.

    Only the persons with a document in the filter's role, by PERSON_FILTERS, count.
    Refuse a value that none holds there, listing the role's names, and one that several
    hold, listing them.
    """
    if value is None:
        return None
    role, wanted = PERSON_FILTERS[name], name_key(value)
    ids = [value] if PERSON_ID.fullmatch(value) else reader.persons(wanted)
    found = [
        each for each in map(reader.person, ids) if each and (role is None or role in each.roles)
    ]
    written = written_key(value)
    exact = [
        each
        for each in found
        if written != wanted
        and written in {written_key(spelling.name) for spelling in each.person.spellings}
    ]
    if len(found) == 1 or len(exact) == 1:
        return (exact or found)[0].person.id
    quoted = json.dumps(value, ensure_ascii=False)
    if found:
        message = f"{name}: {quoted} names {len(found)} persons; give the id of one:"
        found.sort(key=lambda each: (-sum(each.sources.values()), each.person.id))
        listed = "\n".join(responses.activity(each) for each in found[: responses.NAMES])
        rest = len(found) - responses.NAMES
        more = f"({rest} more are not shown.)" if rest > 0 else ""
        raise UnanswerableError(responses.answer(message, listed, more))
    message = f"{name}: no document has {quoted}; the valid values:"
    valid = [candidate for candidate, _ in reader.values(name)]
    listed = sorted(valid, key=lambda each: wanted not in name_key(each))
    raise UnanswerableError(responses.refusal(message, listed[:VALUES_SHOWN], len(valid)))


def about(reader: Reader, filters: Filters, paths: Sequence[str]) -> tuple[str, dict[str, str]]:
    """Write the person that ``person`` narrows to, and their roles on each document shown.

    The person as ``responses.person`` writes them, then a blank line, with those perhaps
    the same, found by each ``persons.first_word`` of their names; then their roles by path,
    as ``responses.roles`` says them. Nothing without that filter.
    """
    if filters.person is None:
        return "", {}
    found = reader.person(filters.person)
    words = sorted({first_word(spelling.name) for spelling in found.person.spellings})
    moved = [
        (word, reader.persons(word, BY_NAME))
        for word in words
        if not reader.persons(word, identified=True)
    ]
    alike = [
        (word, reader.person(ids[0]))
        for word, ids in moved
        if len(ids) == 1 and ids[0] != filters.person
    ]
    others = [
        (
            next(each.name for each in other.person.spellings if each.name_key == word),
            other.person.id,
        )
        for word, other in alike
        if other
    ]
    held = reader.roles(filters.person, paths)
    roles = {path: responses.roles(found.person.name, each) for path, each in held.items()}
    return f"{responses.person(found, others)}\n\n", roles


def bounded(**values: tuple[str | None, int]) -> None:
    """Refuse an argument longer than its limit, naming it."""
    for name, (value, limit) in values.items():
        if value is not None and len(value) > limit:
            message = f"{name}: at most {limit} characters"
            raise UnanswerableError(message)


def canonical(reader: Reader, name: str, value: str | None) -> str | None:
    """Find the value that the index holds for a filter, without regard to case or accents.

    Values compare as hits show them, their spaces collapsed, composed and casefolded,
    then decomposed without the combining diacritical marks of U+0300 to U+036F and
    casefolded again: a Hangul syllable keeps its letters, a kana its voicing mark; its
    brackets stay as written, where a name's key writes an annotation alike
    (``persons.written_key``). Refuse a value that no document has, or that several have
    but for accents alone, listing the valid ones.
    """
    if value is None:
        return None

    def shown(text: str) -> str:
        return unicodedata.normalize("NFC", " ".join(text.split())).casefold()

    def plain(text: str) -> str:
        decomposed = unicodedata.normalize("NFKD", shown(text))
        return "".join(char for char in decomposed if not "\u0300" <= char <= "\u036f").casefold()

    valid = [candidate for candidate, _ in reader.values(name)]
    wanted = plain(value)
    found = [each for each in valid if plain(each) == wanted]
    cased = [each for each in found if shown(each) == shown(value)]
    if len(found) == 1:
        return found[0]
    if cased:
        return value if value in cased else cased[0]
    message = f"{name}: no document has {json.dumps(value, ensure_ascii=False)}; the valid values:"
    listed = sorted(valid, key=lambda each: wanted not in plain(each))
    raise UnanswerableError(responses.refusal(message, listed[:VALUES_SHOWN], len(valid)))


def scope_of(reader: Reader, value: str | None) -> str | None:
    """Find a scope as the index holds it, as ``canonical`` finds a value: whole, or its key."""
    return canonical(reader, "scope" if value is None or ":" in value else "scope key", value)


def sole_scope(listed: Sequence[IndexedDocument]) -> str | None:
    """Give the one scope, whole, that these documents hold; None for none.

    Raises UnanswerableError naming each scope with its source, as browse asks for one,
    when they hold several, or one that several sources hold.
    """
    held = sorted({(entry.front.scope, entry.front.source) for entry in listed})
    if len(held) > 1:
        named = [f"{each} ({source})" for each, source in held]
        message = "scope: several scopes match; give one whole, and its source if need be:"
        raise UnanswerableError(responses.refusal(message, named[:VALUES_SHOWN], len(named)))
    return held[0][0] if held else None


def instant(name: str, value: str | None) -> datetime | None:
    """Read an ISO 8601 date or time; a date is its midnight, a time without offset UTC."""
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
        return (moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment).astimezone(UTC)
    except ValueError, OverflowError:
        message = f"{name}: an ISO 8601 date or time, such as 2026-10-01 or 2026-10-01T09:00Z"
        raise UnanswerableError(message) from None


def start_of(cursor: str | None, build: str) -> int:
    """Read a cursor that an answer gave: an offset, for that build of the index."""
    if cursor is None:
        return 0
    offset, _, built = cursor.partition("@")
    if not offset.isascii() or not offset.isdigit() or not built:
        message = "cursor: give the one that the previous answer ended with"
        raise UnanswerableError(message)
    if built != build[:CURSOR_BUILD]:
        message = "cursor: the index was rebuilt since; call again without the cursor"
        raise UnanswerableError(message)
    return int(offset)


def continued(cursor: str | None, build: str) -> tuple[int, tuple[int, ...] | None]:
    """Read a cursor of search or ask: its offset, and the order of the documents reranked.

    The order is None for no cursor, a first page, and empty for a cursor that carries
    none. Refuses a cursor not given, as ``start_of`` does.
    """
    try:
        base, order = split_order(cursor)
    except ValueError:
        message = "cursor: give the one that the previous answer ended with"
        raise UnanswerableError(message) from None
    return start_of(base, build), order


def cursor_at(offset: int, build: str) -> str:
    """Write the cursor that continues a list at ``offset``, for this build of the index."""
    return f"{offset}@{build[:CURSOR_BUILD]}"


def clamp(value: int, limits: tuple[int, int]) -> int:
    """Bring a number within its limits, both included."""
    return max(limits[0], min(value, limits[1]))


class Shown(Record):
    """A document ranked for a query, with the section a search shows for it."""

    path: str
    ref: str
    section: int
    text: str  # the section's text, or the passage quoted, as the body holds it
    snippet: str = ""  # what a search's hit shows of it


class Library:
    """The tools that the server offers, over one index."""

    def __init__(
        self,
        index: SqliteIndex,
        docs: Path,
        meaning: Meaning | None = None,
        mode: Mode = "lexical",
        reranking: Reranking | None = None,
    ) -> None:
        """Answer from ``index``, built from the mirror at ``docs``."""
        self._index = index
        self._docs = docs
        self._meaning = meaning
        self._mode = mode
        self._reranking = reranking

    def rerank_with(self, reranking: Reranking | None) -> Library:
        """Give a library over the same index, reranking through ``reranking``, for evaluations."""
        return Library(self._index, self._docs, self._meaning, self._mode, reranking)

    def in_mode(self, mode: Mode) -> Library:
        """Give a library over the same index, searching and asking in ``mode``, for evaluations."""
        return Library(self._index, self._docs, self._meaning, mode, self._reranking)

    @contextmanager
    def _reading(self) -> Iterator[Reader]:
        try:
            with self._index.reading() as reader:
                yield reader
        except UnavailableIndexError as error:
            raise UnanswerableError(str(error)) from None

    def _find(self, reader: Reader, ref: str) -> IndexedDocument | None:
        """Find a document by path, else by ref, else by address; None for none.

        Raises UnanswerableError, listing their refs, for a ref or an address that names
        several documents, as a key or id alone may.
        """
        path = ref.strip()
        found = reader.indexed_documents(paths=[path], refs=[path])
        exact = [entry for entry in found if entry.path == path]
        if not found and not DOCUMENT_ID.fullmatch(path):
            named = identifiers(path, [source for source, _ in reader.values("source")])
            cited = [*named.keys[:1], *named.ids[:1]]
            # A ref within the text finds what it finds alone, never its key elsewhere.
            found = [
                entry
                for entry in reader.indexed_documents(refs=named.refs[:1] or cited)
                if named.refs or (entry.front.key or entry.front.id) in cited
            ]
        if len(found) > 1 and not exact:
            listed = sorted(entry.front.ref for entry in found)
            message = (
                f"ref: {json.dumps(path, ensure_ascii=False)} names several documents; give one:"
            )
            raise UnanswerableError(responses.refusal(message, listed, len(listed)))
        return (exact or found or [None])[0]

    def search(
        self,
        query: str = "",
        filters: SearchFilters | None = None,
        sort: Sort = "relevance",
        limit: int = SEARCH_LIMIT,
        cursor: str | None = None,
    ) -> str:
        """Search the offline mirror of Confluence, Jira and the work log, the best first.

        Words match without regard to case or accents; issue keys, page ids and page
        addresses in the query put their documents first. With sort="updated" or
        "created" and no query, lists the newest by that date.
        """
        given = checked(filters)
        bounded(query=(query, LONGEST["query"]), cursor=(cursor, LONGEST["cursor"]))
        planned = plan_query(query)
        with self._reading() as reader:
            built_at, build = reader.built_at(), reader.build()
            (offset, order), size = continued(cursor, build), clamp(limit, SEARCH_LIMITS)
            kept = narrowed(reader, given)
            if not planned.words and sort == "relevance":
                return responses.answer(NO_WORDS)
            ranked = Ranking(paths=[], whole=True)
            if planned.words:
                asked = Asked(
                    query=query,
                    planned=planned,
                    filters=kept,
                    sort=sort,
                    mode=self._mode,
                    order=order,
                )
                first = ranking(reader, self._meaning, asked)
                ranked = reranked(reader, asked, first, self._reranking)
                total = len(ranked.paths)
                paths = ranked.paths[offset : offset + size]
                shown = sorted(
                    reader.indexed_documents(paths=paths), key=lambda e: paths.index(e.path)
                )
            else:
                total, shown = reader.recent(kept, sort, offset, size)
            # On the call's span, the SDK's: the mode, the documents found, whether words
            # stood in for meaning. Said here, as the docstring is the agent's to read.
            trace.get_current_span().set_attributes(
                {
                    "kb_mcp.mode": self._mode,
                    "kb_mcp.hits": total,
                    "kb_mcp.fallback": bool(ranked.note),
                    "kb_mcp.reranked": bool(ranked.order),
                }
            )
            items, places = [], []
            person, held = about(reader, kept, [entry.path for entry in shown])
            for number, entry in enumerate(shown, offset + 1):
                passage = snippet_of(reader, entry, ranked, planned)
                places.append({"ref": entry.front.ref, "section": passage.number})
                snippet = replace(passage, text=responses.short(passage.text, responses.SNIPPET))
                items.append(responses.hit(number, entry, snippet, ranked, held.get(entry.path)))

        def more(count: int) -> str:
            after = cursor_at(offset + count, build) + written(ranked.order)
            return responses.call(
                self.search, query=query, filters=filters, sort=sort, limit=limit, cursor=after
            )

        # The notes lengthen the header, and the as-of line and a person the block's start:
        # the hits make room for them.
        start = responses.as_of_days(shown) + person
        notes = responses.notes(ranked, planned, first=not offset)
        allowed = responses.budget(limit, SEARCH_LIMIT) - responses.tokens(notes + start)
        count, footer = responses.page(items, total - offset, allowed, more)
        span = responses.span(offset, count, built_at)
        header = responses.found(ranked, len(planned.words), total, span + notes)
        content = responses.as_of_days(shown[:count]) + person + "\n\n".join(items[:count])
        SHOWN.get([]).extend(places[:count])
        return responses.answer(header, content, footer)

    def ask(
        self,
        question: str,
        filters: SearchFilters | None = None,
        max_passages: int = ASK_PASSAGES,
        cursor: str | None = None,
    ) -> str:
        """Answer a question from the offline mirror with passages to quote, the best first.

        Ask in words; issue keys and page ids in the question put their documents first.
        Each passage is the part of a document that answers best, verbatim. filters
        narrow as search's do.
        """
        answer, pairs, ranked = self._asked(question, filters, max_passages, cursor, self._mode)
        # On the call's span, the SDK's, as for search: the mode, the documents found,
        # whether words stood in for meaning, and the passages quoted.
        trace.get_current_span().set_attributes(
            {
                "kb_mcp.mode": self._mode,
                "kb_mcp.hits": len(ranked.paths),
                "kb_mcp.fallback": bool(ranked.note),
                "kb_mcp.reranked": bool(ranked.order),
                "kb_mcp.passages": len(pairs),
            }
        )
        SHOWN.get([]).extend(
            {"ref": entry.front.ref, "section": passage.number} for entry, passage in pairs
        )
        return answer

    def _asked(
        self,
        question: str,
        filters: SearchFilters | None,
        max_passages: int,
        cursor: str | None,
        mode: Mode,
    ) -> tuple[str, list[tuple[IndexedDocument, Passage]], Ranking]:
        """Write ask's answer in a mode; give the documents and passages quoted, and the ranking."""
        given = checked(filters)
        bounded(question=(question, LONGEST["query"]), cursor=(cursor, LONGEST["cursor"]))
        planned = plan_query(question)
        with self._reading() as reader:
            built_at, build = reader.built_at(), reader.build()
            offset, order = continued(cursor, build)
            kept = narrowed(reader, given)
            asked = Asked(
                query=question,
                planned=planned,
                filters=kept,
                sort="relevance",
                mode=mode,
                order=order,
            )
            if not planned.words:
                return responses.answer(NO_QUESTION), [], Ranking(paths=[], whole=True)
            ranked = reranked(reader, asked, ranking(reader, self._meaning, asked), self._reranking)
            paths = ranked.paths[offset : offset + clamp(max_passages, ASK_PASSAGES_LIMITS)]
            indexed = {entry.path: entry for entry in reader.indexed_documents(paths=paths)}
            chosen = passages(reader, ranked, planned, paths, first_page=not offset)
            person, held = about(reader, kept, paths)
        pairs = [(indexed[path], passage) for path, passage in zip(paths, chosen, strict=True)]
        items = [
            responses.hit(number, entry, passage, ranked, held.get(entry.path))
            for number, (entry, passage) in enumerate(pairs, offset + 1)
        ]

        def more(count: int) -> str:
            after = cursor_at(offset + count, build) + written(ranked.order)
            return responses.call(
                self.ask,
                question=question,
                filters=filters,
                max_passages=max_passages,
                cursor=after,
            )

        entries = [entry for entry, _ in pairs]
        start = responses.as_of_days(entries) + person
        notes = responses.notes(ranked, planned, first=not offset)
        allowed = responses.budget(max_passages, ASK_PASSAGES) - responses.tokens(notes + start)
        total = len(ranked.paths)
        count, footer = responses.page(items, total - offset, allowed, more)
        span = responses.span(offset, count, built_at)
        header = responses.found(ranked, len(planned.words), total, span + notes)
        content = responses.as_of_days(entries[:count]) + person + "\n\n".join(items[:count])
        return responses.answer(header, content, footer), pairs[:count], ranked

    def quoted(self, question: str, mode: Mode) -> list[Shown]:
        """Give the passages of ask's first answer at its defaults, in a mode, for an evaluation."""
        return [
            Shown(path=entry.path, ref=entry.front.ref, section=passage.number, text=passage.text)
            for entry, passage in self._asked(question, None, ASK_PASSAGES, None, mode)[1]
        ]

    def scope_of(self, scope: str) -> str:
        """Give a scope as the index holds it, as ``scope_of`` does; refuse one it lacks."""
        with self._reading() as reader:
            return scope_of(reader, scope) or ""

    def sole_scope(self, scope: str, source: str | None = None) -> tuple[str, str | None]:
        """Give the one scope, whole, that browse lists for ``scope`` in ``source``, and the source.

        Each as the index holds it. Refuses as browse does, and a source that holds no
        such scope.
        """
        with self._reading() as reader:
            kept = Filters(
                source=canonical(reader, "source", source), scope=scope_of(reader, scope)
            )
            held = sole_scope(reader.listing(kept))
        if held is None:
            message = f"source: {kept.source} holds no {kept.scope}"
            raise UnanswerableError(message)
        return held, kept.source

    def resolve(self, ref: str) -> str | None:
        """Find a document's path by its id, key, address or path, as read does."""
        with self._reading() as reader:
            found = self._find(reader, ref)
        return None if found is None else found.path

    def cited(self, ref: str) -> str | None:
        """Find the path of a cited document as ``resolve`` does; None for none or several."""
        with self._reading() as reader:
            try:
                found = self._find(reader, ref)
            except UnanswerableError:  # a ref of several documents
                return None
        return None if found is None else found.path

    def ranked(self, query: str, mode: Mode, limit: int = SEARCH_LIMIT) -> tuple[list[Shown], str]:
        """Rank documents for a query as search does, in a mode, for an evaluation.

        Give the first ``limit``, and the note saying why meaning, or reranking, was not used.
        """
        planned = plan_query(query)
        with self._reading() as reader:
            asked = Asked(
                query=query, planned=planned, filters=Filters(), sort="relevance", mode=mode
            )
            ranked = reranked(reader, asked, ranking(reader, self._meaning, asked), self._reranking)
            indexed = {
                entry.path: entry for entry in reader.indexed_documents(paths=ranked.paths[:limit])
            }
            shown = []
            for path in ranked.paths[:limit]:
                passage = snippet_of(reader, indexed[path], ranked, planned)
                start, end = reader.bounds(path)[passage.number - 1]
                shown.append(
                    Shown(
                        path=path,
                        ref=indexed[path].front.ref,
                        section=passage.number,
                        text=reader.text(path, start, end),
                        snippet=responses.short(passage.text, responses.SNIPPET),
                    )
                )
        return shown, ranked.note

    def read(
        self,
        ref: str,
        section: int | None = None,
        offset: int | None = None,
        find: str | None = None,
        max_chars: int = READ_CHARS,
    ) -> str:
        """Read a mirrored document, or one of its sections, from a character offset.

        ref: as answers cite it, its source then its key or id, such as jira:PRB-12; its
        key or id alone, where no other document has it; a page or issue address; or a
        path in the mirror.
        find: words; opens where they are best held, in the section given else in the best.
        A long document comes in slices, each ending with the call that reads on.
        """
        bounded(ref=(ref, LONGEST["ref"]), find=(find, LONGEST["query"]))
        planned = plan_query(find or "")
        if find is not None and (offset is not None or not planned.words):
            message = (
                "find or offset, not both: drop offset to open at the words,"
                " or find to read from the offset"
                if offset is not None
                else "find: no word to search; give the words to look for,"
                " or read(ref) to open it whole"
            )
            raise UnanswerableError(message)
        with self._reading() as reader:
            entry = self._find(reader, ref)
            if entry is None:
                return responses.answer(NOT_MIRRORED)
            built_at, bounds, front = reader.built_at(), reader.bounds(entry.path), entry.front
            browsed = responses.call(
                self.browse, scope=front.scope, parent=front.ref, source=front.source
            )
            # find takes a section too, its best, of which a container has none.
            asked = section if section is not None or find is None else 1
            if asked is not None and not 1 <= asked <= len(bounds):
                message = (
                    f"section: 1 to {len(bounds)} for this document"
                    if bounds
                    else "section: none, for a container, which has no body"
                    if find is None
                    else f"find: {front.ref} is a container, with no body;"
                    f" {browsed} lists what it holds"
                )
                raise UnanswerableError(message)
            if find is not None:
                given = section
                section, place = place_of(reader, {}, planned, entry.path, given)
                held = reader.text(entry.path, *bounds[section - 1])
                if not question_words(planned).search(
                    folded(held.removeprefix(f"# {front.title}\n") if section == 1 else held)
                ):
                    message = (
                        f"find: {front.ref} holds none of {', '.join(planned.words)}"
                        f"{f' in section {given}' if given else ''};"
                        " read(ref) opens it whole, search() finds by words"
                    )
                    raise UnanswerableError(message)
                (offset, _) = quote_by_words(
                    reader,
                    entry.path,
                    place,
                    bounds[section - 1],
                    min(PASSAGE_CHARS, clamp(max_chars, CHARS_LIMITS)),
                )
            start, end = bounds[section - 1] if section else (0, entry.length)
            begin = start if offset is None else offset
            if begin != start and not start < begin < end:
                message = f"offset: {start} to {max(start, end - 1)} here"
                raise UnanswerableError(message)
            last = min(end, begin + clamp(max_chars, CHARS_LIMITS))
            text = reader.text(entry.path, begin, last)
            others = [
                each for each in (front.parent, *(link.document for link in front.links)) if each
            ]
            refs = {
                document_id(other.front.source, other.front.id): other.front.ref
                for other in reader.indexed_documents(refs=others)
            }
            scope = (
                [] if bounds else reader.listing(Filters(source=front.source, scope=front.scope))
            )
        frame = responses.metadata(entry, refs, whole=begin == 0)
        if not bounds:  # a container: its children stand for its body
            itself = document_id(front.source, front.id)
            listed = [each for each in scope if each.front.parent == itself]
            frame += "\n\n" + responses.children(listed, browsed)
        later = responses.call(
            self.read, ref=front.ref, section=section, offset=end, max_chars=max_chars
        )
        allowed = responses.budget(max_chars, READ_CHARS) - responses.RESERVE
        stop = begin + responses.cut(text, allowed - responses.tokens(frame + later))
        footer = ""
        if stop < end:
            onward = responses.call(
                self.read, ref=front.ref, section=section, offset=stop, max_chars=max_chars
            )
            footer = f"More: {onward}"
        elif section and section < len(bounds):
            footer = (
                f"Next section: {responses.call(self.read, ref=front.ref, section=section + 1)}"
            )
        part = f", section {section} of {len(bounds)}" if section else ""
        header = (
            f"Characters {begin} to {stop} of {entry.length}{part}."
            f" Index built {responses.stamp(built_at)}."
        )
        SHOWN.get([]).append({"ref": front.ref, "section": section})
        return responses.answer(header, f"{frame}\n\n{text[: stop - begin]}", footer)

    def browse(
        self,
        scope: str | None = None,
        parent: str | None = None,
        source: str | None = None,
        limit: int = BROWSE_LIMIT,
        cursor: str | None = None,
    ) -> str:
        """List the documents of a scope in tree order, or those under a parent.

        scope: as status() names it, such as space:ENG, or its key alone; source narrows
        it when several sources hold it. parent is a ref or an address within it.
        Bracketed lines name ancestors that are not listed there.
        """
        bounded(scope=(scope, LONGEST["value"]), source=(source, LONGEST["value"]))
        bounded(parent=(parent, LONGEST["ref"]), cursor=(cursor, LONGEST["cursor"]))
        with self._reading() as reader:
            if scope is None:
                scopes = [each for each, _ in reader.values("scope")]
                message = "browse: give a scope, one of:"
                raise UnanswerableError(
                    responses.refusal(message, scopes[:VALUES_SHOWN], len(scopes))
                )
            built_at, build = reader.built_at(), reader.build()
            offset = start_of(cursor, build)
            kept = Filters(
                source=canonical(reader, "source", source), scope=scope_of(reader, scope)
            )
            listed = reader.listing(kept)
            ids = {document_id(entry.front.source, entry.front.id) for entry in listed}
            # The parents not listed that the index holds, documents of other scopes, each
            # with its own parent, climbing until a parent is listed, not mirrored or met.
            elsewhere: dict[str, str | None] = {}
            outside = {each.front.parent for each in listed} - ids - {None}
            while outside:
                found = reader.indexed_documents(refs=sorted(outside))
                elsewhere |= {
                    document_id(other.front.source, other.front.id): other.front.parent
                    for other in found
                }
                outside = {other.front.parent for other in found} - ids - elsewhere.keys() - {None}
            top = None if parent is None else self._find(reader, parent)
        # Refuses several scopes, or one of several sources; the scope itself is not
        # needed, as ``listed`` holds that one scope's documents alone.
        sole_scope(listed)
        if parent is not None and top not in listed:
            return responses.answer(NOT_MIRRORED)
        # Ties go by path: pages of results need one order from call to call.
        pairs = tree_order(listed, elsewhere)
        base = next((path for path, entry in pairs if entry == top), ())
        pairs = [pair for pair in pairs if pair[0][: len(base)] == base and pair[0] != base]
        size = clamp(limit, BROWSE_LIMITS)
        items = responses.tree(pairs[offset : offset + size], len(base))

        def more(count: int) -> str:
            after = cursor_at(offset + count, build)
            return responses.call(
                self.browse, scope=scope, parent=parent, source=source, limit=limit, cursor=after
            )

        allowed = responses.budget(limit, BROWSE_LIMIT)
        count, footer = responses.page(items, len(pairs) - offset, allowed, more)
        header = f"Documents in tree order: {len(pairs)}; {responses.span(offset, count, built_at)}"
        return responses.answer(header, "\n".join(items[:count]), footer)

    def status(self) -> str:
        """Say what the offline mirror holds, and when its index was built."""
        with self._reading() as reader:
            state = reader.index_status()
        return responses.status(state, self._docs)
