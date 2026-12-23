"""A conversation, and how it is written: its messages in groups, each group under a heading.

The rules are docs/reference/data-layout.md's, "Conversations". Every line of a message is
quoted, so that none passes for a heading, a fence or another message's line. Pure: the
texts given are visible already, and the names and the title one line each.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from functools import cached_property

from kb_mcp.kernel.records import Record

# A group's most characters, of its messages' lines and the blank line between two, but a
# longer message alone.
GROUP = 900
# What Markdown would read as markup in a name.
MARKUP = re.compile(r"[\\`*_\[\]<>&~|]")
# A word that could be a message's mark, as the index cuts words, in either case.
MARK = re.compile(r"(?<![^\W_])[mM]([A-Za-z0-9]{1,64})(?![^\W_])")


class Author(Record):
    """Who posted a message: a person, or an application such as a bot."""

    name: str
    identity: str | None  # "<issuer>:<value>", where the archive knows it
    person: bool


class Message(Record):
    """What one author posted at one moment; once deleted, its time and any known author."""

    id: str
    published: datetime
    author: Author | None
    text: str | None  # None once deleted
    updated: datetime | None  # the last edit that the text reflects
    answers: str | None  # the id of the one message that it answers
    thread: str | None  # the id of its thread's root


class Conversation(Record):
    """One conversation of an archive: its files by period, each its messages in order."""

    id: str
    title: str
    type: str
    as_of: datetime
    url: str | None
    periods: Mapping[str, tuple[Message, ...]]
    revisions: Mapping[str, str]  # each file's, the digest of its bytes, by its period

    @cached_property
    def held(self) -> dict[str, tuple[str, Message]]:
        """Give each message by its id, with the period whose file holds it."""
        return {each.id: (period, each) for period, found in self.periods.items() for each in found}

    @cached_property
    def marked(self) -> frozenset[str]:
        """Give the ids of the messages held in one case, as the index compares words."""
        return frozenset(map(str.lower, self.held))

    def titled(self, period: str) -> str:
        """Name a period's document: the conversation's title, then its first and last days."""
        messages = self.periods[period]
        days = dict.fromkeys(f"{messages[at].published:%Y-%m-%d}" for at in (0, -1))
        return f"{self.title}, {' to '.join(days)}"

    def named(self, author: Author | None) -> str | None:
        """Write an author's name so that nothing in it is markup or a message's mark."""
        return None if author is None else MARKUP.sub(r"\\\g<0>", self.unmarked(author.name))

    def unmarked(self, text: str) -> str:
        """Take the ``m`` from each mark of a message held, so that words find its own line alone.

        Its own line is where a message's mark stands, and nowhere else.
        """
        return MARK.sub(lambda mark: mark[1] if mark[1].lower() in self.marked else mark[0], text)

    def answered(self, message: Message, period: str, source: str) -> str:
        """Say what a message answers: another message, else its thread; nothing if neither.

        A message of another file is a link to it; one of this file gives its day only when
        that is not the message's own.
        """
        way, other = "to", self.held.get(message.answers or "")
        if other is None and message.thread is not None:
            way, other = "in the thread of", self.held.get(message.thread)
            if other is None:
                return ", in an earlier thread"
        if other is None:
            return ""
        where, answered = other
        name, posted = self.named(answered.author) or "a deleted message", answered.published
        if where != period:
            target = f"{source}:{self.id}-{where}#{answered.id}"
            return f", {way} [{name}, {posted:%Y-%m-%d %H:%MZ}]({target})"
        day = "" if posted.date() == message.published.date() else f"{posted:%Y-%m-%d} "
        return f", {way} {name}, {day}{posted:%H:%MZ} ({answered.id})"

    def written(self, message: Message, period: str, source: str) -> str:
        """Write a message: its own line, which holds its mark, then its text, quoted."""
        name = self.named(message.author) or "A deleted message"
        line = f"**{name}**, {message.published:%Y-%m-%d %H:%MZ} `m{message.id}`"
        if message.text is None:
            return f"{line}: deleted"
        edited = "" if message.updated is None else f", edited {message.updated:%Y-%m-%d %H:%MZ}"
        lines = self.unmarked(message.text).split("\n")
        quoted = "\n".join(f"> {each}" if each else ">" for each in lines)
        return f"{line}{edited}{self.answered(message, period, source)}:\n{quoted}"

    def body(self, period: str, source: str) -> str:
        """Write a period's document, of ``source``: whole messages, in groups of one UTC day.

        A group ends before the message that would take its text past ``GROUP``.
        """
        groups: list[tuple[datetime, datetime, str]] = []  # its first and last times, its text
        for message in self.periods[period]:
            text, posted = self.written(message, period, source), message.published
            if groups:
                first, last, before = groups[-1]
                joined = f"{before}\n\n{text}"
                if last.date() == posted.date() and len(joined) <= GROUP:
                    groups[-1] = (first, posted, joined)
                    continue
            groups.append((posted, posted, text))
        parts = []
        for first, last, text in groups:
            times = dict.fromkeys(f"{moment:%H:%M}" for moment in (first, last))
            parts.append(f"## {first:%Y-%m-%d}, {' to '.join(times)}\n\n{text}\n")
        return "\n".join(parts)
