"""The fetch's records, pure: what the site gives, scopes and their coverage, absence, counts."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Literal, Self

from pydantic import (
    ConfigDict,
    Field,
    InstanceOf,
    field_serializer,
    model_serializer,
    model_validator,
)

from kb_mcp.kernel.names import IDENTIFIER, ISSUE_KEY, SOURCE_NAME, RefusedError, require
from kb_mcp.kernel.records import Record
from kb_mcp.sources.atlassian import (
    BLOGPOST,
    DEFAULT_MAX_FILE_MB,
    EPOCH,
    FIRST_FETCH,
    FOLDER,
    ISSUE,
    MAX_FILE_MB_FLAG,
    PAGE,
    PROJECT_KEY,
    SINCE_FLAG,
    SPACE_KEY,
    UNTIL_FLAG,
    Period,
    moment,
)
from kb_mcp.sources.declaration import DocumentType, ScopeType

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from pydantic import SerializerFunctionWrapHandler

    from kb_mcp.kernel.fields import Fields
    from kb_mcp.kernel.names import Detail
    from kb_mcp.sources.stages import SourceRun

# A path on the site, never another host's: one slash, no second one, no backslash, no
# control character.
SITE_PATH = re.compile(r"/(?![/\\])[^\s\\\x00-\x1f\x7f]*")
# A revision's name: a Confluence version, or a Jira update time in UTC.
REVISION = re.compile(r"[0-9]{6}|[0-9]{8}T[0-9]{6}\.[0-9]{6}Z")


def version_revision(version: int) -> str:
    """Name a Confluence version, padded so that names sort as versions do."""
    return f"{version:06d}"


def time_revision(updated: datetime) -> str:
    """Name a state by its update time in UTC, so that names sort as times do."""
    return updated.astimezone(UTC).strftime("%Y%m%dT%H%M%S.%fZ")


class SiteUser(Record):
    """Someone named in content: the account id is stable; the name, when given, is not."""

    account_id: str
    display_name: str | None = None


class Space(Record):
    """A Confluence space."""

    id: str
    key: str
    name: str

    @model_validator(mode="after")
    def check_space(self) -> Self:
        """Refuse an id or a key that could not name a folder."""
        require(IDENTIFIER, self.id, "id")
        require(SPACE_KEY, self.key, "key")
        return self


class Folder(Record):
    """A Confluence folder: a container, a node of the space's tree with a title and no body."""

    document_type: ClassVar[DocumentType] = FOLDER

    id: str
    title: str
    status: str | None = None
    created: datetime | None = None
    updated: datetime | None = None
    version: int | None = None
    parent_id: str | None = None
    parent_type: str | None = None  # a page or a folder, as for a page

    @model_validator(mode="after")
    def check_folder(self) -> Self:
        """Refuse an id that could not name a node."""
        require(IDENTIFIER, self.id, "id")
        return self


class Attachment(Record):
    """A file attached to a page, a blog post or an issue."""

    id: str
    filename: str
    media_type: str
    size: int  # bytes
    download: str  # the site-relative path whose GET returns the file

    @model_validator(mode="after")
    def check_attachment(self) -> Self:
        """Refuse an id that could not name a file, and a download off the site."""
        require(IDENTIFIER, self.id, "id")
        require(SITE_PATH, self.download, "download")
        return self


class Comment(Record):
    """A comment, with its body as the site renders it."""

    id: str
    author: SiteUser | None
    created: datetime
    html: str


class FetchedDocument(Record):
    """A page, a blog post or an issue: a document with a body, fetched by its revisions."""

    document_type: ClassVar[DocumentType]

    id: str
    title: str
    author: SiteUser | None
    created: datetime
    updated: datetime
    site_path: str  # the site-relative path of its web page
    labels: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_document(self) -> Self:
        """Refuse an id that could not name a folder, and a web page off the site."""
        require(IDENTIFIER, self.id, "id")
        require(SITE_PATH, self.site_path, "url")
        return self

    @property
    def revision(self) -> str:
        """Name this state by when it was last updated."""
        return time_revision(self.updated)


class ConfluenceDocument(FetchedDocument):
    """A page or a blog post, versioned within its space."""

    space_id: str
    version: int
    status: str  # current, archived, trashed, and so on

    @model_validator(mode="after")
    def check_confluence_document(self) -> Self:
        """Refuse an id or a space id that could not name a folder."""
        require(IDENTIFIER, self.space_id, "space_id")
        return self

    @property
    def revision(self) -> str:
        """Name this state by its version."""
        return version_revision(self.version)


class BlogPost(ConfluenceDocument):
    """A Confluence blog post."""

    document_type: ClassVar[DocumentType] = BLOGPOST


class Page(ConfluenceDocument):
    """A Confluence page, with its place in the space's tree.

    Its parent is a page or a folder, as ``parent_type`` says, or none at the top of the
    space.
    """

    document_type: ClassVar[DocumentType] = PAGE

    parent_id: str | None = None
    parent_type: str | None = None


class IssueParent(Record):
    """An issue's parent issue, as the issue's response names it: its id and its title."""

    id: str
    title: str

    @model_validator(mode="after")
    def check_parent(self) -> Self:
        """Refuse an id that could not name a document."""
        require(IDENTIFIER, self.id, "id")
        return self


class Issue(FetchedDocument):
    """A Jira issue; its id stays when it moves, its key does not."""

    document_type: ClassVar[DocumentType] = ISSUE

    key: str
    project: str  # the project's key
    issue_type: str
    status: str
    creator: SiteUser | None = None  # who created it; its author is its reporter
    assignee: SiteUser | None = None
    parent: IssueParent | None = None

    @model_validator(mode="after")
    def check_issue(self) -> Self:
        """Refuse an id, a key or a project key that could not name a file."""
        require(ISSUE_KEY, self.key, "key")
        require(PROJECT_KEY, self.project, "project")
        return self


# The documents' classes: Confluence's, each listed per space, then every one.
CONFLUENCE_CLASSES: tuple[type[Page | BlogPost], ...] = (Page, BlogPost)
DOCUMENT_CLASSES: tuple[type[Page | BlogPost | Issue], ...] = (*CONFLUENCE_CLASSES, Issue)


class Listed(Record):
    """What a listing says of a document: enough to decide whether to fetch it, and how.

    It names its stored snapshot as the document would.
    """

    document_class: type[FetchedDocument]
    id: str
    revision: str
    updated: datetime
    version: int | None = None  # a Confluence document's GETs are pinned to its version

    @model_validator(mode="after")
    def check_listed(self) -> Self:
        """Refuse an id or a revision that could not name a folder."""
        require(IDENTIFIER, self.id, "id")
        require(REVISION, self.revision, "revision")
        return self

    @property
    def document_type(self) -> DocumentType:
        """Give the document type, as the document's class does."""
        return self.document_class.document_type


class Snapshot(Record):
    """A document at one revision, with what the mirror shows of it."""

    document: FetchedDocument
    html: str  # the body as the site renders it
    attachments: tuple[Attachment, ...] = ()
    comments: tuple[Comment, ...] = ()


MEBIBYTE = 1024 * 1024
# Media that the mirror cannot show or search: kept as metadata only.
SKIPPED_PREFIXES = ("video/", "audio/")
ARCHIVES = frozenset(
    {
        "application/gzip",
        "application/vnd.rar",
        "application/x-7z-compressed",
        "application/x-rar-compressed",
        "application/x-tar",
        "application/zip",
    }
)


def skip_reason(attachment: Attachment, max_bytes: int) -> str | None:
    """Return why an attachment's file is not downloaded, or None when it is."""
    media_type = attachment.media_type.lower()
    if media_type.startswith(SKIPPED_PREFIXES) or media_type in ARCHIVES:
        return "media type not kept"
    if attachment.size > max_bytes:
        return "over the size cap"
    return None


# What a fetch made of a scope's coverage.
type CoverageChange = Literal["extended", "capped", "held"]
# Why a window starts where it does.
type Reason = Literal["given", "since the last fetch", "covered start", "first fetch"]
# How far before its covered end an exact scope's catch-up starts: a search index can lag
# behind an edit, the window ends at this machine's clock while documents carry the
# site's, and an issue saved while its search pages through moves in it. A day survives a
# laptop's clock off after sleep; it costs no request, since a search reads whole days
# and a listing is read whole.
CATCH_UP_MARGIN = timedelta(days=1)


class Scope(Record):
    """A part of one source, read and tracked as a unit: its source, its scope type, its key."""

    source: str
    type: InstanceOf[ScopeType]
    key: str

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        """Refuse a source off its rule, and a key off its scope type's.

        A scope type without a key's rule has one scope, the whole source, keyed by the
        source's name.
        """
        require(SOURCE_NAME, self.source, "source")
        if self.type.key is None and self.key != self.source:
            message = "key: not the source's name, its one scope's"
            raise RefusedError(message)
        if self.type.key is not None:
            require(self.type.key, self.key, "key")
        return self

    @field_serializer("type")
    def type_name(self, scope_type: ScopeType) -> str:
        """Write the scope type by its name."""
        return scope_type.name

    def __str__(self) -> str:
        """Name the scope as the user does."""
        return f"{self.type.name} {self.key}"


class Coverage(Record):
    """Each scope's covered period, over which every change was asked for.

    ``exact`` holds the scopes whose every change in their period is known stored;
    ``as_of``, a scope's end of coverage when a fetch last left it exact.
    """

    periods: Mapping[Scope, Period] = Field(default_factory=dict)
    exact: frozenset[Scope] = frozenset()
    as_of: Mapping[Scope, datetime] = Field(default_factory=dict)
    whole_read_at: Mapping[Scope, datetime] = Field(default_factory=dict)

    def extended(
        self, scope: Scope, fetched: Period, failed: datetime | None = None
    ) -> tuple[Coverage, CoverageChange]:
        """Return the coverage once a fetch listed or searched ``fetched`` whole for the scope.

        ``failed`` is the update time of the earliest document found and not stored whole.
        The covered period stays one period: a fetch apart from it is ``held``; one that
        overlaps or touches it joins it, ``extended``. A fetch sees the period whole when it
        is a first fetch, a fetch over an exact entry, or one that starts at or before an
        inexact entry, which it replaces; without a failure, it leaves the period exact.
        There a failure leaves a space's inexact, and ends a project's at ``failed``, even
        below the old end, ``capped``, or leaves it as it was when the period would then be
        empty, inexact if it starts at the failure. Any other fetch over an inexact entry
        joins it and leaves it inexact.
        """
        covered = self.periods.get(scope)
        if covered is not None and (fetched.start > covered.end or fetched.end < covered.start):
            return self, "held"
        whole = covered is None or scope in self.exact or fetched.start <= covered.start
        if covered is None or (whole and scope not in self.exact):
            start, end = fetched.start, fetched.end
        else:
            start, end = min(covered.start, fetched.start), max(covered.end, fetched.end)
        if failed is None or not whole or scope.type.enumeration != "searched":
            exact = whole and failed is None
            return self.covering(scope, Period(start, end), exact=exact), "extended"
        if failed <= start:
            inside = covered is not None and covered.start <= failed
            return replace(self, exact=self.exact - {scope} if inside else self.exact), "capped"
        return self.covering(scope, Period(start, failed), exact=True), "capped"

    def covering(self, scope: Scope, period: Period, *, exact: bool) -> Coverage:
        """Return this coverage with the scope covered over ``period``, as of its end if exact."""
        return replace(
            self,
            periods={**self.periods, scope: period},
            exact=self.exact | {scope} if exact else self.exact - {scope},
            as_of={**self.as_of, scope: period.end} if exact else self.as_of,
        )


class FetchWindow(Record):
    """The period that a fetch asks for of a scope, and why it starts where it does."""

    period: Period
    reason: Reason


def fetch_window(
    coverage: Coverage, scope: Scope, since: datetime | None, end: datetime
) -> FetchWindow | None:
    """Return the window a fetch asks for of a scope, to ``end``; None to skip the scope.

    It starts at ``since`` when given, and raises PeriodError when that is not before
    ``end``; a catch-up that would start at or after ``end`` skips the scope. Nothing
    starts before the epoch: nothing on the site is older, and dates stay in range.
    """
    if since is not None:
        return FetchWindow(period=Period(max(since, EPOCH), end), reason="given")
    covered = coverage.periods.get(scope)
    start: datetime
    reason: Reason
    if covered is None:
        start, reason = end - FIRST_FETCH, "first fetch"
    elif scope in coverage.exact:
        start, reason = covered.end - CATCH_UP_MARGIN, "since the last fetch"
    else:
        start, reason = covered.start, "covered start"
    start = max(start, EPOCH)
    if start >= end:
        return None
    return FetchWindow(period=Period(start, end), reason=reason)


def whole_read_due(coverage: Coverage, scope: Scope, now: datetime) -> bool:
    """Say whether a fetch at ``now`` reads a scope whole besides its search by update time."""
    every = scope.type.whole_read_every
    if every is None:
        return False
    last = coverage.whole_read_at.get(scope)
    return last is None or now - last >= every


# A document id qualified by its document type: its source, its type's name, its id.
type DocumentId = tuple[str, str, str]

# Gone answers in one scope beyond which the session is checked again: a count, and a
# share of the scope's stored documents.
MASS_COUNT = 10
MASS_SHARE = 0.05
# How long after a first answer of gone a second one confirms it.
CONFIRM_AFTER = timedelta(hours=1)
# The statuses of a document that the site still answers for, but that is gone.
GONE_STATUSES = frozenset({"trashed", "deleted", "purged"})


class ProbeAnswer(StrEnum):
    """What a probe of an absent document found."""

    GONE = "gone"  # 404 (deleted, or no longer visible), trashed, or in a scope never kept
    MOVED = "moved"  # in a scope whose last whole read names it: followed there now
    UNSETTLED = "unsettled"  # found, but no whole read names it yet: probed again


class Tombstone(Record):
    """A document absent from its scope's whole read, on its way to being believed gone.

    ``scope`` is the scope whose whole read found it absent. A pending one waits for a
    probe, however many runs that takes.
    """

    scope: Scope
    type: str
    id: str
    first_gone: datetime | None = None
    confirmed: bool = False

    @model_validator(mode="after")
    def check_tombstone(self) -> Self:
        """Refuse a confirmation without the first answer that it follows."""
        if self.confirmed and self.first_gone is None:
            message = "confirmed: without a first answer of gone"
            raise RefusedError(message)
        return self

    @property
    def key(self) -> DocumentId:
        """Name the document by its source, its document type and its id."""
        return self.scope.source, self.type, self.id


def after_probes(
    known: Mapping[DocumentId, Tombstone],
    absent: Mapping[DocumentId, Scope],
    answers: Mapping[DocumentId, ProbeAnswer],
    now: datetime,
) -> dict[DocumentId, Tombstone]:
    """Return the tombstones of one scope once its absent documents were probed.

    ``answers`` may hold fewer probes than the absent, or none: an absent document without
    an answer keeps its tombstone, or becomes pending. One listed again, or moved, loses its
    tombstone.
    """
    kept: dict[DocumentId, Tombstone] = {}
    for key, scope in absent.items():
        stone = known.get(key, Tombstone(scope=scope, type=key[1], id=key[2]))
        answer = answers.get(key)
        if answer is None:
            kept[key] = stone
        elif answer is ProbeAnswer.GONE and stone.first_gone is None:
            kept[key] = replace(stone, first_gone=now)
        elif answer is ProbeAnswer.GONE:
            # Two answers moments apart prove little: confirmation waits a while.
            kept[key] = replace(stone, confirmed=now - stone.first_gone >= CONFIRM_AFTER)
        elif answer is ProbeAnswer.UNSETTLED:
            kept[key] = replace(stone, first_gone=None, confirmed=False)
    return kept


def too_many_gone(answers: Mapping[DocumentId, ProbeAnswer], stored: int) -> bool:
    """Say whether so many answered gone that the session must be checked first."""
    gone = sum(answer is ProbeAnswer.GONE for answer in answers.values())
    return gone > MASS_COUNT or gone > MASS_SHARE * stored


def answer_of(found: str, status: str | None, kept: Collection[str], *, named: bool) -> ProbeAnswer:
    """Say what a probe that the site answered found.

    ``found`` is the scope that holds the document now; ``kept``, those whose whole reads
    the raw store keeps, each as its listings are kept; ``named``, whether the found
    scope's last whole read names it.
    """
    if status in GONE_STATUSES or found not in kept:
        return ProbeAnswer.GONE
    return ProbeAnswer.MOVED if named else ProbeAnswer.UNSETTLED


def probing_order(
    absent: Collection[DocumentId], known: Mapping[DocumentId, Tombstone]
) -> list[DocumentId]:
    """Order the absent for probing, leaving out those confirmed gone.

    Those on their way (answered gone once, or pending) come first, so that a cap on
    probes never starves them; a confirmed one comes back by being listed again, not by
    a probe.
    """
    open_ = [key for key in absent if not (key in known and known[key].confirmed)]
    return sorted(open_, key=lambda key: (key not in known, key))


class Request(Record):
    """A GET on the site: a site-relative path, perhaps with a query, and parameters.

    A parameter with a list of values is repeated, once per value.
    """

    path: str
    params: Mapping[str, str | list[str]] = Field(default_factory=dict)


# How a representation reads one page of a paged listing: its entries, and the request
# for the next page, or None on the last.
type ReadPage = Callable[[Fields, Request], tuple[list[Fields], Request | None]]


class StoredSnapshot(Record):
    """A stored snapshot, read into the domain, with the store's record of it.

    ``blobs`` maps each downloaded attachment's id to its file's SHA-256.
    """

    folder: Path
    snapshot: Snapshot
    fetched_at: datetime
    blobs: Mapping[str, str]


# Documents absent from their listing that one fetch probes, at most; the rest wait.
MAX_PROBES = 200
# The counts that a short result shows, then how the fetch stopped, if it did.
SHORT_COUNTS = (": fetched", ": to fetch", "files: downloaded", "files: to download")
STOPPED = "runs: "
# Why a scope has no window: its catch-up would start after --until.
AFTER_UNTIL = "after --until"


class FetchCounts(Record):
    """What a fetch did, by count, and each scope's window; it names nothing that the site served.

    ``windows`` holds each scope's window, None for one skipped, and ``coverage`` what
    became of each one's coverage once the fetch ends, none when it wrote none: a dry
    run, or a scope that the fetch did not finish. Written, each count is a key beside
    the windows' rows, its name holding a colon, which theirs do not.
    """

    model_config = ConfigDict(frozen=False)

    counts: Counter[str] = Field(default_factory=Counter)
    windows: Mapping[Scope, FetchWindow | None] = Field(default_factory=dict)
    coverage: Mapping[Scope, CoverageChange] = Field(default_factory=dict, exclude=True)
    dry_run: bool = False

    @model_serializer(mode="wrap")
    def flat(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        """Write each count by its name, then the windows and whether a dry run."""
        written = handler(self)
        return {**written.pop("counts"), **written}

    @field_serializer("windows")
    def rows(self, windows: Mapping[Scope, FetchWindow | None]) -> tuple[dict[str, object], ...]:
        """Write each scope's row: its scope, its window's start and end, why, its coverage."""
        return tuple(
            {
                "scope": scope,
                "start": None if window is None else window.period.start,
                "end": None if window is None else window.period.end,
                "reason": AFTER_UNTIL if window is None else window.reason,
                "coverage": self.coverage.get(scope),
            }
            for scope, window in windows.items()
        )

    def add(self, what: str, number: int = 1) -> None:
        """Count something that happened, by a name that holds a colon.

        Raises ValueError for a name without one, which could meet ``windows`` or
        ``dry_run`` once the counts are written beside them.
        """
        if ":" not in what:
            message = f"a count's name holds a colon: {what!r}"
            raise ValueError(message)
        self.counts[what] += number

    def text(self, detail: Detail) -> str:
        """Write the documents fetched by type and the files, or a dry run's.

        Detailed, and a dry run, begin with each scope's window. Short also says how the
        fetch stopped, if it did; detailed gives every count, failures by kind included.
        """
        windows = self.windows.items() if detail == "detailed" or self.dry_run else ()
        said = [
            f"{scope}: "
            + (
                f"skipped, {AFTER_UNTIL}"
                if window is None
                else f"from {window.period.start.isoformat()} to "
                f"{window.period.end.isoformat()}, {window.reason}"
            )
            + ("" if (change := self.coverage.get(scope)) is None else f"; coverage {change}")
            for scope, window in windows
        ]
        shown = [
            (what, number)
            for what, number in sorted(self.counts.items())
            if detail == "detailed" or what.endswith(SHORT_COUNTS) or what.startswith(STOPPED)
        ]
        return "".join(f"{line}\n" for line in said) + "".join(
            f"{what}: {number}\n" for what, number in shown
        )


class ScopeReads(Record):
    """The reads of one fetch's scopes: each one's window, and what each read covered.

    Each scope named has a window, or none when it is skipped, after --until. ``due``
    names the scopes searched by update time that this fetch also reads whole.
    ``covered`` names the scopes whose listing was read whole, with the period fetched,
    so that their coverage can grow, and ``first_failed`` the update time of each one's
    earliest document found and not stored whole; ``held``, the scopes skipped and those
    read whole whose coverage stays as it was, and why; ``read_whole``, those read whole.
    """

    model_config = ConfigDict(frozen=False)

    windows: Mapping[Scope, FetchWindow | None] = Field(default_factory=dict)
    due: frozenset[Scope] = frozenset()
    covered: dict[Scope, Period] = Field(default_factory=dict)
    first_failed: dict[Scope, datetime] = Field(default_factory=dict)
    held: dict[Scope, str] = Field(default_factory=dict)
    read_whole: set[Scope] = Field(default_factory=set)

    def folded(
        self, coverage: Coverage, started: datetime
    ) -> tuple[Coverage, list[tuple[Scope, CoverageChange, str | None]]]:
        """Fold the reads into the coverage; give it, and each scope's change and why held.

        Each scope covered grows its coverage by its period, then each scope held keeps
        its own; each scope read whole was read whole as the fetch started.
        """
        changes: list[tuple[Scope, CoverageChange, str | None]] = []
        for scope, fetched in self.covered.items():
            coverage, outcome = coverage.extended(scope, fetched, self.first_failed.get(scope))
            changes.append(
                (scope, outcome, "apart from what is covered" if outcome == "held" else None)
            )
        changes += [(scope, "held", why) for scope, why in self.held.items()]
        whole_read_at = coverage.whole_read_at | dict.fromkeys(self.read_whole, started)
        return replace(coverage, whole_read_at=whole_read_at), changes


class Absence(Record):
    """What one fetch finds absent from its scopes' whole reads, and the tombstones it leaves.

    ``tombstones`` are the source's, as they stand. ``absent`` holds, for each scope read
    whole, the documents that its whole read no longer names, with the scope that found
    each absent, how many of the documents that it held are stored, and its tombstones as
    they stood before this fetch. ``stored_ids`` holds the ids of each document type that
    have a snapshot, read once a fetch, as the store held them when the fetch first
    tracked a scope of that type.
    """

    model_config = ConfigDict(frozen=False)

    tombstones: dict[DocumentId, Tombstone] = Field(default_factory=dict)
    absent: dict[Scope, tuple[dict[DocumentId, Scope], int, dict[DocumentId, Tombstone]]] = Field(
        default_factory=dict
    )
    stored_ids: dict[type[FetchedDocument], set[str]] = Field(default_factory=dict)

    def track(
        self,
        scope: Scope,
        holder: str,
        held: Mapping[type[FetchedDocument], set[str]],
        listed: Mapping[type[FetchedDocument], set[str]] | None,
        now: datetime,
    ) -> None:
        """Record, as pending, what the scope held and this fetch's whole read of it does not name.

        ``holder`` is the scope as its listings are kept, a space by its id, a project by
        its key; ``held`` the ids, by document class, that its last whole read names, read
        by id alone, and, for a project, those that its searches found since, each class's
        stored ids already read; ``listed`` those that this fetch's whole read names, None
        when the fetch made none. The absent are the documents held that the store holds,
        and those already tombstoned in the scope.
        """
        # A former entry of an unresolved space keeps its id as its key: found now.
        known = {
            key: replace(stone, scope=scope)
            for key, stone in self.tombstones.items()
            if stone.scope in {scope, replace(scope, key=holder)}
        }
        absent: dict[DocumentId, Scope] = {}
        stored = 0
        for document_class, ids in held.items():
            before = ids & self.stored_ids[document_class]
            stored += len(before)
            named = document_class.document_type.name
            again = {key[2] for key in known if key[1] == named}
            missing = again if listed is None else (before | again) - listed[document_class]
            absent |= {(scope.source, named, each): scope for each in missing}
        # Another scope's tombstone of a document absent from here too goes on as it is.
        known |= {
            key: self.tombstones[key]
            for key in (absent.keys() - known.keys()) & self.tombstones.keys()
        }
        present = {
            (scope.source, each.document_type.name, i)
            for each, ids in (listed or {}).items()
            for i in ids
        }
        self.absent[scope] = (absent, stored, known)
        others = {
            key: stone
            for key, stone in self.tombstones.items()
            if key not in known and key not in present
        }
        self.tombstones = {**others, **after_probes(known, absent, {}, now)}

    def still_absent(
        self, scope: Scope
    ) -> tuple[dict[DocumentId, Scope], dict[DocumentId, Tombstone]]:
        """Give what the scope found absent and is still tombstoned, and the tombstones it acts on.

        Not what a later scope's whole read of this fetch named, which is present; the
        tombstones are the scope's, and those of the documents absent from it.
        """
        absent = {k: s for k, s in self.absent[scope][0].items() if k in self.tombstones}
        known = {k: s for k, s in self.tombstones.items() if s.scope == scope or k in absent}
        return absent, known

    def to_probe(self, scope: Scope) -> list[DocumentId]:
        """Give the scope's documents to probe, at most ``MAX_PROBES``, those on their way first.

        By the tombstones as they stood before this fetch.
        """
        absent, _ = self.still_absent(scope)
        return probing_order(absent, self.absent[scope][2])[:MAX_PROBES]

    def doubtful(self, scope: Scope, answers: Mapping[DocumentId, ProbeAnswer]) -> bool:
        """Say whether so many of the scope's answers are gone that the session must be checked."""
        return too_many_gone(answers, self.absent[scope][1])

    def answered(
        self, scope: Scope, answers: Mapping[DocumentId, ProbeAnswer], now: datetime
    ) -> int:
        """Take the scope's answers into the tombstones; give how many still wait for a probe.

        Those not acted on stay as they are: one of another scope probed here goes as answered.
        """
        absent, known = self.still_absent(scope)
        after = after_probes(known, absent, answers, now)
        others = {k: s for k, s in self.tombstones.items() if k not in known}
        self.tombstones = {**others, **after}
        return sum(1 for stone in after.values() if stone.first_gone is None)


class FetchConfiguration(Record):
    """A fetch's part of its run's configuration: scopes of one source, from when, the largest file.

    ``since`` starts every scope's window there; without it, each scope catches up on
    what changed since its last fetch, as ``window`` rules. ``until`` ends the windows,
    by default when the fetch starts.
    """

    scopes: Sequence[Scope]
    max_file_bytes: int
    since: datetime | None = None
    until: datetime | None = None

    def windows(self, coverage: Coverage, now: datetime) -> dict[Scope, FetchWindow | None]:
        """Return each scope's window, None for one skipped; PeriodError for --until first.

        Raises PeriodError when --since does not come before the windows' end.
        """
        end = min(self.until, now) if self.until else now  # never past what a fetch can see
        return {scope: fetch_window(coverage, scope, self.since, end) for scope in self.scopes}

    @property
    def source(self) -> str:
        """Name the one source of these scopes, which names its fetch's record and events.

        Raises ValueError for scopes of no source, or of several: a fetch is of one source.
        """
        sources = {scope.source for scope in self.scopes}
        if len(sources) != 1:
            message = f"a fetch is of one source: scopes {[str(each) for each in self.scopes]}"
            raise ValueError(message)
        return sources.pop()


def configuration_of(run: SourceRun) -> FetchConfiguration:
    """Read what ``run`` fetches: each key of each scope type that its table lists, its period.

    The list is the setting that the scope type's option replaces. Raises KeyError for an
    option that ``run.options`` does not hold, so that a flag renamed cannot read as not given.
    """
    options, now = run.options, run.now()
    since, until = options[SINCE_FLAG], options[UNTIL_FLAG]
    return FetchConfiguration(
        scopes=[
            Scope(source=run.source.name, type=scope_type, key=key)
            for scope_type in run.source.connector.scope_types
            if scope_type.option is not None and scope_type.option.setting is not None
            for key in getattr(run.source_table, scope_type.option.setting)
        ],
        max_file_bytes=(options[MAX_FILE_MB_FLAG] or DEFAULT_MAX_FILE_MB) * MEBIBYTE,
        since=moment(since, now, SINCE_FLAG) if since else None,
        until=moment(until, now, UNTIL_FLAG) if until else None,
    )
