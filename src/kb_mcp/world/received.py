"""What comes from outside is parsed here, and never trusted to have a shape."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from traceback import walk_tb
from typing import TYPE_CHECKING, Any

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Iterator


def an_object(said: str | bytes, what: str) -> dict[str, Any]:
    """Give the JSON object that this is, or refuse it by its name and none of its words."""
    try:
        found = json.loads(said)
    except ValueError, RecursionError:
        found = None
    if not isinstance(found, dict):
        message = f"{what} is not a JSON object"
        raise RefusedError(message)
    return found


# The folder of this package, whose own files a refusal may name.
PACKAGE = Path(__file__).parents[1]


@contextmanager
def understood(what: str) -> Iterator[None]:
    """Refuse what has not the shape that is known, by the name of a field and no value.

    What this program does wrong looks the same: so the place where it was noticed is named.
    """
    try:
        yield
    except KeyError as error:
        message = f"what came for {what} has no field {error}"
        raise RefusedError(message) from None
    except (
        TypeError,
        ValueError,
        LookupError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as error:
        frames = walk_tb(error.__traceback__)
        places = [(Path(frame.f_code.co_filename), line) for frame, line in frames]
        path, line = [one for one in places if one[0].is_relative_to(PACKAGE)][-1]
        why = f"{type(error).__name__}, at {path.relative_to(PACKAGE)}, line {line}"
        message = f"what came for {what} has not the shape that this version knows ({why})"
        raise RefusedError(message) from None
