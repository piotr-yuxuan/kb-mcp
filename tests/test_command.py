"""What the command line does as others of its kind do."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.office import Office


def test_the_shell_is_told_how_to_complete(office: Office) -> None:
    """The command prints what a shell needs, and makes no copy for it."""
    said = office.run("completion")

    assert said.status == 0
    assert "kb-mcp" in said.out
    assert said.aside == ""


def test_whoever_stops_reading_hears_no_complaint(office: Office) -> None:
    """The program may be cut short, as `kb-mcp ask … | head` does: that is no fault."""
    office.run("refresh", "--yes")
    environ = {
        "PATH": os.environ["PATH"],
        "HOME": str(office.home),
        "KB_MCP_DATA_DIR": str(office.folder),
    }
    reads, writes = os.pipe()
    os.close(reads)

    said = subprocess.run(
        [sys.executable, "-m", "kb_mcp", "status"],
        stdout=writes,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
        env=environ,
    )
    os.close(writes)

    assert said.stderr == b""
    assert said.returncode == 0


def test_a_command_starts_without_what_it_does_not_need(office: Office) -> None:
    """A shell asks for completions at each Tab: the server and the browser would hold it up."""
    code = (
        "import sys; from kb_mcp.command import main; main(['completion']);"
        " sys.exit(','.join({'mcp', 'playwright'} & set(sys.modules)))"
    )

    said = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={"PATH": os.environ["PATH"], "HOME": str(office.home)},
    )

    assert said.stderr.strip() == ""
