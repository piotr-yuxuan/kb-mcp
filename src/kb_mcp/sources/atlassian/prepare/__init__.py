"""Confluence's and Jira's preparer: the newest snapshot of every document of a source, as Markdown.

Its files are those of ``docs/reference/data-layout.md``'s Markdown mirror, and what it
records is in ``docs/reference/telemetry/prepare.md``.
"""

from __future__ import annotations

import posixpath
import time
from collections import Counter
from copy import replace
from datetime import UTC
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import structlog
from opentelemetry import trace

from kb_mcp.kernel.names import ASSETS, RefusedError
from kb_mcp.kernel.records import Outcome, OutcomeWarning, Problem, Record
from kb_mcp.mirror.conversions import Pandoc, PandocError, opened
from kb_mcp.mirror.files import (
    CONVERSION_DURATION,
    DOCUMENTS,
    SOURCE_FILE,
    PrepareCounts,
    documents,
    dumped,
    regular_files,
    write_changed,
)
from kb_mcp.mirror.markdown import TIME, SourceFile, document_id, dump, scope_name
from kb_mcp.observability.progress import task
from kb_mcp.sources.atlassian import EPOCH, PROJECT, SPACE
from kb_mcp.sources.atlassian.fetch.adapters.raw_store import (
    COVERAGE,
    TOMBSTONES,
    UNREADABLE,
    RawStore,
    StoredSnapshot,
    reason,
)
from kb_mcp.sources.atlassian.fetch.domain.content import (
    DOCUMENT_CLASSES,
    BlogPost,
    ConfluenceDocument,
    Folder,
    Issue,
    Page,
)
from kb_mcp.sources.atlassian.prepare.layout import (
    ASSET_NAME,
    CONTAINERS,
    TREE,
    TYPE_ROLES,
    Catalogue,
    asset_path,
    confluence_path,
    document_html,
    folder_front_matter,
    front_matter,
    place,
    tree_path,
)
from kb_mcp.sources.atlassian.prepare.site_html import (
    LinkTargets,
    MarkupError,
    RenderContext,
    normalise,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping
    from datetime import datetime
    from pathlib import Path

    from kb_mcp.kernel.names import Detail
    from kb_mcp.mirror.conversions import Conversions
    from kb_mcp.sources.atlassian.fetch.domain.coverage import Scope
    from kb_mcp.sources.stages import SourceRun

# What a dry run says of these sources: a count needs a lookup without converting.
NOT_COUNTED = "not counted: a dry run of this source converts nothing, and cannot tell"
# The document classes of a source, which a prepare takes whole.
type Classes = tuple[type[Page | BlogPost | Issue], ...]
# A comment's headings sit under its own third-level heading.
COMMENT_SHIFT = 3
UNKNOWN_AUTHOR = "unknown author"
# What building one document's file can meet: a value the front matter refuses, a text
# no file can hold, markup the parser cannot read whole, pandoc failing. All but the
# second name no content.
DOCUMENT_ERRORS = (ValueError, PandocError)
NAMED_ERRORS = (RefusedError, MarkupError, PandocError)
TRACER = trace.get_tracer(__name__)
# Where the documents of each class lie in their source's folder of the mirror.
OWNED: dict[type[Page | BlogPost | Issue], str] = {
    Page: "*/*.md",
    BlogPost: "*/blog/*.md",
    Issue: "*/*.md",
}


class AtlassianCounts(PrepareCounts):
    """A prepare's counts, then the placeholders by what the mirror does not show."""

    unsupported: Counter[str]

    def text(self, detail: Detail) -> str:
        """Write a prepare's counts; in detail, what the mirror does not show, by name."""
        unsupported = sorted(self.unsupported.items()) if detail == "detailed" else []
        return super().text(detail) + "".join(
            f"not shown, {name}: {count}\n" for name, count in unsupported
        )


class Placed(Record):
    """A source's stored snapshot, its location in the raw store, and its document's file."""

    source: str
    stored: StoredSnapshot
    location: str
    path: PurePosixPath

    @property
    def document(self) -> ConfluenceDocument | Issue:
        """The document of the snapshot."""
        document = self.stored.snapshot.document
        if not isinstance(document, ConfluenceDocument | Issue):
            message = f"{type(document).__name__}: not a document the mirror knows"
            raise TypeError(message)
        return document

    @property
    def link_key(self) -> str:
        """Name the document as the site's links and images do: its key for Jira, else its id."""
        document = self.document
        return document.key if isinstance(document, Issue) else document.id


def owned(
    docs: Path, source: str, document_classes: Collection[type[Page | BlogPost | Issue]]
) -> set[PurePosixPath]:
    """Return the files under ``docs`` that one Atlassian source, of these classes, owns alone.

    Hidden files, such as one left by an interrupted write, are not its.
    """
    found = list(documents(docs, {f"{source}/{OWNED[each]}" for each in document_classes}))
    if Page in document_classes:
        found += docs.glob(f"{source}/*/{TREE}")
    return regular_files(docs, found)


def attached(docs: Path) -> set[PurePosixPath]:
    """Return the attached files under ``docs``, which Confluence and Jira own together."""
    assets = docs / ASSETS
    found = []
    if assets.is_dir():
        found = [path for path in assets.iterdir() if ASSET_NAME.fullmatch(path.name)]
    return regular_files(docs, found)


def unlinked(
    docs: Path,
    candidates: set[PurePosixPath],
    sources: Mapping[str, Collection[type[Page | BlogPost | Issue]]],
) -> set[PurePosixPath]:
    """Return those of these attached files that no file under ``docs`` of the sources links.

    ``sources`` gives each source's document classes by its name. A mention of an attached
    file's name holds it too. Reads no file without a candidate.
    """
    left = set(candidates)
    for source, document_classes in sources.items() if left else ():
        for relative in owned(docs, source, document_classes):
            text = (docs / relative).read_bytes()
            left = {each for each in left if each.name.encode() not in text}
    return left


def readable[T](items: Iterable[T | Problem], problems: list[Problem]) -> list[T]:
    """Keep what the raw store could read, and report each item it could not."""
    kept: list[T] = []
    for item in items:
        if isinstance(item, Problem):
            problems.append(item)
        else:
            kept.append(item)
    return kept


def read_store(
    store: RawStore, sources: Mapping[str, Classes], found: Mapping[str, list[Problem]]
) -> tuple[
    Catalogue,
    set[str],
    dict[str, datetime],
    Mapping[Scope, datetime],
    list[Placed],
    dict[PurePosixPath, PurePosixPath | None],
]:
    """Read the raw store as ``store``'s source lists it, and place the documents of ``sources``.

    Return the catalogue, the spaces whose listing failed, when each space was listed (the
    epoch when no run said so, or its record is damaged), each scope's as-of time, the
    newest snapshot of every document of ``sources`` where it goes, and the files retired,
    as ``place`` says. Each problem goes to its source's list in ``found``, the catalogue's
    to ``store``'s. A record of coverage that cannot be read is a problem, and no as-of
    time is known; one of tombstones, a problem too, and nothing is known gone.
    """
    problems = found[store.source]
    spaces = {space.id: space for space in readable(store.spaces(), problems)}
    users = readable(store.users(), problems)
    try:
        as_of = store.coverage().as_of
    except UNREADABLE as error:
        problems.append(Problem(where=COVERAGE, reason=reason(error)))
        as_of = {}
    try:
        gone = {key: stone for key, stone in store.tombstones().items() if stone.confirmed}
    except UNREADABLE as error:
        problems.append(Problem(where=TOMBSTONES, reason=reason(error)))
        gone = {}
    times: dict[str, datetime] = {}
    for space_id in spaces:
        try:
            times[space_id] = store.listed_at(space_id) or EPOCH
        except UNREADABLE as error:
            where = f"{store.source}/spaces/{space_id}/listed_at.json"
            problems.append(Problem(where=where, reason=reason(error)))
            times[space_id] = EPOCH
    listed: dict[str, Page | BlogPost] = {}
    folders: dict[str, tuple[Folder, ...]] = {}
    damaged: set[str] = set()
    # The freshest listing last, so that it wins for a document that two listings name.
    for space_id in sorted(spaces, key=times.__getitem__):
        before = len(problems)
        for document_class in (Page, BlogPost):
            entries = readable(store.listed(space_id, document_class), problems)
            listed.update((each.id, each) for each in entries)
        folders[space_id] = tuple(readable(store.folders(space_id), problems))
        if len(problems) > before:
            damaged.add(space_id)
    names = {user.account_id: user.display_name for user in users if user.display_name}
    catalogue = Catalogue(spaces=spaces, names=names, listed=listed, folders=folders)
    stored = {
        each.folder.relative_to(store.root).as_posix(): (name, each)
        for name, classes in sources.items()
        for document_class in classes
        for each in readable(RawStore(store.root, name).latest(document_class), found[name])
    }
    snapshots = {where: (name, each.snapshot) for where, (name, each) in stored.items()}
    kept, retired, unplaced = place(snapshots, catalogue, times, gone)
    for name, more in unplaced.items():
        found[name].extend(more)
    placed = [
        Placed(source=name, stored=replace(each, snapshot=snapshot), location=where, path=path)
        for where, (snapshot, path) in kept.items()
        for name, each in [stored[where]]
    ]
    return catalogue, damaged, times, as_of, placed, retired


def folder_files(
    source: str, catalogue: Catalogue, times: Mapping[str, datetime], problems: list[Problem]
) -> dict[str, tuple[PurePosixPath, bytes]]:
    """Give the file of each folder of the source's spaces by its id: its path and its bytes.

    Each goes in the space whose freshest listing names it, by ``times``. A folder whose
    front matter is refused is a problem, by its space's listing of folders.
    """
    homes = {
        folder.id: (space_id, folder)
        for space_id in sorted(catalogue.folders, key=times.__getitem__)
        for folder in catalogue.folders[space_id]
    }
    files: dict[str, tuple[PurePosixPath, bytes]] = {}
    for space_id, folder in homes.values():
        space = catalogue.spaces[space_id]
        try:
            matter = folder_front_matter(source, folder, space, catalogue)
        except RefusedError as error:
            where = f"{source}/spaces/{space_id}/folders.json"
            problems.append(Problem(where=where, reason=str(error)))
            continue
        files[folder.id] = (confluence_path(source, folder, space.key), dump(matter, "").encode())
    return files


def link_targets(
    placed: Iterable[Placed], store: RawStore, site: str | None
) -> tuple[LinkTargets, dict[PurePosixPath, Path]]:
    """Return what the mirror holds for links and images, and the file of each asset."""
    files: dict[tuple[str, str], PurePosixPath | None] = {}
    names: dict[tuple[str, str], PurePosixPath | None] = {}
    assets: dict[PurePosixPath, Path] = {}
    for each in placed:
        for attachment in each.stored.snapshot.attachments:
            digest = each.stored.blobs.get(attachment.id)
            asset = None if digest is None else asset_path(digest, attachment.filename)
            files[each.link_key, attachment.id] = asset
            names.setdefault((each.link_key, attachment.filename), asset)
            if digest is not None and asset is not None:
                assets[asset] = store.blob(digest)
    documents = {each.link_key: document_id(each.source, each.link_key) for each in placed}
    titles = {each.link_key: each.document.title for each in placed}
    links = LinkTargets(site=site, documents=documents, titles=titles, files=files, names=names)
    return links, assets


def document_file(
    placed: Placed, catalogue: Catalogue, context: RenderContext, conversions: Conversions
) -> bytes:
    """Return the bytes of one document's file: its front matter, then its Markdown."""
    snapshot, document = placed.stored.snapshot, placed.document
    matter = front_matter(placed.source, snapshot, catalogue, context.link_targets.site)
    attachments = [
        (each.filename, None if asset is None else context.relative(asset))
        for each in snapshot.attachments
        for asset in [context.link_targets.files.get((placed.link_key, each.id))]
    ]
    comments = None
    if isinstance(document, Issue):
        under = replace(context, shift=COMMENT_SHIFT)
        comments = [
            (
                (
                    f"{catalogue.name(each.author) or UNKNOWN_AUTHOR},"
                    f" {each.created.astimezone(UTC).strftime(TIME)}"
                ),
                normalise(each.html, under),
            )
            for each in snapshot.comments
        ]
    body = document_html(document.title, normalise(snapshot.html, context), attachments, comments)
    return dump(matter, conversions.markdown(body)).encode()


def prepare_atlassian(
    store: RawStore,
    docs: Path,
    sites: Mapping[str, str | None],
    conversions: Conversions,
    sources: Mapping[str, Classes],
) -> Outcome[AtlassianCounts]:
    """Write the documents of ``store``'s source from the raw store to ``docs``.

    ``sources`` gives the document classes of each Atlassian source, by its name, and
    ``sites`` the site of each, ``store``'s among them, which raises KeyError, a caller's
    error, before anything is read when it is not. The sources of its site are placed,
    the one whose classes are pages listing the spaces, which the others read too; every
    source's files are read for the attached files that they link. ``conversions`` writes
    HTML as Markdown, through the source's rows of the cache. A problem of another source
    found reading the store comes back as a warning, which fails nothing of ``store``'s
    source. The task named after the source, as ``confluence documents``, reports each
    document's file by its path.
    """
    log = structlog.get_logger()
    source, site = store.source, sites[store.source]
    placing = {name: each for name, each in sources.items() if sites[name] == site}
    document_classes = placing[source]
    # The problems found, by the source they belong to: the catalogue's are its lister's.
    found: dict[str, list[Problem]] = {name: [] for name in placing}
    problems = found[source]
    lister = next((name for name, classes in placing.items() if Page in classes), source)
    with TRACER.start_as_current_span("prepare.read"):
        catalogue, damaged, times, as_of, placed, retired = read_store(
            RawStore(store.root, lister), placing, found
        )
        # The source's issues, whose titles name their children's parents.
        catalogue = replace(
            catalogue,
            issues={
                issue.id: issue
                for issue in (each.document for each in placed if each.source == source)
                if isinstance(issue, Issue)
            },
        )
        linked, assets = link_targets(placed, store, site)
    own = [each for each in placed if each.source == source]
    _, files = link_targets(own, store, site)
    log.info(
        "prepare.placed",
        source=source,
        documents=len(own),
        assets=len(files),
        problems=len(problems),
    )
    # A source of pages writes the folders of their spaces too, each a container.
    folders = folder_files(source, catalogue, times, problems) if Page in document_classes else {}
    wanted: dict[PurePosixPath, bytes | Path] = {**files, **dict(folders.values())}
    if own or folders:
        # The source's file beside its documents, its folders among them: the roles that
        # each of its types takes, its containers, a source of pages' folders, and its
        # scopes' as-of times.
        wanted[PurePosixPath(source, SOURCE_FILE)] = dumped(
            SourceFile(
                roles={
                    each.document_type.name: TYPE_ROLES[each.document_type.name]
                    for each in (
                        *document_classes,
                        *((Folder,) if Page in document_classes else ()),
                    )
                },
                containers=CONTAINERS if Page in document_classes else (),
                as_of={
                    scope_name(scope.type.name, scope.key): moment.astimezone(UTC)
                    for scope, moment in as_of.items()
                    if scope.source == source
                },
            )
        )
    unsupported: Counter[str] = Counter()
    with TRACER.start_as_current_span("prepare.build"):
        with task(f"{source} documents", len(own)) as built:
            for each in built.each(own, lambda one: str(one.path)):
                context = RenderContext(
                    owner=each.link_key,
                    here=each.path,
                    link_targets=linked,
                    unsupported=unsupported,
                )
                began = time.perf_counter()
                try:
                    wanted[each.path] = document_file(each, catalogue, context, conversions)
                    DOCUMENTS.add(1, {"kb_mcp.outcome": "mirrored"})
                except DOCUMENT_ERRORS as error:
                    reason = str(error) if isinstance(error, NAMED_ERRORS) else type(error).__name__
                    problems.append(Problem(where=each.location, reason=reason))
                    DOCUMENTS.add(1, {"kb_mcp.outcome": "failed"})
                seconds = time.perf_counter() - began
                CONVERSION_DURATION.record(seconds)
                log.debug(
                    "prepare.document",
                    path=str(each.path),
                    id=each.link_key,
                    title=each.document.title,
                    seconds=round(seconds, 3),
                )
        # Each space's tree is its lister's, built with its pages and folders; Jira has none.
        for space in catalogue.spaces.values() if Page in document_classes else ():
            tree = tree_path(source, space.key)
            # Only the files built: a page whose file failed has no file yet.
            links = {
                each.document.id: posixpath.relpath(each.path, tree.parent)
                for each in placed
                if isinstance(each.document, Page)
                and each.document.space_id == space.id
                and each.path in wanted
            } | {
                folder_id: posixpath.relpath(path, tree.parent)
                for folder_id, (path, _) in folders.items()
                if path.parent == tree.parent
            }
            try:
                if space.id not in damaged:
                    wanted[tree] = conversions.markdown(catalogue.tree(space, links)).encode()
            except PandocError as error:
                at = f"{source}/spaces/{space.id}"
                problems.append(Problem(where=at, reason=str(error)))
    # A moved document's old file goes once its new one is built, never before.
    gone = [old for old, new in retired.items() if new is None or new in wanted]
    with TRACER.start_as_current_span("prepare.write"):
        changes = write_changed(
            docs,
            wanted,
            lambda folder: owned(folder, source, document_classes),
            remove=not problems,
            retired=gone,
        )
        # Once the source's files are as they stay, what no placed document wants and no
        # file links, while no problem was found.
        swept = write_changed(
            docs,
            {},
            lambda folder: unlinked(folder, attached(folder) - set(assets), sources),
            remove=not any(found.values()),
        )
        changes = replace(changes, removed=changes.removed + swept.removed)
        pruned = 0 if problems else conversions.drop_unused()
    log.info(
        "prepare.written",
        source=source,
        written=changes.written,
        unchanged=changes.unchanged,
        removed=changes.removed,
        converted=conversions.converted,
        reused=conversions.reused,
        pruned=pruned,
    )
    return Outcome.of(
        AtlassianCounts(
            documents=sum(1 for each in own if each.path in wanted) + len(folders),
            converted=conversions.converted,
            reused=conversions.reused,
            changes=changes,
            unsupported=unsupported,
        ),
        problems,
        (
            OutcomeWarning(where=each.where, reason=f"{name}'s, read here: {each.reason}")
            for name, problems_of in found.items()
            if name != source
            for each in problems_of
        ),
    )


def prepared_here(run: SourceRun) -> tuple[dict[str, Classes], dict[str, str | None]]:
    """Give each source that this module prepares its document classes, then its site, by name.

    The run's source among them.
    """
    prepared = [each for each in run.sources if __name__ in each.connector.preparers]
    return (
        {
            each.name: tuple(
                known
                for known in DOCUMENT_CLASSES
                if known.document_type in each.connector.document_types
            )
            for each in prepared
        },
        {each.name: getattr(run.settings.sources, each.name).site for each in prepared},
    )


def preflight(run: SourceRun) -> str | None:
    """Refuse a connector whose scope types are not a space's or a project's, by name.

    A site of two sources of pages is refused too, naming them.
    """
    unknown = [
        each.name for each in run.source.connector.scope_types if each not in (SPACE, PROJECT)
    ]
    sources, sites = prepared_here(run)
    site = sites[run.source.name]
    spaced = [name for name, each in sources.items() if Page in each and sites[name] == site]
    if unknown:
        return f"scope types {', '.join(unknown)}: not a space's or a project's, whole"
    if len(spaced) > 1:
        return f"sources {', '.join(spaced)}: two sources of the pages of one site"
    return None


def prepare(run: SourceRun) -> Outcome[AtlassianCounts]:
    """Prepare the document types of the run's source, unless a dry run, with the pandoc found now.

    A dry run ends not run, with no counts, and a warning that says why. The data folder's
    cache of pandoc's conversions is open for this mirror alone, on the source's rows.
    """
    if run.dry_run:
        return Outcome(
            ending="not run", warnings=(OutcomeWarning(where=run.source.name, reason=NOT_COUNTED),)
        )
    try:
        pandoc = Pandoc.find()
    except PandocError as error:
        structlog.get_logger().error("prepare.pandoc_missing", reason=str(error))
        return Outcome.of(problems=(Problem(where="pandoc", reason=str(error)),))
    log, source, settings = structlog.get_logger(), run.source.name, run.settings
    sources, sites = prepared_here(run)
    with opened(
        settings.conversions,
        pandoc.html_converter,
        pandoc.markdown,
        source=source,
        adopted=tuple(sources),
    ) as cache:
        outcome = prepare_atlassian(
            RawStore(settings.raw, source), settings.docs, sites, cache, sources
        )
    for each in (*outcome.problems, *outcome.warnings):
        log.warning("prepare.not_mirrored", source=source, where=each.where, reason=each.reason)
    if outcome.problems:
        log.warning("prepare.nothing_removed", source=source, problems=len(outcome.problems))
    return outcome
