"""Requests to whoever may be busy, the same way for a site and for a model's server."""

from __future__ import annotations

import logging
import ssl
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import TYPE_CHECKING, Any

import httpx
import truststore

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world.received import an_object

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

LOG = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(60, connect=10)
BUSY = frozenset({429, 502, 503, 504})
TRIES = 5
# Nobody is waited for longer than this at once, whatever they ask.
LONGEST_WAIT_S = 120
# More than any page or list was seen to hold; past it, what comes is not what was asked for.
MOST_RECEIVED_BYTES = 32 * 2**20
# One that sends a little at a time would else hold a run for ever.
LONGEST_ANSWER_S = 300


class UnreachableError(RefusedError):
    """A site or a server that gives no answer at all, however often it is asked."""


@dataclass(frozen=True, slots=True)
class Reply:
    """What was sent back, read to its end."""

    status: int
    headers: Mapping[str, str]
    body: bytes

    def read(self, what: str) -> dict[str, Any]:
        """Give the JSON object that it holds; a proxy may put a page of its own in its place."""
        return an_object(self.body, f"what came for {what}")


def opened(*, here: bool = False, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """Open a client that trusts whom this machine trusts; one of this machine goes by no proxy.

    It keeps no cookie: it asks several sites, and would show one what another had set.
    """
    return httpx.Client(
        cookies=CookieJar(DefaultCookiePolicy(allowed_domains=())),
        timeout=TIMEOUT,
        verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
        trust_env=not here,
        transport=transport,
    )


def patiently(
    client: httpx.Client,
    request: httpx.Request,
    wait: Callable[[float], None] = time.sleep,
    tries: int = TRIES,
    as_me: httpx.Auth | None = None,
) -> Reply:
    """Ask again while nobody answers, or a busy one does: after what it says, or longer each time.

    A redirect is never followed: whoever asked says where it may go. `as_me` is shown anew with
    each request.
    """
    for turn in range(1, tries + 1):
        asked = None
        try:
            reply = _ask(client, request, as_me)
        except httpx.DecodingError:
            message = "what came cannot be unpacked"
            raise RefusedError(message) from None
        except httpx.TransportError as error:
            # Its message may hold the address, with what stands in it: its kind is enough.
            why = type(error).__name__
        else:
            if reply.status not in BUSY:
                return reply
            why = f"HTTP {reply.status}"
            asked = _asked_to_wait(reply.headers.get("retry-after"))
        if turn < tries:
            pause = min(2.0**turn if asked is None else asked, LONGEST_WAIT_S)
            LOG.info("%s: asking again in %.0f s", why, pause)
            wait(pause)
    often = f", asked {tries} times" if tries > 1 else ""
    message = f"no answer from {request.url.host} ({why}{often})"
    raise UnreachableError(message)


def _ask(client: httpx.Client, request: httpx.Request, as_me: httpx.Auth | None) -> Reply:
    began = time.monotonic()
    answer = client.send(request, stream=True, auth=as_me, follow_redirects=False)
    try:
        body = bytearray()
        for some in answer.iter_bytes():
            body += some
            if len(body) > MOST_RECEIVED_BYTES:
                message = f"what came is longer than {MOST_RECEIVED_BYTES // 2**20} MiB"
                raise RefusedError(message)
            if time.monotonic() - began > LONGEST_ANSWER_S:
                message = f"what came was not whole after {LONGEST_ANSWER_S} s"
                raise RefusedError(message)
        return Reply(answer.status_code, answer.headers, bytes(body))
    finally:
        answer.close()


def _asked_to_wait(said: str | None) -> float | None:
    """Give the seconds that a Retry-After asks for, which are a number or a date."""
    if said is None:
        return None
    if said.strip().isascii() and said.strip().isdecimal():
        return float(said)
    try:
        return max((parsedate_to_datetime(said) - datetime.now(UTC)).total_seconds(), 0)
    except ValueError, TypeError:
        return None
