"""Tests of the sandbox's conversations and their golden questions.

The archive is prepared by the command line into a scratch data directory, so that its
documents are what ``eval`` would find. The golden file is in ``eval``'s own format, its
refs document ids.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

import pytest
import yaml

from kb_mcp.cli.main import main
from kb_mcp.evaluation.golden import Golden, holds
from kb_mcp.kernel.names import ExitStatus
from sandbox.test_corpus import DENIED, EMAIL, WEB_ADDRESS

ARCHIVE = Path(__file__).parent / "chat"
GOLDEN = ARCHIVE / "golden.yaml"
TYPES = {"group_chat": 2, "meeting_chat": 1, "channel": 1}
FILES = range(12, 17)
MESSAGES = range(180, 221)
# The questions by group, at least: decisions, what only a reply answers, facts.
GROUPS = {"chat-decision": 6, "chat-reply": 6, "chat-fact": 6}
QUESTIONS = range(18, 25)
EVIDENCE_WORDS = range(3, 13)
GROUP = 900  # the most characters of a group of messages, but a longer message alone
LAST_DAY = "2026-10-20"
DASHES = ("\u2013", "\u2014")

type Message = dict[str, object]


@pytest.fixture(scope="module")
def archive() -> dict[tuple[str, str], list[Message]]:
    """Read the archive's messages, by their conversation and their file's period."""
    return {
        (path.parents[1].name, path.stem): [
            json.loads(line) for line in path.read_text("utf-8").split("\n")[:-1]
        ]
        for path in sorted(ARCHIVE.glob("*/messages/*.jsonl"))
    }


@pytest.fixture(scope="module")
def prepared(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """Prepare the archive, and read back every document's body, by its id."""
    root = tmp_path_factory.mktemp("chat")
    (root / "home").mkdir()
    (root / "none.toml").write_text("")
    options = ["--yes", "--config", str(root / "none.toml"), "--data-dir", str(root / "data")]
    with pytest.MonkeyPatch.context() as patched:
        for name in [name for name in os.environ if name.startswith(("KB_MCP_", "XDG_"))]:
            patched.delenv(name)
        patched.setenv("HOME", str(root / "home"))
        patched.setenv("KB_MCP_SOURCES__CHAT__PATH", str(ARCHIVE))
        assert main(["prepare", "chat", *options]) == ExitStatus.OK
    return {
        f"{path.parent.name}-{path.stem}": path.read_text("utf-8").split("\n---\n", 1)[1]
        for path in (root / "data" / "docs" / "chat").glob("*/*.md")
    }


@pytest.fixture(scope="module")
def golden() -> list[dict[str, object]]:
    """Read the golden file as YAML."""
    return yaml.safe_load(GOLDEN.read_text("utf-8"))


def answered_elsewhere(archive: dict[tuple[str, str], list[Message]], field: str) -> list[object]:
    """Give the ids of the messages whose ``field`` names a message of another file."""
    file_of = {
        (name, each["id"]): period
        for (name, period), messages in archive.items()
        for each in messages
    }
    return [
        each["id"]
        for (name, period), messages in archive.items()
        for each in messages
        if field in each and file_of[name, each[field]] != period
    ]


def test_the_archive_holds_each_case(
    archive: dict[tuple[str, str], list[Message]], prepared: dict[str, str]
) -> None:
    """Every form of message that the format knows, each at least once, and the sizes."""
    stated = [json.loads(path.read_text("utf-8")) for path in ARCHIVE.glob("*/conversation.json")]
    every = [each for messages in archive.values() for each in messages]
    texts = [str(each["content"]) for each in every if "content" in each]
    assert Counter(each["type"] for each in stated) == TYPES
    assert len(archive) in FILES
    assert len(every) in MESSAGES
    assert max(str(each["published"]) for each in every)[:10] <= LAST_DAY
    assert prepared.keys() == {f"{name}-{period}" for name, period in archive}
    held = {
        "a reply across files": answered_elsewhere(archive, "inReplyTo"),
        "a thread across files": answered_elsewhere(archive, "thread"),
        "a deleted message": [each for each in every if each["type"] == "Tombstone"],
        "an edit": [each for each in every if "updated" in each],
        "a bot": [
            each
            for each in every
            if "attributedTo" in each and each["attributedTo"]["type"] == "Application"
        ],
        "a forward": [text for text in texts if re.match(r"Forwarded from .+Z:\n\n> ", text)],
        "a table": [text for text in texts if re.search(r"^\|(---\|)+$", text, re.MULTILINE)],
        "code": [text for text in texts if re.search(r"^```[a-z]+\n", text, re.MULTILINE)],
        "a line separator": [text for text in texts if "\u2028" in text],
        "a heading typed": [text for text in texts if re.search(r"^\\#+ ", text, re.MULTILINE)],
        "a message line typed": [text for text in texts if re.search(r"\\\*\\\*, 2026-.*`m", text)],
        "a long message": [text for text in texts if len(text) > GROUP],
        "a conversation known from a moment": [each for each in stated if "complete_from" in each],
    }
    assert [case for case, found in held.items() if not found] == []
    known = defaultdict(set)
    for each in every:
        author = each.get("attributedTo", {})
        if "identity" in author:
            known[author["name"]].add(author["identity"]["value"])
    assert [name for name, values in known.items() if len(values) > 1], "two people of one name"


def test_the_questions_are_enough_of_each_group(golden: list[dict[str, object]]) -> None:
    """``eval`` reads the file; each question is in ``chat`` and in one of its three groups."""
    Golden.model_validate(golden)
    assert len(golden) in QUESTIONS
    counts = {name: sum(name in question["groups"] for question in golden) for name in GROUPS}
    assert all(counts[name] >= least for name, least in GROUPS.items()), counts
    assert sum(counts.values()) == len(golden)
    assert all("chat" in question["groups"] for question in golden)


def test_each_answer_is_in_its_document_and_not_in_its_question(
    golden: list[dict[str, object]], prepared: dict[str, str]
) -> None:
    """Evidence: 3 to 12 words of the one document expected, in no other, and not asked."""
    problems = []
    for question in golden:
        (ref,) = question["expected"]
        phrase = question["evidence"][ref]
        if len(phrase.split()) not in EVIDENCE_WORDS:
            problems.append(f"{question['id']}: {phrase!r} is not 3 to 12 words")
        if holds(str(question["question"]), phrase):
            problems.append(f"{question['id']}: in its question")
        found = [name for name, body in prepared.items() if holds(body, phrase)]
        if found != [ref]:
            problems.append(f"{question['id']}: in {found}, not in {ref} alone")
    assert problems == []


def test_the_conversations_keep_the_world_bible_s_rules() -> None:
    """Reserved addresses, no denied name, no Unicode dash, in every file of the archive."""
    problems = []
    for path in sorted(path for path in ARCHIVE.rglob("*") if path.is_file()):
        text = path.read_text("utf-8")
        hosts = WEB_ADDRESS.findall(text) + EMAIL.findall(text)
        problems += [f"{path.name}: {host}" for host in hosts if not host.endswith(".example")]
        problems += [f"{path.name}: {name}" for name in DENIED if re.search(rf"\b{name}\b", text)]
        problems += [f"{path.name}: a Unicode dash" for dash in DASHES if dash in text]
    assert problems == []
