"""A site that is read as me: only ever asked, never written to."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world.http import UnansweredError, patiently, understood

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    import httpx

# More pages than this in one list is a list that never ends.
MOST_PAGES = 10_000
ADDRESS = re.compile(r"https://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


class NotShownError(UnansweredError):
    """The site shows this to nobody, or not to me: it does not say which."""


def address(said: str) -> str:
    """Give the address of a site from what I typed, such as example.atlassian.net."""
    found = "https://" + said.strip().lower().removeprefix("https://").rstrip("/")
    if not ADDRESS.fullmatch(found):
        message = (
            f"{said} is not the address of a site: give its name, such as example.atlassian.net."
        )
        raise RefusedError(message)
    return found


@dataclass(frozen=True, slots=True)
class Proof:
    """What proves to a site that it is me: its headers, or a refusal that says to sign in.

    `renew` hears of the headers that the site gives in their place, and `expire` that it takes
    them no more.
    """

    headers: Callable[[], Mapping[str, str]]
    renew: Callable[[Mapping[str, str]], None]
    expire: Callable[[], None]


class Site:
    """One site, asked with the headers that prove who I am, which go to it and nowhere else."""

    def __init__(
        self,
        at: str,
        client: httpx.Client,
        proof: Proof,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take its address, a client to ask it with, and what proves to it that it is me."""
        self.at = at
        self._client = client
        self._proof = proof
        self._renewing = Lock()
        self._wait = wait

    def get(self, path: str, **asked: str | int) -> dict[str, Any]:
        """Ask the site for one thing, and give the object that it answers with."""
        url = self.at + path
        if urlsplit(url).netloc != urlsplit(self.at).netloc:
            message = f"{self.at} sent me elsewhere for a part of its answer, and I did not go"
            raise UnansweredError(message)
        headers = {**self._proof.headers(), "Accept": "application/json"}
        request = self._client.build_request("GET", url, params=asked or None, headers=headers)
        reply = patiently(self._client, request, self._wait)
        where = urlsplit(url).path
        if reply.status in {301, 302, 303, 307, 308, 401}:
            self.refuse()
        if reply.cookies:
            self._renew(reply.cookies)
        if reply.status in {403, 404}:
            message = f"the site does not show me {where} (HTTP {reply.status})"
            raise NotShownError(message)
        if reply.status != 200:  # noqa: PLR2004
            message = f"HTTP {reply.status} for {where}"
            raise UnansweredError(message)
        return reply.read(where)

    def _renew(self, cookies: Mapping[str, str]) -> None:
        """Take the cookies that the site gave in the place of others, or the sign-in ends early."""
        with self._renewing:
            headers = dict(self._proof.headers())
            held = dict(one.split("=", 1) for one in headers.get("Cookie", "").split("; ") if one)
            # A token of mine is no cookie: what a site adds to it is not needed.
            if held and held | cookies != held:
                said = "; ".join(f"{name}={value}" for name, value in (held | cookies).items())
                self._proof.renew(headers | {"Cookie": said})

    def refuse(self) -> None:
        """Take note that the site does not know me any more, and say what I must do."""
        self._proof.expire()
        self._proof.headers()
        message = f"{self.at} does not take my sign-in"
        raise UnansweredError(message)

    def pages(self, path: str, **asked: str | int) -> Iterator[dict[str, Any]]:
        """Give each result of a list, whose every page says where the next one is."""
        for _ in range(MOST_PAGES):
            page = self.get(path, **asked)
            with understood(path.partition("?")[0]):
                following = page.get("_links", {}).get("next")
                results = [dict(result) for result in page["results"]]
            yield from results
            if not following:
                return
            # The address of the next page is whole: anything added to it would lose its place.
            path, asked = following, {}
        message = f"the list at {path.partition('?')[0]} never ends"
        raise UnansweredError(message)
