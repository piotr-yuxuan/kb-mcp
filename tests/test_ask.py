"""``ask``: passages to quote, verbatim, within one budget, by each chunking (plan 019).

Each expected passage is written out by hand from the plan's rules: by words, the
section that holds the question's words, cut after a line break within 2,400
characters; by meaning, the unit of the chunking.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from opentelemetry import trace

from kb_mcp.mcp.app.tools import Library, UnanswerableError
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.indexing import Embedding, build_index
from kb_mcp.search.app.meaning import Meaning
from tests.answers import (
    BUDGET,
    CEILING,
    NO_STRONG,
    built,
    continuation,
    estimate,
    follow,
    header_of,
    hits_of,
    parts,
    person_of,
)
from tests.endpoint import connect_scripted, tiny
from tests.mirrors import MOMENT, PEOPLE, PERSONS, fillers, issue, page, write
from tests.test_people import ROBIN
from tests.test_tools import ROBIN_DOCUMENTS, facts, refs

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.tempdir import TempPathFactory

    from kb_mcp.kernel.names import Chunking
    from kb_mcp.mcp.app.tools import SearchFilters
    from tests.conftest import InMemory

RETENTION = (
    "# Kafka\n\nLead.\n\n## Retention\n\nKafka keeps logs for seven days.\n\n## Other\n\nNone.\n"
)
# A section of 4,500 characters, longer than a unit: 150 lines of 30 characters.
LONG = "# Brokers\n\n## Sizing\n\n" + "broker sizing note, kept here\n" * 150
# A section whose only line breaks are in its first lines: cut at 2,400 characters.
PARAGRAPH = "# Pools\n\n## Pooling\n\n" + "pool sizing words " * 250
# A long section whose question's words are in its last line alone.
TAIL = (
    "# Rules\n\n## Crossings\n\n"
    + "a line of other matters here\n" * 140
    + "zebracrossing quota met\n"
)
FILLER = "a line of other matters here\n" * 140
LINE = "a line of other matters here\n"
# The question's rarest word twice: early, alone within 1,200 characters though the
# other word is 2,000 before it and 2,000 after; late, the other word 1,000 before it,
# 500 from the end.
SCORED = (
    "# Falcons\n\n## Log\n\nledger at the top\n"
    + LINE * 69
    + "falcon early\n"
    + LINE * 69
    + "ledger near the early one\n"
    + LINE * 207
    + "ledger in the middle\n"
    + LINE * 103
    + "ledger before the end\n"
    + LINE * 35
    + "falcon late\n"
    + LINE * 17
)
# Long sections whose question's words are found as the index finds them: capitalised,
# between underscores, with accents, and both words together late, one alone early.
FOUND = {
    "196849": ("Capitals", "Pelicancrossing Quorum reached\n", "pelicancrossing quorum"),
    "196850": ("Keys", "set max_poll_records to 500\n", "max poll records"),
    "196851": ("Accents", "le résumé du plan trimestriel\n", "resume"),
    "196852": ("Together", "the yakshaving tariff applies\n", "yakshaving tariff"),
}
# One short section, near "vacation lunch" by meaning.
HOLIDAY = "# Holiday canteen\n\nLeave for a meal.\n"
PASSAGE_CHARS = 2400
ENOUGH = 40  # documents holding a word, more than one answer quotes
GAMMA = "gamma notes " * 150  # so that fewer than 8 of their passages fit one answer
ASK_PASSAGES = 8  # the hits that one answer quotes at most, by default
MOST_PASSAGES = 20  # and with max_passages at its largest


@pytest.fixture(scope="module")
def words(tmp_path_factory: TempPathFactory) -> Library:
    """Serve a mirror by words alone: Kafka's retention, a long section, an issue, many pages."""
    documents = [
        (page("196845", "Kafka", url="https://example.atlassian.net/wiki/x/1"), RETENTION),
        (page("196846", "Brokers"), LONG),
        (issue("PROJ-7", "Upgrade the brokers"), "# Upgrade the brokers\n\nPlanned.\n"),
        (page("196847", "Pools"), PARAGRAPH),
        (page("196848", "Rules"), TAIL),
        (page("196853", "Falcons"), SCORED),
        *(
            (
                page(ref, title),
                f"# {title}\n\n## Log\n\n"
                + ("tariff once\n" if ref == "196852" else "")
                + FILLER
                + tail,
            )
            for ref, (title, tail, _) in FOUND.items()
        ),
        *(
            (page(str(800000 + number), f"Delta {number}"), f"# Delta {number}\n\ndelta\n")
            for number in range(ENOUGH)
        ),
        *(
            (page(str(700000 + number), f"Gamma {number}"), f"# Gamma {number}\n\n{GAMMA}\n")
            for number in range(ENOUGH)
        ),
    ]
    return built(tmp_path_factory.mktemp("ask"), documents)


def test_a_passage_quotes_the_section_that_holds_the_words(words: Library) -> None:
    """Its text is the section as the mirror holds it; its first lines say what it is.

    Its section, read, holds it; read gives the page's address too, which a hit leaves out.
    """
    answer = words.ask("how long does kafka keep logs?")
    (first, *_) = hits_of(answer)
    section = RETENTION[RETENTION.index("## Retention") : RETENTION.index("## Other")]
    assert first.passage == section
    assert (first.title, first.ref, first.section, first.updated) == (
        "Kafka",
        "confluence:196845",
        2,
        "2026-10-20",
    )
    assert "https://example.atlassian.net/wiki/x/1" not in answer
    assert section in words.read("196845", section=2)


def test_a_passage_is_a_hit_whose_text_is_its_quote(tmp_path: Path) -> None:
    """Ask's hit is laid out as search's: the same second line, then the quote, verbatim.

    Its second line has the breadcrumb, as search's has it.
    """
    front = page("196845", "Kafka", breadcrumb=("Engineering", "Streams"))
    library = built(tmp_path, [(front, RETENTION)])
    asked = hits_of(library.ask("kafka retention"))
    searched = hits_of(library.search("kafka retention"))
    section = RETENTION[RETENTION.index("## Retention") : RETENTION.index("## Other")]
    assert [(hit.ref, hit.section, hit.title, hit.passage) for hit in asked] == [
        ("confluence:196845", 2, "Kafka", section)
    ]
    assert [hit.about for hit in asked] == ["author A Person | in Engineering / Streams"]
    assert [(hit.found, hit.updated, hit.about) for hit in asked] == [
        (hit.found, hit.updated, hit.about) for hit in searched
    ]


def test_a_quote_that_opens_with_its_heading_does_not_repeat_it(words: Library) -> None:
    """Kafka's retention, quoted from its heading line: its first line says section 2 alone.

    A quote of a section's end, below its heading, gives the heading on the first line.
    """
    retention = words.ask("how long does kafka keep logs?")
    (first, *_) = hits_of(retention)
    assert (first.section, first.heading) == (2, None)
    assert first.passage.startswith("## Retention\n")
    assert "\n\n1. confluence:196845 | section 2 | Kafka\n" in parts(retention)[1]
    crossings = words.ask("zebracrossing quota")
    (first, *_) = hits_of(crossings)
    assert (first.section, first.heading) == (2, "Crossings")
    assert "## Crossings" not in first.passage
    assert "\n\n1. confluence:196848 | section 2: Crossings | Rules\n" in parts(crossings)[1]


def test_a_long_section_is_cut_after_a_line_within_2400_characters(words: Library) -> None:
    """4,500 characters: the passage ends at the last line break of the first 2,400."""
    (first, *_) = hits_of(words.ask("broker sizing"))
    section = LONG[LONG.index("## Sizing") :]
    within = section[:PASSAGE_CHARS]
    assert first.passage == within[: within.rfind("\n") + 1]
    assert first.ref == "confluence:196846"


def test_a_long_paragraph_is_cut_at_2400_characters(words: Library) -> None:
    """No line break in the second half of the 2,400: none is waited for."""
    (first, *_) = hits_of(words.ask("pool sizing"))
    assert first.passage == PARAGRAPH[PARAGRAPH.index("## Pooling") :][:PASSAGE_CHARS]


def test_a_long_section_is_quoted_about_the_question_s_words(words: Library) -> None:
    """The words in its last line: 2,400 characters of its end, from a line's start."""
    (first, *_) = hits_of(words.ask("zebracrossing quota"))
    section = TAIL[TAIL.index("## Crossings") :]
    end = section[-PASSAGE_CHARS:]
    assert first.passage == end[end.index("\n") + 1 :]
    assert first.passage.endswith("zebracrossing quota met\n")


@pytest.mark.parametrize("ref", sorted(FOUND))
def test_the_question_s_words_are_found_as_the_index_finds_them(words: Library, ref: str) -> None:
    """Whatever their case or accents, between underscores, both words where they meet."""
    _, tail, question = FOUND[ref]
    (first, *_) = hits_of(words.ask(question))
    assert first.ref == f"confluence:{ref}"
    assert first.passage.endswith(tail)
    assert len(first.passage) <= PASSAGE_CHARS


def test_the_rarest_word_s_occurrence_with_most_words_about_it_is_the_centre(
    words: Library,
) -> None:
    """Of the rarest word's two, the late one, near the other word: the section's end.

    The passage is the section's last 2,400 characters, from a line's start.
    """
    (first, *_) = hits_of(words.ask("falcon ledger"))
    end = SCORED[SCORED.index("## Log") :][-PASSAGE_CHARS:]
    assert first.passage == end[end.index("\n") + 1 :]
    assert "ledger before the end" in first.passage


def test_ask_quotes_the_default_passages_at_most(words: Library) -> None:
    """Forty documents of a line each: eight an answer, however short, then the call.

    The call that continues leaves max_passages at its default; following the calls gives
    the forty once each, eight at a time.
    """
    answer: str | None = words.ask("delta")
    pages = []
    while answer is not None:
        pages.append(refs(answer))
        found = continuation(answer)
        assert found is None or "max_passages" not in found[1]
        answer = follow(words, answer)
    assert [len(each) for each in pages] == [ASK_PASSAGES] * (ENOUGH // ASK_PASSAGES)
    assert len({ref for each in pages for ref in each}) == ENOUGH


@pytest.mark.parametrize(
    ("asked", "quoted"), [(0, 1), (1, 1), (12, 12), (20, 20), (21, 20), (10**6, 20)]
)
def test_max_passages_takes_one_to_twenty(words: Library, asked: int, quoted: int) -> None:
    """Brought within 1 to 20, as search's limit is within its own.

    The call that continues quotes as many again, from the next document.
    """
    first = words.ask("delta", max_passages=asked)
    assert [hit.place for hit in hits_of(first)] == list(range(1, quoted + 1))
    then = follow(words, first)
    assert then is not None
    assert [hit.place for hit in hits_of(then)] == list(range(quoted + 1, 2 * quoted + 1))


def test_a_weak_first_hit_quotes_up_to_max_passages(words: Library) -> None:
    """No document holds both words, so the first is no strong match: as many hits still.

    The default's eight, or the twelve asked; the fillers hold neither word.
    """
    for answer, quoted in (
        (words.ask("delta quokka"), ASK_PASSAGES),
        (words.ask("delta quokka", max_passages=12), 12),
    ):
        assert header_of(answer)[0] == f"Found: {ENOUGH} by words (2 searched)"
        assert parts(answer)[0].endswith(f"\n{NO_STRONG}\n")
        assert len(hits_of(answer)) == quoted


def test_ask_stops_before_the_first_weak_hit_after_a_strong_first(tmp_path: Path) -> None:
    """Three pages hold both words, four the one: the three, then the call that continues.

    The continued page opens with a weak hit, so it quotes up to max_passages. A page
    that a cursor continues judges its own first hit: two a page, the second stops at
    the third strong hit, and the weak ones follow two a page.
    """
    strong = [(page(str(196845 + each), f"Kafka {each}"), RETENTION) for each in range(3)]
    weak = [
        (page(str(196855 + each), f"Brokers {each}"), f"# Brokers {each}\n\nKafka.\n")
        for each in range(4)
    ]
    library = built(tmp_path, strong + weak)
    strong_refs, weak_refs = ({front.id for front, _ in each} for each in (strong, weak))
    first = library.ask("kafka retention")
    then = follow(library, first)
    assert then is not None
    assert (set(refs(first)), set(refs(then))) == (strong_refs, weak_refs)
    assert (NO_STRONG in first, continuation(then)) == (False, None)
    answer: str | None = library.ask("kafka retention", max_passages=2)
    pages = []
    while answer is not None:
        pages.append(set(refs(answer)))
        answer = follow(library, answer)
    assert [len(each) for each in pages] == [2, 1, 2, 2]
    assert (pages[0] | pages[1], pages[2] | pages[3]) == (strong_refs, weak_refs)


def test_ask_fits_its_default_budget_and_the_ceiling_above_it(words: Library) -> None:
    """Long passages: 4,000 estimated tokens at the default, 10,000 above it.

    At the default, fewer than eight fit; one more asked, the nine fit, past what 4,000
    holds; twenty asked, fewer fit. Each answer ends with the call that continues.
    """
    default = words.ask("gamma notes")
    nine = words.ask("gamma notes", max_passages=ASK_PASSAGES + 1)
    twenty = words.ask("gamma notes", max_passages=MOST_PASSAGES)
    assert estimate(default) <= BUDGET
    assert BUDGET < estimate(nine) <= CEILING
    assert BUDGET < estimate(twenty) <= CEILING
    assert len(hits_of(default)) < ASK_PASSAGES
    assert len(hits_of(nine)) == ASK_PASSAGES + 1
    assert ASK_PASSAGES + 1 < len(hits_of(twenty)) < MOST_PASSAGES
    assert None not in [continuation(each) for each in (default, nine, twenty)]


def test_an_answer_is_one_block_within_the_budget_and_goes_on(words: Library) -> None:
    """At most 4,000 estimated tokens; following the calls gives each document once."""
    answer: str | None = words.ask("gamma notes")
    quoted: list[str] = []
    while answer is not None:
        assert estimate(answer) <= BUDGET
        assert parts(answer)[1]
        quoted += refs(answer)
        answer = follow(words, answer)
    assert len(quoted) == len(set(quoted)) == ENOUGH
    first = words.ask("gamma notes")
    assert continuation(first) is not None
    found, span = header_of(first)
    assert (found, span[: len("1 to ")]) == (f"Found: {ENOUGH} by words (2 searched)", "1 to ")


def test_what_eval_measures_is_what_ask_s_first_answer_quotes(words: Library) -> None:
    """The same documents and texts, those that fit the budget, fewer than 8 here."""
    shown = words.quoted("gamma notes", "lexical")
    quoted = hits_of(words.ask("gamma notes"))
    assert [each.path for each in shown] == [words.resolve(hit.ref) for hit in quoted]
    assert [each.text for each in shown] == [hit.passage for hit in quoted]
    assert len(shown) < ASK_PASSAGES


def test_an_issue_key_in_the_question_puts_its_issue_first(words: Library) -> None:
    """Named, it comes first, though another document holds the words better.

    Named, it is a strong match, and the other not, so the call continues with it.
    """
    answer = words.ask("is PROJ-7 about kafka retention?")
    then = follow(words, answer)
    assert then is not None
    assert (refs(answer) + refs(then))[:2] == ["PROJ-7", "196845"]


@pytest.mark.parametrize(
    ("filters", "message"),
    [
        ({"spaec": "ENG"}, "filters: no spaec"),
        ({"scope": "space:NOPE"}, "scope: no document has"),
        ({"person": "nobody"}, "person: no document has"),
        ({"updated_after": "yesterday"}, "updated_after: an ISO 8601 date"),
    ],
)
def test_filters_are_refused_as_search_refuses_them(
    words: Library, filters: SearchFilters, message: str
) -> None:
    """The same refusal, word for word, for ask as for search."""
    with pytest.raises(UnanswerableError, match=message) as by_ask:
        words.ask("kafka", filters=filters)
    with pytest.raises(UnanswerableError) as by_search:
        words.search("kafka", filters=filters)
    assert str(by_ask.value) == str(by_search.value)


def test_filters_narrow_and_a_question_without_words_is_refused(words: Library) -> None:
    """The issue alone in its project; a question of marks alone has nothing to search."""
    assert refs(words.ask("brokers", filters={"scope": "project:proj"})) == ["PROJ-7"]
    assert words.ask("?!") == "The question has no words to search: ask it in words."


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"subtype": "BUG"}, ["PROJ-1"]),
        ({"author": "bo sample"}, ["196845", "PROJ-1"]),
        ({"assignee": "Helene Example"}, ["PROJ-2"]),
        ({"created_after": "2026-10-25"}, ["PROJ-1", "PROJ-3"]),
        ({"created_before": "2026-10-25"}, ["196845", "PROJ-2"]),
    ],
)
def test_people_and_created_dates_narrow_as_search_s_do(
    tmp_path: Path, filters: SearchFilters, expected: list[str]
) -> None:
    """The passages of the made-up people that pass, and none other."""
    people = built(tmp_path, [(front, None) for front in PEOPLE])
    assert sorted(refs(people.ask("which broker?", filters=filters))) == expected


@pytest.mark.parametrize("value", ["robin example", "Robin Sample", ROBIN])
def test_a_person_narrows_the_passages_as_search_s_filter_does(tmp_path: Path, value: str) -> None:
    """Plan 043, criterion 6: Robin's documents of three sources, by any name or the id."""
    persons = built(tmp_path, [(front, None) for front in PERSONS])
    found = refs(persons.ask("lorem ipsum?", filters={"person": value}))
    assert sorted(found) == ROBIN_DOCUMENTS


def test_a_person_s_passages_open_as_search_s_hits_do_and_name_their_roles(
    tmp_path: Path,
) -> None:
    """Plan 043: the person as search gives them, then Robin's roles ending each second line.

    After the as-of line and a blank line, as in search's block; then the hits.
    """
    persons = built(tmp_path, [(front, None) for front in PERSONS])
    answer = persons.ask("ledger", filters={"person": "Robin Sample"})
    lines = person_of(persons.search(filters={"person": "Robin Sample"}, sort="updated"))
    assert lines[0].startswith("Person: Robin Sample, ")
    assert person_of(answer) == lines
    assert parts(answer)[1].partition("\n\n")[2].startswith("\n".join(lines) + "\n\n1. ")
    assert {ref: about.rpartition(" | ")[2] for ref, about in facts(answer).items()} == {
        "300001": "Robin Sample: author",
        "PAY-1": "Robin Sample: creator",
        "PAY-2": "Robin Sample: commenter 2 (last 2026-10-20)",
    }


def test_a_passage_s_second_line_ends_with_who_as_a_hit_s_does(tmp_path: Path) -> None:
    """An issue's type, status, assignee and author; a page's author; no created day.

    No as-of day either: the block's as-of line gives each scope's, of which the test
    mirror says space:ENG's alone.
    """
    people = built(tmp_path, [(front, None) for front in PEOPLE])
    answer = people.ask("which broker?")
    assert parts(answer)[1].startswith(
        "As of: 2026-10-20 for space:ENG; unknown for project:PROJ.\n\n1. "
    )
    assert facts(answer) == {
        "PROJ-1": "Bug | Done | assignee Ada Example | author Bo Sample",
        "PROJ-2": "Task | To Do | assignee Hélène Example | author Ada Example",
        "PROJ-3": "Story | To Do | assignee Ada Example | author A Person",
        "196845": "author Bo Sample",
    }


def test_without_vectors_ask_answers_by_words_and_says_why(tmp_path: Path) -> None:
    """Hybrid asked of an index built without a model: by words, with the reason."""
    docs = tmp_path / "docs"
    fillers(docs)
    write(docs, page("196845", "Kafka"), RETENTION)
    build_index(docs, tmp_path / "index.sqlite", MOMENT)
    library = Library(
        SqliteIndex(tmp_path / "index.sqlite"), docs, Meaning(connect_scripted()), "hybrid"
    )
    answer = library.ask("kafka retention")
    assert "Ranked by words alone: the index holds no vectors" in parts(answer)[0]
    assert refs(answer)[0] == "196845"


def call_s_span(library: Library, question: str, telemetry: InMemory) -> dict[str, object]:
    """Ask within a span, as the SDK's around a call, and give what ask set on it."""
    with trace.get_tracer(__name__).start_as_current_span("tools/call ask"):
        library.ask(question)
    (span,) = (
        each for each in telemetry.spans.get_finished_spans() if each.name == "tools/call ask"
    )
    return {
        key: value for key, value in (span.attributes or {}).items() if key.startswith("kb_mcp.")
    }


def test_the_call_s_span_says_the_mode_the_documents_found_and_the_passages_quoted(
    words: Library, telemetry: InMemory
) -> None:
    """Forty documents found by words, fewer passages than eight within the budget."""
    shown = len(hits_of(words.ask("gamma notes")))
    said = call_s_span(words, "gamma notes", telemetry)
    assert said == {
        "kb_mcp.mode": "lexical",
        "kb_mcp.hits": ENOUGH,
        "kb_mcp.fallback": False,
        "kb_mcp.reranked": False,
        "kb_mcp.passages": shown,
    }
    assert 0 < shown < ASK_PASSAGES


def test_the_call_s_span_says_that_words_stood_in_for_meaning(
    tmp_path: Path, telemetry: InMemory
) -> None:
    """Hybrid asked of an index built without a model."""
    docs = tmp_path / "docs"
    fillers(docs)
    write(docs, page("196845", "Kafka"), RETENTION)
    build_index(docs, tmp_path / "index.sqlite", MOMENT)
    library = Library(
        SqliteIndex(tmp_path / "index.sqlite"), docs, Meaning(connect_scripted()), "hybrid"
    )
    said = call_s_span(library, "kafka retention", telemetry)
    assert (said["kb_mcp.mode"], said["kb_mcp.fallback"]) == ("hybrid", True)


def by_meaning(
    root: Path, chunking: Chunking, body: str, title: str = "Holiday canteen"
) -> Library:
    """Serve a mirror whose page 4002 has ``body``, indexed by ``chunking``, by meaning."""
    docs = root / "docs"
    fillers(docs)
    write(docs, page("4002", title), body)
    embedding = Embedding(tiny(), root / "vectors.sqlite", chunking=chunking)
    build_index(docs, root / "index.sqlite", MOMENT, embedding)
    return Library(
        SqliteIndex(root / "index.sqlite"), docs, Meaning(connect_scripted()), "semantic"
    )


@pytest.mark.parametrize(
    ("chunking", "text"),
    [
        ("sections", "Leave for a meal.\n"),
        ("section-paths", "Leave for a meal.\n"),
        ("windows", HOLIDAY),
        ("small-to-big", HOLIDAY),
    ],
)
def test_by_meaning_each_chunking_quotes_its_unit(
    tmp_path: Path, chunking: Chunking, text: str
) -> None:
    """The chunk itself; the window, here the whole body; small-to-big, its section whole."""
    library = by_meaning(tmp_path, chunking, HOLIDAY)
    (first, *_) = hits_of(library.ask("vacation lunch"))
    assert (first.ref, first.section, first.passage) == ("confluence:4002", 1, text)


def test_small_to_big_quotes_2400_characters_of_a_long_section_about_its_chunk(
    tmp_path: Path,
) -> None:
    """Of a section of 5,600 characters, 2,400 about the chunk near the question.

    The title, embedded with each chunk, is near nothing, so the chunk alone decides.
    """
    filler = "lorem ipsum dolor sit amet\n\n" * 100
    near = "Leave for a meal.\n\n"
    body = f"# Office notes\n\n{filler}{near}{filler}"
    library = by_meaning(tmp_path, "small-to-big", body, "Office notes")
    (first, *_) = hits_of(library.ask("vacation lunch"))
    assert len(first.passage) == PASSAGE_CHARS
    assert near in first.passage
    assert first.passage in body
