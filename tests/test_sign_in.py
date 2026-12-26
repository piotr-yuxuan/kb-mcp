"""What Sign-in claims, by its interface."""

from __future__ import annotations

import sqlite3
from threading import Barrier
from types import SimpleNamespace
from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import Error

from kb_mcp.sign_in import SignInNeededError, SignIns
from kb_mcp.world.browser import cookies_for, known
from tests.office import COOKIE, SITE

if TYPE_CHECKING:
    from tests.office import Office

WIKI = "https://wiki.example.invalid"
OTHER = "https://other.example.invalid"
MINE = {"Cookie": "mine"}
LENT = {"Authorization": "lent"}


@pytest.fixture
def kept() -> sqlite3.Connection:
    """Give the database that stays from one run to the next."""
    return sqlite3.connect(":memory:")


def test_never_read_as_nobody(kept: sqlite3.Connection) -> None:
    """NeverReadAsNobody: a site to which I have not signed in is not asked at all."""
    with pytest.raises(SignInNeededError, match="not signed in to https://wiki"):
        SignIns(kept, {}).credential(WIKI)


def test_shown_to_its_site_alone(kept: sqlite3.Connection) -> None:
    """ShownToItsSiteAlone, OneSiteForEachCredential: another site is not given it."""
    sign_ins = SignIns(kept, {})
    sign_ins.sign_in(WIKI, MINE)

    with pytest.raises(SignInNeededError):
        sign_ins.credential(OTHER)


def test_one_site_stops_alone(kept: sqlite3.Connection) -> None:
    """OneSiteStopsAlone: a site that no longer takes its credential is not read, the other is."""
    sign_ins = SignIns(kept, {})
    sign_ins.sign_in(WIKI, MINE)
    sign_ins.sign_in(OTHER, {"Cookie": "other"})

    sign_ins.expire(WIKI, sign_ins.credential(WIKI))

    with pytest.raises(SignInNeededError, match="no longer takes your sign-in"):
        SignIns(kept, {}).credential(WIKI)
    assert sign_ins.credential(OTHER) == {"Cookie": "other"}


def test_lent_is_kept_nowhere(kept: sqlite3.Connection) -> None:
    """LentIsKeptNowhere: the next run has the credential of my sign-in, and not the lent one."""
    SignIns(kept, {}).sign_in(WIKI, MINE)

    assert SignIns(kept, {WIKI: LENT}).credential(WIKI) == LENT
    assert SignIns(kept, {}).credential(WIKI) == MINE


def test_renewed_lent_is_lent(kept: sqlite3.Connection) -> None:
    """RenewedLentIsLent: what the site gives in place of a lent credential is not kept."""
    sign_ins = SignIns(kept, {WIKI: LENT})

    sign_ins.renew(WIKI, {"Authorization": "renewed"})

    assert sign_ins.credential(WIKI) == {"Authorization": "renewed"}
    with pytest.raises(SignInNeededError):
        SignIns(kept, {}).credential(WIKI)


def test_a_refused_loan_does_not_harm_my_sign_in(kept: sqlite3.Connection) -> None:
    """ServesAgainAsBefore: mine is set aside meanwhile, and serves again after."""
    SignIns(kept, {}).sign_in(WIKI, MINE)
    sign_ins = SignIns(kept, {WIKI: LENT})

    sign_ins.expire(WIKI, sign_ins.credential(WIKI))

    with pytest.raises(SignInNeededError, match="refused the token that was lent"):
        sign_ins.credential(WIKI)
    assert SignIns(kept, {}).credential(WIKI) == MINE


def test_a_sign_in_that_ended_is_not_mended_by_a_loan(kept: sqlite3.Connection) -> None:
    """ServesAgainAsBefore: what the site took no more before the loan, it takes no more after."""
    mine = SignIns(kept, {})
    mine.sign_in(WIKI, MINE)
    mine.expire(WIKI, MINE)

    assert SignIns(kept, {WIKI: LENT}).credential(WIKI) == LENT

    with pytest.raises(SignInNeededError, match="no longer takes your sign-in"):
        SignIns(kept, {}).credential(WIKI)


def test_signing_out_removes_what_is_kept(kept: sqlite3.Connection) -> None:
    """The action sign out: a site has one credential at most, and none after it."""
    sign_ins = SignIns(kept, {})
    sign_ins.sign_in(WIKI, MINE)
    sign_ins.sign_in(WIKI, {"Cookie": "newer"})
    assert sign_ins.credential(WIKI) == {"Cookie": "newer"}

    assert sign_ins.sign_out(WIKI)

    with pytest.raises(SignInNeededError):
        sign_ins.credential(WIKI)
    assert not sign_ins.sign_out(WIKI)


def test_an_old_refusal_does_not_harm_a_new_sign_in(office: Office) -> None:
    """The action expire: the site no longer takes the first one, and takes the second."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")

    def end(path: str) -> httpx.Response | None:
        if not path.endswith("/pages"):
            return None
        office.site.fail = lambda _: None
        office.browser = lambda _: {"Cookie": "tenant.session.token=second"}
        office.run("sign-in", SITE, "--yes")
        return httpx.Response(401)

    office.site.fail = end
    said = office.run("refresh", "--yes")
    assert "has a new one since: refresh again" in said.aside

    assert office.run("refresh", "--yes").status == 0


def test_a_late_cookie_does_not_undo_a_new_sign_in(office: Office) -> None:
    """The action sign in: what the site gives then stays, whatever comes for the one before."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")

    def renew(path: str) -> dict[str, str]:
        if not path.endswith("/pages"):
            return {}
        office.site.adds = lambda _: {}
        office.browser = lambda _: {"Cookie": "tenant.session.token=second"}
        office.run("sign-in", SITE, "--yes")
        return {"Set-Cookie": "tenant.session.token=first-renewed; Path=/"}

    office.site.adds = renew
    office.run("refresh", "--yes")

    shown = [one.headers["Cookie"] for one in office.requests if one.url.host == SITE]
    assert shown[-1] == "tenant.session.token=second"


def test_a_cookie_of_other_letters_is_shown_as_it_came(office: Office) -> None:
    """The action renew: no letter of a cookie ends the reading, nor the sign-in."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    greeting = "greeting=Zo\u00eb"
    office.site.adds = lambda _: {"Set-Cookie": f"{greeting}; Path=/".encode()}
    # The very request that brought it is sent again.
    busy = [httpx.Response(503)]
    office.site.fail = lambda _: busy.pop() if busy else None

    assert office.run("refresh", "--yes").status == 0
    shown = [one.headers.raw for one in office.requests if one.url.host == SITE]
    assert greeting.encode() in dict(shown[-1])[b"Cookie"]


def test_what_is_signed_out_leaves_the_disk(office: Office) -> None:
    """The action sign out: the credential is removed, and not only passed over."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    office.run("refresh", "--yes")
    assert office.on_disk("first-cookie-of-the-tests")

    office.run("sign-out", SITE, "--yes")

    assert not office.on_disk("first-cookie-of-the-tests")


def test_i_sign_in_once_and_am_read_as_me(office: Office) -> None:
    """The operational principle: the site is read as me until it no longer takes my sign-in."""
    office.environ.clear()
    said = office.run("refresh", "--yes")
    assert f"run `kb-mcp sign-in https://{SITE}`" in said.aside
    assert not [one for one in office.requests if one.url.host == SITE]

    assert office.run("sign-in", SITE, "--yes").status == 0
    assert office.run("refresh", "--yes").status == 0
    assert {one.headers.get("cookie") for one in office.requests if one.url.host == SITE} == {
        COOKIE
    }

    office.site.signed_in = False
    said = office.run("refresh", "--yes")
    assert f"no longer takes your sign-in: run `kb-mcp sign-in https://{SITE}`" in said.aside


def test_a_site_that_does_not_say_who_i_am_may_have_ended_my_sign_in(office: Office) -> None:
    """The operational principle: I am told to sign in again, also by a site that says 403 for it.

    It may mean something else, such as an account without access: so the sign-in is not given up.
    """
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    office.site.fail = lambda path: httpx.Response(403) if "/user/current" in path else None

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "(HTTP 403)" in said.aside
    assert f"may have ended: run `kb-mcp sign-in https://{SITE}`" in said.aside
    assert "your account may not use" in said.aside
    office.site.fail = lambda _: None
    assert office.run("refresh", "--yes").status == 0


def test_a_renewed_cookie_serves_the_next_run(office: Office) -> None:
    """The action renew: a cookie that the site gives takes the place of the one before."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    given = httpx.Response(
        200,
        json={"type": "known", "accountId": "acc-1"},
        headers={"Set-Cookie": "tenant.session.token=second; Path=/"},
    )
    office.site.fail = lambda path: given if path.endswith("/user/current") else None
    office.run("refresh", "--yes")
    office.requests.clear()

    office.run("refresh", "--yes")

    sent = [one.headers["cookie"] for one in office.requests if one.url.host == SITE]
    assert set(sent) == {"tenant.session.token=second; seen=1"}


def test_signed_out_is_nobody(office: Office) -> None:
    """The action sign out: nothing that proves who I am is left, and the copy stays."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    office.run("refresh", "--yes")

    assert "Signed out of" in office.run("sign-out", SITE, "--yes").aside

    assert "You are not signed in to" in office.run("refresh", "--yes").aside
    assert office.run("read", "wiki:1").status == 0
    assert "No sign-in was kept" in office.run("sign-out", SITE, "--yes").aside


class Page:
    """A page of a window, which stands on a site, and moves on while it is first asked."""

    url = f"{WIKI}/wiki/home"
    asked = 0

    def goto(self, *_: object, **__: object) -> None:
        """Go to an address."""

    def wait_for_timeout(self, _: float) -> None:
        """Let some time pass."""

    def evaluate(self, *_: object) -> bool:
        """Say whether the site knows me, unless the page is on its way to another."""
        self.asked += 1
        if self.asked == 1:
            message = "Execution context was destroyed, most likely because of a navigation"
            raise Error(message)
        return True


def test_a_page_on_its_way_is_asked_again() -> None:
    """The action sign in: the site sends me from page to page before it knows me."""
    window = SimpleNamespace(pages=[Page()], cookies=lambda: ["mine"])

    assert known(window, WIKI) == ["mine"]


def test_cookies_given_at_once_are_all_kept(office: Office) -> None:
    """The action renew: none of several answers takes the place of what another brought."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    together = Barrier(2, timeout=5)

    def cookie(path: str) -> dict[str, str]:
        if "/pages/" not in path:
            return {}
        together.wait()
        return {"Set-Cookie": f"of-{path.rpartition('/')[2]}=kept; Path=/"}

    office.site.adds = cookie
    office.run("refresh", "--yes")
    office.site.adds = lambda _: {}
    office.requests.clear()
    office.run("refresh", "--yes")

    (sent,) = {one.headers["cookie"] for one in office.requests if one.url.host == SITE}
    assert "of-1=kept" in sent
    assert "of-2=kept" in sent


def test_a_busy_site_may_renew_my_sign_in(office: Office) -> None:
    """The action renew: what comes with a refusal to answer now is shown when it is asked again."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    busy = [httpx.Response(429, headers={"Set-Cookie": "tenant.session.token=second; Path=/"})]
    office.site.fail = lambda _: busy.pop() if busy else None
    office.requests.clear()

    office.run("refresh", "--yes")

    first, second, *_ = [one.headers["cookie"] for one in office.requests if one.url.host == SITE]
    assert (first, second) == (COOKIE, "tenant.session.token=second; seen=1")


def test_the_cookies_of_others_are_not_taken() -> None:
    """ShownToItsSiteAlone: those of whoever checks my identity would sign in to far more."""
    cookies = [
        {"name": "a", "value": "1", "domain": ".example.invalid"},
        {"name": "b", "value": "2", "domain": "wiki.example.invalid"},
        {"name": "c", "value": "3", "domain": "id.example.invalid"},
        {"name": "d", "value": "4", "domain": ".other.invalid"},
        {"name": "e", "value": "5", "domain": "iki.example.invalid"},
        {"name": "f", "value": "", "domain": "wiki.example.invalid"},
        {"name": "g", "value": "7", "domain": "example.invalid"},
    ]

    assert cookies_for(cookies, WIKI) == "a=1; b=2"
