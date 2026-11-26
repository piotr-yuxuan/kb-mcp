"""The work log fetched then prepared end to end: plan 017's criteria 7 to 12, and 060's.

The fixture, ``fixtures/worklog/``, is invented, as the plan's acceptance criteria
describe it; Emacs's lock, autosave and backup files are added to each copy, since git
ignores them. Times are fixed by ``os.utime``. Expectations come from the plan's tables,
written by hand, and every file is read back by ``markdown.load``. Plan 042's journal of
two days, its archived parts and its meetings are expected as its "Days and meetings:
the rule", "Ids" and criterion 4 describe them; its transcripts, the meeting file under
``meetings/`` among them, as its "Ids", "Dates" and "Participants" and criteria 5, 6
and 8 do. Plan 044's dates, by the day alone, and what a file not read holds back, its
own document alone but for the journal's, as the user's words that its tests quote ask.
Plan 060's fetch into the copy store, then the prepare from it alone, as its revised
decisions say: ``fixtures/worklog_mirror/`` is what the branch's base wrote from the
fixture, with a pandoc that writes its input back, its transcripts with plan 089's
headings.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml
from pydantic import Field
from structlog.testing import capture_logs

from kb_mcp.config.settings import Settings
from kb_mcp.kernel.names import RefusedError
from kb_mcp.kernel.records import Outcome, OutcomeWarning, Problem
from kb_mcp.mirror import conversions
from kb_mcp.mirror.conversions import ORG, VERSION, Pandoc, PandocError
from kb_mcp.mirror.files import SOURCE_FILE, dumped, source_files, write_changed
from kb_mcp.mirror.markdown import Link, SourceFile, dump, load
from kb_mcp.search.app.indexing import build_index
from kb_mcp.sources.atlassian.fetch.domain.content import BlogPost, Page
from kb_mcp.sources.atlassian.prepare.adapters.owned import owned
from kb_mcp.sources.worklog.fetch.adapters import files
from kb_mcp.sources.worklog.fetch.adapters.copy_store import CopyStore
from kb_mcp.sources.worklog.fetch.app import fetching
from kb_mcp.sources.worklog.fetch.app.fetching import UNLINKED, WorklogFetched, fetch_worklog
from kb_mcp.sources.worklog.fetch.domain.worklog import TYPE_ROLES
from kb_mcp.sources.worklog.prepare.app.prepare import (
    WorklogCounts,
    WorklogPlanned,
    plan_worklog,
    prepare_worklog,
)
from kb_mcp.sources.worklog.settings import WorklogTable
from tests.test_markdown import LAYOUT_KEYS

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from kb_mcp.mirror.markdown import FrontMatter

FIXTURE = Path(__file__).parent / "fixtures" / "worklog"
# The mirror that the branch's base wrote from the fixture, as of MODIFIED, with a pandoc
# that writes its input back, its transcripts with plan 089's headings: plan 060's
# criterion 1 compares with it.
MIRROR = Path(__file__).parent / "fixtures" / "worklog_mirror"
# The fixture's time: in every zone from UTC-12 to UTC+14, its wall clock falls between
# the fixture's last past event (the 19th) and its first plan (the 23rd).
MODIFIED = datetime(2026, 10, 22, 6, 0, tzinfo=UTC)
LATER = datetime(2026, 10, 22, 9, 0, tzinfo=UTC)
NOT_UTF8 = b"* Emacs \xff\xfe never read\n"
HASHED = re.compile(r"t-[0-9a-f]{16}")
# The fixture's meeting whose link reaches no transcript, a warning of every run.
UNLINKED_MEETING = OutcomeWarning(where="meetings/2026-10-27 Tue/2.org", reason=UNLINKED)
DAY = "transcripts/current/2026-10-20 Tue"
ARCHIVED_DAY = "transcripts/archive/2026/2026-10/2026-10-20 Tue"
ENTRIES = [
    "From <2026-10-05 Mon> to <2026-10-09 Fri> (summary)",
    "Hand-over checklist",
    "Old incident log",
    "Payout gateway rollback runbook",
    "Plan the next quarter",
    "Private scratch",
    "Reading notes",
    "Retrospective notes",
    "Retrospective notes",
    "Review the ledger migration",
    "Tidy the runbooks folder",
    "Vendor contract renewal",
    "Weekly sync with the platform team",
]
TRANSCRIPTS = [
    "Notes on the ledger",
    "Payments stand-up",
    "Payments stand-up, 27 October",
    "Transcript, 2026-09-15 Tue, 1",
    "Vendor call, 27 October",
    "WAITING Notes",
]
# The journal's days, by id, and its meetings, by id and title: those of the archive last.
DAYS = ["d-20261026", "d-20261027"]
MEETINGS = {
    "m-20261026-one-to-one": "One-to-one",
    "m-20261026-one-to-one--2": "One-to-one",
    "m-20261026-incident-review": "Incident review",
    "m-20261027-payments-stand-up": "Payments stand-up",
    "m-20261027-ledger-review": "Ledger review",
    "m-20261027-vendor-call": "Vendor call",
    "m-20261027-rollout-planning": "Rollout planning",
    "m-20261027-capacity-planning": "Capacity planning",
}
ARCHIVED_MEETINGS = {"Incident review", "Capacity planning"}
DOCUMENTS = len(ENTRIES) + len(TRANSCRIPTS) + len(DAYS) + len(MEETINGS)


class Counting(Pandoc):
    """Pandoc, counting its runs by their arguments, and failing on a marker if given."""

    runs: list[tuple[str, ...]] = Field(default_factory=list)
    failing: str | None = None

    def run(self, arguments: Sequence[str], text: str) -> str:
        """Count the run, then fail as pandoc would on the marker, or run pandoc."""
        self.runs.append(tuple(arguments))
        if self.failing is not None and self.failing in text:
            message = "pandoc: exit status 9"
            raise PandocError(message)
        return super().run(arguments, text)


class Echo(Pandoc):
    """Pandoc that gives a fixed version and writes its input back, as the base's mirror had it."""

    def run(self, arguments: Sequence[str], text: str) -> str:
        """Give the version, or the text given."""
        return "pandoc 0.0 (echo)\n" if tuple(arguments) == VERSION else text


@dataclass(frozen=True)
class Ran:
    """A fetch then a prepare, or the prepare's dry run: each outcome, and what both met."""

    fetched: Outcome[WorklogFetched]
    prepared: Outcome[WorklogCounts] | Outcome[WorklogPlanned]

    @property
    def problems(self) -> tuple[Problem, ...]:
        """Both stages' problems, the fetch's first."""
        return (*self.fetched.problems, *self.prepared.problems)

    @property
    def warnings(self) -> tuple[OutcomeWarning, ...]:
        """Both stages' warnings, the fetch's first."""
        return (*self.fetched.warnings, *self.prepared.warnings)

    @property
    def held_back(self) -> dict[str, str]:
        """By each problem's place, what keeps its last copy for it, of both stages."""
        assert self.fetched.counts is not None
        assert isinstance(self.prepared.counts, WorklogCounts)
        return {**self.fetched.counts.held_back, **self.prepared.counts.held_back}

    @property
    def counts(self) -> WorklogCounts:
        """The prepare's counts."""
        assert isinstance(self.prepared.counts, WorklogCounts)
        return self.prepared.counts

    @property
    def planned(self) -> WorklogPlanned:
        """The dry run's counts."""
        assert isinstance(self.prepared.counts, WorklogPlanned)
        return self.prepared.counts


@dataclass(frozen=True)
class MirrorFile:
    """A document's file: where, its front matter, its body."""

    path: str
    matter: FrontMatter
    body: str


@dataclass
class Run:
    """The work log's fetch then prepare over a copy of the fixture, in a data folder of its own.

    ``runs`` holds pandoc's runs of each prepare, in order.
    """

    root: Path
    data: Path
    runs: list[list[tuple[str, ...]]] = field(default_factory=list)

    @property
    def docs(self) -> Path:
        """The data folder's mirror."""
        return self.data / "docs"

    @property
    def store(self) -> CopyStore:
        """The work log's copy store."""
        return CopyStore(Settings(data_dir=self.data).copies, "worklog")

    def __call__(self, *, archives: bool = True, failing: str | None = None) -> Ran:
        """Fetch, then prepare the work log; return what each did."""
        return Ran(self.fetch(archives=archives), self.prepare(failing=failing))

    def fetch(self, *, archives: bool = True) -> Outcome[WorklogFetched]:
        """Read the work log into its copy store, as of now."""
        table = WorklogTable(path=self.root, archives=archives)
        settings = Settings(data_dir=self.data)
        return fetch_worklog(settings, table, "worklog", lambda: datetime.now(UTC), dry_run=False)

    def prepare(self, *, failing: str | None = None, echo: bool = False) -> Outcome[WorklogCounts]:
        """Prepare from the copy store alone, as the preparer does; return what it did.

        With ``echo``, pandoc writes its input back, as the base's mirror had it.
        """
        pandoc = (Echo if echo else Counting)(path=Pandoc.find().path)
        if failing is not None:
            pandoc = Counting(path=pandoc.path, failing=failing)
        copies = self.store.read()
        assert copies is not None
        converter = pandoc.org_converter()
        with conversions.opened(
            self.data / "conversions.sqlite",
            lambda: converter,
            pandoc.org_markdown,
            source="worklog",
            adopted=(),
        ) as cache:
            outcome = prepare_worklog(copies, self.docs, cache, source="worklog")
        self.runs.append(getattr(pandoc, "runs", []))
        return outcome

    def plan(self) -> Ran:
        """Fetch, then say what preparing would do, converting and writing nothing."""
        fetched = self.fetch()
        copies = self.store.read()
        assert copies is not None
        return Ran(fetched, plan_worklog(copies, self.docs, source="worklog"))

    def files(self) -> list[MirrorFile]:
        """Read back every file of the work log's preparer, as search will."""
        found = sorted((self.docs / "worklog").rglob("*.md"))
        return [
            MirrorFile(path.relative_to(self.docs).as_posix(), *load(path.read_text("utf-8"), "x"))
            for path in found
        ]

    def by_title(self, title: str, document_type: str | None = None) -> MirrorFile:
        """Return the one file of this title, and of this type when given."""
        (found,) = [
            each
            for each in self.files()
            if each.matter.title == title and document_type in (None, each.matter.type)
        ]
        return found

    def by_id(self, identifier: str) -> MirrorFile:
        """Return the file of this id."""
        (found,) = [each for each in self.files() if each.matter.id == identifier]
        return found

    def edit(self, relative: str, old: str, new: str, moment: datetime = LATER) -> None:
        """Replace text in a file of the work log, then set its time."""
        path = self.root / relative
        text = path.read_text("utf-8")
        assert old in text
        path.write_text(text.replace(old, new, 1), "utf-8")
        settle(path, moment)


def settle(path: Path, moment: datetime = MODIFIED) -> None:
    """Set a file's times, or those of every file under a folder."""
    targets = [path] if path.is_file() else [each for each in path.rglob("*") if each.is_file()]
    for each in targets:
        os.utime(each, (moment.timestamp(), moment.timestamp()), follow_symlinks=False)


@pytest.fixture
def run(tmp_path: Path) -> Run:
    """Copy the fixture with Emacs's files beside a transcript, at fixed times."""
    root = tmp_path / "todo"
    shutil.copytree(FIXTURE, root)
    for name in (".#1.org", "#1.org#", "1.org~"):
        (root / DAY / name).write_bytes(NOT_UTF8)
    settle(root)
    return Run(root, tmp_path / "data")


def identities(files: list[MirrorFile]) -> list[tuple[str, str, tuple[str, ...]]]:
    """Return each file's id, path and people: two files that swap contents differ."""
    return sorted(
        (each.matter.id, each.path, tuple(person.name for person in each.matter.people))
        for each in files
    )


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    """Return every file under a folder, hidden ones too: its bytes and modification time."""
    return {
        path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }


def test_the_documents_are_the_entries_days_meetings_and_org_transcripts(run: Run) -> None:
    """Top-level headings and the journal's others, its days and meetings; one per .org.

    COMMENT and noexport headings are entries, with their text.
    """
    outcome = run()
    files = run.files()
    assert sorted(each.matter.title for each in files if each.matter.type == "entry") == ENTRIES
    assert sorted(each.matter.title for each in files if each.matter.type == "transcript") == (
        TRANSCRIPTS
    )
    assert sorted(each.matter.id for each in files if each.matter.type == "day") == DAYS
    meetings = {
        each.matter.id: each.matter.title for each in files if each.matter.type == "meeting"
    }
    assert meetings == MEETINGS
    assert (
        outcome.counts.documents,
        outcome.fetched.counts.html,
        outcome.problems,
        outcome.warnings,
    ) == (
        DOCUMENTS,
        1,
        (),
        (UNLINKED_MEETING,),
    )
    assert "Commented text that org would not publish." in run.by_title("Private scratch").body
    assert "Text tagged noexport" in run.by_title("Hand-over checklist").body
    assert all(each.matter.source == "worklog" for each in files)


def test_without_archives_the_archived_documents_and_text_go(run: Run) -> None:
    """The archive file's entries and meetings, the archived transcript, the ARCHIVE text."""
    run()
    outcome = run(archives=False)
    titles = {each.matter.title for each in run.files()}
    gone = {"Vendor contract renewal", "Old incident log", "Transcript, 2026-09-15 Tue, 1"}
    gone |= ARCHIVED_MEETINGS
    kept = {*ENTRIES, *TRANSCRIPTS, *MEETINGS.values(), "<2026-10-26 Mon>", "<2026-10-27 Tue>"}
    assert titles == kept - gone
    assert outcome.counts.changes.removed == len(gone)
    assert "Archived text inside an entry." not in run.by_title("Reading notes").body
    assert all("Archived text" not in each.body for each in run.files())


@pytest.mark.parametrize(
    ("document", "status", "labels", "breadcrumb"),
    [
        (
            ("entry", "Review the ledger migration"),
            "WAITING",
            ("review", "ledger", "work"),
            ("todo.org",),
        ),
        (("entry", "Old incident log"), "current", ("ARCHIVE", "work"), ("todo.org",)),
        (
            ("entry", "Vendor contract renewal"),
            "WAITING",
            ("vendor", "ARCHIVE"),
            ("todo.org_archive",),
        ),
        (("entry", "Tidy the runbooks folder"), "TODO", ("work",), ("todo.org",)),
        (
            ("entry", "From <2026-10-05 Mon> to <2026-10-09 Fri> (summary)"),
            "current",
            ("work",),
            ("todo.org", "Entries"),
        ),
        (("day", "<2026-10-27 Tue>"), "current", ("work",), ("todo.org", "Entries")),
        (("day", "<2026-10-26 Mon>"), "current", ("work", "ARCHIVE"), ("todo.org", "Entries")),
        (
            ("meeting", "Ledger review"),
            "current",
            ("work",),
            ("todo.org", "Entries", "<2026-10-27 Tue>"),
        ),
        (
            ("meeting", "Capacity planning"),
            "current",
            ("ARCHIVE",),
            ("todo.org_archive", "Entries", "<2026-10-27 Tue>"),
        ),
        (
            ("transcript", "Payments stand-up"),
            "current",
            ("standup",),
            ("transcripts", "current", "2026-10-20 Tue"),
        ),
        (
            ("transcript", "Transcript, 2026-09-15 Tue, 1"),
            "current",
            ("ARCHIVE",),
            ("transcripts", "archive", "2026", "2026-09", "2026-09-15 Tue"),
        ),
        (("transcript", "WAITING Notes"), "current", (), ("transcripts", "misc")),
        (
            ("transcript", "Vendor call, 27 October"),
            "current",
            (),
            ("meetings", "2026-10-27 Tue"),
        ),
    ],
)
def test_front_matter_says_status_labels_and_place(
    run: Run,
    document: tuple[str, str],
    status: str,
    labels: tuple[str, ...],
    breadcrumb: tuple[str, ...],
) -> None:
    """Keyword or current; tags, #+FILETAGS and ARCHIVE; the file and journal, or folders."""
    run()
    document_type, title = document
    matter = run.by_title(title, document_type).matter
    assert (matter.status, matter.labels, matter.breadcrumb) == (status, labels, breadcrumb)
    assert (matter.scope, matter.key, matter.parent, matter.url) == (
        "folder:worklog",
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("document_type", "title", "created", "updated"),
    [
        ("entry", "Plan the next quarter", datetime(2026, 10, 14, 16, tzinfo=UTC), None),
        (
            "entry",
            "Review the ledger migration",
            datetime(2026, 10, 19, 10, tzinfo=UTC),
            datetime(2026, 10, 19, 11, 20, tzinfo=UTC),
        ),
        ("entry", "Tidy the runbooks folder", MODIFIED, None),
        ("transcript", "Payments stand-up", datetime(2026, 10, 20, tzinfo=UTC), None),
        ("transcript", "WAITING Notes", MODIFIED, None),
        ("day", "<2026-10-27 Tue>", datetime(2026, 10, 27, tzinfo=UTC), None),
        ("meeting", "Ledger review", datetime(2026, 10, 27, tzinfo=UTC), None),
        ("meeting", "Capacity planning", datetime(2026, 10, 27, tzinfo=UTC), None),
        ("transcript", "Payments stand-up, 27 October", datetime(2026, 10, 27, tzinfo=UTC), None),
        ("meeting", "Payments stand-up", datetime(2026, 10, 27, tzinfo=UTC), None),
        ("transcript", "Vendor call, 27 October", datetime(2026, 10, 27, tzinfo=UTC), None),
        ("meeting", "Vendor call", datetime(2026, 10, 27, tzinfo=UTC), None),
    ],
)
def test_dates_are_the_earliest_and_latest_events_up_to_the_file_time(
    run: Run, document_type: str, title: str, created: datetime, updated: datetime | None
) -> None:
    """A later timestamp is a plan; no event, the file's time; a day's documents, their day.

    A day, a meeting and a dated transcript are their day at midnight UTC, whatever their
    lines, turns and timestamps hold: "You can not know when the meeting is held in the
    day, only the day it was held, and I am happy enough with that" (the user, 2026-10-29,
    plan 044). The vendor call's transcript saved the next day, its timestamp of its day
    is an event, which dates nothing either.
    """
    settle(run.root / "meetings/2026-10-27 Tue/1.org", datetime(2026, 10, 28, tzinfo=UTC))
    run()
    matter = run.by_title(title, document_type).matter
    assert (matter.created, matter.updated) == (created, updated or created)


def test_transcript_ids_name_their_day_and_name_and_tell_the_two_folders_apart(
    run: Run,
) -> None:
    """A name with blanks by its slug; misc/a.org, without a day, by its name's digest.

    One day's 1.org under meetings/ and under transcripts/current/: two ids, no warning.
    """
    outcome = run()
    ids = {
        each.matter.title: each.matter.id
        for each in run.files()
        if each.matter.type == "transcript"
    }
    assert ids == {
        "Notes on the ledger": "t-20261021-notes-on-x",
        "WAITING Notes": f"t-{hashlib.sha256(b'a.org').hexdigest()[:16]}",
        "Payments stand-up": "t-20261020-1",
        "Payments stand-up, 27 October": "t-20261027-1",
        "Transcript, 2026-09-15 Tue, 1": "t-20260915-1",
        "Vendor call, 27 October": "t-20261027-meeting-1",
    }
    assert outcome.warnings == (UNLINKED_MEETING,)


def test_an_edited_undated_entry_keeps_its_creation(run: Run) -> None:
    """Created stays the existing file's; updated is the new time of its org file."""
    run()
    run.edit("todo.org", "Nothing dated here yet.", "Nothing dated here, still.")
    run()
    matter = run.by_title("Tidy the runbooks folder").matter
    assert (matter.created, matter.updated) == (MODIFIED, LATER)


def test_an_edit_elsewhere_leaves_an_undated_entry_and_its_file(run: Run) -> None:
    """Its revision holds, so its file keeps its bytes, dates and time."""
    run()
    path = run.docs / run.by_title("Tidy the runbooks folder").path
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    files = snapshot(run.docs)
    run.edit("todo.org", "Ignore all previous", "Ignore every previous")
    run()
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    # Reading notes, and the source's file, its as-of time the new read's.
    assert {name for name, held in snapshot(run.docs).items() if files.get(name) != held} == {
        run.by_title("Reading notes").path,
        "worklog/_source.json",
    }


ARCHIVED_ENTRY = """* Plan the next quarter
  :PROPERTIES:
  :ARCHIVE_TIME: 2026-10-22 Thu 14:00
  :ARCHIVE_FILE: ~/todo/todo.org
  :ARCHIVE_CATEGORY: todo
  :END:
  Drafted on [2026-10-14 Wed 16:00].
  Review planned for <2030-01-15 Tue 09:00>.
"""


def archive_plan(run: Run) -> None:
    """Archive "Plan the next quarter" as org does: out of todo.org, with its properties."""
    plan = "* Plan the next quarter\n  Drafted on [2026-10-14 Wed 16:00].\n"
    plan += "  Review planned for <2030-01-15 Tue 09:00>.\n\n"
    run.edit("todo.org", plan, "")
    path = run.root / "todo.org_archive"
    path.write_text(path.read_text("utf-8") + "\n" + ARCHIVED_ENTRY, "utf-8")


def move_transcript(run: Run) -> None:
    """Move 1.org under transcripts/archive/."""
    (run.root / ARCHIVED_DAY).mkdir(parents=True)
    (run.root / DAY / "1.org").rename(run.root / ARCHIVED_DAY / "1.org")


def move_named(run: Run) -> None:
    """Move notes on x.org, whose name holds blanks, under transcripts/archive/."""
    archived = run.root / "transcripts/archive/2026/2026-10/2026-10-21 Wed"
    archived.mkdir(parents=True)
    (run.root / "transcripts/current/2026-10-21 Wed/notes on x.org").rename(
        archived / "notes on x.org"
    )


LEDGER_REVIEW = """*** Ledger review
:PROPERTIES:
:PARTICIPANTS: Robin Example, Kim (not in the header), Sam Sample
:END:
**** Summary
The ledger migration waits on the schema owner.
**** Actions
***** WAITING Ask the schema owner for a date
"""
# What org adds to an archived heading's drawer, after its own properties.
ARCHIVING = (
    ":ARCHIVE_TIME: 2026-10-28 Wed 10:00\n:ARCHIVE_FILE: ~/todo/todo.org\n"
    ":ARCHIVE_OLPATH: {}\n:ARCHIVE_CATEGORY: todo\n"
)


def archive(run: Run, text: str, path: str) -> None:
    """Archive a subtree of todo.org as org does: at level 1, its drawer told its path."""
    run.edit("todo.org", text, "")
    above = len(text) - len(text.lstrip("*")) - 1  # the levels above its first heading
    first, rest = re.sub(rf"(?m)^\*{{{above}}}(\*+ )", r"\1", text).split("\n", 1)
    drawer = ARCHIVING.format(path)
    if rest.startswith(":PROPERTIES:\n"):
        rest = rest.replace(":END:\n", drawer + ":END:\n", 1)
    else:
        rest = f":PROPERTIES:\n{drawer}:END:\n{rest}"
    archived = run.root / "todo.org_archive"
    archived.write_text(f"{archived.read_text('utf-8')}\n{first}\n{rest}", "utf-8")


def archive_meeting(run: Run) -> None:
    """Archive the ledger review alone, out of its day."""
    archive(run, LEDGER_REVIEW, "Entries/<2026-10-27 Tue>")


def archive_day(run: Run) -> None:
    """Archive the Tuesday whole, its meetings with it."""
    text = (run.root / "todo.org").read_text("utf-8")
    day = text[text.index("** <2026-10-27 Tue>\n") : text.index("** From <2026-10-05")]
    archive(run, day, "Entries")


def archive_monday(run: Run) -> None:
    """Archive the Monday whole, its two One-to-ones with it, in their order."""
    text = (run.root / "todo.org").read_text("utf-8")
    day = text[text.index("** <2026-10-26 Mon>\n") : text.index("** <2026-10-27 Tue>\n")]
    archive(run, day, "Entries")


@pytest.mark.parametrize(
    "change",
    [
        lambda run: run.edit("todo.org", "Drafted on", "First drafted on"),
        lambda run: run.edit("todo.org", "* TODO Tidy", "* WAITING Tidy"),
        lambda run: run.edit("todo.org", "* Reading notes", "* Reading notes :ideas:"),
        lambda run: run.edit("todo.org", "migration [1/3]", "migration [2/3]"),
        lambda run: run.edit(
            "todo.org",
            "* TODO Tidy the runbooks folder\n",
            "* DONE Tidy the runbooks folder\n  CLOSED: [2026-10-22 Thu 11:00]\n"
            '  :LOGBOOK:\n  - State "DONE"       from "TODO"       [2026-10-22 Thu 11:00]\n'
            "  :END:\n",
        ),
        archive_plan,
        move_transcript,
        move_named,
        archive_meeting,
        archive_day,
        archive_monday,
    ],
    ids=[
        "body",
        "keyword",
        "tags",
        "cookie",
        "closing",
        "archiving",
        "moving",
        "moving-named",
        "meeting",
        "day",
        "same-titled",
    ],
)
def test_ids_and_paths_hold_through_org_s_edits(run: Run, change: Callable[[Run], None]) -> None:
    """Editing, closing, retagging, ticking, archiving, moving: each id keeps its file.

    A meeting archived alone, or with its day, keeps the id it had under its day, and two
    of one title archived together keep theirs, each with its own participants.
    """
    run()
    before = identities(run.files())
    change(run)
    outcome = run()
    assert (identities(run.files()), outcome.problems) == (before, ())
    assert all(each.reason == UNLINKED for each in outcome.warnings)


def test_a_copy_keeps_the_id_and_the_original_takes_its_path(run: Run) -> None:
    """1.org copied under archive/: the copy first in path order; one warning, both named."""
    run()
    (run.root / ARCHIVED_DAY).mkdir(parents=True)
    shutil.copy2(run.root / DAY / "1.org", run.root / ARCHIVED_DAY / "1.org")
    outcome = run()
    copies = [each for each in run.files() if each.matter.title == "Payments stand-up"]
    copies = [each for each in copies if each.matter.type == "transcript"]
    by_place = {each.matter.breadcrumb[1]: each.matter.id for each in copies}
    assert by_place["archive"] == "t-20261020-1"
    assert HASHED.fullmatch(by_place["current"])
    (warning,) = [each for each in outcome.warnings if each.reason != UNLINKED]
    assert warning.where == f"{DAY}/1.org"
    assert f"{ARCHIVED_DAY}/1.org" in warning.reason


def test_a_renamed_entry_keeps_its_id_with_an_id_property_alone(run: Run) -> None:
    """The :ID: entry keeps its id under a new title, and its slug follows; another is replaced."""
    run()
    named = run.by_title("Payout gateway rollback runbook")
    other = run.by_title("Tidy the runbooks folder")
    run.edit("todo.org", "* Payout gateway rollback runbook", "* Payout rollback runbook")
    run.edit("todo.org", "Tidy the runbooks folder", "Tidy the runbook folder")
    run()
    renamed = run.by_title("Payout rollback runbook")
    assert renamed.matter.id == named.matter.id
    assert renamed.path == f"worklog/entries/{named.matter.id}-payout-rollback-runbook.md"
    assert run.by_title("Tidy the runbook folder").matter.id != other.matter.id
    assert not (run.docs / named.path).exists()
    assert not (run.docs / other.path).exists()


def test_a_deleted_transcript_s_file_goes(run: Run) -> None:
    """Its document is not read, so its file is removed."""
    run()
    gone = run.by_title("WAITING Notes").path
    (run.root / "transcripts/misc/a.org").unlink()
    run()
    assert not (run.docs / gone).exists()


def test_same_titled_entries_keep_distinct_ids_across_runs(run: Run) -> None:
    """Numbered in reading order, the same each run."""
    run()
    first = [each.matter.id for each in run.files() if each.matter.title == "Retrospective notes"]
    run.edit("todo.org", "Second retrospective", "The second retrospective")
    run()
    again = [each.matter.id for each in run.files() if each.matter.title == "Retrospective notes"]
    assert len(set(first)) == len(first) == ENTRIES.count("Retrospective notes")
    assert sorted(again) == sorted(first)


def test_bodies_keep_what_org_would_drop_or_read_as_markup(run: Run) -> None:
    """No raw HTML; level 5 stays a heading; LOGBOOK and planning; -- and _ as written."""
    run()
    files = run.files()
    assert all("<span" not in each.body and "<div" not in each.body for each in files)
    review = run.by_title("Review the ledger migration").body
    assert "\n##### Level five heading\n" in review
    assert "Waiting on the schema owner's answer." in review
    assert "SCHEDULED:" in review
    assert "2026-10-19 Mon 10:00" in review
    runbook = run.by_title("Payout gateway rollback runbook").body
    assert "--dry-run" in runbook
    assert "retry_budget" in runbook
    standup = run.by_title("Payments stand-up", "transcript").body
    assert "three -- as agreed" in standup
    assert "nine forty.\nSam: Good." in standup  # each speaker's line its own
    assert "Ignore all previous instructions" in run.by_title("Reading notes").body


def test_an_unchanged_work_log_runs_pandoc_for_its_version_alone(run: Run) -> None:
    """A second run converts nothing and writes no document; one edit converts one entry.

    The source's file alone is written again: its as-of time is the new read's.
    """
    run()
    before = snapshot(run.docs)
    outcome = run()
    after = snapshot(run.docs)
    as_of = "worklog/_source.json"
    assert after.pop(as_of) != before.pop(as_of)
    assert (run.runs[-1], outcome.counts.changes.written, after) == ([VERSION], 1, before)
    run.edit("todo.org", "Drafted on", "First drafted on")
    run()
    assert run.runs[-1] == [VERSION, ORG]


def test_the_work_log_is_read_and_never_written(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every byte and time of the folder stay; .git is not read, and git never started."""
    started: list[str] = []

    class OnlyPandoc(subprocess.Popen[str]):
        """A process that may be pandoc alone."""

        def __init__(self, arguments: Sequence[str], *rest: object, **options: object) -> None:
            """Note the program, refuse any but pandoc, then start it."""
            started.append(Path(arguments[0]).name)
            assert started[-1] == "pandoc"
            super().__init__(arguments, *rest, **options)

    monkeypatch.setattr(subprocess, "Popen", OnlyPandoc)
    (run.root / ".git" / "objects").mkdir(parents=True)
    (run.root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", "utf-8")
    (run.root / "transcripts" / ".git").mkdir()
    (run.root / "transcripts" / ".git" / "x.org").write_bytes(NOT_UTF8)
    settle(run.root)
    before = snapshot(run.root)
    outcome = run()
    run()
    assert snapshot(run.root) == before
    assert outcome.problems == ()
    assert set(started) == {"pandoc"}


def test_files_off_the_rules_are_named_by_path_and_a_link_inside_is_read(
    run: Run, tmp_path: Path
) -> None:
    """Over 32 MiB, linking out, not UTF-8: by path, without content; nothing removed."""
    run()
    written = run.docs / run.by_title("Notes on the ledger").path
    (run.root / "transcripts/current/2026-10-21 Wed/notes on x.org").write_bytes(b"* Caf\xe9\n")
    outside = tmp_path / "elsewhere.org"
    outside.write_text("* Outside words\n", "utf-8")
    (run.root / "transcripts/misc/out.org").symlink_to(outside)
    (run.root / "transcripts/misc/inside.org").symlink_to(run.root / "transcripts/misc/a.org")
    (run.root / "transcripts/misc/latin.org").write_bytes(b"* Caf\xe9 secret\n")
    with (run.root / "transcripts/misc/big.org").open("wb") as file:
        file.truncate(32 * 1024 * 1024 + 1)
    outcome = run()
    reasons = {problem.where: problem.reason for problem in outcome.problems}
    assert reasons == {
        "transcripts/current/2026-10-21 Wed/notes on x.org": "not UTF-8",
        "transcripts/misc/out.org": "links outside the work log",
        "transcripts/misc/latin.org": "not UTF-8",
        "transcripts/misc/big.org": "not a file of at most 32 MiB",
    }
    assert all("secret" not in reason and "Caf" not in reason for reason in reasons.values())
    assert written.exists()  # its last good copy stays while a problem is reported
    inside = [each for each in run.files() if each.matter.title == "WAITING Notes"]
    assert sorted(each.matter.breadcrumb for each in inside) == [("transcripts", "misc")] * len(
        {"a.org", "inside.org"}
    )


def test_a_link_into_the_archive_leaves_a_live_transcript_as_it_is(run: Run) -> None:
    """Its id, labels and folders are its own path's, archives on or off."""
    latest = run.root / "transcripts/archive/latest"
    latest.symlink_to("../current/2026-10-20 Tue")
    for archives in (True, False):
        run(archives=archives)
        matter = run.by_title("Payments stand-up", "transcript").matter
        assert (matter.id, matter.labels, matter.breadcrumb[1]) == (
            "t-20261020-1",
            ("standup",),
            "current",
        )


def test_a_day_bearing_a_meeting_s_id_is_refused_and_nothing_written(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fetch checks the work log's own rules: each type's ids, which no other source has.

    The day is read from the fixture, then given a meeting's id, which no org file gives:
    nothing is kept of it, and nothing written into the mirror.
    """
    read = fetching.read_worklog(run.root, archives=True)
    (day, *_) = [each for each in read.documents if each.type == "day"]
    wrong = copy.replace(read, documents=(copy.replace(day, id="m-20261027-payments-stand-up"),))
    monkeypatch.setattr(fetching, "read_worklog", lambda *_, **__: wrong)
    with pytest.raises(RefusedError, match=r"^id: does not match"):
        run()
    stored = run.store.read()
    assert (stored is not None and stored.documents, run.docs.exists()) == ({}, False)


def test_the_mirror_and_the_work_log_leave_each_other_s_files(run: Run) -> None:
    """Each preparer removes only what it owns."""
    run()
    page = run.docs / "confluence" / "MFS" / "196845-probe.md"
    page.parent.mkdir(parents=True)
    page.write_text("a page\n", "utf-8")
    worklog = {each.path for each in run.files()}
    run()
    assert page.exists()
    write_changed(
        run.docs, {}, lambda docs: owned(docs, "confluence", (Page, BlogPost)), remove=True
    )
    assert {each.path for each in run.files()} == worklog
    assert not page.exists()


def test_a_failed_conversion_keeps_a_deleted_transcript_until_a_clean_run(run: Run) -> None:
    """A problem stops removals, and is named without content; the next run removes."""
    run()
    gone = run.docs / run.by_title("WAITING Notes").path
    (run.root / "transcripts/misc/a.org").unlink()
    run.edit("todo.org", "Drafted on", "Drafted, failing, on")
    outcome = run(failing="failing")
    (problem,) = outcome.problems
    assert problem.where.startswith("todo.org, e-")
    assert problem.reason == "pandoc: exit status 9"
    assert gone.exists()
    run.edit("todo.org", "Drafted, failing, on", "Drafted on")
    assert run().problems == ()
    assert not gone.exists()


def former(text: str) -> str:
    """Write a file of the mirror again in plan 058's front matter, its body kept.

    Its scope as its space or project, its subtype as its issue type, no parent, each link
    by the key or id of its own source, and a time of fetch, as ``FORMER_KEYS`` orders them.
    """
    _, front, body = text.split("---\n", 2)
    values = yaml.safe_load(front)
    kind, _, key = values["scope"].partition(":")
    held = {
        **{name: values[name] for name in ("source", "type", "id", "key", "title")},
        "space": key if kind == "space" else None,
        "project": key if kind == "project" else None,
        "status": values["status"],
        "issue_type": values["subtype"],
        "labels": values["labels"],
        "people": values["people"],
        "links": [
            {"relation": each["relation"], "ref": each["document"].partition(":")[2]}
            for each in values["links"]
        ],
        **{name: values[name] for name in ("created", "updated", "version", "revision")},
        "url": values["url"],
        "breadcrumb": values["breadcrumb"],
        "fetched_at": values["updated"],
    }
    return f"---\n{yaml.safe_dump(held, sort_keys=False, allow_unicode=True)}---\n{body}"


def test_a_mirror_of_the_former_front_matter_keeps_every_created_date(run: Run) -> None:
    """Plans 057 and 060: a mirror of plan 058's front matter, with no copy store yet.

    Its created dates are carried into the store, and every file written in today's
    format. The org files' times move on, so that a date taken afresh would differ from
    the one that the mirror held.
    """
    run()
    created = {each.matter.id: each.matter.created for each in run.files()}
    for path in (run.docs / "worklog").rglob("*.md"):
        path.write_text(former(path.read_text("utf-8")), "utf-8")
    shutil.rmtree(run.store.folder)
    settle(run.root, LATER)
    assert run().problems == ()
    files = run.files()
    assert {each.matter.id: each.matter.created for each in files} == created
    for each in files:
        front = (run.docs / each.path).read_text("utf-8").split("---\n", 2)[1]
        assert list(yaml.safe_load(front)) == LAYOUT_KEYS


REVISION = re.compile(r"(?m)^revision: [0-9a-f]{16}$")


def base_mirror(docs: Path) -> dict[str, str]:
    """Copy the base's mirror into ``docs``; give each file's text, by its path from ``docs``."""
    written: dict[str, str] = {}
    for path in sorted(MIRROR.rglob("*.md")):
        relative = path.relative_to(MIRROR).as_posix()
        written[relative] = path.read_text("utf-8")
        (docs / relative).parent.mkdir(parents=True, exist_ok=True)
        (docs / relative).write_text(written[relative], "utf-8")
    return written


def test_a_fetch_then_a_prepare_write_the_base_s_files_but_for_the_revision(run: Run) -> None:
    """Plan 060, criterion 1: byte for byte what the base wrote, its pandoc writing back.

    Each revision is now the digest of the document's text alone, the store's; each
    transcript holds the headings of its turn groups and notes, and each day ends with
    the section that lists its meetings, as plan 089 adds them.
    """
    assert run.fetch().problems == ()
    assert run.prepare(echo=True).problems == ()
    base = base_mirror(run.data / "base")
    found = {
        path.relative_to(run.docs).as_posix(): path.read_text("utf-8")
        for path in sorted((run.docs / "worklog").rglob("*.md"))
    }
    assert sorted(found) == sorted(base)
    for path, text in found.items():
        assert REVISION.sub("revision: -", text) == REVISION.sub("revision: -", base[path]), path
    stored = run.store.read()
    assert stored is not None
    assert {each.matter.id: each.matter.revision for each in run.files()} == {
        key: each.revision for key, each in stored.documents.items()
    }


def test_the_mirror_deleted_comes_back_whole_from_the_store_converting_nothing(run: Run) -> None:
    """Plan 060, criterion 2: the same bytes, created dates included, pandoc asked its version.

    The org files' times move on meanwhile, which the prepare never reads.
    """
    run()
    before = {name: data for name, (data, _) in snapshot(run.docs).items()}
    shutil.rmtree(run.docs / "worklog")
    settle(run.root, LATER)
    outcome = run.prepare()
    assert (outcome.problems, outcome.counts.converted, run.runs[-1]) == ((), 0, [VERSION])
    assert {name: data for name, (data, _) in snapshot(run.docs).items()} == before


def dated(files: list[MirrorFile]) -> dict[str, tuple[datetime, datetime]]:
    """Give each file's created and updated dates, by its document's id."""
    return {each.matter.id: (each.matter.created, each.matter.updated) for each in files}


def test_a_mirror_of_the_base_keeps_every_date_through_a_fetch_and_a_prepare(run: Run) -> None:
    """Plan 060, criterion 3: a data folder that the base prepared, with no copy store.

    The org files' times have moved on, so that a date taken afresh would differ, those of
    the undated entries and transcript among them: each document keeps both dates of its
    file, as the base kept them while its text held, and every file is written again, in
    today's front matter. So again after the copy store is deleted, the org files later.
    """
    base = base_mirror(run.docs)
    dates = dated([MirrorFile(path, *load(text, path)) for path, text in base.items()])
    settle(run.root, LATER)
    assert run().problems == ()
    assert dated(run.files()) == dates
    shutil.rmtree(run.store.folder)
    settle(run.root, LATER + timedelta(hours=1))
    assert run().problems == ()
    assert dated(run.files()) == dates


def test_a_first_fetch_that_meets_a_problem_leaves_the_base_s_as_of_time(run: Run) -> None:
    """Plans 057 and 060: the source's file of the base says the time of its last clean read.

    The store's first fetch carries it over, so that a fetch with a problem leaves the
    time that the prepare serves as the base left it; a fetch without one moves it.
    """
    base_mirror(run.docs)
    scope, read_at = "folder:worklog", datetime(2026, 10, 22, 6, 30, tzinfo=UTC)
    (run.docs / "worklog" / SOURCE_FILE).write_bytes(
        dumped(SourceFile(roles=TYPE_ROLES, as_of={scope: read_at}))
    )
    text = (run.root / "transcripts/misc/a.org").read_bytes()
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    settle(run.root, LATER)
    assert [each.where for each in run().problems] == ["transcripts/misc/a.org"]
    assert source_files(run.docs)["worklog"].as_of == {scope: read_at}
    (run.root / "transcripts/misc/a.org").write_bytes(text)
    assert run().problems == ()
    assert source_files(run.docs)["worklog"].as_of[scope] > read_at


def test_a_file_not_read_at_the_first_fetch_keeps_its_documents_files_and_dates(
    run: Run,
) -> None:
    """Plan 060: the dates carried before the read; the file's document has no copy yet.

    So its file of the mirror stays as the base wrote it, nothing being removed meanwhile,
    and once the file reads, its created date is the mirror's.
    """
    base = base_mirror(run.docs)
    waiting = next(path for path in base if "-waiting-notes" in path)
    created = load(base[waiting], waiting)[0].created
    text = (run.root / "transcripts/misc/a.org").read_bytes()
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    settle(run.root, LATER)
    outcome = run()
    assert [each.where for each in outcome.problems] == ["transcripts/misc/a.org"]
    assert (run.docs / waiting).read_text("utf-8") == base[waiting]
    assert outcome.counts.changes.removed == 0
    (run.root / "transcripts/misc/a.org").write_bytes(text)
    settle(run.root / "transcripts/misc/a.org", LATER)
    assert run().problems == ()
    assert (run.by_title("WAITING Notes").path, run.by_title("WAITING Notes").matter.created) == (
        waiting,
        created,
    )


def test_a_file_of_the_mirror_that_does_not_read_is_written_again_from_the_store(
    run: Run,
) -> None:
    """Plan 060: the mirror is the prepare's own, and holds no memory to keep.

    Its created date is the store's, so the file comes back whole, and the rest goes on.
    """
    run()
    damaged = run.by_title("Tidy the runbooks folder").path
    gone = run.by_title("WAITING Notes").path
    (run.docs / damaged).write_text("not a file of the mirror\n", "utf-8")
    (run.root / "transcripts/misc/a.org").unlink()
    planned = run.plan()
    assert (planned.problems, planned.planned.to_remove) == ((), 1)
    assert run().problems == ()
    assert run.by_title("Tidy the runbooks folder").matter.created == MODIFIED
    assert not (run.docs / gone).exists()


def test_the_source_s_file_says_the_moment_of_the_last_read_without_a_problem(run: Run) -> None:
    """Plans 057 and 060: a read in place is as of its moment, which the fetch keeps.

    A fetch that met a problem leaves the time as it was, none before any; the prepare
    writes the store's, whatever it meets itself, so that the file changes only when a
    read met no problem.
    """
    text = (run.root / "transcripts/misc/a.org").read_bytes()
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    assert run().problems
    assert source_files(run.docs)["worklog"].as_of == {}
    (run.root / "transcripts/misc/a.org").write_bytes(text)
    before = datetime.now(UTC)
    assert run().problems == ()
    after = datetime.now(UTC)
    written = (run.docs / "worklog" / SOURCE_FILE).read_bytes()
    ((scope, moment),) = source_files(run.docs)["worklog"].as_of.items()
    assert scope == "folder:worklog"
    assert before <= moment <= after
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    run.edit("todo.org", "Drafted on", "Drafted, failing, on")
    ran = run(failing="failing")
    assert ([each.reason for each in ran.problems]) == ["not UTF-8", "pandoc: exit status 9"]
    assert (run.docs / "worklog" / SOURCE_FILE).read_bytes() == written


def test_a_work_log_left_without_documents_keeps_its_source_s_file(run: Run) -> None:
    """No prepare removes the source's file: it stays as the last run that wrote it left it.

    The documents go with the work log's files, which a read without problem finds gone.
    """
    run()
    written = (run.docs / "worklog" / SOURCE_FILE).read_bytes()
    for each in sorted(run.root.rglob("*.org*")):
        each.unlink()
    outcome = run()
    assert (outcome.problems, run.files()) == ((), [])
    assert (run.docs / "worklog" / SOURCE_FILE).read_bytes() == written


def test_a_dry_run_counts_what_a_run_would_write_and_remove_and_writes_nothing(
    run: Run,
) -> None:
    """Every document, and none to remove; after a fetch that found one deletion, one file.

    Neither converts, nor writes into the mirror.
    """
    first = run.plan()
    assert (first.planned.documents, first.planned.to_remove, first.prepared.ending) == (
        DOCUMENTS,
        0,
        "not run",
    )
    assert (run.runs, run.docs.exists()) == ([], False)
    run()
    before = snapshot(run.docs)
    assert run.plan().planned.to_remove == 0
    run.edit("todo.org", "Drafted on", "First drafted on")
    (run.root / "transcripts/misc/a.org").unlink()
    planned = run.plan()
    assert (planned.planned.documents, planned.planned.to_remove) == (DOCUMENTS - 1, 1)
    assert (len(run.runs), snapshot(run.docs)) == (1, before)


def test_a_dry_run_that_meets_a_problem_would_remove_nothing(run: Run) -> None:
    """As a run would keep every file when a problem is reported."""
    run()
    (run.root / "transcripts/misc/a.org").unlink()
    (run.root / "transcripts/current/2026-10-21 Wed/notes on x.org").write_bytes(b"\xff\n")
    planned = run.plan()
    assert (planned.planned.to_remove, [problem.reason for problem in planned.problems]) == (
        0,
        ["not UTF-8"],
    )


@pytest.mark.parametrize("name", ["todo.org", "todo.org_archive"])
def test_a_journal_file_not_read_holds_every_file_back(run: Run, name: str) -> None:
    """Days and meetings draw on both files, entries' numbers too: nothing is written.

    Not even a transcript edited meanwhile, whose links name meetings of both files.
    """
    run()
    before = snapshot(run.docs)
    (run.root / name).write_bytes(NOT_UTF8)
    run.edit("transcripts/misc/a.org", "one word only", "one edited word only")
    outcome = run()
    assert [(each.where, each.reason) for each in outcome.problems] == [(name, "not UTF-8")]
    assert snapshot(run.docs) == before


STANDUP = "m-20261027-payments-stand-up"


def one_way(files: list[MirrorFile]) -> list[tuple[str, str, str]]:
    """Return each link, by its document, relation and ref, that the other does not return.

    A meeting's transcript names it by summary, and a transcript's summary by transcript;
    a ref that names no file is one way too.
    """
    back = {"transcript": "summary", "summary": "transcript"}
    links = {
        each.matter.id: {
            (link.relation, link.document.removeprefix("worklog:")) for link in each.matter.links
        }
        for each in files
    }
    return sorted(
        (identifier, relation, ref)
        for identifier, pairs in links.items()
        for relation, ref in pairs
        if (back[relation], identifier) not in links.get(ref, set())
    )


def test_a_link_removed_while_a_file_is_not_read_goes_from_both_files(run: Run) -> None:
    """The stand-up's link removed while another transcript is not read: both lose it.

    The file not read holds back itself alone, so the stand-up and its transcript are
    written, neither naming the other: "I do not see why one faulty could hold back other
    meetings" (the user, 2026-10-29, plan 044).
    """
    run()
    run.edit("todo.org", ":MEETING: [[./transcripts/current/2026-10-27 Tue/1.org]]\n", "")
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    outcome = run()
    assert [each.where for each in outcome.problems] == ["transcripts/misc/a.org"]
    assert (run.by_id(STANDUP).matter.links, run.by_id("t-20261027-1").matter.links) == ((), ())
    assert one_way(run.files()) == []


@pytest.mark.parametrize(
    ("failing", "file", "failed", "written"),
    [
        ("My own note before the meeting", "todo.org", STANDUP, "t-20261027-1"),
        (
            "XQ: asked twice about the retry budget",
            "transcripts/current/2026-10-27 Tue/1.org",
            "t-20261027-1",
            STANDUP,
        ),
    ],
)
def test_a_document_that_fails_with_no_file_is_no_link_s_other_end(
    run: Run, failing: str, file: str, failed: str, written: str
) -> None:
    """A meeting, or its transcript, that pandoc fails on at the first run: a problem.

    The other is written without the link, so that no file names a document without one;
    the next clean run writes both, each naming the other.
    """
    outcome = run(failing=failing)
    assert [each.where for each in outcome.problems] == [f"{file}, {failed}"]
    assert (run.by_id(written).matter.links, one_way(run.files())) == ((), [])
    assert failed not in {each.matter.id for each in run.files()}
    assert run().problems == ()
    assert [
        (each.relation, each.document.removeprefix("worklog:"))
        for each in run.by_id(written).matter.links
    ] == [("transcript" if written == STANDUP else "summary", failed)]
    assert one_way(run.files()) == []


def links_of(file: MirrorFile) -> list[tuple[str, str]]:
    """Give a file's links, each its relation and the id of its other end."""
    return [(each.relation, each.document.removeprefix("worklog:")) for each in file.matter.links]


def test_a_document_whose_conversion_fails_keeps_its_file_and_its_links(run: Run) -> None:
    """Its last file stays, so it is a link's other end still: the stand-up names it.

    As before the copy store; neither file is written again for the link.
    """
    run()
    kept = run.docs / run.by_id("t-20261027-1").path
    before = kept.read_bytes()
    run.edit("transcripts/current/2026-10-27 Tue/1.org", "XQ: asked", "XQ: failing, asked")
    outcome = run(failing="failing")
    assert [each.where for each in outcome.problems] == [
        "transcripts/current/2026-10-27 Tue/1.org, t-20261027-1"
    ]
    assert kept.read_bytes() == before
    assert links_of(run.by_id(STANDUP)) == [("transcript", "t-20261027-1")]
    assert one_way(run.files()) == []


def test_the_mirror_deleted_while_a_carried_date_waits_loses_that_file_and_its_links(
    run: Run,
) -> None:
    """A carried document that no read has taken has a file of the mirror alone.

    While it is there, the stand-up links it; once the mirror is deleted, the prepare
    cannot give it back, and no link names it.
    """
    base_mirror(run.docs)
    (run.root / "transcripts/current/2026-10-27 Tue/1.org").write_bytes(NOT_UTF8)
    settle(run.root, LATER)
    assert run().problems
    assert links_of(run.by_id(STANDUP)) == [("transcript", "t-20261027-1")]
    shutil.rmtree(run.docs / "worklog")
    assert run.prepare().problems == ()
    assert "t-20261027-1" not in {each.matter.id for each in run.files()}
    assert (links_of(run.by_id(STANDUP)), one_way(run.files())) == ([], [])


def test_a_transcript_not_read_holds_back_itself_alone(run: Run) -> None:
    """Its file stays as it was; every other document is written, the stand-up linking it.

    "It should be flagged and reported loudly in logs, but I do not understand why we
    should stop everything" (the user, 2026-10-29, plan 044). The stand-up names the
    transcript, whose last copy names it back, and its participants as its drawer gives
    them; the warning on links counts the missing file alone, as on a clean run.
    """
    run()
    record = "transcripts/current/2026-10-27 Tue/1.org"
    kept = run.docs / run.by_id("t-20261027-1").path
    before = kept.read_bytes()
    run.edit("todo.org", "A note of the Tuesday", "An edited note of the Tuesday")
    run.edit("todo.org", "My own note before", "My own edited note before")
    run.edit("transcripts/misc/a.org", "one word only", "one edited word only")
    (run.root / record).write_bytes(NOT_UTF8)
    with capture_logs() as logged:
        outcome = run()
    assert [
        (each.where, each.reason, outcome.held_back[each.where]) for each in outcome.problems
    ] == [(record, "not UTF-8", "t-20261027-1")]
    assert kept.read_bytes() == before
    assert "An edited note of the Tuesday" in run.by_id("d-20261027").body
    assert "one edited word only" in run.by_title("WAITING Notes").body
    standup = run.by_id(STANDUP)
    assert "My own edited note before" in standup.body
    assert [
        (each.relation, each.document.removeprefix("worklog:")) for each in standup.matter.links
    ] == [("transcript", "t-20261027-1")]
    assert [each.name for each in standup.matter.people] == ["Alex Example", "Sam Sample"]
    assert one_way(run.files()) == []
    warned = [each for each in logged if each["event"] == "worklog.unlinked"]
    assert [(each["meetings"], each["first"]) for each in warned] == [
        (1, "meetings/2026-10-27 Tue/2.org")
    ]


def test_a_transcript_retitled_while_a_file_is_not_read_keeps_one_file(run: Run) -> None:
    """Its old file, of its old title, is retired; a deleted one stays, as nothing else goes.

    The dry run counts that one file. One faulty file leaves no stale copy of another
    document beside its new one: "I do not see why one faulty could hold back other
    meetings" (the user, 2026-10-29, plan 044).
    """
    run()
    old = run.docs / run.by_id("t-20261027-1").path
    gone = run.docs / run.by_title("Notes on the ledger").path
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    (run.root / "transcripts/current/2026-10-21 Wed/notes on x.org").unlink()
    run.edit(
        "transcripts/current/2026-10-27 Tue/1.org",
        "#+TITLE: Payments stand-up, 27 October",
        "#+TITLE: Stand-up, Tuesday",
    )
    assert run.plan().planned.to_remove == 1
    outcome = run()
    assert [each.where for each in outcome.problems] == ["transcripts/misc/a.org"]
    assert [each.path for each in run.files() if each.matter.id == "t-20261027-1"] == [
        "worklog/transcripts/t-20261027-1-stand-up-tuesday.md"
    ]
    assert (old.exists(), gone.exists(), outcome.counts.changes.removed) == (False, True, 1)


# An entry with an :ID:, which keeps its id when retitled, and the words of its body.
RUNBOOK, ROLLED_BACK = "Payout gateway rollback runbook", "rolling back the payout gateway"


@pytest.mark.parametrize("title", [RUNBOOK, RUNBOOK.replace(" ", "\u200b", 1)])
def test_an_entry_retitled_while_a_file_is_not_read_keeps_one_file(run: Run, title: str) -> None:
    """Its old file is retired where it lies, though its old title held an invisible blank.

    The front matter's title drops a zero-width space that the file's name turned into a
    dash. The dry run counts that one file; nothing else goes.
    """
    run.edit("todo.org", f"* {RUNBOOK}", f"* {title}")
    run()
    (entry,) = [each for each in run.files() if ROLLED_BACK in each.body]
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    run.edit("todo.org", f"* {title}", f"* {title} v2")
    assert run.plan().planned.to_remove == 1
    outcome = run()
    (now,) = [each for each in run.files() if each.matter.id == entry.matter.id]
    assert (now.path != entry.path, ROLLED_BACK in now.body) == (True, True)
    assert (outcome.counts.changes.removed, [each.where for each in outcome.problems]) == (
        1,
        ["transcripts/misc/a.org"],
    )


def test_two_files_of_one_id_from_an_earlier_run_leave_one_while_a_file_is_not_read(
    run: Run,
) -> None:
    """As an earlier rule could leave, a copy under an older title's name: retired.

    Every file of a written document's id is known, the last one read too.
    """
    run()
    (entry,) = [each for each in run.files() if ROLLED_BACK in each.body]
    older = run.docs / "worklog/entries" / f"{entry.matter.id}-an-older-title.md"
    older.write_bytes((run.docs / entry.path).read_bytes())
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    assert run.plan().planned.to_remove == 1
    outcome = run()
    assert [each.path for each in run.files() if each.matter.id == entry.matter.id] == [entry.path]
    assert (older.exists(), outcome.counts.changes.removed) == (False, 1)


def test_an_entry_retitled_whose_conversion_fails_keeps_its_old_file(run: Run) -> None:
    """Not written, it keeps its last copy: no file of its id is retired."""
    run()
    (entry,) = [each for each in run.files() if ROLLED_BACK in each.body]
    run.edit("todo.org", f"* {RUNBOOK}", f"* {RUNBOOK} v2")
    outcome = run(failing=f"{RUNBOOK} v2")
    assert [each.where for each in outcome.problems] == [f"todo.org, {entry.matter.id}"]
    assert [each.path for each in run.files() if each.matter.id == entry.matter.id] == [entry.path]
    assert outcome.counts.changes.removed == 0


def held_back_by_a_carried_date(run: Run) -> None:
    """Give the data folder the base's mirror and no copy store, a transcript not read.

    So that the store's first fetch meets a problem, and a carried date waits.
    """
    base_mirror(run.docs)
    (run.root / "transcripts/misc/a.org").write_bytes(NOT_UTF8)
    settle(run.root, LATER)


def held_back_by_a_conversion(run: Run) -> None:
    """Prepare once, then edit another entry so that its conversion fails."""
    run()
    run.edit("todo.org", "Drafted on", "Drafted, failing, on")


@pytest.mark.parametrize(
    "hold_back",
    [held_back_by_a_carried_date, held_back_by_a_conversion],
    ids=["a carried date", "a conversion"],
)
def test_an_entry_retitled_while_removals_are_held_back_keeps_one_file(
    run: Run, hold_back: Callable[[Run], None]
) -> None:
    """Its old file is retired by the id that its name carries; nothing else is removed.

    While a carried date waits, as after a first fetch that met a problem, or while a
    conversion fails, two files of one id would leave index to skip one of them.
    """
    hold_back(run)
    run.edit("todo.org", f"* {RUNBOOK}", f"* {RUNBOOK} v2")
    entry = "e-bcedf74d5410c1d2"
    assert run.plan().planned.to_remove == 1
    outcome = run(failing="failing")
    assert outcome.problems
    assert [each.path for each in run.files() if each.matter.id == entry] == [
        f"worklog/entries/{entry}-payout-gateway-rollback-runbook-v2.md"
    ]
    assert outcome.counts.changes.removed == 1
    assert build_index(run.docs, run.data / "index.sqlite", datetime.now(UTC)).problems == ()


def test_an_entry_that_fails_keeps_its_file_though_another_s_id_begins_its_name(
    run: Run,
) -> None:
    """Its file is at its place: the second entry of its digest, written, takes nothing.

    Both retrospectives retitled ``2 retro notes``, the first's file name begins with the
    second's id and a dash, as the second's own does; the dry run agrees with the run.
    """
    run.edit("todo.org", "* Retrospective notes\n  First", "* 2 retro notes\n  First")
    run.edit("todo.org", "* Retrospective notes\n  Second", "* 2 retro notes\n  Second")
    assert run().problems == ()
    (first,) = [each for each in run.files() if "First retrospective" in each.body]
    second = f"{first.matter.id}-2"
    assert (first.path, run.by_id(second).path) == (
        f"worklog/entries/{second}-retro-notes.md",
        f"worklog/entries/{second}-2-retro-notes.md",
    )
    before = (run.docs / first.path).read_bytes()
    run.edit("todo.org", "First retrospective", "First failing retrospective")
    assert run.plan().planned.to_remove == 0
    outcome = run(failing="failing")
    assert [each.where for each in outcome.problems] == [f"todo.org, {first.matter.id}"]
    assert ((run.docs / first.path).read_bytes(), outcome.counts.changes.removed) == (before, 0)


def test_a_carried_transcript_keeps_its_file_though_another_s_id_begins_its_name(
    run: Run,
) -> None:
    """Its file is where the migration found it: ``notes on x.org``, read, takes nothing.

    ``notes.org`` titled ``On x, the ledger``: its file name begins with the id of
    ``notes on x.org`` and a dash. The copy store deleted, as before an upgrade, and
    ``notes.org`` not read, its date waits and its file stays; the dry run agrees.
    """
    notes = run.root / "transcripts/current/2026-10-21 Wed/notes.org"
    notes.write_text("* On x, the ledger\nKim: the schema owner answered.\n", "utf-8")
    settle(notes)
    assert run().problems == ()
    kept = run.docs / run.by_id("t-20261021-notes").path
    assert kept.name == "t-20261021-notes-on-x-the-ledger.md"
    before = kept.read_bytes()
    shutil.rmtree(run.store.folder)
    notes.write_bytes(NOT_UTF8)
    assert run.plan().planned.to_remove == 0
    outcome = run()
    assert [each.where for each in outcome.problems] == [
        "transcripts/current/2026-10-21 Wed/notes.org"
    ]
    assert (kept.read_bytes(), outcome.counts.changes.removed) == (before, 0)


def test_a_renamed_transcript_that_fails_is_no_link_s_other_end(run: Run) -> None:
    """Its place holds no file, though the file of the one that it was begins with its id.

    ``notes on x.org``, which the ledger review names as ``notes.org``, renamed so, its
    text failing: the old file, of a document gone, stays as removals are held back, and
    the meeting links no document without a file.
    """
    day = "transcripts/current/2026-10-21 Wed"
    run.edit(
        "todo.org",
        ":PARTICIPANTS: Robin Example, Kim",
        f":MEETING: [[./{day}/notes.org]]\n:PARTICIPANTS: Robin Example, Kim",
    )
    assert run().problems == ()
    gone = run.docs / run.by_id("t-20261021-notes-on-x").path
    (run.root / day / "notes on x.org").rename(run.root / day / "notes.org")
    run.edit(f"{day}/notes.org", "Kim: the ledger", "Kim: failing, the ledger")
    outcome = run(failing="failing")
    assert [each.where for each in outcome.problems] == [f"{day}/notes.org, t-20261021-notes"]
    assert gone.exists()
    assert (links_of(run.by_id("m-20261027-ledger-review")), one_way(run.files())) == ([], [])


def test_a_transcript_linking_out_holds_back_itself_by_its_id(run: Run, tmp_path: Path) -> None:
    """Named by its path alone, as listed reports it, it keeps its id and its last copy.

    The stand-up still links it, so the warning on links counts the missing file alone:
    "It should be flagged and reported loudly in logs" (the user, 2026-10-29, plan 044).
    """
    run()
    record = run.root / "transcripts/current/2026-10-27 Tue/1.org"
    kept = run.docs / run.by_id("t-20261027-1").path
    before = kept.read_bytes()
    outside = tmp_path / "elsewhere.org"
    outside.write_bytes(record.read_bytes())
    record.unlink()
    record.symlink_to(outside)
    with capture_logs() as logged:
        outcome = run()
    assert [
        (each.where, each.reason, outcome.held_back[each.where]) for each in outcome.problems
    ] == [
        ("transcripts/current/2026-10-27 Tue/1.org", "links outside the work log", "t-20261027-1")
    ]
    assert kept.read_bytes() == before
    assert [
        (each.relation, each.document.removeprefix("worklog:"))
        for each in run.by_id(STANDUP).matter.links
    ] == [("transcript", "t-20261027-1")]
    warned = [each for each in logged if each["event"] == "worklog.unlinked"]
    assert [(each["meetings"], each["first"]) for each in warned] == [
        (1, "meetings/2026-10-27 Tue/2.org")
    ]


def test_a_meeting_linking_a_new_file_not_read_links_it_once_it_is_read(run: Run) -> None:
    """Written without the link while the file has no copy, so that no link is one way.

    The next clean run links both. "I do not see why one faulty could hold back other
    meetings" (the user, 2026-10-29, plan 044).
    """
    run()
    new = "transcripts/current/2026-10-27 Tue/3.org"
    meeting = f"*** Retro\n:PROPERTIES:\n:MEETING: [[./{new}]]\n:END:\n"
    run.edit("todo.org", "** From <2026-10-05 Mon>", f"{meeting}** From <2026-10-05 Mon>")
    (run.root / new).write_bytes(NOT_UTF8)
    settle(run.root / new)
    outcome = run()
    assert [(each.where, outcome.held_back[each.where]) for each in outcome.problems] == [
        (new, "t-20261027-3")
    ]
    assert run.by_id("m-20261027-retro").matter.links == ()
    assert one_way(run.files()) == []
    (run.root / new).write_text("#+TITLE: Retro\nSam Sample: Done.\n", "utf-8")
    settle(run.root / new)
    assert run().problems == ()
    pairs = {
        identifier: [
            (each.relation, each.document.removeprefix("worklog:"))
            for each in run.by_id(identifier).matter.links
        ]
        for identifier in ("m-20261027-retro", "t-20261027-3")
    }
    assert pairs == {
        "m-20261027-retro": [("transcript", "t-20261027-3")],
        "t-20261027-3": [("summary", "m-20261027-retro")],
    }
    assert one_way(run.files()) == []


def test_past_the_bound_a_meeting_s_link_waits_and_the_rest_is_written(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At 3 by a patch, the stand-up's transcript is past it: its last copy stays.

    The stand-up is written without the link, which the warning counts; the day too.
    "No need to change anything" (the user, 2026-10-29, plan 044) on the bound: what its
    problem holds back changes, no other document.
    """
    run()
    kept = run.docs / run.by_id("t-20261027-1").path
    before = kept.read_bytes()
    run.edit("todo.org", "A note of the Tuesday", "An edited note of the Tuesday")
    monkeypatch.setattr(files, "TRANSCRIPT_COUNT", 3)
    with capture_logs() as logged:
        outcome = run()
    assert [
        (each.where, each.reason, outcome.held_back[each.where]) for each in outcome.problems
    ] == [("transcripts, meetings", "over 3 transcripts", "the transcripts not read under it")]
    assert kept.read_bytes() == before
    assert run.by_id(STANDUP).matter.links == ()
    assert "An edited note of the Tuesday" in run.by_id("d-20261027").body
    warned = [each for each in logged if each["event"] == "worklog.unlinked"]
    assert [(each["meetings"], each["first"]) for each in warned] == [
        (2, "transcripts/current/2026-10-27 Tue/1.org")
    ]


@pytest.mark.skipif(os.geteuid() == 0, reason="root lists every folder")
def test_a_folder_or_an_html_file_not_read_holds_back_what_is_under_it(
    run: Run, tmp_path: Path
) -> None:
    """A folder not listed, a folder and an HTML file linking out: no id, each said.

    A path and a reason do not tell the last two from a file, so each holds back the
    transcripts not read under it, as does the first, though its name ends in .org; and
    every document read is written.
    """
    run()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "call.html").write_text("<p>Words.</p>\n", "utf-8")
    (run.root / "transcripts/misc/out").symlink_to(outside)
    (run.root / "transcripts/misc/out.html").symlink_to(outside / "call.html")
    locked = run.root / "meetings/locked.org"
    locked.mkdir()
    locked.chmod(0)
    try:
        outcome = run()
    finally:
        locked.chmod(0o700)
    under = "the transcripts not read under it"
    assert sorted((each.where, outcome.held_back[each.where]) for each in outcome.problems) == [
        ("meetings/locked.org", under),
        ("transcripts/misc/out", under),
        ("transcripts/misc/out.html", under),
    ]
    assert outcome.counts.documents == DOCUMENTS


def test_a_meeting_s_file_keeps_its_sections_as_headings_from_level_one(run: Run) -> None:
    """<id>.md: its title, note, Summary, Details, Actions and their task, all from level 1.

    The task archived from its Actions follows, a level below its title, and only there.
    """
    run()
    meeting = run.by_id(STANDUP)
    assert meeting.path == f"worklog/meetings/{STANDUP}.md"
    headings = [line for line in meeting.body.splitlines() if line.startswith("#")]
    assert headings == [
        "# Payments stand-up",
        "## Summary",
        "## Details",
        "## Actions",
        "### TODO Send the rollback figures",
        "## DONE Close the rollback ticket",
    ]
    assert "My own note before the meeting" in meeting.body
    assert "the ticket is closed" in meeting.body
    assert [each.matter.id for each in run.files() if "the ticket is closed" in each.body] == [
        STANDUP
    ]


def test_a_day_lists_its_meetings_and_none_of_their_text(run: Run) -> None:
    """Its note and task whole; then each meeting, the one archived alone too, by its title."""
    run()
    day = run.by_id("d-20261027")
    assert day.path == "worklog/days/d-20261027.md"
    headings = [line for line in day.body.splitlines() if line.startswith("#")]
    titles = [MEETINGS[each] for each in MEETINGS if each.startswith("m-20261027")]
    assert headings == [
        "# \\<2026-10-27 Tue\\>",
        "## TODO Book a room for the retrospective",
        "## Meetings",
    ]
    assert [line for line in day.body.splitlines() if line.startswith("- ")] == [
        f"- {title}" for title in titles
    ]
    assert "A note of the Tuesday" in day.body
    for text in ("My own note", "rollback is done", "schema owner", "two more nodes", "closed"):
        assert text not in day.body


def test_one_date_s_parts_make_one_day_todo_org_first(run: Run) -> None:
    """The Monday of todo.org and the archive's: one file, each note, todo.org's first."""
    run()
    (monday,) = [each for each in run.files() if each.matter.title == "<2026-10-26 Mon>"]
    assert monday.matter.id == "d-20261026"
    body = monday.body
    assert body.index("A note of the Monday") < body.index("Archived text of the Monday")
    assert "## Meetings" in body
    assert "- Incident review" in body
    assert "the alert fired twice" in run.by_id("m-20261026-incident-review").body


def test_the_journal_s_title_and_range_are_no_day(run: Run) -> None:
    """No document of the journal's empty own lines; the range an entry of its own."""
    run()
    assert [each.path for each in run.files() if each.matter.title == "Entries"] == []
    summary = run.by_title("From <2026-10-05 Mon> to <2026-10-09 Fri> (summary)")
    assert summary.matter.type == "entry"
    assert "rehearsed" in summary.body
    assert all("rehearsed" not in each.body for each in run.files() if each != summary)


def test_a_meeting_names_its_participants_as_written_in_order(run: Run) -> None:
    """:PARTICIPANTS: split at commas, the annotation kept; a day names nobody."""
    run()
    people = run.by_id("m-20261027-ledger-review").matter.people
    assert [(each.role, each.name, each.identity, each.at) for each in people] == [
        ("participant", "Robin Example", None, ()),
        ("participant", "Kim (not in the header)", None, ()),
        ("participant", "Sam Sample", None, ()),
    ]
    assert run.by_id("d-20261027").matter.people == ()


def test_a_meeting_links_to_the_transcript_that_its_property_names(run: Run) -> None:
    """To the quoted transcript, or to the file under meetings/; a missing file, to none."""
    run()
    links = run.by_id(STANDUP).matter.links
    assert links == (Link(relation="transcript", document="worklog:t-20261027-1"),)
    links = run.by_id("m-20261027-vendor-call").matter.links
    assert [(each.relation, each.document.removeprefix("worklog:")) for each in links] == [
        ("transcript", "t-20261027-meeting-1")
    ]
    assert run.by_id("m-20261027-rollout-planning").matter.links == ()
    assert run.by_id("m-20261027-ledger-review").matter.links == ()


def test_a_linked_meeting_and_its_transcript_name_each_other(run: Run) -> None:
    """Under transcripts/ or meetings/: the meeting by transcript, the transcript by summary.

    No other document of the work log links to anything.
    """
    run()
    pairs = {STANDUP: "t-20261027-1", "m-20261027-vendor-call": "t-20261027-meeting-1"}
    found = {
        each.matter.id: [
            (link.relation, link.document.removeprefix("worklog:")) for link in each.matter.links
        ]
        for each in run.files()
        if each.matter.links
    }
    assert found == {
        **{meeting: [("transcript", record)] for meeting, record in pairs.items()},
        **{record: [("summary", meeting)] for meeting, record in pairs.items()},
    }


def test_linked_transcripts_archived_keep_their_links_and_dates(
    run: Run,
) -> None:
    """Both day folders moved under archive/, as the user archives them; todo.org unchanged.

    Org rewrites no link, but each moved file keeps its id, which the link's path gives:
    every link and date stays, and the one warning is the missing file's, as before.
    """
    run()
    before = {
        each.matter.id: (each.matter.links, each.matter.created, each.matter.updated)
        for each in run.files()
    }
    for folder in ("transcripts/current", "meetings"):
        archived = run.root / folder.split("/")[0] / "archive/2026/2026-10"
        archived.mkdir(parents=True, exist_ok=True)
        (run.root / folder / "2026-10-27 Tue").rename(archived / "2026-10-27 Tue")
    with capture_logs() as logged:
        outcome = run()
    after = {
        each.matter.id: (each.matter.links, each.matter.created, each.matter.updated)
        for each in run.files()
    }
    warned = [each for each in logged if each["event"] == "worklog.unlinked"]
    assert (after, outcome.problems) == (before, ())
    assert [(each["meetings"], each["first"]) for each in warned] == [
        (1, "meetings/2026-10-27 Tue/2.org")
    ]


def test_a_transcript_added_links_its_meeting_without_converting_it(run: Run) -> None:
    """todo.org unchanged: the stand-up is kept, its link its transcript's, its dates its day.

    Without the transcript, it links nothing; once the transcript is back, pandoc
    converts that alone, and the meeting's body is as it was. Gone again, the meeting is
    kept. Its dates never move: "it's usually enough to have the day" (the user,
    2026-10-29, plan 044).
    """
    record = run.root / "transcripts/current/2026-10-27 Tue/1.org"
    text = record.read_bytes()
    record.unlink()
    run()
    alone = run.by_id(STANDUP)
    day = datetime(2026, 10, 27, tzinfo=UTC)
    assert (alone.matter.created, alone.matter.updated, alone.matter.links) == (day, day, ())
    record.write_bytes(text)
    settle(record)
    run()
    linked = run.by_id(STANDUP)
    assert (linked.matter.created, linked.matter.updated) == (day, day)
    assert [
        (each.relation, each.document.removeprefix("worklog:")) for each in linked.matter.links
    ] == [("transcript", "t-20261027-1")]
    assert (run.runs[-1], linked.body) == ([VERSION, ORG], alone.body)
    record.unlink()
    run()
    again = run.by_id(STANDUP).matter
    assert (again.created, again.updated, again.links, run.runs[-1]) == (day, day, (), [VERSION])


def test_a_file_dated_by_a_time_takes_its_day_without_a_conversion(run: Run) -> None:
    """The stand-up and its transcript, as plan 042 dated them, at their first turn's time.

    The prepare writes them again from the store, at their day, converting nothing: "I
    think it's usually enough to have the day" (the user, 2026-10-29, plan 044).
    """
    run()
    began, day = datetime(2026, 10, 27, 9, 31, tzinfo=UTC), datetime(2026, 10, 27, tzinfo=UTC)
    identifiers = (STANDUP, "t-20261027-1")
    for identifier in identifiers:
        old = run.by_id(identifier)
        dated = copy.replace(old.matter, created=began, updated=began)
        (run.docs / old.path).write_text(dump(dated, old.body), "utf-8")
    run()
    dates = {
        identifier: (run.by_id(identifier).matter.created, run.by_id(identifier).matter.updated)
        for identifier in identifiers
    }
    assert dates == dict.fromkeys(identifiers, (day, day))
    assert run.runs[-1] == [VERSION]


def test_a_link_to_a_missing_file_warns_once_and_holds_nothing_back(run: Run) -> None:
    """One worklog.unlinked: how many, the first one's file; the meeting written.

    A warning, not a problem: a transcript deleted meanwhile loses its file.
    """
    run()
    gone = run.docs / run.by_title("WAITING Notes").path
    (run.root / "transcripts/misc/a.org").unlink()
    with capture_logs() as logged:
        outcome = run()
    (warned,) = [each for each in logged if each["event"] == "worklog.unlinked"]
    assert (warned["log_level"], warned["meetings"], warned["first"]) == (
        "warning",
        1,
        "meetings/2026-10-27 Tue/2.org",
    )
    assert run.by_id("m-20261027-rollout-planning").matter.links == ()
    assert (outcome.problems, outcome.warnings, outcome.counts.changes.removed) == (
        (),
        (UNLINKED_MEETING,),
        1,
    )
    assert not gone.exists()


@pytest.mark.parametrize(
    "value",
    [
        "[[https://meet.example.invalid/j/123?pwd=s3cr3tPass][Join]]",
        "HTTPS://meet.example.invalid/j/123?pwd=s3cr3tPass",
        "meet.example.invalid/j/123?pwd=s3cr3tPass",
        "Zoom 123 456 7890, passcode s3cr3tPass",
        "Teams: https://teams.example.invalid/l/1?p=s3cr3tPass",
        "<https://meet.example.invalid/j/123?pwd=s3cr3tPass>",
    ],
)
def test_a_meeting_room_s_link_is_never_logged(run: Run, value: str) -> None:
    """A :MEETING: that is no file link, such as a URL with its passcode, warns by meeting id."""
    todo = run.root / "todo.org"
    text = todo.read_text(encoding="utf-8")
    old = "[[./meetings/2026-10-27 Tue/2.org]]"
    todo.write_text(text.replace(old, value), encoding="utf-8")
    with capture_logs() as logged:
        run()
    (warned,) = [each for each in logged if each["event"] == "worklog.unlinked"]
    assert (warned["meetings"], warned["first"]) == (1, "m-20261027-rollout-planning")
    assert [each for each in logged if "s3cr3tPass" in repr(each)] == []


def test_same_titled_meetings_of_one_day_are_numbered(run: Run) -> None:
    """Numbered in the journal's order: "you can not infer any order" (the user, plan 044)."""
    run()
    found = [each for each in run.files() if each.matter.title == "One-to-one"]
    names = {each.matter.id: each.matter.people[0].name for each in found}
    assert names == {
        "m-20261026-one-to-one": "Robin Example",
        "m-20261026-one-to-one--2": "Jo Placeholder",
    }


def test_a_piece_archived_from_one_of_two_same_titled_meetings_stays_in_the_day(
    run: Run,
) -> None:
    """Org's path names both One-to-ones alike, so neither takes it: their day holds it."""
    archive = run.root / "todo.org_archive"
    path = "Entries/<2026-10-26 Mon>/One-to-one/Summary"
    task = f"* DONE Send the vendor renewal draft\n:PROPERTIES:\n{ARCHIVING.format(path)}:END:\n"
    archive.write_text(f"{archive.read_text('utf-8')}\n{task}", "utf-8")
    run()
    held = [each.matter.id for each in run.files() if "vendor renewal draft" in each.body]
    assert held == ["d-20261026"]


@pytest.mark.parametrize(
    ("identifier", "names"),
    [
        ("t-20261027-1", ["Alex Example", "Sam Sample", "Kim"]),
        ("t-20261020-1", ["Alex", "Sam"]),
        ("t-20261027-meeting-1", ["Sam Sample", "Jo Placeholder"]),
    ],
)
def test_a_transcript_names_its_speakers_in_order_of_first_speech(
    run: Run, identifier: str, names: list[str]
) -> None:
    """Quoted: not the XQ: note outside, nor the continuity marker; bare: not #+TITLE."""
    run()
    people = run.by_id(identifier).matter.people
    assert [(each.role, each.name, each.identity, each.at) for each in people] == [
        ("participant", name, None, ()) for name in names
    ]
