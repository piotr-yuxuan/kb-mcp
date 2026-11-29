"""Tests of the sandbox's work log and its golden questions (plan 089, D6).

The work log is fetched and prepared by the command line into a scratch data directory,
so that its documents are what ``eval`` would find: their ids, their links and their
Markdown. The golden file is in ``eval``'s own format, its refs document ids.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from kb_mcp.cli.main import main
from kb_mcp.evaluation.domain.golden import Golden
from kb_mcp.kernel.names import ExitStatus
from sandbox.test_corpus import DENIED, EMAIL, WEB_ADDRESS

WORKLOG = Path(__file__).parent / "worklog"
GOLDEN = WORKLOG / "golden.yaml"
# The questions by group: transcripts, meetings' summaries, days' own notes.
GROUPS = {"worklog-transcript": 12, "worklog-meeting": 4, "worklog-day": 2}
EVIDENCE_WORDS = range(3, 13)
LONG_TRANSCRIPT = 40_000
LONG_TRANSCRIPTS = 2
MEETINGS = 6
# What evidence never holds: what Markdown escapes or org reads as markup.
MARKUP = re.compile(r"[\[\]*_`:]")
# A backslash escape of Markdown, before any ASCII punctuation.
ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
FRONT = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
DASHES = ("\u2013", "\u2014")


@dataclass(frozen=True)
class Prepared:
    """A document of the work log as prepare wrote it: its front matter and its body."""

    front: dict[str, object]
    body: str


def flat(text: str) -> str:
    """Write a text as evidence is compared here: unescaped, one case, single-spaced."""
    return " ".join(ESCAPE.sub(r"\1", text).casefold().split())


def kb_mcp(arguments: list[str], home: Path) -> None:
    """Run the command line on the sandbox's work log alone, in a scratch home.

    Neither the settings nor the folders of XDG reach it, as ``tests/conftest.py`` has it,
    so that no log lands in the user's state folder.
    """
    with pytest.MonkeyPatch.context() as patched:
        for name in [name for name in os.environ if name.startswith(("KB_MCP_", "XDG_"))]:
            patched.delenv(name)
        patched.setenv("HOME", str(home))
        patched.setenv("KB_MCP_SOURCES__WORKLOG__PATH", str(WORKLOG))
        assert main(arguments) == ExitStatus.OK


@pytest.fixture(scope="module")
def prepared(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Prepared]:
    """Fetch then prepare the work log, and read back every document, by its id."""
    root = tmp_path_factory.mktemp("worklog")
    (root / "home").mkdir()
    (root / "none.toml").write_text("")
    common = ["--yes", "--config", str(root / "none.toml"), "--data-dir", str(root / "data")]
    kb_mcp(["fetch", "worklog", *common], root / "home")
    kb_mcp(["prepare", *common], root / "home")
    found = {}
    for path in sorted((root / "data" / "docs" / "worklog").rglob("*.md")):
        match = FRONT.match(path.read_text(encoding="utf-8"))
        if match is not None:
            front = yaml.safe_load(match[1])
            found[str(front["id"])] = Prepared(front, match[2])
    return found


@pytest.fixture(scope="module")
def golden() -> list[dict[str, object]]:
    """Read the golden file as YAML."""
    return yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))


def test_the_golden_file_reads_as_eval_s_with_its_groups(golden: list[dict[str, object]]) -> None:
    """``eval``'s ``Golden`` reads it; each question is in ``worklog`` and one group of three."""
    Golden.model_validate(golden)
    counts = {name: sum(name in question["groups"] for question in golden) for name in GROUPS}
    assert counts == GROUPS
    assert all("worklog" in question["groups"] for question in golden)


def test_every_ref_names_a_document_that_prepare_writes(
    golden: list[dict[str, object]], prepared: dict[str, Prepared]
) -> None:
    """Each expected and partial ref is the id of a document of the work log."""
    refs = {
        ref
        for question in golden
        for key in ("expected", "partial")
        for ref in question.get(key, [])
    }
    assert sorted(refs - prepared.keys()) == []


def test_each_evidence_is_its_document_s_and_neither_its_partials_nor_its_question(
    golden: list[dict[str, object]], prepared: dict[str, Prepared]
) -> None:
    """Evidence: 3 to 12 words of each expected document, free of markup, nowhere else asked."""
    problems = []
    for question in golden:
        if set(question.get("evidence", {})) != set(question["expected"]):
            problems.append(f"{question['id']}: evidence is not for each expected document")
        for ref, phrase in question.get("evidence", {}).items():
            said = flat(phrase)
            if len(said.split()) not in EVIDENCE_WORDS or MARKUP.search(phrase):
                problems.append(f"{question['id']}: {phrase!r} is not 3 to 12 plain words")
            if said not in flat(prepared[ref].body):
                problems.append(f"{question['id']}: not in {ref}")
            others = [prepared[each].body for each in question.get("partial", [])]
            asked = flat(str(question["question"]))
            if said in asked or any(said in flat(each) for each in others):
                problems.append(f"{question['id']}: in its question or a partial document")
    assert problems == []


def test_every_meeting_links_its_transcript_and_two_transcripts_are_long(
    prepared: dict[str, Prepared],
) -> None:
    """Six meetings, each linking a transcript of the work log; two transcripts of 40 KB."""
    meetings = [each for each in prepared.values() if each.front["type"] == "meeting"]
    linked = [
        link["document"].removeprefix("worklog:")
        for each in meetings
        for link in each.front["links"]
        if link["relation"] == "transcript"
    ]
    assert len(meetings) == MEETINGS
    assert sorted(linked) == sorted(
        key for key, each in prepared.items() if each.front["type"] == "transcript"
    )
    sizes = [
        path.stat().st_size
        for folder in ("transcripts", "meetings")
        for path in (WORKLOG / folder).rglob("*.org")
    ]
    assert sum(size >= LONG_TRANSCRIPT for size in sizes) >= LONG_TRANSCRIPTS


def test_the_work_log_keeps_the_world_bible_s_rules() -> None:
    """Reserved addresses, no denied name, no Unicode dash, in every file of the work log."""
    problems = []
    for path in sorted(WORKLOG.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        named = re.sub(r"<[^>\s]+>", "x", text)
        hosts = WEB_ADDRESS.findall(named) + EMAIL.findall(named)
        problems += [
            f"{path.name}: {host}"
            for host in hosts
            if not host.endswith((".example", ".example.com")) and host != "example.com"
        ]
        problems += [f"{path.name}: {name}" for name in DENIED if re.search(rf"\b{name}\b", text)]
        problems += [f"{path.name}: a Unicode dash" for dash in DASHES if dash in text]
    assert problems == []
