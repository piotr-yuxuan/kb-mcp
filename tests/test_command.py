"""What the command line does as others of its kind do."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from tests.office import Office


def test_the_shell_is_told_how_to_complete(office: Office) -> None:
    """The command prints what a shell needs, and makes no copy for it."""
    said = office.run("completion")

    assert said.status == 0
    assert "kb-mcp" in said.out
    assert said.aside == ""


def test_whoever_stops_reading_hears_no_complaint(office: Office) -> None:
    """The program may be cut short, as `kb-mcp ask … | head` does: that is no fault."""
    office.run("refresh", "--yes")
    environ = {
        "PATH": os.environ["PATH"],
        "HOME": str(office.home),
        "KB_MCP_DATA_DIR": str(office.folder),
    }
    reads, writes = os.pipe()
    os.close(reads)

    said = subprocess.run(
        [sys.executable, "-m", "kb_mcp", "status"],
        stdout=writes,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
        env=environ,
    )
    os.close(writes)

    assert said.stderr == b""
    assert said.returncode == 0


def test_a_command_starts_without_what_it_does_not_need(office: Office) -> None:
    """A shell asks for completions at each Tab: the server and the browser would hold it up."""
    code = (
        "import sys; from kb_mcp.command import main; main(['completion']);"
        " sys.exit(','.join({'mcp', 'playwright'} & set(sys.modules)))"
    )

    said = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={"PATH": os.environ["PATH"], "HOME": str(office.home)},
    )

    assert said.stderr.strip() == ""


# A run whose site asks each reader to wait for minutes, on a clock that really runs.
BUSY = """
import sys, time
from dataclasses import replace
from pathlib import Path
import httpx
from kb_mcp.command import started
from tests.office import Office

office = Office(Path(sys.argv.pop()))
office.lend()
office.site.write("1", "Rota", "<p>Ada is on call.</p>")
office.run("follow", "confluence", "office.example.invalid", "ENG", "--name", "wiki", "--yes")
busy = httpx.Response(429, headers={"Retry-After": "100"})
office.site.fail = lambda path: busy if "/pages/" in path else None
started(replace(office.machine(), wait=time.sleep))
"""


def test_ctrl_c_waits_for_no_busy_site(office: Office) -> None:
    """Whoever stops a refresh has their shell back at once, and is told what is kept."""
    with subprocess.Popen(
        [sys.executable, "-c", BUSY, "refresh", "--yes", str(office.home / "other")],
        stderr=subprocess.PIPE,
        text=True,
        env={"PATH": os.environ["PATH"], "HOME": str(office.home), "PYTHONPATH": "."},
    ) as running:
        try:
            while "asking again in 100 s" not in running.stderr.readline():
                assert running.poll() is None
            running.send_signal(signal.SIGINT)
            _, said = running.communicate(timeout=20)
        finally:
            running.kill()

    assert running.returncode == 130
    assert "kb-mcp: stopped. What came before that is kept." in said


def test_a_ctrl_c_that_wakes_nobody_is_not_lost(office: Office) -> None:
    """The same, where the wait goes on: here the thread that asks the site gets the signal."""
    # The pause has the program be waiting by then, else it would hear of the signal at once.
    lost = "def heard(s): time.sleep(0.3); signal.raise_signal(signal.SIGINT); time.sleep(s)\n"
    busy = f"import signal\n{BUSY.replace('office = ', lost + 'office = ', 1)}"

    done = subprocess.run(
        [
            *(sys.executable, "-c", busy.replace("wait=time.sleep", "wait=heard")),
            *("refresh", "--yes", str(office.home / "other")),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
        env={"PATH": os.environ["PATH"], "HOME": str(office.home), "PYTHONPATH": "."},
    )

    assert done.returncode == 130
    assert "kb-mcp: stopped. What came before that is kept." in done.stderr


@pytest.mark.parametrize("said", [("ask", "a", "--skip", "-1"), ("read", "wiki:1", "--start", "x")])
def test_where_to_go_on_is_what_an_answer_said(
    office: Office, said: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    """What is mistyped is said by its option, and not counted from the end."""
    with pytest.raises(SystemExit):
        office.run(*said)

    told = f"argument {said[2]}: {said[3]} is not what an answer said to go on with"
    assert told in capsys.readouterr().err


@pytest.mark.parametrize("said", ["http://127.0.0.1:abc", "http://[", "http://a:99999"])
def test_an_address_that_is_none_is_named(office: Office, said: str) -> None:
    """A setting that is mistyped is told by its name."""
    office.environ["KB_MCP_MODEL_URL"] = said

    assert "KB_MCP_MODEL_URL is not an address" in office.run("status").aside


def test_the_home_of_the_machine_is_meant(office: Office) -> None:
    """A folder is typed the same way for a source as for the copy: ~ is my home."""
    (office.home / "log").mkdir()

    said = office.run("follow", "worklog", "~/log", "--yes")

    assert said.status == 0, said.aside
    assert "Following worklog/notes, worklog/transcripts: kb-mcp refresh reads it." in said.aside


def test_a_folder_that_cannot_be_made_is_refused(office: Office) -> None:
    """The system's own reason is given, with what to do."""
    office.home.joinpath("file").write_text("")

    said = office.run("status", "--data-dir", str(office.home / "file" / "copy"))

    assert said.status == 1
    assert "cannot be used (Not a directory): name another with --data-dir." in said.aside
