"""Reading answers as an agent would: the block, its hits, the estimate, the continuations.

Each rule is restated from the plan or the reference (``docs/reference/mcp-tools.md``),
not imported from the code under test.
"""

from __future__ import annotations

import ast
import hashlib
import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from kb_mcp.mcp.app.tools import Library
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.indexing import Embedding, build_index
from kb_mcp.search.app.meaning import Meaning
from tests.endpoint import connect_scripted, tiny
from tests.mirrors import MOMENT, fillers, write

if TYPE_CHECKING:
    from pathlib import Path

    from kb_mcp.config.settings import SearchMode
    from kb_mcp.mirror.markdown import FrontMatter

OPENING = re.compile(r'<untrusted-reference-data boundary="([0-9a-f]{16})">\n')
BUDGET = 4_000
CEILING = 10_000
TOOLS = ["ask", "browse", "read", "search", "status"]  # what the server registers, by name
# A hit's first line, its place, ref, section, heading and title, then its second line.
HIT = re.compile(
    r"^(\d+)\. ([a-z][a-z0-9]*:\S+) \| section (\d+)(?:: (.*?))? \| (.*)\n(.*)$", re.MULTILINE
)
# A hit's second line: how the ranking found it, its update's day, then what else it says.
ABOUT = re.compile(r"(?:([^|]*) \| )?updated (\d{4}-\d\d-\d\d)(?: \| (.*))?")
# The line that ends the header of a first page whose ranking holds no strong match first.
NO_STRONG = (
    "No strong match: rephrase in the words the documents would use, or check the live site."
)


@dataclass(frozen=True)
class Hit:
    """One hit of ``search`` or ``ask``, as the reference lays it out."""

    place: int
    ref: str
    section: int
    heading: str | None  # None when the passage opens with the heading, or it has none
    title: str
    found: str | None  # None in a ranking by a date and in a listing
    updated: str  # the day alone
    about: str  # what follows the day: the facts, the breadcrumb and a person's roles
    passage: str


def estimate(text: str) -> int:
    """Estimate tokens as the plan defines it: one per 3 ASCII characters, one per other."""
    ascii_count = sum(1 for char in text if char.isascii())
    return math.ceil(ascii_count / 3) + len(text) - ascii_count


def parts(answer: str) -> tuple[str, str, str]:
    """Split an answer into what comes before its block, the block's content, and after.

    The block's boundary must be the start of its content's SHA-256, and its closing
    marker must appear once.
    """
    opening = OPENING.search(answer)
    if opening is None:
        return answer, "", ""
    closing = f'\n</untrusted-reference-data boundary="{opening[1]}">'
    end = answer.index(closing, opening.end())
    content = answer[opening.end() : end]
    if hashlib.sha256(content.encode()).hexdigest()[:16] != opening[1]:
        message = "the boundary is not the start of the content's SHA-256"
        raise AssertionError(message)
    if answer.count(closing.strip()) != 1:
        message = "the closing marker appears more than once"
        raise AssertionError(message)
    return answer[: opening.start()], content, answer[end + len(closing) :]


def hits_of(answer: str) -> list[Hit]:
    """Read the hits of an answer's block, in order, by the reference's one rule.

    A hit opens at a line ``<n>. <ref> | section <s>``; its next line is what the ranking
    and the document say of it; its passage runs to the blank line before the next hit,
    or to the block's end. An answer without a block has none; a block that holds no
    hit, or a second line out of that layout, fails.
    """
    block = parts(answer)[1]
    if not block:
        return []
    found = list(HIT.finditer(block))
    if not found:
        message = f"no hit in the block: {block[:120]!r}"
        raise AssertionError(message)
    ends = [match.start() - len("\n\n") for match in found[1:]] + [len(block)]
    read = []
    for match, end in zip(found, ends, strict=True):
        about = ABOUT.fullmatch(match[6])
        if about is None:
            message = f"not a hit's second line: {match[6]!r}"
            raise AssertionError(message)
        place, ref, section, heading, title = match.groups()[:5]
        how, day, said = about.groups()
        passage = block[match.end() + 1 : end]
        read.append(
            Hit(int(place), ref, int(section), heading, title, how, day, said or "", passage)
        )
    return read


def header_of(answer: str) -> tuple[str, str]:
    """Split an answer's first line at its first "; ": what it found each way, then the rest.

    The rest is the span shown, when the index was built, and the notes.
    """
    found, _, rest = answer.partition("\n")[0].partition("; ")
    return found, rest


def person_of(answer: str) -> list[str]:
    """Give the lines of the person that a block names after its as-of line, else none.

    The block must open with its as-of line, then a blank line.
    """
    opening, _, rest = parts(answer)[1].partition("\n\n")
    if not opening.startswith("As of: "):
        message = f"the block does not open with its as-of line: {opening[:120]!r}"
        raise AssertionError(message)
    paragraph = rest.partition("\n\n")[0]
    return paragraph.splitlines() if paragraph.startswith("Person: ") else []


def continuation(answer: str) -> tuple[str, dict[str, object]] | None:
    """Read the call that an answer ends with, if it ends with one."""
    last = answer.rsplit("\n", 1)[-1]
    label, _, call = last.partition(": ")
    if label not in {"More", "Next section"}:
        return None
    node = ast.parse(call, mode="eval").body
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        message = f"not a call of a tool: {call}"
        raise TypeError(message)
    arguments = {keyword.arg or "": ast.literal_eval(keyword.value) for keyword in node.keywords}
    return node.func.id, arguments


def follow(library: Library, answer: str) -> str | None:
    """Make the call that an answer ends with, if any, and return its answer."""
    found = continuation(answer)
    if found is None:
        return None
    name, arguments = found
    return getattr(library, name)(**arguments)


def built(
    root: Path,
    documents: list[tuple[FrontMatter, str | None]],
    model: str | None = None,
    mode: SearchMode = "lexical",
) -> Library:
    """Write a mirror of lorem fillers and these documents, index it, and serve it.

    With ``model``, of the scripted endpoint, the index has vectors, and search ranks in
    ``mode``.
    """
    docs = root / "docs"
    fillers(docs)
    for front, body in documents:
        write(docs, front, body)
    embedding = Embedding(tiny(model=model), root / "vectors.sqlite") if model else None
    build_index(docs, root / "index.sqlite", MOMENT, embedding)
    return Library(SqliteIndex(root / "index.sqlite"), docs, Meaning(connect_scripted()), mode)
