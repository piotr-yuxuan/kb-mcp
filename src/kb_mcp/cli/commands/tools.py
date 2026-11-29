"""``search``, ``ask`` and ``read``: what the tool of the command's name answers, as text."""

from __future__ import annotations

import contextlib
import inspect
import sys
from typing import TYPE_CHECKING

import structlog

from kb_mcp.cli.commands._embedding import library_of
from kb_mcp.kernel.names import ExitStatus
from kb_mcp.mcp.app.tools import Library, UnanswerableError
from kb_mcp.observability.observed import printable
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.domain.indexes import UnavailableIndexError

if TYPE_CHECKING:
    import argparse

    from kb_mcp.config.settings import Loaded
    from kb_mcp.kernel.names import Detail


def run(arguments: argparse.Namespace, loaded: Loaded) -> tuple[ExitStatus, dict[str, str] | None]:
    """Call the tool of the command's name with the arguments given, the rest its defaults.

    The library is the one that ``serve`` makes of the settings, its method called
    itself, so that nothing of the server is recorded; a command declared without the
    endpoint's options, as ``cli.options.tools`` says which, opens none. The index is
    opened first: none, a file that cannot be read, or one that is no index that this
    version reads, exits 1, its reason saying which and what to do. What the tool cannot
    answer as asked exits 2, its message on stderr alone, never in the log file, as it
    may quote a query, a filter's value or a ref. The result: the tool, and its answer.
    """
    settings = loaded.settings
    tool = arguments.command.name
    index = SqliteIndex(settings.index)
    # Whether the file exists says which advice holds, as the index's own error does not.
    try:
        settings.index.open("rb").close()
        with index.reading():
            pass
    except FileNotFoundError:
        reason = f"no index at {settings.index}: build it with `kb-mcp index`"
    except OSError as error:
        reason = (
            f"{settings.index} cannot be read, {error.strerror}: check its permissions,"
            " or rebuild it with `kb-mcp index`"
        )
    except UnavailableIndexError as error:
        reason = str(error)
    else:
        reason = None
    if reason is not None:
        structlog.get_logger().error(f"{tool}.index_unavailable", reason=reason)
        return ExitStatus.FAILED, None
    parameters = inspect.signature(getattr(Library, tool)).parameters
    given = {name: value for name, value in vars(arguments).items() if name in parameters}
    if "filters" in given:
        given["filters"] = dict(each.partition("=")[::2] for each in given["filters"])
    opened = (
        library_of(arguments, settings, index)
        if hasattr(arguments, "allow_remote_embeddings")
        else contextlib.nullcontext(Library(index, settings.docs))
    )
    with opened as library:
        try:
            answer = getattr(library, tool)(**given)
        except UnanswerableError as error:
            structlog.get_logger().error(f"{tool}.refused")
            lines = str(error).splitlines()
            sys.stderr.writelines(f"{printable(line, width=sys.maxsize)}\n" for line in lines)
            return ExitStatus.REFUSED, None
    return ExitStatus.OK, {"tool": tool, "text": answer}


def text(result: dict[str, str], _detail: Detail) -> str:
    """Write the tool's answer as it gave it, then a newline."""
    return f"{result['text']}\n"
