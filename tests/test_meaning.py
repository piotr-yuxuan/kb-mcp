"""Search by meaning and by both, through the tools, on the tiny model (plans 011, 018).

The tiny model, behind a scripted endpoint, knows a few concepts: a query of one
concept's words finds a document written with others of that concept, which lexical
search cannot.
"""

from __future__ import annotations

import functools
import re
import threading
import time
from datetime import timedelta
from typing import TYPE_CHECKING

import httpx
import pytest

from kb_mcp.kernel.names import EMBEDDINGS
from kb_mcp.mcp.app.tools import Asked, Library, ranking
from kb_mcp.search.adapters.embedding import connect
from kb_mcp.search.adapters.model_api import ModelError, endpoint
from kb_mcp.search.adapters.reranking import SEARCH, rerank
from kb_mcp.search.adapters.sqlite_index import SqliteIndex, reading
from kb_mcp.search.app.indexing import Embedding, build_index
from kb_mcp.search.app.meaning import Meaning, Nearest
from kb_mcp.search.app.reranking import Reranking
from kb_mcp.search.domain.search import Filters, Matched, Score, plan_query
from tests.answers import NO_STRONG, header_of, hits_of, parts
from tests.endpoint import (
    DIGEST,
    RERANKER,
    URL,
    Reranks,
    Scripted,
    connect_scripted,
    reranks,
    scripted,
    tiny,
)
from tests.mirrors import MOMENT, fillers, issue, location, page, write
from tests.test_ask import QUESTION, fused

if TYPE_CHECKING:
    from pathlib import Path

    from numpy.typing import NDArray

    from kb_mcp.config.settings import SearchMode
    from kb_mcp.mcp.app.tools import SearchFilters
    from kb_mcp.search.adapters.embedding import Embedder
    from kb_mcp.search.domain.indexes import SearchReader
    from kb_mcp.search.domain.search import Sort

# Where "Mixed notes" comes by words for "4002 revert release": after the issue and
# the page holding both words.
WORDS_PLACE = 2
# The documents a search by meaning gives at most, as the plan says.
NEAREST = 100
DECOYS = NEAREST + 5
TARGET = "Holiday canteen"
FAILURE = "tiny: the endpoint answered 500"
# Seconds that a failed connection stands, as the plan says.
QUIET_S = 30
MIXED = "Mixed notes"
# Its title's unknown words put it far from any query by meaning, near by words.
WORDS = "Words of many other kinds"
# Only its perks are near "holidays", a word that no document holds.
HANDBOOK = (
    "# Handbook\n\n## Intro\n\nwelcome to the company\n\n## Perks\n\n"
    "leave leave leave\n\n## Other\n\nsecret words here\n"
)


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Give a mirror of more than 100 documents, indexed with the tiny model.

    Decoys in ENG are all nearer "revert seller" than the runbook in OPS; the holiday
    page shares no word with "vacation lunch"; "Mixed notes" holds "revert" in one
    section and, in another, "rollback deploy", near "revert release" by meaning.
    """
    docs = tmp_path / "data" / "docs"
    fillers(docs)
    for number in range(DECOYS):
        write(docs, page(str(5000 + number), f"Decoy {number}"), "undo seller undo seller\n")
    write(docs, page("4001", "Rollback runbook", scope="space:OPS"), "How to restore payouts.\n")
    write(docs, page("4002", TARGET), "Leave for a meal.\n")
    write(docs, page("4003", WORDS, scope="space:OPS"), "revert release\n")
    mixed = "# Mixed notes\n\n## Notes\n\nrevert\n\n## Plan\n\nrollback deploy rollback deploy\n"
    write(docs, page("4004", MIXED, scope="space:OPS"), mixed)
    write(docs, issue("PROJ-7", "Kafka upgrade"))
    write(docs, page("4005", "Handbook"), HANDBOOK)
    embedding = Embedding(tiny(), tmp_path / "data" / "v.db")
    build_index(docs, tmp_path / "data" / "index.sqlite", MOMENT, embedding)
    return tmp_path / "data"


def library(data: Path, mode: SearchMode, meaning: Meaning | None = None) -> Library:
    """Return the tools over the data directory's index, ranking in ``mode``."""
    meaning = meaning or Meaning(connect_scripted())
    return Library(SqliteIndex(data / "index.sqlite"), data / "docs", meaning, mode)


def titles(answer: str) -> list[str]:
    """List the titles of a search's hits, in order."""
    return [hit.title for hit in hits_of(answer)]


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_a_query_without_a_word_of_its_target_finds_it_by_meaning(
    data: Path, mode: SearchMode
) -> None:
    """Nothing in common but meaning: first by meaning, and nowhere by words."""
    assert titles(library(data, mode).search("vacation lunch"))[0] == TARGET
    lexical = library(data, "lexical").search("vacation lunch")
    assert TARGET not in lexical
    assert header_of(lexical)[0] == "Found: 0 by words (2 searched)"


def test_status_names_the_model_and_its_chunks(data: Path) -> None:
    """What the server can search by meaning is said where the agent looks."""
    assert re.search(r"search by meaning: tiny, \d+ chunks", library(data, "lexical").status())


def test_a_search_by_meaning_counts_the_nearest(data: Path) -> None:
    """The count line says the documents are the nearest, at most 100 of them."""
    answer = library(data, "semantic").search("vacation lunch")
    assert header_of(answer)[0] == f"Found: the nearest {NEAREST} by meaning"
    hybrid = library(data, "hybrid").search("vacation lunch")
    # No document holds either word: none by words, the nearest 100 by meaning.
    expected = f"Found: 0 by words (2 searched), the nearest {NEAREST} by meaning"
    assert header_of(hybrid)[0] == expected
    named = library(data, "semantic").search("PROJ-7 vacation lunch")
    assert re.fullmatch(r"Found: 1 named, the nearest \d+ by meaning", header_of(named)[0])


def test_by_meaning_alone_or_by_date_no_strength_is_judged(data: Path) -> None:
    """No document holds "vacation": its nearest by meaning is weak in hybrid, unjudged alone.

    "vacation revert" finds by words the documents holding revert, one word of two: weak
    by relevance, unjudged by a date in every mode. Such a ranking judges no document.
    """
    assert NO_STRONG in library(data, "hybrid").search("vacation lunch")
    semantic = library(data, "semantic")
    assert NO_STRONG not in semantic.search("vacation lunch") + semantic.ask("vacation lunch")
    assert NO_STRONG in library(data, "lexical").search("vacation revert")
    modes: list[SearchMode] = ["lexical", "semantic", "hybrid"]
    for mode in modes:
        assert NO_STRONG not in library(data, mode).search("vacation revert", sort="updated")
    planned = plan_query("vacation revert")
    with reading(data / "index.sqlite") as reader:
        for mode, sort in (("semantic", "relevance"), ("hybrid", "updated")):
            asked = Asked(
                query="vacation revert", planned=planned, filters=Filters(), sort=sort, mode=mode
            )
            ranked = ranking(reader, Meaning(connect_scripted()), asked)
            assert ranked.paths
            assert {ranked.strength(path) for path in ranked.paths} == {None}


def test_a_filter_applies_before_the_nearest_are_cut(data: Path) -> None:
    """Over a hundred decoys are nearer, but only the runbook is in OPS's space."""
    semantic = library(data, "semantic")
    assert "Rollback runbook" not in semantic.search("revert seller", limit=50)
    assert titles(semantic.search("revert seller", filters={"scope": "space:OPS"}))[0] == (
        "Rollback runbook"
    )


@pytest.mark.parametrize("mode", ["lexical", "semantic", "hybrid"])
def test_an_issue_key_comes_first_in_every_mode(data: Path, mode: SearchMode) -> None:
    """Identifiers pin their documents, whatever ranks the rest."""
    assert titles(library(data, mode).search("PROJ-7 vacation lunch"))[0] == "Kafka upgrade"


def test_meaning_that_finds_the_document_named_alone_still_says_so(data: Path) -> None:
    """In the issue's project, meaning finds it alone: a search by meaning all the same.

    By meaning alone, the header counts it named and the nearest, none, and its hit is
    named; fused, the header names each search.
    """
    filters: SearchFilters = {"scope": "project:PROJ"}
    semantic = library(data, "semantic").search("PROJ-7 vacation lunch", filters=filters)
    assert header_of(semantic)[0] == "Found: 1 named, the nearest 0 by meaning"
    assert [hit.found for hit in hits_of(semantic)] == ["named"]
    hybrid = library(data, "hybrid").search("PROJ-7 vacation lunch", filters=filters)
    fused = r"Found: 1 named, 0 by words \(\d+ searched\), the nearest 0 by meaning"
    assert re.fullmatch(fused, header_of(hybrid)[0])
    assert [hit.found for hit in hits_of(hybrid)] == ["named"]


@pytest.mark.parametrize("mode", ["lexical", "semantic", "hybrid"])
def test_a_document_named_is_ranked_once(data: Path, mode: SearchMode) -> None:
    """First, and only first: the named issue is not ranked again where meaning finds it."""
    shown, _ = library(data, mode).ranked("PROJ-7 kafka upgrade holidays", mode, limit=500)
    paths = [each.path for each in shown]
    assert paths[0] == "jira/PROJ/PROJ-7.md"
    assert len(paths) == len(set(paths))


@pytest.mark.parametrize("sort", ["updated", "created"])
def test_sorting_by_a_date_is_the_same_in_every_mode(data: Path, sort: Sort) -> None:
    """What changed or came last is a matter of dates: the documents matching the words."""
    answers = {
        mode: library(data, mode).search("revert", sort=sort)
        for mode in ("lexical", "semantic", "hybrid")
    }
    assert answers["semantic"] == answers["lexical"] == answers["hybrid"]


def test_hybrid_shows_the_section_that_meaning_ranks_higher(data: Path) -> None:
    """Words rank "Mixed notes" second, meaning first: its plan is shown, not its notes."""
    hybrid = hits_of(library(data, "hybrid").search("revert release"))
    shown = next(hit for hit in hybrid if hit.title == MIXED)
    assert (shown.section, shown.heading, shown.passage) == (
        3,
        "Plan",
        "rollback deploy rollback deploy",
    )
    lexical = hits_of(library(data, "lexical").search("revert release"))
    shown = next(hit for hit in lexical if hit.title == MIXED)
    assert (shown.section, shown.heading) == (2, "Notes")


def test_hybrid_shows_by_meaning_a_document_that_only_meaning_finds(data: Path) -> None:
    """No word found: the perks are shown, and their snippet stops where their chunk does."""
    answer = library(data, "hybrid").search("holidays")
    expected = f"Found: 0 by words (1 searched), the nearest {NEAREST} by meaning"
    assert header_of(answer)[0] == expected
    first = hits_of(answer)[0]
    assert (first.place, first.title, first.section, first.heading) == (1, "Handbook", 3, "Perks")
    assert first.passage.startswith("leave leave leave")
    assert "secret" not in first.passage


def test_hybrid_shows_by_words_a_document_both_rank_first(tmp_path: Path) -> None:
    """A tie between the lists goes to words: the section that holds the query's word."""
    docs = tmp_path / "docs"
    fillers(docs)
    tied = "# Tied\n\n## First\n\nrevert revert revert\n\n## Second\n\nundo undo undo rollback\n"
    write(docs, page("4006", "Tied"), tied)
    build_index(docs, tmp_path / "index.sqlite", MOMENT, Embedding(tiny(), tmp_path / "v.db"))
    semantic = Library(
        SqliteIndex(tmp_path / "index.sqlite"), docs, Meaning(connect_scripted()), "semantic"
    )
    first = hits_of(semantic.search("revert"))[0]
    assert (first.section, first.heading) == (3, "Second")
    hybrid = Library(
        SqliteIndex(tmp_path / "index.sqlite"), docs, Meaning(connect_scripted()), "hybrid"
    )
    first = hits_of(hybrid.search("revert"))[0]
    assert (first.section, first.heading) == (2, "First")


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_without_vectors_meaning_falls_back_to_words_and_says_why(
    tmp_path: Path, mode: SearchMode
) -> None:
    """An index built without a model: words alone, and the commands that add meaning.

    The header says what words found, and nothing of meaning, in either mode.
    """
    docs = tmp_path / "docs"
    fillers(docs)
    write(docs, page("4002", TARGET), "Leave for a meal.\n")
    build_index(docs, tmp_path / "index.sqlite", MOMENT)
    tools = Library(SqliteIndex(tmp_path / "index.sqlite"), docs, Meaning(connect_scripted()), mode)
    answer = tools.search("meal")
    assert titles(answer) == [TARGET]
    assert parts(answer)[0].startswith("Found: 1 by words (1 searched); 1 to 1 below. ")
    assert (
        "Ranked by words alone: the index holds no vectors; check the embedding model"
        in (parts(answer)[0])
    )


def test_a_model_gone_or_pulled_again_since_the_build_falls_back(data: Path) -> None:
    """Gone from the endpoint: pull it. Other weights under its name: index again."""
    gone = library(data, "semantic", Meaning(connect_scripted(Scripted({})))).search(
        "vacation lunch"
    )
    assert "Ranked by words alone: tiny: not in Ollama's list of models" in gone
    assert "with Ollama: ollama pull tiny" in gone
    pulled = Meaning(connect_scripted(Scripted({"tiny:latest": "d2" * 32})))
    answer = library(data, "hybrid", pulled).search("vacation lunch")
    assert "tiny: the index was built with other weights of it" in parts(answer)[0]


class Failing:
    """An embedder whose every query fails, as an endpoint failing for a while would."""

    name = "tiny"
    dimensions = 16

    def __init__(self, fingerprint: str) -> None:
        """Answer to the tiny model's fingerprint."""
        self.fingerprint = fingerprint

    def documents(self, texts: list[str]) -> list[NDArray | None]:
        """Fail, whatever the texts."""
        del texts
        raise ModelError(FAILURE)

    def query(self, text: str) -> NDArray:
        """Fail, whatever the query."""
        del text
        raise ModelError(FAILURE)


def test_a_failing_query_falls_back_to_words(data: Path) -> None:
    """The search still answers, by words, and says what the endpoint answered."""
    failing = Failing(tiny().fingerprint)
    answer = library(data, "hybrid", Meaning(lambda _name: failing)).search("revert release")
    assert f"Ranked by words alone: {FAILURE}" in parts(answer)[0]
    assert titles(answer)[0] == WORDS


def test_a_query_refused_failing_or_not_answered_as_embeddings_falls_back(data: Path) -> None:
    """A 400 or a 500 for the query, or an answer that is not embeddings: words, and why."""
    refused = Meaning(connect_scripted(Scripted(refused={"revert release"})))
    answer = library(data, "hybrid", refused).search("revert release")
    assert "Ranked by words alone: tiny: the endpoint answered 400" in parts(answer)[0]
    failing = Scripted()
    tools = library(data, "hybrid", Meaning(connect_scripted(failing)))
    assert "Ranked by words alone" not in tools.search("revert release")
    failing.statuses = [500]
    answer = tools.search("revert release")
    assert "Ranked by words alone: tiny: the endpoint answered 500" in parts(answer)[0]
    answers = Scripted()

    def garbled(request: httpx.Request) -> httpx.Response:
        if b"revert release" in request.content:
            return httpx.Response(200, content=b"<html>")
        return answers(request)

    opened = endpoint(
        URL, None, EMBEDDINGS, remote_allowed=False, transport=httpx.MockTransport(garbled)
    )
    answer = library(data, "hybrid", Meaning(lambda name: connect(opened, name))).search(
        "revert release"
    )
    assert "Ranked by words alone: tiny: the endpoint's answer is not embeddings" in answer


def test_the_ranking_for_an_evaluation_is_the_search_s(data: Path) -> None:
    """``ranked`` gives the documents search shows, with their sections and texts."""
    tools = library(data, "hybrid")
    shown, note = tools.ranked("revert release", "hybrid", limit=3)
    assert note == ""
    searched = titles(tools.search("revert release", limit=3))
    assert [one.path.split("/")[-1].split("-", 1)[1] for one in shown] == [
        title.lower().replace(" ", "-") + ".md" for title in searched
    ]
    mixed = next(one for one in shown if "mixed" in one.path)
    assert (mixed.section, mixed.text) == (3, "## Plan\n\nrollback deploy rollback deploy\n")


class Connects:
    """What connects to a model, recording each connection, waiting or failing as told."""

    def __init__(
        self, answers: Scripted | None = None, *, wait: float = 0.0, fail: bool = False
    ) -> None:
        """Connect to the scripted models, after ``wait`` seconds, or fail every time."""
        self.names: list[str] = []
        self.opened = scripted(answers)
        self.wait = wait
        self.fail = fail

    def __call__(self, name: str) -> Embedder:
        """Record the connection, then connect, or fail as an endpoint not answering would."""
        self.names.append(name)
        time.sleep(self.wait)
        if self.fail:
            raise ModelError(FAILURE)
        return connect(self.opened, name)


TWO = {"tiny:latest": DIGEST, "tiny2:latest": DIGEST}


def rebuild(data: Path, model: str) -> None:
    """Build the data directory's index again, at the same moment, with ``model``."""
    embedding = Embedding(tiny(Scripted(TWO), model), data / "v.db")
    build_index(data / "docs", data / "index.sqlite", MOMENT, embedding)


def test_a_rebuilt_index_is_searched_with_its_own_vectors(data: Path) -> None:
    """Built again in the same second with a nearer page: the next search finds it."""
    tools = library(data, "semantic")
    assert titles(tools.search("holidays"))[0] == "Handbook"
    write(data / "docs", page("4010", "Vacation"), "vacation vacation vacation vacation\n")
    rebuild(data, "tiny")
    assert titles(tools.search("holidays"))[0] == "Vacation"


def test_an_index_built_with_another_model_connects_to_that_model(data: Path) -> None:
    """The model follows the index, never the one connected before; once a build."""
    connects = Connects(Scripted(TWO))
    tools = library(data, "hybrid", Meaning(connects))
    tools.search("holidays")
    tools.search("holidays")
    rebuild(data, "tiny2")
    tools.search("holidays")
    tools.search("holidays")
    assert connects.names == ["tiny", "tiny2"]


def test_a_failed_connection_stands_for_a_while_then_is_tried_again(data: Path) -> None:
    """Within 30 seconds, searches answer by words at once; the first after, connects."""
    now = [0.0]
    connects = Connects(fail=True)
    tools = library(data, "hybrid", Meaning(connects, clock=lambda: now[0]))
    for moment in (0.0, 10.0, QUIET_S - 1.0):
        now[0] = moment
        assert FAILURE in tools.search("holidays")
    assert connects.names == ["tiny"]
    now[0] = QUIET_S + 1.0
    connects.fail = False
    assert titles(tools.search("holidays"))[0] == "Handbook"
    assert connects.names == ["tiny", "tiny"]


def test_a_rebuilt_index_connects_at_once_after_a_failure(data: Path) -> None:
    """A failure stands for its build alone: the next build connects without waiting."""
    now = [0.0]
    connects = Connects(fail=True)
    tools = library(data, "hybrid", Meaning(connects, clock=lambda: now[0]))
    assert FAILURE in tools.search("holidays")
    connects.fail = False
    now[0] = 10.0
    rebuild(data, "tiny")
    assert titles(tools.search("holidays"))[0] == "Handbook"
    assert connects.names == ["tiny", "tiny"]


def test_a_stale_index_connects_no_more_while_its_build_lasts(data: Path) -> None:
    """Other weights since the build: the stale note, without a connection per search."""
    connects = Connects(Scripted({"tiny:latest": "d2" * 32}))
    tools = library(data, "hybrid", Meaning(connects))
    for _ in range(3):
        assert "the index was built with other weights of it" in tools.search("holidays")
    assert connects.names == ["tiny"]


@pytest.mark.parametrize("fail", [False, True])
def test_searches_at_once_wait_for_one_connection(data: Path, *, fail: bool) -> None:
    """The SDK runs tools in worker threads: one connects, and the others wait for it.

    Then they use its connection, or answer by words at once: never one connection each.
    """
    connects = Connects(wait=0.2, fail=fail)
    tools = library(data, "hybrid", Meaning(connects))
    answers: list[str] = []
    threads = [
        threading.Thread(target=lambda: answers.append(tools.search("holidays"))) for _ in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert connects.names == ["tiny"]
    if fail:
        assert all(FAILURE in answer for answer in answers)
    else:
        assert [titles(answer)[0] for answer in answers] == ["Handbook"] * 3


def test_a_long_section_is_shown_at_the_chunk_that_meaning_found(tmp_path: Path) -> None:
    """The second chunk of a section matches: the snippet starts there, not at the section."""
    docs = tmp_path / "docs"
    fillers(docs)
    body = "# Guide\n\n## Long\n\n" + "opening words " * 72 + "\n\n" + "leave " * 50 + "\n"
    write(docs, page("4007", "Guide"), body)
    build_index(docs, tmp_path / "index.sqlite", MOMENT, Embedding(tiny(), tmp_path / "v.db"))
    meaning = Meaning(connect_scripted())
    answer = Library(SqliteIndex(tmp_path / "index.sqlite"), docs, meaning, "semantic").search(
        "holidays"
    )
    first = hits_of(answer)[0]
    assert (first.section, first.heading) == (2, "Long")
    assert first.passage.startswith("leave leave leave")


def test_ties_by_meaning_keep_the_newest_before_the_cut(tmp_path: Path) -> None:
    """A hundred and five documents of one text tie: the hundred newest are kept, newest first."""
    docs = tmp_path / "docs"
    fillers(docs)
    # The newest has the highest id, so the order of chunks, by path, is oldest first.
    for number in range(105):
        updated = MOMENT - timedelta(days=105 - number)
        write(docs, page(str(7000 + number), "Recurring", updated=updated), "leave\n")
    build_index(docs, tmp_path / "index.sqlite", MOMENT, Embedding(tiny(), tmp_path / "v.db"))
    meaning = Meaning(connect_scripted())
    for mode in ("semantic", "hybrid"):
        tools = Library(SqliteIndex(tmp_path / "index.sqlite"), docs, meaning, mode)
        shown, _ = tools.ranked("holidays", mode, limit=500)
        assert [each.path.split("/")[-1][:4] for each in shown] == [
            str(7104 - number) for number in range(100)
        ]


class Ordered(Meaning):
    """A search by meaning that ranks the documents it is given in that order."""

    def __init__(self, order: list[tuple[str, int, int, int]]) -> None:
        """Rank these paths, each with its chunk's section number and range in the body."""
        super().__init__(connect_scripted())
        self.order = order

    def nearest(self, reader: SearchReader, query: str, filters: Filters) -> Nearest:
        """Give the scripted documents, the first nearest."""
        del reader, query, filters
        return Nearest(
            found={
                path: (
                    Score(relevance=1.0 - rank / 100, updated=MOMENT),
                    Matched(number=section, start=start, end=end),
                )
                for rank, (path, section, start, end) in enumerate(self.order)
            }
        )


def plan_of(data: Path) -> tuple[str, int, int]:
    """Give "Mixed notes", with the span of its third section: its plan."""
    path = "confluence/OPS/4004-mixed-notes.md"
    with reading(data / "index.sqlite") as reader:
        start, end = reader.bounds(path)[2]
    return path, start, end


def test_with_an_identifier_a_tie_still_goes_to_words(data: Path) -> None:
    """Both lists begin with the issue named: the notes, next in each, are shown by words."""
    path, start, end = plan_of(data)
    order = [each.path for each in library(data, "lexical").ranked("PROJ-7 notes", "lexical")[0]]
    assert order[:2] == ["jira/PROJ/PROJ-7.md", path]
    ordered = Ordered([(path, 3, start, end)])
    tools = Library(SqliteIndex(data / "index.sqlite"), data / "docs", ordered, "hybrid")
    shown = next(hit for hit in hits_of(tools.search("PROJ-7 notes")) if hit.title == MIXED)
    assert (shown.section, shown.heading) == (2, "Notes")


def test_with_an_identifier_a_place_higher_by_meaning_shows_meaning(data: Path) -> None:
    """Third by words, second by meaning, after the page named: its plan is shown."""
    path, start, end = plan_of(data)
    order = [
        each.path for each in library(data, "lexical").ranked("4002 revert release", "lexical")[0]
    ]
    assert order.index(path) == WORDS_PLACE
    ordered = Ordered([(path, 3, start, end)])
    tools = Library(SqliteIndex(data / "index.sqlite"), data / "docs", ordered, "hybrid")
    found = hits_of(tools.search("4002 revert release"))
    shown = next(hit for hit in found if hit.title == MIXED)
    assert (shown.section, shown.heading) == (3, "Plan")


RUNBOOK = "confluence/OPS/4001-rollback-runbook.md"
PROJ_7 = "jira/PROJ/PROJ-7.md"


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_a_ranking_holds_the_chunk_of_each_document_that_meaning_placed(
    data: Path, mode: SearchMode
) -> None:
    """Plan 054, criterion 5: by meaning, the best chunk's section; by words, the best one.

    For "PROJ-7 notes", meaning ranks the runbook, which words do not find, then the
    notes, both after the issue named. Semantic: meaning places both. Hybrid: the
    runbook alone, as words rank the notes higher than meaning does: they carry no
    chunk, and their best section by words, the notes'. The issue named, pinned, carries
    none, and no word of the query is in its body: section 1.
    """
    mixed, start, end = plan_of(data)
    with reading(data / "index.sqlite") as reader:
        runbook = Matched(number=1, start=0, end=24)
        plan = Matched(number=3, start=start, end=end)
        ordered = Ordered([(RUNBOOK, 1, 0, 24), (mixed, 3, start, end)])
        planned = plan_query("PROJ-7 notes")
        asked = Asked(
            query="PROJ-7 notes", planned=planned, filters=Filters(), sort="relevance", mode=mode
        )
        ranked = ranking(reader, ordered, asked)
    placed = {RUNBOOK: runbook, mixed: plan} if mode == "semantic" else {RUNBOOK: runbook}
    assert (ranked.paths[0], ranked.matched) == (PROJ_7, placed)
    tools = Library(SqliteIndex(data / "index.sqlite"), data / "docs", ordered, mode)
    sections = {each.path: each.section for each in tools.ranked("PROJ-7 notes", mode)[0]}
    assert sections[RUNBOOK] == 1
    assert sections[mixed] == (3 if mode == "semantic" else 2)
    assert sections[PROJ_7] == 1


def test_a_fused_hit_gives_its_place_in_each_search(data: Path) -> None:
    """By words, "revert release": both words in WORDS's page, one in the notes.

    By meaning, as scripted: the runbook, which no word finds, then the notes' plan. Each
    hit gives its place in each search that found it; the header, each search's count.
    """
    path, start, end = plan_of(data)
    ordered = Ordered([(RUNBOOK, 1, 0, 24), (path, 3, start, end)])
    tools = Library(SqliteIndex(data / "index.sqlite"), data / "docs", ordered, "hybrid")
    answer = tools.search("revert release")
    assert {hit.title: hit.found for hit in hits_of(answer)} == {
        WORDS: "words #1 (2)",
        MIXED: "words #2 (1), meaning #2",
        "Rollback runbook": "meaning #1",
    }
    assert header_of(answer)[0] == "Found: 2 by words (2 searched), the nearest 2 by meaning"


def test_a_fused_first_document_high_in_both_searches_is_a_strong_match(data: Path) -> None:
    """The notes: one word of "revert release", second by words, first by meaning, as scripted.

    Fused, they come first: within the first three of both searches, a strong match, at
    the third by meaning too, behind two decoys, which no word finds. Fourth, behind three,
    they still come first, but weak: the header ends with the line.
    """
    path, start, end = plan_of(data)
    decoys = [(location(page(str(5000 + n), f"Decoy {n}")), 1, 0, 24) for n in range(3)]
    for ahead, weak in ((0, False), (2, False), (3, True)):
        order = [*decoys[:ahead], (path, 3, start, end)]
        tools = Library(SqliteIndex(data / "index.sqlite"), data / "docs", Ordered(order), "hybrid")
        answer = tools.search("revert release")
        first = hits_of(answer)[0]
        place = len(order)
        assert (first.title, first.found) == (MIXED, f"words #2 (1), meaning #{place}")
        assert (NO_STRONG in answer) is weak


def test_each_ranked_document_shows_its_chunk_s_section_else_its_words_else_the_first(
    tmp_path: Path,
) -> None:
    """Plan 054, criterion 5, each case on a section other than the first where they differ.

    For "PROJ-9 PROJ-8 notes" in hybrid: the page that meaning alone finds shows the section of
    the chunk that placed it, its second; the issue named, pinned, its best section by
    words, its second too; the other issue named, whose sections hold no word of the
    query, its first.
    """
    docs = tmp_path / "docs"
    fillers(docs)
    placed, named, other = page("4100", "Placed"), issue("PROJ-9", "Kafka"), issue("PROJ-8", "Zoo")
    write(docs, placed, "# Placed\n\n## One\n\nalpha\n\n## Two\n\nbeta gamma\n")
    write(docs, named, "# Kafka\n\n## Notes\n\nnotes here\n\n## Other\n\nnothing\n")
    write(docs, other, "# Zoo\n\n## Animals\n\ngiraffes\n")
    build_index(docs, tmp_path / "index.sqlite", MOMENT, Embedding(tiny(), tmp_path / "v.db"))
    with reading(tmp_path / "index.sqlite") as reader:
        start, end = reader.bounds(location(placed))[1]
    ordered = Ordered([(location(placed), 2, start, end)])
    tools = Library(SqliteIndex(tmp_path / "index.sqlite"), docs, ordered, "hybrid")
    shown = {each.path: each.section for each in tools.ranked("PROJ-9 PROJ-8 notes", "hybrid")[0]}
    assert {path: shown[path] for path in map(location, (placed, named, other))} == {
        location(placed): 2,
        location(named): 2,
        location(other): 1,
    }


# Documents that a reranking reads at most: as many as the guide and its neighbours.
RERANKED = 13


@pytest.mark.parametrize(
    ("mode", "named", "notes"),
    [("semantic", (3, "Steps"), (3, "Plan")), ("hybrid", (2, "Release"), (2, "Notes"))],
)
def test_search_shows_a_document_by_meaning_only_where_meaning_placed_it(
    tmp_path: Path, mode: SearchMode, named: tuple[int, str], notes: tuple[int, str]
) -> None:
    """By meaning alone, each document's best chunk; fused, where meaning ranks it higher.

    The guide, named by its id, pinned, is placed by meaning alone, where meaning finds
    it, else by its best section by words; the notes, which words rank higher, too.
    Unnamed, the guide, which meaning ranks higher, shows its steps in either mode.
    """
    served = fused(tmp_path, mode=mode)
    shown = {
        hit.title: (hit.section, hit.heading) for hit in hits_of(served.search(f"4201 {QUESTION}"))
    }
    assert (shown["Rollout guide"], shown["Mixed notes"]) == (named, notes)
    placed = {hit.title: (hit.section, hit.heading) for hit in hits_of(served.search(QUESTION))}
    assert placed["Rollout guide"] == (3, "Steps")


@pytest.mark.parametrize(("mode", "notes"), [("semantic", "Plan"), ("hybrid", "Notes")])
def test_the_reranker_reads_a_chunk_only_where_meaning_placed_it(
    tmp_path: Path, mode: SearchMode, notes: str
) -> None:
    """Each document read by its title and the heading of where it was placed.

    The guide by its steps, which meaning ranks higher in either mode; the notes by their
    plan by meaning alone, by their notes fused, where words rank them higher. The guide
    named, pinned, is not read.
    """
    answers = Reranks()
    score = functools.partial(rerank, reranks(answers), RERANKER, bounds=SEARCH)
    served = fused(tmp_path, mode=mode).rerank_with(Reranking(score, RERANKED))
    served.search(QUESTION)
    served.search(f"4201 {QUESTION}")
    unnamed, named = (
        {text.split("\n")[0]: text.split("\n")[1] for text in asked["documents"]}
        for asked in answers.asked
    )
    assert (unnamed["Rollout guide"], unnamed["Mixed notes"]) == ("Steps", notes)
    assert "Rollout guide" not in named
    assert named["Mixed notes"] == notes
