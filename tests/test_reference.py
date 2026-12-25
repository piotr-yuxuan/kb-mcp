"""The pages of reference say what the program does."""

from __future__ import annotations

import re
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

import pytest

from kb_mcp.world import settings, sources
from tests.reference_pages import DOCS, PAGES

if TYPE_CHECKING:
    from tests.office import Office

ROOT = DOCS.parent.parent
CODE = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)
CLAIM = re.compile(r"^assert (\w+)", re.MULTILINE)
# What a test says that it holds, and in it the names that are written as those of claims.
HOLDS = re.compile(r'def test_.*?"""(.*?)"""', re.DOTALL)
NAME = re.compile(r"\b(?=\w*[a-z])(?:[A-Z][a-z]*){3,}\b")
LINK = re.compile(r"\]\((?!https?:)([^)\s]+)\)")


@pytest.mark.parametrize("page", PAGES)
def test_a_page_says_what_the_program_says(page: str) -> None:
    """After a change: `uv run python -m tests.reference_pages`."""
    assert (DOCS / page).read_text(encoding="utf-8") == PAGES[page]()


def test_every_setting_is_told() -> None:
    """The page of the settings names each, and none that is gone."""
    said = (DOCS / "settings.md").read_text(encoding="utf-8")

    known = {f"KB_MCP_{name.upper()}" for name in (*settings.IN_FILE, "model_key", *settings.LENT)}
    assert set(re.findall(r"KB_MCP_[A-Z_]+", said)) == known
    assert f"| `KB_MCP_MODEL` | `{settings.MODEL}` |" in said
    assert f"| `KB_MCP_MODEL_URL` | `{settings.MODEL_URL}` |" in said


def test_each_claim_has_a_test_and_each_test_its_claim() -> None:
    """A test says which claim of an entry it holds: a claim that is renamed must take it along."""
    claims = set()
    for concept in sorted(path.parent for path in (ROOT / "src" / "kb_mcp").glob("*/__init__.py")):
        # What is accepted, and what is proposed in its place, hold much the same claims.
        entries = [path.read_text(encoding="utf-8") for path in concept.glob("CONCEPT*.als")]
        its_own = {one for said in entries for one in CLAIM.findall(said)}
        assert not claims & its_own, "two concepts have a claim of one name: which has the test?"
        claims |= its_own
    tests = (path.read_text(encoding="utf-8") for path in Path(__file__).parent.glob("test_*.py"))
    named = {one for said in tests for line in HOLDS.findall(said) for one in NAME.findall(line)}

    assert named == claims


def test_the_reader_of_the_guide_works(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever adds a kind of source copies this code, and adds it to the table as is said there."""
    guide = (ROOT / "docs" / "how-to" / "add-a-source.md").read_text(encoding="utf-8")
    code = re.search(r"```python\n(.*?)```", guide, re.DOTALL)[1]
    memos = ModuleType("memos")
    exec(compile(code, "memos.py", "exec"), memos.__dict__)  # noqa: S102
    for table in (sources.FOLDERS, sources.KINDS):
        monkeypatch.setitem(table, "memos", memos.Memos)
    folder = office.home / "memos"
    (folder / "2026").mkdir(parents=True)
    (folder / "2026" / "stairs.txt").write_text("From: Ada Example\n\nTake the stairs on Monday.")

    office.run("follow", "memos", str(folder), "--yes")
    office.run("refresh", "--yes")

    said = office.run("ask", "stairs", "--who", "Ada Example", "--as", "author").out
    assert "[memos:2026-stairs] stairs" in said
    assert "Take the stairs on Monday." in said


def test_every_link_leads_somewhere() -> None:
    """A page that moved, or a heading that was written anew, breaks no other page."""
    pages = [ROOT / "README.md", ROOT / "AGENTS.md", *(ROOT / "docs").rglob("*.md")]
    # It tells of the program before this one, and leaves once the new entries are accepted.
    pages.remove(DOCS / "concepts.md")
    broken = [
        f"{page.relative_to(ROOT)}: {link}"
        for page in pages
        for link in LINK.findall(CODE.sub("", page.read_text(encoding="utf-8")))
        if not _leads(page, link)
    ]
    assert broken == []


def _leads(page: Path, link: str) -> bool:
    path, _, heading = link.partition("#")
    to = page if not path else (page.parent / path).resolve()
    if not heading:
        return to.exists()
    headings = re.findall(r"^#+ (.*)", to.read_text(encoding="utf-8"), re.MULTILINE)
    return heading in {re.sub(r"[^\w -]", "", one.lower()).replace(" ", "-") for one in headings}
