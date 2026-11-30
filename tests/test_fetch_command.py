"""The fetch command as the user meets it: its refusals, messages and exit statuses."""

from __future__ import annotations

import json
import pkgutil
import re
import time
from collections import Counter
from copy import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from pydantic_core import to_jsonable_python
from structlog.testing import capture_logs

from kb_mcp.cli.main import main
from kb_mcp.kernel.records import Outcome, Problem
from kb_mcp.sources.atlassian.declared import CONFLUENCE, JIRA
from kb_mcp.sources.atlassian.fetch import FetchConfiguration, FetchCounts
from kb_mcp.sources.atlassian.fetch.adapters import http
from kb_mcp.sources.atlassian.fetch.adapters.raw_store import RawStore
from kb_mcp.sources.atlassian.fetch.adapters.session_file import COOKIES, write_cookies
from kb_mcp.sources.atlassian.fetch.app.fetching import run_fetch
from kb_mcp.sources.registry import SOURCES, refuse
from kb_mcp.sources.worklog.declared import WORKLOG
from tests.composed import sourced
from tests.recorded import unrun
from tests.samples import v2_page
from tests.test_cli import logged_as
from tests.test_fetching import CAP, HOST, SITE, FakeSite, scopes, signed_in_settings, stamp
from tests.test_incremental_fetch import RefreshSite, run, settings
from tests.test_observed import said

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch


# The fetcher that Confluence and Jira name.
fetcher = pkgutil.resolve_name(CONFLUENCE.fetcher)

REFUSED = 2
SOME_FAILED = 1
SIGN_IN_NEEDED = 3
INTERRUPTED = 130


@pytest.fixture
def home(home: Path, monkeypatch: MonkeyPatch) -> Path:
    """Give each test a scratch home directory, no waiting between requests, and the sites."""
    monkeypatch.setattr(time, "sleep", lambda _: None)
    for source in ("CONFLUENCE", "JIRA"):
        monkeypatch.setenv(f"KB_MCP_SOURCES__{source}__SITE", SITE)
    return home


def command(home: Path, *options: str) -> list[str]:
    """Return the arguments of a fetch with no settings file."""
    return ["fetch", "--yes", "--config", str(home / "none.toml"), *options]


@pytest.fixture
def signed_in(home: Path, monkeypatch: MonkeyPatch) -> list[str]:
    """Save a session, and serve the scripted site; give the options of a run over it.

    Its space and project changed since 2 October: two pages, a blog post and an issue,
    with three files to keep, of which one fails, and a video, which is not kept.
    """
    signed_in_settings((home / "kb-mcp").resolve())
    monkeypatch.setattr(http, "client", lambda *_: FakeSite().client())
    return command(home, "--space", "MFS", "--project", "PRB", "--since", "2026-10-02")


def test_a_fetch_shows_what_it_fetched_by_kind_its_files_and_failures(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """In short, a row per source, Confluence then Jira, each with its own counts.

    The documents fetched of each type, the files downloaded, the failures: the file
    that fails is a page's, which fails Confluence's row alone, and the run.
    """
    assert main(signed_in) == SOME_FAILED
    assert unrun(capsys.readouterr().out) == (
        "confluence: failed\n"
        "  confluence blogposts: fetched: 1\n"
        "  confluence pages: fetched: 2\n"
        "  files: downloaded: 1\n"
        "  problem: file att3: status 404\n"
        "  problems: 1\n"
        "jira: done\n"
        "  files: downloaded: 1\n"
        "  jira issues: fetched: 1\n"
    )


def test_a_fetch_in_detail_shows_each_window_every_count_then_the_failures(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """Under each source's row, its target's window, then each count, in order, then problems.

    With what short leaves out: listings, files skipped or failed. Each window starts at
    --since, and the coverage of each target grew.
    """
    assert main([*signed_in, "--detail", "detailed"]) == SOME_FAILED
    confluence, jira = unrun(capsys.readouterr().out).split("jira: done\n")
    row, space, *counts, problem, total = confluence.splitlines()
    project, *issues = jira.splitlines()
    since = "from 2026-10-02T00:00:00+00:00 to "
    assert row == "confluence: failed"
    assert space.startswith(f"  space MFS: {since}")
    assert project.startswith(f"  project PRB: {since}")
    assert space.endswith(", given; coverage extended")
    assert project.endswith(", given; coverage extended")
    assert counts == sorted(counts)
    assert issues == sorted(issues)
    assert {
        "  confluence pages: listed: 3",
        "  confluence pages: fetched: 2",
        "  files: downloaded: 1",
        "  files: skipped, media type not kept: 1",
        "  files failed: status 404: 1",
    } <= set(counts)
    assert {"  jira issues: listed: 2", "  files: downloaded: 1"} <= set(issues)
    assert (problem, total) == ("  problem: file att3: status 404", "  problems: 1")


def test_each_source_is_fetched_alone_into_an_entry_of_its_own(
    home: Path, monkeypatch: MonkeyPatch
) -> None:
    """Plan 030: Confluence's fetch, then Jira's, each with its own counts.

    Every request of Jira's comes after the last of Confluence's; plan 062: the run's
    record, ``runs/<run id>/outcomes.json``, holds an entry of each, neither counting
    anything of the other source's.
    """
    chosen = signed_in_settings((home / "kb-mcp").resolve())
    fake = FakeSite()
    monkeypatch.setattr(http, "client", lambda *_: fake.client())
    options = ("--space", "MFS", "--project", "PRB", "--since", "2026-10-02")
    assert main(command(home, *options)) == SOME_FAILED
    paths = [url.path for url in fake.asked]
    jira = [at for at, path in enumerate(paths) if path.startswith("/rest/api/3/")]
    confluence = [at for at, path in enumerate(paths) if path.startswith("/wiki/")]
    assert confluence
    assert jira
    assert max(confluence) < min(jira)
    [record] = chosen.runs.iterdir()
    units = json.loads((record / "outcomes.json").read_text("utf-8"))["units"]
    entries = {(each["stage"], each["source"]): each for each in units}
    assert list(entries) == [("fetch", "confluence"), ("fetch", "jira")]
    counted = {source: entry["counts"] for (_, source), entry in entries.items()}
    assert [what for what in counted["confluence"] if "jira" in what] == []
    assert [what for what in counted["jira"] if "confluence" in what] == []
    assert [entry["ending"] for entry in entries.values()] == ["failed", "done"]


def test_without_a_session_each_source_is_to_sign_in_before_any_request(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """Each fetch checks its own sign-in: both rows say so, by an error naming each source.

    Nothing is asked of the site; exit 3.
    """
    fake = FakeSite()
    monkeypatch.setattr(http, "client", lambda *_: fake.client())
    options = ("--space", "MFS", "--project", "PRB", "--since", "7d")
    assert main(command(home, *options)) == SIGN_IN_NEEDED
    out = unrun(capsys.readouterr().out)
    rows = [line for line in out.splitlines() if not line.startswith(" ")]
    assert rows == ["confluence: sign in again", "jira: sign in again"]
    needed = logged_as(home, "fetch.sign_in_needed")
    assert [(each["source"], each["hint"]) for each in needed] == [
        ("confluence", "run kb-mcp login confluence"),
        ("jira", "run kb-mcp login jira"),
    ]
    assert fake.asked == []


def test_a_stopped_fetch_says_why_in_short(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """Too many failures in a row stop a run: short says so, else it reads as a whole run."""
    counts = {
        "confluence pages: fetched": 3,
        "confluence pages failed: status 503": 5,
        "runs: stopped, too many failures in a row": 1,
    }
    failed = tuple(Problem(where=f"confluence pages {n}", reason="status 503") for n in range(5))
    stopped = Outcome(ending="failed", counts=FetchCounts(counts=Counter(counts)), problems=failed)
    monkeypatch.setattr(fetcher, "run_fetch", lambda *_: stopped)
    assert main(command(home, "--space", "MFS")) == SOME_FAILED
    assert unrun(capsys.readouterr().out) == (
        "confluence: failed\n"
        "  confluence pages: fetched: 3\n"
        "  runs: stopped, too many failures in a row: 1\n"
        + "".join(f"  problem: confluence pages {n}: status 503\n" for n in range(3))
        + "  and 2 more problems\n"
        + "  problems: 5\n"
    )


def test_a_dry_run_shows_what_it_would_fetch(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """In short, under each source's row: its window, the documents to fetch, the files.

    No failure. The files to download are those that a listing names: the issue's. The
    windows say nothing of the coverage, which a dry run does not write.
    """
    assert main([*signed_in, "--dry-run"]) == 0
    confluence, jira = unrun(capsys.readouterr().out).split("jira: not run\n")
    row, space, *pages = confluence.splitlines(keepends=True)
    project, *issues = jira.splitlines(keepends=True)
    assert row == "confluence: not run\n"
    assert space.startswith("  space MFS: from 2026-10-02T00:00:00+00:00 to ")
    assert space.endswith(", given\n")
    assert project.startswith("  project PRB: from 2026-10-02T00:00:00+00:00 to ")
    assert "".join(pages) == (
        "  confluence blogposts: to fetch: 1\n  confluence pages: to fetch: 2\n"
    )
    assert "".join(issues) == ("  files: to download: 1\n  jira issues: to fetch: 1\n")


def test_a_fetch_gives_its_counts_failed_keys_and_status_as_json(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """One document: the exit status, then a row per source, each with its result whole.

    Its counts, the user's keys that failed, its exit status, its target's window.
    """
    assert main([*signed_in, "--format", "json"]) == SOME_FAILED
    document = json.loads(capsys.readouterr().out)
    assert document["exit_status"] == SOME_FAILED
    rows = document["sources"]
    assert [list(row) for row in rows] == [
        ["source", "ending", "counts", "problems", "warnings"]
    ] * 2
    assert [(row["source"], row["ending"]) for row in rows] == [
        ("confluence", "failed"),
        ("jira", "done"),
    ]
    confluence, jira = (row["counts"] for row in rows)
    assert confluence["confluence pages: fetched"] == len(["1001", "1002"])
    assert jira["jira issues: fetched"] == 1
    assert [row["problems"] for row in rows] == [
        [{"where": "file att3", "reason": "status 404"}],
        [],
    ]
    assert [
        (each["scope"], each["start"], each["reason"], each["coverage"])
        for result in (confluence, jira)
        for each in result["windows"]
    ] == [
        (
            {"source": "confluence", "type": "space", "key": "MFS"},
            "2026-10-02T00:00:00Z",
            "given",
            "extended",
        ),
        (
            {"source": "jira", "type": "project", "key": "PRB"},
            "2026-10-02T00:00:00Z",
            "given",
            "extended",
        ),
    ]
    assert all(each["end"] for result in (confluence, jira) for each in result["windows"])
    assert [each["dry_run"] for each in (confluence, jira)] == [False, False]


def test_fetch_s_json_holds_its_counts_windows_and_dry_run(
    home: Path, signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """A dry run, a run, then one ending before what is covered: each row's keys, as documented.

    The document holds ``run``, ``exit_status`` and ``sources``; a row, its ``source``,
    ``ending``, ``counts``, ``problems`` and ``warnings``. The counts hold each count by
    its name, which holds a colon, then ``windows`` and ``dry_run``. Each scope's window
    says its scope, by source, type and key, where it starts and ends and why, and what
    became of its coverage: none in a dry run; held, with no window, after --until.
    """
    until = command(home, "--space", "MFS", "--project", "PRB", "--until", "2026-10-02")
    rows = []
    for arguments in ([*signed_in, "--dry-run"], signed_in, until):
        assert main([*arguments, "--format", "json"]) in {0, SOME_FAILED}
        document = json.loads(capsys.readouterr().out)
        assert list(document) == ["run", "exit_status", "sources"]
        rows.append(document["sources"])
    assert [list(row) for each in rows for row in each] == [
        ["source", "ending", "counts", "problems", "warnings"]
    ] * 6
    counts = [[row["counts"] for row in each] for each in rows]
    assert [[name for name in result if ":" not in name] for each in counts for result in each] == [
        ["windows", "dry_run"]
    ] * 6
    assert [[result["dry_run"] for result in each] for each in counts] == [
        [True, True],
        [False, False],
        [False, False],
    ]
    windows = [[window for result in each for window in result["windows"]] for each in counts]
    assert [sorted(window) for each in windows for window in each] == [
        ["coverage", "end", "reason", "scope", "start"]
    ] * 6
    assert [window["scope"] for window in windows[0]] == [
        {"source": "confluence", "type": "space", "key": "MFS"},
        {"source": "jira", "type": "project", "key": "PRB"},
    ]
    assert [window["coverage"] for window in windows[0]] == [None, None]
    assert [window["coverage"] for window in windows[1]] == ["extended", "extended"]
    assert [
        (window["start"], window["end"], window["reason"], window["coverage"])
        for window in windows[2]
    ] == [(None, None, "after --until", "held")] * 2


def test_a_fetch_of_a_source_named_without_its_site_is_refused_by_name(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """The source's site is named as the missing setting, by the error run.refused."""
    monkeypatch.delenv("KB_MCP_SOURCES__CONFLUENCE__SITE")
    assert main(command(home, "confluence", "--space", "MFS", "--since", "7d")) == REFUSED
    err = capsys.readouterr().err
    assert said(err) == [("error", "run.refused")]
    assert "sources.confluence.site: not set" in err


def test_a_fetch_of_nothing_is_refused(home: Path, capsys: CaptureFixture[str]) -> None:
    """Without a space or a project, there is nothing to do."""
    assert main(command(home, "--since", "7d")) == REFUSED
    assert "nothing to fetch" in capsys.readouterr().err


@pytest.mark.parametrize(("option", "value"), [("--space", "not a key"), ("--project", "prb")])
def test_a_key_that_is_not_one_is_refused_by_the_options(
    home: Path, option: str, value: str, capsys: CaptureFixture[str]
) -> None:
    """A space or project key is checked before anything runs."""
    with pytest.raises(SystemExit) as stopped:
        main(command(home, option, value, "--since", "7d"))
    assert stopped.value.code == REFUSED
    assert "key" in capsys.readouterr().err


def test_a_period_that_ends_before_it_starts_fails_the_fetch(
    home: Path, capsys: CaptureFixture[str]
) -> None:
    """The option at fault is named, by the error fetch.refused, in the log file too."""
    options = ("--space", "MFS", "--since", "2026-10-22", "--until", "2026-10-01")
    assert main(command(home, *options)) == SOME_FAILED
    err = capsys.readouterr().err
    assert ("error", "fetch.refused") in said(err)
    assert "--until" in err
    (refused,) = logged_as(home, "fetch.refused")
    assert refused["level"] == "error"
    assert "--until" in str(refused["reason"])


def test_without_a_session_the_user_is_told_to_sign_in(
    home: Path, capsys: CaptureFixture[str]
) -> None:
    """No saved session: exit 3, and the command to run, by fetch.sign_in_needed."""
    assert main(command(home, "--space", "MFS", "--since", "7d")) == SIGN_IN_NEEDED
    err = capsys.readouterr().err
    assert ("error", "fetch.sign_in_needed") in said(err)
    assert "run kb-mcp login confluence" in err
    (needed,) = logged_as(home, "fetch.sign_in_needed")
    assert (needed["level"], needed["hint"]) == ("error", "run kb-mcp login confluence")


def test_a_space_that_finds_nothing_is_named_on_stderr_and_not_in_the_report(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """The user's own key is shown to them, as the warning fetch.scope_failed.

    The run's log file holds it too, and, since plan 062, the run's record, whose
    configuration names the scopes that it fetches and whose entry holds its problems.
    """
    chosen = signed_in_settings((home / "kb-mcp").resolve())
    fake = FakeSite(spaces=[])
    monkeypatch.setattr(http, "client", lambda *_: fake.client())
    options = ("--space", "NOPE", "--since", "7d", "--detail", "detailed")
    assert main(command(home, *options)) == SOME_FAILED
    captured = capsys.readouterr()
    assert ("warning", "fetch.scope_failed") in said(captured.err)
    assert "space NOPE: not found" in captured.err
    (failed,) = logged_as(home, "fetch.scope_failed")
    assert (failed["level"], failed["scope"]) == ("warning", "space NOPE: not found")
    assert "  confluence spaces failed: not found: 1\n" in captured.out
    [record] = chosen.runs.iterdir()
    [entry] = json.loads((record / "outcomes.json").read_text("utf-8"))["units"]
    assert (entry["source"], entry["ending"]) == ("confluence", "failed")
    assert entry["problems"] == [{"where": "space NOPE", "reason": "not found"}]


def test_a_dry_run_whose_space_finds_nothing_fails_and_exits_1(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """A dry run that finds a problem ends failed, not not run, so that its exit says so."""
    chosen = signed_in_settings((home / "kb-mcp").resolve())
    monkeypatch.setattr(http, "client", lambda *_: FakeSite(spaces=[]).client())
    options = ("--space", "NOPE", "--since", "7d", "--dry-run", "--format", "json")
    assert main(command(home, *options)) == SOME_FAILED
    (row,) = json.loads(capsys.readouterr().out)["sources"]
    assert (row["source"], row["ending"]) == ("confluence", "failed")
    assert row["problems"] == [{"where": "space NOPE", "reason": "not found"}]
    assert not chosen.runs.exists()


def test_ctrl_c_exits_130_and_says_which_source_it_stopped(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """An interrupted run is the shell's 130, not a failure: fetch.interrupted warns.

    Its row says so, and a later one is not run.
    """

    def interrupted(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(fetcher, "run_fetch", interrupted)
    options = ("--space", "MFS", "--project", "PRB", "--since", "7d")
    assert main(command(home, *options)) == INTERRUPTED
    captured = capsys.readouterr()
    assert ("warning", "fetch.interrupted") in said(captured.err)
    assert unrun(captured.out) == "confluence: interrupted\njira: not run\n"
    (interrupted,) = logged_as(home, "fetch.interrupted")
    assert (interrupted["level"], interrupted["source"]) == ("warning", "confluence")


def test_a_busy_store_exits_1_with_its_reason(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """Another run writing the store: the user is told to wait for it, by an error."""
    chosen = signed_in_settings((home / "kb-mcp").resolve())
    monkeypatch.setattr(http, "client", lambda *_: FakeSite().client())
    options = ("--space", "MFS", "--since", "7d")
    with RawStore(chosen.raw, "confluence").writing():
        assert main(command(home, *options)) == SOME_FAILED
    err = capsys.readouterr().err
    assert ("error", "fetch.store_busy") in said(err)
    assert "another run is writing it; try again once that run ends" in err
    (busy,) = logged_as(home, "fetch.store_busy")
    assert (busy["level"], busy["store"]) == ("error", str(chosen.raw))


# Plan 034: what a run counts is what it fetches, apart from what it lists.
LISTED_AT = datetime(2026, 10, 22, 9, tzinfo=UTC)
COUNTED_AT = datetime(2026, 10, 27, 9, tzinfo=UTC)
SINCE = datetime(2026, 10, 20, tzinfo=UTC)


def counted(
    tmp_path: Path, monkeypatch: MonkeyPatch, since: datetime | None, *, first_fetch: bool
) -> tuple[Outcome[FetchCounts], list[dict[str, object]]]:
    """Run over a space of 50 pages: 7 changed in the window, of which 4 were stored first.

    The 4 changed on the 21st, stored by a run --since the 20th on the 22nd, which lists
    all 50; 3 more on the 23rd, edited since that run; 43 on the 1st. ``first_fetch``
    forgets the coverage before the run counted, on the 27th. Give its outcome, and the
    events it logged.
    """
    edited = 23
    days = [21] * 4 + [edited] * 3 + [1] * 43
    pages = {
        str(6000 + n): v2_page(id=str(6000 + n), version=stamp(day)) for n, day in enumerate(days)
    }
    before = {
        identifier: v2_page(id=identifier, version=stamp(1, number=2)) if day == edited else page
        for (identifier, page), day in zip(pages.items(), days, strict=True)
    }
    chosen = settings(tmp_path)
    first = RefreshSite(listing=before, posts={})
    assert (
        run(
            chosen,
            monkeypatch,
            first,
            FetchConfiguration(scopes=scopes(["MFS"], []), max_file_bytes=CAP, since=SINCE),
            LISTED_AT,
        )
        == "done"
    )
    if first_fetch:
        (chosen.raw / "coverage.json").unlink()
    monkeypatch.setattr(http, "client", lambda *_: RefreshSite(listing=pages, posts={}).client())
    targets = FetchConfiguration(scopes=scopes(["MFS"], []), max_file_bytes=CAP, since=since)
    with capture_logs() as events:
        outcome = run_fetch(chosen, targets, lambda: COUNTED_AT, lambda _: None)
    return outcome, events


@pytest.mark.parametrize(
    ("since", "first_fetch", "reason"),
    [(SINCE, False, "given"), (None, False, "since the last fetch"), (None, True, "first fetch")],
)
def test_a_run_counts_what_it_fetches_apart_from_what_it_lists(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    since: datetime | None,
    *,
    first_fetch: bool,
    reason: str,
) -> None:
    """50 listed, 7 in the window of which 4 stored: the task, short and its JSON say 3.

    fetch.listed says each number, and the window's reason; the window goes to the
    JSON.
    """
    outcome, events = counted(tmp_path, monkeypatch, since, first_fetch=first_fetch)
    listed = [event for event in events if event["event"] == "fetch.listed"]
    assert [
        (each["listed"], each["in_window"], each["stored"], each["to_fetch"], each["reason"])
        for each in listed
    ] == [(50, 7, 4, 3, reason)]
    tasks = [(each["done"], each["total"]) for each in events if each.get("task") == "documents"]
    assert tasks[-1] == (3, 3)
    assert outcome.counts.text("short") == "confluence pages: fetched: 3\n"
    [window] = to_jsonable_python(outcome)["counts"]["windows"]
    assert (window["scope"], window["end"], window["reason"], window["coverage"]) == (
        {"source": "confluence", "type": "space", "key": "MFS"},
        "2026-10-27T09:00:00Z",
        reason,
        "extended",
    )


@pytest.mark.parametrize("first_fetch", [False, True])
def test_without_since_the_detail_counts_what_is_new_or_changed_since_the_last_fetch(
    tmp_path: Path, monkeypatch: MonkeyPatch, *, first_fetch: bool
) -> None:
    """A catch-up, or a first fetch: not what is in the period, which can be a whole space."""
    outcome, _ = counted(tmp_path, monkeypatch, None, first_fetch=first_fetch)
    detailed = outcome.counts.text("detailed")
    assert "confluence pages: new or changed since the last fetch: 3\n" in detailed
    assert "confluence pages: fetched: 3\n" in detailed
    assert "in the period" not in detailed
    assert "already stored" not in detailed


def test_with_since_the_detail_counts_what_is_in_the_period_and_stored(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Given --since, the period is the user's: what is in it, and what was stored already."""
    outcome, _ = counted(tmp_path, monkeypatch, SINCE, first_fetch=False)
    detailed = outcome.counts.text("detailed")
    assert "confluence pages: in the period: 7\n" in detailed
    assert "confluence pages: already stored: 4\n" in detailed
    assert "confluence pages: fetched: 3\n" in detailed
    assert "new or changed" not in detailed


@pytest.mark.usefixtures("signed_in")
def test_options_before_the_names_keep_their_values_with_no_question(
    home: Path, capsys: CaptureFixture[str]
) -> None:
    """Plan 031, criterion 3: the file, the period, --yes and a source's name, in this order."""
    config = home / "mine.toml"
    config.write_text('[sources.confluence]\nspaces = ["MFS"]\n', "utf-8")
    given = ("fetch", "--yes", "--config", str(config), "--since", "2026-10-02")
    assert main([*given, "confluence"]) == SOME_FAILED
    captured = capsys.readouterr()
    assert unrun(captured.out).startswith("confluence: failed\n")
    assert "jira:" not in captured.out
    assert f"--config {config}" in captured.err
    assert "--since 2026-10-02" in captured.err


def test_names_are_taken_once_each_in_the_registry_s_order(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """Whatever the order typed: Confluence first, as Jira's links read it."""
    assert main([*signed_in, "jira", "confluence", "jira"]) == SOME_FAILED
    out = unrun(capsys.readouterr().out)
    rows = [line for line in out.splitlines() if not line.startswith(" ")]
    assert rows == ["confluence: failed", "jira: done"]


def test_names_split_by_an_option_are_refused_by_the_parser(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """Argparse takes one run of names: exit 2, nothing fetched."""
    with pytest.raises(SystemExit) as stopped:
        main([*signed_in, "confluence", "--detail", "short", "jira"])
    assert stopped.value.code == REFUSED
    assert "unrecognized arguments: jira" in capsys.readouterr().err


def test_a_flag_of_a_source_not_named_is_said_not_applied(
    signed_in: list[str], capsys: CaptureFixture[str]
) -> None:
    """``--project`` replaces the list of no source named: said ignored, copied as given.

    Review round 1 of plan 059: it overrides no setting, Jira's list left as it was.
    """
    assert main([*signed_in, "confluence"]) == SOME_FAILED
    err = capsys.readouterr().err
    assert "\n  --project: ignored by confluence\n" in err
    assert "sources.jira.projects (--project)" not in err


def test_a_source_named_but_not_configured_is_refused_naming_its_setting(
    home: Path, capsys: CaptureFixture[str]
) -> None:
    """Before anything is asked: exit 2."""
    assert main(command(home, "--space", "MFS", "jira")) == REFUSED
    assert "jira: not configured; set sources.jira.projects" in capsys.readouterr().err


def test_without_a_name_each_source_configured_runs_and_the_others_are_said_left_out(
    home: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    """Jira has no project, the work log no folder: each named, with why."""
    monkeypatch.setattr(
        fetcher,
        "run_fetch",
        lambda *_: Outcome(ending="done", counts=FetchCounts()),
    )
    assert main(command(home, "--space", "MFS")) == 0
    captured = capsys.readouterr()
    assert unrun(captured.out).splitlines()[0] == "confluence: done"
    assert "jira:" not in captured.out
    assert "\n  source jira: left out, not configured\n" in captured.err
    assert "\n  source worklog: left out, not configured\n" in captured.err


def test_a_source_without_a_fetcher_is_no_choice(home: Path, capsys: CaptureFixture[str]) -> None:
    """Argparse refuses a source of the tests read in place without a fetcher: exit 2.

    The choices are the sources that have one, the work log's among them since plan 060.
    """
    memo = replace(WORKLOG, name="memo", fetcher=None)
    with pytest.raises(SystemExit) as stopped:
        main(command(home, "memo"), (*SOURCES, *sourced(memo)))
    assert stopped.value.code == REFUSED
    refusal = capsys.readouterr().err.splitlines()[-1]
    assert "invalid choice: 'memo'" in refusal
    named = set(re.findall(r"[\w-]+", refusal)) & {"confluence", "jira", "worklog", "memo"}
    assert named == {"memo", "confluence", "jira", "worklog"}


def test_the_help_shows_a_group_per_source_that_has_a_fetcher(
    capsys: CaptureFixture[str],
) -> None:
    """Each with its scope types, how each is enumerated, and the options that it alone declares.

    Those that both declare, in a group of their own; the work log, read in place, has none.
    """
    with pytest.raises(SystemExit):
        main(["fetch", "--help"])
    said_of = " ".join(capsys.readouterr().out.split())
    _, confluence = said_of.split(" confluence: Confluence, on the Atlassian site", 1)
    confluence, jira = confluence.split(" jira: Jira, on the Atlassian site", 1)
    jira, worklog = jira.split(" worklog: The user's work log", 1)
    worklog, both = worklog.split(" several sources: The options of confluence, jira.", 1)
    assert "each space listed whole." in confluence
    assert "--space SPACE" in confluence
    assert "--project" not in confluence
    assert (
        "each project searched by update time, read whole every 7 days for what it no"
        " longer holds." in jira
    )
    assert "--project PROJECT" in jira
    assert "--since" not in jira
    assert all(flag in both for flag in ("--since SINCE", "--until UNTIL", "--max-file-mb"))
    assert worklog.endswith("its folder, read whole, in place.")


def test_a_source_alone_keeps_its_options_in_its_own_group(capsys: CaptureFixture[str]) -> None:
    """No other source shares them, so no group of several sources, under this registry."""
    with pytest.raises(SystemExit):
        main(["fetch", "--help"], sourced(JIRA, WORKLOG))
    said_of = " ".join(capsys.readouterr().out.split())
    assert "several sources" not in said_of
    _, jira = said_of.split(" jira: Jira, on the Atlassian site", 1)
    assert all(flag in jira for flag in ("--project PROJECT", "--since SINCE", "--until UNTIL"))


def test_each_flag_of_the_registry_is_declared_alike_by_each_source_that_declares_it() -> None:
    """Options that several sources share are added once, so each must mean one thing."""
    refuse(SOURCES)
    by_flag = [option for declared in SOURCES for option in declared.connector.flags.values()]
    for option in by_flag:
        assert {each for each in by_flag if each.flag == option.flag} == {option}


def test_a_fetch_moves_the_former_session_into_its_site_s_folder_and_signs_in_by_it(
    home: Path, monkeypatch: MonkeyPatch
) -> None:
    """Criterion 3: one run moves it, a dry run before it moved nothing, the next none.

    The session that runs kept before it was a site's signs each run in, the dry run's
    too: no login again.
    """
    session = (home / "kb-mcp" / "session").resolve()
    host = session / HOST
    write_cookies(session / COOKIES, [{"name": "s", "value": "v", "domain": HOST}])
    fake = FakeSite()
    monkeypatch.setattr(http, "client", lambda *_: fake.client())
    given = command(home, "--space", "MFS", "--since", "2026-10-02")
    assert main([*given, "--dry-run"]) == 0
    assert (session / COOKIES).exists()
    assert main(given) == SOME_FAILED  # one of the scripted site's files fails
    assert (host / COOKIES).exists()
    assert not (session / COOKIES).exists()
    assert [each["host"] for each in logged_as(home, "session.moved")] == [host.name]
    assert main(given) in {0, SOME_FAILED}
    assert len(logged_as(home, "session.moved")) == 1
