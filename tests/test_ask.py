"""``ask``: passages to quote, verbatim, within one budget, by each chunking (plan 019).

Each expected passage is written out by hand from the plan's rules: by words, the
section that holds the question's words, cut after a line break within 2,400
characters; by meaning, the unit of the chunking.
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

import pytest
from opentelemetry import trace

from kb_mcp.mcp.app.tools import Library, Ranking, UnanswerableError, passages
from kb_mcp.search.app.meaning import Meaning
from kb_mcp.search.domain.search import plan_query
from kb_mcp.search.index import Embedded, Matched, Passage
from kb_mcp.search.indexing import Embedding, build_index
from kb_mcp.search.reader import SqliteIndex
from tests.answers import (
    BUDGET,
    CEILING,
    HIT,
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
from tests.mirrors import MOMENT, PEOPLE, PERSONS, fillers, issue, page, unique, write
from tests.test_people import ROBIN
from tests.test_tools import ROBIN_DOCUMENTS, facts, refs

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.tempdir import TempPathFactory

    from kb_mcp.config.settings import SearchMode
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
            (
                page(str(700000 + number), f"Gamma {number}"),
                f"# Gamma {number}\n\n{GAMMA}\n{unique(str(number))}\n",  # no twins
            )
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
    """Named, it comes first, though another document holds the words better."""
    assert refs(words.ask("is PROJ-7 about kafka retention?"))[:2] == ["PROJ-7", "196845"]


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


def test_ask_quotes_one_of_twins(tmp_path: Path) -> None:
    """Two pages of one text are one passage, whose hit names the other (plan 091)."""
    text = "\n" + "Rotate the brokers' credentials every quarter. " * 5
    library = built(
        tmp_path,
        [
            (page("500", "Kafka runbook", author=None), f"# Kafka runbook{text}"),
            (page("501", "Copy of Kafka runbook", author=None), f"# Copy of Kafka runbook{text}"),
        ],
    )
    (hit,) = hits_of(library.ask("rotate the brokers' credentials"))
    other = ({"confluence:500", "confluence:501"} - {hit.ref}).pop()
    assert hit.about == f"same text: {other}"


# For "revert release", by the tiny model: the guide's steps, its best chunk, mean what
# the question means, and its heading "Release" holds one of its words; the mixed notes
# hold both words in their notes, and their plan means the same; the undo steps mean it
# too, nearer than the plan, but hold neither word; the plain pages hold "revert" alone,
# in a paragraph far by meaning.
QUESTION = "revert release"
STEPS = "undo rollout " * 89 + "undo rollout\n"  # 1,170 characters: one chunk
RELEASE = "## Release\n\n" + LINE * 90 + "\n"  # 2,623 characters: longer than a unit
GUIDE = "# Rollout guide\n\n" + RELEASE + "## Steps\n\n" + STEPS
# The steps at the end of the release's section, far from its heading; and as its body.
SAME = "# Rollout guide\n\n" + RELEASE + STEPS
OVERLAP = "# Rollout guide\n\n## Release\n\n" + STEPS
NOTES = "## Notes\n\nrevert release noted here among plain words\n\n"
PLAN = "rollback deploy rollback deploy\n"
MIXED = "# Mixed notes\n\n" + NOTES + "## Plan\n\n" + PLAN
PLAIN = ("plain filler words " * 62).strip() + " revert\n"
PLAIN_TITLE = "Notes on " + " ".join(["matters"] * 20)
# The guide's best place by words, the heading of its release: the section's first
# 2,400 characters, cut after a line.
WITHIN = RELEASE[:PASSAGE_CHARS]
BY_WORDS = WITHIN[: WITHIN.rfind("\n") + 1]


def fused(root: Path, guide: str = GUIDE, mode: SearchMode = "hybrid") -> Library:
    """Serve the guide, the mixed notes, the undo steps and ten plain pages, no twins.

    By words, the notes come first, then the guide; by meaning, the guide, then the undo
    steps, then the notes: fused, the guide comes first, placed by meaning, and the notes
    second, placed by words, which meaning found too.
    """
    documents = [
        (page("4201", "Rollout guide"), guide),
        (page("4202", "Mixed notes"), MIXED),
        (page("4203", "Undo steps"), "# Undo steps\n\nundo rollout undo\n"),
        *(
            (
                page(str(4210 + number), f"{PLAIN_TITLE} {number}"),
                f"# {PLAIN_TITLE}\n\n{PLAIN}{number}\n",
            )
            for number in range(10)
        ),
    ]
    return built(root, documents, "tiny", mode)


@pytest.fixture(scope="module")
def hybrid(tmp_path_factory: TempPathFactory) -> Library:
    """Serve the guide and its neighbours in the hybrid mode."""
    return fused(tmp_path_factory.mktemp("fused"))


def test_a_document_meaning_did_not_find_is_quoted_by_words(tmp_path: Path) -> None:
    """A hundred and five decoys are nearer by meaning: the crossings, found by words alone.

    Quoted by their section that holds the question's words, whole, and once.
    """
    crossings = "# Crossings\n\n## Notes\n\nrevert release among plain words of no meaning\n\n"
    decoys = [
        (page(str(5000 + number), f"Decoy {number}"), "undo seller undo seller\n")
        for number in range(105)
    ]
    library = built(
        tmp_path,
        [*decoys, (page("4300", "Crossings"), crossings + "## Other\n\nnone\n")],
        "tiny",
        "hybrid",
    )
    hits = hits_of(library.ask(QUESTION))
    found = next(hit for hit in hits if hit.title == "Crossings")
    assert found.found == "words #1 (2)"
    assert (found.section, found.passage) == (2, crossings.removeprefix("# Crossings\n\n"))


# The first hit: the guide, ranked first fused, else the notes, which the query names.
GUIDE_FIRST = ("Rollout guide", "words #2 (1), meaning #1")
NOTES_FIRST = ("Mixed notes", "named")


@pytest.mark.parametrize(
    ("question", "guide", "shown", "passage"),
    [
        (
            QUESTION,
            GUIDE,
            (*GUIDE_FIRST, 3, "Steps"),
            f"{STEPS}\nAlso section 2:\n{BY_WORDS}",
        ),
        (QUESTION, SAME, (*GUIDE_FIRST, 2, "Release"), f"{STEPS}\nAlso section 2:\n{BY_WORDS}"),
        (
            f"4202 {QUESTION}",
            GUIDE,
            (*NOTES_FIRST, 2, None),
            f"{NOTES}Also section 3: Plan:\n{PLAN}",
        ),
    ],
    ids=["another-section", "same-section", "words-then-chunk"],
)
def test_the_first_hit_also_quotes_its_other_candidate(
    tmp_path: Path, question: str, guide: str, shown: tuple[str, str, int, str | None], passage: str
) -> None:
    """The first quote, a blank line, the line that names the second's section, then it.

    The guide, placed by meaning, quoted by its steps, then by its best place by words,
    which opens with its heading's line: the line names the section alone. The notes,
    named, which meaning does not place but finds, quoted by words, then by what the
    chunking quotes of their best chunk, their plan. Each hit's title, how it was found,
    and the section and heading of its first quote, as its first lines show them.
    """
    (first, *_) = hits_of(fused(tmp_path, guide).ask(question))
    assert (first.title, first.found, first.section, first.heading) == shown
    assert first.passage == passage


def test_the_second_quote_is_left_out_when_it_overlaps_the_first(tmp_path: Path) -> None:
    """The release's section, its best place by words, holds the steps: they alone."""
    (first, *_) = hits_of(fused(tmp_path, OVERLAP).ask(QUESTION))
    assert (first.title, first.section, first.heading) == ("Rollout guide", 2, "Release")
    assert first.passage == STEPS


def test_no_second_quote_by_words_that_the_body_lacks(tmp_path: Path) -> None:
    """The release notes, placed by meaning, found by words in their title alone: one quote."""
    documents = [
        (
            page("4401", "Release notes"),
            "# Intro\n\nplain words of other matters\n\n## Steps\n\n" + STEPS,
        ),
        (page("4202", "Mixed notes"), MIXED),
        (page("4203", "Undo steps"), "# Undo steps\n\nundo rollout undo\n"),
    ]
    (first, *_) = hits_of(built(tmp_path, documents, "tiny", "hybrid").ask(QUESTION))
    assert (first.title, first.found) == ("Release notes", "words #2 (1), meaning #1")
    assert (first.section, first.passage) == (2, STEPS)


class Sections:
    """One document of the sections given, read as passages reads it, by the chunking sections.

    Its best section by words is the first, its headings empty.
    """

    def __init__(self, *texts: str) -> None:
        """Join the sections' texts as the body, each section where its text lies."""
        self.body = "".join(texts)
        self.sections = list(itertools.pairwise(itertools.accumulate(map(len, texts), initial=0)))

    def embedded(self) -> Embedded:
        """Name a model whose chunks are cut by sections."""
        return Embedded(model="model", fingerprint="model", dimensions=1)

    def bounds(self, _path: str) -> list[tuple[int, int]]:
        """Give where each section starts and ends."""
        return self.sections

    def text(self, _path: str, start: int, end: int) -> str:
        """Give the body from ``start`` to ``end``."""
        return self.body[start:end]

    def heading(self, _path: str, _number: int) -> str:
        """Give no heading."""
        return ""

    def snippet(self, _path: str, _match: str) -> Passage:
        """Give the first section as the best for any words."""
        return Passage(number=1, heading="", text="")


@pytest.mark.parametrize(
    ("start", "passage"),
    [(11, "gamma delta\n\nAlso section 1:\nalpha beta\n"), (10, "\ngamma delta\n")],
    ids=["touching", "one-shared"],
)
def test_the_second_quote_is_kept_unless_the_quotes_share_a_character(
    start: int, passage: str
) -> None:
    """A first hit quoted by a chunk from ``start``, its words in the 11 characters before."""
    chunk = Matched(number=2, start=start, end=23)
    ranked = Ranking(
        paths=["one"],
        whole=True,
        matched={"one": chunk},
        nearest={"one": chunk},
        by_words={"one": (1, 1)},
        mode="hybrid",
    )
    reader = Sections("alpha beta\n", "gamma delta\n")
    (quoted,) = passages(reader, ranked, plan_query("alpha"), ["one"], first_page=True)
    assert quoted.text == passage


def test_only_the_first_page_s_first_hit_quotes_twice(hybrid: Library) -> None:
    """The notes, second, have two candidates too: one quote each, on either page.

    By meaning alone, whose ranking records no place by words, the guide quotes once.
    """
    hits = hits_of(hybrid.ask(QUESTION))
    assert "\nAlso section 2:\n" in hits[0].passage
    assert [hit for hit in hits[1:] if "Also section" in hit.passage] == []
    one = hybrid.ask(QUESTION, max_passages=1)
    then = follow(hybrid, one)
    assert then is not None
    (notes,) = hits_of(then)
    assert (notes.place, notes.title) == (2, "Mixed notes")
    assert "Also section" not in notes.passage
    (first, *_) = hits_of(hybrid.in_mode("semantic").ask(QUESTION))
    assert (first.title, first.passage) == ("Rollout guide", STEPS)


def test_the_second_quote_lengthens_the_first_hit_and_may_push_the_last_out(
    hybrid: Library,
) -> None:
    """Within the budget, fewer hits than eight: without the second quote, one more fitted.

    The next page opens at the hit pushed out. Two hits asked, two shown, the first with
    both quotes: max_passages counts hits.
    """
    answer = hybrid.ask(QUESTION)
    hits = hits_of(answer)
    second = "\n\nAlso section 2:\n" + BY_WORDS
    assert hits[0].passage.endswith(second)
    assert estimate(answer) <= BUDGET
    assert len(hits) < ASK_PASSAGES
    then = follow(hybrid, answer)
    assert then is not None
    block = parts(then)[1]
    opened = [match.start() for match in HIT.finditer(block)]
    pushed = block[opened[0] : opened[1] - len("\n\n")]
    assert hits_of(then)[0].place == len(hits) + 1
    assert estimate(answer.replace(second, "", 1)) + estimate("\n\n" + pushed) <= BUDGET
    two = hits_of(hybrid.ask(QUESTION, max_passages=2))
    assert [hit.place for hit in two] == [1, 2]
    assert two[0].passage.endswith(second)


def test_lexical_ask_quotes_each_hit_once_by_words(hybrid: Library) -> None:
    """By words alone, the notes and the guide: each by its section of the words, once."""
    hits = hits_of(hybrid.in_mode("lexical").ask(QUESTION))
    assert [(hit.title, hit.found, hit.section, hit.passage) for hit in hits[:2]] == [
        ("Mixed notes", "words #1 (2)", 2, NOTES),
        ("Rollout guide", "words #2 (1)", 2, BY_WORDS),
    ]
    assert [hit for hit in hits if "Also section" in hit.passage] == []


def test_quoted_gives_each_hit_s_passage_as_ask_shows_it_in_hybrid(hybrid: Library) -> None:
    """The same documents and texts, the first hit's with both of its quotes."""
    shown = hybrid.quoted(QUESTION, "hybrid")
    quoted = hits_of(hybrid.ask(QUESTION))
    assert [each.path for each in shown] == [hybrid.resolve(hit.ref) for hit in quoted]
    assert [each.text for each in shown] == [hit.passage for hit in quoted]
    assert "\nAlso section 2:\n" in shown[0].text
