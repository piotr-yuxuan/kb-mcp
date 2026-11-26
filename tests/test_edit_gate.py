"""The edit gate keeps to its reference page, ``docs/reference/edit-gate.md``.

The names to avoid, ``docs/reference/names-to-avoid.toml``, quote each word to avoid as the
concepts page or ``AGENTS.md`` states it, retire no name that the page still names, and
give each retired name a replacement that the package binds.

The gate's behaviour is tested on scratch repositories, each holding the page's example of
the names to avoid, blind to the user's home and git configuration: the script is run as
the hook runs it, an event on stdin, from outside the repository.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import subprocess
import sys
import tomllib
from typing import TYPE_CHECKING, Any

import pytest

from tests.test_code_size import written
from tests.test_concepts import PAGE, PARSER, SRC

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

# The names to avoid, beside the concepts page.
NAMES = PAGE.with_name("names-to-avoid.toml")
# The instructions for coding agents, which state words to avoid beside the page.
INSTRUCTIONS = PAGE.parents[2] / "AGENTS.md"
# An identifier within a code span, a module's file name being one.
IDENTIFIER = re.compile(r"[A-Za-z_]\w*(?:\.py\b)?")
# The script under test.
SCRIPT = PAGE.parents[2] / "scripts" / "edit_gate.py"
# The gate's reference page, and the project's settings for Claude Code, which run it.
REFERENCE = PAGE.with_name("edit-gate.md")
SETTINGS = PAGE.parents[2] / ".claude" / "settings.json"
# The names to avoid of a scratch repository: the reference page's example.
EXAMPLE_NAMES = """\
[[word]]
stated = '"Identity" is kept for persons.'
words = [["identity", "identities"], ["document", "documents", "doc", "docs"]]
repair = "say id for a document's (source, id), as in document_id; identity is kept for persons"

[[word]]
stated = 'a count of persons is never called "people"'
words = [["people"], ["count", "counts", "n", "num", "number", "total", "many"]]
repair = "say persons for a count of persons; people are a document's mentions"

[[word]]
stated = "an origin's own words to define a concept in general, \
such as Confluence's node or space tree"
words = [["space", "spaces"], ["tree", "trees"]]
allowed = ["sources/*/*"]
repair = "use the concepts' words, such as scope and document; \
an origin's own words stay in its connector's package"

[retired]
VectorStore = "VectorCache"
excerpts = "passages"
"vector_store.py" = "VectorCache"
"""
PEOPLE = tomllib.loads(EXAMPLE_NAMES)["word"][1]
# The module that a scratch repository holds at HEAD, edited by most tests.
TOOLS = "src/kb_mcp/mcp/app/tools.py"
BASE = {"kb_mcp/mcp/app/tools.py": 'class Ranking:\n    """The ordered answer to a query."""\n'}
# A module's text that each rule refuses.
REFUSED = "people_count = 0\nexcerpts = []\nspace_tree = {}\n"
# The concepts page of a scratch repository, read from its working tree.
CONCEPTS = "docs/reference/concepts.md"
# The reference page's example: a fragment of a concepts page, HEAD's other module, and the
# edit of TOOLS, which the page shows refused so.
EXAMPLE_PAGE = """\
### ranking

**In the code.** [`Ranking`](../../src/kb_mcp/mcp/app/tools.py), and the chunk that
matched, [`Matched`](../../src/kb_mcp/search/domain/search.py).
"""
SEARCH = "kb_mcp/search/domain/search.py"
EXAMPLE_HEAD = {**BASE, SEARCH: "class Matched:\n    pass\n\n\nclass RankedPassage:\n    pass\n"}
EXAMPLE_EDIT = '''\
class Ranking:
    """The ordered answer to a query."""


class RankedHit:
    people_count: int


def shown(excerpts: list[str]) -> str:
    return " ".join(excerpts)
'''
# Rule A's subject's end, its reason, and the repair that follows any nearest names.
NOWHERE = (
    "is named nowhere on the concepts page.\nWhy: each type has one home among the concepts,"
    " so that no concept and no duplicate enters unseen.\nRepair: "
)
HOME = (
    "when the plan's *Concepts* declares the concept, name the class in a **Home.** of its"
    " entry on docs/reference/concepts.md, the form that tests/test_concepts.py reads, in the"
    " same commit."
)
EXAMPLE_REPORT = (
    f"edit gate: 3 refusals in {TOOLS}, compared with HEAD.\n\n"
    f"Line 5: new class `RankedHit` {NOWHERE}reuse one of the nearest names: `Ranking` (under"
    f" ranking), `RankedPassage` (not on the page). Else, {HOME}\n\n"
    "Line 6: `people_count` holds a word to avoid.\n"
    f"Why: {PEOPLE['stated']}\nRepair: {PEOPLE['repair']}.\n\n"
    "Line 9: `excerpts` is a retired name.\nWhy: the concepts retired it.\n"
    "Repair: use `passages`.\n"
)
# A page whose links to TOOLS show two names, and HEAD's classes, such that six names are
# near `RankedHit`: by difflib's ratio, `Ranked` 0.8, `Ranking` 0.625, `RankedPassage`
# 0.545, then `HitList` and `ToolHit` 0.375, sharing "hit"; `Matched`, 0.375 too, shares
# no word, and `ranked_hits`, 0.9, begins with no capital. A word in prose is no code span.
FIVE_PAGE = """\
# Concepts

## Core concepts

### ranking

**In the code.** [`Ranking`](../../src/kb_mcp/mcp/app/tools.py), and the chunk that
matched, [`Matched`](../../src/kb_mcp/search/domain/search.py);
[`reranked`](../../src/kb_mcp/mcp/app/tools.py).

### tool

**Definition.** A RankedHit is not a concept; a tool's hits are `ranked_hits`.

**Home.** `Tool` and `HitList`.
"""
FIVE_HEAD = {
    **EXAMPLE_HEAD,
    "kb_mcp/mcp/app/hits.py": "class Ranked:\n    pass\n\n\nclass ToolHit:\n    pass\n",
}
CLOCK = "kb_mcp/kernel/clock.py"
# A class that the tests bring into TOOLS, at line 5.
RANKED_HIT = BASE["kb_mcp/mcp/app/tools.py"] + "\n\nclass RankedHit:\n    pass\n"
# The exit codes, as the reference page gives them; the tree mode's when it finds any.
CLEAN, UNCHECKED, REFUSING = 0, 1, 2
FOUND = 1


@pytest.fixture(scope="module")
def names() -> dict[str, Any]:
    """Read the names to avoid as the gate reads them, by ``tomllib``."""
    return tomllib.loads(NAMES.read_text("utf-8"))


def test_each_word_to_avoid_is_stated_on_the_concepts_page_or_in_the_instructions(
    names: dict[str, Any],
) -> None:
    """Each rule's ``stated`` is in the page or in ``AGENTS.md``, white space folded.

    So the file quotes the definitions, which the page keeps.
    """
    texts = [" ".join(path.read_text("utf-8").split()) for path in (PAGE, INSTRUCTIONS)]
    unstated = [
        rule["stated"]
        for rule in names["word"]
        if not any(" ".join(rule["stated"].split()) in text for text in texts)
    ]
    assert unstated == []


def test_no_retired_name_is_named_on_the_concepts_page(names: dict[str, Any]) -> None:
    """No retired name, nor a retired module's stem, is an identifier of the page's code spans.

    Case aside, a file name included. The page says what is true now: a name or a word that
    it still uses in a code span keeps a live sense, so the file cannot retire it in every
    sense.
    """
    named = {
        identifier.lower()
        for token in PARSER.parse(PAGE.read_text("utf-8"))
        for child in token.children or []
        if child.type == "code_inline"
        for identifier in IDENTIFIER.findall(child.content)
    }
    live = [
        name
        for name in names["retired"]
        if {name.lower(), name.removesuffix(".py").lower()} & named
    ]
    assert live == []


def test_the_concepts_page_pairs_its_backticks_plainly() -> None:
    """The page holds no fence, no span of two backticks and no escaped backtick.

    So the gate, which finds a code span by pairing backticks, reads the spans that Markdown
    reads, as the reference page says.
    """
    text = PAGE.read_text("utf-8")
    assert [mark for mark in ("``", "~~~", "\\`") if mark in text] == []


def test_each_replacement_is_bound_in_the_package(names: dict[str, Any]) -> None:
    """Each replacement is a name that a module of ``src/kb_mcp/`` binds, as the gate reads.

    A function's, a class's, an argument's, an assignment's, a loop's or a ``with``'s
    target, an attribute assigned, an import's alias (else the name that it binds), an
    exception's or a pattern's capture, a ``type`` statement's. A hidden file, such as an
    editor's lock, is no module.
    """
    bound = set()
    for module in (SRC / "kb_mcp").rglob("[!.]*.py"):
        for node in ast.walk(ast.parse(module.read_bytes(), module)):
            match node:
                case (
                    ast.FunctionDef(name=name)
                    | ast.AsyncFunctionDef(name=name)
                    | ast.ClassDef(name=name)
                    | ast.arg(arg=name)
                    | ast.Name(id=name, ctx=ast.Store())
                    | ast.Attribute(attr=name, ctx=ast.Store())
                    | ast.ExceptHandler(name=str() as name)
                    | ast.MatchAs(name=str() as name)
                    | ast.MatchStar(name=str() as name)
                    | ast.MatchMapping(rest=str() as name)
                ):
                    bound.add(name)
                case ast.alias(name=imported, asname=alias):
                    bound.add(alias or imported.partition(".")[0])
    unbound = [
        f"{retired} = {replacement}"
        for retired, replacement in names["retired"].items()
        if replacement not in bound
    ]
    assert unbound == []


def environment(repo: Path, **changed: str) -> dict[str, str]:
    """Give a run in ``repo`` a scratch home, and no global or system git setting."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(repo.parent / "home"),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CEILING_DIRECTORIES": str(repo.parent),
        "GIT_AUTHOR_NAME": "Tests",
        "GIT_AUTHOR_EMAIL": "tests@example.invalid",
        "GIT_COMMITTER_NAME": "Tests",
        "GIT_COMMITTER_EMAIL": "tests@example.invalid",
        **changed,
    }


def git(repo: Path, *arguments: str) -> None:
    """Run git in the scratch repository; a failure fails the test."""
    subprocess.run(  # noqa: S603 git found on PATH by design, arguments built by this test
        ["/usr/bin/env", "git", *arguments],
        cwd=repo,
        env=environment(repo),
        capture_output=True,
        check=True,
        timeout=60,
    )


def repository(tmp_path: Path, files: Mapping[str, str], names: str | None = EXAMPLE_NAMES) -> Path:
    """Make a repository whose HEAD holds ``files`` under ``src`` and the names, if any."""
    repo = tmp_path / "repo"
    (tmp_path / "home").mkdir()
    written(repo, files)
    if names is not None:
        (repo / "docs/reference").mkdir(parents=True)
        (repo / "docs/reference/names-to-avoid.toml").write_text(names, "utf-8")
    git(repo, "init", "--quiet")
    git(repo, "add", ".")
    git(repo, "commit", "--quiet", "--message", "The base")
    return repo


def edited(path: Path) -> str:
    """Claude Code's event after an Edit of ``path``, as JSON."""
    edit = {"file_path": str(path), "old_string": "", "new_string": ""}
    return json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": edit})


def gated(
    repo: Path,
    stdin: str,
    *arguments: str,
    script: Path = SCRIPT,
    cwd: Path | None = None,
    **changed: str,
) -> subprocess.CompletedProcess[str]:
    """Run ``script`` on ``stdin`` as the hook does, from outside ``repo`` but for ``cwd``."""
    return subprocess.run(  # noqa: S603 this interpreter, on the script under test
        [sys.executable, "-I", str(script), *arguments],
        input=stdin,
        cwd=cwd or repo.parent,
        env=environment(repo, **changed),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def refusal(path: str, paragraph: str) -> str:
    """Word the report of one refusal in the module at ``path`` as the reference page does."""
    return f"edit gate: 1 refusal in {path}, compared with HEAD.\n\n{paragraph}\n"


@pytest.mark.parametrize(
    ("module", "source", "name", "line"),
    [
        pytest.param(
            TOOLS, "def people_count() -> int:\n    return 0\n", "people_count", 1, id="def"
        ),
        pytest.param(TOOLS, "class PeopleCount:\n    pass\n", "PeopleCount", 1, id="class"),
        pytest.param(
            TOOLS,
            "def shown(people_count: int) -> int:\n    return 0\n",
            "people_count",
            1,
            id="arg",
        ),
        pytest.param(TOOLS, "x = 0\npeople_count = x\n", "people_count", 2, id="assignment"),
        pytest.param(TOOLS, "people_count: int\n", "people_count", 1, id="annotation"),
        pytest.param(TOOLS, "for people_count in []:\n    pass\n", "people_count", 1, id="loop"),
        pytest.param(
            TOOLS, "with open(__file__) as people_count:\n    pass\n", "people_count", 1, id="with"
        ),
        pytest.param(
            TOOLS,
            "class Ranking:\n    def __init__(self) -> None:\n        self.people_count = 0\n",
            "people_count",
            3,
            id="attribute",
        ),
        pytest.param(TOOLS, "import json as people_count\n", "people_count", 1, id="alias"),
        pytest.param(TOOLS, "from json import people_count\n", "people_count", 1, id="import"),
        pytest.param(
            TOOLS,
            "try:\n    pass\nexcept OSError as people_count:\n    pass\n",
            "people_count",
            3,
            id="exception",
        ),
        pytest.param(
            TOOLS,
            "match 0:\n    case people_count:\n        pass\n",
            "people_count",
            2,
            id="capture",
        ),
        pytest.param(
            TOOLS,
            "match []:\n    case [*people_count]:\n        pass\n",
            "people_count",
            2,
            id="star",
        ),
        pytest.param(
            TOOLS,
            "match {}:\n    case {**people_count}:\n        pass\n",
            "people_count",
            2,
            id="rest",
        ),
        pytest.param(TOOLS, "type PeopleCount = int\n", "PeopleCount", 1, id="type"),
        pytest.param(
            "src/kb_mcp/mcp/app/people_count.py", '"""Who."""\n', "people_count", 1, id="stem"
        ),
        pytest.param(
            "src/kb_mcp/mcp/people_count/__init__.py",
            '"""Who."""\n',
            "people_count",
            1,
            id="package",
        ),
        pytest.param(TOOLS, "peopleCount = 0\n", "peopleCount", 1, id="camel case"),
        pytest.param(TOOLS, "PEOPLE_COUNT = 0\n", "PEOPLE_COUNT", 1, id="capitals"),
        pytest.param(TOOLS, "NPeople = 0\n", "NPeople", 1, id="run of capitals"),
    ],
)
def test_a_new_name_holding_a_word_to_avoid_is_refused(
    tmp_path: Path, module: str, source: str, name: str, line: int
) -> None:
    """Each form of binding brings in a name; one whose words hold each group is refused.

    The refusal gives its line, the rule's ``stated`` sentence as its reason and the rule's
    ``repair``, under a header naming the module and HEAD.
    """
    repo = repository(tmp_path, BASE)
    written(repo, {module.removeprefix("src/"): source})
    gate = gated(repo, edited(repo / module))
    paragraph = (
        f"Line {line}: `{name}` holds a word to avoid.\n"
        f"Why: {PEOPLE['stated']}\nRepair: {PEOPLE['repair']}."
    )
    assert (gate.returncode, gate.stderr) == (REFUSING, refusal(module, paragraph))


@pytest.mark.parametrize(
    ("module", "returncode"),
    [
        ("src/kb_mcp/sources/atlassian/fetch.py", CLEAN),
        ("src/kb_mcp/sources/atlassian/pages/fetch.py", CLEAN),
        ("src/kb_mcp/sources/fetch.py", REFUSING),
        (TOOLS, REFUSING),
    ],
)
def test_a_word_to_avoid_passes_where_its_rule_allows_it(
    tmp_path: Path, module: str, returncode: int
) -> None:
    """``sources/*/*`` allows a connector's words in its package at any depth, nowhere else."""
    repo = repository(tmp_path, BASE)
    (repo / module).parent.mkdir(parents=True, exist_ok=True)
    (repo / module).write_text("space_tree = {}\n", "utf-8")
    gate = gated(repo, edited(repo / module))
    assert gate.returncode == returncode
    assert ("`space_tree` holds a word to avoid." in gate.stderr) == (returncode == REFUSING)


@pytest.mark.parametrize(
    ("source", "name", "line"),
    [
        pytest.param("excerpts = []\n", "excerpts", 1, id="top level"),
        pytest.param("class VectorStore:\n    pass\n", "VectorStore", 1, id="class"),
        pytest.param(
            "class Ranking:\n    def excerpts(self) -> list[str]:\n        return []\n",
            "excerpts",
            2,
            id="method",
        ),
        pytest.param(
            "def shown() -> str:\n    excerpts = ['a']\n    return excerpts[0]\n",
            "excerpts",
            2,
            id="local",
        ),
    ],
)
def test_a_retired_name_bound_again_is_refused_with_its_replacement(
    tmp_path: Path, source: str, name: str, line: int
) -> None:
    """A retired name is refused wherever the module binds it, its replacement the repair."""
    repo = repository(tmp_path, BASE)
    (repo / TOOLS).write_text(source, "utf-8")
    gate = gated(repo, edited(repo / TOOLS))
    replacement = tomllib.loads(EXAMPLE_NAMES)["retired"][name]
    paragraph = (
        f"Line {line}: `{name}` is a retired name.\n"
        f"Why: the concepts retired it.\nRepair: use `{replacement}`."
    )
    assert (gate.returncode, gate.stderr) == (REFUSING, refusal(TOOLS, paragraph))


@pytest.mark.parametrize(
    "module", ["src/kb_mcp/search/vector_store.py", "src/kb_mcp/search/vector_store/__init__.py"]
)
def test_a_new_module_of_a_retired_name_is_refused(tmp_path: Path, module: str) -> None:
    """A new module whose file name is retired is refused at line 1, its code to go elsewhere.

    A package is named by its folder, so the retired module never comes back as one.
    """
    repo = repository(tmp_path, BASE)
    written(repo, {module.removeprefix("src/"): '"""Where the vectors are."""\n'})
    gate = gated(repo, edited(repo / module))
    paragraph = (
        "Line 1: `vector_store.py` is a retired name.\nWhy: the concepts retired it.\n"
        "Repair: put its code in the module that defines `VectorCache`."
    )
    assert (gate.returncode, gate.stderr) == (REFUSING, refusal(module, paragraph))


def test_what_head_already_holds_is_never_refused(tmp_path: Path) -> None:
    """Names that HEAD's version binds, bound again elsewhere, and a module at HEAD, pass."""
    held = "people_count = 0\nexcerpts = []\n\n\nclass VectorStore:\n    pass\n"
    repo = repository(tmp_path, {"kb_mcp/search/vector_store.py": held})
    written(
        repo,
        {
            "kb_mcp/search/vector_store.py": held
            + "\n\ndef shown() -> list[str]:\n    excerpts = ['a']\n"
            "    people_count = len(excerpts)\n    return excerpts * people_count\n"
        },
    )
    gate = gated(repo, edited(repo / "src/kb_mcp/search/vector_store.py"))
    assert (gate.returncode, gate.stderr) == (CLEAN, "")


@pytest.mark.parametrize(
    ("tool", "given"),
    [
        ("Edit", {"old_string": "", "new_string": "clean = 1\n"}),
        ("Write", {"content": "clean = 1\n"}),
        ("MultiEdit", {"edits": [{"old_string": "", "new_string": "clean = 1\n"}]}),
    ],
)
def test_each_edit_tool_is_read_by_its_file_path(
    tmp_path: Path, tool: str, given: dict[str, object]
) -> None:
    """The gate reads the file that ``tool_input.file_path`` names, never the tool's text."""
    repo = repository(tmp_path, BASE)
    (repo / TOOLS).write_text("excerpts = []\n", "utf-8")
    event = {"tool_name": tool, "tool_input": {"file_path": str(repo / TOOLS), **given}}
    gate = gated(repo, json.dumps(event))
    assert gate.returncode == REFUSING
    assert "Line 1: `excerpts` is a retired name." in gate.stderr


def test_a_report_shows_ten_refusals_then_how_many_more(tmp_path: Path) -> None:
    """Past ten refusals, the report shows the first ten, then a line saying how many more."""
    repo = repository(tmp_path, BASE)
    (repo / TOOLS).write_text("".join(f"people_count_{n} = 0\n" for n in range(1, 13)), "utf-8")
    gate = gated(repo, edited(repo / TOOLS))
    shown = [
        f"Line {n}: `people_count_{n}` holds a word to avoid.\n"
        f"Why: {PEOPLE['stated']}\nRepair: {PEOPLE['repair']}."
        for n in range(1, 11)
    ]
    header = f"edit gate: 12 refusals in {TOOLS}, compared with HEAD."
    report = [header, *shown, "And 2 more, shown once these are mended."]
    assert (gate.returncode, gate.stderr) == (REFUSING, "\n\n".join(report) + "\n")


def test_a_relative_file_path_is_read_from_the_working_directory(tmp_path: Path) -> None:
    """A ``file_path`` that is not absolute is taken from the directory that the hook runs in."""
    repo = repository(tmp_path, BASE)
    (repo / TOOLS).write_text("excerpts = []\n", "utf-8")
    gate = gated(repo, json.dumps({"tool_input": {"file_path": TOOLS}}), cwd=repo)
    assert gate.returncode == REFUSING
    assert "Line 1: `excerpts` is a retired name." in gate.stderr


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_tools.py",
        "docs/reference/tools.md",
        "src/other/tools.py",
        "src/kb_mcp_more/tools.py",
        "src/kb_mcp/notes.txt",
    ],
)
def test_edits_outside_the_package_are_never_checked(tmp_path: Path, path: str) -> None:
    """An edit of a file other than a module of ``src/kb_mcp/`` exits 0 at once, silent."""
    repo = repository(tmp_path, BASE)
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(REFUSED, "utf-8")
    gate = gated(repo, edited(repo / path))
    assert (gate.returncode, gate.stderr) == (CLEAN, "")


def test_a_repository_without_the_names_to_avoid_is_not_checked(tmp_path: Path) -> None:
    """A root that holds no ``docs/reference/names-to-avoid.toml`` is not the gate's."""
    repo = repository(tmp_path, BASE, names=None)
    (repo / TOOLS).write_text(REFUSED, "utf-8")
    gate = gated(repo, edited(repo / TOOLS))
    assert (gate.returncode, gate.stderr) == (CLEAN, "")


@pytest.mark.parametrize(
    ("files", "stdin", "changed", "line"),
    [
        pytest.param(
            {},
            lambda _: "not JSON",
            {},
            "stdin is not JSON: Expecting value: line 1 column 1 (char 0); run the hook by hand"
            " with an event, as docs/reference/edit-gate.md shows",
            id="not JSON",
        ),
        pytest.param(
            {},
            lambda _: '{"tool_name": "Edit", "tool_input": {}}',
            {},
            "the event holds no string at tool_input.file_path; run the hook by hand with an"
            " event, as docs/reference/edit-gate.md shows",
            id="no file_path",
        ),
        pytest.param(
            {},
            lambda repo: edited(repo / "src/kb_mcp/mcp/app/gone.py"),
            {},
            "cannot read src/kb_mcp/mcp/app/gone.py: No such file or directory; the gate checks"
            " it at its next edit",
            id="unreadable",
        ),
        pytest.param(
            {TOOLS: "class Broken\n    pass\n"},
            lambda repo: edited(repo / TOOLS),
            {},
            f"{TOOLS} does not parse at line 1: *; the gate checks it once it parses",
            id="no parse",
        ),
        pytest.param(
            {"docs/reference/names-to-avoid.toml": "[retired]\nDocument\n"},
            lambda repo: edited(repo / TOOLS),
            {},
            "docs/reference/names-to-avoid.toml does not parse: * (at line 2, column 9); mend it",
            id="names no parse",
        ),
        *(
            pytest.param(
                {"docs/reference/names-to-avoid.toml": EXAMPLE_NAMES.replace(*change)},
                lambda repo: edited(repo / TOOLS),
                {},
                f"docs/reference/names-to-avoid.toml's [[word]] table {at} is missing or lacks"
                " stated, repair, words as lists of single words in lower case, or allowed as a"
                " list; mend it as docs/reference/edit-gate.md shows",
                id=what,
            )
            for what, at, change in [
                ("words flat", 2, (json.dumps(PEOPLE["words"]), '["people", "count"]')),
                ("words in capitals", 1, ('"identity", "identities"', '"Identity"')),
                ("words with an underscore", 1, ('"identity", "identities"', '"head_count"')),
                ("an empty group", 1, ('["identity", "identities"]', "[]")),
                ("allowed a string", 3, ('["sources/*/*"]', '"sources/*/*"')),
                ("no repair", 1, ('repair = "say id', 'reapir = "say id')),
                ("no word", 1, ("[[word]]", "[[words]]")),
            ]
        ),
        pytest.param(
            {"docs/reference/names-to-avoid.toml": EXAMPLE_NAMES.replace("[retired]", "[retire]")},
            lambda repo: edited(repo / TOOLS),
            {},
            "docs/reference/names-to-avoid.toml's [retired] is no table of names to names; mend"
            " it as docs/reference/edit-gate.md shows",
            id="no retired",
        ),
        pytest.param(
            {
                "docs/reference/names-to-avoid.toml": EXAMPLE_NAMES.replace(
                    '"passages"', '["passages"]'
                )
            },
            lambda repo: edited(repo / TOOLS),
            {},
            "docs/reference/names-to-avoid.toml's [retired] is no table of names to names; mend"
            " it as docs/reference/edit-gate.md shows",
            id="a retired name to a list",
        ),
        pytest.param(
            {},
            lambda repo: edited(repo / TOOLS),
            {"PATH": "/nonexistent"},
            "git is not on PATH; install it",
            id="no git",
        ),
        pytest.param(
            {},
            lambda repo: edited(repo / TOOLS),
            {"GIT_DIR": "/nonexistent"},
            f"git show HEAD:{TOOLS} failed: fatal: not a git repository*; run it in {{root}} to"
            " see why",
            id="git fails",
        ),
    ],
)
def test_an_internal_error_says_so_and_never_blocks(
    tmp_path: Path,
    files: dict[str, str],
    stdin: Callable[[Path], str],
    changed: dict[str, str],
    line: str,
) -> None:
    """The gate that cannot check exits 1, never 2, with one line: what, the value, what next.

    Each line is the reference page's, a ``*`` standing for the error that Python or git
    words; ``{root}`` is the repository's root.
    """
    repo = repository(tmp_path, BASE)
    for path, text in files.items():
        (repo / path).write_text(text, "utf-8")
    gate = gated(repo, stdin(repo), **changed)
    expected = f"edit gate: not checked: {line}\n".replace("{root}", str(repo)).replace("[", "[[]")
    assert gate.returncode == UNCHECKED
    assert fnmatch.fnmatchcase(gate.stderr, expected), gate.stderr


@pytest.mark.parametrize(
    ("page", "files", "edit", "report"),
    [
        pytest.param(
            EXAMPLE_PAGE,
            EXAMPLE_HEAD,
            {"kb_mcp/mcp/app/tools.py": EXAMPLE_EDIT},
            EXAMPLE_REPORT,
            id="the page's example",
        ),
        pytest.param(
            FIVE_PAGE,
            FIVE_HEAD,
            {"kb_mcp/mcp/app/tools.py": RANKED_HIT},
            refusal(
                TOOLS,
                f"Line 5: new class `RankedHit` {NOWHERE}reuse one of the nearest names:"
                " `Ranking` (under ranking), `reranked` (under ranking), `Ranked` (not on the"
                " page), `RankedPassage` (not on the page), `HitList` (under tool)."
                f" Else, {HOME}",
            ),
            id="at most five",
        ),
        pytest.param(
            EXAMPLE_PAGE,
            {**BASE, CLOCK: "class Clock:\n    pass\n"},
            {CLOCK: "class Clock:\n    class Tick:\n        pass\n"},
            refusal(f"src/{CLOCK}", f"Line 2: new class `Tick` {NOWHERE}{HOME}"),
            id="nested, none near",
        ),
        pytest.param(
            EXAMPLE_PAGE,
            {"kb_mcp/mcp/app/tools.py": BASE["kb_mcp/mcp/app/tools.py"] + "RankedHit = tuple\n"},
            {"kb_mcp/mcp/app/tools.py": RANKED_HIT},
            refusal(
                TOOLS,
                f"Line 5: new class `RankedHit` {NOWHERE}reuse one of the nearest names:"
                f" `Ranking` (under ranking). Else, {HOME}",
            ),
            id="bound otherwise at HEAD",
        ),
        pytest.param(
            "### ranking\n\n**In the code.** [`Ranking`](../../src/kb_mcp/mcp/app/tools.py#L1)"
            " and [`shown`](../../src/kb_mcp/mcp/app/tools.py#shown).\n",
            BASE,
            {"kb_mcp/mcp/app/tools.py": RANKED_HIT},
            refusal(
                TOOLS,
                f"Line 5: new class `RankedHit` {NOWHERE}reuse one of the nearest names:"
                f" `Ranking` (under ranking), `shown` (under ranking). Else, {HOME}",
            ),
            id="links with anchors",
        ),
    ],
)
def test_a_new_class_not_on_the_page_is_refused_with_its_nearest_names(
    tmp_path: Path, page: str, files: dict[str, str], edit: dict[str, str], report: str
) -> None:
    """A new class that no code span of the page names is refused, with its nearest names.

    The names that the page's links to the module show come first, in the page's order;
    then the page's names beginning with a capital and HEAD's classes that share a word
    with the class or that difflib puts at 0.6 or more, closest first, ties by name; at
    most five, each with the page's heading under which it first appears, or "not on the
    page". With none, the repair asks at once for a **Home.**. A class is new though HEAD's
    version of the module bound its name otherwise, since no module defined it.
    """
    repo = repository(tmp_path, files)
    (repo / CONCEPTS).write_text(page, "utf-8")
    (module,) = edit
    gate = gated(repo, edited(written(repo, edit) / module))
    assert (gate.returncode, gate.stderr) == (REFUSING, report)


@pytest.mark.parametrize(
    "page",
    [
        pytest.param("### ranking\n\n**Home.** `SearchMode` and `RankedHit`.\n", id="Home"),
        pytest.param(
            "### ranking\n\n**In the code.** [`Ranking`](../../src/kb_mcp/mcp/app/tools.py)"
            " and its hits, [`RankedHit`](../../src/kb_mcp/mcp/app/tools.py).\n",
            id="In the code",
        ),
        pytest.param(
            "## Mechanics\n\n| Role | Home | Why |\n|---|---|---|\n"
            "| utility | `Record` and `RankedHit` | the base of every record |\n",
            id="Mechanics",
        ),
        pytest.param(
            "## Kept apart\n\n- `Ranking` and `RankedHit`: the one orders documents; the\n"
            "  other holds one of them.\n",
            id="Kept apart",
        ),
    ],
)
def test_a_class_named_anywhere_on_the_page_passes(tmp_path: Path, page: str) -> None:
    """A new class that any code span of the page holds as an identifier passes.

    The page is read from the working tree, so that a page edited a moment ago counts.
    """
    repo = repository(tmp_path, BASE)
    (repo / CONCEPTS).write_text(page, "utf-8")
    (repo / TOOLS).write_text(RANKED_HIT, "utf-8")
    gate = gated(repo, edited(repo / TOOLS))
    assert (gate.returncode, gate.stderr) == (CLEAN, "")


@pytest.mark.parametrize(
    ("held", "config"),
    [
        pytest.param(EXAMPLE_HEAD[SEARCH], (), id="top level"),
        pytest.param("class Matched:\n    class RankedPassage:\n        pass\n", (), id="nested"),
        pytest.param(EXAMPLE_HEAD[SEARCH], ("color.grep", "always"), id="under colours"),
    ],
)
def test_a_class_that_head_defines_elsewhere_is_not_new(
    tmp_path: Path, held: str, config: tuple[str, ...]
) -> None:
    """A class that another module defines at HEAD, moved into the edited one, is no new class.

    So it is whatever the colours that the repository's git configuration asks for.
    """
    repo = repository(tmp_path, {**BASE, SEARCH: held})
    if config:
        git(repo, "config", *config)
    (repo / CONCEPTS).write_text(EXAMPLE_PAGE, "utf-8")
    written(repo, {SEARCH: "class Matched:\n    pass\n"})
    (repo / TOOLS).write_text(
        BASE["kb_mcp/mcp/app/tools.py"] + "\n\nclass RankedPassage:\n    pass\n", "utf-8"
    )
    gate = gated(repo, edited(repo / TOOLS))
    assert (gate.returncode, gate.stderr) == (CLEAN, "")


def test_the_tree_mode_finds_words_to_avoid_and_retired_names(tmp_path: Path) -> None:
    """``--tree`` applies rules B and C to every module of its own repository's package.

    Every name counts as new, though HEAD holds it, a module's stem and file name among
    them; each finding is the message's paragraph opening with ``<path>:<line>: ``, on
    stderr, with no heading line; exit 1. A word that its rule allows passes, and rule A,
    which needs a base, is the hook's alone. A hidden file, such as an editor's dangling
    lock, is no module. A copy of the script is run, so that its repository is the scratch
    one.
    """
    repo = repository(
        tmp_path,
        {
            "kb_mcp/mcp/app/tools.py": RANKED_HIT,
            "kb_mcp/search/space_tree.py": '"""Where the scopes are."""\n',
            "kb_mcp/search/vector_store.py": "people_count = 0\n\n\ndef shown() -> list[str]:\n"
            "    excerpts = []\n    return excerpts\n",
            "kb_mcp/sources/atlassian/fetch.py": "space_tree = {}\n",
        },
    )
    (repo / CONCEPTS).write_text(EXAMPLE_PAGE, "utf-8")
    (repo / "src/kb_mcp/search/.#vector_store.py").symlink_to("tests@example.invalid.1:1")
    copy = repo / "scripts" / "edit_gate.py"
    copy.parent.mkdir()
    copy.write_bytes(SCRIPT.read_bytes())
    gate = gated(repo, "", "--tree", script=copy)
    space = tomllib.loads(EXAMPLE_NAMES)["word"][2]
    retired = "is a retired name.\nWhy: the concepts retired it.\nRepair:"
    findings = [
        (
            "src/kb_mcp/search/space_tree.py:1: `space_tree` holds a word to avoid.\n"
            f"Why: {space['stated']}\nRepair: {space['repair']}."
        ),
        (
            "src/kb_mcp/search/vector_store.py:1: `people_count` holds a word to avoid.\n"
            f"Why: {PEOPLE['stated']}\nRepair: {PEOPLE['repair']}."
        ),
        (
            f"src/kb_mcp/search/vector_store.py:1: `vector_store.py` {retired} put its code in"
            " the module that defines `VectorCache`."
        ),
        f"src/kb_mcp/search/vector_store.py:5: `excerpts` {retired} use `passages`.",
    ]
    assert (gate.returncode, gate.stderr) == (FOUND, "\n\n".join(findings) + "\n")


def test_the_package_holds_no_word_to_avoid_nor_retired_name(tmp_path: Path) -> None:
    """The real script's tree mode finds nothing in the repository's package, so CI holds it.

    It is run from a scratch folder: its repository is its own, never the working directory.
    """
    gate = gated(tmp_path / "repo", "", "--tree")
    assert (gate.returncode, gate.stderr) == (CLEAN, "")


@pytest.fixture(scope="module")
def gate_hooks() -> list[tuple[str, dict[str, Any]]]:
    """Each hook after a tool that the project's settings declare to run the gate, by matcher."""
    settings = json.loads(SETTINGS.read_text("utf-8"))
    return [
        (entry.get("matcher", ""), hook)
        for entry in settings["hooks"]["PostToolUse"]
        for hook in entry["hooks"]
        if "scripts/edit_gate.py" in hook.get("command", "")
    ]


def test_the_project_settings_run_the_gate_after_each_edit(
    gate_hooks: list[tuple[str, dict[str, Any]]],
) -> None:
    """One ``PostToolUse`` hook runs the gate after each Edit, Write or MultiEdit, in bounded time.

    As the reference page says: the matcher ``Edit|Write|MultiEdit``, a command hook whose
    command is the page's block of shell, a timeout of 15 seconds and its status message.
    """
    (command,) = (
        token.content.removesuffix("\n")
        for token in PARSER.parse(REFERENCE.read_text("utf-8"))
        if token.type == "fence" and token.info == "sh"
    )
    hook = {
        "type": "command",
        "command": command,
        "timeout": 15,
        "statusMessage": "Checking the edit against the concepts",
    }
    assert gate_hooks == [("Edit|Write|MultiEdit", hook)]


def declared(command: str, project: Path, stdin: str) -> subprocess.CompletedProcess[str]:
    """Run the settings' command by the shell, as Claude Code does, for ``project``."""
    return subprocess.run(  # noqa: S603 the shell on the settings' command, as Claude Code runs it
        ["/usr/bin/env", "sh", "-c", command],
        input=stdin,
        cwd=project.parent,
        env=environment(project, CLAUDE_PROJECT_DIR=str(project)),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_the_settings_command_hands_a_refusal_to_the_agent(
    tmp_path: Path, gate_hooks: list[tuple[str, dict[str, Any]]]
) -> None:
    """In a synced project, the declared command runs the gate: exit 2, the report on stderr.

    The project's ``.venv/bin/python`` is this interpreter, its script the one under test.
    """
    ((_, hook),) = gate_hooks
    repo = repository(tmp_path, BASE)
    (repo / TOOLS).write_text("excerpts = []\n", "utf-8")
    project = tmp_path / "project"
    (project / ".venv" / "bin").mkdir(parents=True)
    (project / ".venv" / "bin" / "python").symlink_to(sys.executable)
    (project / "scripts").mkdir()
    (project / "scripts" / "edit_gate.py").symlink_to(SCRIPT)
    run = declared(hook["command"], project, edited(repo / TOOLS))
    paragraph = (
        "Line 1: `excerpts` is a retired name.\nWhy: the concepts retired it.\n"
        "Repair: use `passages`."
    )
    assert (run.returncode, run.stderr) == (REFUSING, refusal(TOOLS, paragraph))


def test_the_settings_command_fails_open_without_a_venv(
    tmp_path: Path, gate_hooks: list[tuple[str, dict[str, Any]]]
) -> None:
    """The declared command, in a project without ``.venv``, exits 1, never 2, and says why.

    So a checkout not yet synced never hands the agent a refusal; the line is the reference
    page's, the project's folder in place of ``/work/kb``.
    """
    ((_, hook),) = gate_hooks
    project = tmp_path / "project"
    project.mkdir()
    run = declared(hook["command"], project, edited(project / TOOLS))
    line = (
        "edit gate: not checked: no .venv/bin/python or scripts/edit_gate.py in"
        f" {project}; run uv sync there\n"
    )
    assert (run.returncode, run.stderr) == (UNCHECKED, line)
