"""An invented office: a site, a model and a machine, which the program meets in place of mine."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp.client import Client

from kb_mcp import server
from kb_mcp.command import Terminal, main
from kb_mcp.syncs import opened
from kb_mcp.world.settings import Machine, load

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

    from mcp.types import CallToolResult

    from kb_mcp.syncs import Run

SITE = "office.example.invalid"
TOKEN = "lent-token-of-the-tests"  # noqa: S105 - invented, and good for nothing
EMAIL = "me@example.invalid"
# All that must be said and kept nowhere: the token as I give it, and as a request carries it.
SECRETS = (TOKEN, base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode())
COOKIE = "tenant.session.token=first-cookie-of-the-tests; seen=1"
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
    projects: dict[str, dict[str, dict]] = field(default_factory=dict)
    people: dict[str, str] = field(default_factory=lambda: {"acc-1": "Ada Example"})
    signed_in: bool = True
    fail: Callable[[str], httpx.Response | None] = lambda _: None
    adds: Callable[[str], dict[str, str]] = lambda _: {}
    page_size: int = 250
    # Those of its accounts that are of a program.
    apps: set[str] = field(default_factory=set)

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
                "authorId": more.get("authorId", "acc-1"),
            },
            "body": body,
            **more,
        }

    def raise_issue(self, key: str, summary: str, body: str = "", **more: object) -> None:
        """Have somebody raise an issue, with its comments if any."""
        comments = more.pop("comments", [])
        self.projects.setdefault(key.partition("-")[0], {})[key] = {
            "key": key,
            "fields": {
                "summary": summary,
                "created": "2026-10-01T09:00:00.000+0200",
                "updated": f"2026-10-02T09:00:{len(comments):02}.000+0200",
                "status": {"name": "To do"},
                "issuetype": {"name": "Bug"},
                "priority": None,
                "labels": [],
                "reporter": self.account("acc-1"),
                "assignee": None,
                "parent": None,
                "issuelinks": [],
                **more,
            },
            "renderedFields": {"description": body},
            "comments": comments,
        }

    def account(self, number: str) -> dict[str, str]:
        """Give a person, or a program, as Jira writes one."""
        of = "app" if number in self.apps else "atlassian"
        return {"accountId": number, "displayName": self.people[number], "accountType": of}

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one request as the site would."""
        if request.method != "GET":
            # It holds what people wrote: nobody but they may change it.
            return httpx.Response(405)
        split = urlsplit(str(request.url))
        asked = parse_qs(split.query)
        if (failure := self.fail(split.path)) is not None:
            return failure
        if not self.signed_in:
            # It answers a stranger, and says neither that he is one nor that he must sign in.
            if split.path == "/rest/api/3/myself":
                return httpx.Response(401)
            return _object({"type": "anonymous"}) if "current" in split.path else _gone()
        for path, answer in (
            (
                r"/wiki/rest/api/user/current",
                lambda: _object({"type": "known", "accountId": "acc-1"}),
            ),
            (r"/wiki/rest/api/user/bulk", lambda: self._people(asked["accountId"])),
            (r"/wiki/api/v2/spaces", lambda: self._spaces(asked["keys"])),
            (r"/wiki/api/v2/spaces/(\d+)/(\w+)", lambda *found: self._list(*found, asked)),
            (r"/wiki/api/v2/(pages|blogposts|folders)/(\d+)", self._one),
            (r"/rest/api/3/myself", lambda: _object({"accountId": "acc-1"})),
            (r"/rest/api/3/project/(\w+)", self._project),
            (r"/rest/api/3/search/jql", lambda: self._search(asked)),
            (r"/rest/api/3/issue/([\w-]+)", self._issue),
            (r"/rest/api/3/issue/([\w-]+)/comment", lambda key: self._comments(key, asked)),
        ):
            if found := re.fullmatch(path, split.path):
                return answer(*found.groups())
        return _gone()

    def _project(self, key: str) -> httpx.Response:
        return _object({"key": key}) if key in self.projects else _gone()

    def _search(self, asked: dict[str, list[str]]) -> httpx.Response:
        issues = list(self.projects[re.search(r'"(\w+)"', asked["jql"][0])[1]].values())
        start = int(asked.get("nextPageToken", ["0"])[0])
        end = start + min(self.page_size, int(asked["maxResults"][0]))
        shown = [
            {"key": one["key"], "fields": {"updated": one["fields"]["updated"]}}
            for one in issues[start:end]
        ]
        more = {"nextPageToken": str(end)} if end < len(issues) else {}
        return _object({"issues": shown, "isLast": not more, **more})

    def _issue(self, key: str) -> httpx.Response:
        found = self.projects.get(key.partition("-")[0], {}).get(key)
        return _object(found) if found else _gone()

    def _comments(self, key: str, asked: dict[str, list[str]]) -> httpx.Response:
        comments = self.projects[key.partition("-")[0]][key]["comments"]
        start = int(asked["startAt"][0])
        # The site gives fewer than it is asked for, and says no word of it.
        shown = comments[start : start + min(self.page_size, 2)]
        return _object({"startAt": start, "total": len(comments), "comments": shown})

    def _people(self, accounts: list[str]) -> httpx.Response:
        known = [self.account(one) for one in accounts if one in self.people]
        return _results([one | {"email": "x@example.invalid"} for one in known])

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
        said = {**page, "body": body, "labels": {"results": labels}}
        # The site says where a page or a post is read, and not where a folder is.
        where = {"pages": "pages", "blogposts": "blog/2026/10/20"}.get(kind)
        shown = where and {"webui": f"/spaces/{page['space']}/{where}/{number}/Some+title"}
        return _object({**said, "spaceId": self.spaces[page["space"]], "_links": shown or {}})


@dataclass
class FakeModel:
    """A server that speaks as Ollama does, with a model that knows a few words."""

    elsewhere: str = ""
    up: bool = True
    texts: list[str] = field(default_factory=list)
    meaning: Callable[[str], list[float]] = field(default_factory=lambda: _meaning)
    digest: str = "ac6da0dfba84f3f1"
    list_status: int = 200
    refuses: str = "no text holds these words"

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one request as the server would."""
        if not self.up:
            message = "refused"
            raise httpx.ConnectError(message)
        if request.url.path == "/api/tags":
            model = {"name": "qwen3-embedding:0.6b", "digest": self.digest}
            if self.elsewhere:
                model["remote_host"] = self.elsewhere
            return httpx.Response(self.list_status, json={"models": [model]})
        texts = json.loads(request.content)["input"]
        if any(self.refuses in text for text in texts):
            return httpx.Response(500, json={"error": "failed to encode response"})
        self.texts.extend(texts)
        data = [{"index": at, "embedding": self.meaning(text)} for at, text in enumerate(texts)]
        # No server has promised to give them in the order in which they were asked for.
        data.reverse()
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
    others: dict[str, FakeSite] = field(default_factory=dict)
    model: FakeModel = field(default_factory=FakeModel)
    environ: dict[str, str] = field(default_factory=dict)
    today: datetime = datetime(2026, 12, 1, 9, tzinfo=UTC)
    requests: list[httpx.Request] = field(default_factory=list)
    waited: list[float] = field(default_factory=list)
    ticks: Iterator[float] = field(default_factory=lambda: count(0, 0.25))
    browser: Callable[[str], dict[str, str]] = field(default=lambda _: {"Cookie": COOKIE})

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

    def on_disk(self, words: str) -> list[str]:
        """Name the files of the copy in whose bytes these words stand, whether read or not."""
        return [one.name for one in self.folder.iterdir() if words.encode() in one.read_bytes()]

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
            clock=lambda: next(self.ticks),
            transport=httpx.MockTransport(self._answer),
            browser=self.browser,
        )

    def opened(self) -> AbstractContextManager[Run]:
        """Open what a run works on, for whoever looks at one concept of it."""
        machine = self.machine()
        return opened(machine, load(machine), frozenset(), lambda _: None)

    def run(self, *said: str, typed: str = "") -> Said:
        """Type a command, and what it asks for."""
        out, aside = io.StringIO(), io.StringIO()
        status = main(said, self.machine(), Terminal(io.StringIO(typed), out, aside))
        return Said(status, out.getvalue(), aside.getvalue())

    def call(self, tool: str, **asked: object) -> CallToolResult:
        """Call one tool of the server, as an agent does."""

        async def called() -> CallToolResult:
            with self.opened() as run:
                async with Client(server.made(run)) as client:
                    return await client.call_tool(tool, asked)

        return asyncio.run(called())

    def _answer(self, request: httpx.Request) -> httpx.Response:
        # A request that is sent again is the same one, with what it shows by then.
        self.requests.append(
            httpx.Request(request.method, request.url, headers=request.headers.raw)
        )
        host = request.url.netloc.decode()
        if site := {SITE: self.site, **self.others}.get(host):
            answer = site.answer(request)
            added = httpx.Headers(site.adds(request.url.path))
            answer.headers = httpx.Headers([*answer.headers.raw, *added.raw])
            return answer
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
