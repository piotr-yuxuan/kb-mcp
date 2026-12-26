#!/usr/bin/env python3
"""Bring what kb-mcp 0.1 downloaded into the copy of this version, so that no site sends it again.

    uv run scripts/bring_old_copy.py ~/kb-mcp

It is run once, from a clone, after `kb-mcp follow` and before `kb-mcp refresh`, as
docs/how-to/leave-the-old-program.md says; then it can leave the repository, with its test. The old
folder is only read. This version's own readers read it, by a stand-in that answers as the site did:
so nothing here knows how a document is made.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx

from kb_mcp.copy import OvertakenError
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import parted
from kb_mcp.syncs import opened, refreshing
from kb_mcp.world import sources
from kb_mcp.world.settings import Machine, load
from kb_mcp.world.site import AsMe, NotShownError, Site

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence
    from datetime import datetime

    from kb_mcp.copy import Age
    from kb_mcp.syncs import Run

PAGES = ("pages", "blogposts")
# What a list of a space says of each page, by which this version knows whether it has changed.
LISTED = ("id", "title", "status", "spaceId", "version")
SAID_EACH = 1_000


class OldFiles:
    """The answers of one site, as the old program kept them: `raw/SOURCE/KIND/ID/REVISION/`.

    Of each page and issue the newest revision counts. A file that cannot be understood is named in
    `damaged`, and the site is asked for that document at the next refresh.
    """

    def __init__(self, raw: Path, address: str) -> None:
        """Look through the files for what came from the site at this address."""
        self.folders: dict[str, Path] = {}
        self.damaged: list[Path] = []
        self.others: set[str] = set()
        self._people: dict[str, dict[str, Any]] = {}
        self._listed: dict[str, dict[str, dict[str, Any]]] = {kind: {} for kind in PAGES}
        for kind in PAGES:
            for folder in _newest(raw, kind):
                with self._noting(path := folder / "view.json"):
                    page = json.loads(path.read_bytes())
                    if self._came_from(address, page["_links"]["base"]):
                        entry = {name: page[name] for name in LISTED}
                        entry |= {name: page.get(name) for name in ("parentId", "parentType")}
                        self._listed[kind][page["id"]] = entry
                        self.folders[page["id"]] = folder
        self._updated: dict[str, str] = {}
        for folder in _newest(raw, "issues"):
            with self._noting(path := folder / "issue.json"):
                issue = json.loads(path.read_bytes())
                if self._came_from(address, issue["self"]):
                    self._updated[issue["key"]] = issue["fields"]["updated"]
                    self.folders[issue["key"]] = folder
                    # The old program kept the names of those who wrote a page first, and of nobody
                    # who changed it since: some of them have to do with an issue.
                    self._name(issue["fields"].get(role) for role in ("reporter", "assignee"))
        shown = {page["spaceId"] for kind in PAGES for page in self._listed[kind].values()}
        self._spaces: list[dict[str, Any]] = []
        for path in raw.glob("*/spaces/*/space.json"):
            with self._noting(path):
                space = json.loads(path.read_bytes())
                if space["id"] in shown:
                    self._spaces.append({"id": space["id"], "key": space["key"]})
        for path in raw.glob("*/users.json"):
            with self._noting(path):
                people = json.loads(path.read_bytes())
                self._name(people)

    @contextmanager
    def _noting(self, path: Path) -> Iterator[None]:
        """Take note of a file that cannot be understood, and go on."""
        try:
            yield
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.damaged.append(path)

    def _name(self, people: Iterable[dict[str, Any] | None]) -> None:
        """Take the name of each person who has one: the site gives none of some accounts."""
        for one in people:
            if one and one.get("accountId") and one.get("displayName"):
                self._people[one["accountId"]] = one

    def _came_from(self, address: str, said: str) -> bool:
        there = f"https://{urlsplit(said).netloc}"
        if there != address:
            self.others.add(there)
        return there == address

    def scopes(self, kind: str) -> set[str]:
        """Give the key of each space, or each project, of which something was kept."""
        if kind == "jira":
            return {key.rpartition("-")[0] for key in self._updated}
        return {one["key"] for one in self._spaces}

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer as the site did; a space or a project that was not kept, it shows to nobody."""
        asked = request.url.params
        for path, answer in (
            (r"/wiki/rest/api/user/current|/rest/api/3/myself", lambda: {"accountId": "me"}),
            (r"/wiki/rest/api/user/bulk", lambda: self._person(asked["accountId"])),
            (r"/wiki/api/v2/spaces", lambda: _results(self._spaces, key=asked["keys"])),
            (
                r"/wiki/api/v2/spaces/(\d+)/(\w+)",
                lambda space, kind: _results(self._listed[kind].values(), spaceId=space),
            ),
            (r"/wiki/api/v2/(?:pages|blogposts)/(\d+)", self._page),
            (r"/rest/api/3/search/jql", lambda: self._issues(asked["jql"])),
            (r"/rest/api/3/issue/([\w-]+)", lambda key: self._file(key, "issue.json")),
            (r"/rest/api/3/issue/([\w-]+)/comment", self._comments),
        ):
            if found := re.fullmatch(path, request.url.path):
                return httpx.Response(200, json=answer(*found.groups()))
        project = request.url.path.removeprefix("/rest/api/3/project/")
        kept = project in self.scopes("jira")
        return httpx.Response(200, json={"key": project}) if kept else httpx.Response(404)

    def _file(self, called: str, name: str) -> Any:  # noqa: ANN401 - whatever the site had sent
        path = self.folders[called] / name
        try:
            return json.loads(path.read_bytes())
        except (OSError, ValueError):
            message = f"{path} cannot be read"
            raise RefusedError(message) from None

    def came_at(self, called: str) -> datetime:
        """Say when the old program downloaded a page or an issue."""
        try:
            at = moments.read(self._file(called, "store.json")["fetched_at"])
        except (KeyError, TypeError, ValueError):
            at = None
        if at is None:
            message = f"{self.folders[called] / 'store.json'} does not say when it came"
            raise RefusedError(message)
        return at

    def _person(self, account: str) -> dict[str, Any]:
        if account not in self._people:
            message = "the old copy does not name who wrote or changed it"
            raise RefusedError(message)
        return {"results": [self._people[account]]}

    def _page(self, number: str) -> dict[str, Any]:
        labels = self._file(number, "document.json").get("labels", {})
        return self._file(number, "view.json") | {"labels": labels}

    def _issues(self, jql: str) -> dict[str, Any]:
        project = jql.split('"')[1]
        shown = [
            {"key": key, "fields": {"updated": updated}}
            for key, updated in self._updated.items()
            if key.startswith(f"{project}-")
        ]
        return {"issues": shown, "isLast": True}

    def _comments(self, key: str) -> dict[str, Any]:
        comments = self._file(key, "comments.json")
        return {"comments": comments, "total": len(comments)}


def _newest(raw: Path, kind: str) -> list[Path]:
    """Give the folder of the newest revision of each document, the newest of all last.

    Two sites may give one number to two documents, and two sources may have read one site.
    """
    newest: dict[Path, Path] = {}
    for folder in raw.glob(f"*/{kind}/[0-9]*/[0-9]*"):
        newest[folder.parent] = max(newest.get(folder.parent, folder), folder)
    return sorted(newest.values(), key=lambda folder: folder.name)


def bring(run: Run, old: Path) -> None:
    """Bring the documents of each scope that is followed, as of the day that each came."""
    raw = old / "raw"
    if not raw.is_dir():
        message = f"{old} holds no folder raw: name the data folder of kb-mcp 0.1, as ~/kb-mcp."
        raise RefusedError(message)
    followed = [
        (age, source)
        for age in run.copy.ages()
        if age.followed and (source := run.copy.source(age.scope.source)).kind in sources.SITES
    ]
    if not followed:
        message = "No space nor project is followed yet: say which with `kb-mcp follow` first."
        raise RefusedError(message)
    kept = {address: OldFiles(raw, address) for address in {one.location for _, one in followed}}
    for age, source in followed:
        files = kept[source.location]
        client = httpx.Client(transport=httpx.MockTransport(files.answer))
        site = Site(source.location, client, AsMe(dict, lambda _: None, lambda _: None))
        try:
            _bring_scope(run, age, sources.reader(source, lambda _, site=site: site), files)
        except OvertakenError as error:
            run.tell(f"{error}.")
    for address, files in kept.items():
        for kind in sources.SITES:
            known = {
                age.scope.key
                for age, source in followed
                if (source.kind, source.location) == (kind, address)
            }
            if left := sorted(files.scopes(kind) - known):
                run.tell(f"Not followed, so left in the old copy: {', '.join(left)} ({kind}).")
        for path in files.damaged:
            run.tell(f"{path} cannot be understood: what it holds was not brought.")
    if others := set[str]().union(*(files.others for files in kept.values())) - kept.keys():
        run.tell(
            f"Nothing is followed there, so left in the old copy: {', '.join(sorted(others))}."
        )


def _bring_scope(run: Run, age: Age, reader: sources.Reader, files: OldFiles) -> None:
    scope = age.scope
    if age.as_of:
        run.tell(f"{scope}: left as it is, since it was read from its site already.")
        return
    try:
        refs = reader.list(scope.key, ()).revisions
    except NotShownError:
        run.tell(f"{scope}: the old copy holds nothing of it.")
        return
    with run.together():
        reading = run.copy.begin(scope, run.machine.now())
    came = 0
    for ref in refs:
        try:
            # A refresh that runs meanwhile may have read it from its site: that is newer.
            with run.together():
                if run.copy.has(ref):
                    continue
                document = reader.fetch(ref)
                reading.as_of = files.came_at(parted(ref)[1])
                refreshing.put(run, scope, run.copy.bring(reading, document))
        except RefusedError as error:
            run.tell(f"{ref}: not brought, so the next refresh asks its site for it: {error}")
            continue
        came += 1
        if came % SAID_EACH == 0:
            run.tell(f"{scope}: {came} of {len(refs)} brought")
    with run.together():
        run.copy.break_off(reading, "the old copy was brought, and its site not read whole since")
    run.tell(f"{scope}: {came} of {len(refs)} documents brought.")


def _results(among: Any, **wanted: str) -> dict[str, Any]:  # noqa: ANN401 - as above
    (name, value), *_ = wanted.items()
    return {"results": [one for one in among if one[name] == value]}


def main(said: Sequence[str], machine: Machine, tell: Callable[[str], None]) -> int:
    """Bring the old copy that was named, and give the status that the script ends with."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("old", type=Path, help="the data folder of kb-mcp 0.1, such as ~/kb-mcp")
    parser.add_argument("--data-dir", metavar="FOLDER", help="where the new copy is kept")
    given = parser.parse_args(said)
    try:
        with opened(machine, load(machine, given.data_dir), frozenset(), tell) as run:
            bring(run, given.old.expanduser())
    except RefusedError as error:
        tell(str(error))
        return 1
    tell("Now run `kb-mcp refresh`: it asks each site only for what has changed since.")
    return 0


if __name__ == "__main__":
    sys.exit(
        main(
            sys.argv[1:],
            Machine(os.environ, Path.home()),
            lambda line: print(line, file=sys.stderr, flush=True),  # noqa: T201
        )
    )
