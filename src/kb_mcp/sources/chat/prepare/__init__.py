"""The prepare of a conversation archive: each of its files, as a document of the mirror.

The archive promises to take nothing away, so nothing is removed here: what it has lost
stays in the mirror, under the as-of time that dated it, and is a problem.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import structlog

from kb_mcp.kernel.fields import RepresentationError
from kb_mcp.kernel.names import RefusedError
from kb_mcp.kernel.records import Outcome, Problem
from kb_mcp.mirror.files import (
    SOURCE_FILE,
    Changes,
    documents,
    dumped,
    source_file,
    write_changed,
)
from kb_mcp.mirror.markdown import FrontMatter, Mention, SourceFile, dump, one_line, scope_name
from kb_mcp.sources.chat.prepare.archive import CONVERSATION, listed, read_conversation, unread

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime

    from kb_mcp.kernel.names import Detail
    from kb_mcp.sources.chat.prepare.conversation import Conversation
    from kb_mcp.sources.declaration import Source
    from kb_mcp.sources.stages import SourceRun

# The one role that a conversation's documents take: who wrote, and when.
ROLE = "commenter"


class ChatCounts(Changes):
    """What a prepare of an archive did: files changed, conversations taken, their documents."""

    conversations: int
    documents: int

    def text(self, _detail: Detail) -> str:
        """Write each count on a line of its own, whichever the detail."""
        return "".join(f"{name}: {count}\n" for name, count in self)


def preflight(run: SourceRun) -> str | None:
    """Refuse an archive that is not one, or of another format, before anything is written."""
    if (reason := unread(run.source_table.path)) is None:
        return None
    then = "name the folder that holds source.json, or have its program write it again"
    return f"{run.source.path('path')}: {reason}; {then}"


def prepare(run: SourceRun) -> Outcome[ChatCounts]:
    """Write a document for each file of each conversation that reads whole, unless a dry run.

    One that does not, or that has lost what the mirror took from it, is a problem, and
    leaves its documents and their as-of time as they are.
    """
    if run.dry_run:
        return Outcome(ending="not run")
    source = run.source
    conversations, as_of, problems = read_archive(run)
    wanted = {
        PurePosixPath(source.name, each.id, f"{period}.md"): document(each, period, source)
        for each in conversations
        for period in each.periods
    }
    roles = {each.name: (ROLE,) for each in source.connector.document_types}
    stated = dumped(SourceFile(roles=roles, as_of=as_of))
    # The as-of times go last, so that a run cut short leaves none ahead of its documents.
    done = [
        write_changed(run.settings.docs, files, lambda _: set(), remove=False)
        for files in (wanted, {PurePosixPath(source.name, SOURCE_FILE): stated})
    ]
    counts = ChatCounts(
        written=sum(each.written for each in done),
        unchanged=sum(each.unchanged for each in done),
        removed=0,
        conversations=len(conversations),
        documents=len(wanted),
    )
    log = structlog.get_logger()
    for problem in problems:
        log.warning("chat.problem", where=problem.where, reason=problem.reason)
    log.info("chat.end", **dict(counts), problems=len(problems))
    return Outcome.of(counts, problems)


def read_archive(
    run: SourceRun,
) -> tuple[list[Conversation], dict[str, datetime], list[Problem]]:
    """Read each conversation that the archive or the mirror holds: those whole, and problems.

    Between them, the as-of time of each scope with documents: the archive's for one read,
    else the mirror's.
    """
    source, docs, archive = run.source, run.settings.docs, run.source_table.path
    refused: list[ValueError] = []
    try:
        before = source_file(docs, source.name)
    except RepresentationError as error:
        before = None
        refused.append(error)
    dated = {} if before is None else before.as_of
    taken: dict[str, set[str]] = {}  # the periods of each conversation that the mirror holds
    for path in documents(docs, (f"{source.name}/*/*.md",)):
        taken.setdefault(path.parent.name, set()).add(path.stem)
    found = {path.name for path in listed(archive, "the archive") if path.is_dir()}
    read: list[Conversation] = []
    as_of: dict[str, datetime] = {}
    for name in sorted(found | taken.keys()):
        scope, held = scope_name(source.connector.scope_types[0].name, name), taken.get(name, ())
        was = dated.get(scope) if held else None
        try:
            conversation = whole(run, name, held, was)
        except RefusedError as error:
            refused.append(error)
        else:
            read += [] if conversation is None else [conversation]
            was = conversation.as_of if conversation and conversation.periods else None
        as_of |= {} if was is None else {scope: was}
    parted = [one_line(str(error)).partition(": ") for error in refused]
    return read, as_of, [Problem(where=where, reason=reason) for where, _, reason in parted]


def whole(
    run: SourceRun, name: str, held: Collection[str], was: datetime | None
) -> Conversation | None:
    """Read a conversation, or refuse it, saying what was wrong, where, and what to do.

    Refused too, of one whose periods ``held`` the mirror holds, dated ``was``: one gone, one
    without one of these periods, and one of an earlier as-of time. None for a folder that
    holds no conversation, and never did.
    """
    folder, mirrored = run.source_table.path / name, run.settings.docs / run.source.name / name
    stay = "; its documents in the mirror stay as they are until then" if held else ""
    restore = f"restore it or, if it is gone on purpose, delete {mirrored}{stay}"
    try:
        conversation = read_conversation(folder, run.source.connector.scope_types[0].key)
    except (RepresentationError, RefusedError) as error:
        message = f"{error}; mend the archive{stay}"
        raise RefusedError(message) from None
    if conversation is None:
        if not held:
            return None
        message = f"{name}: gone from the archive; {restore}"
        raise RefusedError(message)
    if was is not None and conversation.as_of < was:
        message = (
            f"{name}/{CONVERSATION}.as_of: earlier than the mirror's, as after an older copy"
            f" is restored; mend the archive{stay}"
        )
        raise RefusedError(message)
    if gone := sorted(set(held) - conversation.periods.keys()):
        more = f", and {len(gone) - 1} more of its files" if gone[1:] else ""
        message = f"{name}/messages/{gone[0]}.jsonl: gone from the archive{more}; {restore}"
        raise RefusedError(message)
    return conversation


def document(conversation: Conversation, period: str, source: Source) -> bytes:
    """Write a file of a conversation as a document: its front matter, then its groups."""
    messages = conversation.periods[period]
    # Each person who wrote, by identity, else by name: their latest name, and their times.
    names: dict[tuple[str | None, str], str] = {}
    posted: dict[tuple[str | None, str], list[datetime]] = {}
    for author, when in ((each.author, each.published) for each in messages):
        if author is not None and author.person:
            person = (author.identity, "" if author.identity else author.name)
            names[person] = author.name
            posted.setdefault(person, []).append(when)
    matter = FrontMatter(
        source=source.name,
        type=source.connector.document_types[0].name,
        id=f"{conversation.id}-{period}",
        key=None,
        title=conversation.titled(period),
        scope=scope_name(source.connector.scope_types[0].name, conversation.id),
        status="",
        subtype=conversation.type,
        labels=(),
        people=tuple(
            Mention(role=ROLE, name=names[person], identity=person[0], at=tuple(times))
            for person, times in posted.items()
        ),
        parent=None,
        links=(),
        created=messages[0].published,
        updated=max(max(each.published, each.updated or each.published) for each in messages),
        version=None,
        revision=conversation.revisions[period],
        url=conversation.url,
        breadcrumb=(),
    )
    return dump(matter, conversation.body(period, source.name)).encode()
