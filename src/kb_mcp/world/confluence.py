"""Confluence: a scope is a space, and a document a page, a blog post or a folder."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from kb_mcp.copy import Document, Part, Shown
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import parted, whole_name
from kb_mcp.world.html import markdown
from kb_mcp.world.received import understood
from kb_mcp.world.site import NotShownError, mention

if TYPE_CHECKING:
    from collections.abc import Collection

    from kb_mcp.world.site import Site

KEY = re.compile(r"~?[A-Za-z0-9_-]+")
PAGE = re.compile(r"/wiki/spaces/[^/]+/(?:pages|folder|blog/\d+/\d+/\d+)/(\d+)")
PLURALS = {"page": "pages", "blogpost": "blogposts", "folder": "folders"}
PER_PAGE = 250


class Confluence:
    """Reads the spaces of one site, under the name that I gave to this source."""

    kind = "confluence"
    SUCH_AS = "the space ENG"
    WHO_I_AM = "/wiki/rest/api/user/current"
    made_by = "confluence 3"

    def __init__(self, name: str, site: Site) -> None:
        """Take the site, and the name that begins every ref."""
        self._name = name
        self._site = site
        self._listed: dict[str, dict[str, Any]] = {}
        self._persons: dict[str, dict[str, Any]] = {}

    @staticmethod
    def key(said: str) -> str:
        """Give the key of a space, in the only case that the site knows."""
        if not KEY.fullmatch(said):
            message = f"{said} is not the key of a space, such as ENG: see it in a page's address."
            raise RefusedError(message)
        return said if said.startswith("~") else said.upper()

    def list(self, key: str, held: Collection[str]) -> Shown:
        """List a space whole: the revision of each document that it shows, by its ref."""
        with understood(f"the list of {key}"), self._site.knowing_me(self.WHO_I_AM):
            spaces = list(self._site.pages("/wiki/api/v2/spaces", keys=key))
            if not spaces:
                message = f"the site shows you no space {key}"
                raise NotShownError(message)
            self._list(key, spaces[0]["id"])
            self._add_folders(key, spaces[0]["id"], held)
        return Shown(
            {ref: _revision(entry) for ref, entry in self._listed.items() if entry["key"] == key}
        )

    def _list(self, key: str, number: str) -> None:
        space = f"/wiki/api/v2/spaces/{number}"
        # An archived page is still there; a list that does not ask for these leaves them out.
        for kind, status in (("page", "current,archived"), ("blogpost", "current")):
            entries = self._site.pages(f"{space}/{PLURALS[kind]}", limit=PER_PAGE, status=status)
            for entry in entries:
                self._listed[self._ref(entry["id"])] = {**entry, "kind": kind, "key": key}

    def _ref(self, number: str) -> str:
        """Give the ref of a document from its number, or fail where it is none."""
        return whole_name(self._name, str(int(number)))

    def fetch(self, ref: str) -> Document:
        """Read a document that the last list named."""
        with understood(ref):
            return self._fetch(ref, self._listed[ref])

    def _fetch(self, ref: str, listed: dict[str, Any]) -> Document:
        page = listed
        if listed["kind"] != "folder":
            page = self._site.get(
                f"/wiki/api/v2/{PLURALS[listed['kind']]}/{listed['id']}",
                **{"body-format": "view", "include-labels": "true"},
            )
        accounts = {page.get("authorId"), page.get("version", {}).get("authorId")} - {None}
        persons = {account: self._person(account) for account in sorted(accounts)}
        said = {**page, "kind": listed["kind"], "key": listed["key"], "persons": persons}
        return self.make(ref, json.dumps({**said, "revision": _revision(listed)}).encode())

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the site sent for it."""
        with understood(ref):
            return self._make(ref, json.loads(received))

    def _make(self, ref: str, page: dict[str, Any]) -> Document:
        version = page.get("version", {})
        changed = version.get("createdAt") or page.get("createdAt")
        at = moments.read(changed)
        # A page that was kept before its accounts were has their names alone: it is not read again.
        known = page.get("persons") or {
            account: {"accountId": account, "displayName": name}
            for account, name in page.get("names", {}).items()
        }
        mentions = tuple(
            mention(known[account], role)
            for account, role in (
                (page.get("authorId"), "author"),
                (version.get("authorId"), "editor"),
            )
            if account
        )
        # A page that somebody else has edited since is by several, and the site says no more.
        alone = mentions[0] if len({one.identity for one in mentions}) == 1 else None
        text = markdown(page.get("body", {}).get("view", {}).get("value", ""), self._link)
        labels = page.get("labels", {}).get("results", [])
        above = page.get("parentId")
        return Document(
            ref=ref,
            title=page["title"],
            kind=page["kind"],
            revision=page["revision"],
            parts=(Part(text, alone, at if alone else None),),
            above=self._ref(above) if above else None,
            address=self._site.address + _place(page),
            dated=at,
            facts=(
                *(
                    [("status", page["status"])]
                    if page.get("status", "current") != "current"
                    else []
                ),
                *(("label", label["name"]) for label in labels),
            ),
            mentions=mentions,
            received=json.dumps(page).encode(),
            made_by=self.made_by,
        )

    def _add_folders(self, key: str, space: str, held: Collection[str]) -> None:
        """List the folders above what was listed, and those held that nothing stands in now.

        A space names its folders nowhere itself.
        """
        waiting = [
            self._ref(entry["parentId"])
            for entry in self._listed.values()
            if entry["key"] == key and entry.get("parentType") == "folder"
        ]
        waiting.extend(held)
        while waiting:
            ref = waiting.pop()
            if ref in self._listed:
                continue
            try:
                folder = self._site.get(f"/wiki/api/v2/folders/{parted(ref)[1]}")
            except NotShownError:
                continue
            here = folder.get("spaceId", space) == space
            if folder.get("status", "current") != "current" or not here:
                continue
            self._listed[ref] = {**folder, "kind": "folder", "key": key}
            if folder.get("parentType") == "folder":
                waiting.append(self._ref(folder["parentId"]))

    def _person(self, account: str) -> dict[str, Any]:
        """Give an account as Jira writes one: by its number, where the site gives no name."""
        if account not in self._persons:
            found = self._site.get("/wiki/rest/api/user/bulk", accountId=account)["results"]
            told = found[0] if found else {"displayName": account}
            self._persons[account] = {
                "accountId": account,
                "displayName": told["displayName"],
                "accountType": told.get("accountType"),
            }
        return self._persons[account]

    def _link(self, address: str) -> str:
        """Write a link to a document of this source as its ref, and any other whole."""
        address = self._site.whole(address)
        if not address.startswith(self._site.address + "/"):
            return address
        split = urlsplit(address)
        number = PAGE.match(split.path)
        old = parse_qs(split.query).get("pageId", [""])[0]
        if number or old.isdecimal():
            return self._ref(number[1] if number else old)
        return address.partition("?")[0]


def _place(page: dict[str, Any]) -> str:
    """Give where on its site somebody opens a document; that of a folder, the site never says."""
    # What follows the number is the title, which changes.
    said = PAGE.match("/wiki" + page.get("_links", {}).get("webui", ""))
    where = "folder" if page["kind"] == "folder" else "pages"
    return said[0] if said else f"/wiki/spaces/{page['key']}/{where}/{int(page['id'])}"


def _revision(entry: dict[str, Any]) -> str:
    """Give what changes when the document does; a move or a new title makes no new version."""
    said = (entry.get("version", {}).get("number"), entry.get("parentId"), entry.get("status"))
    return json.dumps((*said, entry["key"], entry["title"]))
