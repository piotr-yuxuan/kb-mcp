"""Person: which names are of one human, so that a question about somebody reaches all of them.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING

from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import parted, whole_name

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Iterable

ACCENTS = re.compile("[\u0300-\u036f]")
# How many names are told to somebody who asked for one that nobody bears.
NEAR = 10

TABLES = """
CREATE TABLE IF NOT EXISTS person_mention (
    ref TEXT NOT NULL, name TEXT NOT NULL, bare TEXT NOT NULL, identity TEXT NOT NULL,
    PRIMARY KEY (ref, name, identity)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS person_joined (
    one TEXT NOT NULL, other TEXT NOT NULL, PRIMARY KEY (one, other)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS person_meant (
    bare TEXT PRIMARY KEY, name TEXT NOT NULL, whom TEXT NOT NULL
) STRICT;
"""


def bare(name: str) -> str:
    """Give what two spellings of one name share: neither case, nor accents, nor spaces.

    Mentions are kept under it: whoever changes it raises `made_by` in every reader.
    """
    parted = unicodedata.normalize("NFKD", name.casefold())
    # Of other scripts, a mark tells letters apart, and is no accent.
    return " ".join(ACCENTS.sub("", parted).casefold().split())


def known_by(name: str, identity: str | None) -> str:
    """Give the one thing by which a mention is found again: an identity, or a name by nobody."""
    return identity or whole_name("", bare(name))


@dataclass(frozen=True, slots=True)
class Person:
    """One person: their names, their identities, and all that they are known by in a mention.

    `perhaps` holds the names without an identity that could be theirs, and could be another's.
    """

    names: tuple[str, ...]
    identities: tuple[str, ...]
    known_by: frozenset[str]
    perhaps: tuple[str, ...] = ()

    def __str__(self) -> str:
        """Give their first name, and the identities to ask by."""
        known = f" ({', '.join(self.identities)})" if self.identities else ""
        return f"{self.names[0]}{known}"


class Persons:
    """The mentions of the sources and what I said of them, kept in the tables of a database."""

    def __init__(self, kept: sqlite3.Connection) -> None:
        """Take the database, which the caller opens."""
        self._kept = kept
        kept.executescript(TABLES)

    def meet(self, ref: str, mentions: Iterable[tuple[str, str | None]]) -> None:
        """Take note of whom a document mentions, by name and identity, and of nobody else there."""
        self.take_out(ref)
        self._kept.executemany(
            "INSERT OR IGNORE INTO person_mention VALUES (?, ?, ?, ?)",
            [(ref, name, bare(name), identity or "") for name, identity in mentions],
        )

    def take_out(self, ref: str) -> None:
        """Know of nobody that this document mentions them."""
        self._kept.execute("DELETE FROM person_mention WHERE ref = ?", (ref,))

    def join(self, one: str, other: str) -> None:
        """Say that two identities are one person."""
        for identity in (one, other):
            self._known(identity)
        self._kept.execute(
            "INSERT OR IGNORE INTO person_joined VALUES (?, ?)", sorted((one, other))
        )

    def mean(self, name: str, whom: str) -> None:
        """Say whom a name means where it stands without an identity: by identity, or by name."""
        if not self.ask(whom):
            message = f"{_unmet(whom)}: give a name or an identity of somebody who did."
            raise RefusedError(message)
        self._kept.execute(
            "INSERT OR REPLACE INTO person_meant VALUES (?, ?, ?)", (bare(name), name, whom)
        )

    def take_in(self, said: str, whose: str, before: set[str]) -> None:
        """Say what a line of a file of mine does: whom a name means, or whose an identity is.

        `before` holds the names of which the file has said so far whom they mean.
        """
        # A name may hold a colon as an identity does: a source gives it as a name, or a space
        # follows.
        if parted(said)[1][:1].strip() and not self._told().knows(bare(said)):
            self.join(said, whose)
            return
        if bare(said) in before:
            message = (
                f"An earlier line of this file says whom {said} means, and a name means one person."
                " Keep one of the two; if both are one person, join their identities on another"
                " line."
            )
            raise RefusedError(message)
        before.add(bare(said))
        self.mean(said, whose)

    def take_back(self, name: str, other: str | None = None) -> None:
        """Unsay one thing: whom a name means or, of two identities, that they are one person."""
        if other is None:
            gone = self._kept.execute("DELETE FROM person_meant WHERE bare = ?", (bare(name),))
        else:
            gone = self._kept.execute(
                "DELETE FROM person_joined WHERE one = ? AND other = ?", sorted((name, other))
            )
        if gone.rowcount == 0:
            message = f"You had not said that of {name}: see what you said with kb-mcp person."
            raise RefusedError(message)

    def said(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Give what I said: the identities that I joined, and whom each name means.

        Names come in the order in which I said them, as one may mean another that I had said.
        """
        joined = self._kept.execute("SELECT one, other FROM person_joined").fetchall()
        meant = self._kept.execute("SELECT name, whom FROM person_meant ORDER BY rowid").fetchall()
        return joined, meant

    def propose(self) -> list[tuple[Person, Person, tuple[str, str]]]:
        """Give each two persons who may be one, with the identities of theirs that bear one name.

        Two issuers may each know somebody by a number of its own; one issuer would not know them
        by two.
        """
        told = self._told()
        found = {}
        for _, identities in sorted(told.bearers.items()):
            for pair in combinations(sorted(identities), 2):
                one, other = map(told.one, pair)
                if one != other and len({parted(identity)[0] for identity in pair}) > 1:
                    found.setdefault((one, other), (told.person(one), told.person(other), pair))
        return list(found.values())

    def ask(self, said: str) -> tuple[Person, ...]:
        """Give one person, or those that the name could be, or nobody."""
        told = self._told()
        if told.bears(said):
            holders = frozenset({told.one(said)})
        elif told.knows(bare(said)):
            holders = told.holders(bare(said))
        else:
            holders = frozenset()
        found = (told.person(holder) for holder in _ordered(holders))
        # I may have said that a name means somebody whom no source mentions any more.
        return tuple(one for one in found if one.names)

    def one(self, said: str) -> Person:
        """Give the one person that a name or an identity is of, or refuse and say who it may be."""
        found = self.ask(said)
        if len(found) == 1:
            return found[0]
        if found:
            message = f"{said} may be any of {len(found)}: ask again by an identity."
            raise RefusedError(message, among=map(str, found))
        words = set(bare(said).split())
        names = self._kept.execute("SELECT DISTINCT name, bare FROM person_mention ORDER BY name")
        near = [name for name, bared in names if words.intersection(bared.split())][:NEAR]
        message = (
            f"{_unmet(said)}. A text may name them, or a program bear that name: ask with the name"
            " in the question."
        )
        raise RefusedError(message, among=near)

    def _known(self, identity: str) -> None:
        if not self._told().bears(identity):
            message = (
                f"No source says that {identity} is an identity: `kb-mcp person NAME` gives those"
                " of a name."
            )
            raise RefusedError(message)

    def _told(self) -> _Told:
        """Take in all that the sources mentioned and that I said."""
        told = _Told(
            meant=dict(self._kept.execute("SELECT bare, whom FROM person_meant").fetchall())
        )
        for name, bared, identity in self._kept.execute(
            "SELECT DISTINCT name, bare, identity FROM person_mention ORDER BY name"
        ):
            told.spelt[known_by(name, identity)][name] = None
            if identity:
                told.bearers[bared].add(identity)
            else:
                told.loose.add(bared)
        for one, other in self._kept.execute("SELECT one, other FROM person_joined"):
            told.joined[one].add(other)
            told.joined[other].add(one)
        return told


# A person, by all their identities; or, where they have none, by their name.
type _Holder = frozenset[str]


@dataclass(frozen=True, slots=True)
class _Told:
    """All that is known of names at one moment: `loose` ones stand somewhere without identity."""

    meant: dict[str, str]
    bearers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    loose: set[str] = field(default_factory=set)
    joined: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    spelt: dict[str, dict[str, None]] = field(default_factory=lambda: defaultdict(dict))

    def bears(self, identity: str) -> bool:
        """Say whether a source has mentioned this identity."""
        return any(identity in identities for identities in self.bearers.values())

    def knows(self, name: str) -> bool:
        """Say whether a source has mentioned this name, or I have said whom it means."""
        return name in self.bearers or name in self.loose or name in self.meant

    def one(self, identity: str) -> _Holder:
        """Give all the identities of the person that this one is of."""
        found: set[str] = set()
        waiting = [identity]
        while waiting:
            if (one := waiting.pop()) not in found:
                found.add(one)
                waiting.extend(self.joined.get(one, ()))
        return frozenset(found)

    def holders(self, name: str) -> frozenset[_Holder]:
        """Give each person that a name without an identity could be of."""
        passed: set[str] = set()
        while name in self.meant and name not in passed:
            passed.add(name)
            whom = self.meant[name]
            if self.bears(whom):
                return frozenset({self.one(whom)})
            name = bare(whom)
        if name in self.bearers:
            return frozenset(self.one(identity) for identity in self.bearers[name])
        return frozenset({frozenset({known_by(name, None)})})

    def person(self, holder: _Holder) -> Person:
        """Give a person whole, with the loose names that are theirs, and those that may be."""
        may_be = {name: self.holders(name) for name in sorted(self.loose)}
        theirs = [name for name, holders in may_be.items() if holders == {holder}]
        known = holder | {known_by(name, None) for name in theirs}
        return Person(
            names=tuple(dict.fromkeys(name for one in sorted(known) for name in self.spelt[one])),
            identities=tuple(sorted(one for one in holder if self.bears(one))),
            known_by=known,
            perhaps=tuple(
                spelt
                for name, holders in may_be.items()
                if holder in holders and len(holders) > 1
                for spelt in self.spelt[known_by(name, None)]
            ),
        )


def _unmet(said: str) -> str:
    return f"No source says that a person known as {said} wrote, said or took part in anything"


def _ordered(holders: Iterable[_Holder]) -> list[_Holder]:
    return sorted(holders, key=sorted)
