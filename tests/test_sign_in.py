"""What Sign-in claims, by its interface."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import httpx
import pytest

from kb_mcp.sign_in import SignInNeededError, SignIns
from kb_mcp.world.browser import proof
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
    """ShownToItsSiteAlone: another site is not given the credential of the first."""
    sign_ins = SignIns(kept, {})
    sign_ins.sign_in(WIKI, MINE)

    with pytest.raises(SignInNeededError):
        sign_ins.credential(OTHER)


def test_one_site_stops_alone(kept: sqlite3.Connection) -> None:
    """OneSiteStopsAlone: a site that no longer takes its credential is not read, the other is."""
    sign_ins = SignIns(kept, {})
    sign_ins.sign_in(WIKI, MINE)
    sign_ins.sign_in(OTHER, {"Cookie": "other"})

    sign_ins.expire(sign_ins.credential(WIKI))

    with pytest.raises(SignInNeededError, match="no longer takes my sign-in"):
        SignIns(kept, {}).credential(WIKI)
    assert sign_ins.credential(OTHER).headers == {"Cookie": "other"}


def test_lent_is_kept_nowhere(kept: sqlite3.Connection) -> None:
    """LentIsKeptNowhere: the next run has the credential of my sign-in, and not the lent one."""
    SignIns(kept, {}).sign_in(WIKI, MINE)

    assert SignIns(kept, {WIKI: LENT}).credential(WIKI).headers == LENT
    assert SignIns(kept, {}).credential(WIKI).headers == MINE


def test_renewed_lent_is_lent(kept: sqlite3.Connection) -> None:
    """RenewedLentIsLent: what the site gives in place of a lent credential is not kept."""
    sign_ins = SignIns(kept, {WIKI: LENT})

    sign_ins.renew(sign_ins.credential(WIKI), {"Authorization": "renewed"})

    assert sign_ins.credential(WIKI).headers == {"Authorization": "renewed"}
    with pytest.raises(SignInNeededError):
        SignIns(kept, {}).credential(WIKI)


def test_a_refused_loan_does_not_harm_my_sign_in(kept: sqlite3.Connection) -> None:
    """LentIsKeptNowhere: mine is set aside meanwhile, and serves again after."""
    SignIns(kept, {}).sign_in(WIKI, MINE)
    sign_ins = SignIns(kept, {WIKI: LENT})

    sign_ins.expire(sign_ins.credential(WIKI))

    with pytest.raises(SignInNeededError, match="refused the token that was lent"):
        sign_ins.credential(WIKI)
    assert SignIns(kept, {}).credential(WIKI).headers == MINE


def test_signing_out_removes_what_is_kept(kept: sqlite3.Connection) -> None:
    """OneSiteForEachCredential: one credential to a site, and none after I sign out."""
    sign_ins = SignIns(kept, {})
    sign_ins.sign_in(WIKI, MINE)
    sign_ins.sign_in(WIKI, {"Cookie": "newer"})
    assert sign_ins.credential(WIKI).headers == {"Cookie": "newer"}

    assert sign_ins.sign_out(WIKI)

    with pytest.raises(SignInNeededError):
        sign_ins.credential(WIKI)
    assert not sign_ins.sign_out(WIKI)


def test_a_credential_does_not_show_itself(kept: sqlite3.Connection) -> None:
    """The operational principle: no message, log or error holds it."""
    sign_ins = SignIns(kept, {WIKI: LENT})

    assert "lent'" not in repr(sign_ins.credential(WIKI))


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
    assert f"no longer takes my sign-in: run `kb-mcp sign-in https://{SITE}`" in said.aside


def test_a_renewed_cookie_serves_the_next_run(office: Office) -> None:
    """The action renew: a cookie that the site gives takes the place of the one before."""
    office.environ.clear()
    office.run("sign-in", SITE, "--yes")
    given = httpx.Response(
        200, json={"type": "known"}, headers={"Set-Cookie": "tenant.session.token=second; Path=/"}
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

    assert "I am not signed in to" in office.run("refresh", "--yes").aside
    assert office.run("read", "wiki:1").status == 0
    assert "No sign-in was kept" in office.run("sign-out", SITE, "--yes").aside


def test_the_cookies_of_others_are_not_taken() -> None:
    """ShownToItsSiteAlone: those of whoever checks my identity would sign in to far more."""
    cookies = [
        {"name": "a", "value": "1", "domain": ".example.invalid"},
        {"name": "b", "value": "2", "domain": "wiki.example.invalid"},
        {"name": "c", "value": "3", "domain": "id.example.invalid"},
        {"name": "d", "value": "4", "domain": ".other.invalid"},
        {"name": "e", "value": "5", "domain": "iki.example.invalid"},
        {"name": "f", "value": "", "domain": "wiki.example.invalid"},
    ]

    assert proof(cookies, WIKI) == "a=1; b=2"
