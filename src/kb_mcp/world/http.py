"""Requests to a server that may be busy, the same way for a site and for a model."""

from __future__ import annotations

import json
import logging
import ssl
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any

import httpx
import truststore

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

LOG = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(60, connect=10)
BUSY = frozenset({429, 502, 503, 504})
TRIES = 5
# No server is waited for longer than this at once, whatever it asks.
LONGEST_WAIT_S = 120
# More than any page or list was seen to hold; past it, what comes is not what was asked for.
MOST_BYTES = 32 * 2**20
# A server that sends a little at a time would else hold a run for ever.
LONGEST_ANSWER_S = 300


class UnansweredError(RefusedError):
    """A server that gave no answer of use, said without the words that it sent."""


class UnreachableError(UnansweredError):
    """A server that gives no answer at all, however often it is asked."""


@dataclass(frozen=True, slots=True)
class Reply:
    """What a server sent back, read to its end."""

    status: int
    headers: Mapping[str, str]
    body: bytes

    def read(self, what: str) -> dict[str, Any]:
        """Give the JSON object that it holds; a proxy may put a page of its own in its place."""
        try:
            found = json.loads(self.body)
        except ValueError, RecursionError:
            found = None
        if not isinstance(found, dict):
            message = f"what came for {what} is not the JSON that I expect"
            raise UnansweredError(message)
        return found


def client(*, here: bool = False, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """Open a client that trusts whom this machine trusts; one of this machine goes by no proxy."""
    trusted = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return httpx.Client(timeout=TIMEOUT, verify=trusted, trust_env=not here, transport=transport)


@contextmanager
def understood(what: str) -> Iterator[None]:
    """Refuse an answer that has not the shape I know, by the name of a field and no value."""
    try:
        yield
    except KeyError as error:
        message = f"what came for {what} has no field {error}"
        raise UnansweredError(message) from None
    except (TypeError, ValueError, IndexError, AttributeError) as error:
        message = f"what came for {what} has not the shape that I know ({type(error).__name__})"
        raise UnansweredError(message) from None


def patiently(
    asking: httpx.Client,
    request: httpx.Request,
    wait: Callable[[float], None] = time.sleep,
    tries: int = TRIES,
    proof: httpx.Auth | None = None,
) -> Reply:
    """Ask again while a server is busy or out of reach: as long as it says, or longer each time.

    A redirect is never followed: whoever asked says where it may go. `proof` is shown anew with
    each request.
    """
    for turn in range(1, tries + 1):
        asked = None
        try:
            reply = _ask(asking, request, proof)
        except httpx.DecodingError:
            message = "what came cannot be unpacked"
            raise UnansweredError(message) from None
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


def _ask(asking: httpx.Client, request: httpx.Request, proof: httpx.Auth | None) -> Reply:
    began = time.monotonic()
    answer = asking.send(request, stream=True, auth=proof, follow_redirects=False)
    try:
        body = bytearray()
        for some in answer.iter_bytes():
            body += some
            if len(body) > MOST_BYTES:
                message = f"what came is longer than {MOST_BYTES // 2**20} MiB"
                raise UnansweredError(message)
            if time.monotonic() - began > LONGEST_ANSWER_S:
                message = f"what came was not whole after {LONGEST_ANSWER_S} s"
                raise UnansweredError(message)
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
