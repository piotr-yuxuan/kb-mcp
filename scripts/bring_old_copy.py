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
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import parted
from kb_mcp.syncs import opened, refreshing
from kb_mcp.world import sources
from kb_mcp.world.settings import Machine, load
from kb_mcp.world.site import AsMe, NotShownError, Site

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from kb_mcp.copy import Age
    from kb_mcp.syncs import Run

PAGES = ("pages", "blogposts")
SAID_EACH = 1_000


class OldFiles:
    """The answers of one site, as the old program kept them: `raw/SOURCE/KIND/ID/REVISION/`.

    Of each page and issue the newest revision counts. A file that cannot be read is named in
    `damaged`, and the site is asked for that document at the next refresh.
    """

    def __init__(self, raw: Path, address: str) -> None:
        """Look through the files for what came from the site at this address."""
        self.folders: dict[str, Path] = {}
        self.damaged: list[Path] = []
        self._listed: dict[str, dict[str, dict[str, Any]]] = {kind: {} for kind in PAGES}
        for kind in PAGES:
            for folder, page in self._newest(raw, kind, "view.json"):
                if page["_links"]["base"].startswith(f"{address}/"):
                    self.folders[page["id"]] = folder
                    self._listed[kind][page["id"]] = page | {"body": None}
        self._updated: dict[str, str] = {}
        for folder, issue in self._newest(raw, "issues", "issue.json"):
            if issue["self"].startswith(f"{address}/"):
                self.folders[issue["key"]] = folder
                self._updated[issue["key"]] = issue["fields"]["updated"]
        shown = {page["spaceId"] for kind in PAGES for page in self._listed[kind].values()}
        spaces = [_read(path) for path in raw.glob("*/spaces/*/space.json")]
        self._spaces = [one for one in spaces if one["id"] in shown]
        self._people = {
            one["accountId"]: one for path in raw.glob("*/users.json") for one in _read(path)
        }

    @property
    def keys(self) -> set[str]:
        """Give the key of each space and each project of which something was kept."""
        return {one["key"] for one in self._spaces} | {
            key.rpartition("-")[0] for key in self._updated
        }

    def _newest(self, raw: Path, kind: str, name: str) -> Iterator[tuple[Path, dict[str, Any]]]:
        newest: dict[str, Path] = {}
        for folder in raw.glob(f"*/{kind}/[0-9]*/[0-9]*"):
            held = newest.get(folder.parent.name)
            if held is None or folder.name > held.name:
                newest[folder.parent.name] = folder
        for folder in newest.values():
            try:
                yield folder, _read(folder / name)
            except (OSError, ValueError):
                self.damaged.append(folder / name)

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer as the site did; what was not kept, the site shows to nobody."""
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
            (r"/rest/api/3/project/(\w+)", self._project),
            (r"/rest/api/3/search/jql", lambda: self._issues(asked["jql"])),
            (r"/rest/api/3/issue/([\w-]+)", lambda key: _read(self.folders[key] / "issue.json")),
            (r"/rest/api/3/issue/([\w-]+)/comment", self._comments),
        ):
            if found := re.fullmatch(path, request.url.path):
                try:
                    return httpx.Response(200, json=answer(*found.groups()))
                except (KeyError, OSError, ValueError):
                    break
        return httpx.Response(404)

    def _person(self, account: str) -> dict[str, Any]:
        return {"results": [one for one in [self._people.get(account)] if one]}

    def _page(self, number: str) -> dict[str, Any]:
        folder = self.folders[number]
        labels = _read(folder / "document.json").get("labels", {})
        return _read(folder / "view.json") | {"labels": labels}

    def _project(self, key: str) -> dict[str, Any]:
        return {"key": next(key for one in self._updated if one.startswith(f"{key}-"))}

    def _issues(self, jql: str) -> dict[str, Any]:
        project = jql.split('"')[1]
        shown = [
            {"key": key, "fields": {"updated": updated}}
            for key, updated in self._updated.items()
            if key.startswith(f"{project}-")
        ]
        return {"issues": shown, "isLast": True}

    def _comments(self, key: str) -> dict[str, Any]:
        comments = _read(self.folders[key] / "comments.json")
        return {"comments": comments, "total": len(comments)}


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
        _bring_scope(run, age, sources.reader(source, lambda _, site=site: site), files)
    keys = {age.scope.key for age, _ in followed}
    if left := sorted({key for files in kept.values() for key in files.keys} - keys):
        run.tell(f"Not followed, so left in the old copy: {', '.join(left)}.")
    for path in dict.fromkeys(path for files in kept.values() for path in files.damaged):
        run.tell(f"{path} cannot be read: the next refresh asks the site for it.")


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
    reading = run.copy.begin(scope, run.machine.now())
    came = 0
    for ref in refs:
        if run.copy.has(ref):
            continue
        try:
            document = reader.fetch(ref)
            store = _read(files.folders[parted(ref)[1]] / "store.json")
            reading.as_of = moments.read(store["fetched_at"])
        except (RefusedError, OSError, ValueError, KeyError) as error:
            run.tell(f"{ref}: not brought, so the next refresh asks the site for it: {error}")
            continue
        with run.together():
            refreshing.put(run, scope, run.copy.bring(reading, document))
        came += 1
        if came % SAID_EACH == 0:
            run.tell(f"{scope}: {came} of {len(refs)} brought")
    reading.as_of = run.machine.now()
    run.copy.break_off(reading, "it came from the old copy, and was not read from its site since")
    run.tell(f"{scope}: {came} documents brought.")


def _read(path: Path) -> Any:  # noqa: ANN401 - whatever the site had sent
    return json.loads(path.read_bytes())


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
