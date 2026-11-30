"""Search and ask reranked: the first documents reordered, the rest kept, pages followed."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from opentelemetry import trace

from kb_mcp.cli.main import main
from kb_mcp.kernel.names import LONGEST_TEXT, MOST_TEXTS, ExitStatus
from kb_mcp.mcp.app import responses
from kb_mcp.mcp.app.tools import LONGEST, Library, UnanswerableError
from kb_mcp.search.adapters.reranking import Reranked, RerankError
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.reranking import Reranking
from kb_mcp.search.domain.reranking import PLACES, split_order, written
from tests.answers import NO_STRONG, built, continuation, follow, header_of, hits_of, parts
from tests.endpoint import Reranks, nothing_listening, relevance, serving
from tests.endpoint import Scripted as Embeddings
from tests.mirrors import issue, location, page
from tests.test_meaning import Ordered, titles
from tests.test_serve import guarded, served_home, served_over_stdio, talk

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch
    from _pytest.tempdir import TempPathFactory

    from kb_mcp.search.domain.search import Sort
    from tests.conftest import InMemory

QUERY = "release rollback"
DEPTH = 4
# Each page: the more of the query's words, the higher words rank it; the more "zeta",
# the higher the scripted reranker scores it.
PAGES = 6
LONG = "Lorem ipsum dolor sit amet. " * 160  # 4,480 characters
DOWN = "no answer from the reranking server (ConnectError); is it running?"
REFUSED = "qwen3-reranker-0.6b: the reranking server answered 400"
SMALL_BUDGET = 300  # estimated tokens of an answer: a few passages a page
DEEPEST_OFFSET = 100  # where a cursor's offset takes three digits


def body(number: int) -> str:
    """Write a page whose words rank it ``number``-th and whose reranking score is ``number``."""
    return f"# Release {number}\n\n" + "release rollback " * (PAGES - number) + "zeta " * number


class Scripted:
    """A reranker that scores a text by its count of "zeta", or fails as told; it records."""

    def __init__(self) -> None:
        """Answer every request, until told to fail."""
        self.asked: list[list[str]] = []
        self.failing: RerankError | None = None

    def __call__(self, _query: str, texts: Sequence[str]) -> Reranked:
        """Score the texts, or raise the failure set."""
        self.asked.append(list(texts))
        if self.failing:
            raise self.failing
        return Reranked(scores=[float(text.count("zeta")) for text in texts], tokens=None)


@pytest.fixture(scope="module")
def root(tmp_path_factory: TempPathFactory) -> Path:
    """Index a mirror of pages ranked by words in one order, by zeta in the other."""
    folder = tmp_path_factory.mktemp("reranked")
    documents = [
        *(
            (page(str(910000 + number), f"Release {number}"), body(number))
            for number in range(PAGES)
        ),
        (issue("PROJ-9", "Release zeta"), "# Release zeta\n\nrelease rollback " + "zeta " * 9),
        (page("910100", "Deep"), "# Deep\n\n" + LONG + "release rollback zeta.\n\n" + LONG),
        (page("910200", "Single"), "# Single\n\nquasar\n"),
    ]
    built(folder, documents)
    return folder


def library(root: Path, reranking: Reranking | None) -> Library:
    """Serve the index by words alone, reranked through ``reranking`` if any."""
    return Library(SqliteIndex(root / "index.sqlite"), root / "docs", None, "lexical", reranking)


def order(served: Library, query: str = QUERY) -> list[str]:
    """Give the paths in the order that search ranks them, as eval reads it."""
    return [shown.path for shown in served.ranked(query, "lexical", limit=50)[0]]


def zeta(root: Path, path: str) -> int:
    """Count the document's zetas, as it was written, title aside."""
    return (root / "docs" / path).read_text("utf-8").split("---", 2)[2].count("zeta")


def title(root: Path, path: str) -> str:
    """Read a document's title from its front matter, as the mirror wrote it."""
    text = (root / "docs" / path).read_text("utf-8")
    found = re.search(r"^title: (.+)$", text, re.MULTILINE)
    assert found is not None
    return found[1].strip("'\"")


def expected(root: Path, before: list[str], pinned: int = 0) -> list[str]:
    """Reorder the DEPTH documents after those pinned by their zetas, ties as they were."""
    moved = before[pinned : pinned + DEPTH]
    reordered = sorted(moved, key=lambda path: -zeta(root, path))
    return [*before[:pinned], *reordered, *before[pinned + DEPTH :]]


def test_the_first_documents_follow_the_scores_and_the_rest_keep_their_order(root: Path) -> None:
    """DEPTH documents reordered, highest score first; those after them as words ranked."""
    before = order(library(root, None))
    scorer = Scripted()
    after = order(library(root, Reranking(scorer, DEPTH)))
    assert after == expected(root, before)
    assert after != before
    assert len(scorer.asked) == 1
    assert len(scorer.asked[0]) == DEPTH


def test_the_first_document_alone_says_whether_a_match_is_strong(tmp_path: Path) -> None:
    """Reranking moves documents, not their strength: a weak one moved first is said.

    Words put first the page of both words, a strong match; the reranker, by its zetas,
    the page of one, which is weak, though the strong one comes second, in search and ask.
    """
    documents = [
        (page("920000", "Alpha"), "# Alpha\n\nrelease rollback\n"),
        (page("920001", "Beta"), "# Beta\n\nrelease zeta zeta zeta\n"),
    ]
    built(tmp_path, documents)
    plain, reranked = library(tmp_path, None), library(tmp_path, Reranking(Scripted(), DEPTH))
    for answer in (plain.search(QUERY), plain.ask(QUERY)):
        assert titles(answer) == ["Alpha", "Beta"]
        assert NO_STRONG not in answer
    for answer in (reranked.search(QUERY), reranked.ask(QUERY)):
        assert titles(answer) == ["Beta", "Alpha"]
        assert parts(answer)[0].endswith(f"\n{NO_STRONG}\n")


def test_a_fused_ranking_reranked_still_says_what_each_search_found(tmp_path: Path) -> None:
    """Fused, then reranked: the header and each hit keep what words and meaning found.

    Words and meaning both place Alpha first and Beta second, so fused Alpha comes first;
    the reranker, by its zetas, puts Beta first, in search and ask. Each hit still gives
    its place in each search alone, not its place reranked (mcp-tools.md: reranking moves
    documents, not what each search found).
    """
    alpha, beta = page("920000", "Alpha"), page("920001", "Beta")
    documents = [
        (alpha, "# Alpha\n\nrelease rollback\n"),
        (beta, "# Beta\n\nrelease zeta zeta zeta\n"),
    ]
    built(tmp_path, documents)
    meaning = Ordered([(location(alpha), 1, 0, 8), (location(beta), 1, 0, 8)])
    index, docs = SqliteIndex(tmp_path / "index.sqlite"), tmp_path / "docs"
    served = Library(index, docs, meaning, "hybrid")
    reranked = Library(index, docs, meaning, "hybrid", Reranking(Scripted(), DEPTH))
    for answer in (reranked.search(QUERY), reranked.ask(QUERY)):
        assert titles(answer) == ["Beta", "Alpha"]
        assert {hit.title: hit.found for hit in hits_of(answer)} == {
            "Alpha": "words #1 (2), meaning #1",
            "Beta": "words #2 (1), meaning #2",
        }
        assert header_of(answer)[0] == "Found: 2 by words (2 searched), the nearest 2 by meaning"
    assert titles(served.search(QUERY)) == ["Alpha", "Beta"]


def test_a_document_named_stays_first_and_is_not_scored(root: Path) -> None:
    """PROJ-9 named: first, as words put it, though its zetas would have it first anyway."""
    query = f"PROJ-9 {QUERY}"
    before = order(library(root, None), query)
    scorer = Scripted()
    after = order(library(root, Reranking(scorer, DEPTH)), query)
    assert before[0] == after[0] == "jira/PROJ/PROJ-9.md"
    assert after == expected(root, before, pinned=1)
    assert not any("PROJ-9" in text or "Release zeta" in text for text in scorer.asked[0])


def test_search_and_ask_show_the_order_reranked(root: Path) -> None:
    """Both tools list the documents as reranked; ask as many as fit its budget."""
    wanted = [title(root, path) for path in expected(root, order(library(root, None)))]
    reranked = library(root, Reranking(Scripted(), DEPTH))
    assert titles(reranked.search(QUERY, limit=50)) == wanted
    asked = titles(reranked.ask(QUERY))
    assert asked == wanted[: len(asked)]
    assert len(asked) > DEPTH


@pytest.mark.parametrize("sort", ["updated", "created"])
def test_nothing_is_asked_sorted_by_a_date_or_for_fewer_than_two(root: Path, sort: Sort) -> None:
    """Sorted by a date, no relevance to reorder; one document found, no order to change."""
    scorer = Scripted()
    served = library(root, Reranking(scorer, DEPTH))
    served.search(QUERY, sort=sort)
    served.search("quasar")
    assert scorer.asked == []


def test_the_text_scored_is_the_title_the_heading_and_the_words_place(root: Path) -> None:
    """At most LONGEST_TEXT; a match deep in a long section is what the reranker reads."""
    scorer = Scripted()
    order(library(root, Reranking(scorer, 64)), QUERY)
    texts = scorer.asked[0]
    assert all(len(text) <= LONGEST_TEXT for text in texts)
    (deep,) = [text for text in texts if text.startswith("Deep\n")]
    assert "release rollback zeta" in deep
    assert all(text.split("\n")[0].startswith(("Release", "Deep")) for text in texts)


def test_a_failure_keeps_the_order_and_says_why_then_waits_30_seconds(root: Path) -> None:
    """The earlier order and its note; no request within 30 seconds; one after them."""
    now = [0.0]
    scorer = Scripted()
    scorer.failing = RerankError(DOWN, "unanswered")
    served = library(root, Reranking(scorer, DEPTH, clock=lambda: now[0]))
    answer = served.search(QUERY)
    assert f" Not reranked: {DOWN}." in parts(answer)[0]
    assert titles(answer) == titles(library(root, None).search(QUERY))
    served.search(QUERY)
    assert len(scorer.asked) == 1
    now[0] = 31.0
    scorer.failing = None
    assert order(served) == expected(root, order(library(root, None)))
    assert [len(texts) for texts in scorer.asked] == [DEPTH, DEPTH]


def test_a_refusal_is_the_request_s_and_the_next_search_asks_again(root: Path) -> None:
    """A refused request falls back for that search alone."""
    scorer = Scripted()
    scorer.failing = RerankError(REFUSED, "refused")
    served = library(root, Reranking(scorer, DEPTH))
    assert "Not reranked: " in parts(served.search(QUERY))[0]
    scorer.failing = None
    assert order(served) == expected(root, order(library(root, None)))


def reranked_said(telemetry: InMemory, tool: str, call: Callable[[], str]) -> object:
    """Call a tool within its call's span, as the SDK opens one; give its ``kb_mcp.reranked``."""
    telemetry.spans.clear()
    with trace.get_tracer(__name__).start_as_current_span(f"tools/call {tool}"):
        call()
    (span,) = (
        each for each in telemetry.spans.get_finished_spans() if each.name == f"tools/call {tool}"
    )
    return (span.attributes or {}).get("kb_mcp.reranked")


def test_the_call_s_span_says_reranked_and_the_counter_why_not(
    root: Path, telemetry: InMemory
) -> None:
    """Reranked: search, ask, a next page by its cursor; then not, counted by why."""
    scorer = Scripted()
    served = library(root, Reranking(scorer, DEPTH, clock=lambda: 0.0))
    assert reranked_said(telemetry, "search", lambda: served.search(QUERY)) is True
    assert reranked_said(telemetry, "ask", lambda: served.ask(QUERY)) is True
    first = served.search(QUERY, limit=2)
    asked = len(scorer.asked)
    assert reranked_said(telemetry, "search", lambda: follow(served, first) or "") is True
    assert len(scorer.asked) == asked
    scorer.failing = RerankError(DOWN, "unanswered")
    searched = [reranked_said(telemetry, "search", lambda: served.search(QUERY)) for _ in "ab"]
    assert searched == [False, False]
    counted = {
        point.attributes["kb_mcp.rerank.fallback"]: point.value
        for point in telemetry.measured()["kb_mcp.rerank.fallbacks"].data.data_points
        if point.attributes
    }
    assert counted == {"unanswered": 1, "quiet": 1}


def pages(served: Library, answer: str) -> list[str]:
    """Follow an answer's cursors to its end; give every title, in order."""
    found = titles(answer)
    while (answer := follow(served, answer) or "") and titles(answer):
        found += titles(answer)
    return found


def test_a_cursor_carries_the_order_and_its_pages_ask_nothing(root: Path) -> None:
    """Pages of two: the reranked order, none twice, one request, the reranker down after it."""
    scorer = Scripted()
    served = library(root, Reranking(scorer, DEPTH))
    first = served.search(QUERY, limit=2)
    scorer.failing = RerankError(DOWN, "unanswered")
    every = pages(served, first)
    assert every == titles(library(root, Reranking(Scripted(), DEPTH)).search(QUERY, limit=50))
    assert len(every) == len(set(every))
    assert len(scorer.asked) == 1


def test_ask_s_cursor_carries_the_order_too(root: Path, monkeypatch: MonkeyPatch) -> None:
    """Pages of a small budget: every document, in the reranked order, once; one request."""
    monkeypatch.setattr(responses, "BUDGET", SMALL_BUDGET)
    wanted = [title(root, path) for path in expected(root, order(library(root, None)))]
    scorer = Scripted()
    served = library(root, Reranking(scorer, DEPTH))
    first = served.ask(QUERY)
    scorer.failing = RerankError(DOWN, "unanswered")
    every = pages(served, first)
    assert len(titles(first)) < len(every)
    assert every == wanted
    assert len(scorer.asked) == 1


def test_a_first_page_not_reranked_continues_unreranked(root: Path, telemetry: InMemory) -> None:
    """Fallen back first: its cursor carries no order, so its pages follow words, not reranked."""
    scorer = Scripted()
    scorer.failing = RerankError(REFUSED, "refused")
    served = library(root, Reranking(scorer, DEPTH))
    first = served.search(QUERY, limit=2)
    scorer.failing = None
    assert reranked_said(telemetry, "search", lambda: follow(served, first) or "") is False
    assert pages(served, first) == titles(library(root, None).search(QUERY, limit=50))
    assert len(scorer.asked) == 1


def cursor_of(answer: str) -> str:
    """Give the cursor that an answer's continuing call carries."""
    found = continuation(answer)
    assert found is not None
    return str(found[1]["cursor"])


@pytest.mark.parametrize(
    ("order_written", "said"),
    [
        (".AA", "give the one that the previous answer ended with"),
        (".A!", "give the one that the previous answer ended with"),
        (".AC", "give the one that the previous answer ended with"),
        ("." + "".join(chr(ord("A") + place) for place in range(26)), "ranking changed since"),
    ],
)
def test_a_cursor_whose_order_is_none_or_too_long_is_refused(
    root: Path, order_written: str, said: str
) -> None:
    """A place repeated, not one, or past the others; an order longer than the documents."""
    served = library(root, Reranking(Scripted(), DEPTH))
    base = cursor_of(served.search(QUERY, limit=2)).partition(".")[0]
    with pytest.raises(UnanswerableError, match=said):
        served.search(QUERY, limit=2, cursor=base + order_written)


def test_a_cursor_s_shorter_order_applies_to_as_many_documents(root: Path) -> None:
    """An order of two from the first document: those two swapped, the next as words put it."""
    scorer = Scripted()
    served = library(root, Reranking(scorer, DEPTH))
    build = cursor_of(served.search(QUERY, limit=2)).partition("@")[2].partition(".")[0]
    before = order(library(root, None))
    shown = titles(served.search(QUERY, limit=3, cursor=f"0@{build}.BA"))
    assert shown == [title(root, path) for path in (before[1], before[0], before[2])]
    assert len(scorer.asked) == 1


def test_a_browse_cursor_carrying_an_order_is_refused(root: Path) -> None:
    """The cursors of browse carry no order: one that does is not one of its own."""
    served = library(root, Reranking(Scripted(), DEPTH))
    base = cursor_of(served.search(QUERY, limit=2)).partition(".")[0]
    with pytest.raises(UnanswerableError, match="cursor: "):
        served.browse(scope="space:ENG", cursor=f"{base}.BA")


def test_a_cursor_writes_the_deepest_order_and_reads_it_back() -> None:
    """MOST_TEXTS places, each a character of the alphabet; read as written."""
    deepest = tuple(reversed(range(MOST_TEXTS)))
    assert len(PLACES) >= MOST_TEXTS
    assert split_order(f"8@x{written(deepest)}") == ("8@x", deepest)
    assert split_order("8@x") == ("8@x", ())
    assert split_order(None) == (None, None)


def test_a_cursor_at_a_reranking_s_deepest_fits_what_the_tools_take(tmp_path: Path) -> None:
    """Depth MOST_TEXTS, from an offset of 100 on: within LONGEST, and each next page served."""
    documents = [
        (page(str(920000 + number), f"Release {number}"), "# Release\n\nrelease rollback\n")
        for number in range(DEEPEST_OFFSET + 1)
    ]
    built(tmp_path, documents)
    served = library(tmp_path, Reranking(Scripted(), MOST_TEXTS))
    answer = served.search(QUERY, limit=50)
    cursors = []
    while found := continuation(answer):
        cursors.append(str(found[1]["cursor"]))
        answer = follow(served, answer) or ""
    assert max(int(cursor.partition("@")[0]) for cursor in cursors) >= DEEPEST_OFFSET
    assert {len(split_order(cursor)[1] or ()) for cursor in cursors} == {MOST_TEXTS}
    assert max(len(cursor) for cursor in cursors) <= LONGEST["cursor"]


# Ten pages of undoing, which words and meaning both place first for AGREEING; two notes
# holding DISAGREEING among other words, which words find for it alone and meaning, by the
# tiny model, places after the ten pages, nearer its concept: past its first ten.
AGREEING, DISAGREEING = "undo", "rollback"
OTHER = "lorem ipsum dolor sit amet consectetur adipiscing elit " * 3
GATED = (
    *(
        (page(str(4300 + number), f"Undo {number}"), f"# Undo {number}\n\nundo restore undo\n")
        for number in range(10)
    ),
    *(
        (page(str(4400 + number), f"Notes {number}"), f"# Notes {number}\n\nrollback {OTHER}\n")
        for number in range(2)
    ),
)


class Reversing:
    """A reranker that scores each text by its place, so reversing the order; it records."""

    def __init__(self) -> None:
        """Record no query yet."""
        self.asked: list[str] = []

    def __call__(self, query: str, texts: Sequence[str]) -> Reranked:
        """Score each text by its place."""
        self.asked.append(query)
        return Reranked(scores=[float(place) for place in range(len(texts))], tokens=None)


@pytest.fixture(scope="module")
def fused(tmp_path_factory: TempPathFactory) -> Library:
    """Serve GATED, embedded by the tiny model, in the hybrid mode, not reranked."""
    return built(tmp_path_factory.mktemp("gated"), list(GATED), "tiny", "hybrid")


def hybrid(served: Library, query: str) -> list[str]:
    """Give the paths in the order that a hybrid search ranks them, as eval reads it."""
    return [shown.path for shown in served.ranked(query, "hybrid", limit=50)[0]]


def test_a_gated_reranking_leaves_agreeing_searches_unreranked(fused: Library) -> None:
    """Searches that agree: nothing asked; the ranking and the answers as not reranked.

    Reranked without the gate, the same search would move: the gate kept its order.
    """
    scorer = Reversing()
    gated = fused.rerank_with(Reranking(scorer, DEPTH, gated=True))
    assert hybrid(gated, AGREEING) == hybrid(fused, AGREEING)
    assert gated.search(AGREEING) == fused.search(AGREEING)
    assert gated.ask(AGREEING) == fused.ask(AGREEING)
    assert scorer.asked == []
    always = fused.rerank_with(Reranking(Reversing(), DEPTH))
    assert hybrid(always, AGREEING) != hybrid(fused, AGREEING)


def test_a_gated_reranking_reranks_disagreeing_searches(fused: Library) -> None:
    """Searches that disagree: one request, and the DEPTH documents in the order scored."""
    scorer = Reversing()
    gated = fused.rerank_with(Reranking(scorer, DEPTH, gated=True))
    before = hybrid(fused, DISAGREEING)
    assert hybrid(gated, DISAGREEING) == [*reversed(before[:DEPTH]), *before[DEPTH:]]
    assert scorer.asked == [DISAGREEING]
    always = fused.rerank_with(Reranking(Reversing(), DEPTH))
    assert gated.search(DISAGREEING) == always.search(DISAGREEING)


def test_a_gated_first_page_not_reranked_carries_no_order(
    fused: Library, telemetry: InMemory
) -> None:
    """Left alone by the gate: no order in its cursor, its pages as not reranked, none asked."""
    scorer = Reversing()
    gated = fused.rerank_with(Reranking(scorer, DEPTH, gated=True))
    first = gated.search(AGREEING, limit=2)
    assert "." not in cursor_of(first)
    assert pages(gated, first) == titles(fused.search(AGREEING, limit=50))
    assert reranked_said(telemetry, "search", lambda: gated.search(AGREEING)) is False
    assert scorer.asked == []


def test_a_gated_reranking_counts_the_document_named_as_shared(tmp_path: Path) -> None:
    """D1: one document shared after the one named is two within the ten: nothing asked.

    Words find the beta page alone, which meaning places first: shared, a search that
    names no document disagrees and is reranked; naming the alpha page, it agrees.
    """
    documents = [
        (page("4500", "Alpha"), "# Alpha\n\nalpha\n"),
        (page("4501", "Beta"), "# Beta\n\nbeta beta\n"),
    ]
    served = built(tmp_path, documents, "tiny", "hybrid")
    scorer = Reversing()
    gated = served.rerank_with(Reranking(scorer, DEPTH, gated=True))
    assert hybrid(gated, "4500 beta") == hybrid(served, "4500 beta")
    assert scorer.asked == []
    hybrid(gated, "beta")
    assert scorer.asked == ["beta"]


# Pages of an index served over stdio: the more of "kafka retention" a text holds, the
# higher the scripted reranker scores it.
STDIO = (
    "kafka kafka kafka kafka kafka\n",
    "kafka retention\n",
    "kafka kafka\n",
    "retention kafka\n",
)


def stdio_root(tmp_path: Path, rerank: str) -> tuple[Path, Path]:
    """Index four pages by words; give a scratch home, whose settings hold ``rerank``."""
    documents = [
        (page(str(920000 + number), f"Stdio {number}"), text) for number, text in enumerate(STDIO)
    ]
    home = served_home(tmp_path, f'search_mode = "lexical"\n[rerank]\n{rerank}', documents)
    return home, tmp_path / "data"


def test_serve_reranks_its_searches_through_the_server_of_the_settings(tmp_path: Path) -> None:
    """Enabled: one request to the reranking server, and the hits in the order it scores."""
    answers = Reranks()
    with serving(answers) as url:
        home, data = stdio_root(tmp_path, f"enabled = true\nurl = {json.dumps(url)}\ndepth = 4\n")
        port = url.split(":")[2].split("/")[0]
        _, _, results = talk(
            served_over_stdio(home, port), [("search", {"query": "kafka retention"})]
        )
    found = results[0]["content"][0]["text"]
    (asked,) = answers.asked
    scores = [relevance(asked["query"], text) for text in asked["documents"]]
    plain = Library(SqliteIndex(data / "index.sqlite"), data / "docs", None, "lexical")
    before = [shown.path for shown in plain.ranked("kafka retention", "lexical", limit=4)[0]]
    after = [before[place] for place in sorted(range(len(before)), key=lambda at: -scores[at])]
    assert titles(found)[: len(after)] == [title(data, path) for path in after]
    assert "Not reranked" not in found


def test_serve_gates_its_reranking_by_the_setting(tmp_path: Path) -> None:
    """rerank.gated, in the hybrid mode: one request, for the search that disagrees alone."""
    home, data = tmp_path / "home", tmp_path / "data"
    (home / ".config" / "kb-mcp").mkdir(parents=True)
    built(data, list(GATED), "tiny")
    answers = Reranks()
    with serving(Embeddings()) as url, serving(answers) as rerank_url:
        (home / ".config" / "kb-mcp" / "config.toml").write_text(
            f'data_dir = {json.dumps(str(data))}\nmodel = "tiny"\nsearch_mode = "hybrid"\n'
            f"embedding_url = {json.dumps(url)}\n[rerank]\nenabled = true\n"
            f"url = {json.dumps(rerank_url)}\ndepth = {DEPTH}\ngated = true\n",
            encoding="utf-8",
        )
        ports = [int(each.split(":")[2].split("/")[0]) for each in (url, rerank_url)]
        given = {"ports": ports, "limit": 1, "report": str(tmp_path / "report.json")}
        calls = [("search", {"query": AGREEING}), ("search", {"query": DISAGREEING})]
        _, _, results = talk(guarded(home, given, ["serve"]), calls)
    assert [asked["query"] for asked in answers.asked] == [DISAGREEING]
    for result in results:
        assert result["isError"] is False
        assert "Not reranked" not in result["content"][0]["text"]


def test_serve_not_reranking_opens_no_socket_and_says_its_settings_go_unused(
    tmp_path: Path,
) -> None:
    """Off by default: no network at all, a search answered, rerank.url and gated not applied."""
    home, _ = stdio_root(tmp_path, 'url = "http://127.0.0.1:9/v1"\ngated = true\n')
    errlog = tmp_path / "stderr.txt"
    with errlog.open("w", encoding="utf-8") as stderr:
        _, _, results = talk(served_over_stdio(home), [("search", {"query": "kafka"})], stderr)
    assert results[0]["isError"] is False
    said = errlog.read_text("utf-8")
    assert "rerank.url" in said
    assert "ignored: rerank.gated (config.toml): reranking off" in said


def test_rerank_turns_reranking_on_and_says_why_not_when_no_server_answers(
    tmp_path: Path,
) -> None:
    """Off in the file, on by --rerank: with no server there, both tools answer, saying why."""
    with nothing_listening() as url:
        home, _ = stdio_root(tmp_path, f"enabled = false\nurl = {json.dumps(url)}\n")
        port = int(url.split(":")[2].split("/")[0])
        given = {"ports": [port], "limit": 1, "report": str(tmp_path / "report.json")}
        command = guarded(home, given, ["serve", "--rerank"])
        calls = [("search", {"query": "kafka"}), ("ask", {"question": "kafka retention"})]
        _, _, results = talk(command, calls)
    for result in results:
        assert result["isError"] is False
        assert f"Not reranked: {DOWN}" in result["content"][0]["text"]


def test_no_rerank_turns_reranking_off_whatever_the_settings_say(tmp_path: Path) -> None:
    """Enabled in the file, off by the flag: nothing asked of the server, rerank.url unused."""
    with nothing_listening() as url:
        home, _ = stdio_root(tmp_path, f"enabled = true\nurl = {json.dumps(url)}\n")
        port = int(url.split(":")[2].split("/")[0])
        given = {"ports": [port], "limit": 1, "report": str(tmp_path / "report.json")}
        command = guarded(home, given, ["serve", "--no-rerank"])
        errlog = tmp_path / "stderr.txt"
        with errlog.open("w", encoding="utf-8") as stderr:
            _, _, results = talk(command, [("search", {"query": "kafka"})], stderr)
    assert results[0]["isError"] is False
    assert "Not reranked" not in results[0]["content"][0]["text"]
    assert "ignored: rerank.url (config.toml): reranking off" in errlog.read_text("utf-8")


def test_rerank_and_no_rerank_exclude_one_another(capsys: CaptureFixture[str]) -> None:
    """Both flags: refused by the parser, exit 2, before any settings are read."""
    with pytest.raises(SystemExit) as stopped:
        main(["serve", "--rerank", "--no-rerank"])
    assert stopped.value.code == ExitStatus.REFUSED
    assert "not allowed with argument" in capsys.readouterr().err
