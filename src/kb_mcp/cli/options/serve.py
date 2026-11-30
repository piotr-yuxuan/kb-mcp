"""``serve``'s declaration; ``cli.commands.serve`` runs it."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import Command
from kb_mcp.cli.options._common import add_run_options, endpoint_by_meaning
from kb_mcp.kernel.names import TOOLS, Tool

if TYPE_CHECKING:
    from argparse import ArgumentParser, _SubParsersAction
    from collections.abc import Mapping, Sequence

    from kb_mcp.sources.declaration import Source


def tool_names(value: str) -> tuple[Tool, ...]:
    """Read --tools: names of tools, comma-separated, in the server's order whatever theirs."""
    names = {name.strip() for name in value.split(",")}
    if not names <= set(TOOLS):
        message = f"one or more of {', '.join(TOOLS)}, comma-separated"
        raise argparse.ArgumentTypeError(message)
    return tuple(tool for tool in TOOLS if tool in names)


def reranking_off(_arguments: argparse.Namespace, settings: Mapping[str, object]) -> dict[str, str]:
    """Say that the reranking server's settings are not applied while reranking is off."""
    if settings["rerank.enabled"]:
        return {}
    unused = ("rerank.url", "rerank.model", "rerank.depth", "rerank.gated")
    return dict.fromkeys(unused, "reranking off")


def register(subparsers: _SubParsersAction[ArgumentParser], _sources: Sequence[Source]) -> None:
    """Add ``serve`` to the command."""
    parser = subparsers.add_parser("serve", help="serve the mirror over MCP on stdio")
    actions, flags = add_run_options(parser, remote=True, result=False)
    tools = parser.add_argument(
        "--tools",
        type=tool_names,
        default=TOOLS,
        metavar=",".join(TOOLS),
        help="the tools to serve, comma-separated; by default, every one",
    )
    reranking = parser.add_mutually_exclusive_group()
    rerank = reranking.add_argument(
        "--rerank",
        action="store_const",
        const=True,
        help="rerank through the reranking server, whatever the settings say",
    )
    no_rerank = reranking.add_argument(
        "--no-rerank",
        action="store_const",
        const=False,
        help="search without the reranking server, whatever the settings say",
    )
    parser.set_defaults(
        command=Command(
            "serve",
            "kb_mcp.cli.commands.serve",
            reads=(
                "data_dir",
                "search_mode",
                "embedding_url",
                "embedding_api_key",
                "rerank.enabled",
                "rerank.url",
                "rerank.model",
                "rerank.depth",
                "rerank.gated",
            ),
            flags={**flags, "rerank": "rerank.enabled", "no_rerank": "rerank.enabled"},
            actions=(*actions, tools, rerank, no_rerank),
            unapplied=reranking_off,
            refused=endpoint_by_meaning,
            traced=False,
        )
    )
