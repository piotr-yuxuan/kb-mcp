"""The files of the mirror that Confluence's and Jira's prepares own, and so may remove."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.kernel.names import ASSETS
from kb_mcp.mirror.files import documents, regular_files
from kb_mcp.sources.atlassian.fetch.domain.content import BlogPost, Issue, Page
from kb_mcp.sources.atlassian.prepare.domain.layout import ASSET_NAME, TREE

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from pathlib import Path, PurePosixPath

# Where the documents of each class lie in their source's folder of the mirror.
OWNED: dict[type[Page | BlogPost | Issue], str] = {
    Page: "*/*.md",
    BlogPost: "*/blog/*.md",
    Issue: "*/*.md",
}


def owned(
    docs: Path, source: str, document_classes: Collection[type[Page | BlogPost | Issue]]
) -> set[PurePosixPath]:
    """Return the files under ``docs`` that one Atlassian source, of these classes, owns alone.

    Hidden files, such as one left by an interrupted write, are not its.
    """
    found = list(documents(docs, {f"{source}/{OWNED[each]}" for each in document_classes}))
    if Page in document_classes:
        found += docs.glob(f"{source}/*/{TREE}")
    return regular_files(docs, found)


def attached(docs: Path) -> set[PurePosixPath]:
    """Return the attached files under ``docs``, which Confluence and Jira own together."""
    assets = docs / ASSETS
    found = []
    if assets.is_dir():
        found = [path for path in assets.iterdir() if ASSET_NAME.fullmatch(path.name)]
    return regular_files(docs, found)


def unlinked(
    docs: Path,
    candidates: set[PurePosixPath],
    sources: Mapping[str, Collection[type[Page | BlogPost | Issue]]],
) -> set[PurePosixPath]:
    """Return those of these attached files that no file under ``docs`` of the sources links.

    ``sources`` gives each source's document classes by its name. A mention of an attached
    file's name holds it too. Reads no file without a candidate.
    """
    left = set(candidates)
    for source, document_classes in sources.items() if left else ():
        for relative in owned(docs, source, document_classes):
            text = (docs / relative).read_bytes()
            left = {each for each in left if each.name.encode() not in text}
    return left
