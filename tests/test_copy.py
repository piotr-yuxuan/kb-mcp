"""What Copy claims, seen from the command line."""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from typing import TYPE_CHECKING

import httpx
import pytest

from kb_mcp.copy import OvertakenError, Shown, Source
from kb_mcp.shared.refused import RefusedError
from kb_mcp.syncs import asking
from kb_mcp.world import database
from kb_mcp.world.confluence import Confluence
from tests.office import SITE

if TYPE_CHECKING:
    from collections.abc import Callable

    from kb_mcp.copy import Document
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
    """OthersGoOn, and NoOtherDateMoves: one scope that is closed overnight fails alone."""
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
    assert "Invoices (as of 2026-12-01)" in office.run("read", "wiki:1").out


def test_a_broken_reading_ages_nothing(office: Office) -> None:
    """BrokenReadingAgesNothing: the scope stays as old as it was, and loses no document."""
    office.run("refresh", "--yes")
    office.pass_days(5)
    office.site.signed_in = False

    office.run("refresh", "--yes")
    said = office.run("ask", "invoice")

    assert "all of wiki/ENG, known whole as of 2026-12-01 09:00 UTC." in said.out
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
    """GoneFromTheFirstReadingWithoutIt, OnlyForgettingRemoves: it stays, and is gone since then."""
    office.run("refresh", "--yes")
    del office.site.pages["1"]
    for _ in range(2):
        office.pass_days(1)
        office.run("refresh", "--yes")

    said = office.run("ask", "How long is an invoice kept?")

    assert "gone from its source since 2026-12-02" in said.out
    assert "We keep each invoice for ten years." in said.out
    assert "wiki/ENG: 2 documents, 1 of them gone, known whole" in office.run("status").out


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


def test_a_page_by_several_is_said_to_be_by_none_alone(office: Office) -> None:
    """The state, who wrote each part and when: the site does not say who wrote which words."""
    office.site.people["acc-2"] = "Bo Example"
    mine = office.run("refresh", "--yes") and office.run("read", "wiki:1").out
    office.site.write("1", "Invoices", "<p>Now for nine years.</p>", authorId="acc-1")
    office.site.pages["1"]["version"]["authorId"] = "acc-2"

    office.run("refresh", "--yes")

    assert "author Ada Example | editor Ada Example | dated" in mine
    ours = office.run("read", "wiki:1").out
    assert "author Ada Example | editor Bo Example | dated" in ours


def test_a_document_is_opened_by_its_address(office: Office) -> None:
    """The action open: at the address that a browser shows, be it a page, a post or a folder."""
    at = f"https://{SITE}/wiki/spaces/ENG"
    office.site.write("9", "Runbooks", "", kind="folders")
    office.site.write("8", "News", "<p>We moved.</p>", kind="blogposts")
    links = f'<a href="{at}/blog/2026/10/20/8/News">a</a> <a href="{at}/folder/9">b</a>'
    office.site.write("3", "Night", links, parentId="9", parentType="folder")
    office.run("refresh", "--yes")

    assert "[wiki:3] Night" in office.run("read", f"{at}/pages/3/Night?x=1").out
    assert "[wiki:8] News" in office.run("read", f"{at}/blog/2026/10/20/8/News").out
    assert "[wiki:9] Runbooks" in office.run("read", f"{at}/folder/9").out
    assert "[a](wiki:8) [b](wiki:9)" in office.run("read", "wiki:3").out


def test_a_folder_that_moves_to_another_space_is_gone(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: it is still there, but not in the scope that I follow."""
    office.site.write("9", "Runbooks", "", kind="folders")
    office.site.write("3", "Night", "<p>Call.</p>", parentId="9", parentType="folder")
    office.run("refresh", "--yes")
    for number in ("3", "9"):
        office.site.pages[number]["space"] = "HR"

    office.run("refresh", "--yes")

    assert "gone" in office.run("read", "wiki:3").out
    assert "gone" in office.run("read", "wiki:9").out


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


def test_what_an_older_version_made_is_made_anew(office: Office) -> None:
    """The actions: a reader or a cut that was mended serves what was read before, unasked."""
    office.site.write("3", "Zoo", f"<p>{'Rain. ' * 190}</p><p>{'A parrot sleeps. ' * 30}</p>")
    office.run("refresh", "--yes")
    before = [office.run("ask", asked).out for asked in ("invoice", "parrot")]
    with contextlib.closing(sqlite3.connect(office.folder / "kb.sqlite")) as kept, kept:
        kept.execute(
            "UPDATE copy_document SET made_by = 'confluence 0', title = 'Wrong'"
            " WHERE ref = 'wiki:1'"
        )
        kept.execute("DELETE FROM search_passage WHERE start > 0")
        kept.execute("UPDATE search_passage SET cut_by = 'by lines'")
    office.requests.clear()

    office.run("refresh", "--yes")

    assert not [one for one in office.requests if "/pages/" in one.url.path]
    assert [office.run("ask", asked).out for asked in ("invoice", "parrot")] == before


def test_a_page_that_was_kept_with_names_alone_is_not_read_again(office: Office) -> None:
    """The actions: the first copies kept no more of who wrote a page, and are made anew too."""
    office.run("refresh", "--yes")
    before = office.run("read", "wiki:1").out
    with contextlib.closing(sqlite3.connect(office.folder / "kb.sqlite")) as kept, kept:
        ((received,),) = kept.execute("SELECT received FROM copy_document WHERE ref = 'wiki:1'")
        page = json.loads(received)
        page["names"] = {
            one["accountId"]: one["displayName"] for one in page.pop("persons").values()
        }
        kept.execute(
            "UPDATE copy_document SET made_by = 'confluence 1', title = 'Wrong', received = ?"
            " WHERE ref = 'wiki:1'",
            (json.dumps(page).encode(),),
        )
    office.requests.clear()

    office.run("refresh", "--yes")

    assert not [one for one in office.requests if "/pages/" in one.url.path]
    assert office.run("read", "wiki:1").out == before


def made_again_while(
    office: Office, monkeypatch: pytest.MonkeyPatch, happens: Callable[[], None]
) -> None:
    """Refresh after an upgrade; once it has begun to make pages again, this happens."""
    begun = []
    make = Confluence.make

    def interrupted(reader: Confluence, ref: str, received: bytes) -> Document:
        if not begun:
            begun.append(ref)
            happens()
            office.pass_days(1)
            office.run("refresh", "--yes")
        return make(reader, ref, received)

    monkeypatch.setattr(Confluence, "made_by", "confluence of a later version")
    monkeypatch.setattr(Confluence, "make", interrupted)
    office.run("refresh", "--yes")
    assert begun


def test_what_another_refresh_brought_is_not_made_old_again(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ReadAsItStood: not as it was received before that, under the date of the newer reading."""
    office.run("refresh", "--yes")

    made_again_while(
        office,
        monkeypatch,
        lambda: office.site.write("1", "Invoices", "<p>We keep each invoice for twelve years.</p>"),
    )

    assert "twelve years" in office.run("read", "wiki:1").out
    assert "twelve years" in office.run("ask", "invoice").out


def test_what_came_back_meanwhile_keeps_what_it_came_with(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ReadAsItStood: a new label makes no new version of a page, and is new all the same."""
    office.run("refresh", "--yes")

    def comes_back() -> None:
        office.site.pages["1"]["labels"] = ["billing"]
        assert office.run("forget", "wiki:1", "--yes").status == 0

    made_again_while(office, monkeypatch, comes_back)

    assert "[wiki:1]" in office.run("ask", "invoice", "--having", "label=billing").out


def test_what_another_refresh_moved_is_found_where_it_stands(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EachInOneScope: the search looks for it where the copy has it, though it did not come."""
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")

    def moves() -> None:
        office.site.write("1", "Invoices", "<p>We keep each invoice.</p>", space="HR")
        office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages/1") else None

    made_again_while(office, monkeypatch, moves)

    assert "[wiki:1]" in office.run("ask", "invoice", "--in", "wiki/HR").out
    assert "[wiki:1]" not in office.run("ask", "invoice", "--in", "wiki/ENG").out


def test_moved_is_not_gone(office: Office) -> None:
    """MovedIsNotGone, EachInOneScope: a document that another scope shows has moved there."""
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    office.site.pages["1"]["space"] = "HR"

    office.run("refresh", "--yes")

    assert "gone" not in office.run("read", "wiki:1").out
    assert "wiki:1" in office.run("ask", "invoice", "--in", "wiki/HR").out
    assert "wiki:1" not in office.run("ask", "invoice", "--in", "wiki/ENG").out


def test_moved_is_looked_for_where_it_stands_though_it_does_not_come(office: Office) -> None:
    """The operational principle: another scope shows it, so that is where it stands now."""
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    office.site.write("1", "Invoices", "<p>We keep each invoice for ten years.</p>", space="HR")
    office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages/1") else None

    office.run("refresh", "--yes")

    assert "[wiki:1]" in office.run("ask", "invoice", "--in", "wiki/HR").out
    assert "[wiki:1]" not in office.run("ask", "invoice", "--in", "wiki/ENG").out


def test_a_list_in_several_pages_is_read_to_its_end(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: a list cut short would make the rest look deleted."""
    office.site.page_size = 1
    office.run("refresh", "--yes")

    office.run("refresh", "--yes")

    assert "gone" not in office.run("read", "wiki:2").out


def test_a_name_means_one_source(office: Office) -> None:
    """The action follow: a name that is taken by another site is refused."""
    said = office.run(
        "follow", "confluence", "other.example.invalid", "ENG", "--name", "wiki", "--yes"
    )

    assert said.status == 1
    assert "choose another name" in said.aside


def test_unfollowed_is_kept_and_not_read(office: Office) -> None:
    """OnlyWhatIFollowIsRead: its documents stay, and grow old, and nobody is alarmed by it."""
    office.run("refresh", "--yes")
    assert office.run("unfollow", "wiki/ENG", "--yes").status == 0
    office.pass_days(9)
    office.requests.clear()

    assert office.run("refresh", "--yes").status == 0

    assert not [one for one in office.requests if one.url.host == SITE]
    assert "as of 2026-12-01" in office.run("ask", "invoice").out
    assert "no longer followed" in office.run("status").out


def test_forgotten_is_removed_everywhere(office: Office) -> None:
    """NothingOfAForgottenScopeStays: neither its words, its title, nor whom it named."""
    office.run("refresh", "--yes")
    assert "Ada Example" in office.run("person", "Ada Example").out

    assert "2 documents" in office.run("forget", "wiki/ENG", "--yes").aside

    assert "holds nothing yet" in office.run("ask", "invoice").out
    assert (
        "No source says that a person known as Ada Example"
        in office.run("person", "Ada Example").aside
    )
    assert "holds no document wiki:1" in office.run("read", "wiki:1").aside
    assert "The copy is empty" in office.run("status").out


def test_a_forgotten_document_comes_back_with_its_scope(office: Office) -> None:
    """The action forget: a scope that still shows it brings it back."""
    office.run("refresh", "--yes")
    office.run("forget", "wiki:1", "--yes")
    assert office.run("read", "wiki:1").status == 1

    office.run("refresh", "--yes")

    assert office.run("read", "wiki:1").status == 0


@pytest.mark.parametrize("path", ["/wiki/api/v2/spaces", "/wiki/api/v2/pages/1"])
def test_what_is_forgotten_while_it_is_read_stays_so(office: Office, path: str) -> None:
    """The action forget: a reading under way brings nothing of the scope back."""
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.site.write("7", "Leave", "<p>Ask for leave a week before.</p>", space="HR")

    def forget(asked: str) -> None:
        if asked == path:
            office.site.fail = lambda _: None
            office.run("forget", "wiki/ENG", "--yes")

    office.site.fail = forget

    said = office.run("refresh", "--yes")

    assert said.status == 0
    assert "wiki/ENG was forgotten meanwhile, and nothing of it is kept." in said.aside
    assert "wiki/ENG" not in office.run("status").out
    assert "ten years" not in office.run("ask", "invoice").out
    assert "Ask for leave" in office.run("read", "wiki:7").out


def test_what_is_followed_anew_while_it_is_read_is_not_known(office: Office) -> None:
    """OnlyItsOwnReadingMakesAScopeNew: and that of what I forgot is not that of the new one."""
    office.run("refresh", "--yes")
    office.site.write("2", "Payout rollback", "<p>Undo it.</p>")

    def begin_anew(path: str) -> None:
        if path.endswith("/pages/2"):
            office.site.fail = lambda _: None
            office.run("forget", "wiki/ENG", "--yes")
            office.run("follow", "confluence", SITE, "ENG", "--name", "wiki", "--yes")

    office.site.fail = begin_anew
    said = office.run("refresh", "--yes")

    assert "wiki/ENG was forgotten meanwhile, and nothing of it is kept." in said.aside
    assert "wiki/ENG: 0 documents, never read whole" in office.run("status").out
    office.run("refresh", "--yes")
    assert "ten years" in office.run("read", "wiki:1").out


def test_what_is_unfollowed_before_its_turn_is_not_read(office: Office) -> None:
    """IChooseWhatIsFollowed: also while a refresh that began before is under way."""
    office.run("follow", "confluence", SITE, "HR", "--name", "zebra", "--yes")

    def unfollow(_: str) -> None:
        office.site.fail = lambda _: None
        office.run("unfollow", "zebra/HR", "--yes")

    office.site.fail = unfollow

    assert (
        "zebra/HR is no longer followed, and was not read." in office.run("refresh", "--yes").aside
    )
    assert "zebra/HR: 0 documents, never read whole, no longer" in office.run("status").out


def test_what_is_unfollowed_while_it_is_read_is_read_no_more(office: Office) -> None:
    """OnlyWhatIFollowIsRead: nothing more is asked for, and what came before is kept."""
    for number in range(100, 140):
        office.site.write(str(number), f"Page {number}", "<p>Here.</p>")

    def unfollow(path: str) -> None:
        if "/pages/" in path:
            office.site.fail = lambda _: None
            office.run("unfollow", "wiki/ENG", "--yes")

    office.site.fail = unfollow
    office.requests.clear()

    said = office.run("refresh", "--yes")

    assert "wiki/ENG is no longer followed, and was not read to its end." in said.aside
    assert len([one for one in office.requests if "/pages/" in one.url.path]) < 10
    assert "never read whole, no longer followed" in office.run("status").out


def test_an_old_reading_says_nothing_of_a_new_scope(office: Office) -> None:
    """OnlyItsOwnReadingBreaksAScope: what I forgot and follow again is another scope."""
    with office.opened() as run:
        scope, source = run.copy.scope("wiki/ENG"), run.copy.source("wiki")
        reading = run.copy.begin(scope, office.today)
        run.copy.show(reading, Shown({}), "a reader")
        run.copy.forget_scope(scope)
        run.copy.follow(source, scope.key)

        with pytest.raises(OvertakenError):
            run.copy.read_whole(reading)
        with pytest.raises(OvertakenError):
            run.copy.break_off(reading, "no answer")

        (age,) = run.copy.ages()
        assert (age.as_of, age.broken) == (None, None)


@pytest.mark.parametrize("key", ["a b", "a:b", "", "a\nb"])
def test_a_scope_has_a_name_that_can_be_typed(office: Office, key: str) -> None:
    """The action follow: a name that goes among the program's own words is one word."""
    with office.opened() as run, pytest.raises(RefusedError, match="cannot name a scope"):
        run.copy.follow(Source("notes", "memos", "/notes"), key)


def test_what_is_forgotten_while_it_is_learnt_stays_so(office: Office) -> None:
    """NothingOfAForgottenScopeStays: a meaning that comes after is that of no text any more."""
    means = office.model.meaning

    def forgets(text: str) -> list[float]:
        office.run("forget", "wiki:1", "--yes")
        return means(text)

    office.model.meaning = forgets
    office.run("refresh", "--yes")

    with office.opened() as run, run.still():
        known = run.search.to_learn(run.allowed_model().made_by())
        left = run.search.ask("rollback", asking.meaning(run, "rollback")).passages
    assert (known, [one.ref for one in left if one.by_meaning]) == ([], ["wiki:2"])
    with sqlite3.connect(office.folder / "kb.sqlite") as kept:
        assert kept.execute("SELECT count(*) FROM search_meaning").fetchone() == (1,)


def test_what_is_followed_no_more_is_not_promised(office: Office) -> None:
    """The action unfollow: no refresh reads it, so no answer says that one will."""
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    office.run("follow", "confluence", SITE, "OLD", "--name", "wiki", "--yes")
    office.site.fail = lambda path: httpx.Response(500) if "/102/" in path else None
    office.run("refresh", "--yes")
    office.run("unfollow", "wiki/OLD", "--yes")
    office.run("unfollow", "wiki/HR", "--yes")

    said = office.run("ask", "invoice").out

    assert "Could not look at all of wiki/OLD, never read whole: `kb-mcp forget wiki/OLD`" in said
    assert "wiki/HR" not in said
    assert "`kb-mcp refresh` reads it" not in said


def test_a_busy_copy_is_said_to_be_busy(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    """A refresh has two files open: the one that failed is not taken for the other."""
    office.run("refresh", "--yes")
    monkeypatch.setattr(database, "WAIT_S", 1)
    with contextlib.closing(sqlite3.connect(office.folder / "kb.sqlite")) as other:
        other.execute("BEGIN IMMEDIATE")
        said = office.run("refresh", "--yes")

    assert said.status == 1
    assert f"{office.folder} cannot be used: another kb-mcp is writing there" in said.aside
    assert "sign-in" not in said.aside


def test_a_scope_forgotten_before_its_turn_is_passed_over(office: Office) -> None:
    """The action forget: the scopes that follow are read all the same."""
    office.run("follow", "confluence", SITE, "HR", "--name", "zebra", "--yes")

    def forget(_: str) -> None:
        office.site.fail = lambda _: None
        office.run("forget", "zebra/HR", "--yes")

    office.site.fail = forget

    said = office.run("refresh", "--yes")

    assert said.status == 0
    assert "zebra/HR is no longer followed, and was not read." in said.aside
    assert "ten years" in office.run("read", "wiki:1").out


def test_what_is_forgotten_leaves_the_disk(office: Office) -> None:
    """The action forget: no byte of it stays, though an agent's server has the copy open."""
    office.site.write("9", "Zyzzyva", "<p>The zyzzyva sleeps.</p>", labels=["zyzzyva"])
    office.run("refresh", "--yes")
    with office.opened() as server:
        asking.status(server)
        assert office.on_disk("zyzzyva")

        office.run("forget", "wiki:9", "--yes")

        assert not office.on_disk("zyzzyva")
    assert not office.on_disk("yzzyva")


def test_two_readings_at_once_agree(office: Office) -> None:
    """GoneFromTheFirstReadingWithoutIt: not from one that began before the document did."""
    office.run("refresh", "--yes")
    office.site.write("2", "Payout rollback", "<p>Undo it.</p>")

    def read_meanwhile(path: str) -> None:
        if path.endswith("/pages/2"):
            office.site.fail = lambda _: None
            office.site.write("8", "Written meanwhile", "<p>A platypus.</p>")
            office.pass_days(1)
            office.run("refresh", "--yes")

    office.site.fail = read_meanwhile
    said = office.run("refresh", "--yes")

    assert said.status == 0
    assert "wiki/ENG was read whole meanwhile, by another refresh." in said.aside
    assert "gone" not in office.run("read", "wiki:8").out
    assert "known whole as of 2026-12-02" in office.run("status").out


def test_a_scope_is_browsed_from_its_top(office: Office) -> None:
    """The action list: what stands at the top, how much is below, and that only."""
    office.site.write("3", "Night rota", "<p>Call.</p>", parentId="2", parentType="page")
    office.run("refresh", "--yes")

    top = office.run("browse", "wiki/ENG").out
    below = office.run("browse", "wiki:2").out

    assert "[wiki:1] Invoices" in top
    assert "[wiki:2] Payout rollback (as of 2026-12-01)\npage, 1 below" in top
    assert "Night rota" not in top
    assert "[wiki:3] Night rota" in below
    assert "The copy has no wiki/HR; it has wiki, wiki/ENG" in office.run("browse", "wiki/HR").aside


@pytest.mark.parametrize("read_before", [False, True])
def test_a_list_below_a_document_names_each_scope_not_looked_at(
    office: Office, *, read_before: bool
) -> None:
    """NoSilenceForProof: an issue may stand below one of another project of the same site."""
    office.site.raise_issue("PAY-1", "Payouts")
    office.site.raise_issue("OPS-1", "Night rota")
    for key in ("PAY", "OPS"):
        office.run("follow", "jira", SITE, key, "--yes")
    if read_before:
        office.run("refresh", "--yes")
        office.pass_days(1)
    office.site.raise_issue("OPS-2", "Disk full", parent={"key": "PAY-1"})
    office.site.fail = lambda path: (
        httpx.Response(500) if "OPS" in path or path.startswith("/wiki") else None
    )
    office.run("refresh", "--yes")

    broken = office.run("browse", "jira:PAY-1").out
    office.site.fail = lambda _: None
    office.run("refresh", "--yes")
    whole = office.run("browse", "jira:PAY-1").out

    assert "Could not look at all of jira/OPS" in broken
    assert "Nothing was found in" not in broken
    assert "wiki" not in broken
    assert "[jira:OPS-2]" in whole
    assert "Could not look" not in whole


def test_a_list_below_a_document_is_as_old_as_the_oldest_scope(office: Office) -> None:
    """NoSilenceForProof: also one that I follow no more, whose newer issues are not here."""
    office.site.raise_issue("PAY-1", "Payouts")
    office.site.raise_issue("OPS-1", "Night rota")
    for key in ("PAY", "OPS"):
        office.run("follow", "jira", SITE, key, "--yes")
    office.run("refresh", "--yes")
    office.run("unfollow", "jira/OPS", "--yes")
    office.pass_days(1)
    office.run("refresh", "--yes")

    said = office.run("browse", "jira:PAY-1").out

    assert "jira/PAY is known whole as of 2026-12-02" in said
    assert "jira/OPS is known whole as of 2026-12-01" in said
    assert "Nothing was found in jira:PAY-1, known whole as of 2026-12-01" in said


@pytest.fixture
def busy(office: Office) -> Office:
    """Give an office whose documents were changed on several days, at several depths."""
    changed = {"number": 1, "authorId": "acc-2"}
    office.site.people["acc-2"] = "Grace Example"
    office.site.write(
        "3", "Night rota", "<p>Call.</p>", parentId="2", parentType="page",
        version=changed | {"createdAt": "2026-11-24T08:00:00.000Z"},
    )  # fmt: skip
    office.site.write(
        "4", "Rota of June", "<p>Call.</p>", parentId="3", parentType="page",
        version=changed | {"createdAt": "2026-06-02T08:00:00.000Z"},
    )  # fmt: skip
    # Nobody wrote a word of it since October: somebody closed it in November.
    office.site.raise_issue(
        "PAY-7",
        "Payout is late",
        "<p>Since Monday.</p>",
        updated="2026-11-25T09:00:00.000+0000",
        status={"name": "Done"},
    )
    office.run("follow", "jira", SITE, "PAY", "--yes")
    office.run("refresh", "--yes")
    return office


def browsed(office: Office, *said: str) -> list[str]:
    """Give the refs that a list names, in its order."""
    return re.findall(
        r"^(?:<<<\w+ )?\d+\. \[(\S+)\]", office.run("browse", *said).out, re.MULTILINE
    )


def test_a_list_says_what_has_changed_since_a_day(busy: Office) -> None:
    """The action list: all that fits, at any depth and of any source, the newest first."""
    assert browsed(busy, "--since", "2026-11-23") == ["jira:PAY-7", "wiki:3"]
    assert browsed(busy) == ["jira:PAY-7", "wiki:3", "wiki:1", "wiki:2", "wiki:4"]

    said = busy.run("browse", "--since", "2026-11-23").out
    assert "wiki/ENG is known whole as of 2026-12-01 09:00 UTC." in said
    assert "jira/PAY is known whole as of 2026-12-01 09:00 UTC." in said
    assert "issue | author Ada Example | dated 2026-11-25 | status Done" in said
    assert "author Ada Example | editor Grace Example | dated 2026-11-24" in said


@pytest.mark.parametrize(
    ("said", "named"),
    [
        (("wiki", "--since", "2026-11"), ["wiki:3"]),
        (("wiki:2", "--who", "Grace Example"), ["wiki:3", "wiki:4"]),
        (("--who", "Grace Example", "--as", "author"), []),
        (("--having", "status=done"), ["jira:PAY-7"]),
        (
            ("--having", "kind=page", "--since", "2026-10", "--until", "2026-10"),
            ["wiki:1", "wiki:2"],
        ),
    ],
)
def test_a_list_is_narrowed_as_a_question_is(
    busy: Office, said: tuple[str, ...], named: list[str]
) -> None:
    """The action list: to a place, somebody, in one role, a time and what is known of it."""
    assert browsed(busy, *said) == named


def test_a_list_of_some_time_says_what_it_leaves_out(busy: Office) -> None:
    """The state: a document has one date, so what it was before its last change is not known."""
    said = busy.run("browse", "wiki", "--until", "2026-09").out

    assert "[wiki:4] Rota of June" in said
    assert "3 left out: they changed after that time, and may be older." in said


def test_a_list_goes_on_where_it_stopped(busy: Office) -> None:
    """The action list: what does not fit in one answer is all in the next ones."""
    for number in range(100, 300):
        busy.site.write(str(number), f"Meeting {number}", "<p>Notes.</p>")
    busy.run("refresh", "--yes")

    named, skip = [], "0"
    while skip:
        said = busy.run("browse", "--skip", skip).out
        assert "What the earlier answers gave has changed" not in said
        named += re.findall(r"\. \[(\S+)\]", said)
        more = re.search(r"Ask again with skip (\S+)\.", said)
        skip = more and more[1]

    assert len(named) == len(set(named)) == 205


def test_the_status_says_how_old_and_why(office: Office) -> None:
    """The purpose: how old each part is, and why one could not be read to its end."""
    assert "wiki/ENG: 0 documents, never read whole" in office.run("status").out
    office.run("refresh", "--yes")
    office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages") else None
    office.pass_days(1)
    office.run("refresh", "--yes")

    said = office.run("status").out

    assert "wiki/ENG: 2 documents, known whole as of 2026-12-01 09:00 UTC. Its last reading" in said
    assert "did not end." in said
    assert "Why, for wiki/ENG: HTTP 500 for /wiki/api/v2/spaces/101/pages" in said


def test_a_list_says_why_the_last_reading_broke_off(office: Office) -> None:
    """The action list: also of a scope that I follow no more."""
    office.run("refresh", "--yes")
    office.site.fail = lambda path: httpx.Response(500) if path.endswith("/pages") else None
    office.run("refresh", "--yes")
    office.run("unfollow", "wiki/ENG", "--yes")

    said = office.run("browse", "wiki/ENG").out

    assert "wiki/ENG is known whole as of 2026-12-01" in said
    assert "Its last reading did not end." in said
    assert "HTTP 500" in said
