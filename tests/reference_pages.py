"""The pages of reference that the program writes of itself: its commands, and its tools.

`uv run python -m tests.reference_pages` writes them anew; `test_reference.py` compares them.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import os
import tempfile
from pathlib import Path
from unittest import mock

from mcp import Client

from kb_mcp import server
from kb_mcp.answer import ROOM
from kb_mcp.command import COMMANDS, main
from kb_mcp.syncs import opened
from kb_mcp.world.settings import Machine, load

DOCS = Path(__file__).parent.parent / "docs" / "reference"

COMMANDS_HEAD = """\
# Commands

What each command says with `--help`. The program writes this page of itself: after a change to a
command, run `uv run python -m tests.reference_pages`.

A command ends with status 0 when all was done, also when a question found nothing; with 1 when
something was refused or could not be read, which it says on the standard error; with 2 when it was
mistyped; with 130 when you stopped it. What you asked for goes to the standard output, and all
else to the standard error.
"""
TOOLS_HEAD = f"""\
# The tools of the server

What `kb-mcp serve` offers to an agent over MCP, the protocol by which agents are given tools. The
program writes this page of itself: after a change to a tool, run
`uv run python -m tests.reference_pages`.

Every tool only reads the copy. An answer is text, of about {ROOM:,} characters at most; what did
not fit is said at its end, with the call that goes on. A question that is asked is kept on this
machine, so that the search can be evaluated by it later.
"""


def commands() -> str:
    """Write the page of the commands, as wide on every machine and without a colour."""
    page = [COMMANDS_HEAD]
    plain = {"COLUMNS": "92", "NO_COLOR": "1"}
    for said in ((), *((do.__name__.replace("_", "-"),) for do in COMMANDS)):
        shown = io.StringIO()
        with (
            mock.patch.dict(os.environ, plain),
            contextlib.redirect_stdout(shown),
            contextlib.suppress(SystemExit),
        ):
            main([*said, "--help"])
        page.append(f"## {' '.join(('kb-mcp', *said))}\n\n```text\n{shown.getvalue()}```\n")
    return "\n".join(page)


def tools() -> str:
    """Write the page of the tools, as an agent is told of them."""

    async def told(client: Client) -> str:
        page = [TOOLS_HEAD, "## What an agent is told first\n", _quoted(server.INSTRUCTIONS)]
        for tool in (await client.list_tools()).tools:
            page.append(f"## {tool.name}\n\n{tool.description}\n")
            if fields := tool.input_schema.get("properties"):
                rows = [
                    _row(name, name in tool.input_schema.get("required", ()), how)
                    for name, how in fields.items()
                ]
                page.append("\n".join(["| Word | What it is |", "|---|---|", *rows, ""]))
        return "\n".join(page)

    async def asked() -> str:
        with tempfile.TemporaryDirectory(prefix="kb-") as home:
            machine = Machine({"KB_MCP_DATA_DIR": f"{home}/copy"}, Path(home))
            with opened(machine, load(machine), frozenset(), print) as run:
                async with Client(server.made(run)) as client:
                    return await told(client)

    return asyncio.run(asked())


def _quoted(said: str) -> str:
    return "".join(f"> {line}\n" for line in said.splitlines())


def _row(name: str, needed: bool, how: dict) -> str:  # noqa: FBT001
    one_of = ", ".join(f"`{one}`" for one in how.get("enum", ()) if one)
    said = [
        how["description"],
        one_of and f"one of {one_of}",
        "" if needed else "may be left out",
    ]
    return f"| `{name}` | {'; '.join(filter(None, said))} |"


PAGES = {"commands.md": commands, "tools.md": tools}


if __name__ == "__main__":
    for page, written in PAGES.items():
        (DOCS / page).write_text(written(), encoding="utf-8")
