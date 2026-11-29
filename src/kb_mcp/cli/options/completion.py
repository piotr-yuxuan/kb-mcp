"""``completion``'s declaration; ``cli.commands.completion`` runs it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import Command
from kb_mcp.cli.options._common import add_output_options
from kb_mcp.kernel.names import PROGRAM

if TYPE_CHECKING:
    from argparse import ArgumentParser, _SubParsersAction
    from collections.abc import Sequence

    from kb_mcp.sources.declaration import Source


def register(subparsers: _SubParsersAction[ArgumentParser], _sources: Sequence[Source]) -> None:
    """Add ``completion`` to the command."""
    parser = subparsers.add_parser(
        "completion",
        help="print the code that completes the command in bash and zsh",
        description=(
            "Print the code that completes the command in bash and zsh. Add"
            f' eval "$({PROGRAM} completion)" to ~/.bashrc, or to ~/.zshrc after compinit.'
        ),
    )
    add_output_options(parser, result=False)
    parser.set_defaults(
        command=Command("completion", "kb_mcp.cli.commands.completion", observed=False)
    )
