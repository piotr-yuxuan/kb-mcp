"""The MCP SDK's client over stdio: start a server, list what it says, or call one tool.

The evaluation's only use of the SDK. Each use starts the server as a child process,
with this process's environment, so that it reads the same settings; leaving the use,
on success, failure, deadline or interrupt, stops it. No subprocess call is made here:
the SDK's client owns the child.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError
from mcp_types import TextContent

from kb_mcp.kernel.records import Record

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence


class ServerError(Exception):
    """A server that did not start, or stopped before it answered; the message says how."""


class ToolListing(Record):
    """What a server lists: its instructions, and each tool's name, description and schema."""

    instructions: str
    tools: list[dict[str, object]]


class Called(Record):
    """What a call through the bridge gave: how it went, and the text for the agent."""

    status: str  # answered, refused by the tool, timeout or failed
    text: str


def finished[T](session: Callable[[], Awaitable[T]]) -> T:
    """Run a session with a server to its end, and give its result.

    Raise TimeoutError when its deadline passed, and ServerError when the server failed,
    such as one that exits before it answers, saying the failure by its type and message.
    """
    failure: BaseException | None = None
    timed_out = False
    try:
        return anyio.run(session)
    except* TimeoutError:
        timed_out = True
    except* (MCPError, OSError) as group:
        failure = group
    if timed_out:
        raise TimeoutError
    # The task groups of the SDK and of anyio nest the failure; its first is said.
    while isinstance(failure, BaseExceptionGroup):
        failure = failure.exceptions[0]
    message = f"the server did not answer ({type(failure).__name__}: {failure})"
    raise ServerError(message)


def started(server: Sequence[str]) -> Client:
    """Give a client that starts the server by this command line, with this environment."""
    command = StdioServerParameters(command=server[0], args=list(server[1:]), env=dict(os.environ))
    return Client(command)


def listed(server: Sequence[str], deadline_s: float) -> ToolListing:
    """Start the server, and give its instructions and tools as it lists them.

    Raises TimeoutError past ``deadline_s`` seconds, and ServerError.
    """

    async def session() -> ToolListing:
        with anyio.fail_after(deadline_s):
            async with started(server) as client:
                tools = (await client.list_tools()).tools
                fields = {"name", "description", "input_schema"}
                dumped = [
                    tool.model_dump(mode="json", by_alias=True, exclude_none=True, include=fields)
                    for tool in tools
                ]
                return ToolListing(instructions=client.instructions or "", tools=dumped)

    return finished(session)


def called(
    server: Sequence[str], tool: str, arguments: dict[str, object], deadline_s: float
) -> Called:
    """Start the server, call one tool, and give its answer as text.

    Its status is ``answered``, or ``refused`` by the tool. Raises TimeoutError past
    ``deadline_s`` seconds, the server then stopped, and ServerError.
    """

    async def session() -> Called:
        with anyio.fail_after(deadline_s):
            async with started(server) as client:
                result = await client.call_tool(tool, arguments)
                text = "\n".join(
                    part.text for part in result.content if isinstance(part, TextContent)
                )
                return Called(status="refused" if result.is_error else "answered", text=text)

    return finished(session)
