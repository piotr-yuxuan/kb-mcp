"""How a server that is busy, or that sends what was not asked for, is borne with."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

from tests.office import SITE

if TYPE_CHECKING:
    from tests.office import Office


@pytest.mark.parametrize(
    ("header", "waited"), [("7", 7), ("²", 2), ("99999", 120), (None, 2), ("soon", 2)]
)
def test_a_busy_site_is_waited_for(office: Office, header: str | None, waited: float) -> None:
    """As long as it asks, within reason; else a little, then longer each time."""
    headers = {"Retry-After": header.encode("latin-1")} if header else {}
    answers = [httpx.Response(429, headers=headers)]
    office.site.fail = lambda _: answers.pop() if answers else None

    said = office.run("refresh", "--yes")

    assert said.status == 0
    assert office.waited == [waited]


def test_a_site_out_of_reach_ends_its_scope_at_once(office: Office) -> None:
    """Thousands of documents are not each waited for: only the four that are asked at once."""
    for number in range(10, 60):
        office.site.write(str(number), f"Page {number}", "<p>x</p>")
    office.site.fail = lambda path: httpx.Response(503) if "/pages/" in path else None

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "no answer from office.example.invalid (HTTP 503, asked 5 times)" in said.aside
    assert len(office.waited) == 4 * 4


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html>Maintenance</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, json={"id": "1"}),
        httpx.Response(200, text='{"id":' * 100_000),
        httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"no")),
    ],
)
def test_what_is_no_document_is_not_taken_for_one(office: Office, answer: httpx.Response) -> None:
    """A page of a proxy, or an answer without its fields, fails and is never kept as content."""
    office.site.fail = lambda path: answer if path.endswith("/pages/1") else None

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "such as wiki:1" in said.aside
    assert "Maintenance" not in said.aside
    assert office.run("read", "wiki:1").status == 1
    assert office.run("read", "wiki:2").status == 0


@pytest.mark.parametrize("following", ["/wiki/\x00", "/wiki/" + "a" * 70_000, "[x"])
def test_an_address_that_is_none_ends_its_scope_alone(office: Office, following: str) -> None:
    """BrokenReadingAgesNothing: whatever a list says is next, the other scopes are read."""
    office.run("follow", "confluence", SITE, "HR", "--name", "zebra", "--yes")
    office.site.write("7", "Leave", "<p>Ask a week before.</p>", space="HR")
    odd = httpx.Response(200, json={"results": [], "_links": {"next": following}})
    office.site.fail = lambda path: odd if path.endswith("/spaces/101/pages") else None

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "pointed elsewhere for a part of its answer" in said.aside
    assert "Ask a week before" in office.run("read", "zebra:7").out


def test_a_space_that_does_not_exist_is_named(office: Office) -> None:
    """The site answers as if all were well: with an empty list."""
    office.run("follow", "confluence", "office.example.invalid", "NONE", "--name", "wiki", "--yes")

    said = office.run("refresh", "--yes")

    assert "wiki/NONE: broken off: the site shows you no space NONE" in said.aside


def test_no_address_of_mail_is_kept(office: Office) -> None:
    """The site sends one with each name, and nobody needs it."""
    office.run("refresh", "--yes")

    kept = b"".join(path.read_bytes() for path in office.folder.iterdir())
    assert b"x@example.invalid" not in kept
