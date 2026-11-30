"""The four tools on small mirrors: ranking, filters, reading and browsing."""

from __future__ import annotations

import re
import typing
from copy import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from kb_mcp.mcp.app import responses
from kb_mcp.mcp.app.tools import (
    PERSON_FILTERS,
    Library,
    SearchFilters,
    UnanswerableError,
    search_filters,
)
from kb_mcp.mirror.files import SOURCE_FILE, dumped
from kb_mcp.mirror.markdown import ROLES, Link, Mention
from kb_mcp.search.adapters import sqlite_index
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.indexing import build_index
from tests.answers import (
    NO_STRONG,
    built,
    continuation,
    follow,
    header_of,
    hits_of,
    parts,
    person_of,
)
from tests.mirrors import (
    CREATED,
    DECLARED,
    FILLERS,
    LOREM,
    MOMENT,
    PEOPLE,
    PERSONS,
    fillers,
    issue,
    location,
    page,
    unique,
    write,
)
from tests.test_people import (
    ALEX,
    ALEX_EXAMPLE,
    ROBIN,
    ROBIN_ALONE,
    SAM_2,
    SAM_3,
    SAM_ALONE,
    anchored,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from _pytest.monkeypatch import MonkeyPatch

    from kb_mcp.config.settings import SearchMode
    from kb_mcp.mirror.markdown import FrontMatter

NEWER = MOMENT + timedelta(days=1)


def refs(answer: str) -> list[str]:
    """List the keys or ids of a search's hits, in order, each cited after its source."""
    return [hit.ref.partition(":")[2] for hit in hits_of(answer)]


def facts(answer: str) -> dict[str, str]:
    """Give what each hit's second line says after its update's day, by its key or id."""
    return {hit.ref.partition(":")[2]: hit.about for hit in hits_of(answer)}


def test_words_spread_over_sections_rank_their_page_first(tmp_path: Path) -> None:
    """A page holding each word in another section beats one word in a title."""
    handbook = (
        "# Operations handbook\n\n## Brokers\n\nThe kafka brokers.\n\n"
        "## Storage\n\nThe retention of logs.\n\n## Cleanup\n\nThe compaction of logs.\n"
    )
    library = built(
        tmp_path,
        [(page("196845", "Operations handbook"), handbook), (page("196846", "Kafka"), None)],
    )
    assert refs(library.search("kafka retention compaction"))[:2] == ["196845", "196846"]


def test_an_empty_body_of_a_type_that_is_no_container_is_one_section(tmp_path: Path) -> None:
    """Review of 061: a page with an empty body is a document like any other, not a container.

    Named by its id, it is pinned first; listed by date, it is newest; its read gives its
    one empty section, and no children.
    """
    older = MOMENT - timedelta(days=1)
    library = built(
        tmp_path, [(page("200", "Plans"), ""), (page("201", "Plans", updated=older), None)]
    )
    assert refs(library.search("200 plans"))[0] == "200"
    listed = library.search(filters={"scope": "space:ENG"}, sort="updated", limit=50)
    assert refs(listed)[:2] == ["200", "201"]
    read = library.read("confluence:200", section=1)
    assert "Children:" not in read


def test_a_container_is_read_but_never_ranked(tmp_path: Path) -> None:
    """Plan 061: a container named by its id, or newest, is no hit; read gives its front matter.

    Its title's words find the page of the same words alone.
    """
    library = built(
        tmp_path, [(page("200", "Plans", type="folder"), ""), (page("201", "Plans"), None)]
    )
    assert refs(library.search("200 plans")) == ["201"]
    listed = library.search(filters={"scope": "space:ENG"}, sort="updated", limit=50)
    assert "200" not in refs(listed)
    assert "type: folder" in library.read("confluence:200")


def test_an_unaccented_query_finds_an_accented_title(tmp_path: Path) -> None:
    """Diacritics are folded on both sides."""
    library = built(tmp_path, [(page("196845", "Économie générale"), None)])
    assert refs(library.search("economie GENERALE")) == ["196845"]


@pytest.mark.parametrize(
    "query",
    ['"', "*", "NEAR", "-", "(", ":", "^", "AND", "OR", "NOT", 'kafka" OR "x', "NEAR(a b)"],
)
def test_no_query_raises(tmp_path: Path, query: str) -> None:
    """FTS5 syntax in a query is searched as words, or answered with a hint."""
    library = built(tmp_path, [(page("196845", "Kafka NEAR AND OR NOT"), None)])
    found, _ = header_of(library.search(query))
    assert found.startswith(("Found: ", "The query has no words"))


def test_a_page_with_many_matching_sections_is_one_hit(tmp_path: Path) -> None:
    """Twenty sections that match make one hit, opened at the section with every word."""
    parts_of_body = [f"## Part {number}\n\nZookeeper nodes.\n" for number in range(20)]
    body = "# Coordination\n\n" + "\n".join([*parts_of_body, "## Quorum\n\nZookeeper quorum.\n"])
    library = built(tmp_path, [(page("196845", "Coordination"), body)])
    answer = library.search("zookeeper quorum")
    assert refs(answer) == ["196845"]
    assert "\n1. confluence:196845 | section 22: Quorum | Coordination\n" in answer


def test_a_match_on_the_title_alone_opens_the_first_section(tmp_path: Path) -> None:
    """When no section holds the words, the document opens at its start."""
    body = f"# Grafana dashboards\n\n{LOREM}\n\n## Panels\n\n{LOREM}\n"
    library = built(tmp_path, [(page("196845", "Grafana dashboards"), body)])
    assert "\n1. confluence:196845 | section 1 | Grafana dashboards\n" in library.search("grafana")


@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("proj-7 kafka", "PROJ-7"),
        ("kafka 196900", "196900"),
        ("https://x.atlassian.net/wiki/spaces/ENG/pages/196900/Kafka kafka", "196900"),
        ("https://x.atlassian.net/browse/PROJ-7 kafka", "PROJ-7"),
    ],
)
def test_identifiers_come_first(tmp_path: Path, query: str, first: str) -> None:
    """A key, an id or an address in the query puts its document above every match."""
    about = "# Kafka\n\nKafka kafka kafka, see PROJ-7 and 196900.\n"
    library = built(
        tmp_path,
        [
            (page("196845", "Kafka"), about),
            (page("196900", "Unrelated"), None),
            (issue("PROJ-7", "Unrelated too"), None),
        ],
    )
    assert refs(library.search(query))[0] == first


def test_a_ref_as_answers_cite_it_comes_first(tmp_path: Path) -> None:
    """A ref of any source in the query puts its document above every match.

    That document alone: another source's document of the same key is not named. A word
    before a colon that is no source's is no ref, as before refs were cited.
    """
    about = "# Kafka\n\nKafka kafka kafka, see PROJ-7 and 196900.\n"
    library = built(
        tmp_path,
        [
            (page("196845", "Kafka"), about),
            (page("196900", "Unrelated"), None),
            (issue("PROJ-7", "Unrelated too"), None),
            (replace(issue("PROJ-7", "Kafka elsewhere"), source="tracker"), None),
            (worklog("transcript", "t-20261027-1", "Stand-up"), None),
        ],
    )

    def cited(query: str) -> list[str]:
        return [hit.ref for hit in hits_of(library.search(query))]

    assert cited("kafka confluence:196900")[0] == "confluence:196900"
    assert cited("kafka worklog:t-20261027-1")[0] == "worklog:t-20261027-1"
    assert cited("kafka jira:PROJ-7: upgraded")[:2] == ["jira:PROJ-7", "confluence:196845"]
    # A word that names no source leaves the key bare, held by both sources.
    assert sorted(cited("kafka issue:PROJ-7")[:2]) == ["jira:PROJ-7", "tracker:PROJ-7"]


@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("kafka PRB-13 jira:PRB-12", ["jira:PRB-13", "jira:PRB-12"]),
        ("kafka jira:PRB-12 PRB-13", ["jira:PRB-12", "jira:PRB-13"]),
        ("196900 kafka PRB-13", ["confluence:196900", "jira:PRB-13"]),
        ("PRB-13 kafka confluence:196900", ["jira:PRB-13", "confluence:196900"]),
    ],
)
def test_documents_named_come_in_the_order_of_their_first_mention(
    tmp_path: Path, query: str, first: list[str]
) -> None:
    """Refs, keys and ids alike: the one named first in the query comes first."""
    library = built(
        tmp_path,
        [
            (page("196845", "Kafka"), "# Kafka\n\nKafka kafka kafka.\n"),
            (page("196900", "Unrelated"), None),
            (issue("PRB-12", "Unrelated too"), None),
            (issue("PRB-13", "Unrelated as well"), None),
        ],
    )
    found = [hit.ref for hit in hits_of(library.search(query))]
    assert found[:3] == [*first, "confluence:196845"]


def test_a_query_without_a_colon_reads_no_source(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """A ref holds a colon: only a query that holds one has the index list its sources.

    Its key still pins its document; a query with a ref lists them once.
    """
    library = built(tmp_path, [(issue("PROJ-7", "Kafka upgrade"), None)])
    asked: list[str] = []
    values = sqlite_index.Reader.values

    def counting(reader: sqlite_index.Reader, name: str) -> list[tuple[str, int]]:
        asked.append(name)
        return values(reader, name)

    monkeypatch.setattr(sqlite_index.Reader, "values", counting)
    assert refs(library.search("kafka PROJ-7"))[0] == "PROJ-7"
    assert asked == []
    assert refs(library.search("kafka jira:PROJ-7"))[0] == "PROJ-7"
    assert asked == ["source"]


def test_an_exact_phrase_beats_the_same_words_scattered(tmp_path: Path) -> None:
    """The phrase decides against a newer document first by path, whose sections are shorter."""
    adjacent = f"# Monitoring\n\n## Signals\n\nConsumer lag. {LOREM}\n"
    scattered = f"# Alerting\n\n## Signals\n\nConsumer. {LOREM}\n\n## Others\n\nLag. {LOREM}\n"
    library = built(
        tmp_path,
        [
            (page("196846", "Monitoring"), adjacent),
            (page("196845", "Alerting", updated=NEWER), scattered),
        ],
    )
    assert location(page("196845", "Alerting")) < location(page("196846", "Monitoring"))
    assert refs(library.search("consumer lag"))[:2] == ["196846", "196845"]


def test_a_long_pages_title_word_keeps_its_rarity(tmp_path: Path) -> None:
    """A title word of a page of 200 sections outweighs a rare word in a newer body.

    Were the title on every section, its word would fill most rows of the index, FTS5
    would count it as worthless, and the newer page, holding the other word, would win.
    """
    long_body = "# Terraform modules\n\n" + "".join(
        f"## Part {number}\n\n{LOREM}\n\n" for number in range(200)
    )
    library = built(
        tmp_path,
        [
            (page("196845", "Terraform modules"), long_body),
            (
                page("196846", "Infrastructure", updated=NEWER),
                f"# Infrastructure\n\nWe watch for drift. {LOREM}\n",
            ),
        ],
    )
    assert refs(library.search("terraform drift"))[:2] == ["196845", "196846"]


def test_a_capped_expression_keeps_its_best_and_says_at_least(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """At its cap, an expression keeps its best documents, and the count is a bound.

    The best come last in the index's own order, so that only ranking keeps them.
    """
    titled = [(page(str(197800 + n), f"Zeta {n}"), None) for n in range(3)]
    mentioned = [(page(str(196900 + n), f"Other {n}"), f"# Other {n}\n\nZeta.\n") for n in range(5)]
    library = built(tmp_path, titled + mentioned)
    monkeypatch.setattr(sqlite_index, "PER_EXPRESSION", 3)
    answer = library.search("zeta")
    assert header_of(answer)[0] == "Found: at least 3 by words (1 searched)"
    assert sorted(refs(answer)) == ["197800", "197801", "197802"]
    for sort in ("updated", "created"):
        assert header_of(library.search("zeta", sort=sort))[0] == "Found: 8 by words (1 searched)"


def test_the_best_section_is_judged_without_the_title(tmp_path: Path) -> None:
    """A title word that a later section holds too opens that section, not the first."""
    body = f"# Rollback plan\n\n## Overview\n\n{LOREM}\n\n## Steps\n\nRoll the release back.\n"
    library = built(tmp_path, [(page("196845", "Rollback plan"), body)])
    assert "\n1. confluence:196845 | section 3: Steps | Rollback plan\n" in library.search(
        "release rollback"
    )


def test_a_later_heading_like_the_title_stays_a_heading(tmp_path: Path) -> None:
    """Only the first section's heading, the title, is left out of the headings."""
    body = f"# Rollback\n\n{LOREM}\n\n## Rollback\n\nSteps.\n"
    library = built(tmp_path, [(page("196845", "Rollback"), body)])
    assert "\n1. confluence:196845 | section 2: Rollback | Rollback\n" in library.search("rollback")


def test_a_page_id_names_confluence_documents_only(tmp_path: Path) -> None:
    """The number of an issue's id pins nothing: issues are named by their keys."""
    library = built(tmp_path, [(issue("PROJ-7", "Kafka upgrade"), None)])
    assert issue("PROJ-7", "Kafka upgrade").id == "10007"
    assert refs(library.search("10007")) == []


def test_a_ref_is_cited_by_its_source_and_read_alone_only_where_unique(tmp_path: Path) -> None:
    """Plan 057, criterion 4: hits cite ``<source>:<key or id>``, which read takes.

    PROJ-8 alone holds its key, which read takes with or without its source, as its id;
    PROJ-7 is a key of two sources, which read refuses alone, giving each ref. A parent
    is read as its ref when it is mirrored, else as its document id.
    """
    library = built(
        tmp_path,
        [
            (issue("PROJ-7", "Kafka upgrade"), None),
            (replace(issue("PROJ-7", "Kafka elsewhere"), source="tracker"), None),
            (issue("PROJ-8", "Kafka story", parent="jira:10007"), None),
            (issue("PROJ-9", "Kafka task", parent="jira:99999"), None),
        ],
    )
    found = [hit.ref for hit in hits_of(library.search("kafka"))]
    assert sorted(found) == ["jira:PROJ-7", "jira:PROJ-8", "jira:PROJ-9", "tracker:PROJ-7"]
    one = parts(library.read("jira:PROJ-8"))[1]
    assert parts(library.read("PROJ-8"))[1] == parts(library.read("10008"))[1] == one
    assert "\nref: jira:PROJ-8\n" in one
    assert "\nparent: jira:PROJ-7\n" in one
    assert "\nparent: jira:99999\n" in parts(library.read("PROJ-9"))[1]
    assert "\nref: tracker:PROJ-7\n" in parts(library.read("tracker:PROJ-7"))[1]
    with pytest.raises(UnanswerableError) as refused:
        library.read("PROJ-7")
    assert parts(str(refused.value))[1] == "jira:PROJ-7, tracker:PROJ-7"


@pytest.mark.parametrize("ref", ["tracker:PAY-9", "confluence:PAY-9", "tracker:10009"])
def test_a_ref_after_its_source_is_never_found_in_another(tmp_path: Path, ref: str) -> None:
    """A ref names its source: one that this source lacks is not mirrored.

    Whatever another source holds under that key or id: Jira holds PAY-9, of id 10009.
    """
    library = built(
        tmp_path,
        [
            (issue("PAY-9", "Payments"), None),
            (replace(issue("PAY-1", "Rollout"), source="tracker"), None),
        ],
    )
    assert library.read(ref).startswith("Not mirrored:")


@pytest.mark.parametrize(
    ("ref", "found"),
    [
        ("jira:PAY-1.", []),
        ("jira:PAY-1,", []),
        ("(jira:PAY-1)", []),
        ("`jira:PAY-1`", []),
        ("<jira:PAY-1>", []),
        ("jira:PAY-1:", []),
        ("Jira:PAY-1", []),
        ("worklog:PAY-1.", []),
        ("(Jira:PAY-9)", ["jira:PAY-9"]),
        ("`tracker:PAY-1`.", ["tracker:PAY-1"]),
    ],
)
def test_a_ref_within_a_text_is_looked_for_in_its_source_alone(
    tmp_path: Path, ref: str, found: list[str]
) -> None:
    """Whatever surrounds a ref, and in whatever case its source, it names its source's.

    The tracker holds PAY-1, which neither Jira nor the work log holds; Jira holds PAY-9.
    """
    library = built(
        tmp_path,
        [
            (issue("PAY-9", "Payments"), None),
            (replace(issue("PAY-1", "Rollout"), source="tracker"), None),
            (worklog("transcript", "t-20261027-1", "Stand-up"), None),
        ],
    )
    answer = library.read(ref)
    assert re.findall(r"^ref: (\S+)$", parts(answer)[1], re.MULTILINE) == found
    assert answer.startswith("Not mirrored:") == (not found)


def test_a_page_s_address_names_the_page_not_an_issue_of_its_id(tmp_path: Path) -> None:
    """An address names its kind: a page's id names no issue, which is cited by its key.

    The id alone, which both hold, is refused with their refs, as read takes it only
    where it is unique.
    """
    library = built(
        tmp_path, [(page("10007", "Kafka page"), None), (issue("PROJ-7", "Kafka issue"), None)]
    )
    address = "https://x.atlassian.net/wiki/spaces/ENG/pages/10007/Kafka+page"
    assert "\nref: confluence:10007\n" in parts(library.read(address))[1]
    with pytest.raises(UnanswerableError) as refused:
        library.read("10007")
    assert parts(str(refused.value))[1] == "confluence:10007, jira:PROJ-7"


def test_a_decomposed_query_is_composed_first(tmp_path: Path) -> None:
    """A query typed in NFD, as macOS often gives text, finds the composed title."""
    library = built(tmp_path, [(page("196845", "Économie générale"), None)])
    assert refs(library.search("e\u0301conomie")) == ["196845"]


def test_words_beyond_the_tenth_are_said_to_be_left_out(tmp_path: Path) -> None:
    """The answer says when a long query was cut."""
    library = built(tmp_path, [])
    words = " ".join(f"word{number}" for number in range(12))
    assert "Only the first 10 words of the query were searched." in library.search(words)


@pytest.fixture
def varied(tmp_path: Path) -> Library:
    """Serve documents of two spaces and a project, with labels, statuses and dates."""
    midnight = datetime(2026, 10, 20, tzinfo=UTC)
    return built(
        tmp_path,
        [
            (page("196845", "Kafka runbook", labels=("runbook",), updated=NEWER), None),
            (page("196846", "Kafka design", scope="space:OPS", updated=midnight), None),
            (issue("PROJ-7", "Kafka upgrade", status="À faire", updated=midnight), None),
            (issue("PROJ-8", "Kafka rollback", status="Done"), None),
        ],
    )


def test_what_changed_lists_the_newest_first(varied: Library) -> None:
    """With no words, sort="updated" lists documents by update time, newest first."""
    assert refs(varied.search(sort="updated", limit=3)) == ["196845", "PROJ-8", "196846"]


@pytest.mark.parametrize(
    ("query", "filters", "expected"),
    [
        ("kafka", {"scope": "space:ops"}, ["196846"]),
        ("kafka", {"source": "jira"}, ["PROJ-8", "PROJ-7"]),
        ("kafka", {"status": "à faire"}, ["PROJ-7"]),
        ("kafka", {"label": "RUNBOOK"}, ["196845"]),
        ("kafka 196845", {"scope": "OPS"}, ["196846"]),
        ("PROJ-7 kafka", {"scope": "project:proj", "status": "Done"}, ["PROJ-8"]),
        ("", {"label": "runbook"}, ["196845"]),
        ("", {"updated_after": "2026-10-20", "source": "jira"}, ["PROJ-8", "PROJ-7"]),
        ("", {"updated_before": "2026-10-20T00:00:01", "scope": "PROJ"}, ["PROJ-7"]),
        ("", {"updated_before": "2026-10-20", "scope": "project:PROJ"}, []),
    ],
)
def test_each_filter_narrows(
    varied: Library, query: str, filters: dict[str, str], expected: list[str]
) -> None:
    """Filters narrow a search with words, with identifiers, and with no words."""
    answer = varied.search(query, filters=filters, sort="updated" if not query else "relevance")
    assert refs(answer) == expected


@pytest.mark.parametrize(
    ("filters", "valid"),
    [
        ({"scope": "space:NOPE"}, "space:ENG, project:PROJ, space:OPS"),
        ({"scope": "NOPE"}, "ENG, PROJ, OPS"),
        ({"status": "Blocked"}, "current, Done, À faire"),
        ({"label": "nope"}, "runbook"),
    ],
)
def test_an_unknown_value_is_refused_with_the_valid_ones(
    varied: Library, filters: dict[str, str], valid: str
) -> None:
    """The refusal lists the values that documents have, inside the block."""
    with pytest.raises(UnanswerableError) as refused:
        varied.search("kafka", filters=filters)
    assert parts(str(refused.value))[1] == valid


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"filters": {"spaec": "ENG"}}, "filters: no spaec"),
        # Plan 057, criterion 5: the former filters, which scope and subtype replace.
        ({"filters": {"space": "ENG"}}, "filters: no space;"),
        ({"filters": {"project": "PROJ"}}, "filters: no project;"),
        ({"filters": {"issue_type": "Task"}}, "filters: no issue_type;"),
        ({"filters": {"updated_after": "yesterday"}}, "updated_after: an ISO 8601 date"),
        ({"filters": {"updated_after": "0001-01-01T00:00:00+05:00"}}, "updated_after: an ISO"),
        ({"filters": {"updated_before": "9999-12-31T23:59:59-05:00"}}, "updated_before: an ISO"),
        ({"filters": {"created_after": "last week"}}, "created_after: an ISO 8601 date"),
        ({"filters": {"created_before": "2026-13-01"}}, "created_before: an ISO 8601 date"),
        ({"query": "x" * 501}, "query: at most 500 characters"),
        ({"query": "kafka", "cursor": "8"}, "cursor: give the one"),
        ({"query": "kafka", "cursor": "8@0123456789abcdef"}, "cursor: the index was rebuilt"),
    ],
)
def test_arguments_that_cannot_be_served_are_refused(
    varied: Library, arguments: dict[str, object], message: str
) -> None:
    """Each refusal names what would do."""
    with pytest.raises(UnanswerableError, match=re.escape(message)):
        varied.search(**arguments)


@pytest.mark.parametrize(
    "call",
    [
        lambda library, cursor=None: library.search("lorem", limit=2, cursor=cursor),
        lambda library, cursor=None: library.ask("lorem", cursor=cursor),
        lambda library, cursor=None: library.browse(scope="space:ENG", limit=2, cursor=cursor),
    ],
    ids=["search", "ask", "browse"],
)
def test_a_cursor_is_refused_by_a_build_of_the_same_second(
    tmp_path: Path, call: Callable[..., str]
) -> None:
    """``index`` then ``embed`` can write two builds in one second: a cursor names its own."""
    library = built(tmp_path, [])
    found = continuation(call(library))
    assert found is not None
    cursor = found[1]["cursor"]
    assert parts(call(library, cursor))[1]
    build_index(tmp_path / "docs", tmp_path / "index.sqlite", MOMENT)
    with pytest.raises(UnanswerableError, match="cursor: the index was rebuilt"):
        call(library, cursor)


def test_a_query_without_words_asks_for_words(varied: Library) -> None:
    """Sorting by relevance needs words; the answer says so, without an error."""
    assert "no words to search" in varied.search("***")


@pytest.fixture
def people(tmp_path: Path) -> Library:
    """Serve the made-up people of PEOPLE, beside the fillers, all created before them."""
    return built(tmp_path, [(front, None) for front in PEOPLE])


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"subtype": "bug"}, ["PROJ-1"]),
        ({"author": "bo sample"}, ["PROJ-1", "196845"]),
        ({"assignee": "ADA EXAMPLE"}, ["PROJ-3", "PROJ-1"]),
        ({"assignee": "helene example"}, ["PROJ-2"]),
        ({"created_after": "2026-10-25"}, ["PROJ-3", "PROJ-1"]),
        ({"created_after": "2026-10-21", "created_before": "2026-10-25"}, ["PROJ-2", "196845"]),
        (
            {"created_after": "2026-10-24", "created_before": "2026-10-25T00:00:01"},
            ["PROJ-3", "PROJ-1"],
        ),
        ({"label": "Résumé"}, ["196845"]),
        ({"label": "RESUME"}, ["PROJ-3", "PROJ-2"]),
    ],
)
def test_people_and_created_dates_narrow_with_words_or_without(
    people: Library, filters: dict[str, str], expected: list[str]
) -> None:
    """Names match without regard to case or accents, a date is its midnight UTC.

    An author is a page's creator or an issue's reporter. A label equal but for case
    goes before a more used one equal but for accents.
    """
    assert refs(people.search(filters=filters, sort="created")) == expected
    assert sorted(refs(people.search("broker", filters=filters))) == sorted(expected)


@pytest.mark.parametrize(
    ("filters", "valid"),
    [
        ({"assignee": "helene"}, "Hélène Example, Ada Example"),
        ({"author": "AMPLE"}, "Bo Sample, Ada Example, A Person"),
        ({"subtype": "Epic"}, "Bug, Story, Task"),
        ({"label": "resumé"}, "resume, résumé"),
    ],
)
def test_a_refusal_lists_first_the_values_holding_what_was_given(
    people: Library, filters: dict[str, str], valid: str
) -> None:
    """Without regard to case or accents; else, and within each group, the most used first.

    A value that several have but for accents is refused too, rather than one picked.
    """
    with pytest.raises(UnanswerableError) as refused:
        people.search("broker", filters=filters)
    assert parts(str(refused.value))[1] == valid


def test_sorted_by_created_date_newest_first_with_words_or_without(people: Library) -> None:
    """Ties to the newest update; with words, the documents named first, every match counted."""
    newest = ["PROJ-3", "PROJ-1", "PROJ-2", "196845"]
    assert refs(people.search(sort="created", limit=4)) == newest
    answer = people.search("broker", sort="created")
    assert (header_of(answer)[0], refs(answer)) == ("Found: 4 by words (1 searched)", newest)
    assert refs(people.search("196845 broker", sort="created")) == ["196845", *newest[:3]]
    assert refs(people.search(sort="updated", limit=4)) == ["PROJ-2", "PROJ-3", "PROJ-1", "196845"]


@pytest.mark.parametrize("query", ["", "broker"])
def test_a_listing_by_created_date_continues_by_its_cursor(people: Library, query: str) -> None:
    """One document a page, each once, in order, with words or without."""
    answer: str | None = people.search(query, filters={"source": "jira"}, sort="created", limit=1)
    found = []
    while answer is not None:
        found += refs(answer)
        answer = follow(people, answer)
    assert found == ["PROJ-3", "PROJ-1", "PROJ-2"]


def test_a_name_matches_whole_as_shown_and_the_value_given_first(tmp_path: Path) -> None:
    """A Hangul name is no other with the same first letters, a kana keeps its voicing.

    Values compare as hits show them, spaces collapsed and composed; of several labels
    that look alike, the one given exactly is kept, else the most used, and since plan
    043 names of one key are one person, an assignee written with a no-break space the
    one without. A value matching several but for accents alone, and none but for case,
    is refused.
    """
    library = built(
        tmp_path,
        [
            (
                issue("PROJ-1", "Broker crash", assignee="에이다 예시", labels=("backend", "café")),
                None,
            ),
            (
                issue(
                    "PROJ-2",
                    "Broker alert",
                    assignee="Ada\u00a0 Example",
                    labels=("backend", "cafe"),
                ),
                None,
            ),
            (issue("PROJ-3", "Broker retention", assignee="はら", labels=("Backend",)), None),
            (issue("PROJ-4", "Broker upgrade", assignee="Ada Example", labels=("\u2102",)), None),
        ],
    )
    for refused in ({"assignee": "오이디 아시"}, {"assignee": "ばら"}, {"label": "CAFÈ"}):
        with pytest.raises(UnanswerableError, match=r"^\S+: no document has "):
            library.search("broker", filters=refused)
    kept = {
        "에이다 예시": ["PROJ-1"],
        "Ada\u00a0 Example": ["PROJ-2", "PROJ-4"],
        "ada example": ["PROJ-2", "PROJ-4"],
    }
    for assignee, expected in kept.items():
        assert refs(library.search(filters={"assignee": assignee}, sort="created")) == expected
    labels = {
        "Backend": ["PROJ-3"],
        "BACKEND": ["PROJ-1", "PROJ-2"],
        "cafe\u0301": ["PROJ-1"],
        "c": ["PROJ-4"],  # the double-struck capital C, a capital once decomposed
    }
    for label, expected in labels.items():
        assert refs(library.search(filters={"label": label}, sort="created")) == expected


# The made-up people of tests/samples.py, each with the account id that Atlassian gives.
ACCOUNTS = {"A Person": "account-1", "Another Person": "account-2"}
EARLIER = CREATED - timedelta(days=7)


def held(role: str, name: str, *at: datetime) -> Mention:
    """Give one of ACCOUNTS's people in a role, with their account and comment times."""
    return Mention(role=role, name=name, identity=f"atlassian:{ACCOUNTS[name]}", at=at)


# Four issues, each person in every role. A Person comments three times on PROJ-1 and
# once on PROJ-2, before the comment of Another Person's there; Another Person once on
# each of PROJ-2, PROJ-3 and PROJ-4. PROJ-2's creator is its author; PROJ-3 has none.
COMMENTED = (
    issue(
        "PROJ-1",
        "Broker crash",
        people=(
            held("author", "A Person"),
            held("creator", "Another Person"),
            held("assignee", "A Person"),
            held("commenter", "A Person", *(CREATED + timedelta(hours=n) for n in range(3))),
        ),
    ),
    issue(
        "PROJ-2",
        "Broker alert",
        people=(
            held("author", "Another Person"),
            held("creator", "Another Person"),
            held("commenter", "A Person", EARLIER),
            held("commenter", "Another Person", CREATED),
        ),
    ),
    issue(
        "PROJ-3",
        "Broker retention",
        people=(held("author", "A Person"), held("commenter", "Another Person", EARLIER)),
    ),
    issue(
        "PROJ-4",
        "Broker upgrade",
        people=(
            held("author", "Another Person"),
            held("creator", "A Person"),
            held("commenter", "Another Person", CREATED + timedelta(hours=3)),
        ),
    ),
)


@pytest.fixture
def commented(tmp_path: Path) -> Library:
    """Serve the issues of COMMENTED, beside the fillers."""
    return built(tmp_path, [(front, None) for front in COMMENTED])


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"creator": "another person"}, ["PROJ-1", "PROJ-2"]),
        ({"creator": "A PERSON"}, ["PROJ-4"]),
        ({"author": "another person"}, ["PROJ-2", "PROJ-4"]),
        ({"commenter": "a person"}, ["PROJ-1", "PROJ-2"]),
        ({"commenter": "another person"}, ["PROJ-2", "PROJ-3", "PROJ-4"]),
        ({"creator": "another person", "commenter": "another person"}, ["PROJ-2"]),
        ({"commented_after": "2026-10-25"}, ["PROJ-1", "PROJ-2", "PROJ-4"]),
        ({"commented_before": "2026-10-25"}, ["PROJ-2", "PROJ-3"]),
        ({"commented_after": "2026-10-25T02:00Z"}, ["PROJ-1", "PROJ-4"]),
        (
            {"commented_after": "2026-10-25T02:00:01Z", "commented_before": "2026-10-25T03:00Z"},
            [],
        ),
        ({"commented_after": "2026-10-20", "commented_before": "2026-10-24"}, []),
        ({"commenter": "a person", "commented_after": "2026-10-25"}, ["PROJ-1"]),
        ({"commenter": "another person", "commented_before": "2026-10-25"}, ["PROJ-3"]),
    ],
)
def test_creator_and_commenter_narrow_by_role_and_comment_dates_by_one_comment(
    commented: Library, filters: dict[str, str], expected: list[str]
) -> None:
    """A name matches the people of its role alone; a comment date, the commenter's comments.

    Without a commenter, anyone's. PROJ-2 has a comment of A Person's before the 25th and
    one of Another Person's on it: A Person did not comment there from the 25th on. Both
    dates are met by one comment: neither of PROJ-2's, on the 18th and the 25th, falls
    from the 20th to the 24th, though one is after the 20th and the other before the 24th.
    """
    assert sorted(refs(commented.search(filters=filters, sort="created"))) == expected
    assert sorted(refs(commented.search("broker", filters=filters))) == expected


@pytest.mark.parametrize(
    ("filters", "valid"),
    [
        ({"creator": "nobody"}, "Another Person, A Person"),
        ({"commenter": "nobody"}, "Another Person, A Person"),
        ({"assignee": "another person"}, "A Person"),
    ],
)
def test_a_name_that_no_document_has_in_its_role_is_refused_with_the_valid_ones(
    commented: Library, filters: dict[str, str], valid: str
) -> None:
    """The most frequent first, counted by documents: A Person's four comments are on two."""
    with pytest.raises(UnanswerableError) as refused:
        commented.search("broker", filters=filters)
    header, block, _ = parts(str(refused.value))
    assert (header.partition(":")[0], block) == (next(iter(filters)), valid)


def test_an_issue_s_hit_names_its_creator_only_when_not_its_author(commented: Library) -> None:
    """After the author, so that the usual issue, filed by its creator, costs nothing more."""
    assert facts(commented.search("broker")) == {
        "PROJ-1": "Task | To Do | assignee A Person | author A Person | creator Another Person",
        "PROJ-2": "Task | To Do | unassigned | author Another Person",
        "PROJ-3": "Task | To Do | unassigned | author A Person",
        "PROJ-4": "Task | To Do | unassigned | author Another Person | creator A Person",
    }


def test_read_shows_each_role_by_name_and_a_commenter_s_count_and_last_day(
    commented: Library,
) -> None:
    """One line per role, in the order of the roles, before the created date."""
    expected = {
        "PROJ-1": [
            "author: A Person",
            "creator: Another Person",
            "assignee: A Person",
            "commenter: A Person (3, last 2026-10-25)",
        ],
        "PROJ-2": [
            "author: Another Person",
            "creator: Another Person",
            "commenter: A Person (1, last 2026-10-18); Another Person (1, last 2026-10-25)",
        ],
    }
    for ref, roles in expected.items():
        lines = parts(commented.read(ref))[1].splitlines()
        start = lines.index(roles[0])
        assert lines[start : start + len(roles) + 1] == [*roles, "created: 2026-10-20 21:52 UTC"]


def test_read_names_ten_people_of_a_role_whole_then_how_many_more(tmp_path: Path) -> None:
    """A name that a hit cuts at 60 characters comes whole; the line, though long, too."""
    names = [f"Person {number:02} {'x' * 60}" for number in range(12)]
    people = (
        Mention(role="author", name=names[0]),
        *(Mention(role="commenter", name=each, at=(CREATED,)) for each in names),
    )
    library = built(tmp_path, [(issue("PROJ-1", "Broker", people=people), None)])
    assert facts(library.search("broker"))["PROJ-1"].endswith(f"| author {names[0][:59]}…")
    shown = "; ".join(f"{each} (1, last 2026-10-25)" for each in names[:10])
    read = parts(library.read("PROJ-1"))[1]
    assert f"\nauthor: {names[0]}\n" in read
    assert f"\ncommenter: {shown}; 2 more\n" in read


def test_no_answer_holds_an_account_id(commented: Library, tmp_path: Path) -> None:
    """The mirror keeps each person's account id; the tools serve names alone."""
    markdown = (tmp_path / "docs" / location(COMMENTED[0])).read_text(encoding="utf-8")
    assert ACCOUNTS["A Person"] in markdown
    answers = [
        commented.search("broker"),
        commented.search(filters={"commenter": "a person"}, sort="created"),
        commented.ask("broker crash"),
        *(commented.read(front.key or front.id) for front in COMMENTED),
        commented.browse(scope="project:PROJ"),
        commented.status(),
    ]
    with pytest.raises(UnanswerableError) as refused:
        commented.search(filters={"commenter": "nobody"})
    served = [*answers, str(refused.value)]
    assert [each for each in served if any(id_ in each for id_ in ACCOUNTS.values())] == []


def worklog(document_type: str, id_: str, title: str, *names: str) -> FrontMatter:
    """Give a meeting or a transcript of the work log, its participants by name, in order."""
    return replace(
        page(id_, title),
        source="worklog",
        type=document_type,
        scope="folder:worklog",
        people=tuple(Mention(role="participant", name=name) for name in names),
        version=None,
        revision="0123456789abcdef",
    )


# Three meetings and three transcripts, beside the fillers, which A Person wrote, and a
# page that Sam Sample wrote. By meetings, then documents: Sam Sample 3 and 4, Alex
# Example 2 and 3, Robin Example 1 and 2, Kim (not in the header) 1 and 1; You, whom the
# caption tool writes, 0 and 3, more documents than Robin's; Unverified 0 and 1. The
# stand-up and its transcript link each other.
MET = (
    page("196845", "Lorem notes", author="Sam Sample"),
    replace(
        worklog(
            "meeting",
            "m-20261027-payments-stand-up",
            "Payments stand-up",
            *("Alex Example", "Sam Sample"),
        ),
        links=(Link(relation="transcript", document="worklog:t-20261027-1"),),
    ),
    worklog(
        "meeting",
        "m-20261027-ledger-review",
        "Ledger review",
        *("Robin Example", "Kim (not in the header)", "Sam Sample"),
    ),
    worklog("meeting", "m-20261027-vendor-call", "Vendor call", "Sam Sample", "Alex Example"),
    replace(
        worklog("transcript", "t-20261027-1", "Stand-up", "Alex Example", "Sam Sample", "You"),
        links=(Link(relation="summary", document="worklog:m-20261027-payments-stand-up"),),
    ),
    worklog("transcript", "t-20261020-1", "Retrospective", "You", "Unverified"),
    worklog("transcript", "t-20261021-1", "Planning", "You", "Robin Example"),
)


@pytest.fixture
def met(tmp_path: Path) -> Library:
    """Serve the documents of MET, beside the fillers."""
    return built(tmp_path, [(front, None) for front in MET])


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "sam sample",
            [
                "m-20261027-ledger-review",
                "m-20261027-payments-stand-up",
                "m-20261027-vendor-call",
                "t-20261027-1",
            ],
        ),
        ("KIM (not in the HEADER)", ["m-20261027-ledger-review"]),
        ("kim", ["m-20261027-ledger-review"]),
        ("you", ["t-20261020-1", "t-20261021-1", "t-20261027-1"]),
    ],
)
def test_participant_narrows_to_the_documents_naming_that_person_in_any_case(
    met: Library, name: str, expected: list[str]
) -> None:
    """A meeting's participants and a transcript's speakers alike, by their whole name.

    Sam Sample's page is not among them: its author is no participant. Since plan 043, a
    trailing part in brackets is no part of a name: Kim is Kim (not in the header).
    """
    filters = {"participant": name}
    assert sorted(refs(met.search(filters=filters, sort="created"))) == expected
    assert sorted(refs(met.search("lorem", filters=filters))) == expected


@pytest.mark.parametrize(
    ("filters", "valid"),
    [
        (
            {"participant": "nobody"},
            "Sam Sample, Alex Example, Robin Example, Kim (not in the header), You, Unverified",
        ),
        (
            {"participant": "robin"},
            "Robin Example, Sam Sample, Alex Example, Kim (not in the header), You, Unverified",
        ),
        (
            {"participant": "a person"},
            "Sam Sample, Alex Example, Robin Example, Kim (not in the header), You, Unverified",
        ),
        ({"author": "alex example"}, "A Person, Sam Sample"),
        (
            {"person": "nobody"},
            (
                "A Person, Sam Sample, Alex Example, Robin Example, Kim (not in the header),"
                " You, Unverified"
            ),
        ),
    ],
)
def test_a_participant_that_no_document_names_is_refused_meetings_first(
    met: Library, filters: dict[str, str], valid: str
) -> None:
    """By the meetings naming them, then the documents: You never leads, nor Unverified.

    A name matches whole, so Robin alone is not Robin Example, listed first as the name
    that holds it. A Person, the fillers' author, is no participant, nor is a participant
    an author. A person, of every role, comes by the documents other than transcripts
    first, as a participant by meetings.
    """
    with pytest.raises(UnanswerableError) as refused:
        met.search("lorem", filters=filters)
    header, block, _ = parts(str(refused.value))
    assert (header.partition(":")[0], block) == (next(iter(filters)), valid)


def test_read_shows_a_meeting_s_participants_and_its_transcript_and_back(met: Library) -> None:
    """Participants as written, in order, then the link's line, before the created date.

    The ref that the line gives opens the document linked, which links back.
    """
    expected = {
        "m-20261027-payments-stand-up": [
            "participant: Alex Example; Sam Sample",
            "transcript: worklog:t-20261027-1",
        ],
        "t-20261027-1": [
            "participant: Alex Example; Sam Sample; You",
            "summary: worklog:m-20261027-payments-stand-up",
        ],
    }
    for ref, lines in expected.items():
        shown = parts(met.read(ref))[1].splitlines()
        start = shown.index(lines[0])
        assert shown[start : start + 3] == [*lines, "created: 2026-10-20 21:52 UTC"]
        linked = lines[1].partition(": ")[2]
        assert f"ref: {linked}" in parts(met.read(linked))[1].splitlines()


def test_read_names_ten_links_of_a_relation_whole_then_how_many_more(tmp_path: Path) -> None:
    """Twelve meetings that one transcript summarises, each id of 64 characters after its day."""
    meetings = [f"m-20261027-{number:02}-{'x' * 61}" for number in range(12)]
    links = tuple(Link(relation="summary", document=f"worklog:{each}") for each in meetings)
    front = replace(worklog("transcript", "t-20261027-1", "Stand-up"), links=links)
    read = parts(built(tmp_path, [(front, None)]).read("t-20261027-1"))[1]
    shown = "; ".join(f"worklog:{each}" for each in meetings[:10])
    assert f"\nsummary: {shown}; 2 more\n" in read
    assert "\ntranscript:" not in read


# Plan 043's persons, over the mirror of tests.mirrors.PERSONS: Robin Example's identity,
# written Robin Sample on its newest document, wrote a page, created an issue and
# commented twice on another, and attended three meetings, the review's transcript
# naming Robin, who speaks there.
ROBIN_DOCUMENTS = [
    "300001",
    "PAY-1",
    "PAY-2",
    "m-20261020-planning",
    "m-20261020-review",
    "m-20261020-stand-up",
    "t-20261020-1",
]


@pytest.fixture
def persons(tmp_path: Path) -> Library:
    """Serve the documents of PERSONS, beside the fillers, joined without aliases."""
    return built(tmp_path, [(front, None) for front in PERSONS])


@pytest.mark.parametrize("value", ["robin example", "Robin Sample", ROBIN])
def test_a_person_is_found_in_any_role_by_any_of_their_names_or_their_id(
    persons: Library, value: str
) -> None:
    """Plan 043, criterion 6: Robin's page, issues and meetings, of three sources, alike.

    With words or without.
    """
    filters = {"person": value}
    assert sorted(refs(persons.search(filters=filters, sort="created"))) == ROBIN_DOCUMENTS
    assert sorted(refs(persons.search("lorem", filters=filters))) == ROBIN_DOCUMENTS


def test_a_name_of_several_persons_is_refused_listing_each_by_id(persons: Library) -> None:
    """Without aliases, Sam Sample is two identities and the stand-up's name alone.

    Each by name, id, documents by role then source, and the last day one was updated,
    those of the most documents first, then by id; the id of one keeps that person's
    documents alone.
    """
    with pytest.raises(UnanswerableError) as refused:
        persons.search("lorem", filters={"person": "Sam Sample"})
    header, block, _ = parts(str(refused.value))
    each = {
        SAM_2: f"Sam Sample, {SAM_2}: author 1; jira 1; last updated 2026-10-21",
        SAM_3: f"Sam Sample, {SAM_3}: author 1; jira 1; last updated 2026-10-20",
        SAM_ALONE: f"Sam Sample, {SAM_ALONE}: participant 2; worklog 2; last updated 2026-10-20",
    }
    assert header.strip() == 'person: "Sam Sample" names 3 persons; give the id of one:'
    assert block.splitlines() == [each[person] for person in (SAM_ALONE, *sorted((SAM_2, SAM_3)))]
    assert refs(persons.search(filters={"person": SAM_3}, sort="created")) == ["PAY-2"]
    alone = sorted(refs(persons.search(filters={"person": SAM_ALONE}, sort="created")))
    assert alone == ["m-20261020-stand-up", "t-20261020-3"]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"creator": "Robin Sample"}, ["PAY-1"]),
        ({"creator": "robin example"}, ["PAY-1"]),
        ({"commenter": "Robin Sample"}, ["PAY-2"]),
        ({"author": ROBIN}, ["300001"]),
        (
            {"participant": "Alex Example"},
            ["m-20261020-review", "m-20261020-stand-up", "t-20261020-1"],
        ),
        ({"person": ALEX}, ["t-20261021-1", "t-20261021-2"]),
    ],
)
def test_each_filter_of_a_role_keeps_its_person_under_any_of_their_names(
    persons: Library, filters: dict[str, str], expected: list[str]
) -> None:
    """Robin created PAY-1 as Robin Sample, and commented on PAY-2 as Robin Example.

    Alex Example (not in the header) is the stand-up's Alex Example, and Alex the
    review's, by its transcript; Alex in the two unlinked transcripts, a person apart.
    """
    assert sorted(refs(persons.search(filters=filters, sort="created"))) == expected


@pytest.mark.parametrize(
    ("filters", "several"),
    [
        ({"author": "Sam Sample"}, [SAM_2, SAM_3]),
        ({"participant": "robin"}, [ROBIN, ROBIN_ALONE]),
        ({"person": "Alex"}, [ALEX_EXAMPLE, ALEX]),
    ],
)
def test_a_role_s_name_is_refused_when_several_persons_hold_it_there(
    persons: Library, filters: dict[str, str], several: list[str]
) -> None:
    """Only those with a document in the role: the stand-up's Sam Sample wrote nothing.

    The review's Robin is Robin Example's identity, the planning's a person apart; the
    review's Alex is Alex Example, the unlinked transcripts' another. Those of
    the most documents first, then by id.
    """
    with pytest.raises(UnanswerableError) as refused:
        persons.search(filters=filters, sort="created")
    header, block, _ = parts(str(refused.value))
    assert header.startswith(f"{next(iter(filters))}: ")
    assert [line.split(", ")[1].partition(":")[0] for line in block.splitlines()] == several


def test_a_name_written_as_one_of_several_persons_writes_it_keeps_that_person(
    tmp_path: Path,
) -> None:
    """Identities Robin (Ops) and Robin (Sales), whose names share a key, each created one.

    The name as one of them is written, its annotation's spaces aside, keeps its issue,
    as in plan 042; Robin alone, which could be either, is refused naming both.
    """
    ops = Mention(role="creator", name="Robin (Ops)", identity="atlassian:acct-0005")
    sales = Mention(role="creator", name="Robin (Sales)", identity="atlassian:acct-0006")
    library = built(
        tmp_path,
        [
            (issue("PAY-1", "Ledger export", people=(ops,)), None),
            (issue("PAY-2", "Ledger rounding", people=(sales,)), None),
        ],
    )
    for value, expected in [("Robin (Ops)", "PAY-1"), ("robin(sales )", "PAY-2")]:
        assert refs(library.search(filters={"creator": value}, sort="created")) == [expected]
    with pytest.raises(UnanswerableError, match=r'^creator: "Robin" names 2 persons;'):
        library.search(filters={"creator": "Robin"}, sort="created")


def test_a_bare_name_of_several_persons_is_refused_though_one_writes_it_so(
    tmp_path: Path,
) -> None:
    """Identities Alex (Ops) and Alex (Sales), beside the unlinked transcripts' Alex.

    Alex could be any of the three, so it is refused listing each; Alex (Ops) is the
    identity that alone writes it so.
    """
    ops = Mention(role="author", name="Alex (Ops)", identity="atlassian:acct-0010")
    sales = Mention(role="author", name="Alex (Sales)", identity="atlassian:acct-0011")
    fronts = (
        *PERSONS,
        page("300002", "Ops runbook", people=(ops,)),
        page("300003", "Sales runbook", people=(sales,)),
    )
    library = built(tmp_path, [(front, None) for front in fronts])
    with pytest.raises(UnanswerableError) as refused:
        library.search(filters={"person": "Alex"}, sort="created")
    header, block, _ = parts(str(refused.value))
    assert header.strip() == 'person: "Alex" names 3 persons; give the id of one:'
    listed = {line.split(", ")[1].partition(":")[0] for line in block.splitlines()}
    assert listed == {ALEX, anchored("account\nacct-0010"), anchored("account\nacct-0011")}
    assert refs(library.search(filters={"person": "Alex (Ops)"}, sort="created")) == ["300002"]


@pytest.mark.parametrize(
    "filters",
    [{"author": "Alex Example"}, {"creator": SAM_3}, {"person": "p-0123456789abcdef"}],
)
def test_a_person_without_a_document_in_the_role_is_refused_with_its_names(
    persons: Library, filters: dict[str, str]
) -> None:
    """As a name that no document has: Alex Example wrote nothing, PAY-2's author created none.

    An id that no person has, likewise.
    """
    with pytest.raises(UnanswerableError, match=r"^\S+: no document has "):
        persons.search(filters=filters, sort="created")


def test_a_person_s_answer_opens_with_who_they_are_and_each_hit_ends_with_their_roles(
    persons: Library,
) -> None:
    """Plan 043, criterion 6, the newest first: Robin's names and how each joined.

    Robin's identity is named as on PAY-1, its newest document; its names are written by
    the identity, by name in the meetings, and as the review's speaker. The documents by
    role and by source, the most first; the unlinked Robin, perhaps the same, with the
    alias that would join them. Each hit's line of who and when ends with Robin's roles
    there, a commenter's with the comments' count and the last day.
    """
    answer = persons.search(filters={"person": "Robin Example"}, sort="updated")
    assert person_of(answer) == [
        (
            f"Person: Robin Sample, {ROBIN}: participant 4, author 1, commenter 1, creator 1;"
            " worklog 4, jira 2, confluence 1; last updated 2026-10-21."
        ),
        (
            "Names: Robin Example, Robin Sample by its identity; Robin Example, robin EXAMPLE"
            " by name; Robin by attendance."
        ),
        (
            f"Perhaps the same, not joined: {ROBIN_ALONE};"
            f' the alias "Robin" = "{ROBIN}" would join them.'
        ),
    ]
    roles = {ref: said.rpartition(" | ")[2] for ref, said in facts(answer).items()}
    assert list(roles.items()) == [
        ("PAY-1", "Robin Sample: creator"),
        ("300001", "Robin Sample: author"),
        ("PAY-2", "Robin Sample: commenter 2 (last 2026-10-20)"),
        ("m-20261020-planning", "Robin Sample: participant"),
        ("m-20261020-review", "Robin Sample: participant"),
        ("m-20261020-stand-up", "Robin Sample: participant"),
        ("t-20261020-1", "Robin Sample: participant"),
    ]


def test_a_one_word_name_of_an_identity_is_never_shown_as_perhaps_the_same(
    tmp_path: Path,
) -> None:
    """With an identity named Robin, one word, the review's speaker Robin is ambiguous.

    It is then a person by name alone, as is the planning's; but an alias of Robin would
    also take the name from that identity, which the unlinked transcript's Robin joins:
    the answer narrowed to Robin Example suggests none.
    """
    robin = Mention(role="author", name="Robin", identity="atlassian:acct-0004")
    library = built(
        tmp_path,
        [(front, None) for front in (*PERSONS, issue("PAY-3", "Ledger audit", people=(robin,)))],
    )
    lines = person_of(library.search(filters={"person": "Robin Example"}, sort="updated"))
    assert lines[0].startswith(f"Person: Robin Sample, {ROBIN}: ")
    assert not [line for line in lines if line.startswith("Perhaps the same")]
    alone = library.search(filters={"person": ROBIN_ALONE}, sort="created")
    assert sorted(refs(alone)) == ["t-20261020-1", "t-20261020-2"]


# An identity named Robin, one word, as the site may name a colleague.
ROBIN_ACCOUNT = Mention(role="author", name="Robin", identity="atlassian:acct-0004")


@pytest.mark.parametrize(
    ("extra", "perhaps"),
    [((), [ROBIN_ALONE]), ((issue("PAY-3", "Ledger audit", people=(ROBIN_ACCOUNT,)),), [])],
    ids=["no account named Robin", "an account named Robin"],
)
def test_a_speaker_whom_an_identity_holds_is_never_shown_as_perhaps_the_same(
    tmp_path: Path, extra: tuple[FrontMatter, ...], perhaps: list[str]
) -> None:
    """An unlinked transcript's Robin: a name alone, or the identity named Robin's by name.

    A person of an identity is not one by name alone, and an alias of Robin would take
    the speaker from that identity: Robin Example's answer offers Robin only without it.
    """
    example = Mention(role="author", name="Robin Example", identity="atlassian:acct-0001")
    documents = (
        page("300001", "Ledger runbook", people=(example,)),
        worklog("transcript", "t-20261022-1", "Pairing", "Robin"),
        *extra,
    )
    library = built(tmp_path, [(front, None) for front in documents])
    lines = person_of(library.search(filters={"person": "Robin Example"}, sort="updated"))
    offered = [
        line.removeprefix("Perhaps the same, not joined: ").partition(";")[0]
        for line in lines
        if line.startswith("Perhaps the same")
    ]
    assert lines[0].startswith("Person: Robin Example, ")
    assert offered == perhaps


def test_a_word_that_an_identity_writes_is_never_shown_after_an_alias_moves_it(
    tmp_path: Path,
) -> None:
    """The identity named Robin, which an alias moves to Sam Sample's, still names Robin.

    The unlinked transcript's Robin joins that person by the identity's name: an alias of
    Robin would take the name from it, so Robin Example's answer suggests none.
    """
    example = Mention(role="author", name="Robin Example", identity="atlassian:acct-0001")
    sam = Mention(role="author", name="Sam Sample", identity="atlassian:acct-0002")
    documents = (
        page("300001", "Ledger runbook", people=(example,)),
        issue("PAY-1", "Ledger export", people=(sam,)),
        issue("PAY-3", "Ledger audit", people=(ROBIN_ACCOUNT,)),
        worklog("transcript", "t-20261022-1", "Pairing", "Robin"),
    )
    for front in documents:
        write(tmp_path / "docs", front)
    aliases = {"atlassian:acct-0004": "atlassian:acct-0002"}
    build_index(tmp_path / "docs", tmp_path / "index.sqlite", MOMENT, aliases=aliases)
    library = Library(SqliteIndex(tmp_path / "index.sqlite"), tmp_path / "docs")
    lines = person_of(library.search(filters={"person": "Robin Example"}, sort="updated"))
    assert lines[0].startswith("Person: Robin Example, ")
    assert not [line for line in lines if line.startswith("Perhaps the same")]


def test_the_alias_suggested_writes_the_word_as_its_person_does(tmp_path: Path) -> None:
    """The unlinked Robin, whom an alias by id gives three transcripts' Rob, is named Rob.

    The line suggested holds Robin, its name of the word, as Robin Example's first word:
    "Rob" is a line of the file already, and its key is another.
    """
    rob = [worklog("transcript", f"t-2026102{day}-9", "Chat", "Rob") for day in (2, 3, 4)]
    for front in (*PERSONS, *rob):
        write(tmp_path / "docs", front)
    aliases = {"Rob": ROBIN_ALONE}
    build_index(tmp_path / "docs", tmp_path / "index.sqlite", MOMENT, aliases=aliases)
    library = Library(SqliteIndex(tmp_path / "index.sqlite"), tmp_path / "docs")
    alone = person_of(library.search(filters={"person": ROBIN_ALONE}, sort="updated"))
    assert alone[0].startswith(f"Person: Rob, {ROBIN_ALONE}: ")
    lines = person_of(library.search(filters={"person": ROBIN}, sort="updated"))
    suggested = f'the alias "Robin" = "{ROBIN}" would join them.'
    assert [line for line in lines if line.startswith("Perhaps")] == [
        f"Perhaps the same, not joined: {ROBIN_ALONE}; {suggested}"
    ]


def test_a_one_word_name_alone_is_never_shown_as_perhaps_the_same_as_itself(
    persons: Library,
) -> None:
    """Alex, of the two unlinked transcripts, is the one person of its word by name alone.

    No alias joins a person to itself.
    """
    lines = person_of(persons.search(filters={"person": ALEX}, sort="updated"))
    assert lines[0].startswith(f"Person: Alex, {ALEX}: ")
    assert not [line for line in lines if line.startswith("Perhaps the same")]


def test_no_alias_is_suggested_that_would_join_persons_kept_apart(tmp_path: Path) -> None:
    """Two meetings name Robin (Ops) and Robin (Sales), whom their annotations keep apart.

    An alias of the unlinked transcript's Robin would join both to Robin Example too:
    the answer narrowed to Robin Example suggests none.
    """
    robin = Mention(role="author", name="Robin Example", identity="atlassian:acct-0001")
    library = built(
        tmp_path,
        [
            (page("300001", "Ledger runbook", people=(robin,)), None),
            (worklog("meeting", "m-20261022-ops", "Ops sync", "Robin (Ops)"), None),
            (worklog("meeting", "m-20261022-sales", "Sales sync", "Robin (Sales)"), None),
            (worklog("transcript", "t-20261022-1", "Pairing", "Robin"), None),
        ],
    )
    lines = person_of(library.search(filters={"person": "Robin Example"}, sort="updated"))
    assert lines[0].startswith("Person: Robin Example, ")
    assert not [line for line in lines if line.startswith("Perhaps the same")]


def test_a_person_s_roles_on_a_hit_come_in_the_order_of_the_roles(commented: Library) -> None:
    """A Person wrote PROJ-1, is assigned it and commented three times; created PROJ-4."""
    filters = {"person": "a person", "source": "jira"}
    said = facts(commented.search(filters=filters, sort="created"))
    assert {ref: about.rpartition(" | ")[2] for ref, about in said.items()} == {
        "PROJ-1": "A Person: author, assignee, commenter 3 (last 2026-10-25)",
        "PROJ-2": "A Person: commenter 1 (last 2026-10-18)",
        "PROJ-3": "A Person: author",
        "PROJ-4": "A Person: creator",
    }


def test_a_filter_of_a_role_adds_no_person_to_the_answer(persons: Library) -> None:
    """The person and the roles on hits come with person alone."""
    answer = persons.search(filters={"creator": "Robin Sample"}, sort="updated")
    assert facts(answer) == {
        "PAY-1": "Task | To Do | unassigned | author Sam Sample | creator Robin Sample"
    }
    assert person_of(answer) == []


def test_no_answer_about_persons_holds_an_account_id(persons: Library) -> None:
    """Plan 043, criterion 6: ids of persons are served, never those of accounts."""
    answers = [
        persons.search(filters={"person": "Robin Example"}, sort="updated"),
        persons.search("ledger", filters={"person": SAM_2}),
        persons.ask("ledger", filters={"person": "Robin Sample"}),
        *(persons.read(front.key or front.id) for front in PERSONS),
        persons.status(),
    ]
    for filters in ({"person": "Sam Sample"}, {"author": "Sam Sample"}, {"person": "nobody"}):
        with pytest.raises(UnanswerableError) as refused:
            persons.search(filters=filters, sort="updated")
        answers.append(str(refused.value))
    assert [answer for answer in answers if "acct-" in answer] == []


@pytest.mark.parametrize(
    "ref",
    [
        "196845",
        "https://x.atlassian.net/wiki/spaces/ENG/pages/196845/Kafka+runbook",
        "confluence/ENG/196845-kafka-runbook.md",
    ],
)
def test_read_finds_a_page_by_id_address_and_path(varied: Library, ref: str) -> None:
    """Every form of ref opens the same page."""
    assert "\ntitle: Kafka runbook\n" in f"\n{parts(varied.read(ref))[1]}"


@pytest.mark.parametrize("ref", ["proj-7", "https://x.atlassian.net/browse/PROJ-7?focus=1"])
def test_read_finds_an_issue_by_key_and_address(varied: Library, ref: str) -> None:
    """An issue opens by its key, in any case, or its address."""
    assert parts(varied.read(ref))[1].startswith("title: Kafka upgrade\n")


@pytest.mark.parametrize("ref", ["999999", "NOPE-1", "jira/NOPE/NOPE-1.md", "kafka"])
def test_an_unknown_ref_is_not_mirrored(varied: Library, ref: str) -> None:
    """A ref that the mirror does not hold is answered, not refused."""
    assert varied.read(ref).startswith("Not mirrored:")


def test_a_section_starts_at_its_heading_and_stops_at_the_next(tmp_path: Path) -> None:
    """Reading a section gives it whole, then names the next section's call."""
    body = "# Kafka\n\nLead.\n\n## Retention\n\nSeven days.\n\n## Compaction\n\nLast value.\n"
    library = built(tmp_path, [(page("196845", "Kafka"), body)])
    answer = library.read("196845", section=2)
    assert parts(answer)[1].split("\n\n", 1)[1] == "## Retention\n\nSeven days.\n\n"
    assert answer.endswith('Next section: read(ref="confluence:196845", section=3)')
    assert continuation(library.read("196845", section=3)) is None


def test_offsets_reach_the_last_character_and_stop_there(tmp_path: Path) -> None:
    """The last character of a body or a section is an offset; the end is not."""
    body = "# Kafka\n\nLead.\n\n## Retention\n\nSeven days.\n\n## Compaction\n\nLast value.\n"
    library = built(tmp_path, [(page("196845", "Kafka"), body)])
    last = parts(library.read("196845", offset=len(body) - 1))[1].split("\n\n", 1)[1]
    assert last == "\n"
    with pytest.raises(UnanswerableError, match=f"offset: 0 to {len(body) - 1} here"):
        library.read("196845", offset=len(body))
    end = body.index("## Compaction")
    assert parts(library.read("196845", section=2, offset=end - 1))[1].endswith("\n\n\n")
    with pytest.raises(UnanswerableError, match="offset: "):
        library.read("196845", section=2, offset=end)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"section": 4}, "section: 1 to 3 for this document"),
        ({"section": 0}, "section: 1 to 3 for this document"),
        ({"offset": 10_000}, "offset: 0 to "),
        ({"section": 2, "offset": 0}, "offset: "),
    ],
)
def test_out_of_range_is_refused(tmp_path: Path, arguments: dict[str, int], message: str) -> None:
    """A section or an offset outside the document or its section is refused."""
    body = "# Kafka\n\nLead.\n\n## Retention\n\nSeven days.\n\n## Compaction\n\nLast value.\n"
    library = built(tmp_path, [(page("196845", "Kafka"), body)])
    with pytest.raises(UnanswerableError, match=re.escape(message)):
        library.read("196845", **arguments)


def test_a_later_slice_carries_the_title_and_path(tmp_path: Path) -> None:
    """The first slice has every key; later ones the title and path."""
    library = built(tmp_path, [(page("196845", "Kafka", labels=("ops",)), None)])
    first = library.read("196845", max_chars=20)
    assert "\nlabels: ops\n" in parts(first)[1]
    later = follow(library, first)
    assert later is not None
    frame = parts(later)[1].split("\n\n", 1)[0]
    assert frame.splitlines() == [
        "title: Kafka",
        f"path: {location(page('196845', 'Kafka'))}",
    ]


OTHER = "a line of other matters here\n"  # 29 characters
# One long section whose words lie past its first 2,000 characters, as many after them.
CROSSINGS = "# Rules\n\n## Crossings\n\n" + OTHER * 140 + "zebracrossing quota met\n" + OTHER * 140
# A long section holding the word once, deep in it; then a short one holding it thrice,
# the document's best for it.
SIGHTINGS = (
    "# Notes\n\n## Early\n\n"
    + OTHER * 80
    + "pelican sighted\n"
    + OTHER * 80
    + "## Late\n\npelican pelican pelican\n"
)
PASSAGE_CHARS = 2400  # what ask quotes by words of a long section, about its place
HEADER = re.compile(r"Characters (\d+) to (\d+) of \d+, section (\d+) of (\d+)\.")


def test_read_finds_where_ask_quotes_by_the_words(tmp_path: Path) -> None:
    """Plan 097: find opens where ask quotes the document by those words, then reads on.

    The slice begins with ask's quote, at its first character of the body, in its section,
    and its More: carries that section, as a read by section and offset does; a read of
    the section from its start, as long, misses the words.
    """
    library = built(tmp_path, [(page("196848", "Rules"), CROSSINGS)])
    (quoted, *_) = hits_of(library.ask("zebracrossing quota"))
    answer = library.read("196848", find="zebracrossing quota", max_chars=PASSAGE_CHARS)
    header, content, _ = parts(answer)
    shown = HEADER.search(header)
    assert shown is not None
    begin, stop, section, sections = map(int, shown.groups())
    text = content.split("\n\n", 1)[1]
    assert (quoted.ref, quoted.section, section, sections) == ("confluence:196848", 2, 2, 2)
    assert begin == CROSSINGS.index(quoted.passage)
    assert text == CROSSINGS[begin:stop]
    assert "zebracrossing quota met\n" in text
    assert continuation(answer) == (
        "read",
        {"ref": "confluence:196848", "section": 2, "offset": stop, "max_chars": PASSAGE_CHARS},
    )
    assert "zebracrossing" not in library.read("196848", section=2, max_chars=PASSAGE_CHARS)


def test_find_holds_its_words_in_a_slice_shorter_than_a_quote(tmp_path: Path) -> None:
    """Plan 097: a slice shorter than ask's quote opens about the words, not at its start.

    The words close a long section: ask's quote, 2,400 characters, ends with them; a slice
    of 2,000 from the quote's start would end before them.
    """
    body = "# Rules\n\n## Moraine\n\n" + OTHER * 200 + "glacierword noted last\n"
    library = built(tmp_path, [(page("196849", "Rules"), body)])
    header, content, _ = parts(library.read("196849", find="glacierword", max_chars=2000))
    assert HEADER.search(header).groups()[2:] == ("2", "2")
    assert content.endswith("glacierword noted last\n")


def test_read_finds_within_a_section_given(tmp_path: Path) -> None:
    """Plan 097: with a section, find opens there, about its words; else in the best section.

    The best section, short, is quoted whole: the slice opens at its start. The section
    given, long, opens 1,200 characters before its word, at the next line's start, and
    reads on to its end, then names the next section.
    """
    library = built(tmp_path, [(page("196850", "Notes"), SIGHTINGS)])
    best = parts(library.read("196850", find="pelican"))[0]
    late = SIGHTINGS.index("## Late")
    assert HEADER.search(best).groups()[::2] == (str(late), "3")
    given = library.read("196850", find="pelican", section=2)
    header, content, _ = parts(given)
    begin = SIGHTINGS.index("\n", SIGHTINGS.index("pelican sighted") - PASSAGE_CHARS // 2) + 1
    assert HEADER.search(header).groups() == (str(begin), str(late), "2", "3")
    assert content.split("\n\n", 1)[1] == SIGHTINGS[begin:late]
    assert continuation(given) == ("read", {"ref": "confluence:196850", "section": 3})


def test_find_counts_a_later_heading_that_repeats_the_title(tmp_path: Path) -> None:
    """Plan 097: only the heading that opens the body with the title is none of its text.

    A page that repeats its title as a second heading: the index counts that one, so
    find opens there, in the second section, as search finds the page by it.
    """
    body = "# Pelican notes\n\n# Pelican notes\n\nSome text about birds.\n"
    library = built(tmp_path, [(page("196851", "Pelican notes"), body)])
    header = parts(library.read("196851", find="pelican"))[0]
    assert HEADER.search(header).groups()[2:] == ("2", "2")


def test_find_is_refused_with_offset_and_on_a_container(tmp_path: Path) -> None:
    """Plan 097: find or offset, each saying what to do; a folder, with no body, is browsed."""
    body = "# Kafka\n\nLead.\n\n## Retention\n\nSeven days.\n"
    library = built(
        tmp_path,
        [(page("196845", "Kafka"), body), (page("200", "Plans", type="folder"), "")],
    )
    both = "find or offset, not both: drop offset to open at the words, or find to read from"
    with pytest.raises(UnanswerableError, match=re.escape(f"{both} the offset")):
        library.read("196845", find="retention", offset=10)
    container = (
        r"find: confluence:200 is a container, with no body; "
        r'browse\(scope="space:ENG", parent="confluence:200"[^)]*\) lists what it holds'
    )
    with pytest.raises(UnanswerableError, match=container):
        library.read("confluence:200", find="plans")


def test_find_without_a_word_or_held_nowhere_is_refused_with_what_to_do(
    tmp_path: Path,
) -> None:
    """Plan 097: no word to search, or none in the section's text, is refused, naming them.

    The words of the title, heading the body too, a label and the breadcrumb are none of
    the body's; a word of one section is none of another's given.
    """
    front = page("196845", "Zookeeper quorum", labels=("ensemble",), breadcrumb=("Coordination",))
    # As prepare writes a page: the title heads its body, which the index leaves out.
    body = "# Zookeeper quorum\n\nLead.\n\n## Retention\n\nKafka keeps logs for seven days.\n"
    library = built(tmp_path, [(front, body)])
    nothing = "find: no word to search; give the words to look for, or read(ref) to open it whole"
    with pytest.raises(UnanswerableError, match=re.escape(nothing)):
        library.read("196845", find="?! ...")
    then = "; read(ref) opens it whole, search() finds by words"
    with pytest.raises(UnanswerableError) as refused:
        library.read("196845", find="zookeeper quorum ensemble coordination")
    message = str(refused.value)
    assert message.startswith("find: confluence:196845 holds none of ")
    assert message.endswith(then)
    assert all(word in message for word in ("zookeeper", "quorum", "ensemble", "coordination"))
    with pytest.raises(UnanswerableError) as refused:
        library.read("196845", find="kafka", section=1)
    assert str(refused.value) == f"find: confluence:196845 holds none of kafka in section 1{then}"


def tree_lines(answer: str) -> list[str]:
    """List the lines of a browse answer's block, each ref without its source or dates."""
    return [
        re.sub(r"\([a-z][a-z0-9]*:(\S+), updated .*\)$", r"(\1)", line)
        for line in parts(answer)[1].splitlines()
    ]


def test_a_space_is_browsed_depth_first(tmp_path: Path) -> None:
    """Parents come before children, numbers in order, titles of no document as context lines."""
    library = built(
        tmp_path,
        [
            (page("100", "Home", scope="space:DOC"), None),
            (page("101", "A", scope="space:DOC", breadcrumb=("Home",)), None),
            (page("102", "A B", scope="space:DOC", breadcrumb=("Home",)), None),
            (page("103", "Item 10", scope="space:DOC", breadcrumb=("Home", "Folder")), None),
            (page("104", "Item 2", scope="space:DOC", breadcrumb=("Home", "Folder")), None),
            (page("105", "Child", scope="space:DOC", breadcrumb=("Home", "A")), None),
        ],
    )
    assert tree_lines(library.browse(scope="space:doc")) == [
        "- Home (100)",
        "  - A (101)",
        "    - Child (105)",
        "  - A B (102)",
        "  - [Folder]",
        "    - Item 2 (104)",
        "    - Item 10 (103)",
    ]
    assert tree_lines(library.browse(scope="space:DOC", parent="101")) == ["- Child (105)"]


def test_documents_with_one_place_in_the_tree_come_by_path(tmp_path: Path) -> None:
    """Two pages of one title under one parent keep one order, page after page."""
    library = built(
        tmp_path,
        [
            (page("102", "Same", scope="space:DOC"), f"# Same\n\n{LOREM}\n"),
            (page("101", "Same", scope="space:DOC"), f"# Same\n\n{LOREM}\n"),
        ],
    )
    first = library.browse(scope="space:DOC", limit=1)
    second = follow(library, first)
    assert second is not None
    assert [tree_lines(first), tree_lines(second)] == [["- Same (101)"], ["- Same (102)"]]


def test_a_page_of_results_names_the_ancestors_of_its_first_line(tmp_path: Path) -> None:
    """A page that starts inside a subtree begins with one context line."""
    library = built(
        tmp_path,
        [
            (page("100", "Home", scope="space:DOC"), None),
            (page("101", "A", scope="space:DOC", breadcrumb=("Home",)), None),
            (page("105", "Child", scope="space:DOC", breadcrumb=("Home", "A")), None),
        ],
    )
    second = follow(library, library.browse(scope="space:DOC", limit=2))
    assert second is not None
    assert tree_lines(second)[0] == "- [Home / A]"
    assert tree_lines(second)[1] == "    - Child (105)"


def test_a_project_is_browsed_by_the_titles_along_parents(tmp_path: Path) -> None:
    """An epic, its story and the story's sub-task nest; a parent not mirrored is context."""
    library = built(
        tmp_path,
        [
            (issue("PROJ-10", "Epic"), None),
            (issue("PROJ-2", "Story", breadcrumb=("Epic",)), None),
            (issue("PROJ-1", "Sub-task", breadcrumb=("Epic", "Story")), None),
            (issue("PROJ-3", "Orphan", breadcrumb=("Other epic",)), None),
            (issue("PROJ-20", "Late"), None),
            (issue("PROJ-9", "Early"), None),
        ],
    )
    assert tree_lines(library.browse(scope="project:PROJ")) == [
        "- Early (PROJ-9)",
        "- Epic (PROJ-10)",
        "  - Story (PROJ-2)",
        "    - Sub-task (PROJ-1)",
        "- Late (PROJ-20)",
        "- [Other epic]",
        "  - Orphan (PROJ-3)",
    ]
    assert tree_lines(library.browse(scope="PROJ", parent="PROJ-2")) == ["- Sub-task (PROJ-1)"]


def test_two_parents_of_one_title_keep_their_own_children(tmp_path: Path) -> None:
    """A scope's documents form a tree by their parents: an issue's title names no place.

    Jira's summaries are not unique: each child sits under the parent that it names.
    """
    library = built(
        tmp_path,
        [
            (issue("PRB-1", "Payments"), None),
            (issue("PRB-7", "Payments"), None),
            (issue("PRB-2", "Child of one", parent="jira:10001", breadcrumb=("Payments",)), None),
            (issue("PRB-8", "Child of seven", parent="jira:10007", breadcrumb=("Payments",)), None),
        ],
    )
    assert tree_lines(library.browse(scope="project:PRB")) == [
        "- Payments (PRB-1)",
        "  - Child of one (PRB-2)",
        "- Payments (PRB-7)",
        "  - Child of seven (PRB-8)",
    ]
    assert tree_lines(library.browse(scope="PRB", parent="PRB-1")) == ["- Child of one (PRB-2)"]
    assert tree_lines(library.browse(scope="PRB", parent="PRB-7")) == ["- Child of seven (PRB-8)"]


def test_a_parent_of_another_scope_is_placed_by_no_title(tmp_path: Path) -> None:
    """An issue whose parent is another project's sits at the top, its ancestors bracketed.

    PRB-2's parent, PORT-5, is under PORT-1, of PRB-1's title: PRB-2 is no descendant
    of PRB-1, whatever its breadcrumb's titles.
    """
    library = built(
        tmp_path,
        [
            (issue("PORT-1", "Grow revenue", id="20001"), None),
            (
                issue(
                    "PORT-5",
                    "Payments v2",
                    id="20005",
                    parent="jira:20001",
                    breadcrumb=("Grow revenue",),
                ),
                None,
            ),
            (issue("PRB-1", "Grow revenue"), None),
            (issue("PRB-9", "Child", parent="jira:10001", breadcrumb=("Grow revenue",)), None),
            (
                issue(
                    "PRB-2",
                    "Epic in PRB",
                    parent="jira:20005",
                    breadcrumb=("Grow revenue", "Payments v2"),
                ),
                None,
            ),
        ],
    )
    assert tree_lines(library.browse(scope="project:PRB")) == [
        "- [Grow revenue / Payments v2]",
        "    - Epic in PRB (PRB-2)",
        "- Grow revenue (PRB-1)",
        "  - Child (PRB-9)",
    ]
    assert tree_lines(library.browse(scope="PRB", parent="PRB-1")) == ["- Child (PRB-9)"]


def test_a_parent_of_another_scope_under_a_listed_one_places_it_there(tmp_path: Path) -> None:
    """Review round 3: PRB-2's parent PORT-5 is under PORT-1, itself under PRB-1, listed.

    PRB-2 is a descendant of PRB-1: under it, the parents of another scope bracketed.
    """
    library = built(
        tmp_path,
        [
            (issue("PRB-1", "Grow revenue"), None),
            (
                issue(
                    "PORT-1",
                    "Ports",
                    id="20001",
                    parent="jira:10001",
                    breadcrumb=("Grow revenue",),
                ),
                None,
            ),
            (
                issue(
                    "PORT-5",
                    "Payments v2",
                    id="20005",
                    parent="jira:20001",
                    breadcrumb=("Grow revenue", "Ports"),
                ),
                None,
            ),
            (
                issue(
                    "PRB-2",
                    "Epic in PRB",
                    parent="jira:20005",
                    breadcrumb=("Grow revenue", "Ports", "Payments v2"),
                ),
                None,
            ),
        ],
    )
    assert tree_lines(library.browse(scope="project:PRB")) == [
        "- Grow revenue (PRB-1)",
        "  - [Ports / Payments v2]",
        "      - Epic in PRB (PRB-2)",
    ]
    assert tree_lines(library.browse(scope="PRB", parent="PRB-1")) == [
        "- [Ports / Payments v2]",
        "    - Epic in PRB (PRB-2)",
    ]


def test_a_page_under_a_page_not_mirrored_sits_under_the_titles_above_it(
    tmp_path: Path,
) -> None:
    """A parent that the space lists, never fetched, is no document: a bracketed line.

    The page above it is placed by the titles above that parent, its own and its
    breadcrumb's, which are unique within a space. A folder was such a parent until plan
    061 made it a document.
    """
    library = built(
        tmp_path,
        [
            (page("100", "Home", scope="space:DOC"), None),
            (
                page(
                    "101",
                    "Design",
                    scope="space:DOC",
                    parent="confluence:100",
                    breadcrumb=("Home",),
                ),
                None,
            ),
            (
                page(
                    "102",
                    "API",
                    scope="space:DOC",
                    parent="confluence:500",
                    breadcrumb=("Home", "Design", "Specs"),
                ),
                None,
            ),
        ],
    )
    assert tree_lines(library.browse(scope="space:DOC")) == [
        "- Home (100)",
        "  - Design (101)",
        "    - [Specs]",
        "      - API (102)",
    ]
    assert tree_lines(library.browse(scope="DOC", parent="101")) == ["- [Specs]", "  - API (102)"]


def test_a_folder_is_browsed_with_its_children_and_its_read_lists_them(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Criterion 5: a folder is a listed document: its pages sit under it, by its id.

    Its read gives its front matter, then its children by title, as browse names them,
    as many as a read lists, then the call that browses them all; it has no section.
    """
    under = {"scope": "space:DOC", "parent": "confluence:200", "breadcrumb": ("Home", "Specs")}
    library = built(
        tmp_path,
        [
            (page("100", "Home", scope="space:DOC"), None),
            (
                page(
                    "200",
                    "Specs",
                    type="folder",
                    scope="space:DOC",
                    parent="confluence:100",
                    breadcrumb=("Home",),
                ),
                "",
            ),
            (page("202", "Errors", **under), None),
            (page("201", "API", **under), None),
        ],
    )
    assert tree_lines(library.browse(scope="space:DOC")) == [
        "- Home (100)",
        "  - Specs (200)",
        "    - API (201)",
        "    - Errors (202)",
    ]
    assert tree_lines(library.browse(scope="DOC", parent="200")) == [
        "- API (201)",
        "- Errors (202)",
    ]
    read = parts(library.read("confluence:200"))[1]
    assert "type: folder" in read
    listed = read.strip().split("\n\n")[-1].splitlines()
    assert [line.split(", updated ")[0] for line in listed] == [
        "Children: 2",
        "- API (confluence:201",
        "- Errors (confluence:202",
    ]
    monkeypatch.setattr(responses, "CHILDREN", 1)
    listed = parts(library.read("confluence:200"))[1].strip().split("\n\n")[-1].splitlines()
    assert (listed[0], len(listed)) == ("Children: 2", 3)
    assert listed[-1] == (
        'More: browse(scope="space:DOC", parent="confluence:200", source="confluence")'
    )
    with pytest.raises(
        UnanswerableError, match=r"^section: none, for a container, which has no body$"
    ):
        library.read("confluence:200", section=1)


def test_a_key_of_two_scopes_is_refused_unless_narrowed(tmp_path: Path) -> None:
    """The space PAY and the project PAY: the key alone names both, as the filter does."""
    library = built(
        tmp_path,
        [
            (page("100", "Payments home", scope="space:PAY"), None),
            (issue("PAY-1", "Payments epic"), None),
        ],
    )
    with pytest.raises(UnanswerableError) as refused:
        library.browse(scope="pay")
    assert parts(str(refused.value))[1] == "project:PAY (jira), space:PAY (confluence)"
    assert tree_lines(library.browse(scope="space:pay")) == ["- Payments home (100)"]
    assert tree_lines(library.browse(scope="PAY", source="jira")) == ["- Payments epic (PAY-1)"]
    assert sorted(refs(library.search("payments", filters={"scope": "pay"}))) == ["100", "PAY-1"]


def test_a_scope_that_two_sources_hold_is_browsed_by_its_source(tmp_path: Path) -> None:
    """Plan 059 lets two sources of one connector both hold project PAY: browse asks which.

    The filter takes the scope in both, as it takes a key alone in every source.
    """
    library = built(
        tmp_path,
        [
            (issue("PAY-1", "Payments epic"), None),
            (replace(issue("PAY-2", "Payments rollout"), source="tracker"), None),
        ],
    )
    with pytest.raises(UnanswerableError) as refused:
        library.browse(scope="project:PAY")
    assert parts(str(refused.value))[1] == "project:PAY (jira), project:PAY (tracker)"
    rollout = library.browse(scope="project:PAY", source="tracker")
    assert tree_lines(rollout) == ["- Payments rollout (PAY-2)"]
    found = refs(library.search("payments", filters={"scope": "project:PAY"}))
    assert sorted(found) == ["PAY-1", "PAY-2"]


def test_a_deep_chain_still_moves_on(tmp_path: Path) -> None:
    """Sixty levels of long folder titles leave room for one document per page."""
    folders = tuple(f"Folder {level} " + "x" * 190 for level in range(60))
    documents = [
        page(str(200 + n), f"Deep {n}", scope="space:DOC", breadcrumb=folders) for n in range(3)
    ]
    library = built(tmp_path, [(front, None) for front in documents])
    answer: str | None = library.browse(scope="space:DOC", limit=1)
    seen = []
    while answer is not None:
        seen += re.findall(r"\(confluence:(\d+), updated", answer)
        answer = follow(library, answer)
    assert seen == ["200", "201", "202"]


def test_browse_needs_a_scope(varied: Library) -> None:
    """None is refused, listing the scopes, the most documents first."""
    with pytest.raises(UnanswerableError) as refused:
        varied.browse()
    assert parts(str(refused.value))[1] == "space:ENG, project:PROJ, space:OPS"


def test_each_document_is_served_as_of_its_scope_s_time_else_unknown(varied: Library) -> None:
    """Plan 057, criterion 3: an answer's as-of line and a tree give its day, read its time.

    Else unknown. The test mirror's source file says space:ENG's as-of time alone,
    MOMENT's; each search keeps to one source, so that no day holds two scopes.
    """
    pages = parts(varied.search("kafka", filters={"source": "confluence"}))[1]
    assert pages.startswith("As of: 2026-10-20 for space:ENG; unknown for space:OPS.\n\n")
    issues = parts(varied.search("kafka", filters={"source": "jira"}))[1]
    assert issues.startswith("As of: unknown for project:PROJ.\n\n")
    assert "\nas of: 2026-10-20 21:52 UTC\n" in parts(varied.read("196845"))[1]
    assert "\nas of: unknown\n" in parts(varied.read("PROJ-7"))[1]
    assert ", as of 2026-10-20)" in varied.browse(scope="space:ENG")
    assert ", as of: unknown)" in varied.browse(scope="project:PROJ")


def test_the_block_opens_with_each_scope_s_as_of_day(tmp_path: Path) -> None:
    """One line, then a blank one: the oldest day first, unknown last, each scope by name.

    The scopes of the hits shown alone. The test mirror's source files say space:ENG's
    as-of time, MOMENT's; project:PROJ's is two days older here; space:OPS's is unknown.
    """
    docs = tmp_path / "docs"
    fillers(docs)
    for front in (
        page("196845", "Kafka runbook"),
        page("196846", "Kafka design", scope="space:OPS"),
        issue("PROJ-7", "Kafka upgrade"),
    ):
        write(docs, front)
    older = replace(DECLARED["jira"], as_of={"project:PROJ": MOMENT - timedelta(days=2)})
    (docs / "jira" / SOURCE_FILE).write_bytes(dumped(older))
    build_index(docs, tmp_path / "index.sqlite", MOMENT)
    library = Library(SqliteIndex(tmp_path / "index.sqlite"), docs)
    opening = "As of: 2026-10-18 for project:PROJ; 2026-10-20 for space:ENG; unknown for space:OPS."
    assert parts(library.search("kafka"))[1].startswith(f"{opening}\n\n1. ")
    assert parts(library.search("kafka", filters={"scope": "space:ENG"}))[1].startswith(
        "As of: 2026-10-20 for space:ENG.\n\n1. "
    )


def test_the_as_of_line_names_the_scopes_of_the_hits_shown_alone(tmp_path: Path) -> None:
    """A page that its budget cuts: the scope of a hit left out goes unnamed.

    Pages of both words in space:ENG, then one in space:OPS, older, so last. Above the
    defaults, the budget is the ceiling, which the pages of ENG fill before OPS's: their
    titles, headings, authors and breadcrumbs of accented letters, one estimated token
    each, and long sections.
    """
    title, heading, long = "Gamma notes " + "é" * 200, "Notes " + "é" * 200, "é" * 60
    text = f"# {title}\n\n## {heading}\n\n" + "gamma notes " * 150 + "\n"
    said = {"author": long, "breadcrumb": (long,)}
    # Each text its own, so that none is another's twin.
    documents = [
        (page(str(196900 + number), title, **said), f"{text}{unique(str(number))}\n")
        for number in range(18)
    ]
    older = MOMENT - timedelta(days=1)
    ops = page("196999", title, scope="space:OPS", updated=older, **said)
    library = built(tmp_path, [*documents, (ops, f"{text}{unique('ops')}\n")])
    for answer in (
        library.ask("gamma notes", max_passages=20),
        library.search("gamma notes", limit=50),
    ):
        assert header_of(answer)[0] == "Found: 19 by words (2 searched)"
        assert continuation(answer) is not None
        assert "confluence:196999" not in [hit.ref for hit in hits_of(answer)]
        assert parts(answer)[1].startswith("As of: 2026-10-20 for space:ENG.\n\n1. ")


def test_status_says_what_the_index_holds(varied: Library) -> None:
    """Counts by type and by scope, each scope's as-of time where known, and the build time.

    Plan 057, criterion 3: the test mirror's source file says space:ENG's alone.
    """
    content = parts(varied.status())[1]
    assert "documents: page 32, issue 2; sections: " in content
    assert (
        "scopes: space:ENG 31 (as of 2026-10-20 21:52 UTC), project:PROJ 2 (as of: unknown),"
        " space:OPS 1 (as of: unknown)\n"
    ) in content
    assert content.startswith("built: 2026-10-20 21:52 UTC\n")


@pytest.mark.parametrize(
    ("aliases", "line"),
    [
        (
            {},
            (
                "persons: 8, 1 in more than one source, 5 by name alone;"
                ' names of several identities: "Sam Sample" (3)'
            ),
        ),
        (
            {"Sam Sample": SAM_3},
            (
                "persons: 7, 2 in more than one source, 4 by name alone;"
                ' names of several identities: "Sam Sample" (2)'
            ),
        ),
    ],
)
def test_status_counts_the_persons_and_names_those_of_several_identities(
    tmp_path: Path, aliases: dict[str, str], line: str
) -> None:
    """Plan 043, criterion 7, over the mirror of PERSONS alone.

    Robin's identity alone is in three sources; five persons are names alone. Sam Sample
    is two identities and, without aliases, the stand-up's name alone; the alias to the
    identity of PAY-2 gives it the stand-up and its Sam too, in two sources. Robin and
    Sam, a name of no identity, are never listed.
    """
    for front in PERSONS:
        write(tmp_path / "docs", front)
    build_index(tmp_path / "docs", tmp_path / "index.sqlite", MOMENT, aliases=aliases)
    content = parts(Library(SqliteIndex(tmp_path / "index.sqlite"), tmp_path / "docs").status())[1]
    assert f"\n{line}\nfiles skipped at build: 0\n" in content


def test_status_names_five_names_of_several_identities_then_how_many_more(
    tmp_path: Path,
) -> None:
    """Six names of two identities each, the most held first, ties by name; one of one identity.

    Beside the fillers' A Person, a name alone.
    """
    fronts = [
        issue(
            f"PROJ-{number}",
            "Broker",
            people=(
                Mention(
                    role="author", name=f"Person {number // 2}", identity=f"atlassian:a-{number}"
                ),
            ),
        )
        for number in range(2, 15)
    ]
    library = built(tmp_path, [(front, None) for front in fronts])
    shown = ", ".join(f'"Person {number}" (2)' for number in range(1, 6))
    assert (
        f"\npersons: 14, 0 in more than one source, 1 by name alone; names of several identities:"
        f" {shown}, and 1 more\n"
    ) in parts(library.status())[1]


def test_no_index_is_refused_with_the_command_that_builds_it(tmp_path: Path) -> None:
    """Every tool says how to build a missing index."""
    library = built(tmp_path, [])
    (tmp_path / "index.sqlite").unlink()
    with pytest.raises(UnanswerableError, match="kb-mcp index"):
        library.status()


def test_what_changed_pages_through_every_document_once(varied: Library) -> None:
    """Following the cursor of a listing by update gives each document once, in order."""
    answer: str | None = varied.search(sort="updated")
    headers, found = [], []
    while answer is not None:
        headers.append(header_of(answer))
        found += refs(answer)
        answer = follow(varied, answer)
    every = FILLERS + 4  # the fillers, and the four documents of the fixture
    assert len(found) == len(set(found)) == every
    assert headers[:2] == [
        (f"Listed: {every}", "1 to 8 below. Index built 2026-10-20 21:52 UTC."),
        (f"Listed: {every}", "9 to 16 below. Index built 2026-10-20 21:52 UTC."),
    ]


def test_the_header_counts_the_documents_each_way_found(tmp_path: Path) -> None:
    """By words, with the words searched; named first; a listing, the documents it lists.

    Then the span shown and when the index was built. The issue named holds no word of
    the query, and the fillers none: they are titled Lorem 0 to Lorem 29, so 77 is no word
    of theirs.
    """
    documents = [
        (page("196845", "Kafka"), "# Kafka\n\n## Retention\n\nSeven days of retention.\n"),
        (page("196846", "Kafka design"), None),
        (issue("PROJ-77", "Unrelated"), None),
    ]
    library = built(tmp_path, documents)
    assert header_of(library.search("kafka retention")) == (
        "Found: 2 by words (2 searched)",
        "1 to 2 below. Index built 2026-10-20 21:52 UTC.",
    )
    assert header_of(library.search("PROJ-77 kafka"))[0].startswith("Found: 1 named, 2 by words (")
    # By a date, the issue named is counted once, among those named.
    dated = library.search("PROJ-77 kafka", sort="updated")
    assert header_of(dated)[0].startswith("Found: 1 named, 2 by words (")
    listed = library.search(filters={"source": "jira"}, sort="updated")
    assert header_of(listed) == ("Listed: 1", "1 to 1 below. Index built 2026-10-20 21:52 UTC.")


@pytest.mark.parametrize("parent", ["999999", "PROJ-7", "196846"])
def test_a_parent_outside_the_space_is_not_mirrored(varied: Library, parent: str) -> None:
    """A parent that the space does not hold lists nothing."""
    assert varied.browse(scope="space:ENG", parent=parent).startswith("Not mirrored:")


def test_only_a_query_of_more_than_ten_words_is_said_cut(tmp_path: Path) -> None:
    """Ten words are all searched; the eleventh is not, and the answer says so."""
    library = built(tmp_path, [])
    note = "Only the first 10 words of the query were searched."
    ten = " ".join(f"word{number}" for number in range(10))
    assert note not in library.search(ten)
    assert note in library.search(f"{ten} word10")


def test_hits_show_a_status_other_than_current(varied: Library) -> None:
    """A page's usual status goes unsaid; an issue's is shown."""
    answer = varied.search("kafka")
    assert "| current" not in answer
    assert "| Task | Done |" in answer


def test_a_hit_opens_with_its_ref_and_section_then_its_heading_and_title(tmp_path: Path) -> None:
    """Its place, ref, section and heading, then its title; a blank line before the next hit.

    The page's third section holds the word that its title lacks; the issue's first, its
    title's section, has no heading of its own. A snippet is one line, after the second.
    """
    body = f"# Rollback plan\n\n## Overview\n\n{LOREM}\n\n## Steps\n\nRoll the release back.\n"
    documents = [(page("196845", "Rollback plan"), body), (issue("PROJ-7", "Release notes"), None)]
    answer = built(tmp_path, documents).search("release rollback")
    shown = [(hit.place, hit.ref, hit.section, hit.heading, hit.title) for hit in hits_of(answer)]
    assert shown == [
        (1, "confluence:196845", 3, "Steps", "Rollback plan"),
        (2, "jira:PROJ-7", 1, None, "Release notes"),
    ]
    block = parts(answer)[1]
    assert "\n\n1. confluence:196845 | section 3: Steps | Rollback plan\n" in block
    assert "\nRoll the release back.\n\n2. jira:PROJ-7 | section 1 | Release notes\n" in block


def test_a_hit_without_a_passage_ends_at_its_second_line(tmp_path: Path) -> None:
    """A page of its title alone has no snippet: one blank line, then the next hit."""
    documents = [
        (page("196845", "Falcon"), "# Falcon\n"),
        (page("196846", "Falcon notes"), "# Falcon notes\n\nfalcon here\n"),
    ]
    answer = built(tmp_path, documents).search("falcon")
    block = parts(answer)[1]
    assert [(hit.ref, hit.passage) for hit in hits_of(answer)][:1] == [("confluence:196845", "")]
    assert "\n\n\n" not in block
    assert "author A Person\n\n2. confluence:196846 | section " in block


def test_a_hit_carries_no_path_call_created_day_nor_as_of_day(tmp_path: Path) -> None:
    """D2, in search's hits and in ask's: of its times, the day of its update alone.

    Read's front matter gives the path, the address, the time of day and the created day;
    the block's as-of line, which opens it, the scope's day.
    """
    url = "https://example.atlassian.net/wiki/x/1"
    fronts = [
        page("196845", "Kafka runbook", url=url, created=MOMENT - timedelta(days=3)),
        issue("PROJ-7", "Kafka upgrade"),
    ]
    library = built(tmp_path, [(front, None) for front in fronts])
    left_out = [*map(location, fronts), url, "read(", "created", "2026-10-17", "as of", "UTC"]
    for answer in (library.search("kafka"), library.ask("kafka")):
        assert sorted((hit.ref, hit.updated) for hit in hits_of(answer)) == [
            ("confluence:196845", "2026-10-20"),
            ("jira:PROJ-7", "2026-10-20"),
        ]
        shown = parts(answer)[1].partition("\n\n")[2]
        assert [each for each in left_out if each in shown] == []


def test_a_hit_by_words_gives_its_place_and_the_words_that_found_it(tmp_path: Path) -> None:
    """Its place from 1 by words, and how many searched words found it, in search and ask.

    The page holds both words of the query, the other its title's one. A ranking by a
    date judges none: its hits say nothing of how they were found, not even of the issue
    that the query names.
    """
    documents = [
        (page("196845", "Kafka"), "# Kafka\n\n## Retention\n\nSeven days of retention.\n"),
        (page("196846", "Kafka design"), None),
        (issue("PROJ-77", "Unrelated"), None),
    ]
    library = built(tmp_path, documents)
    expected = [("confluence:196845", "words #1 (2)"), ("confluence:196846", "words #2 (1)")]
    for answer in (library.search("kafka retention"), library.ask("kafka retention")):
        assert [(hit.ref, hit.found) for hit in hits_of(answer)] == expected
    dated = hits_of(library.search("kafka retention", sort="updated"))
    assert [hit.found for hit in dated] == [None, None]
    named = hits_of(library.search("PROJ-77 kafka", sort="updated"))
    assert [(hit.ref, hit.found) for hit in named[:1]] == [("jira:PROJ-77", None)]
    assert {hit.found for hit in named} == {None}


def test_a_document_the_query_names_is_found_named(tmp_path: Path) -> None:
    """Named, though words find it too; the places by words leave it out, from 1.

    The page holds one searched word, kafka; the fillers, Lorem 0 to Lorem 29, none.
    """
    documents = [(page("196845", "Kafka"), None), (issue("PROJ-77", "Kafka upgrade"), None)]
    library = built(tmp_path, documents)
    for answer in (library.search("PROJ-77 kafka"), library.ask("PROJ-77 kafka")):
        assert [(hit.ref, hit.found) for hit in hits_of(answer)] == [
            ("jira:PROJ-77", "named"),
            ("confluence:196845", "words #1 (1)"),
        ]


@pytest.mark.parametrize("mode", ["lexical", "semantic"])
def test_every_document_the_query_names_is_found_named(tmp_path: Path, mode: SearchMode) -> None:
    """Two issues named: both say so, first, and the header counts both, in each mode.

    By words, the page holding kafka comes next, first of the rest.
    """
    documents = [
        (page("196845", "Kafka"), None),
        (issue("PROJ-77", "Kafka upgrade"), None),
        (issue("PROJ-78", "Zoo"), None),
    ]
    library = built(tmp_path, documents, model="tiny", mode=mode)
    for answer in (library.search("PROJ-77 PROJ-78 kafka"), library.ask("PROJ-77 PROJ-78 kafka")):
        found = [hit.found for hit in hits_of(answer)]
        assert found[:2] == ["named", "named"]
        assert found[2] == ("words #1 (1)" if mode == "lexical" else "meaning #1")
        assert header_of(answer)[0].startswith("Found: 2 named, ")


def test_a_document_the_query_names_is_a_strong_match(tmp_path: Path) -> None:
    """Named, though no other word of the query finds it: no line, in search and ask.

    The issue holds none of the query's words; the fillers, Lorem 0 to Lorem 29, none.
    """
    documents = [(page("196845", "Kafka"), None), (issue("PROJ-77", "Unrelated"), None)]
    library = built(tmp_path, documents)
    for answer in (library.search("PROJ-77 kafka"), library.ask("PROJ-77 kafka")):
        assert [hit.found for hit in hits_of(answer)][:1] == ["named"]
        assert NO_STRONG not in answer


def test_no_strong_match_ends_the_first_page_s_header_when_the_first_document_is_weak(
    tmp_path: Path,
) -> None:
    """By words, in search and ask: no document holds both words, so the first is weak.

    Every searched word finds the first of a one-word query, a strong match: no line. A
    page that a cursor continues says nothing. The fillers hold neither word.
    """
    documents = [
        (page("196845", "Kafka"), None),
        (page("196846", "Kafka design"), None),
        (page("196847", "Retention"), None),
    ]
    library = built(tmp_path, documents)
    for weak in (library.search("kafka retention"), library.ask("kafka retention")):
        assert header_of(weak)[0] == "Found: 3 by words (2 searched)"
        assert parts(weak)[0].endswith(f"\n{NO_STRONG}\n")
        assert weak.count(NO_STRONG) == 1
    for strong in (library.search("kafka"), library.ask("kafka")):
        assert NO_STRONG not in strong
    first = library.search("kafka retention", limit=1)
    assert parts(first)[0].endswith(f"\n{NO_STRONG}\n")
    assert NO_STRONG not in (follow(library, first) or "")


def test_a_judged_ranking_with_no_document_says_no_strong_match(tmp_path: Path) -> None:
    """No document holds the word: search's and ask's header, then the line, after the notes."""
    library = built(tmp_path, [])
    built_at = "Index built 2026-10-20 21:52 UTC."
    for answer in (library.search("zebra"), library.ask("zebra")):
        assert answer.splitlines() == [
            f"Found: 0 by words (1 searched); none from 1. {built_at}",
            NO_STRONG,
        ]
    eleven = " ".join(f"word{number}" for number in range(11))
    cut = "Only the first 10 words of the query were searched."
    for answer in (library.search(eleven), library.ask(eleven)):
        assert answer.splitlines() == [
            f"Found: 0 by words (10 searched); none from 1. {built_at} {cut}",
            NO_STRONG,
        ]


def test_each_hit_ends_its_second_line_with_who(people: Library) -> None:
    """An issue's type, status, assignee and author; a page's author; no created day."""
    assert facts(people.search("broker")) == {
        "PROJ-1": "Bug | Done | assignee Ada Example | author Bo Sample",
        "PROJ-2": "Task | To Do | assignee Hélène Example | author Ada Example",
        "PROJ-3": "Story | To Do | assignee Ada Example | author A Person",
        "196845": "author Bo Sample",
    }


def test_a_hit_cuts_each_name_type_and_status_at_60_characters(tmp_path: Path) -> None:
    """As labels are: 59 characters and an ellipsis."""
    long = "Long name " * 10
    front = issue("PROJ-1", "Broker", subtype=long, status=long, assignee=long, author=long)
    library = built(tmp_path, [(front, None)])
    cut = f"{long[:59]}…"
    assert facts(library.search("broker")) == {
        "PROJ-1": f"{cut} | {cut} | assignee {cut} | author {cut}"
    }


def test_a_hit_cuts_its_breadcrumb_at_60_characters(tmp_path: Path) -> None:
    """The ancestors' titles joined by " / ", cut as labels are, in search's hit and ask's."""
    crumbs = ("Engineering handbook", "Platform teams and their services", "Streams")
    library = built(tmp_path, [(page("196845", "Kafka", breadcrumb=crumbs), None)])
    cut = f"{' / '.join(crumbs)[:59]}…"
    for answer in (library.search("kafka"), library.ask("kafka")):
        assert facts(answer) == {"196845": f"author A Person | in {cut}"}


def test_an_issue_without_assignee_says_so_and_a_work_log_entry_its_status(
    tmp_path: Path,
) -> None:
    """An issue says unassigned, so that none reads it as unknown; an entry has no author."""
    entry = replace(
        page("e-0123456789abcdef-2", "Broker notes", status="WAITING"),
        source="worklog",
        type="entry",
        scope="folder:worklog",
        people=(),
        version=None,
        revision="0123456789abcdef",
        created=MOMENT - timedelta(days=2),
    )
    library = built(tmp_path, [(issue("PROJ-8", "Broker rollback"), None), (entry, None)])
    assert facts(library.search("broker")) == {
        "PROJ-8": "Task | To Do | unassigned | author A Person",
        "e-0123456789abcdef-2": "WAITING",
    }


def test_a_document_shows_ten_labels_at_most(tmp_path: Path) -> None:
    """Labels beyond the tenth are left out of the metadata."""
    labels = tuple(f"label{number}" for number in range(12))
    library = built(tmp_path, [(page("196845", "Kafka", labels=labels), None)])
    shown = parts(library.read("196845"))[1]
    assert f"\nlabels: {', '.join(labels[:10])}\n" in shown


def test_the_search_filters_offer_the_sources_given_and_each_role_as_the_mirror_does() -> None:
    """Plan 056: ``source`` takes the sources that the server is given, in their order.

    Contract E keeps the server from importing the registry, so the server gives the
    sources that its settings name. Each person filter, each role of ``ROLES`` among them,
    is a filter of the schema, and the other filters are ``SearchFilters``' own.
    """
    offered = typing.get_type_hints(search_filters(["wiki", "tracker"]))
    hints = typing.get_type_hints(SearchFilters)
    assert typing.get_args(offered["source"]) == ("wiki", "tracker")
    assert {**offered, "source": str} == hints
    assert [name for name in [*ROLES, *PERSON_FILTERS] if name not in hints] == []


# A text of 200 characters and more past its title's heading, which twins share (plan 091).
TWIN_TEXT = "\n" + "Rotate the brokers' credentials every quarter. " * 5


def twins(count: int) -> list[tuple[FrontMatter, str]]:
    """Give a runbook and its copies, each a page of its own title over one text, by no one."""
    titles = ["Kafka runbook", *(f"Copy {n} of Kafka runbook" for n in range(1, count))]
    return [
        (page(str(500 + n), title, author=None), f"# {title}{TWIN_TEXT}")
        for n, title in enumerate(titles)
    ]


def test_a_search_shows_twins_once_and_names_them(tmp_path: Path) -> None:
    """One hit for one text; its second line names the others: three, then how many more.

    As the reference lays it out: ``same text: <ref>, <ref>, <ref> and <n> more``, after
    the breadcrumb, before a person's roles.
    """
    library = built(tmp_path, [*twins(5), (page("600", "Kafka brokers"), None)])
    answer = library.search("kafka")
    found = hits_of(answer)
    texts = {f"confluence:{500 + n}" for n in range(5)}
    (hit,) = [each for each in found if each.ref in texts]
    named = re.fullmatch(r"same text: (\S+), (\S+), (\S+) and 1 more", hit.about)
    assert named is not None
    assert len({hit.ref, *named.groups()}) == len(named.groups()) + 1
    assert set(named.groups()) < texts
    assert len(found) == len({hit.ref, "confluence:600"})
    # The counts are taken before the folding: the twins that the hit names count.
    assert header_of(answer) == (
        "Found: 6 by words (1 searched)",
        f"1 to 2 below. Index built {MOMENT:%Y-%m-%d %H:%M} UTC.",
    )


def test_a_hit_names_its_twins_in_rank_order_three_at_most(tmp_path: Path) -> None:
    """Twins of one score rank by their update, newest first, and are named in that order.

    Four documents of one text name three twins and no more; six, three, then "and 2 more".
    The one shown is its own best twin, so its hit gives its own place (mcp-tools.md).
    """
    for count, more in ((4, ""), (6, " and 2 more")):
        pages = [
            (
                page(str(500 + n), "Kafka runbook", author=None, updated=MOMENT - timedelta(n)),
                f"# Kafka runbook{TWIN_TEXT}",
            )
            for n in range(count)
        ]
        (hit,) = hits_of(built(tmp_path / str(count), pages).search("kafka"))
        assert (hit.ref, hit.found) == ("confluence:500", "words #1 (1)")
        assert hit.about == f"same text: confluence:501, confluence:502, confluence:503{more}"


@pytest.mark.parametrize(
    ("mode", "query"),
    [
        ("lexical", "zookeeper brokers"),
        ("hybrid", "zookeeper brokers"),
        ("semantic", "zookeeper brokers"),
        ("hybrid", "zookeeper"),
        ("semantic", "zookeeper"),
    ],
)
def test_a_folded_text_keeps_its_best_twin_s_places(
    tmp_path: Path, mode: SearchMode, query: str
) -> None:
    """A current twin shows its text at its archived twin's place, found as that one was.

    The archived page, the newer, holds zookeeper in its title, and ranks first; its
    current twin does not: by words, it holds brokers alone, and by zookeeper alone only
    meaning finds it. Beside a mirror where the current page's text differs by one
    character, so that nothing folds, the hit shows the archived page's places in each
    search, and none other, at its place in ``Library.ranked``; the header's counts are
    those of that mirror, since they are taken before the folding.
    """
    model = None if mode == "lexical" else "tiny"
    current = page("501", "Copy of the runbook", author=None)
    built_as = {}
    for status, tail in (("current", "."), ("archived", "")):
        newer = page("500", "Zookeeper", author=None, status=status, updated=NEWER)
        documents = [
            (newer, f"# Zookeeper{TWIN_TEXT}"),
            (current, f"# Copy of the runbook{TWIN_TEXT}{tail}"),
        ]
        built_as[status] = built(tmp_path / status, documents, model=model, mode=mode)
    apart, library = built_as["current"], built_as["archived"]
    unfolded = apart.search(query, limit=20)
    assert refs(unfolded).index("500") < refs(unfolded).index("501")
    places = {hit.ref: hit.found for hit in hits_of(unfolded)}
    for answer in (library.search(query, limit=20), library.ask(query)):
        (hit,) = [each for each in hits_of(answer) if each.ref.endswith(("500", "501"))]
        assert (hit.ref, hit.found) == ("confluence:501", places["confluence:500"])
        assert hit.about == "same text: confluence:500"
        assert NO_STRONG not in answer
    assert header_of(library.search(query, limit=20))[0] == header_of(unfolded)[0]
    shown = [each.ref for each in library.ranked(query, mode, limit=20)[0]]
    unshown = [each.ref for each in apart.ranked(query, mode, limit=20)[0]]
    assert shown.index("confluence:501") == unshown.index("confluence:500")


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_an_archived_strong_match_stays_above_weaker_ones(tmp_path: Path, mode: SearchMode) -> None:
    """An archived page holding both words stays first: the pages after it hold one.

    Those pages are older than any other, so that meaning, which ties every page here,
    places them last: no search places them within its first three, and none is strong.
    """
    pages = [(page("601", "Kafka retention", status="archived"), "# Kafka retention\n\nKafka.\n")]
    old = MOMENT - timedelta(days=3650)
    pages += [
        (page(str(610 + n), f"Kafka notes {n}", updated=old), f"# Kafka notes {n}\n\nKafka.\n")
        for n in range(4)
    ]
    library = built(tmp_path, pages, model=None if mode == "lexical" else "tiny", mode=mode)
    assert refs(library.search("kafka retention"))[0] == "601"


def test_documents_named_keep_their_places_twins_and_archived_alike(tmp_path: Path) -> None:
    """Two twins and an archived page, named by ref: each is a hit, in the order named."""
    archived = page("601", "Kafka", status="archived")
    library = built(tmp_path, [*twins(2), (archived, "# Kafka\n\nKafka kafka kafka.\n")])
    answer = library.search("confluence:601 confluence:501 confluence:500 kafka")
    assert refs(answer)[:3] == ["601", "501", "500"]
    assert [hit.found for hit in hits_of(answer)][:3] == ["named"] * 3


@pytest.mark.parametrize("mode", ["hybrid", "semantic"])
def test_a_ranking_by_meaning_settles_as_one_by_words(tmp_path: Path, mode: SearchMode) -> None:
    """By meaning, alone or fused, twins take one place and an archived page goes lower.

    Every page that the search finds holds kafka, a strong match by words; the archived
    one, first when current, passes three of them.
    """
    pages = [
        (page(str(610 + n), f"Kafka notes {n}"), f"# Kafka notes {n}\n\nKafka.\n") for n in range(4)
    ]
    placed = []
    for status in ("current", "archived"):
        kafka = (page("601", "Kafka", status=status), "# Kafka\n\nKafka kafka kafka.\n")
        library = built(tmp_path / status, [*twins(2), kafka, *pages], model="tiny", mode=mode)
        answer = library.search("kafka", limit=20)
        (hit,) = [
            each for each in hits_of(answer) if each.ref in {"confluence:500", "confluence:501"}
        ]
        other = ({"confluence:500", "confluence:501"} - {hit.ref}).pop()
        assert hit.about.endswith(f"same text: {other}")
        placed.append(refs(answer).index("601"))
    assert placed[1] == placed[0] + 3


def test_the_evaluation_ranks_as_search_settles(tmp_path: Path) -> None:
    """``Library.ranked`` gives search's order: one place per text, an archived page lower."""
    archived = page("601", "Kafka", status="archived")
    pages = [(archived, "# Kafka\n\nKafka kafka kafka.\n")]
    pages += [(page(str(610 + n), f"Kafka notes {n}"), None) for n in range(4)]
    library = built(tmp_path, [*twins(2), *pages])
    shown, _ = library.ranked("kafka", "lexical")
    searched = [hit.ref for hit in hits_of(library.search("kafka", limit=20))]
    assert [each.ref for each in shown] == searched[: len(shown)]
    assert len({"confluence:500", "confluence:501"} & {each.ref for each in shown}) == 1
    assert "confluence:601" in searched[3:]


def test_a_date_order_leaves_archived_documents_in_place(tmp_path: Path) -> None:
    """By relevance an archived page moves three places down; by a date it keeps its place.

    By a date too, twins share one place, whose hit names the other.
    """
    newest = page("601", "Kafka", status="ARCHIVED", updated=NEWER)
    pages = [(newest, "# Kafka\n\nKafka kafka kafka.\n"), *twins(2)]
    pages += [
        (page(str(610 + n), f"Kafka notes {n}"), f"# Kafka notes {n}\n\nKafka.\n") for n in range(4)
    ]
    library = built(tmp_path, pages)
    by_date = library.search("kafka", sort="updated", limit=20)
    assert refs(by_date)[0] == "601"
    (hit,) = [each for each in hits_of(by_date) if each.ref.endswith(("500", "501"))]
    other = ({"confluence:500", "confluence:501"} - {hit.ref}).pop()
    assert hit.about == f"same text: {other}"
    assert refs(library.search("kafka"))[3] == "601"
