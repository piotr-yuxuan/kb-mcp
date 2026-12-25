"""What `scripts/bring_old_copy.py` brings of the copy that kb-mcp 0.1 made."""

from __future__ import annotations

import importlib.util
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest

from tests.office import SITE, Office

if TYPE_CHECKING:
    from types import ModuleType

    from kb_mcp.copy import Document

PATH = Path(__file__).parent.parent / "scripts" / "bring_old_copy.py"
CAME = "2026-11-05T08:15:00Z"
ISSUE = "20261002T070001.000000Z"


@pytest.fixture
def old(office: Office) -> Path:
    """Give the folder in which kb-mcp 0.1 kept all that the site of the office shows."""
    office.site.write("3", "Leave", "<p>Ask for a holiday.</p>", space="HR", labels=["people"])
    office.site.write("4", "Released", "<p>4.2 is out.</p>", kind="blogposts")
    office.site.raise_issue(
        "PAY-7",
        "Payout is late",
        "<p>Since Monday.</p>",
        comments=[
            {
                "id": "1",
                "author": office.site.account("acc-1"),
                "created": "2026-10-02T09:00:00.000+0200",
                "renderedBody": "<p>Fixed by a rollback.</p>",
            }
        ],
    )
    office.run("follow", "confluence", SITE, "HR", "--name", "wiki", "--yes")
    office.run("follow", "jira", SITE, "PAY", "--yes")
    folder = office.home / "kb-mcp"
    for number, page in office.site.pages.items():
        keep_page(folder, office, page["kind"], number, revision="000001")
    issue = asked(office, "/rest/api/3/issue/PAY-7")
    keep(
        folder / f"raw/jira/issues/10007/{ISSUE}",
        issue=issue | {"self": f"https://{SITE}/rest/api/3/issue/10007"},
        comments=issue["comments"],
    )
    for key, number in office.site.spaces.items():
        keep(folder / f"raw/confluence/spaces/{number}", space={"id": number, "key": key})
    people = [{"accountId": one, "displayName": name} for one, name in office.site.people.items()]
    keep(folder / "raw/confluence", users=people)
    return folder


def asked(office: Office, path: str) -> dict:
    """Give what the site of the office answers."""
    return office.site.answer(httpx.Request("GET", f"https://{SITE}{path}")).json()


def keep(folder: Path, **files: object) -> None:
    """Write files as kb-mcp 0.1 did, with when they came."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, said in ({"store": {"fetched_at": CAME, "blobs": []}} | files).items():
        (folder / f"{name}.json").write_text(json.dumps(said))


def keep_page(folder: Path, office: Office, kind: str, number: str, revision: str) -> None:
    """Keep a page or a post as the site shows it now."""
    page = asked(office, f"/wiki/api/v2/{kind}/{number}")
    labels = page.pop("labels")
    links = page["_links"] | {"base": f"https://{SITE}/wiki"}
    keep(
        folder / f"raw/confluence/{kind}/{number}/{revision}",
        view=page | {"_links": links},
        document={"labels": labels},
    )


def bring(office: Office, folder: Path) -> tuple[int, str]:
    """Run the script, and give its status with all that it said."""
    said: list[str] = []
    status = script().main([str(folder)], office.machine(), said.append)
    return status, "\n".join(said)


def script() -> ModuleType:
    """Load the script, which is no part of the program."""
    spec = importlib.util.spec_from_file_location("bring_old_copy", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def held(office: Office) -> dict[str, Document]:
    """Give every document of the copy, by its ref, without the bytes that came for it."""
    with office.opened() as run:
        refs = [ref for age in run.copy.ages() for ref in run.copy.refs(age.scope)]
        return {ref: replace(run.copy.open(ref).document, received=None) for ref in refs}


def bodies(office: Office) -> list[str]:
    """Name each page, post or issue that the site was asked for whole."""
    whole = re.compile(r".*/(?:pages|blogposts|issue)/[\w-]+")
    return [one.url.path for one in office.requests if whole.fullmatch(one.url.path)]


def test_no_site_sends_a_document_again(office: Office, old: Path) -> None:
    """What was brought is found at once, and is what the site would send, as of its own day."""
    before = {path: path.read_bytes() for path in old.rglob("*.json")}
    status, _ = bring(office, old)
    assert status == 0
    assert not office.requests
    assert "ten years" in office.run("ask", "how long is an invoice kept").out
    assert "as of 2026-11-05" in office.run("read", "wiki:1").out

    assert office.run("refresh", "--yes").status == 0
    assert bodies(office) == []
    assert "as of 2026-12-01" in office.run("read", "wiki:1").out
    brought = held(office)
    for ref in brought:
        office.run("forget", ref, "--yes")
    office.run("refresh", "--yes")
    assert len(bodies(office)) == len(brought) == 5
    assert held(office) == brought
    assert before == {path: path.read_bytes() for path in old.rglob("*.json")}


def test_what_changed_since_is_read_again(office: Office, old: Path) -> None:
    """The newest revision counts, and a page that the site shows no more is said to be gone."""
    office.site.write("2", "Payout rollback", "<p>Pause the queue, then call Ada.</p>")
    keep_page(old, office, "pages", "2", revision="000002")
    office.site.write("1", "Invoices", "<p>We keep each invoice for six years.</p>")
    del office.site.pages["3"]

    bring(office, old)
    assert "call Ada" in office.run("read", "wiki:2").out
    office.run("refresh", "--yes")
    assert bodies(office) == ["/wiki/api/v2/pages/1"]
    assert "six years" in office.run("read", "wiki:1").out
    assert "gone from its source since 2026-12-01" in office.run("read", "wiki:3").out


def test_what_cannot_be_brought_is_named(office: Office, old: Path) -> None:
    """A damaged file fails alone, and so does one whose day is not known."""
    pages = old / "raw/confluence/pages"
    (pages / "1/000001/view.json").write_text("{")
    (pages / "2/000001/store.json").unlink()
    office.run("unfollow", "wiki/HR", "--yes")

    status, said = bring(office, old)
    assert status == 0
    assert "1/000001/view.json cannot be read" in said
    assert "wiki:2: not brought" in said
    assert "Not followed, so left in the old copy: HR." in said
    assert sorted(held(office)) == ["jira:PAY-7", "wiki:4"]
    assert "never read whole" in office.run("status").out


def test_a_copy_that_was_read_from_its_site_is_left_as_it_is(office: Office, old: Path) -> None:
    """An older state never takes the place of a newer one."""
    office.site.write("1", "Invoices", "<p>We keep each invoice for six years.</p>")
    office.run("refresh", "--yes")
    status, said = bring(office, old)
    assert status == 0
    assert "wiki/ENG: left as it is" in said
    assert "six years" in office.run("read", "wiki:1").out


def test_what_is_no_old_copy_is_refused(office: Office, tmp_path: Path) -> None:
    """The message says which folder to name."""
    status, said = bring(office, tmp_path)
    assert status == 1
    assert "holds no folder raw" in said
