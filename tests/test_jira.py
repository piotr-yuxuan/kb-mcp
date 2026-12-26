"""What a Jira project becomes in the copy."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from tests.office import SITE

if TYPE_CHECKING:
    from tests.office import Office


def comment(office: Office, body: str, who: str | None = "acc-1", at: str = "10") -> dict:
    """Give a comment as the site writes it."""
    said = {"renderedBody": body, "created": f"2026-10-{at}T09:00:00.000+0200"}
    return said | ({"author": office.site.account(who)} if who else {})


@pytest.fixture
def jira(office: Office) -> Office:
    """Give the office that follows the project OPS too."""
    office.site.people |= {"acc-2": "Bo Example"}
    office.site.raise_issue(
        "OPS-1",
        "Queue stuck",
        '<p>The queue is stuck, see <a href="/browse/OPS-2">this</a>.</p>',
        status={"name": "Done"},
        labels=["night"],
        assignee=office.site.account("acc-2"),
        components=[{"name": "payout-gateway"}],
        issuelinks=[
            {
                "type": {"inward": "is blocked by", "outward": "blocks"},
                "inwardIssue": {"key": "OPS-2"},
            }
        ],
        comments=[
            comment(office, "<p>Restart it.</p>", "acc-2"),
            comment(office, "<p>[Ada Example, 2026-10-01 09:00]</p><p>All is well.</p>", None),
            comment(office, "<p>It runs again.</p>", at="11"),
        ],
    )
    office.site.raise_issue("OPS-2", "Disk full", parent={"key": "OPS-1"})
    assert office.run("follow", "jira", SITE, "OPS", "--yes").status == 0
    return office


def test_an_issue_is_read_with_its_comments(jira: Office) -> None:
    """ReadAsItStood: what it says, what is known of it, and each comment under its author."""
    assert jira.run("refresh", "--yes").status == 0

    said = jira.run("read", "jira:OPS-1").out

    assert "1. [jira:OPS-1] OPS-1 Queue stuck (as of 2026-12-01)" in said
    assert "assignee Bo Example | dated 2026-10-02 | " in said
    assert "| status Done | " in said
    assert "| label night | component payout-gateway | link is blocked by jira:OPS-2 | " in said
    assert f"https://{SITE}/browse/OPS-1" in said
    assert "The queue is stuck, see [this](jira:OPS-2)." in said
    assert "[Bo Example, 2026-10-10 07:00]\nRestart it." in said
    # Nobody's words pass for somebody else's.
    assert "[not said by whom, 2026-10-10 07:00]\n\\[Ada Example, 2026-10-01 09:00]" in said
    assert "It runs again." in said


def test_a_new_comment_is_a_change(jira: Office) -> None:
    """ReadAsItStood: only the issue that changed is read again."""
    jira.run("refresh", "--yes")
    said = [comment(jira, "<p>Closed for good.</p>")]
    jira.site.raise_issue("OPS-2", "Disk full", comments=said)
    jira.requests.clear()

    jira.run("refresh", "--yes")

    asked = {one.url.path for one in jira.requests}
    assert "/rest/api/3/issue/OPS-2" in asked
    assert "/rest/api/3/issue/OPS-1" not in asked
    assert "Closed for good." in jira.run("read", "jira:OPS-2").out


@pytest.mark.parametrize("size", [1, 250])
def test_a_project_is_listed_to_its_end(jira: Office, size: int) -> None:
    """GoneFromTheFirstReadingWithoutIt: no total is given, only whether there is more."""
    jira.site.page_size = size

    assert jira.run("refresh", "--yes").status == 0

    assert jira.run("read", "jira:OPS-2").status == 0
    assert "It runs again." in jira.run("read", "jira:OPS-1").out


def test_a_moment_before_all_others_ends_no_run(jira: Office) -> None:
    """OthersGoOn: in UTC, such a date is still in the year before the first."""
    fields = jira.site.projects["OPS"]["OPS-1"]["fields"]
    fields["created"] = "0001-01-01T00:00:00.000+0200"

    said = jira.run("refresh", "--yes")

    assert (
        "jira:OPS-1: what came for jira:OPS-1 has not the shape that this version knows"
        in said.aside
    )


def test_a_fault_of_the_program_says_where_it_is(
    jira: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OthersGoOn: it reads as a fault of the site, so it names its place, and no word of a text."""

    def faulty(*_: object, **__: object) -> None:
        message = "s3cr3t"
        raise TypeError(message)

    monkeypatch.setattr("kb_mcp.world.jira.mention", faulty)

    said = jira.run("refresh", "--yes")

    assert re.search(r"this version knows \(TypeError, at world/jira\.py, line \d+\)", said.aside)
    assert "s3cr3t" not in said.aside


def test_an_issue_that_moves_to_another_project_has_another_name(jira: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: known by its ref, it is said once, by the one that is."""
    jira.run("follow", "jira", SITE, "ENG", "--yes")
    long = "".join(f"<p>The zebra takes step {number} of a long way.</p>" for number in range(9))
    jira.site.raise_issue("OPS-3", "Zebra", long)
    jira.site.projects["ENG"] = {}
    jira.run("refresh", "--yes")
    del jira.site.projects["OPS"]["OPS-3"]
    jira.site.raise_issue("ENG-7", "Zebra", long)

    jira.run("refresh", "--yes")
    said = jira.run("ask", "zebra").out

    assert "[jira:ENG-7]" in said
    assert "[jira:OPS-3]" not in said
    assert "jira:OPS-3 (as of 2026-12-01, gone from its source since 2026-12-01)" in said


def test_what_is_no_project_is_named(jira: Office) -> None:
    """BrokenReadingAgesNothing: a project that is not shown is not an empty one."""
    jira.run("follow", "jira", SITE, "NONE", "--yes")

    said = jira.run("refresh", "--yes")

    assert "Why, for jira/NONE: the site does not show you /rest/api/3/project/NONE" in said.aside


def test_what_somebody_is_to_an_issue_is_asked(jira: Office) -> None:
    """EveryPassageFits: assigned to somebody is not written by them, nor said by them."""
    jira.run("refresh", "--yes")
    asked = ("ask", "queue stuck disk restart", "--who", "Bo Example")

    assigned = jira.run(*asked, "--as", "assignee").out
    commented = jira.run(*asked, "--as", "commenter").out

    assert "jira:OPS-1" in assigned
    assert "[jira:OPS-2]" not in assigned
    assert "Restart it." in commented
    assert "Nothing was found" in jira.run(*asked, "--as", "author").out


def test_an_app_is_no_person(jira: Office) -> None:
    """AProgramIsNobody: the site says which accounts are of an app, for issues and for pages."""
    jira.site.people["acc-9"] = "Release Helper"
    jira.site.apps.add("acc-9")
    posted = [comment(jira, "<p>Release 4.2 has failed.</p>", "acc-9")]
    jira.site.raise_issue("OPS-4", "Release 4.2", "<p>As planned.</p>", comments=posted)
    jira.site.write("9", "Release notes", "<p>Written each night.</p>", authorId="acc-9")
    jira.run("follow", "confluence", SITE, "ENG", "--yes")
    jira.run("refresh", "--yes")

    assert "[Release Helper (a program), " in jira.run("read", "jira:OPS-4").out
    page = jira.run("read", "wiki:9").out
    assert "Release Helper (a program)" in page
    for asked in ("Release Helper", "atlassian:acc-9"):
        assert "No source says that a person known as" in (
            jira.run("ask", "release", "--who", asked).aside
        )
    assert "Release 4.2 has failed." in jira.run("ask", "release failed").out


def test_an_author_did_not_write_the_comments(jira: Office) -> None:
    """EveryPassageFits: what somebody else says of an issue is not by who reported it."""
    long = "".join(f"<p>Sentence {number} of a long report.</p>" for number in range(90))
    said = [comment(jira, f"{long}<p>A zebra stood there.</p>", "acc-2")]
    jira.site.raise_issue("OPS-3", "Long report", "<p>As below.</p>", comments=said)
    jira.run("refresh", "--yes")
    asked = ("ask", "zebra", "--who", "Ada Example", "--as", "author")

    assert "zebra" in jira.run("ask", "zebra", "--who", "Bo Example").out
    assert "zebra" not in jira.run(*asked).out


def test_an_issue_that_is_all_in_its_title_is_found(jira: Office) -> None:
    """ReadAsItStood: many issues say nothing more than their title."""
    jira.run("refresh", "--yes")

    assert "[jira:OPS-2] OPS-2 Disk full" in jira.run("ask", "disk full").out


def test_a_question_is_narrowed_by_a_fact(jira: Office) -> None:
    """EveryPassageFits: by its status, its label or its component; an unknown one is refused."""
    jira.run("refresh", "--yes")

    for fact in ("status=done", "label=night", "component=payout-gateway"):
        assert "jira:OPS-1" in jira.run("ask", "queue", "--having", fact).out
    assert "jira:OPS-1" not in jira.run("ask", "queue", "--having", "status=To do").out
    refused = jira.run("ask", "queue", "--having", "status=Lost")
    assert "No text has the status Lost, but one of 2 others.\n" in refused.aside
    assert (
        "No text has a colour: ask by component, kind, label"
        in jira.run("ask", "q", "--having", "colour=red").aside
    )


@pytest.mark.parametrize("said", ["scope=jira/OPS", "who=atlassian:acc-1"])
def test_what_is_no_fact_is_none(jira: Office, said: str) -> None:
    """Copy's word fact: where it stands, and who wrote it, are asked for by --in and --who."""
    jira.run("refresh", "--yes")

    refused = jira.run("ask", "queue", "--having", said).aside

    assert re.search(r"No text has a (scope|who): ask by component, kind, label, link, ", refused)
    assert not re.search(r"by .*(scope|source|who)", refused)
