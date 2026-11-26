"""Progress: how far a run's long tasks are, as events and as bars that a display draws.

It draws nothing and imports no Rich (contract H), so that what reports progress neither.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import structlog

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

# The fewest seconds between two events progress of a task, but before its last.
HEARTBEAT = 10.0


def remaining(done: float, total: float | None, elapsed: float) -> float | None:
    """Say the seconds that a task has left at its pace; None if its total or pace is unknown."""
    if total is None or done <= 0:
        return None
    return max(total - done, 0) * elapsed / done


class Display(Protocol):
    """What draws the tasks' bars, each known by the id that it gives as it begins one."""

    def bar(self, what: str, total: int | None) -> int:
        """Begin the bar of the task ``what``, of ``total`` items, None if unknown; give its id."""

    def show(self, bar: int, done: int, item: str) -> None:
        """Show on the bar ``bar`` how many items are done, and the item that the task is at."""

    def close(self, bar: int) -> None:
        """Take the bar ``bar`` away, its task ended."""


# The display of the tasks begun now: None until ``drawn`` installs one.
DISPLAY = ContextVar[Display | None]("display", default=None)


@dataclass
class Task:
    """A task under way: its items done, of ``total`` if known, the item it is at, ``said`` when."""

    what: str
    total: int | None
    display: Display | None
    bar: int
    clock: Callable[[], float]
    began: float
    said: float
    done: int = 0
    item: str = ""

    def advance(self, count: int = 1) -> None:
        """Count ``count`` more items done; log ``progress`` if 10 s passed since it last did."""
        self.done += count
        self.show()
        now = self.clock()
        if now - self.said >= HEARTBEAT:
            self.say(now)

    def each[T](self, items: Iterable[T], name: Callable[[T], str]) -> Iterator[T]:
        """Give each item, shown by its ``name``, counted done once the next is asked for."""
        for item in items:
            self.item = name(item)
            self.show()
            yield item
            self.advance()

    def show(self) -> None:
        """Show on the task's bar, if it has one, its items done and the item that it is at."""
        if self.display is not None:
            self.display.show(self.bar, self.done, self.item)

    def say(self, now: float) -> None:
        """Log ``progress``: the items done, of how many, and the whole seconds left."""
        self.said = now
        left = remaining(self.done, self.total, now - self.began)
        structlog.get_logger(__name__).info(
            "progress",
            task=self.what,
            done=self.done,
            total=self.total,
            remaining=None if left is None else round(left),
        )


@contextmanager
def task(
    what: str, total: int | None = None, clock: Callable[[], float] = time.monotonic
) -> Iterator[Task]:
    """Report the progress of the task ``what`` within: its bar, if drawn, and its events.

    It logs ``progress`` every 10 s at most and at its end, however it ends.
    """
    began, display = clock(), DISPLAY.get()
    bar = 0 if display is None else display.bar(what, total)
    progress = Task(what, total, display, bar, clock, began, began)
    try:
        yield progress
    finally:
        if display is not None:
            display.close(bar)
        progress.say(clock())


@contextmanager
def drawn(display: Display) -> Iterator[None]:
    """Draw on ``display`` the bars of the tasks begun within."""
    installed = DISPLAY.set(display)
    try:
        yield
    finally:
        DISPLAY.reset(installed)
