"""The pages of reference say what the program does."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from kb_mcp.world import settings
from tests.reference_pages import DOCS, PAGES

if TYPE_CHECKING:
    from pathlib import Path

ROOT = DOCS.parent.parent
CODE = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)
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
