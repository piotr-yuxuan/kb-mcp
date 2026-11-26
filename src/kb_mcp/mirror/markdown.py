"""The mirror's Markdown: each document's front matter, its rules, and its text written and read.

``dump`` writes what ``load`` reads, so that the two agree on every key, type and quotation.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Self

import yaml
from pydantic import model_validator

from kb_mcp.kernel import names
from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.kernel.names import RefusedError, require
from kb_mcp.kernel.records import Record

if TYPE_CHECKING:
    from collections.abc import Sequence

# The role of a meeting's participants and a transcript's speakers. A document that names
# a participant names no other role, so that a read's front matter, which is never cut,
# names one kind's people alone, within the read's budget.
PARTICIPANT = "participant"
# The roles that a person can hold in a document, in the order that the mirror gives them;
# those that one person alone holds; the relations of a meeting and its transcript.
ROLES = ("author", "creator", "assignee", "commenter", PARTICIPANT)
SOLE = frozenset({"author", "creator", "assignee"})
RELATIONS = ("transcript", "summary")
TIME = "%Y-%m-%dT%H:%M:%SZ"
OPENING, CLOSING = "---\n", "\n---\n"
# Characters that show nothing, reorder what is shown, or cannot be written, but tab and
# line feed: controls, format characters, lone surrogates, private use and unassigned code
# points, and the variation selectors supplement; line and paragraph separators.
INVISIBLE = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
KEPT = frozenset("\t\n")
VARIATION_SUPPLEMENT = range(0xE0100, 0xE01F0)
SEPARATORS = frozenset({"Zl", "Zp"})


def visible(text: str) -> str:
    """Drop what shows nothing, reorders what is shown or cannot be written; U+2028/9 are spaces."""
    return "".join(
        " " if category in SEPARATORS else char
        for char in text
        if ((category := unicodedata.category(char)) not in INVISIBLE or char in KEPT)
        and ord(char) not in VARIATION_SUPPLEMENT
    )


def one_line(text: str) -> str:
    """Make a text one visible line: line breaks of any kind become spaces."""
    return visible(" ".join(text.splitlines()))


def in_utc(*moments: datetime) -> bool:
    """Say whether every moment is in UTC."""
    return all(moment.utcoffset() == timedelta(0) for moment in moments)


def document_id(source: str, identifier: str) -> str:
    """Write a document id as a parent and a link name a document: ``<source>:<id>``."""
    return f"{source}:{identifier}"


def scope_name(scope_type: str, key: str) -> str:
    """Write a scope as a document names the one that holds it: ``<scope type>:<key>``."""
    return f"{scope_type}:{key}"


class Mention(Record):
    """One role that one document gives to one name, as its source writes the name.

    ``identity`` is ``<issuer>:<value>``, None where the source gives none; ``at``, a
    commenter's comment times.
    """

    role: str
    name: str
    identity: str | None = None
    at: tuple[datetime, ...] = ()

    @model_validator(mode="after")
    def check_mention(self) -> Self:
        """Refuse a role off ROLES, an empty or broken text, an identity or ``at`` off its rule."""
        if self.role not in ROLES:
            message = "role: not one of the roles"
            raise RefusedError(message)
        texts = [text for text in (self.name, self.identity) if text is not None]
        if any(text.splitlines() != [text] for text in texts):
            message = "name, identity: empty, or with a line break"
            raise RefusedError(message)
        if self.identity is not None:
            require(names.IDENTITY, self.identity, "identity")
        if bool(self.at) != (self.role == "commenter"):
            message = "at: only and always for a commenter"
            raise RefusedError(message)
        if not in_utc(*self.at) or list(self.at) != sorted(self.at):
            message = "at: a time not in UTC, or out of order"
            raise RefusedError(message)
        return self


class SourceFile(Record):
    """What a source's file of the mirror says beside its documents.

    The roles that each document type takes, in ROLES' order; its containers, which have no
    body; and each scope's as-of time that is known.
    """

    roles: Mapping[str, tuple[str, ...]]
    containers: tuple[str, ...] = ()
    as_of: Mapping[str, datetime]

    @model_validator(mode="after")
    def check_source_file(self) -> Self:
        """Refuse a type or a scope off its rule, roles off ROLES, a container not a type."""
        for name, roles in self.roles.items():
            require(names.TYPE_NAME, name, "roles")
            if not set(roles) <= set(ROLES) or list(roles) != sorted(set(roles), key=ROLES.index):
                message = "roles: not of the roles, or out of their order"
                raise RefusedError(message)
        if not set(self.containers) <= self.roles.keys():
            message = "containers: not one of the types"
            raise RefusedError(message)
        for scope in self.as_of:
            require(names.SCOPE, scope, "as_of")
        if not in_utc(*self.as_of.values()):
            message = "as_of: a time not in UTC"
            raise RefusedError(message)
        return self


class Link(Record):
    """A link from a document to another of the mirror: the relation, and the other's id."""

    relation: str
    document: str

    @model_validator(mode="after")
    def check_link(self) -> Self:
        """Refuse a relation not in RELATIONS, and a document off DOCUMENT_ID."""
        if self.relation not in RELATIONS:
            message = "relation: not one of the relations"
            raise RefusedError(message)
        require(names.DOCUMENT_ID, self.document, "document")
        return self


class FrontMatter(Record):
    """The front matter of one document of the mirror, its fields in the order they are written.

    Every text is one line; a key that does not apply to a document is None.
    """

    source: str
    type: str
    id: str
    key: str | None
    title: str
    scope: str
    status: str
    subtype: str | None
    labels: tuple[str, ...]
    people: tuple[Mention, ...]
    parent: str | None
    links: tuple[Link, ...]
    created: datetime
    updated: datetime
    version: int | None
    revision: str
    url: str | None
    breadcrumb: tuple[str, ...]

    @model_validator(mode="after")
    def check_front_matter(self) -> Self:
        """Refuse what the layout's table rules out for every source."""
        require(names.SOURCE_NAME, self.source, "source")
        require(names.TYPE_NAME, self.type, "type")
        require(names.IDENTIFIER, self.id, "id")
        require(names.SCOPE, self.scope, "scope")
        require(names.REVISION_NAME, self.revision, "revision")
        if self.key is not None:
            require(names.ISSUE_KEY, self.key, "key")
        if self.parent is not None:
            require(names.DOCUMENT_ID, self.parent, "parent")
        texts = [self.title, self.status, self.url, self.subtype, *self.labels, *self.breadcrumb]
        if any(text and text.splitlines() != [text] for text in texts):
            message = "a text holds a line break"
            raise RefusedError(message)
        if not in_utc(self.created, self.updated):
            message = "a time not in UTC"
            raise RefusedError(message)
        held = [
            (each.role,) if each.role in SOLE else (each.role, each.name, each.identity)
            for each in self.people
        ]
        order = [ROLES.index(each.role) for each in self.people]
        roles = {each.role for each in self.people}
        if (
            len(set(held)) != len(held)
            or (PARTICIPANT in roles and len(roles) > 1)
            or order != sorted(order)
        ):
            message = (
                "people: a second author, creator or assignee, a commenter or a participant"
                " twice, a participant beside another role, or out of the order of the roles"
            )
            raise RefusedError(message)
        itself = document_id(self.source, self.id)
        if self.parent == itself:
            message = "parent: the document itself"
            raise RefusedError(message)
        links = [(link.relation, link.document) for link in self.links]
        if len(set(links)) != len(links) or any(other == itself for _, other in links):
            message = "links: a link to the document itself, or one given twice"
            raise RefusedError(message)
        return self

    @property
    def ref(self) -> str:
        """Name the document as answers cite it: ``<source>:<key>``, else ``<source>:<id>``."""
        return f"{self.source}:{self.key or self.id}"

    @property
    def author(self) -> str | None:
        """Name the person whose role is author, if any."""
        return next((each.name for each in self.people if each.role == "author"), None)

    @property
    def creator(self) -> str | None:
        """Name the person whose role is creator, if any."""
        return next((each.name for each in self.people if each.role == "creator"), None)

    @property
    def assignee(self) -> str | None:
        """Name the person whose role is assignee, if any."""
        return next((each.name for each in self.people if each.role == "assignee"), None)


KEYS = list(FrontMatter.model_fields)
# The keys that files prepared before scopes were named hold, which ``load`` reads until
# every file has been prepared once since.
FORMER_KEYS = [
    *("source", "type", "id", "key", "title", "space", "project", "status", "issue_type"),
    *("labels", "people", "links", "created", "updated", "version", "revision", "url"),
    *("breadcrumb", "fetched_at"),
]


class Dumper(yaml.SafeDumper):
    """YAML's safe dumper, which writes each person and link of the front matter on one line."""


def flow(dumper: Dumper, record: Mention | Link) -> yaml.MappingNode:
    """Write a person or a link on one line, its fields in order, those of no value left out."""
    values = {
        name: [each.astimezone(UTC).strftime(TIME) for each in value]
        if isinstance(value, tuple)
        else value
        for name in type(record).model_fields
        if (value := getattr(record, name)) not in (None, ())
    }
    return dumper.represent_mapping("tag:yaml.org,2002:map", values, flow_style=True)


Dumper.add_representer(Mention, flow)
Dumper.add_representer(Link, flow)


def dump(front_matter: FrontMatter, body: str) -> str:
    """Write a document: its front matter, times in UTC to the second, a blank line, its body."""
    values: dict[str, object] = {}
    for key in KEYS:
        value = getattr(front_matter, key)
        if isinstance(value, datetime):
            value = value.astimezone(UTC).strftime(TIME)
        values[key] = list(value) if isinstance(value, tuple) else value
    text = yaml.dump(values, Dumper=Dumper, sort_keys=False, allow_unicode=True, width=1_000_000)
    return f"{OPENING}{text}{CLOSING.lstrip()}\n{body}"


def in_order(entry: Fields, names: Sequence[str]) -> None:
    """Refuse, by its place, an entry of a list whose fields are other than ``names`` in order."""
    if list(entry.value) != [name for name in names if name in entry.value]:
        message = f"{entry.path}: fields other than {', '.join(names)}, or out of order"
        raise RepresentationError(message)


def load(text: str, path: str) -> tuple[FrontMatter, str]:
    """Read a document that ``dump`` wrote, refusing by ``path`` and key anything else.

    Until every file is prepared again, a person's ``account`` reads as an Atlassian
    identity, and a front matter of FORMER_KEYS as today's.
    """
    end = text.find(CLOSING, len(OPENING) - 1)
    if not text.startswith(OPENING) or end < 0:
        message = f"{path}: no front matter"
        raise RepresentationError(message)
    try:
        values = yaml.safe_load(text[len(OPENING) : end + 1])
    except yaml.YAMLError:
        values = None
    if type(values) is not dict or list(values) not in (KEYS, FORMER_KEYS):
        # The mirror's keys that it lacks, never the file's own: those could be content.
        lacking = [key for key in KEYS if type(values) is dict and key not in values]
        message = f"{path}: front matter without exactly the mirror's keys, in order" + (
            f", without {', '.join(lacking)}" if lacking else ""
        )
        raise RepresentationError(message)
    fields, former = Fields(values, path), list(values) == FORMER_KEYS
    people = []
    for person in fields.objects("people"):
        held = "account" if "account" in person.value else "identity"
        in_order(person, ["role", "name", held, "at"])
        value = person.text(held) if held in person.value else None
        # The times are read as fields at[0], at[1]..., so that each refusal names its place.
        at = person.texts("at") if "at" in person.value else None
        if at == ():
            message = f"{person.path}.at: empty"
            raise RepresentationError(message)
        times = Fields({f"at[{index}]": each for index, each in enumerate(at or ())}, person.path)
        with person.refusals():
            people.append(
                Mention(
                    role=person.text("role"),
                    name=person.text("name"),
                    identity=f"{names.ATLASSIAN_ISSUER}:{value}" if held == "account" else value,
                    at=tuple(times.time(name) for name in times.value),
                )
            )
    source, links = fields.text("source"), []
    for link in fields.objects("links"):
        held = "ref" if former else "document"
        in_order(link, ["relation", held])
        other = link.text(held)
        with link.refusals():
            links.append(
                Link(
                    relation=link.text("relation"),
                    document=document_id(source, other) if former else other,
                )
            )
    if former:
        named = [
            scope_name(each, key)
            for each in ("space", "project")
            if (key := fields.optional_text(each))
        ]
        scope = (named or [scope_name(names.WORKLOG_SCOPE_TYPE, source)])[0]
        subtype, parent = "issue_type", None
    else:
        scope, subtype, parent = fields.text("scope"), "subtype", fields.optional_text("parent")
    with fields.refusals():
        front_matter = FrontMatter(
            source=source,
            type=fields.text("type"),
            id=fields.text("id"),
            key=fields.optional_text("key"),
            title=fields.text("title"),
            scope=scope,
            status=fields.text("status"),
            subtype=fields.optional_text(subtype),
            labels=fields.texts("labels"),
            people=tuple(people),
            parent=parent,
            links=tuple(links),
            created=fields.time("created"),
            updated=fields.time("updated"),
            version=fields.optional_integer("version"),
            revision=fields.text("revision"),
            url=fields.optional_text("url"),
            breadcrumb=fields.texts("breadcrumb"),
        )
    return front_matter, text[end + len(CLOSING) :].removeprefix("\n")
