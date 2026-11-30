"""Confluence's and Jira's fetcher: one source's scopes fetched from its site into the raw store."""

from __future__ import annotations

from copy import replace
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import batched
from typing import TYPE_CHECKING

import structlog
from opentelemetry import metrics, trace
from opentelemetry.context import Context
from opentelemetry.trace import StatusCode

from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.kernel.names import IDENTIFIER, StoreBusyError
from kb_mcp.kernel.records import Outcome, Problem
from kb_mcp.observability.progress import task
from kb_mcp.sources.atlassian import CONFLUENCE, ISSUE, JIRA, PAGE, SPACE, Period, PeriodError
from kb_mcp.sources.atlassian.fetch import (
    AFTER_UNTIL,
    CONFLUENCE_CLASSES,
    DOCUMENT_CLASSES,
    Absence,
    BlogPost,
    CoverageChange,
    DocumentId,
    FetchConfiguration,
    FetchCounts,
    FetchedDocument,
    FetchWindow,
    Issue,
    Page,
    ProbeAnswer,
    Scope,
    ScopeReads,
    Space,
    answer_of,
    apis,
    configuration_of,
    skip_reason,
    too_many_gone,
    whole_read_due,
)
from kb_mcp.sources.atlassian.fetch.raw_store import RawStore
from kb_mcp.sources.atlassian.fetch.site import (
    SignInNeededError,
    SiteClient,
    SiteError,
    TooManyFailuresError,
    choose_sign_in,
    sites_of,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from kb_mcp.config.settings import Settings
    from kb_mcp.kernel.names import Ending
    from kb_mcp.sources.atlassian.fetch import Attachment, Listed, Request
    from kb_mcp.sources.stages import SourceRun


# Folders followed up from the pages of one space, at most.
MAX_FOLDERS = 1000
HTTP_NOT_FOUND = 404

# What to do while another run writes the raw store.
BUSY = "another run is writing it; try again once that run ends"

# Jira reads JQL dates in the signed-in site user's time zone, up to 14 hours off UTC, and
# a date stands for its midnight: two days on each side always cover the period.
JQL_MARGIN = timedelta(days=2)

CLASSES = {each.document_type.name: each for each in DOCUMENT_CLASSES}
TRACER = trace.get_tracer(__name__)
METER = metrics.get_meter(__name__)
DOCUMENTS = METER.create_counter(
    "kb_mcp.fetch.documents", unit="{document}", description="Documents fetched, by outcome"
)
FILES = METER.create_counter(
    "kb_mcp.fetch.files", unit="{file}", description="Attached files, by outcome"
)
BYTES = METER.create_counter(
    "kb_mcp.fetch.bytes", unit="By", description="Bytes of the attached files downloaded"
)


@dataclass
class Fetching:
    """One fetch of a source over its site, into its view of the store: each scope's read.

    With ``plan``, it lists and decides, and writes nothing; ``peers``, the views of the
    site's other sources, say with its own which scopes are kept.
    """

    site: SiteClient
    store: RawStore
    max_file_bytes: int
    now: Callable[[], datetime]
    counts: FetchCounts = field(default_factory=FetchCounts)
    problems: list[Problem] = field(default_factory=list)
    authors: set[str] = field(default_factory=set)
    plan: bool = False
    reads: ScopeReads = field(default_factory=ScopeReads)
    absence: Absence = field(default_factory=Absence)
    peers: tuple[RawStore, ...] = ()

    def label(self, what: str | type[FetchedDocument]) -> str:
        """Name something of the source in the counts, a document type by its plural."""
        named = what if isinstance(what, str) else what.document_type.plural
        return f"{self.store.source} {named}"

    def run(self, scopes: Sequence[Scope]) -> None:
        """Fetch every space and project named, after checking that the session holds.

        Raises SignInNeededError, before anything is written, when it does not; the task
        ``scopes`` reports the scopes read, each by its key.
        """
        reads = self.reads
        reads.held |= {scope: AFTER_UNTIL for scope, w in reads.windows.items() if w is None}
        by_connector: dict[str, list[Scope]] = {}
        for scope in scopes:
            by_connector.setdefault(CONFLUENCE if scope.type == SPACE else JIRA, []).append(scope)
        answered = [
            scope
            for name, group in by_connector.items()
            if self.reachable(group[0].source, apis.SIGNED_IN[name])
            for scope in group
        ]
        with task("scopes", len(answered)) as each:
            for scope in each.each(answered, lambda scope: scope.key):
                window = reads.windows[scope]
                read = self.space if scope.type == SPACE else self.project
                if window is not None and read(scope, window):
                    reads.covered[scope] = window.period
            if self.absence.absent and not self.plan:
                self.probe_absent()
        if CONFLUENCE in by_connector and not self.plan:
            self.users()

    def ended(self, scopes: Sequence[Scope]) -> Ending:
        """Run, and end as the sign-in or failures in a row stop it, else as its problems say."""
        try:
            self.run(scopes)
        except SignInNeededError:
            return "sign in again"
        except TooManyFailuresError:
            self.counts.add("runs: stopped, too many failures in a row")
            return "failed"
        return "failed" if self.problems else "done"

    def failed(self, what: str, where: str, error: Exception | str) -> Problem:
        """Count a failure by its kind and reason, and keep it as a problem by its place; give it.

        Other errors than these two, whose messages hold only paths and statuses, go by their class.
        """
        known = isinstance(error, (str, RepresentationError, SiteError))
        reason = str(error) if known else type(error).__name__
        self.counts.add(f"{what} failed: {reason}")
        problem = Problem(where=where, reason=reason)
        self.problems.append(problem)
        return problem

    def scope_failed(self, what: str, scope: str, error: Exception | str) -> None:
        """Fail a space or a project named, as ``failed`` does; a warning names it and why."""
        failed = self.failed(what, scope, error)
        structlog.get_logger().warning(
            "fetch.scope_failed", scope=f"{failed.where}: {failed.reason}"
        )

    def reachable(self, source: str, request: Callable[[], Request]) -> bool:
        """GET the signed-in site user of a source; say whether the source answers.

        Raises SignInNeededError when it answers as to nobody.
        """
        try:
            user = Fields(self.site.json(request()), "user")
        except (RepresentationError, SiteError) as error:
            self.failed(source, source, error)
            return False
        if not apis.is_signed_in(user):
            raise SignInNeededError
        return True

    def documents(
        self, document_class: type[FetchedDocument], entries: Iterable[object]
    ) -> list[Listed]:
        """Read what decides a fetch from a listing's entries, counting those refused."""
        found: list[Listed] = []
        for entry in entries:
            try:
                found.append(
                    apis.REPRESENTATIONS[document_class].listed(
                        Fields(entry, document_class.document_type.plural)
                    )
                )
            except RepresentationError as error:
                what = f"{self.label(document_class)} listed"
                self.failed(what, f"{self.label(document_class)} listing", error)
        self.counts.add(f"{self.label(document_class)}: listed", len(found))
        return found

    def space(self, scope: Scope, window: FetchWindow) -> bool:
        """List a space whole, store its listings, fetch what changed in its window or joined it.

        The task ``listing`` reports its listings' pages read; return whether it was listed whole.
        """
        key = scope.key
        with TRACER.start_as_current_span("fetch.space", attributes={"kb_mcp.scope": key}) as span:
            try:
                found = self.site.collect(apis.space_request(key), apis.listing_page)
                space = apis.space(Fields(found[0], "space")) if found else None
                if space is None:
                    self.scope_failed(self.label("spaces"), f"space {key}", "not found")
                    span.set_status(StatusCode.ERROR, "not found")
                    return False
                page_listing = apis.listing_request(space.id, Page)
                post_listing = apis.listing_request(space.id, BlogPost)
                with task("listing") as listing:
                    pages = self.site.collect(page_listing, apis.listing_page, listing.advance)
                    posts = self.site.collect(post_listing, apis.listing_page, listing.advance)
            except (RepresentationError, SiteError) as error:
                self.scope_failed(self.label("spaces"), f"space {key}", error)
                span.set_status(StatusCode.ERROR, str(error))
                return False
            documents = [*self.documents(Page, pages), *self.documents(BlogPost, posts)]
            # By id alone, as the last listing is read: an entry refused for its other
            # fields still names its document, which is then not absent, or joins.
            listed = {Page: apis.entry_ids(pages), BlogPost: apis.entry_ids(posts)}
            entries = listed[Page] | listed[BlogPost]
            held = {each: self.store.listed_ids(space.id, each) for each in CONFLUENCE_CLASSES}
            joined: set[str] = set()
            if self.store.was_listed(space.id):
                named = set().union(*held.values())
                joined = (entries - named | self.store.pending(space.id)) & entries
            if not self.plan:
                self.track(scope, space.id, held, listed)
                folders = self.folders(pages)
            whole = self.fetch_listed(scope, documents, window, joined)
            if len(documents) < len(pages) + len(posts):
                self.reads.first_failed.setdefault(scope, window.period.start)
            if not self.plan:
                # Pending first: a fetch that stops between keeps the former listing.
                self.store.put_pending(space.id, joined - whole)
                self.store.put_space(found[0], pages, posts, folders, listed_at=self.now())
            self.reads.read_whole.add(scope)
            return True

    def track(
        self,
        scope: Scope,
        holder: str,
        held: Mapping[type[FetchedDocument], set[str]],
        listed: Mapping[type[FetchedDocument], set[str]] | None,
    ) -> None:
        """Track, as ``Absence.track``, what the scope held and its whole read omits; store it."""
        stored_ids = self.absence.stored_ids
        for document_class in held.keys() - stored_ids.keys():
            stored_ids[document_class] = self.store.stored_ids(document_class)
        stored = {each: ids & stored_ids[each] for each, ids in held.items()}
        self.absence.track(scope, holder, stored, listed, self.now())
        self.store.put_tombstones(self.absence.tombstones.values())

    def probe_absent(self) -> None:
        """Probe what each scope's whole read no longer names, and record what is gone.

        At most ``MAX_PROBES`` a scope; none believed when the site stops answering. Raises
        SignInNeededError when many answer gone and the session no longer holds. The task
        ``probes`` reports a scope's probes, each by its document's id.
        """
        stores, absence = (self.store, *self.peers), self.absence
        types = {CLASSES[key[1]] for absent, _, _ in absence.absent.values() for key in absent}
        kept = {each: {h for store in stores for h in store.holders(each)} for each in types}
        listings: dict[tuple[str, type[FetchedDocument]], set[str]] = {}
        with TRACER.start_as_current_span("fetch.probes"):
            for scope in absence.absent:
                order = absence.to_probe(scope)
                with task("probes", len(order)) as probes:
                    answers = {
                        k: a
                        for k in probes.each(order, lambda key: key[2])
                        if (a := self.probe(k, kept, listings))
                    }
                canary = apis.SIGNED_IN[CONFLUENCE if scope.type == SPACE else JIRA]
                gone = too_many_gone(answers, absence.absent[scope][1])
                if gone and not self.reachable(scope.source, canary):
                    answers = {}  # the site stopped answering: believe none of these answers
                waiting = absence.answered(scope, answers, self.now())
                self.store.put_tombstones(absence.tombstones.values())
                probed = f"{self.label('documents')}: probed, absent from their listing"
                self.counts.add(probed, len(answers))
                self.counts.add(f"{self.label('documents')}: absent, waiting for a probe", waiting)

    def probe(
        self,
        key: DocumentId,
        kept: Mapping[type[FetchedDocument], set[str]],
        listings: dict[tuple[str, type[FetchedDocument]], set[str]],
    ) -> ProbeAnswer | None:
        """GET a document absent from its scope's whole read, and say what became of it.

        ``kept`` are the scopes, by type, that the site's sources keep; ``listings`` the ids that
        their whole reads name, read once a probe first finds a document there.
        """
        document_class = CLASSES[key[1]]
        api = apis.REPRESENTATIONS[document_class]
        where = f"{self.label(document_class)} {key[2]}"
        try:
            found, status = api.whereabouts(Fields(self.site.json(api.probe(key[2])), "probe"))
        except SiteError as error:
            if error.status == HTTP_NOT_FOUND:
                return ProbeAnswer.GONE
            self.failed(self.label("probes"), where, error)
            return None
        except RepresentationError as error:
            self.failed(self.label("probes"), where, error)
            return None
        holders = kept[document_class]
        if found in holders and (found, document_class) not in listings:
            stores = (self.store, *self.peers)
            listings[found, document_class] = {
                i for each in stores for i in each.listed_ids(found, document_class)
            }
        named = key[2] in listings.get((found, document_class), set())
        return answer_of(found, status, holders, named=named)

    def folders(self, pages: Iterable[object]) -> list[object]:
        """GET every folder above the listed pages, following folders' own parents.

        A page entry refused is counted and passed over: it loses only its place under a folder.
        """
        wanted: list[str | None] = []
        for entry in pages:
            try:
                page = apis.document(Fields(entry, PAGE.plural), Page)
            except RepresentationError as error:
                self.failed(
                    f"{self.label('pages')} in the tree", f"{self.label('pages')} listing", error
                )
                continue
            if isinstance(page, Page) and page.parent_type == "folder":
                wanted.append(page.parent_id)
        found: dict[str, object] = {}
        while wanted:
            folder_id = wanted.pop()
            if folder_id is None or folder_id in found or not IDENTIFIER.fullmatch(folder_id):
                continue
            if len(found) >= MAX_FOLDERS:
                left = len(wanted) + 1
                self.counts.add(f"{self.label('folders')}: over the cap, left out", left)
                break
            try:
                response = self.site.json(apis.folder_request(folder_id))
                folder = apis.folder(Fields(response, "folder"))
            except (RepresentationError, SiteError) as error:
                self.failed(self.label("folders"), f"folder {folder_id}", error)
                found[folder_id] = None
                continue
            found[folder_id] = response
            if folder.parent_type == "folder":
                wanted.append(folder.parent_id)
        return [response for response in found.values() if response is not None]

    def project(self, scope: Scope, window: FetchWindow) -> bool:
        """Search a project's issues updated in its window, and fetch what changed.

        The task ``listing`` reports the search's pages read; return whether each entry was read.
        """
        key = scope.key
        start = (window.period.start - JQL_MARGIN).date()
        end = (window.period.end + JQL_MARGIN).date()
        attributes = {"kb_mcp.scope": key}
        with TRACER.start_as_current_span("fetch.project", attributes=attributes) as span:
            if not self.plan:
                self.track_project(scope)
            try:
                with task("listing") as listing:
                    search = apis.search_request(key, start, end)
                    entries = self.site.collect(search, apis.search_page, listing.advance)
            except (RepresentationError, SiteError) as error:
                self.scope_failed(self.label("projects"), f"project {key}", error)
                span.set_status(StatusCode.ERROR, str(error))
                return False
            if self.plan:
                self.count_files(entries, window.period)
            else:
                found = self.store.searched(key) | apis.entry_ids(entries)
                self.store.put_searched(key, found)
            issues = self.documents(Issue, entries)
            self.fetch_listed(scope, issues, window)
            if len(issues) < len(entries):
                self.reads.held[scope] = "entries refused"
                return False
            return True

    def track_project(self, scope: Scope) -> None:
        """Track what a project no longer holds, by a whole read made when due.

        The task ``listing`` reports the pages of the whole read.
        """
        key, issues = scope.key, None
        if scope in self.reads.due:
            try:
                with task("listing") as listing:
                    request = apis.project_listing_request(key)
                    issues = self.site.collect(request, apis.search_page, listing.advance)
            except (RepresentationError, SiteError) as error:
                self.scope_failed(f"{self.label('projects')} read whole", f"project {key}", error)
        held = {Issue: self.store.listed_ids(key, Issue) | self.store.searched(key)}
        listed = None if issues is None else {Issue: apis.entry_ids(issues)}
        # Tombstones first: a fetch that stops between keeps the former whole read.
        self.track(scope, key, held, listed)
        if issues is not None:
            self.store.put_project(key, issues)
            self.store.put_searched(key, ())
            self.reads.read_whole.add(scope)

    def fetch_listed(
        self,
        scope: Scope,
        documents: Sequence[Listed],
        window: FetchWindow,
        joined: Collection[str] = frozenset(),
    ) -> set[str]:
        """Fetch what a scope lists in its window and the raw store lacks; complete what it has.

        ``joined`` ids count as in the window. Return the ids stored whole, all in a plan; the
        task ``documents`` reports those to fetch, each by its id.
        """
        in_window = list(
            dict.fromkeys(
                document
                for document in documents
                if document.updated in window.period or document.id in joined
            )
        )
        stored: list[Listed] = []
        to_fetch: list[Listed] = []
        for document in in_window:
            (stored if self.store.has(document) else to_fetch).append(document)
        structlog.get_logger().info(
            "fetch.listed",
            scope=str(scope),
            listed=len(documents),
            in_window=len(in_window),
            stored=len(stored),
            to_fetch=len(to_fetch),
            start=window.period.start.isoformat(),
            reason=window.reason,
        )
        counted = (
            {"in the period": in_window, "already stored": stored}
            if window.reason == "given"
            else {"new or changed since the last fetch": to_fetch}
        )
        self.counts.counts.update(
            f"{self.label(document.document_class)}: {what}"
            for what, each in counted.items()
            for document in each
        )
        done = {each: self.plan or self.complete(each) for each in stored}
        with task("documents", len(to_fetch)) as fetching:
            done |= {
                document: self.fetch_document(document)
                for document in fetching.each(to_fetch, lambda listed: listed.id)
            }
        failed = [each.updated for each, whole in done.items() if not whole]
        if failed:
            self.reads.first_failed[scope] = min(failed)
        return {each.id for each, whole in done.items() if whole}

    def count_files(self, entries: Iterable[object], period: Period) -> None:
        """Count the files, and their bytes, that a fetch would download for these issues.

        An issue named twice by its search is counted once, as it would be fetched once.
        """
        counted: set[Listed] = set()
        for entry in entries:
            try:
                listed = apis.issue_listed(Fields(entry, ISSUE.plural))
                files = apis.listed_attachments(Fields(entry, ISSUE.plural))
            except RepresentationError:
                continue  # counted by documents() already
            if listed.updated not in period or self.store.has(listed) or listed in counted:
                continue
            counted.add(listed)
            kept = [each for each in files if skip_reason(each, self.max_file_bytes) is None]
            self.counts.add("files: to download", len(kept))
            self.counts.add("files: bytes to download", sum(each.size for each in kept))

    def fetch_document(self, document: Listed) -> bool:
        """Fetch a listed document whose revision is not stored; say if it is stored whole.

        A plan counts it to fetch, and fails none.
        """
        what = self.label(document.document_class)
        if self.plan:
            self.counts.add(f"{what}: to fetch")
            return True
        with TRACER.start_as_current_span(
            "fetch.document",
            context=Context(),  # no parent: the root of a trace of its own
            links=[trace.Link(trace.get_current_span().get_span_context())],
            attributes={"kb_mcp.document.id": document.id, "kb_mcp.document.kind": what},
        ) as span:
            try:
                responses = {
                    name: self.site.json(request)
                    if read is None
                    else self.site.collect(request, read)
                    for name, (request, read) in apis.REPRESENTATIONS[document.document_class]
                    .snapshot_requests(document)
                    .items()
                }
                whole = self.keep(document.document_class, responses)
            except (RepresentationError, SiteError) as error:
                self.failed(what, f"{what} {document.id}", error)
                DOCUMENTS.add(1, {"kb_mcp.outcome": "failed"})
                span.set_status(StatusCode.ERROR, str(error))
                structlog.get_logger().warning(
                    "fetch.document_failed", id=document.id, kind=what, reason=str(error)
                )
                return False
            self.counts.add(f"{what}: fetched")
            DOCUMENTS.add(1, {"kb_mcp.outcome": "fetched"})
            return whole

    def keep(self, document_class: type[FetchedDocument], responses: dict[str, object]) -> bool:
        """Download a snapshot's files, then store it with their digests; say if it is whole.

        A snapshot refused is stored raw all the same, without files, for a fixed adapter to read.
        """
        try:
            snapshot = apis.REPRESENTATIONS[document_class].snapshot(responses)
            document = snapshot.document
            trace.get_current_span().set_attribute("kb_mcp.document.title", document.title)
            structlog.get_logger().debug(
                "fetch.document",
                id=document.id,
                kind=self.label(document_class),
                title=document.title,
            )
        except RepresentationError as error:
            self.failed(f"{self.label(document_class)} read", self.label(document_class), error)
            structlog.get_logger().warning(
                "fetch.document_unread", kind=self.label(document_class), reason=str(error)
            )
            snapshot = None
        blobs, whole = self.files(snapshot.attachments) if snapshot else ({}, False)
        self.store.put(document_class, responses, self.now(), blobs)
        if snapshot and snapshot.document.author and document_class is not Issue:
            self.authors.add(snapshot.document.author.account_id)
        return whole

    def complete(self, document: Listed) -> bool:
        """Download the files that a stored snapshot should have and lacks.

        Return whether it is now whole: read, with every file it keeps.
        """
        try:
            stored = self.store.read(document)
        except (RepresentationError, ValueError, OSError) as error:
            what = self.label(document.document_class)
            self.failed(f"{what} read", f"{what} {document.id}", error)
            return False
        missing = [
            attachment
            for attachment in stored.snapshot.attachments
            if attachment.id not in stored.blobs
            and skip_reason(attachment, self.max_file_bytes) is None
        ]
        blobs, whole = self.files(missing)
        self.store.add_blobs(document, blobs)
        if stored.snapshot.document.author and document.document_class is not Issue:
            self.authors.add(stored.snapshot.document.author.account_id)
        return whole

    def files(self, attachments: Iterable[Attachment]) -> tuple[dict[str, str], bool]:
        """Download the attachments' files that are kept; return their digests by id.

        Return too whether every file kept was downloaded: a skip is no failure.
        """
        log = structlog.get_logger()
        blobs: dict[str, str] = {}
        whole = True
        for attachment in attachments:
            named = {"id": attachment.id, "file_name": attachment.filename}
            reason = skip_reason(attachment, self.max_file_bytes)
            if reason is not None:
                self.counts.add(f"files: skipped, {reason}")
                FILES.add(1, {"kb_mcp.outcome": "skipped"})
                log.info("fetch.file_skipped", **named, reason=reason)
                continue
            failure: SiteError | str | None = None
            try:
                data = self.site.file(attachment.download, self.max_file_bytes)
                if len(data) != attachment.size:  # a proxy's page, say, in the file's place
                    failure = "not the size listed"
            except SiteError as error:
                failure = error
            if failure is not None:
                self.failed("files", f"file {attachment.id}", failure)
                FILES.add(1, {"kb_mcp.outcome": "failed"})
                log.warning("fetch.file_failed", **named, reason=str(failure))
                whole = False
                continue
            blobs[attachment.id] = self.store.put_blob(data)
            self.counts.add("files: downloaded")
            FILES.add(1, {"kb_mcp.outcome": "downloaded"})
            BYTES.add(len(data))
        return blobs, whole

    def users(self) -> None:
        """Merge the names of the Confluence authors seen into the site users kept."""
        with TRACER.start_as_current_span("fetch.users"):
            users: list[object] = []
            authors = sorted(self.authors)
            for batch in batched(authors, apis.USERS_PER_REQUEST, strict=False):
                request = apis.users_request(batch)
                try:
                    users += self.site.collect(request, apis.users_page)
                except (RepresentationError, SiteError) as error:
                    self.failed(self.label("users"), self.label("users"), error)
            try:
                if users:
                    self.store.put_users(users)
            except RepresentationError as error:
                self.failed(self.label("users"), self.label("users"), error)
                return
            self.counts.add(f"{self.label('users')}: named", len(users))


def plan_fetch(
    settings: Settings,
    configuration: FetchConfiguration,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> Outcome[FetchCounts]:
    """List and decide as a fetch would, and say what it would fetch; write nothing.

    It ends not run unless it failed or the sign-in no longer holds. Raises PeriodError
    when --since does not come before the windows' end.
    """
    store = RawStore(settings.raw, configuration.source)
    windows = configuration.windows(store.coverage(), now())
    counts = FetchCounts(windows=windows, dry_run=True)
    try:
        client = choose_sign_in(settings, configuration.source).client()
    except SignInNeededError:
        return Outcome(ending="sign in again", counts=counts)
    with client:
        site, reads = SiteClient(client, sleep=sleep), ScopeReads(windows=windows)
        fetching = Fetching(
            site, store, configuration.max_file_bytes, now, counts, plan=True, reads=reads
        )
        ending = fetching.ended(configuration.scopes)
    ending = "not run" if ending == "done" else ending
    return Outcome(ending=ending, counts=counts, problems=tuple(fetching.problems))


def run_fetch(
    settings: Settings,
    configuration: FetchConfiguration,
    now: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> Outcome[FetchCounts]:
    """Run a fetch of one source signed in as the settings say, and give how it ended.

    Raises, before writing, PeriodError for --since not before the windows' end,
    StoreBusyError when another run writes, ValueError for scopes not of one source.
    """
    counts, problems = FetchCounts(), []
    ending: Ending | None = None
    extensions: dict[Scope, CoverageChange] = {}
    store, started = RawStore(settings.raw, configuration.source), now()
    coverage = store.coverage()
    windows = configuration.windows(coverage, started)
    signing = choose_sign_in(settings, configuration.source)
    with store.writing():
        try:
            with signing.client() as client:
                fetching = Fetching(
                    SiteClient(client, sleep=sleep),
                    store,
                    configuration.max_file_bytes,
                    now,
                    counts,
                    reads=ScopeReads(
                        windows=windows,
                        due=frozenset(
                            s for s in configuration.scopes if whole_read_due(coverage, s, started)
                        ),
                    ),
                    absence=Absence(tombstones=store.tombstones()),
                    peers=tuple(
                        RawStore(settings.raw, name)
                        for name, site in sites_of(settings).items()
                        if site == signing.site and name != store.source
                    ),
                )
                problems = fetching.problems
                try:
                    found = fetching.ended(configuration.scopes)
                finally:
                    signing.keep(client)
                    log = structlog.get_logger()
                    coverage, changes = fetching.reads.folded(coverage, started)
                    for scope, outcome, why in changes:
                        extensions[scope] = outcome
                        reason = {} if why is None else {"reason": why}
                        log.info("fetch.coverage", scope=str(scope), outcome=outcome, **reason)
                    store.put_coverage(coverage)
                ending = found  # once the coverage is stored, else an error stopped it
        except SignInNeededError:  # from the client: no session was saved
            ending = "sign in again"
        finally:
            if ending == "sign in again":
                counts.add("runs: stopped, sign-in needed")
    return Outcome(
        ending=ending,
        counts=replace(counts, windows=windows, coverage=extensions),
        problems=tuple(problems),
    )


def preflight(run: SourceRun) -> str | None:
    """Say why the fetch cannot start: an --until before --since, or a store's record not read.

    Of a source of spaces, it reads the records of the spaces listed alone: another's stops nothing.
    """
    store = RawStore(run.settings.raw, run.source.name)
    try:
        configuration = configuration_of(run)
        configuration.windows(store.coverage(), run.now())
        if SPACE in run.source.connector.scope_types:
            store.tombstones()
            keys = {scope.key for scope in configuration.scopes}
            for space in store.spaces():
                if isinstance(space, Space) and space.key in keys:
                    store.pending(space.id)
    except (PeriodError, RepresentationError) as error:
        return str(error)
    return None


def fetch(run: SourceRun) -> Outcome[FetchCounts]:
    """Fetch what changed of the run's source, or in a dry run plan it; say what went wrong.

    A refusal once the run began, or another run writing the raw store, fails this fetch alone.
    """
    try:
        configuration = configuration_of(run)
        source = configuration.source
        signing = choose_sign_in(run.settings, source)
        if not run.dry_run:
            signing.adopt_former()
        act = plan_fetch if run.dry_run else run_fetch
        outcome = act(run.settings, configuration, run.now, run.sleep)
    except StoreBusyError:
        structlog.get_logger().error(
            "fetch.store_busy", source=run.source.name, store=str(run.settings.raw), hint=BUSY
        )
        return Outcome.of(problems=(Problem(where="raw store", reason=BUSY),))
    except (PeriodError, RepresentationError) as error:
        structlog.get_logger().error("fetch.refused", source=run.source.name, reason=str(error))
        return Outcome.of(problems=(Problem(where=run.source.name, reason=str(error)),))
    if outcome.ending == "sign in again":
        structlog.get_logger().error("fetch.sign_in_needed", source=source, hint=signing.again)
    return outcome
