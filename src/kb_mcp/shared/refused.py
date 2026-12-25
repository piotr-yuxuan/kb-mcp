"""What cannot be done."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


class RefusedError(Exception):
    """Something that cannot be done, said to whoever asked for it, with what to do instead.

    `among` is what others may have written: values to choose from, such as names, or a reason
    that names a file. Whoever passes the refusal on marks it.
    """

    def __init__(self, message: str, among: Iterable[str] = ()) -> None:
        """Take what to say, and what others wrote of it."""
        super().__init__(message)
        self.message = message
        self.among = tuple(among)

    def __str__(self) -> str:
        """Say it whole, with nothing marked."""
        return self.message + (f" There is {'; '.join(self.among)}." if self.among else "")
