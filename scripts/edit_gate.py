#!/usr/bin/env python3
"""The edit gate: refuse the new names of an edit under src/kb_mcp/ that the concepts rule out.

Claude Code runs it after each Edit, Write or MultiEdit, the event as JSON on stdin; it
compares the edited module with its version at HEAD. Exit 0: nothing refused, or not the
gate's file; 2: refused, the report on stderr; 1: not checked, one line on stderr saying why.
With --tree, it applies rules B and C to every module of the package, every name new: exit 0
when it finds none, 1 when it finds some. The contract is docs/reference/edit-gate.md.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import posixpath
import re
import subprocess
import sys
import tomllib
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

# The names to avoid and the concepts page, under the repository's root.
NAMES = "docs/reference/names-to-avoid.toml"
CONCEPTS = "docs/reference/concepts.md"
# The gate's reference page; what to do when the event cannot be read.
REFERENCE = "docs/reference/edit-gate.md"
BY_HAND = f"run the hook by hand with an event, as {REFERENCE} shows"
# A name's words: a run of capitals ends before the capital that begins the next word.
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
# Git's line, under LC_ALL=C, when HEAD lacks the path that `git show` asks for.
MISSING = re.compile(r"fatal: path '.*' (?:does not exist|exists on disk, but not) in 'HEAD'")
# The page's headings, its code spans, which may cross lines, its links, as (text, target),
# and an identifier within a code span, a module's file name being one.
HEADING = re.compile(r"^#{1,6} +(.+?) *$", re.MULTILINE)
SPAN = re.compile(r"`([^`]+)`")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
IDENTIFIER = re.compile(r"[A-Za-z_]\w*(?:\.py\b)?")
# The lines of HEAD's classes, nested ones too, for git grep; a class's name in one.
CLASS_LINE = "^[[:space:]]*class[[:space:]]"
CLASS = re.compile(r"\bclass\s+(\w+)")
# What follows the subject of rules A, B and C, with rule A's and C's reasons; rule A's last
# repair.
NOWHERE = (
    "is named nowhere on the concepts page.\nWhy: each type has one home among the concepts,"
    " so that no concept and no duplicate enters unseen."
)
HOME = (
    "when the plan's *Concepts* declares the concept, name the class in a **Home.** of its"
    f" entry on {CONCEPTS}, the form that tests/test_concepts.py reads, in the same commit."
)
HELD = "holds a word to avoid."
RETIRED = "is a retired name.\nWhy: the concepts retired it."
# The refusals that one report shows; rule A's nearest names, and the least ratio of a
# similar one; how long git may take, in seconds; env's status when it finds no git on PATH.
SHOWN = 10
NEAREST = 5
SIMILAR = 0.6
GIT_SECONDS = 5
NOT_FOUND = 127


class NotCheckedError(Exception):
    """The gate could not check: what was wrong, the value and what to do next."""


def git(root: Path, *arguments: str) -> bytes | None:
    """Give what git prints in root, or None when HEAD lacks the path asked for."""
    try:
        done = subprocess.run(  # noqa: S603 git found on PATH by design, arguments built here
            ["/usr/bin/env", "git", *arguments],
            cwd=root,
            env={**os.environ, "LC_ALL": "C"},
            capture_output=True,
            timeout=GIT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        reason = f"timed out after {GIT_SECONDS} s"
    else:
        reason = done.stderr.decode("utf-8", "replace").partition("\n")[0]
        # git grep exits 1, saying nothing, when no line matches.
        if done.returncode == 0 or (done.returncode == 1 and not done.stderr):
            return done.stdout
        if done.returncode == NOT_FOUND:
            message = "git is not on PATH; install it"
            raise NotCheckedError(message)
        if MISSING.fullmatch(reason):
            return None
    message = f"{' '.join(['git', *arguments])} failed: {reason}; run it in {root} to see why"
    raise NotCheckedError(message)


def words_of(name: str) -> set[str]:
    """Give a name's words: its parts split at underscores and changes of case, lower-cased."""
    return {word.lower() for word in WORD.findall(name)}


def bindings(source: bytes, label: str) -> tuple[dict[str, int], set[str]]:
    """Give each name that a module binds, in the reference page's forms, at its first line.

    And the names of the classes that it defines, nested ones too.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        message = (
            f"{label} does not parse at line {error.lineno}: {error.msg};"
            " the gate checks it once it parses"
        )
        raise NotCheckedError(message) from None
    found: dict[str, int] = {}
    classes = set()
    for node in ast.walk(tree):
        match node:
            case ast.ClassDef(name=name):
                classes.add(name)
            case (
                ast.FunctionDef(name=name)
                | ast.AsyncFunctionDef(name=name)
                | ast.arg(arg=name)
                | ast.Name(id=name, ctx=ast.Store())
                | ast.Attribute(attr=name, ctx=ast.Store())
                | ast.ExceptHandler(name=str() as name)
                | ast.MatchAs(name=str() as name)
                | ast.MatchStar(name=str() as name)
                | ast.MatchMapping(rest=str() as name)
            ):
                pass
            case ast.alias(name=imported, asname=alias):
                name = alias or imported.partition(".")[0]
            case _:
                continue
        found[name] = min(found.get(name, node.lineno), node.lineno)
    return found, classes


def names_to_avoid(root: Path) -> dict[str, Any]:
    """Give the names to avoid under root, as tomllib reads them, once their shape is checked."""
    try:
        names = tomllib.loads((root / NAMES).read_text("utf-8"))
    except tomllib.TOMLDecodeError as error:
        message = f"{NAMES} does not parse: {error}; mend it"
        raise NotCheckedError(message) from None
    retired = names.get("retired")
    if not isinstance(retired, dict) or not all(isinstance(each, str) for each in retired.values()):
        message = f"{NAMES} holds no [retired] table of names; mend it as {REFERENCE} shows"
        raise NotCheckedError(message)
    for at, rule in enumerate(names.get("word") or [None], 1):
        match rule:
            case {"stated": str(), "words": [_, *_] as groups, "repair": str()} if all(
                isinstance(each, list) and all(isinstance(word, str) for word in each)
                for each in [*groups, rule.get("allowed", [])]
            ) and all(group and all(map(str.islower, group)) for group in groups):
                continue
        message = (
            f"{NAMES}'s [[word]] table {at} lacks stated, repair, words as lists of lower-case"
            f" words, or allowed as a list; mend it as {REFERENCE} shows"
        )
        raise NotCheckedError(message)
    return names


def unnamed(
    page: str, relative: str, fresh: dict[str, int], defined: set[str]
) -> list[tuple[int, str, str]]:
    """Give rule A's refusals of the new classes, `fresh` with their lines, as (line, rule, text).

    A class that HEAD's classes, `defined`, or a code span of the page hold passes; the
    nearest names begin with those of the page's links to the module at `relative`.
    """
    parts = HEADING.split(page)
    under: dict[str, str] = {}
    for heading, text in zip(["", *parts[1::2]], parts[::2], strict=True):
        spans = " ".join(SPAN.findall(f"{heading}\n{text}"))
        under = dict.fromkeys(IDENTIFIER.findall(spans), heading) | under
    linked = [
        name
        for label, target in LINK.findall(page)
        if posixpath.normpath(posixpath.join(posixpath.dirname(CONCEPTS), target)) == relative
        for name in IDENTIFIER.findall(" ".join(SPAN.findall(label)))
    ]
    near = {name for name in under if name[:1].isupper()} | defined
    found = []
    for name, line in fresh.items():
        if name in under or name in defined:
            continue
        words = words_of(name)
        ratio = {each: SequenceMatcher(None, name.lower(), each.lower()).ratio() for each in near}
        similar = [each for each in near if ratio[each] >= SIMILAR or words & words_of(each)]
        similar.sort(key=lambda each: (-ratio[each], each))
        nearest = [
            f"`{each}` ({f'under {under[each]}' if each in under else 'not on the page'})"
            for each in dict.fromkeys(linked + similar)
        ][:NEAREST]
        reuse = f"reuse one of the nearest names: {', '.join(nearest)}. Else, " if nearest else ""
        found.append((line, "A", f"new class `{name}` {NOWHERE}\nRepair: {reuse}{HOME}"))
    return found


def refusals(
    names: dict[str, Any], inner: str, new: dict[str, int], *, new_module: bool
) -> list[tuple[int, str, str]]:
    """Give rules B and C's refusals of a module's new names as (line, rule, text), in order.

    `inner` is the module's path under src/kb_mcp/; a new module's stem and file name are
    new names at line 1.
    """
    retired = names["retired"]
    file_name = inner.rpartition("/")[2]
    found = []
    if new_module:
        new = {**new, file_name.removesuffix(".py"): 1}
    if new_module and file_name in retired:
        moved = f"put its code in the module that defines `{retired[file_name]}`"
        found.append((1, "C", f"`{file_name}` {RETIRED}\nRepair: {moved}."))
    for name, line in new.items():
        words = words_of(name)
        found += [
            (line, "B", f"`{name}` {HELD}\nWhy: {rule['stated']}\nRepair: {rule['repair']}.")
            for rule in names["word"]
            if all(words.intersection(group) for group in rule["words"])
            and not any(fnmatch.fnmatchcase(inner, each) for each in rule.get("allowed", []))
        ]
        if name in retired:
            found.append((line, "C", f"`{name}` {RETIRED}\nRepair: use `{retired[name]}`."))
    return sorted(found)


def hook(event: bytes) -> int:
    """Check the module that a PostToolUse event names against HEAD; give the exit code."""
    try:
        parsed = json.loads(event)
    except ValueError as error:
        message = f"stdin is not JSON: {error}; {BY_HAND}"
        raise NotCheckedError(message) from None
    match parsed:
        case {"tool_input": {"file_path": str() as given}}:
            head, package, inner = Path(given).as_posix().rpartition("/src/kb_mcp/")
        case _:
            message = f"the event holds no string at tool_input.file_path; {BY_HAND}"
            raise NotCheckedError(message)
    root = Path(head or "/")
    if not package or not inner.endswith(".py") or not (root / NAMES).is_file():
        return 0
    relative = f"src/kb_mcp/{inner}"
    try:
        source = Path(given).read_bytes()
    except OSError as error:
        reason = error.strerror or error
        message = f"cannot read {relative}: {reason}; the gate checks it at its next edit"
        raise NotCheckedError(message) from None
    names = names_to_avoid(root)
    now, classes = bindings(source, relative)
    before = git(root, "show", f"HEAD:{relative}")
    known, held = bindings(before or b"", f"HEAD:{relative}")
    new = {name: line for name, line in now.items() if name not in known}
    found = refusals(names, inner, new, new_module=before is None)
    fresh = {name: now[name] for name in classes - held}
    if fresh and (root / CONCEPTS).is_file():
        listed = git(root, "grep", "-h", "-E", CLASS_LINE, "HEAD", "--", "src/kb_mcp") or b""
        defined = set(CLASS.findall(listed.decode("utf-8", "replace")))
        page = (root / CONCEPTS).read_text("utf-8")
        found = sorted(found + unnamed(page, relative, fresh, defined))
    if not found:
        return 0
    counted = f"{len(found)} refusal{'s' if len(found) > 1 else ''}"
    shown = [f"Line {line}: {text}" for line, _, text in found[:SHOWN]]
    if len(found) > SHOWN:
        shown.append(f"And {len(found) - SHOWN} more, shown once these are mended.")
    report = [f"edit gate: {counted} in {relative}, compared with HEAD.", *shown]
    sys.stderr.write("\n\n".join(report) + "\n")
    return 2


def tree(root: Path) -> int:
    """Apply rules B and C to every module of src/kb_mcp/ under root, every name new.

    Write each finding to stderr as `<path>:<line>: ` and its paragraph; give the exit code.
    """
    names = names_to_avoid(root)
    package = root / "src/kb_mcp"
    found = []
    # A hidden file, such as an editor's lock, is no module.
    for module in sorted(package.rglob("[!.]*.py")):
        inner = module.relative_to(package).as_posix()
        now, _ = bindings(module.read_bytes(), f"src/kb_mcp/{inner}")
        found += [
            f"src/kb_mcp/{inner}:{line}: {text}"
            for line, _, text in refusals(names, inner, now, new_module=True)
        ]
    if found:
        sys.stderr.write("\n\n".join(found) + "\n")
    return 1 if found else 0


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--tree"]:
            sys.exit(tree(Path(__file__).parents[1]))
        sys.exit(hook(sys.stdin.buffer.read()))
    except NotCheckedError as error:
        sys.stderr.write(f"edit gate: not checked: {error}\n")
        sys.exit(1)
