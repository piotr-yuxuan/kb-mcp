"""``index`` and ``embed``: one recorded run of the command's stage over the whole."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import INDEX
from kb_mcp.cli.recorded import ended_text, whole_run

if TYPE_CHECKING:
    import argparse
    from datetime import datetime

    from kb_mcp.cli.runs import Ended
    from kb_mcp.config.settings import Loaded
    from kb_mcp.kernel.names import ExitStatus


def run(
    arguments: argparse.Namespace, loaded: Loaded, run: str, started: datetime
) -> tuple[ExitStatus, Ended | None]:
    """Run the command's stage over the whole, as a run recorded; exit as its outcome ends."""
    options = {"--rebuild": arguments.rebuild} if arguments.command.name == INDEX else {}
    return whole_run(arguments, loaded, run, started, options)


# The run's id, then the outcome: its counts, then its problems and warnings.
text = ended_text
