"""The mirror's writer: what a program reading the mirror may rely on of each file.

The expectations come from the data layout's "Reading the mirror from another program",
a file replaced whole through a hidden file renamed into place, and only when its bytes
change; and from the writer's documented contract for the files that it removes.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from kb_mcp.mirror.adapters.mirror_files import Changes, regular_files, write_changed

# A moment long past, in nanoseconds, given to a file to see whether a write touches it.
LONG_AGO_NS = 1_000_000_000_000_000_000


def tree(docs: Path) -> list[str]:
    """Give every file and folder under ``docs``, hidden ones among them, by relative path."""
    return sorted(path.relative_to(docs).as_posix() for path in docs.rglob("*"))


def test_a_file_is_replaced_whole_and_only_when_its_bytes_change(tmp_path: Path) -> None:
    """Written, then left with its time as it was, then replaced: a reader keeps the old whole.

    The new bytes are given the second way the writer takes them, as a file to copy.
    """
    docs = tmp_path / "docs"
    page = PurePosixPath("space/page.md")
    target = docs / page

    def owner(_: Path) -> set[PurePosixPath]:
        return set()

    assert write_changed(docs, {page: b"one\n"}, owner, remove=False) == Changes(
        written=1, unchanged=0, removed=0
    )
    assert target.read_bytes() == b"one\n"
    os.utime(target, ns=(LONG_AGO_NS, LONG_AGO_NS))
    assert write_changed(docs, {page: b"one\n"}, owner, remove=False) == Changes(
        written=0, unchanged=1, removed=0
    )
    assert target.stat().st_mtime_ns == LONG_AGO_NS
    copied = tmp_path / "two.md"
    copied.write_bytes(b"two\n")
    with target.open("rb") as reader:
        assert write_changed(docs, {page: copied}, owner, remove=False) == Changes(
            written=1, unchanged=0, removed=0
        )
        assert reader.read() == b"one\n"
    assert target.read_bytes() == b"two\n"
    assert tree(docs) == ["space", "space/page.md"]


def test_only_owned_files_not_wanted_go_with_the_folders_they_leave_empty(
    tmp_path: Path,
) -> None:
    """Without ``remove``, the retired files alone; with it, every owned file not wanted.

    The caller owns the ``.md`` files; ``notes.txt``, retired but not owned, stays, and
    so does a wanted file, though retired.
    """
    docs = tmp_path / "docs"
    for name in ("src/a/one.md", "src/a/two.md", "src/b/c/three.md", "src/notes.txt"):
        (docs / name).parent.mkdir(parents=True, exist_ok=True)
        (docs / name).write_bytes(b"x")
    wanted = {PurePosixPath("src/a/one.md"): b"x"}
    retired = [
        PurePosixPath(each) for each in ("src/a/one.md", "src/b/c/three.md", "src/notes.txt")
    ]

    def owner(folder: Path) -> set[PurePosixPath]:
        return regular_files(folder, folder.rglob("*.md"))

    assert write_changed(docs, wanted, owner, remove=False, retired=retired) == Changes(
        written=0, unchanged=1, removed=1
    )
    assert tree(docs) == ["src", "src/a", "src/a/one.md", "src/a/two.md", "src/notes.txt"]
    assert write_changed(docs, wanted, owner, remove=True) == Changes(
        written=0, unchanged=1, removed=1
    )
    assert tree(docs) == ["src", "src/a", "src/a/one.md", "src/notes.txt"]
