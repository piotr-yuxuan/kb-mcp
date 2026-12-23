"""What a connector declares, and a source: one configured instance of one connector.

Standard library alone, as ``--help`` imports every declaration (contract G).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    import re
    from collections.abc import Callable, Mapping
    from datetime import datetime, timedelta


def key_of(name: str, rule: re.Pattern[str]) -> Callable[[str], str]:
    """Return an argparse type that takes a scope's key by its rule, naming its scope type."""

    def check(text: str) -> str:
        if not rule.fullmatch(text):
            message = f"not a {name} key: {text!r}"
            raise argparse.ArgumentTypeError(message)
        return text

    return check


@dataclass(frozen=True)
class Option:
    """An option of a fetch: its flag, help, how its value is read, and any setting it replaces.

    ``parse`` reads the value as typed, as argparse's ``type`` does. ``setting`` names a list
    of the source's table that the flag, repeated, replaces for one run. ``absolute``, of the
    value as typed, None when not given, and the run's start, gives the value that a run
    records, one relative to that start, or left to it, made absolute; else the value given.
    """

    flag: str
    help: str
    parse: Callable[[str], object] = str
    setting: str | None = None
    absolute: Callable[[object, datetime], object] | None = None


@dataclass(frozen=True)
class DocumentType:
    """A connector's type of document: the front matter's ``type``, its copy store's folder.

    A ``container``, such as a folder, has no body: a title, a place in the tree, children.
    """

    name: str
    plural: str
    container: bool = False


@dataclass(frozen=True)
class ScopeType:
    """A type of scope: its name, its key's rule, how its documents are enumerated, its option.

    ``enumeration`` is how a fetch enumerates a scope's documents: listed whole, searched by
    update time, or read whole, in place. Without a key's rule it has one scope, the whole
    source, keyed by its name. ``option`` replaces for one run the table's list of keys that
    its ``setting`` names. ``whole_read_every``, for one searched by update time, which sees
    no deletion, is how long after a scope's last whole read a fetch reads it whole again.
    """

    name: str
    key: re.Pattern[str] | None
    enumeration: Literal["listed", "searched", "in place"]
    document_types: tuple[DocumentType, ...]
    option: Option | None = None
    whole_read_every: timedelta | None = None


@dataclass(frozen=True)
class Connector:
    """The code that reads one kind of origin: its scope types, its source's settings, its stages.

    ``help`` opens the group of each of its sources in the help of ``fetch`` and ``prepare``.
    ``scope_types`` are all that it reads, whole; ``options``, its fetch's own, beside
    theirs. ``settings`` are its table's, in order, the first saying what a source covers.
    ``location``, if any, is the setting that says where a source is, such as its site,
    without which it is neither signed in to nor its documents given an address there. By
    module path, which a run loads, one that does not load raising as a programmer's error:
    ``table_path``, the table's Pydantic model; ``preparers``, the modules that write a
    source's documents, in order; ``fetcher``, the one that brings its origin's changes into
    its store, None for a connector read in place; ``login``, the run of ``kb-mcp login``,
    which takes the settings, the sources to sign in, each with its location, the browser's
    path and ``extensions``, and gives a record of each site signed in to and whether every
    sign-in completed, having said why not; ``checks``, ``doctor``'s, which takes the
    settings and the sources configured and gives a ``Check`` each. The light checks, pure,
    asked before anything is asked of the user, take a source and every setting's value by
    dotted path: ``refused`` says why no run of it can go on, failing its unit of a fetch
    alone or refusing a run naming it, else None; ``left_by_login``, whether a login that
    names no source leaves it, as a session would serve it nothing; ``unapplied``, given its
    options' values too, what its run does not apply of the settings, by setting, and why;
    ``described``, given the same, the lines that a run's echo says of it;
    ``options_refused``, given the options' values alone, by flag, None when not given, why
    no run can go on with them, refusing it, or None. ``instruction``, if any, is what the
    server tells agents of the documents of its sources.
    """

    name: str
    help: str
    scope_types: tuple[ScopeType, ...]
    settings: tuple[str, ...]
    table_path: str
    preparers: tuple[str, ...]
    fetcher: str | None = None
    location: str | None = None
    login: str | None = None
    left_by_login: Callable[[Source, Mapping[str, object]], bool] | None = None
    checks: str | None = None
    options: tuple[Option, ...] = ()
    refused: Callable[[Source, Mapping[str, object]], str | None] | None = None
    options_refused: Callable[[Mapping[str, object]], str | None] | None = None
    unapplied: (
        Callable[[Source, Mapping[str, object], Mapping[str, object]], Mapping[str, str]] | None
    ) = None
    described: (
        Callable[[Source, Mapping[str, object], Mapping[str, object]], tuple[str, ...]] | None
    ) = None
    instruction: str = ""

    @property
    def document_types(self) -> tuple[DocumentType, ...]:
        """Give the document types of its scope types, in their order."""
        return tuple(each for scope_type in self.scope_types for each in scope_type.document_types)

    @property
    def flags(self) -> dict[str, Option]:
        """Give its options by flag, each once: its scope types', then its own."""
        options = (each.option for each in self.scope_types if each.option is not None)
        return {option.flag: option for option in (*options, *self.options)}


@dataclass(frozen=True)
class Source:
    """One configured instance of one connector: its table, folders, front matter's ``source``."""

    name: str
    connector: Connector

    def path(self, setting: str) -> str:
        """Give one of its settings by its path, joined by dots: ``sources.<name>.<setting>``."""
        return f"sources.{self.name}.{setting}"

    @property
    def paths(self) -> tuple[str, ...]:
        """Give its connector's settings by their paths, in their order, but ``connector``."""
        return tuple(map(self.path, self.connector.settings))

    @property
    def keeps_scopes(self) -> bool:
        """Say whether its store keeps scopes that its settings may not name: scopes by key."""
        keyed = any(each.key is not None for each in self.connector.scope_types)
        return self.connector.fetcher is not None and keyed

    def refusal(self, settings: Mapping[str, object]) -> str | None:
        """Say why its settings, by path, let no run of it go on, by its connector's ``refused``."""
        refused = self.connector.refused
        return None if refused is None else refused(self, settings)

    def unlocated(self, settings: Mapping[str, object]) -> str | None:
        """Say that its location, such as its site, is not set, naming that setting: else None."""
        location = self.connector.location
        if location is None or settings[self.path(location)] is not None:
            return None
        return f"{self.path(location)}: not set; add it to the settings"

    def prepared_by_default(self, settings: Mapping[str, object]) -> bool:
        """Say whether it holds documents to prepare: it keeps scopes, or is configured."""
        return self.keeps_scopes or bool(settings[self.paths[0]])
