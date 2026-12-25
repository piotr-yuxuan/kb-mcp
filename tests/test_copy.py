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
