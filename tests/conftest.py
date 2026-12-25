"""The invented office, new for each test."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.office import SITE, Office

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def office(tmp_path: Path) -> Office:
    """Give an office that follows the space ENG, with two pages, and has read nothing yet."""
    office = Office(tmp_path)
    office.lend()
    office.site.write("1", "Invoices", "<p>We keep each invoice for ten years.</p>")
    office.site.write("2", "Payout rollback", "<h2>Steps</h2><p>Pause the queue, then undo.</p>")
    office.run("follow", "confluence", SITE, "ENG", "--name", "wiki", "--yes")
    return office
