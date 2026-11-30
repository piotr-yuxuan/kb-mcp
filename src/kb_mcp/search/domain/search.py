"""Search's pure rules, and what the index hands back.

How a query becomes expressions for the index, how a body is cut into sections, and in
which order a scope is browsed. Nothing here reads a file or the index:
``search.reader`` runs the expressions and returns these types.
"""

from __future__ import annotations

import re
import string
import unicodedata
from typing import TYPE_CHECKING

from kb_mcp.kernel.names import IDENTIFIER, ISSUE_KEY, SOURCE_NAME
from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import document_id

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from datetime import datetime

    from kb_mcp.search.index import IndexedDocument, Score, Sort


WORD = re.compile(r"[^\W_]+")
MAX_WORDS = 10
# How many words a query may have for its whole phrase to be scored too.
PHRASE_WORDS = range(2, 17)
# Function words of English and French, the languages of the corpus; elided French
# articles (l', d', qu') come out of the split as single letters. A word of both
# languages is listed once.
STOP_WORDS = frozenset(
    WORD.findall(
        # English
        "a an and are as at be been but by can could did do does for from had has have how i if in"
        " into is it its me my of on or our so than that the their them then there these they this"
        " those to was we were what when where which who whom why will with would you your"
        # French
        " au aux avec c ce ces cette comment d dans de des du elle elles en est et il ils j je l la"
        " le les leur leurs lui m ma mais mes mon n ne nos notre nous ou où par pas pour qu quand"
        " que quel quelle quelles quels qui quoi s sa se ses son sont sur t ta te tes ton tu un une"
        " vos votre vous y à"
    )
)
# An issue key in any case, not inside a longer word; the domain's rule then checks it.
KEY_IN_TEXT = re.compile(r"(?<![\w-])[A-Za-z][A-Za-z0-9_]*-[0-9]+(?![\w-])")
# What reads as a ref, a source in any case then a key or id, standing alone: not after
# an address's scheme or a dot of its host, which would read alike, and whole, never its
# key or id cut short before a letter, a digit or a hyphen.
REF_IN_TEXT = re.compile(
    rf"(?<![\w/.:-])(?i:({SOURCE_NAME.pattern})):({IDENTIFIER.pattern})(?![\w-])"
)
# The id in the address of a page or a blog post, as the site's address bar shows it.
ID_IN_ADDRESS = re.compile(r"(?:/pages/|[?&]pageId=|/blog/[0-9]{4}/[0-9]{2}/[0-9]{2}/)([0-9]+)")
NUMBER = re.compile(r"([0-9]+)")
# Reciprocal rank fusion's constant: a document's share of a list is 1 / (FUSION + rank).
FUSION = 20
# The places, from the first, within which both searches make a document a strong match.
STRONG_PLACE = 3
# The places that an archived document moves down in a ranking by relevance.
ARCHIVED_DROP = 3
# A document's place in its scope's tree: each node from the top down to the document,
# its title and, for a listed document, its path; empty for an ancestor not listed.
Place = tuple[tuple[str, str], ...]


class Identifiers(Record):
    """The refs, issue keys and page ids that a text names, each kind in its order."""

    refs: tuple[str, ...]
    keys: tuple[str, ...]
    ids: tuple[str, ...]  # those of addresses first
    named: tuple[str, ...]  # every one of them, in the order of its first mention


class Plan(Record):
    """What the index is asked for one query.

    ``match`` joins the words with OR, to find a document's best section.
    """

    words: tuple[str, ...]
    expressions: tuple[str, ...]
    match: str
    dropped: int  # words beyond MAX_WORDS, not searched


def quote(text: str) -> str:
    """Make a text one FTS5 string: the index tokenises it, and reads no operator in it."""
    return '"' + text.replace('"', '""') + '"'


def identifiers(text: str, sources: Collection[str] = ()) -> Identifiers:
    """Find the refs, the issue keys, in any case, and the page ids that a text names.

    A ref is one of ``sources``, in any case, then a key or id, as answers cite a
    document, given with its source in lower case; its key or id is not named apart. A
    page id is a number standing alone between spaces, punctuation aside, or the id in a
    page's address; those of addresses come first.
    """
    refs = [
        (found.start(), f"{found[1].lower()}:{found[2]}")
        for found in REF_IN_TEXT.finditer(text)
        if found[1].lower() in sources
    ]
    # Each ref blanked to its length, so that every other name keeps its place.
    rest = REF_IN_TEXT.sub(
        lambda found: " " * len(found[0]) if found[1].lower() in sources else found[0], text
    )
    upper = ((found.start(), found[0].upper()) for found in KEY_IN_TEXT.finditer(rest))
    keys = [(at, key) for at, key in upper if ISSUE_KEY.fullmatch(key)]
    words = re.finditer(r"\S+", rest)
    alone = ((found.start(), found[0].strip(string.punctuation)) for found in words)
    ids = [
        *((found.start(1), found[1]) for found in ID_IN_ADDRESS.finditer(rest)),
        *((at, word) for at, word in alone if word.isascii() and word.isdigit()),
    ]
    return Identifiers(
        refs=tuple(dict.fromkeys(ref for _, ref in refs)),
        keys=tuple(dict.fromkeys(key for _, key in keys)),
        ids=tuple(dict.fromkeys(each for _, each in ids)),
        named=tuple(dict.fromkeys(name for _, name in sorted([*refs, *keys, *ids]))),
    )


def plan_query(query: str) -> Plan:
    """Plan a query: its words, without stop words unless nothing else is left.

    The first MAX_WORDS distinct words are searched; the phrase counts when the query
    has PHRASE_WORDS words, stop words included.
    """
    tokens = [word.lower() for word in WORD.findall(unicodedata.normalize("NFC", query))]
    kept = list(dict.fromkeys(word for word in tokens if word not in STOP_WORDS))
    distinct = kept or list(dict.fromkeys(tokens))
    words = tuple(distinct[:MAX_WORDS])
    phrase = [quote(" ".join(tokens))] if len(tokens) in PHRASE_WORDS else []
    return Plan(
        words=words,
        expressions=(*(quote(word) for word in words), *phrase),
        match=" OR ".join(quote(word) for word in words),
        dropped=len(distinct) - len(words),
    )


def tree_key(path: tuple[str, ...]) -> tuple[tuple[str | int, ...], ...]:
    """Order tree paths depth first, names without regard to case, numbers as numbers."""
    return tuple(
        tuple(int(part) if index % 2 else part for index, part in enumerate(NUMBER.split(name)))
        for name in (name.casefold() for name in path)
    )


def tree_order(
    entries: Sequence[IndexedDocument], elsewhere: Mapping[str, str | None] | None = None
) -> list[tuple[Place, IndexedDocument]]:
    """Place each document of one scope in its tree; give them in tree order, with places.

    ``elsewhere`` maps the documents mirrored outside ``entries`` to their parents, by
    document id. Under a parent neither listed nor in ``elsewhere``, or under a work log's
    headings, a document sits below the listed document whose breadcrumb and title are the
    longest run of its breadcrumb from the top, where one alone has them; under a parent,
    the run leaves out the breadcrumb's last, its title. A loop of parents is cut where it
    closes, climbing from its first document in the order given, so that one listing gives
    one tree. Depth first by ``tree_key``, ties at each level by path.
    """
    by_id = {document_id(each.front.source, each.front.id): each for each in entries}
    titled: dict[tuple[str, ...], list[IndexedDocument]] = {}
    for each in entries:
        titled.setdefault((*each.front.breadcrumb, each.front.title), []).append(each)
    places: dict[str, Place] = {}
    outside = elsewhere or {}
    # Each document mirrored elsewhere: the listed document that its parents reach, if
    # any, and how many documents mirrored elsewhere lie on the way, itself included.
    above: dict[str, tuple[IndexedDocument | None, int]] = {}
    for start in outside:
        hops, at = 1, outside[start]
        while at in outside and hops <= len(outside):
            hops, at = hops + 1, outside[at]
        above[start] = (by_id.get(at or ""), hops)

    def place(entry: IndexedDocument, placing: frozenset[str]) -> Place:
        if entry.path not in places:
            front, placing = entry.front, placing | {entry.path}
            parent, unlisted = by_id.get(front.parent or ""), ()
            reached, hops = above.get(front.parent or "", (None, 0))
            crumbs = front.breadcrumb
            if parent is None and reached is not None and reached.path not in placing:
                parent, unlisted = reached, crumbs[max(len(crumbs) - hops, 0) :]
            elif parent is None or parent.path in placing:
                top = len(crumbs) - (front.parent is not None)
                sizes = range(0 if front.parent in outside else top, 0, -1)
                runs = ((size, titled.get(crumbs[:size], [])) for size in sizes)
                size, parent = next(
                    (
                        (size, run[0])
                        for size, run in runs
                        if len(run) == 1 and run[0].path not in placing
                    ),
                    (0, None),
                )
                unlisted = crumbs[size:]
            places[entry.path] = (
                *(place(parent, placing) if parent else ()),
                *((title, "") for title in unlisted),
                (front.title, entry.path),
            )
        return places[entry.path]

    placed = [(place(each, frozenset()), each) for each in entries]
    return sorted(
        placed,
        key=lambda pair: tuple(
            zip(
                tree_key(tuple(title for title, _ in pair[0])),
                (path for _, path in pair[0]),
                strict=True,
            )
        ),
    )


def rank(scores: Iterable[dict[str, Score]], pinned: Sequence[str], *, sort: Sort) -> list[str]:
    """Order the documents found: those pinned first, in their order, then the others.

    Ties go to the newest update, then the path. Only scores by words hold the created
    date: sorting by it a score without one raises ValueError.
    """
    total: dict[str, float] = {}
    dated: dict[str, Score] = {}  # a score of each document, for its dates
    for found in scores:
        for path, score in found.items():
            total[path] = total.get(path, 0.0) + score.relevance
            dated[path] = score

    def key(path: str) -> tuple[float, float, str]:
        score = dated[path]
        newest = -score.updated.timestamp()
        if sort == "relevance":
            return -total[path], newest, path
        if sort == "updated":
            return 0.0, newest, path
        if score.created is None:
            message = f"{path}: a score by meaning, which holds no created date"
            raise ValueError(message)
        return -score.created.timestamp(), newest, path

    first = list(dict.fromkeys(pinned))
    return [*first, *sorted((path for path in total if path not in first), key=key)]


def fuse(rankings: Iterable[Sequence[str]], updated: Mapping[str, datetime]) -> list[str]:
    """Merge rankings by reciprocal rank fusion: each list gives 1 / (FUSION + rank).

    Ties go to the newest update, then the path; ``updated`` holds every document.
    """
    score: dict[str, float] = {}
    for ranking in rankings:
        for rank, path in enumerate(ranking, 1):
            score[path] = score.get(path, 0.0) + 1 / (FUSION + rank)
    return sorted(score, key=lambda path: (-score[path], -updated[path].timestamp(), path))


def strong(*, named: bool, words_found: int, searched: int, by_words: int, by_meaning: int) -> bool:
    """Judge a document a strong match: named, found by every word, or high in both searches.

    ``words_found`` counts the searched words that found it; ``by_words`` and ``by_meaning``
    are its places from 1, 0 where that search left it out, high within STRONG_PLACE.
    """
    return (
        named
        or words_found == searched
        or (0 < by_words <= STRONG_PLACE and 0 < by_meaning <= STRONG_PLACE)
    )


def settle(
    paths: Sequence[str],
    pinned: int,
    keys: Mapping[str, str],
    archived: Collection[str],
    strong_paths: Collection[str],
) -> tuple[list[str], dict[str, tuple[str, ...]]]:
    """Give a ranking's order, one place per text, and the twins that each place stands for.

    A text takes the place of its best-ranked twin, those of one key in ``keys``, and is
    shown by its first twin not ``archived``, else by its first; the others are its
    twins, in rank order. None of the first ``pinned`` is folded: a later twin folds into
    the first of them. Then each archived document after them is placed as if ARCHIVED_DROP
    places lower, after the one it ties, but a strong text, whose best-ranked twin is in
    ``strong_paths``, never past one that is not.
    """
    places: list[list[str]] = []
    texts: dict[str, list[str]] = {}  # each text's place, by its key, else by its path
    for at, path in enumerate(paths):
        key = keys.get(path, path)
        if key in texts and at >= pinned:
            texts[key].append(path)
        else:
            places.append([path])
            texts.setdefault(key, places[-1])
    shown = [
        group[0] if at < pinned else next((p for p in group if p not in archived), group[0])
        for at, group in enumerate(places)
    ]

    def placed(at: int) -> tuple[int, bool]:
        if at < pinned or shown[at] not in archived:
            return at, False
        weaker = (k for k in range(at + 1, len(shown)) if places[k][0] not in strong_paths)
        stop = next(weaker, len(shown)) if places[at][0] in strong_paths else len(shown)
        return min(at + ARCHIVED_DROP, stop - 1), True

    twins = {
        path: tuple(p for p in group if p != path)
        for path, group in zip(shown, places, strict=True)
        if len(group) > 1
    }
    return [shown[at] for at in sorted(range(len(shown)), key=placed)], twins
