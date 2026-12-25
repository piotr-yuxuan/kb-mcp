"""What Copy claims, seen from the command line."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

from tests.office import SITE

if TYPE_CHECKING:
    from tests.office import Office


def test_read_as_it_stood(office: Office) -> None:
    """ReadAsItStood: a document is read as the last reading showed it, with no source at hand."""
    office.run("refresh", "--yes")
    office.site.fail = lambda _: httpx.Response(500)
    office.pass_days(3)

    said = office.run("read", "wiki:1")

    assert said.status == 0
    assert "We keep each invoice for ten years." in said.out
    assert "as of 2026-12-01" in said.out


def test_a_change_is_read_and_nothing_else(office: Office) -> None:
    """ReadAsItStood: what changed is asked for, and what did not change is not."""
    office.run("refresh", "--yes")
    office.site.write("1", "Invoices", "<p>We keep each invoice for six years.</p>")
    office.requests.clear()

    office.run("refresh", "--yes")

    asked = [request.url.path for request in office.requests]
    assert "/wiki/api/v2/pages/1" in asked
    assert "/wiki/api/v2/pages/2" not in asked
    assert "six years" in office.run("read", "wiki:1").out


@pytest.mark.parametrize("changed", [{"title": "Bills"}, {"status": "archived"}])
def test_a_change_that_makes_no_version_is_read(office: Office, changed: dict[str, str]) -> None:
    """ReadAsItStood: a new title, a move or an archiving makes no new version on this site."""
    office.run("refresh", "--yes")
    office.site.pages["1"] |= changed
    office.requests.clear()

    office.run("refresh", "--yes")

    assert "/wiki/api/v2/pages/1" in [request.url.path for request in office.requests]


def test_others_go_on(office: Office) -> None:
    """OthersGoOn: one scope that is closed overnight fails alone."""
    office.site.write("7", "Leave", "<p>Ask for leave a week before.</p>", space="HR")
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    del office.site.spaces["ENG"]
    office.site.write("7", "Leave", "<p>Ask for leave a month before.</p>", space="HR")
    office.pass_days(1)

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "wiki/ENG: broken off" in said.aside
    assert "a month before" in office.run("read", "wiki:7").out


def test_a_broken_reading_ages_nothing(office: Office) -> None:
    """BrokenReadingAgesNothing: the scope stays as old as it was, and loses no document."""
    office.run("refresh", "--yes")
    office.pass_days(5)
    office.site.signed_in = False

    office.run("refresh", "--yes")
    said = office.run("ask", "invoice")

    assert "wiki/ENG: known whole as of 2026-12-01" in said.out
    assert "We keep each invoice for ten years." in said.out
    assert "gone" not in said.out


def test_a_document_that_fails_leaves_the_others(office: Office) -> None:
    """BrokenReadingAgesNothing: what came is kept, and the reason names what did not come."""
    office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages/1") else None

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "1 of its documents could not be read, such as wiki:1: HTTP 500" in said.aside
    assert "Pause the queue" in office.run("read", "wiki:2").out


def test_another_refresh_finishes(office: Office) -> None:
    """AnotherRefreshFinishes: the same command takes up what a failure left."""
    office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages/1") else None
    office.run("refresh", "--yes")
    office.site.fail = lambda _: None

    assert office.run("refresh", "--yes").status == 0

    assert "ten years" in office.run("read", "wiki:1").out
    assert "Could not look at" not in office.run("ask", "invoice").out


def test_gone_from_the_first_reading_without_it(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: it stays, and is said to be gone since that day."""
    office.run("refresh", "--yes")
    del office.site.pages["1"]
    for _ in range(2):
        office.pass_days(1)
        office.run("refresh", "--yes")

    said = office.run("ask", "How long is an invoice kept?")

    assert "gone from its source since 2026-12-02" in said.out
    assert "We keep each invoice for ten years." in said.out


def test_shown_again_comes_back(office: Office) -> None:
    """ShownAgainComesBack: a document that its scope shows again is gone no more."""
    office.run("refresh", "--yes")
    page = office.site.pages.pop("1")
    office.run("refresh", "--yes")
    office.site.pages["1"] = page

    office.run("refresh", "--yes")

    assert "gone" not in office.run("read", "wiki:1").out


def test_what_is_listed_again_is_not_gone_though_it_does_not_come(office: Office) -> None:
    """ShownAgainComesBack: the list shows it, even where its text cannot be read that day."""
    office.run("refresh", "--yes")
    page = office.site.pages.pop("1")
    office.run("refresh", "--yes")
    office.site.pages["1"] = page | {"title": "Bills"}
    office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages/1") else None

    office.run("refresh", "--yes")

    said = office.run("read", "wiki:1").out
    assert "gone" not in said
    assert "as of 2026-12-01" in said


def test_a_folder_that_is_empty_now_is_not_gone(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: a site lists no folder itself, so it is asked for."""
    office.site.write("9", "Runbooks", "", kind="folders")
    office.site.write("3", "Night", "<p>Call.</p>", parentId="9", parentType="folder")
    office.run("refresh", "--yes")
    office.site.pages["3"] |= {"parentId": None, "parentType": None}
    office.run("refresh", "--yes")
    assert "gone" not in office.run("read", "wiki:9").out

    del office.site.pages["9"]
    office.run("refresh", "--yes")

    assert "gone" in office.run("read", "wiki:9").out


def test_a_sign_in_that_ends_during_the_list_loses_nothing(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: a stranger's list is shorter, and does not say so."""
    office.run("refresh", "--yes")

    def end(path: str) -> httpx.Response | None:
        if not path.endswith("/spaces/101/pages"):
            return None
        office.site.signed_in = False
        return httpx.Response(200, json={"results": [], "_links": {}})

    office.site.fail = end
    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "gone" not in office.run("read", "wiki:1").out


def test_those_that_never_come_hide_no_other(office: Office) -> None:
    """AnotherRefreshFinishes: twenty pages that always fail do not stop those behind them."""
    for number in range(100, 130):
        office.site.write(str(number), f"Page {number}", "<p>Here.</p>")
    bad = {f"/wiki/api/v2/pages/{number}" for number in range(100, 120)}
    office.site.fail = lambda path: httpx.Response(500) if path in bad else None

    for _ in range(2):
        office.run("refresh", "--yes")
        office.pass_days(1)

    assert all(office.run("read", f"wiki:{number}").status == 0 for number in range(120, 130))


def test_a_site_that_fails_for_all_is_soon_left_in_peace(office: Office) -> None:
    """AnotherRefreshFinishes: where nothing comes, not every page is asked for."""
    for number in range(100, 200):
        office.site.write(str(number), f"Page {number}", "<p>Here.</p>")
    office.site.fail = lambda path: httpx.Response(500) if "/pages/" in path else None
    office.requests.clear()

    office.run("refresh", "--yes")

    assert len([one for one in office.requests if "/pages/" in one.url.path]) < 30


def test_a_question_does_not_wait_for_a_refresh(office: Office) -> None:
    """ReadAsItStood: while a source or a model is waited for, the copy can be read."""
    office.run("refresh", "--yes")
    said = []

    def ask_meanwhile(_: str) -> None:
        office.site.fail = lambda _: None
        said.append(office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes"))
        said.append(office.run("read", "wiki:1"))

    for path in ("/spaces/101/pages", "/pages/1"):
        office.site.write("1", "Invoices", "<p>We keep each invoice for six years.</p>")
        office.site.fail = lambda asked, path=path: (
            ask_meanwhile(asked) if asked.endswith(path) else None
        )
        office.run("refresh", "--yes")

    assert [one.status for one in said] == [0, 0, 0, 0]


def test_moved_is_not_gone(office: Office) -> None:
    """MovedIsNotGone: a document that another scope shows has moved there."""
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    office.site.pages["1"]["space"] = "HR"

    office.run("refresh", "--yes")

    assert "gone" not in office.run("read", "wiki:1").out
    assert "wiki:1" in office.run("ask", "invoice", "--in", "wiki/HR").out
    assert "wiki:1" not in office.run("ask", "invoice", "--in", "wiki/ENG").out


def test_a_list_in_several_pages_is_read_to_its_end(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: a list cut short would make the rest look deleted."""
    office.site.page_size = 1
    office.run("refresh", "--yes")

    office.run("refresh", "--yes")

    assert "gone" not in office.run("read", "wiki:2").out


def test_a_name_means_one_source(office: Office) -> None:
    """EachInOneScope: a name that is taken by another site is refused."""
    said = office.run(
        "follow", "confluence", "other.example.invalid", "ENG", "--name", "wiki", "--yes"
    )

    assert said.status == 1
    assert "choose another name" in said.aside
