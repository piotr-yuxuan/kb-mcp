"""What cannot be done."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


class RefusedError(Exception):
    """Something that cannot be done, said to whoever asked for it, with what to do instead.

    `among` are values to choose from that others wrote, such as names: whoever passes the
    refusal on to an agent marks them.
    """

    def __init__(self, message: str, among: Iterable[str] = ()) -> None:
        """Take what to say, and what there is to choose from."""
        super().__init__(message)
        self.message = message
        self.among = tuple(among)

    def __str__(self) -> str:
        """Say it whole, to somebody who knows what to make of it."""
        return self.message + (f" There is {'; '.join(self.among)}." if self.among else "")
