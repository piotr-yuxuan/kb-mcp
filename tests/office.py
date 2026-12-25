"""An invented office: a site, a model and a machine, which the program meets in place of mine."""

from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import httpx

from kb_mcp.command import Terminal, main
from kb_mcp.world.settings import Machine

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SITE = "office.example.invalid"
TOKEN = "lent-token-of-the-tests"  # noqa: S105 - invented, and good for nothing
EMAIL = "me@example.invalid"
# All that must be said and kept nowhere: the token as I give it, and as a request carries it.
SECRETS = (TOKEN, base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode())
MODEL_SERVER = "127.0.0.1:11434"
# What the invented model knows: words that mean the same lie on one axis.
MEANINGS = (
    {"invoice", "invoices", "bill", "bills", "facture"},
    {"keep", "kept", "retain", "retained", "retention", "archive"},
    {"rollback", "undo", "revert"},
    {"holiday", "leave", "vacation"},
    {"payout", "payment", "payments"},
)


@dataclass
class FakeSite:
    """A site that shows spaces and pages, as Confluence does, and nothing that is closed."""

    pages: dict[str, dict] = field(default_factory=dict)
    spaces: dict[str, str] = field(default_factory=lambda: {"ENG": "101", "HR": "102"})
    people: dict[str, str] = field(default_factory=lambda: {"acc-1": "Ada Example"})
    signed_in: bool = True
    fail: Callable[[str], httpx.Response | None] = lambda _: None
    page_size: int = 250

    def write(self, number: str, title: str, body: str, space: str = "ENG", **more: object) -> None:
        """Have somebody write a page, or write it anew."""
        known = self.pages.get(number)
        version = known["version"]["number"] + 1 if known else 1
        self.pages[number] = {
            "id": number,
            "title": title,
            "status": "current",
            "authorId": "acc-1",
            "parentId": None,
            "parentType": None,
            "kind": "pages",
            "space": space,
            "labels": [],
            "version": {
                "number": version,
                "createdAt": "2026-10-20T21:27:34.188Z",
                "authorId": "acc-1",
            },
            "body": body,
            **more,
        }

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one request as the site would."""
        split = urlsplit(str(request.url))
        asked = parse_qs(split.query)
        if (failure := self.fail(split.path)) is not None:
            return failure
        if not self.signed_in:
            # It answers a stranger, and says neither that he is one nor that he must sign in.
            return _object({"type": "anonymous"}) if "current" in split.path else _gone()
        for path, answer in (
            (r"/wiki/rest/api/user/current", lambda: _object({"type": "known"})),
            (r"/wiki/rest/api/user/bulk", lambda: self._people(asked["accountId"])),
            (r"/wiki/api/v2/spaces", lambda: self._spaces(asked["keys"])),
            (r"/wiki/api/v2/spaces/(\d+)/(\w+)", lambda *found: self._list(*found, asked)),
            (r"/wiki/api/v2/(pages|blogposts|folders)/(\d+)", self._one),
        ):
            if found := re.fullmatch(path, split.path):
                return answer(*found.groups())
        return _gone()

    def _people(self, accounts: list[str]) -> httpx.Response:
        known = [self.people[one] for one in accounts if one in self.people]
        return _results([{"displayName": name, "email": "x@example.invalid"} for name in known])

    def _spaces(self, keys: list[str]) -> httpx.Response:
        shown = [key for key in keys if key in self.spaces]
        return _results([{"id": self.spaces[key], "key": key} for key in shown])

    def _list(self, space: str, kind: str, asked: dict[str, list[str]]) -> httpx.Response:
        shown = [
            {name: value for name, value in page.items() if name not in {"body", "labels"}}
            for page in self.pages.values()
            if self.spaces.get(page["space"]) == space
            and page["kind"] == kind
            and page["status"] in asked["status"][0].split(",")
        ]
        start = int(asked.get("cursor", ["0"])[0])
        end = start + self.page_size
        links = {}
        if end < len(shown):
            path = f"/wiki/api/v2/spaces/{space}/{kind}"
            links = {"next": f"{path}?status={asked['status'][0]}&cursor={end}"}
        return _object({"results": shown[start:end], "_links": links})

    def _one(self, kind: str, number: str) -> httpx.Response:
        page = self.pages.get(number)
        if page is None or page["kind"] != kind:
            return _gone()
        labels = [{"name": name} for name in page["labels"]]
        body = {"view": {"value": page["body"]}}
        return _object({**page, "body": body, "labels": {"results": labels}})


@dataclass
class FakeModel:
    """A server that speaks as Ollama does, with a model that knows a few words."""

    elsewhere: str = ""
    up: bool = True
    texts: list[str] = field(default_factory=list)
    meaning: Callable[[str], list[float]] = field(default_factory=lambda: _meaning)
    digest: str = "ac6da0dfba84f3f1"

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one request as the server would."""
        if not self.up:
            message = "refused"
            raise httpx.ConnectError(message)
        if request.url.path == "/api/tags":
            model = {"name": "qwen3-embedding:0.6b", "digest": self.digest}
            if self.elsewhere:
                model["remote_host"] = self.elsewhere
            return httpx.Response(200, json={"models": [model]})
        texts = json.loads(request.content)["input"]
        self.texts.extend(texts)
        data = [{"index": at, "embedding": self.meaning(text)} for at, text in enumerate(texts)]
        return httpx.Response(200, content=json.dumps({"data": data}))


@dataclass
class Said:
    """What one command gave back."""

    status: int
    out: str
    aside: str


@dataclass
class Office:
    """The machine of the tests, with what stands around it."""

    home: Path
    site: FakeSite = field(default_factory=FakeSite)
    model: FakeModel = field(default_factory=FakeModel)
    environ: dict[str, str] = field(default_factory=dict)
    today: datetime = datetime(2026, 12, 1, 9, tzinfo=UTC)
    requests: list[httpx.Request] = field(default_factory=list)
    waited: list[float] = field(default_factory=list)

    @property
    def folder(self) -> Path:
        """Where the copy is kept."""
        return self.home / "copy"

    def lend(self) -> None:
        """Lend the program a token for its next runs."""
        self.environ |= {
            "KB_MCP_SITE": SITE,
            "KB_MCP_SITE_EMAIL": EMAIL,
            "KB_MCP_SITE_TOKEN": TOKEN,
        }

    def pass_days(self, days: int) -> None:
        """Let some days pass."""
        self.today += timedelta(days=days)

    def machine(self) -> Machine:
        """Give the machine that the program is started on."""
        return Machine(
            environ={"KB_MCP_DATA_DIR": str(self.folder), **self.environ},
            home=self.home,
            now=lambda: self.today,
            wait=self.waited.append,
            transport=httpx.MockTransport(self._answer),
        )

    def run(self, *said: str, typed: str = "") -> Said:
        """Type a command, and what it asks for."""
        out, aside = io.StringIO(), io.StringIO()
        status = main(said, self.machine(), Terminal(io.StringIO(typed), out, aside))
        return Said(status, out.getvalue(), aside.getvalue())

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.netloc.decode()
        if host == SITE:
            return self.site.answer(request)
        if host == MODEL_SERVER:
            return self.model.answer(request)
        message = f"nobody is at {host}"
        raise httpx.ConnectError(message)


def _meaning(text: str) -> list[float]:
    words = set(re.findall(r"\w+", text.casefold()))
    return [0.01, *(float(len(words & axis)) for axis in MEANINGS)]


def _object(said: dict) -> httpx.Response:
    # As the site writes it: a character is spelt out, also one that is not whole.
    return httpx.Response(200, content=json.dumps(said))


def _results(found: list[dict]) -> httpx.Response:
    return _object({"results": found, "_links": {}})


def _gone() -> httpx.Response:
    return httpx.Response(404, json={"message": "not found"})
