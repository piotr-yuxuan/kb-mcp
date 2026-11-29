"""``embed``'s declaration; ``cli.commands.index`` runs it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import EMBED, Command
from kb_mcp.cli.options._common import add_run_options, endpoint_elsewhere

if TYPE_CHECKING:
    import argparse
    from argparse import ArgumentParser, _SubParsersAction
    from collections.abc import Mapping, Sequence

    from kb_mcp.sources.declaration import Source


def pruning_said(
    _arguments: argparse.Namespace, _settings: Mapping[str, object]
) -> tuple[str, ...]:
    """Say first that the chunks are the index's, then that a prune of the store follows."""
    return (
        "then: the chunks of the index as kb-mcp index left it get their vectors",
        "then: the vector cache keeps only the vectors that the index and eval's read",
    )


def register(subparsers: _SubParsersAction[ArgumentParser], _sources: Sequence[Source]) -> None:
    """Add ``embed`` to the command."""
    parser = subparsers.add_parser(
        "embed",
        help="give the index's chunks their vectors, then prune the vector cache",
        epilog=(
            "With --format json: `run`, the run's id, which refresh --resume takes, but"
            " for a run whose data directory does not exist, which records nothing, as its"
            " text says after the id;"
            " `ending` (done, failed, interrupted); `counts`, null when nothing was filled:"
            " `index`, its path; `model`, the one that embedded; `chunks`, those that"
            " the index holds; `documents`, its documents; `skipped`, how many files it"
            " lacks; `added` and `removed`, the chunks; `embedded`, the texts embedded now;"
            " `found`, those that the vector cache held; `unchanged`, whether nothing was"
            " written; `pruned`, what the prune of the vector cache kept and deleted, or why"
            " it did not prune; `problems`, each document with a chunk refused and each file"
            " that the index lacks, or why nothing was filled, and `warnings`, a mirror"
            " changed since the index, each with its `where` and `reason`."
        ),
    )
    actions, flags = add_run_options(parser, yes=True, remote=True)
    parser.set_defaults(
        command=Command(
            EMBED,
            "kb_mcp.cli.commands.index",
            reads=("data_dir", "model", "chunking", "embedding_url", "embedding_api_key"),
            flags=flags,
            actions=actions,
            writes=True,
            refused=endpoint_elsewhere,
            described=pruning_said,
            stages=(EMBED,),
        )
    )
