"""A site that is read as me: only ever asked, never written to."""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from threading import Lock
from typing import TYPE_CHECKING, Any, NoReturn
from urllib.parse import urlsplit

import httpx

from kb_mcp.copy import Mention
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import whole_name
from kb_mcp.world.http import patiently
from kb_mcp.world.received import understood

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator, Mapping

# More pages than this in one list is a list that never ends.
MOST_PAGES = 10_000
# What a site answers to somebody whom it does not know: a refusal, or the way to its door.
NOT_ME = frozenset({301, 302, 303, 307, 308, 401})
# What a site names me by, where it says who I am: a stranger is refused, or is told of no account.
ACCOUNT = "accountId"
ADDRESS = re.compile(r"https://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


class NotShownError(RefusedError):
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


def mention(account: Mapping[str, Any], role: str) -> Mention:
    """Name whoever has an account, which is the same in both products, or the app that has it."""
    return Mention(
        account["displayName"],
        whole_name("atlassian", account["accountId"]),
        role,
        program=account.get("accountType") == "app",
    )


class AsMe(httpx.Auth):
    """Has each request show my credential: its headers, or a refusal that says to sign in.

    `renew` hears of the headers that the site gives in their place, and `expire` of those that it
    takes no more.
    """

    def __init__(
        self,
        headers: Callable[[], Mapping[str, str]],
        renew: Callable[[Mapping[str, str]], None],
        expire: Callable[[Mapping[str, str]], None],
    ) -> None:
        """Take who gives the headers, and who hears of what becomes of them."""
        self.headers = headers
        self.expire = expire
        self._renew = renew
        self._renewing = Lock()

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        """Show a request with the headers, and keep the cookies that come, whatever comes else."""
        # Whoever asked may have to say later what was shown: by then there may be a new sign-in.
        request.extensions["shown"] = shown = self.headers()
        # As a browser sends them: a site may set a cookie whose letters are not all of ASCII.
        request.headers.encoding = "utf-8"
        for name, value in shown.items():
            request.headers[name] = value
        reply = yield request
        given = {one.name: one.value or "" for one in reply.cookies.jar}
        if reply.status_code in NOT_ME or not given:
            return
        # Several requests are answered at once, each with a cookie: none may undo another's.
        with self._renewing:
            headers = dict(self.headers())
            held, before = _cookies(headers), _cookies(shown)
            # Nor may they undo a new sign-in, by what came to the one before it.
            given = {one: given[one] for one in given if held.get(one) == before.get(one)}
            # A token of mine is no cookie: what a site adds to it is not needed.
            if held and held | given != held:
                said = "; ".join(f"{name}={value}" for name, value in (held | given).items())
                self._renew(headers | {"Cookie": said})


def _cookies(headers: Mapping[str, str]) -> dict[str, str]:
    return dict(one.split("=", 1) for one in headers.get("Cookie", "").split("; ") if one)


class Site:
    """One site, asked with what proves who I am, which goes to it and nowhere else."""

    def __init__(
        self,
        address: str,
        client: httpx.Client,
        as_me: AsMe,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take its address, a client to ask it with, and what proves to it that it is me."""
        self.address = address
        self._client = client
        self._as_me = as_me
        self._wait = wait

    def get(self, path: str, **asked: str | int) -> dict[str, Any]:
        """Ask the site for one thing, and give the object that it answers with."""
        return self._ask(path, asked)[0]

    def _ask(
        self, path: str, asked: Mapping[str, str | int]
    ) -> tuple[dict[str, Any], Mapping[str, str]]:
        """Give what the site answers, and the headers that proved to it that it was me."""
        url = self.address + path
        try:
            elsewhere = urlsplit(url).netloc != urlsplit(self.address).netloc
            request = self._client.build_request(
                "GET", url, params=asked or None, headers={"Accept": "application/json"}
            )
        except ValueError, httpx.InvalidURL:
            elsewhere = True
        if elsewhere:
            message = (
                f"{self.address} pointed elsewhere for a part of its answer, which is not followed"
            )
            raise RefusedError(message)
        reply = patiently(self._client, request, self._wait, as_me=self._as_me)
        where = urlsplit(url).path
        shown = request.extensions["shown"]
        if reply.status in NOT_ME:
            self._refuse(shown)
        if reply.status in {403, 404}:
            message = f"the site does not show you {where} (HTTP {reply.status})"
            raise NotShownError(message)
        if reply.status != 200:  # noqa: PLR2004
            message = f"HTTP {reply.status} for {where}"
            raise RefusedError(message)
        return reply.read(where), shown

    @contextmanager
    def knowing_me(self, who_i_am: str) -> Iterator[None]:
        """List something only if the site knows me both before it and after it.

        `who_i_am` is the path at which it says so.
        It lists less to a stranger, and with no error: also to me, once a sign-in has ended.
        """
        self._be_known(who_i_am)
        yield
        self._be_known(who_i_am)

    def _be_known(self, who_i_am: str) -> None:
        try:
            found, shown = self._ask(who_i_am, {})
        except NotShownError as error:
            # A site was seen to answer so once a sign-in had ended. It may mean an account without
            # access too, so no sign-in is given up for it.
            message = (
                f"{error}, which would say who you are. Your sign-in may have ended: run"
                f" `kb-mcp sign-in {self.address}`, or check the token that you lent, then refresh"
                " again. If it says the same then, your account may not use this part of the site"
            )
            raise RefusedError(message) from None
        if not found.get(ACCOUNT):
            self._refuse(shown)

    def whole(self, address: str) -> str:
        """Give an address whole: one that begins with a slash leads to this site."""
        return self.address + address if address.startswith("/") else address

    def _refuse(self, shown: Mapping[str, str]) -> NoReturn:
        """Take note that the site does not know me by these any more, and say what I must do."""
        self._as_me.expire(shown)
        self._as_me.headers()
        message = (
            f"{self.address} stopped taking your sign-in, and has a new one since: refresh again"
        )
        raise RefusedError(message)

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
        raise RefusedError(message)
