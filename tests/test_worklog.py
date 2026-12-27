"""What a work log becomes in the copy: a folder of org files, read in place."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from tests.office import Office

FIXTURE = Path(__file__).parent / "fixtures" / "worklog"


@pytest.fixture
def log(office: Office) -> Path:
    """Give an invented work log, which the office follows and has read."""
    folder = office.home / "log"
    shutil.copytree(FIXTURE, folder)
    assert office.run("follow", "worklog", str(folder), "--name", "log", "--yes").status == 0
    assert office.run("refresh", "--yes").status == 0
    return folder


def read(office: Office, ref: str) -> str:
    """Read a document of the log, or fail."""
    said = office.run("read", f"log:{ref}")
    assert said.status == 0, said.aside
    return said.out


def test_the_folder_is_never_written_to(office: Office, log: Path) -> None:
    """The program never writes to a source: not one byte nor time of the log changes."""
    before = {path: path.stat().st_mtime_ns for path in (log, *log.rglob("*"))}

    office.run("refresh", "--yes")
    read(office, "t-20261027-1")

    assert {path: path.stat().st_mtime_ns for path in (log, *log.rglob("*"))} == before


@pytest.mark.usefixtures("log")
def test_a_meeting_is_a_document_and_its_day_names_it(office: Office) -> None:
    """ReadAsItStood: nothing is served twice, and a meeting's title still finds its day."""
    day, meeting = read(office, "d-20261027"), read(office, "m-20261027-payments-stand-up")

    assert "## Payments stand-up" in day
    assert "the retry budget stays at three" not in day
    assert "The payout gateway rollback is done; the retry budget stays at three." in meeting
    assert "participant Alex Example, Sam Sample | dated 2026-10-27" in meeting


@pytest.mark.usefixtures("log")
def test_what_was_archived_joins_what_it_stood_under(office: Office) -> None:
    """ReadAsItStood: a task that org moved to the archive is again its meeting's."""
    assert "a task of the stand-up: the ticket is closed." in read(
        office, "m-20261027-payments-stand-up"
    )
    assert "two more nodes in November" in read(office, "m-20261027-capacity-planning")
    assert "Archived text of the Monday" in read(office, "d-20261026")


def test_a_task_of_two_meetings_of_one_title_is_given_to_neither(office: Office, log: Path) -> None:
    """Nobody's words are given to somebody else: the path names both alike."""
    with (log / "todo.org_archive").open("a") as archive:
        archive.write(
            "* Send the rota\n:PROPERTIES:\n"
            ":ARCHIVE_OLPATH: Entries/<2026-10-26 Mon>/One-to-one/Actions\n:END:\nBy Friday.\n"
        )
    office.run("refresh", "--yes")

    assert "By Friday." in read(office, "d-20261026")
    listed = office.run("browse", "log:d-20261026").out
    twins = re.findall(r"\[log:(m-20261026-one-to-one--\w+)\]", listed)
    assert len(twins) == 2
    assert not any("By Friday." in read(office, twin) for twin in twins)


def test_closing_or_archiving_changes_no_ref(office: Office, log: Path) -> None:
    """A citation holds: neither a state, a tag, a tick nor a move to the archive changes a ref."""
    ref = "e-61fa797f97a7ef00"
    assert "WAITING Review the ledger migration" in read(office, ref)
    said = (log / "todo.org").read_text()
    entry = said[said.index("* WAITING [#A]") : said.index("* TODO Tidy")]
    (log / "todo.org").write_text(said.replace(entry, ""))
    closed = (
        entry.replace("WAITING [#A]", "DONE").replace("[1/3]", "[3/3]").replace(":ledger:", ":")
    )
    with (log / "todo.org_archive").open("a") as archive:
        archive.write(closed)
    folder = log / "transcripts" / "current" / "2026-10-20 Tue"
    folder.rename(log / "transcripts" / "archive" / "2026-10-20 Tue")

    office.run("refresh", "--yes")

    assert "DONE Review the ledger migration (as of" in read(office, ref)
    assert "gone" not in read(office, "t-20261020-1")


@pytest.mark.parametrize("above", ["", "** Notes\n"])
def test_archiving_one_of_two_alike_keeps_both_refs(office: Office, log: Path, above: str) -> None:
    """A citation never opens other words: the order of two entries of one title says nothing."""
    journal, archive = log / "todo.org", log / "todo.org_archive"
    first, second = (f"* TODO Water it\n{above}The {one}.\n" for one in ("fern", "cactus"))
    before = journal.read_text()
    journal.write_text(before + first + second)
    office.run("refresh", "--yes")
    fern = re.search(r"\[(log:e-\w+--\w+)\](?:(?!\[log:).)*The fern\.", _asked(office), re.DOTALL)

    journal.write_text(before + second)
    archive.write_text(archive.read_text() + first.replace("TODO", "DONE"))
    office.run("refresh", "--yes")

    assert fern
    assert "The fern." in office.run("read", fern[1]).out


def _asked(office: Office) -> str:
    return office.run("ask", "fern").out


@pytest.mark.usefixtures("log")
def test_a_list_of_some_time_counts_what_has_no_date(office: Office) -> None:
    """The state of the copy: of an entry without a day, nothing says when it last changed."""
    everything = office.run("browse", "log", "--having", "kind=entry").out
    undated = len(re.findall(r"^entry(?!.*dated )", everything, re.MULTILINE))
    said = office.run("browse", "log", "--having", "kind=entry", "--since", "2020").out

    assert undated > 0
    assert f"{undated} left out: nothing says when they last changed." in said


def test_two_meetings_keep_their_refs_while_i_write_there(office: Office, log: Path) -> None:
    """A citation holds: what tells two meetings of one title apart is who was there."""
    journal = log / "todo.org"
    before = journal.read_text()
    office.run("refresh", "--yes")
    listed = office.run("browse", "log:d-20261026").out

    journal.write_text(before.replace("the on-call rota.", "the on-call rota, twice."))
    assert journal.read_text() != before
    office.run("refresh", "--yes")

    assert office.run("browse", "log:d-20261026").out == listed


def test_a_disk_that_is_not_there_empties_nothing(office: Office, log: Path) -> None:
    """GoneFromTheFirstReadingWithoutIt: where no disk is mounted, an empty folder says nothing."""
    office.run("refresh", "--yes")
    for one in log.iterdir():
        one.rename(log.parent / one.name)

    said = office.run("refresh", "--yes")

    assert "Why, for log/transcripts: todo.org cannot be read" in said.aside
    assert "gone from its source" not in read(office, "t-20261020-1")


def test_a_day_that_only_the_archive_names_is_a_day(office: Office, log: Path) -> None:
    """ReadAsItStood: org moved a meeting to the archive, and its day was deleted since."""
    with (log / "todo.org_archive").open("a") as archive:
        archive.write(
            "* Tea with Kim\n:PROPERTIES:\n:PARTICIPANTS: Kim Example\n"
            ":ARCHIVE_OLPATH: Entries/<2026-08-03 Mon>\n:END:\nEarl Grey.\n"
        )

    assert office.run("refresh", "--yes").status == 0

    assert "Earl Grey." in read(office, "m-20260803-tea-with-kim")
    assert "Tea with Kim" in read(office, "d-20260803")


def test_a_sentence_with_a_colon_is_no_speaker(office: Office, log: Path) -> None:
    """Words are never given to the wrong person, nor to a sentence."""
    path = log / "transcripts" / "current" / "2026-10-22 Thu" / "1.org"
    path.parent.mkdir()
    path.write_text(
        "Kim Example: We looked at it.\nAnd the reason is this: the queue was full.\n"
        "sam: So resize it.\nJan van der Berg: Agreed.\n"
        "Maria dos Santos: Not me.\nJean d'Ormesson: Nor me.\nAda of York: Why not?\n"
    )
    office.run("refresh", "--yes")

    said = read(office, "t-20261022-1")

    assert "[Kim Example]\nWe looked at it.\nAnd the reason is this: the queue was full." in said
    assert "[sam]\nSo resize it." in said
    assert "[Jan van der Berg]\nAgreed." in said
    assert "[Maria dos Santos]\nNot me." in said
    assert "[Jean d'Ormesson]\nNor me.\n\n[not said by whom]\nAda of York: Why not?" in said


def test_code_that_holds_a_fence_stays_in_its_own(office: Office, log: Path) -> None:
    """ReadAsItStood: nothing in a block of code can close it, and one without an end has all."""
    said = (
        "* Snippets\n#+begin_src md\n```sh\nls\n```\n#+end_src\nAfter.\n#+begin_example\n# last\n"
    )
    (log / "todo.org").write_text((log / "todo.org").read_text() + said)

    office.run("refresh", "--yes")
    shown = office.run("ask", "snippets").out

    assert "````md\n```sh\nls\n```\n````\nAfter.\n```\n# last\n```" in shown


def test_an_entry_without_a_date_has_none(office: Office, log: Path) -> None:
    """A date is what the source says: saving the file is no change of what stands in it."""
    with (log / "todo.org").open("a") as journal:
        journal.write("* TODO Buy a kettle\nA red one.\n")
    office.run("refresh", "--yes")
    with (log / "todo.org").open("a") as journal:
        journal.write("* TODO Buy a lamp\n")

    again = office.run("refresh", "--yes")

    assert "dated" not in office.run("ask", "red kettle").out.partition("kettle")[2][:80]
    assert ", 1 of them new or changed" in again.aside


@pytest.mark.usefixtures("log")
def test_speech_is_given_to_who_speaks(office: Office) -> None:
    """Words are never given to the wrong person: notes beside a quote are nobody's speech."""
    said = read(office, "t-20261027-meeting-1")

    assert "[Sam Sample]\nThe vendor's signed copy arrives next week." in said
    assert "[not said by whom]\nCalled on <2026-10-27 Tue 15:00>, by phone.\nXQ: ask who" in said
    assert "[XQ]" not in said


@pytest.mark.usefixtures("log")
def test_somebody_is_asked_about(office: Office) -> None:
    """A question about somebody is given what they said, and the meetings that they were at."""
    jo = office.run("ask", "vendor renewal", "--who", "jo placeholder").out

    assert "[log:t-20261027-meeting-1]" in jo
    assert "[log:m-20261026-one-to-one--" in jo
    assert "[log:e-96f5058bfe0e4ae1]" not in jo


@pytest.mark.usefixtures("log")
def test_a_question_is_asked_about_a_time(office: Office) -> None:
    """EveryPassageFits: a month or a day is meant whole, at both its ends."""

    def refs(*when: str) -> str:
        return office.run("ask", "ledger vendor rollback", "--in", "log", *when).out

    assert "log:t-20260915-1" in refs("--until", "2026-09")
    assert "log:t-20261027-1" not in refs("--until", "2026-10-26")
    assert "log:t-20261027-1" in refs("--since", "2026-10-27", "--until", "2026-10-27")
    refused = office.run("ask", "ledger", "--since", "last week")
    assert "last week is no day, month nor year" in refused.aside


@pytest.fixture
def wordless(office: Office, log: Path) -> Office:
    """Give an office whose log has a transcript of nothing but its title and a label."""
    written = "#+TITLE: Zebra crossing\n#+FILETAGS: :stripes:\n"
    (log / "transcripts" / "2026-10-29-zebra.org").write_text(written)
    office.run("refresh", "--yes")
    return office


WORDLESS = "log:t-20261029-2026-10-29-zebra"
NARROWED = [
    ("--in", "log/transcripts"),
    ("--having", "label=stripes"),
    ("--since", "2026-10-29", "--until", "2026-10-29"),
]


@pytest.mark.parametrize("asked", NARROWED)
def test_a_transcript_without_words_is_found_where_it_stands(
    wordless: Office, asked: tuple[str, ...]
) -> None:
    """EveryPassageFits: a scope, a fact and a date are its own, though nobody said a word."""
    said = wordless.run("ask", "zebra", *asked).out

    assert f"[{WORDLESS}] Zebra crossing" in said


@pytest.mark.parametrize("asked", NARROWED)
def test_one_that_was_kept_without_a_part_is_found_too(
    wordless: Office, asked: tuple[str, ...]
) -> None:
    """The operational principle: the copies that there are get what a mended reader makes."""
    with contextlib.closing(sqlite3.connect(wordless.folder / "kb.sqlite")) as kept, kept:
        kept.execute("PRAGMA foreign_keys = ON")
        kept.execute(
            "UPDATE copy_document SET made_by = 'worklog 1', parts = '[]' WHERE ref = ?",
            (WORDLESS,),
        )
        kept.execute(
            "DELETE FROM search_part WHERE passage IN"
            " (SELECT id FROM search_passage WHERE ref = ?)",
            (WORDLESS,),
        )
    lost = wordless.run("ask", "zebra", *asked).out

    wordless.run("refresh", "--yes")

    assert WORDLESS not in lost
    assert WORDLESS in wordless.run("ask", "zebra", *asked).out


@pytest.mark.usefixtures("log")
def test_a_plan_is_not_a_change(office: Office) -> None:
    """The date of an entry is the latest that is past: one in 2030 is a plan."""
    assert "dated 2026-10-14" in read(office, "e-0f2dcb8124df818f")


def test_a_folder_that_is_not_there_is_not_an_empty_one(office: Office, log: Path) -> None:
    """BrokenReadingAgesNothing: a disk that is not connected deletes nothing."""
    log.rename(office.home / "elsewhere")

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "is its disk there?" in said.aside
    assert "gone" not in read(office, "d-20261027")


def test_a_file_that_cannot_be_read_fails_alone(office: Office, log: Path) -> None:
    """It is named by its path, and nothing of what it says is told."""
    path = log / "transcripts" / "current" / "2026-10-20 Tue" / "1.org"
    path.write_bytes(b"Caf\xe9 secret")
    (log / "transcripts" / "current" / "2026-10-20 Tue" / ".#1.org").write_bytes(b"\xff")
    new = log / "transcripts" / "current" / "2026-10-22 Thu" / "1.org"
    new.parent.mkdir()
    new.write_text("Kim: a new one.\n")

    said = office.run("refresh", "--yes")

    assert (
        "log:t-20261020-1: transcripts/current/2026-10-20 Tue/1.org is not in UTF-8" in said.aside
    )
    assert "secret" not in said.aside
    assert "a new one" in read(office, "t-20261022-1")
    assert "payout gateway rollback" in read(office, "t-20261020-1")


def test_a_file_nested_without_end_fails_alone(office: Office, log: Path) -> None:
    """BrokenReadingAgesNothing: one odd file ends neither its scope's others nor the run."""
    deep = log / "transcripts" / "2026-10-29-deep.org"
    deep.write_text("".join(f"{'*' * level} Level\n" for level in range(1, 1_500)))

    said = office.run("refresh", "--yes")

    assert said.status == 1
    assert "such as log:t-20261029-2026-10-29-deep: what came for" in said.aside


def test_a_link_that_leads_nowhere_fails_alone(office: Office, log: Path) -> None:
    """OthersGoOn: neither the other transcripts nor the scopes after it wait for its mending."""
    (log / "transcripts" / "2026-10-23 1.org").symlink_to(log / "nowhere.org")
    office.site.write("1", "Invoices", "<p>We keep each invoice for six years.</p>")

    said = office.run("refresh", "--yes")

    assert "2026-10-23 1.org cannot be read" in said.aside
    assert "log/transcripts: not read whole" in said.aside
    assert "six years" in office.run("read", "wiki:1").out


def test_an_archive_that_cannot_be_read_is_not_an_empty_one(office: Office, log: Path) -> None:
    """BrokenReadingAgesNothing: what was archived is not gone when its file is a broken link."""
    archive = log / "todo.org_archive"
    archive.unlink()
    archive.symlink_to(log / "nowhere.org")

    said = office.run("refresh", "--yes")

    assert "todo.org_archive cannot be read" in said.aside
    assert "gone" not in office.run("browse", "log/notes").out


def test_a_link_that_leads_out_is_not_followed(office: Office, log: Path) -> None:
    """What stands elsewhere on this machine is no part of the log."""
    secret = office.home / "secret.org"
    secret.write_text("Kim: a password.\n")
    (log / "transcripts" / "leak.org").symlink_to(secret)

    said = office.run("refresh", "--yes")

    assert "is a link that leads out of" in said.aside
    assert "a password" not in office.run("ask", "password").out


def test_the_passcode_of_a_call_is_never_told(office: Office, log: Path) -> None:
    """What a meeting's drawer says of its call is not text of the meeting."""
    said = (log / "todo.org").read_text()
    link = ":MEETING: [[./transcripts/current/2026-10-27 Tue/1.org]]"
    assert link in said
    (log / "todo.org").write_text(said.replace(link, ":MEETING: Zoom 123 456, passcode s3cr3t"))

    told = office.run("refresh", "--yes")

    kept = b"".join(path.read_bytes() for path in office.folder.iterdir())
    assert "s3cr3t" not in told.aside + read(office, "m-20261027-payments-stand-up")
    assert b"s3cr3t" not in kept


def test_a_touched_file_is_read_again_and_no_other(office: Office, log: Path) -> None:
    """ReadAsItStood: a refresh with nothing new reads no transcript."""
    assert "log/transcripts: 6 documents, 0 of them new" in office.run("refresh", "--yes").aside
    os.utime(log / "transcripts" / "current" / "2026-10-27 Tue" / "1.org", (0, 0))

    assert "log/transcripts: 6 documents, 1 of them new" in office.run("refresh", "--yes").aside
