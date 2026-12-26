"""A file of names and of whose they are, which I wrote by hand or keep from another copy.

It is TOML, a line for each thing that I say: on its left a name or an identity, and on its right
who that is, or a list of several. The file `aliases.toml` of the program before this one is such.
"""

from __future__ import annotations

import json
import tomllib
from typing import TYPE_CHECKING

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


def read(path: Path) -> list[tuple[str, str]]:
    """Read what a file says, or say where it goes wrong: each time a name, and whose it is."""
    try:
        said = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        message = f"{path} cannot be read: {error.strerror}."
        raise RefusedError(message) from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError) as error:
        line = getattr(error, "lineno", None)
        message = f"{path} is not in TOML{f', at line {line}' if line else ''}."
        raise RefusedError(message) from None
    pairs = []
    for name, whose in said.items():
        several = whose if isinstance(whose, list) else [whose]
        if not all(isinstance(one, str) for one in several):
            message = f"{path}: what stands for {name} is not a text, nor a list of texts."
            raise RefusedError(message)
        pairs += [(name, one) for one in several]
    return pairs


def written(said: Iterable[tuple[str, str]]) -> str:
    """Write what I said of names in the form that is read here."""
    whose: dict[str, list[str]] = {}
    for name, one in said:
        whose.setdefault(name, []).append(one)
    lines = (
        f"{json.dumps(name, ensure_ascii=False)} ="
        f" {json.dumps(some if len(some) > 1 else some[0], ensure_ascii=False)}"
        for name, some in whose.items()
    )
    # TOML writes a text as JSON does, but for this one character, which it wants escaped.
    return "\n".join(lines).replace("\x7f", r"\u007f")
