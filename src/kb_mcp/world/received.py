"""What comes from outside is parsed here, and never trusted to have a shape."""

from __future__ import annotations

import json
from contextlib import contextmanager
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


@contextmanager
def understood(what: str) -> Iterator[None]:
    """Refuse what has not the shape that is known, by the name of a field and no value."""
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
        why = type(error).__name__
        message = f"what came for {what} has not the shape that this version knows ({why})"
        raise RefusedError(message) from None
