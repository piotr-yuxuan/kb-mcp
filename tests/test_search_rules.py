"""Search's pure rules: query plans, identifiers, sections and the order of trees."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest

from kb_mcp.search.domain import search as rules
from kb_mcp.search.domain.chunking import CHUNKERS, chunks
from kb_mcp.search.domain.reranking import disagree
from kb_mcp.search.domain.search import (
    MAX_WORDS,
    IndexedDocument,
    Score,
    Sort,
    fuse,
    identifiers,
    plan_query,
    quote,
    rank,
    sections,
    strong,
    tree_key,
    tree_order,
)
from tests.mirrors import MOMENT, issue, location, page

if TYPE_CHECKING:
    from kb_mcp.mirror.markdown import FrontMatter

LIMIT = 26
# The plan's length of a chunk, in characters.
LONGEST = 1200


def test_each_word_is_quoted_and_stop_words_go() -> None:
    """Function words of English and French are not searched; the others are quoted."""
    planned = plan_query("How do we rotate the Kafka credentials? Comment faire la rotation")
    assert planned.words == ("rotate", "kafka", "credentials", "faire", "rotation")
    assert planned.match == '"rotate" OR "kafka" OR "credentials" OR "faire" OR "rotation"'
    assert planned.expressions[:5] == tuple(f'"{word}"' for word in planned.words)


def test_a_query_of_stop_words_alone_is_searched_whole() -> None:
    """When nothing but stop words is left, they are searched rather than nothing."""
    assert plan_query("what is it").words == ("what", "is", "it")


def test_the_phrase_is_one_more_expression() -> None:
    """The query's words in order, stop words included, are scored as one phrase."""
    assert plan_query("rotate the key").expressions[-1] == '"rotate the key"'
    assert plan_query("kafka").expressions == ('"kafka"',)
    assert len(plan_query(" ".join(f"w{n}" for n in range(17))).expressions) == MAX_WORDS


@pytest.mark.parametrize(
    "query",
    ['"unclosed', "kafka*", "NEAR(a b)", "-minus", "(a OR", "title:x", "^start", "a AND NOT b"],
)
def test_no_operator_survives_the_plan(query: str) -> None:
    """Quotes, stars, NEAR, minus, brackets, columns and AND, OR, NOT become words."""
    for expression in plan_query(query).expressions:
        assert expression.startswith('"')
        assert expression.endswith('"')
        assert '"' not in expression[1:-1]


def test_words_beyond_the_limit_are_counted_not_searched() -> None:
    """The first MAX_WORDS distinct words are searched, and the rest are counted."""
    over = 3
    planned = plan_query(" ".join(f"word{n}" for n in range(MAX_WORDS + over)))
    assert planned.words == tuple(f"word{n}" for n in range(MAX_WORDS))
    assert planned.dropped == over


def test_a_quote_inside_a_string_is_doubled() -> None:
    """FTS5 reads a doubled quote as one quote inside a string."""
    assert quote('say "hi"') == '"say ""hi"""'


def test_keys_and_ids_are_found_in_text_and_addresses() -> None:
    """Keys in any case, numbers alone and the ids in page addresses are identifiers.

    The numbers of a key or a date are not page ids.
    """
    found = identifiers(
        "see proj-12 and PAY-7, page 196845 of 2026-10-20, "
        "https://x.atlassian.net/wiki/spaces/ENG/pages/229377/Some+page, "
        "https://x.atlassian.net/wiki/pages/viewpage.action?pageId=229999 "
        "https://x.atlassian.net/wiki/spaces/ENG/blog/2026/10/20/196900/News "
        "https://x.atlassian.net/browse/OPS-3?focusedCommentId=1"
    )
    assert found.keys == ("PROJ-12", "PAY-7", "OPS-3")
    assert found.ids == ("229377", "229999", "196900", "196845")
    assert found.refs == ()


def test_refs_as_answers_cite_them_are_found_and_name_nothing_alone() -> None:
    """A source then a key or id, standing alone, is a ref; what it holds is no key or id.

    Another word before a colon names no source: a key after it stays bare, and an id
    names nothing, as before refs. Nor is a ref within an address with its scheme; an
    address without one, whose host is a source's name and whose port follows, such as
    jira:8080/browse, reads as a ref, a cost accepted in review round 2.
    """
    found = identifiers(
        "see jira:PRB-12: fixed, (confluence:196845) and worklog:t-20261027-1; issue:PAY-9 "
        "page:196900 http://localhost:8080/x https://x.atlassian.net/browse/OPS-3",
        ("confluence", "jira", "worklog"),
    )
    assert found.refs == ("jira:PRB-12", "confluence:196845", "worklog:t-20261027-1")
    assert (found.keys, found.ids) == (("PAY-9", "OPS-3"), ())


@pytest.mark.parametrize(
    ("text", "refs"), [("jira:PRB-12/x", ("jira:PRB-12",)), ("jira:PRB-12é", ())]
)
def test_a_ref_is_never_cut_short(text: str, refs: tuple[str, ...]) -> None:
    """A ref is found whole, whatever follows it, or not at all: never its key cut short.

    What follows a key within a word, a letter, leaves no ref and no key.
    """
    found = identifiers(text, ("jira",))
    assert (found.refs, found.keys) == (refs, ())


def test_every_name_comes_in_the_order_of_its_first_mention() -> None:
    """Refs, keys and ids alike, wherever refs stand before them; a name again adds nothing."""
    found = identifiers(
        "jira:PRB-12 jira:PRB-14 PRB-13 196900 "
        "https://x.atlassian.net/wiki/spaces/ENG/pages/229377/X prb-13 jira:PRB-12",
        ("jira",),
    )
    assert found.named == ("jira:PRB-12", "jira:PRB-14", "PRB-13", "196900", "229377")
    assert found.ids == ("229377", "196900")


def test_a_ref_s_source_is_read_in_any_case() -> None:
    """A source written in capitals is that source, given in lower case; its key stays."""
    found = identifiers("see JIRA:PRB-12 and (Jira:PRB-13)", ("jira",))
    assert (found.refs, found.keys) == (("jira:PRB-12", "jira:PRB-13"), ())


def test_a_key_that_breaks_the_rule_is_not_a_key() -> None:
    """A single-letter project or a key inside a longer word is not an issue key."""
    assert identifiers("a-1 xPROJ-1y PROJ-1-2").keys == ()


def test_sections_give_back_the_body_exactly() -> None:
    """Cut before each heading; joined again, the sections are the body."""
    body = "Lead.\n# Title\n\nText.\r\n## Part one ##\nMore.\n### C#\nEnd"
    cut = sections(body)
    assert [section.heading for section in cut] == ["", "Title", "Part one", "C#"]
    assert [section.number for section in cut] == [1, 2, 3, 4]
    assert "".join(section.text for section in cut) == body
    assert all(body[section.start :].startswith(section.text) for section in cut)


def test_a_section_is_its_heading_line_then_its_body() -> None:
    """The heading line is kept apart, so that its words are not counted as body too."""
    first, second = sections("# Title\nLead.\n## Part\nText.")
    assert (first.head, first.body) == ("# Title\n", "Lead.\n")
    assert (second.head, second.body) == ("## Part\n", "Text.")
    assert sections("Lead only.")[0].head == ""


def test_headings_inside_fenced_code_do_not_cut() -> None:
    """A # line in a code block is code; the block ends at its own kind of fence."""
    body = "# Title\n````sh\n# not a heading\n```\n# still code\n````\n## After\n~~~\n# code\n~~~\n"
    assert [section.heading for section in sections(body)] == ["Title", "After"]


@pytest.mark.parametrize("line", ["#hashtag", "    # indented code", "\\# escaped"])
def test_lines_that_are_not_headings_do_not_cut(line: str) -> None:
    """A # without a space, four spaces of indent or an escape is not a heading."""
    assert len(sections(f"# Title\n{line}\n")) == 1


def test_an_empty_body_is_one_empty_section() -> None:
    """Every document has at least one section to open; a container's type gives none."""
    assert [(section.start, section.text) for section in sections("")] == [(0, "")]


def test_trees_list_depth_first_with_numbers_in_order() -> None:
    """A parent comes before its children, which come before its next sibling."""
    paths = [
        ("Home", "b"),
        ("Home",),
        ("Home", "A", "child"),
        ("PROJ-10",),
        ("Home", "A"),
        ("PROJ-2",),
        ("PROJ-2", "PROJ-11"),
        ("Home", "A B"),
    ]
    assert sorted(paths, key=tree_key) == [
        ("Home",),
        ("Home", "A"),
        ("Home", "A", "child"),
        ("Home", "A B"),
        ("Home", "b"),
        ("PROJ-2",),
        ("PROJ-2", "PROJ-11"),
        ("PROJ-10",),
    ]


def tree_refs(
    *fronts: FrontMatter, elsewhere: dict[str, str | None] | None = None
) -> list[tuple[str, ...]]:
    """Give each document's place in tree order: a listed node by its ref, others bracketed.

    The documents are listed at the paths of the data layout; ``elsewhere`` gives the
    parents mirrored outside them, as ``tree_order`` takes them.
    """
    entries = [
        IndexedDocument(path=location(front), front=front, length=0, sections=1) for front in fronts
    ]
    refs = {entry.path: entry.front.ref for entry in entries}
    return [
        tuple(refs.get(path, f"[{title}]") for title, path in place)
        for place, _ in tree_order(entries, elsewhere)
    ]


def test_parents_of_other_scopes_reach_a_listed_one_else_the_top() -> None:
    """Review round 3: climbed by their ids, never by titles, a loop among them cut.

    A chain that reaches a listed document places the child under it, the titles of the
    other scopes' parents bracketed, as many as the breadcrumb holds; a loop, or a chain
    that ends at a document not mirrored, places it at the top, though a listed document
    has the title above it.
    """
    places = tree_refs(
        issue("PRB-1", "Payments"),
        issue("PRB-2", "Looped", parent="jira:20001", breadcrumb=("X", "Y")),
        issue("PRB-3", "Cut", parent="jira:30001", breadcrumb=("Payments", "Z")),
        issue("PRB-4", "Short", parent="jira:40001", breadcrumb=("Only",)),
        elsewhere={
            "jira:20001": "jira:20002",
            "jira:20002": "jira:20001",
            "jira:30001": "jira:99999",
            "jira:40001": "jira:40002",
            "jira:40002": "jira:10001",
        },
    )
    assert sorted(places) == [
        ("[Payments]", "[Z]", "jira:PRB-3"),
        ("[X]", "[Y]", "jira:PRB-2"),
        ("jira:PRB-1",),
        ("jira:PRB-1", "[Only]", "jira:PRB-4"),
    ]


def test_a_tree_follows_parents_by_their_document_ids() -> None:
    """Two parents of one title keep their children; a loop of parents is cut where it closes.

    A parent not listed names no listed document by its title, the breadcrumb's last,
    and two listed documents of one title and breadcrumb are no place for another: their
    children sit under the title, bracketed. Ties at each level go by path, an ancestor
    not listed first.
    """
    assert tree_refs(
        issue("PRB-1", "Payments"),
        issue("PRB-7", "Payments"),
        issue("PRB-2", "Child", parent="jira:10001", breadcrumb=("Payments",)),
        issue("PRB-8", "Child", parent="jira:10007", breadcrumb=("Payments",)),
        issue("PRB-3", "Elsewhere", parent="jira:99999", breadcrumb=("Payments",)),
        issue("PRB-6", "Orphan", breadcrumb=("Payments",)),
        issue("PRB-4", "Loop A", parent="jira:10005"),
        issue("PRB-5", "Loop B", parent="jira:10004"),
    ) == [
        ("jira:PRB-5",),
        ("jira:PRB-5", "jira:PRB-4"),
        ("[Payments]", "jira:PRB-3"),
        ("[Payments]", "jira:PRB-6"),
        ("jira:PRB-1",),
        ("jira:PRB-1", "jira:PRB-2"),
        ("jira:PRB-7",),
        ("jira:PRB-7", "jira:PRB-8"),
    ]


def test_a_tree_places_a_page_under_a_page_not_mirrored_by_the_titles_above_it() -> None:
    """Under its parent's title, bracketed, below the listed page of the titles above that.

    Plan 061 made folders documents, but the fallback by titles stays: a page that its
    space lists and whose body was never fetched, outside every period fetched or failed,
    is still no document of the index.
    """
    assert tree_refs(
        page("100", "Home"),
        page("101", "Design", parent="confluence:100", breadcrumb=("Home",)),
        page("102", "API", parent="confluence:500", breadcrumb=("Home", "Design", "Specs")),
    ) == [
        ("confluence:100",),
        ("confluence:100", "confluence:101"),
        ("confluence:100", "confluence:101", "[Specs]", "confluence:102"),
    ]


def test_ranking_sums_each_expression_once_per_document() -> None:
    """Pinned documents come first; then the sum of relevance; ties to the newest."""
    newer = MOMENT + timedelta(days=1)
    by_word = [
        {
            "a.md": Score(relevance=1.0, updated=MOMENT, created=MOMENT),
            "b.md": Score(relevance=3.0, updated=MOMENT, created=MOMENT),
            "c.md": Score(relevance=1.5, updated=newer, created=MOMENT),
        },
        {
            "a.md": Score(relevance=2.5, updated=MOMENT, created=MOMENT),
            "d.md": Score(relevance=1.5, updated=MOMENT, created=MOMENT),
        },
    ]
    assert rank(by_word, ["d.md", "x.md", "d.md"], sort="relevance") == [
        "d.md",
        "x.md",
        "a.md",
        "b.md",
        "c.md",
    ]
    assert rank(by_word, [], sort="updated")[:1] == ["c.md"]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("relevance", ["d.md", "b.md", "e.md", "a.md", "c.md"]),
        ("updated", ["d.md", "c.md", "a.md", "b.md", "e.md"]),
        ("created", ["d.md", "b.md", "c.md", "a.md", "e.md"]),
    ],
)
def test_each_sort_orders_what_follows_the_documents_named(sort: Sort, expected: list[str]) -> None:
    """By relevance, update or creation, newest first; ties to the newest update, then the path."""
    older, newer = MOMENT - timedelta(days=1), MOMENT + timedelta(days=1)
    by_word = [
        {
            "a.md": Score(relevance=1.0, updated=MOMENT, created=older),
            "b.md": Score(relevance=3.0, updated=MOMENT, created=MOMENT),
            "c.md": Score(relevance=0.5, updated=newer, created=older),
            "d.md": Score(relevance=0.1, updated=MOMENT, created=older),
            "e.md": Score(relevance=2.0, updated=MOMENT, created=older),
        }
    ]
    assert rank(by_word, ["d.md"], sort=sort) == expected


def test_a_score_by_meaning_cannot_be_sorted_by_created_date() -> None:
    """A score by meaning holds no created date: sorting it by one fails, naming it."""
    with pytest.raises(ValueError, match=r"^a\.md: "):
        rank([{"a.md": Score(relevance=0.9, updated=MOMENT)}], [], sort="created")


def test_chunks_end_at_the_last_blank_line_that_fits() -> None:
    """Paragraphs are packed while they fit; white space never starts a chunk.

    A blank line may hold spaces and tabs in any order, as the data layout's ``chunks``
    says: the chunk ends there, not at the line break of the paragraph after it. A line
    of other white space, U+00A0 alone, is no blank line, so that the chunk runs on.
    """
    text = "\n\nfirst para\n\nsecond para\n\nthird paragraph here\n"
    ranges = chunks(text, limit=LIMIT)
    assert [text[start:end].strip() for start, end in ranges] == [
        "first para\n\nsecond para",
        "third paragraph here",
    ]
    assert all(end - start <= LIMIT and not text[start].isspace() for start, end in ranges)
    for blank in (" \t", "\t "):
        spaced = f"first para\n{blank}\nsecond\nparagraph here"
        assert [spaced[start:end].strip() for start, end in chunks(spaced, limit=LIMIT)] == [
            "first para",
            "second\nparagraph here",
        ]
    unbroken = "first para\n\u00a0\nsecond\nparagraph here"
    assert [unbroken[start:end].strip() for start, end in chunks(unbroken, limit=LIMIT)] == [
        "first para\n\u00a0\nsecond",
        "paragraph here",
    ]


def test_a_long_paragraph_is_cut_at_a_line_break_then_a_space_then_anywhere() -> None:
    """Each chunk fits the limit, and together they hold every word in order."""
    lines = "one two\nthree four"
    assert [lines[a:b] for a, b in chunks(lines, limit=12)] == ["one two", "three four"]
    words = "alpha beta gamma delta"
    assert [words[a:b] for a, b in chunks(words, limit=10)] == ["alpha beta", "gamma", "delta"]
    solid = "x" * 25
    assert [b - a for a, b in chunks(solid, limit=10)] == [10, 10, 5]


def test_a_blank_line_beyond_the_limit_ends_no_chunk_before_it() -> None:
    """Only a blank line within the limit can end a chunk; a later one waits its turn."""
    text = "one two three four five six\n\nseven"
    ranges = chunks(text, limit=10)
    assert [text[a:b].strip() for a, b in ranges] == ["one two", "three four", "five six", "seven"]


def test_a_chunk_holds_at_most_1200_characters_by_default() -> None:
    """The plan's limit, below 512 tokens of the smaller models with the title."""
    text = "word " * 600
    first_start, first_end = chunks(text)[0]
    assert LONGEST - 10 < first_end - first_start <= LONGEST


def test_a_blank_text_has_no_chunk() -> None:
    """Nothing to embed in white space alone."""
    assert chunks("") == []
    assert chunks("  \n\n\t") == []


def both_at(rank: int) -> list[str]:
    """Fuse two lists that each hold "both" at ``rank``, after a document of their own."""
    others = [f"x{n}" for n in range(2 * rank)]
    one = ["a", *others[: rank - 2], "both"]
    two = ["b", *others[rank - 2 : 2 * rank - 4], "both"]
    return fuse([one, two], dict.fromkeys(["a", "b", "both", *others], MOMENT))


def test_fusion_takes_k_at_20() -> None:
    """2 / (20 + r) against 1 / 21: rank 21 in both lists beats first in one, 22 ties.

    A tie goes to the path, "a" before "both". So k is 20: with k = 19 rank 21 would
    tie and lose, with k = 21 rank 22 would win.
    """
    assert both_at(21)[0] == "both"
    assert both_at(22)[0] == "a"


def test_a_first_place_beats_middling_places_in_both() -> None:
    """Plan 091: first in one search outweighs 25th in both, 1 / 21 against 2 / 45."""
    assert both_at(25)[0] == "a"


def test_fusion_ties_go_to_the_newest_then_the_path() -> None:
    """Equal shares: the document updated last comes first, then by path."""
    updated = {"a": MOMENT, "b": MOMENT + timedelta(days=1), "c": MOMENT}
    assert fuse([["a"], ["b"], ["c"]], updated) == ["b", "a", "c"]


@pytest.mark.parametrize(
    ("named", "found", "by_words", "by_meaning", "expected"),
    [
        (True, 0, 0, 0, True),  # named, though no search placed it
        (False, 3, 40, 0, True),  # every searched word found it, however low
        (False, 2, 1, 0, False),  # first by words, but not every word
        (False, 1, 3, 3, True),  # both searches within their first three
        (False, 1, 4, 1, False),  # fourth by words
        (False, 1, 1, 4, False),  # fourth by meaning
        (False, 0, 0, 1, False),  # first by meaning alone: no word found it
    ],
)
def test_strong_is_named_every_word_or_first_three_of_both(
    found: int, by_words: int, by_meaning: int, *, named: bool, expected: bool
) -> None:
    """The concepts' strong match, for three searched words; a place counts from 1, 0 for none."""
    judged = strong(
        named=named, words_found=found, searched=3, by_words=by_words, by_meaning=by_meaning
    )
    assert judged is expected


@pytest.mark.parametrize(
    ("pinned", "by_words", "by_meaning", "expected"),
    [
        (0, {"a": 1, "b": 2}, {"c": 1, "d": 2}, True),  # share none
        (0, {"a": 1, "b": 2}, {"a": 2, "c": 1}, True),  # share one
        (0, {"a": 1, "b": 2}, {"b": 1, "a": 2}, False),  # share two
        (1, {"a": 1, "b": 2}, {"c": 1, "d": 2}, True),  # a document named, in both
        (1, {"a": 1, "b": 2}, {"a": 2, "c": 1}, False),  # named, and one shared
        (2, {"a": 1}, {"b": 1}, False),  # two named
        (3, {"a": 1, "b": 2}, {}, True),  # words alone, whatever is named
        (0, {}, {"a": 1, "b": 2}, True),  # meaning alone
        (0, {"a": 10, "b": 9}, {"a": 9, "b": 10}, False),  # both within the first ten
        (0, {"a": 11, "b": 9}, {"a": 9, "b": 11}, True),  # each past ten in one search
        (1, {"a": 10, "b": 9}, {"a": 9, "b": 10}, True),  # one named: nine places after it
    ],
)
def test_searches_disagree_when_their_first_ten_share_at_most_one(
    pinned: int, by_words: dict[str, int], by_meaning: dict[str, int], *, expected: bool
) -> None:
    """The gate's rule: at most one document within both searches' first ten places.

    Places count from 1 after the documents named, which each search places first: they
    count as shared, within the ten. A search alone has nothing to disagree with.
    """
    assert disagree(pinned, by_words, by_meaning) is expected


def test_each_chunk_is_embedded_with_its_title_and_heading() -> None:
    """The title, cut, then the heading unless it is the title, then the chunk's text."""
    title = "T" * 250
    body = f"# {title}\n\nFirst.\n\n## Second\n\nMore.\n\n## Empty\n"
    cut = sections(body)
    found = CHUNKERS["sections"].cut(page("1", title), cut)
    assert [(index, text) for index, _, _, text in found] == [
        (0, f"{'T' * 200}\nFirst."),
        (1, f"{'T' * 200}\nSecond\nMore."),
    ]
    index, start, end, _ = found[1]
    assert (index, body[start:end].strip()) == (1, "More.")


def test_a_blank_line_ending_right_at_the_limit_ends_the_chunk() -> None:
    """The limit counts the blank line in: a chunk ends after it, exactly at the limit."""
    assert chunks("aaaa\n\nbbb\n\ncc", limit=11) == [(0, 11), (11, 13)]


def test_a_paragraph_is_kept_whole_rather_than_cut_at_a_line_break() -> None:
    """The blank line that fits ends the chunk; the next paragraph's line break does not."""
    text = "First paragraph.\n\nSecond paragraph, line one\nline two continues"
    assert [text[a:b].strip() for a, b in chunks(text, limit=50)] == [
        "First paragraph.",
        "Second paragraph, line one\nline two continues",
    ]


def test_twin_keys_skip_the_title_and_texts_below_the_floor() -> None:
    """The SHA-256 of the body past a heading that is the title; none below 200 characters."""
    text = "\n" + "Rotate the brokers' credentials every quarter. " * 5
    body = f"# Kafka\n{text}"
    expected = hashlib.sha256(text.encode()).hexdigest()
    assert rules.twin_key("Kafka", sections(body)) == expected
    assert rules.twin_key("Copy of Kafka", sections(f"# Copy of Kafka\n{text}")) == expected
    # A first heading other than the title is the text's.
    assert rules.twin_key("Brokers", sections(body)) == hashlib.sha256(body.encode()).hexdigest()
    assert rules.twin_key("Kafka", sections(f"# Kafka\n{text[:199]}")) is None
    assert rules.twin_key("Kafka", sections(f"# Kafka\n{text[:200]}")) is not None
    assert rules.twin_key("Empty", sections("")) is None


def settled(
    paths: list[str],
    keys: dict[str, str] | None = None,
    *,
    pinned: int = 0,
    archived: frozenset[str] = frozenset(),
    strong: frozenset[str] = frozenset(),
) -> tuple[list[str], dict[str, tuple[str, ...]]]:
    """Settle a ranking of ``paths`` by the plan's rule, ``keys`` the twin keys held twice."""
    return rules.settle(paths, pinned, keys or {}, archived, strong)


def test_twins_fold_into_their_best_place() -> None:
    """A text takes the place of its best-ranked twin; the others are named, in rank order."""
    keys = {"a": "k", "c": "k", "e": "k", "b": "j", "d": "j"}
    assert settled(["a", "b", "c", "d", "e", "f"], keys) == (
        ["a", "b", "f"],
        {"a": ("c", "e"), "b": ("d",)},
    )
    assert settled(["x", "y"]) == (["x", "y"], {})


def test_a_current_twin_shows_its_text() -> None:
    """The first twin not archived shows the text, at the place of the best; else the first."""
    keys = {"old": "k", "copy": "k", "other": "k"}
    paths = ["x", "old", "copy", "other"]
    assert settled(paths, keys, archived=frozenset({"old"})) == (
        ["x", "copy"],
        {"copy": ("old", "other")},
    )
    gone = frozenset({"old", "copy", "other"})
    assert settled(["old", "copy"], keys, archived=gone)[1] == {"old": ("copy",)}


def test_a_pinned_document_is_never_folded() -> None:
    """A later twin folds into a pinned one; two pinned twins both stay, even if archived."""
    keys = {"p": "k", "q": "k", "r": "k"}
    shown, twins = settled(["p", "q", "x", "r"], keys, pinned=2, archived=frozenset({"p"}))
    assert (shown, twins) == (["p", "q", "x"], {"p": ("r",)})


def test_an_archived_document_moves_down_three_places() -> None:
    """Placed as if three places lower, below those it ties; the pinned ones never move."""
    paths = ["p", "a", "b", "c", "d", "e"]
    assert settled(paths, pinned=1, archived=frozenset({"p", "a"}))[0] == [
        "p",
        "b",
        "c",
        "d",
        "a",
        "e",
    ]
    assert settled(["a", "b"], archived=frozenset({"a"}))[0] == ["b", "a"]
    two = frozenset({"a", "b"})
    assert settled(["a", "b", "c", "d", "e"], archived=two)[0] == ["c", "d", "a", "e", "b"]


def test_an_archived_strong_match_never_passes_a_weaker_one() -> None:
    """A strong match moves past strong ones alone; one that is not passes strong ones."""
    paths = ["a", "b", "c", "d", "e"]
    archived = frozenset({"a"})
    assert settled(paths, archived=archived, strong=frozenset({"a", "b"}))[0] == [
        "b",
        "a",
        "c",
        "d",
        "e",
    ]
    assert settled(paths, archived=archived, strong=frozenset({"a"}))[0] == paths
    weak = settled(paths, archived=frozenset({"b"}), strong=frozenset({"a", "c", "d", "e"}))
    assert weak[0] == ["a", "c", "d", "e", "b"]


def test_a_text_is_as_strong_as_its_best_twin() -> None:
    """A text shown by a weak current twin, at its strong archived twin's place, is strong.

    So an archived strong match may pass it, and stops at the weak document after it.
    """
    keys = {"old": "k", "copy": "k"}
    paths = ["x", "old", "copy", "y", "z"]
    archived, strong = frozenset({"x", "old"}), frozenset({"x", "old"})
    assert settled(paths, keys, archived=archived, strong=strong)[0] == ["copy", "x", "y", "z"]
