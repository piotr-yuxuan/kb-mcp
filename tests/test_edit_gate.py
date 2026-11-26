"""The edit gate keeps to its reference page, ``docs/reference/edit-gate.md``.

The names to avoid, ``docs/reference/names-to-avoid.toml``, quote each word to avoid as the
concepts page or ``AGENTS.md`` states it, retire no name that the page still names, and
give each retired name a replacement that the package binds.
"""

from __future__ import annotations

import ast
import re
import tomllib
from typing import Any

import pytest

from tests.test_concepts import PAGE, PARSER, SRC

# The names to avoid, beside the concepts page.
NAMES = PAGE.with_name("names-to-avoid.toml")
# The instructions for coding agents, which state words to avoid beside the page.
INSTRUCTIONS = PAGE.parents[2] / "AGENTS.md"
# An identifier within a code span, a module's file name being one.
IDENTIFIER = re.compile(r"[A-Za-z_]\w*(?:\.py\b)?")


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
    """No retired name is an identifier within a code span of the page, a file name included.

    The page says what is true now: a name that it still uses was not retired.
    """
    named = {
        identifier
        for token in PARSER.parse(PAGE.read_text("utf-8"))
        for child in token.children or []
        if child.type == "code_inline"
        for identifier in IDENTIFIER.findall(child.content)
    }
    assert sorted(names["retired"].keys() & named) == []


def test_each_replacement_is_bound_in_the_package(names: dict[str, Any]) -> None:
    """Each replacement is a name that a module of ``src/kb_mcp/`` binds, as the gate reads.

    A function's, a class's, an argument's, an assignment's, a loop's or a ``with``'s
    target, an attribute assigned, an import's alias (else the name that it binds), an
    exception's or a pattern's capture, a ``type`` statement's.
    """
    bound = set()
    for module in (SRC / "kb_mcp").rglob("*.py"):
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
