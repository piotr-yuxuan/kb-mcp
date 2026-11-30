"""``check``'s declaration; ``cli.commands.check`` runs it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import Command
from kb_mcp.cli.options._common import add_run_options
from kb_mcp.kernel.names import CONNECTOR

if TYPE_CHECKING:
    from argparse import ArgumentParser, _SubParsersAction
    from collections.abc import Sequence

    from kb_mcp.sources.declaration import Source


def register(subparsers: _SubParsersAction[ArgumentParser], sources: Sequence[Source]) -> None:
    """Add ``check`` to the command, which reads every setting of the registry's model."""
    parser = subparsers.add_parser(
        "check",
        help="validate the settings and where the data directory is",
        epilog=(
            "With --format json: settings, secrets masked; layers, the layer of each setting"
            " that one gave; ignored, each value ignored, with its setting, layer and why."
        ),
    )
    actions, flags = add_run_options(parser)
    parser.set_defaults(
        command=Command(
            "check",
            "kb_mcp.cli.commands.check",
            # The core's settings in the model's order, around the sources': check shows all.
            reads=(
                "data_dir",
                "model",
                "search_mode",
                "chunking",
                "embedding_url",
                "embedding_api_key",
                *(path for each in sources for path in (*each.paths, each.path(CONNECTOR))),
                "logs.dir",
                "telemetry.endpoint",
                "rerank.enabled",
                "rerank.url",
                "rerank.model",
                "rerank.depth",
                "rerank.gated",
            ),
            flags=flags,
            actions=actions,
        )
    )
