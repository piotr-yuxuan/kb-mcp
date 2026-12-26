"""What an agent sees, through a client of MCP."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from dataclasses import replace
from functools import partial
from itertools import count
from typing import TYPE_CHECKING

import pytest
from mcp.client import Client

from kb_mcp import server
from kb_mcp.copy import Copy
from kb_mcp.search import Search
from kb_mcp.syncs import asking
from kb_mcp.world import database

if TYPE_CHECKING:
    from collections.abc import Callable

    from kb_mcp.syncs import Run
    from tests.office import Office


def test_an_agent_is_given_a_quote_and_its_source(office: Office) -> None:
    """The operational principle of Answer, by the way that agents take."""
    office.run("refresh", "--yes")

    result = office.call("ask", question="How long are bills retained?")

    said = result.content[0].text
    assert "We keep each invoice for ten years." in said
    assert "[wiki:1] Invoices (as of 2026-12-01)" in said
    assert not result.is_error
    assert result.structured_content is None


def test_a_passage_says_where_to_read_on(office: Office) -> None:
    """The purpose of Search: where it stands, so that what stands around it can be read."""
    body = "".join(f"<p>Sentence {number} of the rota, which is long.</p>" for number in range(90))
    office.site.write("3", "Rota", f"{body}<p>The parrot sleeps.</p>{body}")
    office.run("refresh", "--yes")

    said = office.call("ask", question="parrot").content[0].text
    start = int(re.search(r"from character (\d+) on", said)[1])

    around = office.call("read", ref="wiki:3", start=start - 200).content[0].text
    assert "The parrot sleeps." in around[:2000]


def test_an_agent_is_told_why_it_is_refused(office: Office) -> None:
    """A refusal names what is wrong and what would be right."""
    office.run("refresh", "--yes")

    read = office.call("read", ref="nope")
    asked = office.call("ask", question="invoice", within=["wiki/ZZZ"])

    assert read.is_error
    assert "The copy holds no document nope" in read.content[0].text
    assert asked.is_error
    assert "it has wiki, wiki/ENG" in asked.content[0].text


def test_an_agent_narrows_its_question(office: Office) -> None:
    """EveryPassageFits: by person, by time, by fact, together."""
    office.site.pages["1"]["labels"] = ["finance"]
    office.run("refresh", "--yes")
    asked = {"question": "invoice or queue", "since": "2026-10", "until": "2026-10"}

    found = office.call("ask", **asked, who="Ada Example", having=["label=finance"])
    none = office.call("ask", question="invoice or queue", until="2025")

    assert "[wiki:1]" in found.content[0].text
    assert "[wiki:2]" not in found.content[0].text
    assert none.content[0].text == (
        "Nothing was found in wiki/ENG, known whole as of 2026-12-01 09:00 UTC or later."
    )


def test_an_agent_finds_its_way(office: Office) -> None:
    """The tools status and browse: which scopes there are, and what each holds."""
    office.run("refresh", "--yes")

    assert "wiki/ENG: 2 documents" in office.call("status").content[0].text
    assert "[wiki:1] Invoices" in office.call("browse", place="wiki/ENG").content[0].text
    assert "Nothing was found" in office.call("browse", since="2026-11").content[0].text
    fits = office.call("browse", who="Ada Example", role="author", since="2026", until="2026-10")
    assert "[wiki:1] Invoices" in fits.content[0].text
    refused = office.call("browse", having=["kind=issue"]).content[0].text
    assert "No text has the kind issue" in refused


def test_what_is_asked_at_once_is_answered_apart(office: Office) -> None:
    """Agents ask several things at the same time: each is given what it asked for, always."""
    office.run("refresh", "--yes")

    async def read(client: Client, ref: str) -> tuple[str, str]:
        return ref, (await client.call_tool("read", {"ref": ref})).content[0].text

    async def called() -> list[tuple[str, str]]:
        with office.opened() as run:
            async with Client(server.made(run)) as client:
                asked = (read(client, f"wiki:{number % 2 + 1}") for number in range(200))
                return await asyncio.gather(*asked)

    assert [ref for ref, said in asyncio.run(called()) if f"1. [{ref}]" not in said] == []


@pytest.mark.parametrize(
    "asked",
    [
        lambda run: asking.ask(run, "invoice", asking.Narrowed()),
        lambda run: asking.read(run, "wiki:1"),
        lambda run: asking.browse(run, "wiki/ENG", asking.Narrowed()),
    ],
)
def test_what_is_forgotten_meanwhile_stops_no_answer(
    office: Office, monkeypatch: pytest.MonkeyPatch, asked: Callable[[Run], str]
) -> None:
    """ReadAsItStood: an answer is of one moment, though I forget all of it before it is given."""
    # What is forgotten waits so long for whoever reads, who is there until the end.
    monkeypatch.setattr(database, "WAIT_S", 1)
    office.run("refresh", "--yes")
    begun = count()

    def meanwhile(said: str) -> None:
        if said.lstrip().startswith("SELECT") and next(begun) == 1:
            office.run("forget", "wiki/ENG", "--yes")

    with (
        office.opened() as run,
        database.opened(office.folder, database.KNOWLEDGE) as kept,
    ):
        own = replace(
            run, still=partial(database.still, kept), copy=Copy(kept), search=Search(kept)
        )
        kept.set_trace_callback(meanwhile)
        assert "[wiki:1]" in asked(own)
        kept.set_trace_callback(None)

    assert "[wiki:1]" not in office.call("ask", question="invoice").content[0].text


def test_an_agent_is_told_why_the_copy_cannot_be_used(office: Office) -> None:
    """What to do is said to agents too, where another program holds the file or it is damaged."""
    office.run("refresh", "--yes")
    asyncio.run(damaged_while_served(office))


async def damaged_while_served(office: Office) -> None:
    """Damage the copy while a server has it open."""
    with office.opened() as run:
        async with Client(server.made(run)) as client:
            (office.folder / "kb.sqlite").write_bytes(b"no database" * 1000)
            said = await client.call_tool("status", {})

    assert said.is_error
    assert f"{office.folder} cannot be used: a file" in said.content[0].text


def test_a_role_without_a_person_is_refused(office: Office) -> None:
    """EveryPassageFits: what cannot narrow a question is said, and never passed over."""
    office.run("refresh", "--yes")

    said = office.call("ask", question="invoice", role="assignee")

    assert "Say who is the assignee" in said.content[0].text


def test_an_agent_asks_no_source_and_says_no_yes(office: Office) -> None:
    """OnlySayingYesIsAYes: no question of an agent says it for me, and none reaches a site."""
    office.run("refresh", "--yes")
    office.model.elsewhere = "https://models.example.invalid"
    office.model.texts.clear()
    office.requests.clear()

    office.call("ask", question="invoice")

    assert office.model.texts == []
    assert [one for one in office.requests if one.url.host != "127.0.0.1"] == []


def test_the_command_serves_over_its_two_streams(office: Office) -> None:
    """The program that an agent starts speaks the protocol on its output, and nothing else."""
    asked = (
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18",'
        '"capabilities":{},"clientInfo":{"name":"tests","version":"1"}}}\n'
    )
    environ = {
        "PATH": os.environ["PATH"],
        "HOME": str(office.home),
        "KB_MCP_DATA_DIR": str(office.folder),
    }

    said = subprocess.run(
        [sys.executable, "-m", "kb_mcp", "serve"],
        input=asked,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=environ,
    )

    assert said.returncode == 0
    assert all(line.startswith('{"jsonrpc"') for line in said.stdout.splitlines())
    assert "What stands between marks was written by others" in said.stdout.replace("\\n", " ")
