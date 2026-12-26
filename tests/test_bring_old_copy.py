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
    from collections.abc import Callable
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


def bring(
    office: Office, folder: Path, meanwhile: Callable[[str], object] = lambda _: None
) -> tuple[int, str]:
    """Run the script, and give its status with all that it said."""
    said: list[str] = []

    def tell(line: str) -> None:
        said.append(line)
        meanwhile(line)

    status = script().main([str(folder)], office.machine(), tell)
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


@pytest.mark.parametrize("damage", ["{", "{}", "[]", '{"_links": 7}'])
def test_what_cannot_be_brought_is_named(office: Office, old: Path, damage: str) -> None:
    """A damaged file fails alone, and so does one whose day is not known."""
    pages = old / "raw/confluence/pages"
    (pages / "1/000001/view.json").write_text(damage)
    (pages / "2/000001/store.json").unlink()
    (old / "raw/confluence/spaces/102/space.json").write_text(damage)

    status, said = bring(office, old)
    assert status == 0
    assert "1/000001/view.json cannot be understood" in said
    assert "102/space.json cannot be understood" in said
    assert "wiki:2: not brought" in said
    assert "2/000001/store.json cannot be read" in said
    assert sorted(held(office)) == ["jira:PAY-7", "wiki:4"]
    assert "never read whole" in office.run("status").out

    office.run("refresh", "--yes")
    assert len(held(office)) == 5


@pytest.mark.parametrize("name", ["comments.json", "issue.json"])
def test_an_issue_without_its_comments_is_not_brought(office: Office, old: Path, name: str) -> None:
    """Half of a document would pass for all of it, since the refresh would not read it again."""
    (old / f"raw/jira/issues/10007/{ISSUE}/{name}").write_text("[")

    status, said = bring(office, old)
    assert status == 0
    assert name in said
    assert "jira:PAY-7" not in held(office)


def test_whoever_changed_a_page_has_their_name(office: Office, old: Path) -> None:
    """The old copy names in one place who wrote a page first, and not who changed it since."""
    office.site.people |= {"acc-2": "Grace Example", "acc-3": "Kim Example"}
    for number, account in (("5", "acc-2"), ("6", "acc-3")):
        changed = {"number": 1, "createdAt": "2026-10-21T09:00:00.000Z", "authorId": account}
        office.site.write(number, f"Rota {number}", "<p>Call.</p>", version=changed)
        keep_page(old, office, "pages", number, revision="000001")
    path = old / f"raw/jira/issues/10007/{ISSUE}/issue.json"
    issue = json.loads(path.read_text())
    issue["fields"]["assignee"] = office.site.account("acc-2")
    path.write_text(json.dumps(issue))

    _, said = bring(office, old)
    assert "editor Grace Example" in office.run("read", "wiki:5").out
    assert "wiki:6: not brought" in said
    assert "does not name who wrote or changed it" in said

    office.run("refresh", "--yes")
    assert bodies(office) == ["/wiki/api/v2/pages/6"]
    assert "editor Kim Example" in office.run("read", "wiki:6").out


def test_an_account_without_a_name_hides_no_other(office: Office, old: Path) -> None:
    """The site names some accounts by their number alone, among those that it names."""
    office.site.people["acc-2"] = "Grace Example"
    changed = {"number": 1, "createdAt": "2026-10-21T09:00:00.000Z", "authorId": "acc-2"}
    office.site.write("5", "Rota", "<p>Call.</p>", version=changed)
    keep_page(old, office, "pages", "5", revision="000001")
    named = [office.site.account(one) for one in ("acc-1", "acc-2")]
    keep(old / "raw/confluence", users=[{"type": "unknown", "accountId": "gone-1"}, *named])

    _, said = bring(office, old)
    assert "not brought" not in said
    assert "editor Grace Example" in office.run("read", "wiki:5").out


def test_what_nobody_follows_is_named(office: Office, old: Path) -> None:
    """A space and a project may have one key, and a project may have nothing in the old copy."""
    for key in ("ENG", "NEW"):
        office.site.raise_issue(f"{key}-1", "Leaky tap")
    issue = asked(office, "/rest/api/3/issue/ENG-1") | {
        "self": f"https://{SITE}/rest/api/3/issue/9"
    }
    keep(old / f"raw/jira/issues/9/{ISSUE}", issue=issue, comments=[])
    office.run("follow", "jira", SITE, "NEW", "--yes")
    office.run("unfollow", "wiki/HR", "--yes")

    status, said = bring(office, old)
    assert status == 0
    assert "jira/NEW: the old copy holds nothing of it." in said
    assert "Not followed, so left in the old copy: HR (confluence)." in said
    assert "Not followed, so left in the old copy: ENG (jira)." in said
    assert "jira:PAY-7" in held(office)


def test_two_sites_that_number_alike_are_kept_apart(office: Office, old: Path) -> None:
    """Each site numbers its issues from the same number on."""
    issue = asked(office, "/rest/api/3/issue/PAY-7")
    other = issue | {"key": "OPS-1", "self": "https://other.example.invalid/rest/api/3/issue/10007"}
    keep(old / "raw/jira2/issues/10007/20261130T070001.000000Z", issue=other, comments=[])

    status, said = bring(office, old)
    assert status == 0
    assert "jira:PAY-7" in held(office)
    assert "Nothing is followed there, so left in the old copy: https://other.example.inv" in said


def test_what_i_forget_meanwhile_stops_nothing(office: Office, old: Path) -> None:
    """A scope that is forgotten during the run is told, and the next ones are brought."""

    def forget(line: str) -> None:
        if line.startswith("jira/PAY"):
            office.run("forget", "wiki/ENG", "--yes")

    status, said = bring(office, old, meanwhile=forget)
    assert status == 0
    assert "wiki/ENG is no longer followed" in said
    assert sorted(held(office)) == ["jira:PAY-7", "wiki:3"]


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
