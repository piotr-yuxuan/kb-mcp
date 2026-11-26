#!/usr/bin/env python3
"""The edit gate: refuse the new names of an edit under src/kb_mcp/ that the concepts rule out.

Claude Code runs it after each Edit, Write or MultiEdit, the event as JSON on stdin; it
compares the edited module with its version at HEAD. Exit 0: nothing refused, or not the
gate's file; 2: refused, the report on stderr; 1: not checked, one line on stderr saying why.
The contract is docs/reference/edit-gate.md.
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
from pathlib import Path
from typing import Any

# The names to avoid, under the repository's root.
NAMES = "docs/reference/names-to-avoid.toml"
# What to do when the event cannot be read.
BY_HAND = "run the hook by hand with an event, as docs/reference/edit-gate.md shows"
# A name's words: a run of capitals ends before the capital that begins the next word.
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
# Git's line, under LC_ALL=C, when HEAD lacks the path that `git show` asks for.
MISSING = re.compile(r"fatal: path '.*' (?:does not exist|exists on disk, but not) in 'HEAD'")
# The subjects of rules B and C, and rule C's reason.
HELD = "holds a word to avoid."
RETIRED = "is a retired name.\nWhy: the concepts retired it."
# The refusals that one report shows; how long git may take, in seconds; env's status when
# it finds no git on PATH.
SHOWN = 10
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
        if done.returncode == 0:
            return done.stdout
        if done.returncode == NOT_FOUND:
            message = "git is not on PATH; install it"
            raise NotCheckedError(message)
        if MISSING.fullmatch(reason):
            return None
    message = f"{' '.join(['git', *arguments])} failed: {reason}; run it in {root} to see why"
    raise NotCheckedError(message)


def bindings(source: bytes, label: str) -> dict[str, int]:
    """Give each name that a module binds, in the reference page's forms, at its first line."""
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        message = (
            f"{label} does not parse at line {error.lineno}: {error.msg};"
            " the gate checks it once it parses"
        )
        raise NotCheckedError(message) from None
    found: dict[str, int] = {}
    for node in ast.walk(tree):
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
                pass
            case ast.alias(name=imported, asname=alias):
                name = alias or imported.partition(".")[0]
            case _:
                continue
        found[name] = min(found.get(name, node.lineno), node.lineno)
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
        words = {word.lower() for word in WORD.findall(name)}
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
    try:
        names = tomllib.loads((root / NAMES).read_text("utf-8"))
    except tomllib.TOMLDecodeError as error:
        message = f"{NAMES} does not parse: {error}; mend it"
        raise NotCheckedError(message) from None
    now = bindings(source, relative)
    before = git(root, "show", f"HEAD:{relative}")
    known = bindings(before or b"", f"HEAD:{relative}")
    new = {name: line for name, line in now.items() if name not in known}
    found = refusals(names, inner, new, new_module=before is None)
    if not found:
        return 0
    counted = f"{len(found)} refusal{'s' if len(found) > 1 else ''}"
    shown = [f"Line {line}: {text}" for line, _, text in found[:SHOWN]]
    if len(found) > SHOWN:
        shown.append(f"And {len(found) - SHOWN} more, shown once these are mended.")
    report = [f"edit gate: {counted} in {relative}, compared with HEAD.", *shown]
    sys.stderr.write("\n\n".join(report) + "\n")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(hook(sys.stdin.buffer.read()))
    except NotCheckedError as error:
        sys.stderr.write(f"edit gate: not checked: {error}\n")
        sys.exit(1)
