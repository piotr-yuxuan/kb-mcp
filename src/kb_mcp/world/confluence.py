"""Confluence: a scope is a space, and a document a page, a blog post or a folder."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from kb_mcp.copy import Document, Named, Part
from kb_mcp.shared.refused import RefusedError
from kb_mcp.world.html import markdown
from kb_mcp.world.http import understood
from kb_mcp.world.site import NotShownError

if TYPE_CHECKING:
    from kb_mcp.world.site import Site

KEY = re.compile(r"~?[A-Za-z0-9_-]+")
PAGE = re.compile(r"/wiki/spaces/[^/]+/(?:pages|blog/\d+/\d+/\d+)/(\d+)")
PLURALS = {"page": "pages", "blogpost": "blogposts", "folder": "folders"}
AT_ONCE = 250


class Confluence:
    """Reads the spaces of one site, under the name that I gave to this source."""

    kind = "confluence"
    made_by = "confluence 1"

    def __init__(self, name: str, site: Site) -> None:
        """Take the site, and the name that begins every ref."""
        self._name = name
        self._site = site
        self._listed: dict[str, dict[str, Any]] = {}
        self._names: dict[str, str] = {}

    @staticmethod
    def key(said: str) -> str:
        """Give the key of a space, in the only case that the site knows."""
        if not KEY.fullmatch(said):
            message = f"{said} is not the key of a space, such as ENG: see it in a page's address."
            raise RefusedError(message)
        return said if said.startswith("~") else said.upper()

    def list(self, key: str) -> dict[str, str]:
        """List a space whole: the revision of each document that it shows, by its ref."""
        with understood(f"the list of {key}"):
            return self._list(key)

    def _list(self, key: str) -> dict[str, str]:
        # Without a sign-in that holds, this site answers as to a stranger, with less and no error.
        if self._site.get("/wiki/rest/api/user/current").get("type") != "known":
            self._site.refuse()
        spaces = list(self._site.pages("/wiki/api/v2/spaces", keys=key))
        if not spaces:
            message = f"the site shows me no space {key}"
            raise NotShownError(message)
        space = f"/wiki/api/v2/spaces/{spaces[0]['id']}"
        # An archived page is still there; a list that does not ask for these leaves them out.
        for kind, status in (("page", "current,archived"), ("blogpost", "current")):
            entries = self._site.pages(f"{space}/{PLURALS[kind]}", limit=AT_ONCE, status=status)
            for entry in entries:
                self._listed[f"{self._name}:{entry['id']}"] = {**entry, "kind": kind, "key": key}
        self._add_folders(key)
        return {ref: _revision(entry) for ref, entry in self._listed.items() if entry["key"] == key}

    def fetch(self, ref: str) -> Document:
        """Read a document that the last list named."""
        listed = self._listed[ref]
        page = listed
        if listed["kind"] != "folder":
            page = self._site.get(
                f"/wiki/api/v2/{PLURALS[listed['kind']]}/{listed['id']}",
                **{"body-format": "view", "include-labels": "true"},
            )
        accounts = {page.get("authorId"), page.get("version", {}).get("authorId")} - {None}
        names = {account: self._name_of(account) for account in sorted(accounts)}
        said = {**page, "kind": listed["kind"], "key": listed["key"], "names": names}
        return self.make(ref, json.dumps({**said, "revision": _revision(listed)}).encode())

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the site sent for it."""
        with understood(ref):
            return self._make(ref, json.loads(received))

    def _make(self, ref: str, page: dict[str, Any]) -> Document:
        kind, number, version = page["kind"], page["id"], page.get("version", {})
        changed = version.get("createdAt") or page.get("createdAt")
        at = datetime.fromisoformat(changed) if changed else None
        named = tuple(
            Named(page["names"][account], f"atlassian:{account}", role)
            for account, role in (
                (page.get("authorId"), "author"),
                (version.get("authorId"), "editor"),
            )
            if account
        )
        text = markdown(page.get("body", {}).get("view", {}).get("value", ""), self._link)
        labels = page.get("labels", {}).get("results", [])
        above = page.get("parentId")
        return Document(
            ref=ref,
            title=page["title"],
            kind=kind,
            revision=page["revision"],
            parts=(Part(text, named[0] if named else None, at),),
            above=f"{self._name}:{above}" if above else None,
            address=f"{self._site.at}/wiki/spaces/{page['key']}/{PLURALS[kind]}/{number}",
            changed=at,
            facts=(
                ("status", page.get("status", "current")),
                *(("label", label["name"]) for label in labels),
            ),
            named=named,
            received=json.dumps(page).encode(),
            made_by=self.made_by,
        )

    def _add_folders(self, key: str) -> None:
        """List the folders above what was listed: a space names them nowhere itself."""
        waiting = [entry for entry in self._listed.values() if entry["key"] == key]
        while waiting:
            entry = waiting.pop()
            ref = f"{self._name}:{entry.get('parentId')}"
            if entry.get("parentType") == "folder" and ref not in self._listed:
                folder = self._site.get(f"/wiki/api/v2/folders/{entry['parentId']}")
                self._listed[ref] = {**folder, "kind": "folder", "key": key}
                waiting.append(self._listed[ref])

    def _name_of(self, account: str) -> str:
        if account not in self._names:
            found = self._site.get("/wiki/rest/api/user/bulk", accountId=account)["results"]
            self._names[account] = found[0]["displayName"] if found else account
        return self._names[account]

    def _link(self, address: str) -> str:
        """Write a link to a document of this source as its ref, and any other whole."""
        address = self._site.at + address if address.startswith("/") else address
        if not address.startswith(self._site.at + "/"):
            return address
        split = urlsplit(address)
        number = PAGE.match(split.path)
        old = parse_qs(split.query).get("pageId", [""])[0]
        if number or old.isdecimal():
            return f"{self._name}:{number[1] if number else old}"
        return address.partition("?")[0]


def _revision(entry: dict[str, Any]) -> str:
    """Give what changes when the document does; a move or a new title makes no new version."""
    said = (entry.get("version", {}).get("number"), entry.get("parentId"), entry.get("status"))
    return "/".join(map(str, (*said, entry["key"], entry["title"])))
