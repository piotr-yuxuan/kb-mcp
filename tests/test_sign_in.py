"""What Sign-in claims, by its interface."""

from __future__ import annotations

import sqlite3

import pytest

from kb_mcp.sign_in import SignInNeededError, SignIns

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
