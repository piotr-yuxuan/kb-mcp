"""What runs share: how the index is built, the embedding endpoint, and the library answering.

No module of the MCP SDK is imported here, so that a run answering on the command line
does not pay for it.
"""

from __future__ import annotations

import contextlib
import functools
from typing import TYPE_CHECKING

from kb_mcp.kernel.names import EMBEDDINGS, RERANKING
from kb_mcp.mcp.app.tools import Library
from kb_mcp.search.adapters.embedding import connect
from kb_mcp.search.adapters.model_api import Endpoint, endpoint
from kb_mcp.search.adapters.reranking import SEARCH, rerank
from kb_mcp.search.app.indexing import Indexing
from kb_mcp.search.app.meaning import Meaning
from kb_mcp.search.app.reranking import Reranking

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Iterator

    from kb_mcp.config.settings import Settings
    from kb_mcp.search.adapters.sqlite_index import SqliteIndex


def open_endpoint(arguments: argparse.Namespace, settings: Settings) -> Endpoint:
    """Open the setting's embedding endpoint as this run allows; raise SettingsError if not."""
    key = settings.embedding_api_key
    return endpoint(
        settings.embedding_url,
        key.get_secret_value() if key else None,
        EMBEDDINGS,
        remote_allowed=arguments.allow_remote_embeddings,
    )


def indexing_of(settings: Settings, opening: Callable[[], Endpoint] | None) -> Indexing:
    """Say how a run builds the index, from its settings.

    By words alone when ``opening`` is None; else with the setting's model, through the
    endpoint that ``opening`` opens once the build begins.
    """
    return Indexing(
        docs=settings.docs,
        index=settings.index,
        vectors=settings.vectors,
        evaluation_indexes=settings.evaluation_indexes,
        aliases=settings.aliases,
        model=settings.model,
        chunking=settings.chunking,
        endpoint=opening,
    )


@contextlib.contextmanager
def library_of(
    arguments: argparse.Namespace, settings: Settings, index: SqliteIndex
) -> Iterator[Library]:
    """Give the library over ``index`` that the settings make, its servers open while it is.

    The lexical mode never opens the embedding endpoint, nor reranking off the reranking
    server.
    """
    opened = None if settings.search_mode == "lexical" else open_endpoint(arguments, settings)
    with opened or contextlib.nullcontext(), contextlib.ExitStack() as stack:
        meaning = None if opened is None else Meaning(functools.partial(connect, opened))
        reranking = None
        if settings.rerank.enabled:
            reranker = stack.enter_context(
                endpoint(settings.rerank.url, None, RERANKING, remote_allowed=False)
            )
            score = functools.partial(rerank, reranker, settings.rerank.model, bounds=SEARCH)
            reranking = Reranking(score, settings.rerank.depth, gated=settings.rerank.gated)
        yield Library(index, settings.docs, meaning, settings.search_mode, reranking)
