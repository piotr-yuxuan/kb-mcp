"""Jira: a scope is a project, and a document an issue with its comments."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from kb_mcp.copy import Document, Named, Part, Shown
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.world.html import markdown
from kb_mcp.world.http import UnansweredError, understood
from kb_mcp.world.site import MOST_PAGES

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator

    from kb_mcp.world.site import Site

KEY = re.compile(r"[A-Z][A-Z0-9_]+")
ISSUE_KEY = re.compile(r"[A-Z][A-Z0-9_]+-\d+")
BROWSED = "/browse/"
# The site gives fewer where it pleases; what it gives is counted, not what was asked for.
AT_ONCE = 1_000
# The fields that hold one thing with a name, and those that hold several.
ONE = {"type": "issuetype", "status": "status", "priority": "priority", "resolution": "resolution"}
SEVERAL = {"component": "components", "version": "fixVersions"}


class Jira:
    """Reads the projects of one site, under the name that I gave to this source."""

    kind = "jira"
    SUCH_AS = "the project OPS"
    made_by = "jira 1"

    def __init__(self, name: str, site: Site) -> None:
        """Take the site, and the name that begins every ref."""
        self._name = name
        self._site = site

    @staticmethod
    def key(said: str) -> str:
        """Give the key of a project, in the only case that the site knows."""
        if not KEY.fullmatch(said.upper()):
            message = f"{said} is not the key of a project, such as ENG: an issue's key begins so."
            raise RefusedError(message)
        return said.upper()

    def list(self, key: str, _: Collection[str] = ()) -> Shown:
        """List a project whole: when each issue was last changed, by its ref."""
        # A search answers a stranger with what a stranger may see, and an unknown project with
        # no word of which: these two say what is wrong.
        self._site.get("/rest/api/3/myself")
        self._site.get(f"/rest/api/3/project/{key}")
        with understood(f"the list of {key}"):
            shown = {self._ref(issue["key"]): _revision(issue) for issue in self._search(key)}
        # A sign-in that ended meanwhile would have made the list shorter, and in silence.
        self._site.get("/rest/api/3/myself")
        return Shown(shown)

    def _ref(self, key: str) -> str:
        """Give the ref of an issue from its key, or fail where it is none."""
        if not ISSUE_KEY.fullmatch(key):
            raise ValueError
        return f"{self._name}:{key}"

    def fetch(self, ref: str) -> Document:
        """Read an issue that the last list named, with all its comments."""
        path = f"/rest/api/3/issue/{ref.partition(':')[2]}"
        issue = self._site.get(path, expand="renderedFields")
        with understood(ref):
            comments = list(self._comments(f"{path}/comment"))
        return self.make(ref, json.dumps({"issue": issue, "comments": comments}).encode())

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the site sent for it."""
        with understood(ref):
            said = json.loads(received)
            return self._make(ref, said["issue"], said["comments"], received)

    def _make(
        self, ref: str, issue: dict[str, Any], comments: list[dict[str, Any]], received: bytes
    ) -> Document:
        fields = issue["fields"]
        author = _named(fields.get("reporter"), "author")
        others = (
            _named(fields.get("creator"), "creator"),
            _named(fields.get("assignee"), "assignee"),
        )
        parent = fields.get("parent")
        description = Part(
            self._text(issue["renderedFields"]["description"]),
            author,
            moments.read(fields["created"]),
        )
        parts = [
            Part(
                self._text(comment["renderedBody"]),
                _named(comment.get("author"), "commenter"),
                moments.read(comment["created"]),
            )
            for comment in comments
        ]
        return Document(
            ref=ref,
            title=f"{issue['key']} {fields['summary']}",
            kind="issue",
            revision=_revision(issue),
            parts=(description, *parts),
            above=self._ref(parent["key"]) if parent else None,
            address=f"{self._site.at}/browse/{issue['key']}",
            changed=moments.read(fields["updated"]),
            facts=tuple(self._facts(fields)),
            named=tuple(filter(None, (author, *others))),
            received=received,
            made_by=self.made_by,
        )

    def _search(self, key: str) -> Iterator[dict[str, Any]]:
        """Give every issue of a project; the site says no total, but whether there is more."""
        asked = {
            "jql": f'project = "{key}" ORDER BY key',
            "fields": "updated",
            "maxResults": AT_ONCE,
        }
        for _ in range(MOST_PAGES):
            page = self._site.get("/rest/api/3/search/jql", **asked)
            yield from page["issues"]
            following = page.get("nextPageToken")
            if page.get("isLast", not following):
                return
            asked["nextPageToken"] = following
        message = f"the list of {key} never ends"
        raise UnansweredError(message)

    def _comments(self, path: str) -> Iterator[dict[str, Any]]:
        """Give every comment, from where the last answer stopped, however few it gave."""
        came = 0
        while True:
            page = self._site.get(path, expand="renderedBody", startAt=came, maxResults=100)
            yield from page["comments"]
            came += len(page["comments"])
            if came >= page["total"] or not page["comments"]:
                return

    def _text(self, html: str | None) -> str:
        return markdown(html or "", self._link)

    def _link(self, address: str) -> str:
        """Write a link to an issue of this source as its ref, and any other whole."""
        address = self._site.at + address if address.startswith("/") else address
        path = address.removeprefix(self._site.at + BROWSED).partition("?")[0]
        return f"{self._name}:{path}" if ISSUE_KEY.fullmatch(path) else address

    def _facts(self, fields: dict[str, Any]) -> Iterator[tuple[str, str]]:
        for name, field in ONE.items():
            if fields.get(field):
                yield name, fields[field]["name"]
        for label in fields.get("labels", ()):
            yield "label", label
        for name, field in SEVERAL.items():
            for one in fields.get(field, ()):
                yield name, one["name"]
        for link in fields.get("issuelinks", ()):
            way = "inward" if "inwardIssue" in link else "outward"
            other = link[f"{way}Issue"]["key"]
            yield "link", f"{link['type'][way]} {self._name}:{other}"


def _revision(issue: dict[str, Any]) -> str:
    """Give what changes when the issue does: a comment on it is a change too."""
    return f"{issue['key']} {issue['fields']['updated']}"


def _named(person: dict[str, Any] | None, role: str) -> Named | None:
    if not person or not person.get("displayName"):
        return None
    return Named(person["displayName"], f"atlassian:{person['accountId']}", role)
