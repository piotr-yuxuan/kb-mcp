"""Sign-in: each site is read as me, and what proves that it is me is shown to that site alone.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping

TABLES = """
CREATE TABLE IF NOT EXISTS sign_in_credential (
    site TEXT PRIMARY KEY, headers TEXT NOT NULL, refused INTEGER NOT NULL
) STRICT;
"""


class SignInNeededError(RefusedError):
    """A site cannot be read until I sign in to it."""


@dataclass(frozen=True, slots=True)
class Credential:
    """What proves to one site that it is me: the headers of a request to it."""

    site: str
    headers: Mapping[str, str] = field(repr=False)


class SignIns:
    """The credentials that sites gave me, kept in a database, and those lent for this run."""

    def __init__(self, kept: sqlite3.Connection, lent: Mapping[str, Mapping[str, str]]) -> None:
        """Take the database, which the caller opens, and what I lend, by site."""
        self._kept = kept
        self._lent = dict(lent)
        self._lent_refused: set[str] = set()
        kept.executescript(TABLES)

    def sign_in(self, site: str, headers: Mapping[str, str]) -> None:
        """Keep the credential that a site gave me in my browser."""
        self._kept.execute(
            "INSERT OR REPLACE INTO sign_in_credential VALUES (?, ?, 0)",
            (site, _written(headers)),
        )

    def credential(self, site: str) -> Credential:
        """Give what a request to this site shows: what I lent, else what is kept."""
        if site in self._lent and site not in self._lent_refused:
            return Credential(site, self._lent[site])
        if site in self._lent:
            message = (
                f"{site} refused the token that was lent for this run: check it, and its email."
            )
            raise SignInNeededError(message)
        row = self._kept.execute(
            "SELECT headers, refused FROM sign_in_credential WHERE site = ?", (site,)
        ).fetchone()
        if row is None:
            message = (
                f"You are not signed in to {site}: run `kb-mcp sign-in {site}`, or lend a token for"
                " this run with KB_MCP_SITE, KB_MCP_SITE_EMAIL and KB_MCP_SITE_TOKEN."
            )
            raise SignInNeededError(message)
        if row[1]:
            message = f"{site} no longer takes your sign-in: run `kb-mcp sign-in {site}`."
            raise SignInNeededError(message)
        return Credential(site, json.loads(row[0]))

    def renew(self, site: str, headers: Mapping[str, str]) -> None:
        """Take the new credential that a site gave, in the place of the last."""
        if site in self._lent:
            self._lent[site] = headers
        else:
            self.sign_in(site, headers)

    def expire(self, site: str, headers: Mapping[str, str]) -> None:
        """Take note that a site no longer takes the credential that a request showed it.

        One that has come in its place meanwhile, such as from a new sign-in, is not refused.
        """
        if self._lent.get(site) == headers:
            self._lent_refused.add(site)
        else:
            self._kept.execute(
                "UPDATE sign_in_credential SET refused = 1 WHERE site = ? AND headers = ?",
                (site, _written(headers)),
            )

    def sign_out(self, site: str) -> bool:
        """Remove the credential that is kept, and say whether there was one; my browser stays."""
        gone = self._kept.execute("DELETE FROM sign_in_credential WHERE site = ?", (site,))
        return gone.rowcount > 0


def _written(headers: Mapping[str, str]) -> str:
    return json.dumps(dict(headers))
