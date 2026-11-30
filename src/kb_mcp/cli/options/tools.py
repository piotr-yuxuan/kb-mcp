"""``search``, ``ask`` and ``read``'s declarations; ``cli.commands.tools`` runs each.

Each takes its tool's arguments as options, and none of its defaults: an option not
given is not passed, so that the tool's own default holds.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from kb_mcp.cli.domain.command import Command
from kb_mcp.cli.options._common import (
    add_embedding_options,
    add_output_options,
    add_settings_options,
    endpoint_by_meaning,
)
from kb_mcp.cli.options.serve import reranking_off
from kb_mcp.kernel.names import FORMATS

if TYPE_CHECKING:
    from argparse import ArgumentParser, _SubParsersAction
    from collections.abc import Mapping, Sequence

    from kb_mcp.sources.declaration import Source

# The sorts that search takes, as its tool's Sort names them; the tool's own module is
# too heavy to import here.
SORTS = ("relevance", "updated", "created")
# What the library reads, as serve's does; meaning reads the index's model, never the
# setting.
READS = (
    "data_dir",
    "search_mode",
    "embedding_url",
    "embedding_api_key",
    "rerank.enabled",
    "rerank.url",
    "rerank.model",
    "rerank.depth",
)
DEFAULT = "; by default, the tool's"
JSON = "With --format json: tool, the tool's name; text, its answer, as printed without it."


def filter_of(value: str) -> str:
    """Read --filter, KEY=VALUE, kept whole, so that the run's log leaves it out whole."""
    if "=" not in value:
        message = (
            f"{value!r} has no '=': write KEY=VALUE, KEY a key of the tools' filters,"
            " such as scope=space:ENG"
        )
        raise argparse.ArgumentTypeError(message)
    return value


def refused(arguments: argparse.Namespace, settings: Mapping[str, object]) -> str | None:
    """Refuse a filter's key given twice, as the tool takes one value each; then the endpoint."""
    keys = [each.partition("=")[0] for each in getattr(arguments, "filters", ())]
    if twice := sorted({key for key in keys if keys.count(key) > 1}):
        return f"--filter: {', '.join(twice)} given twice; give each key once"
    return endpoint_by_meaning(arguments, settings)


def register(subparsers: _SubParsersAction[ArgumentParser], _sources: Sequence[Source]) -> None:
    """Add ``search``, ``ask`` and ``read`` to the command."""
    unset = argparse.SUPPRESS
    search = subparsers.add_parser("search", help="print what the tool search answers", epilog=JSON)
    search.add_argument(
        "query", nargs="?", default=unset, help="the words; none lists by --sort updated or created"
    )
    search.add_argument("--sort", choices=SORTS, default=unset, help=f"the order{DEFAULT}")
    search.add_argument("--limit", type=int, default=unset, help=f"at most this many hits{DEFAULT}")
    ask = subparsers.add_parser("ask", help="print what the tool ask answers", epilog=JSON)
    ask.add_argument("question", help="the question, in words")
    ask.add_argument(
        "--max-passages", type=int, default=unset, help=f"at most this many passages{DEFAULT}"
    )
    for parser in (search, ask):
        parser.add_argument(
            "--filter",
            dest="filters",
            action="append",
            type=filter_of,
            default=unset,
            metavar="KEY=VALUE",
            help="narrow as the tool's filters do, each key once, such as scope=space:ENG",
        )
        parser.add_argument(
            "--cursor", default=unset, help="the cursor that the previous answer ended with"
        )
    read = subparsers.add_parser("read", help="print what the tool read answers", epilog=JSON)
    read.add_argument("ref", help="the document, as answers cite it, such as jira:PRB-12")
    read.add_argument("--section", type=int, default=unset, help="this section alone")
    read.add_argument("--offset", type=int, default=unset, help="from this character on")
    read.add_argument(
        "--find", default=unset, help="words: from where they are best held, not with --offset"
    )
    read.add_argument(
        "--max-chars", type=int, default=unset, help=f"at most this many characters{DEFAULT}"
    )
    # read asks no server, as reading a document neither embeds nor reranks: it reads
    # the data directory alone, and neither takes nor refuses the endpoint.
    for name, parser, unlogged, served in (
        ("search", search, ("query", "filters"), True),
        ("ask", ask, ("question", "filters"), True),
        ("read", read, ("ref", "find"), False),
    ):
        actions, flags = add_settings_options(parser)
        add_output_options(parser, result=False)
        parser.add_argument(
            "--format", choices=FORMATS, help="write the answer as text, or as one JSON document"
        )
        remote = (add_embedding_options(parser),) if served else ()
        parser.set_defaults(
            command=Command(
                name,
                "kb_mcp.cli.commands.tools",
                reads=READS if served else ("data_dir",),
                flags=flags,
                actions=(*actions, *remote),
                unapplied=reranking_off if served else None,
                refused=refused if served else None,
                unlogged=unlogged,
            )
        )
