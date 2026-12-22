"""The chat source: a conversation archive read in place, prepared, found and read.

``docs/reference/conversation-archive.md`` gives the archive's format, and its example is
``tests/fixtures/chat/``. Every conversation here is invented.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "chat"
PAGE = ROOT / "docs" / "reference" / "conversation-archive.md"
# A file of the page's example: its path in the archive, then what it holds.
SHOWN = re.compile(r"^`([^`\n]+)`\n\n```json\n(.*?)^```$", re.MULTILINE | re.DOTALL)


def test_the_page_shows_the_fixture() -> None:
    """The example of the format's page is the fixture, file for file, whole, and no other."""
    example = PAGE.read_text("utf-8").partition("\n## Example\n")[2]
    held = {
        path.relative_to(FIXTURE).as_posix(): path.read_text("utf-8")
        for path in FIXTURE.rglob("*")
        if path.is_file()
    }
    assert held
    assert dict(SHOWN.findall(example)) == held
