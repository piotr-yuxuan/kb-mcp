# Add a kind of source

For contributors: how to have the program read a kind of place that it does not know yet. It
takes one module, which reads that place, one line of a table, and tests. No concept changes,
and no other module. First go through [your first change](../tutorials/first-change.md), which
shows the checks.

The example reads memos: text files in the folders of a year, whose first line may say who wrote
them.

## 1. Settle what the words mean there

| Question | For the memos |
|---|---|
| What is a scope: what do you follow, and what grows old as one? | the folder of a year |
| What is a document: what does somebody open and cite? | one file |
| What is its ref, which must still lead to it in a year? | the name of the source, then the year and the file's name |
| What changes whenever the document does? | its text and the time that it was saved |
| Who wrote what, and when? | the first line, and that time |

The ref matters most: agents and people write it down. Take what the place itself never changes,
and never a position in a list.

## 2. Write the reader

`src/kb_mcp/world/memos.py`:

```python
"""A folder of memos: a scope is one folder in it, and a document one text file."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from kb_mcp.copy import Document, Mention, Part, Shown
from kb_mcp.shared.refused import RefusedError
from kb_mcp.world import files
from kb_mcp.world.received import understood

if TYPE_CHECKING:
    from collections.abc import Collection


class Memos:
    """Reads one folder of memos, under the name that I gave to this source."""

    kind = "memos"
    made_by = "memos 1"

    def __init__(self, name: str, folder: str) -> None:
        """Take the name that begins every ref, and the folder."""
        self._name = name
        self._root = Path(folder)
        self._found: dict[str, bytes] = {}

    @staticmethod
    def key(said: str) -> str:
        """Give the key of a scope, which is the name of a folder."""
        if "/" in said or said.startswith("."):
            message = f"{said} is not the name of a folder of memos, such as 2026."
            raise RefusedError(message)
        return said

    @staticmethod
    def keys(folder: str) -> list[str]:
        """Give the keys of all the scopes."""
        return sorted(one.name for one in Path(folder).iterdir() if one.is_dir())

    def list(self, key: str, _: Collection[str] = ()) -> Shown:
        """List a scope whole: what changes with each memo, by its ref."""
        year = self._root / key
        self._found = {}
        for path in files.under(year, (".",), ".txt"):
            sent = {
                "title": path.stem,
                "text": files.read(year, path),
                "saved": path.stat().st_mtime,
            }
            self._found[f"{self._name}:{key}-{path.stem}"] = json.dumps(sent).encode()
        return Shown({ref: files.digest(sent) for ref, sent in self._found.items()})

    def fetch(self, ref: str) -> Document:
        """Read a memo that the last list named."""
        return self.make(ref, self._found[ref])

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the folder held for it."""
        with understood(ref):
            sent = json.loads(received)
            first, _, rest = sent["text"].partition("\n")
            by = Mention(first.removeprefix("From: ")) if first.startswith("From: ") else None
            return Document(
                ref=ref,
                title=sent["title"],
                kind="memo",
                revision=files.digest(received),
                parts=(Part(rest.strip() if by else sent["text"], by),),
                dated=datetime.fromtimestamp(sent["saved"], UTC),
                received=received,
                made_by=self.made_by,
            )
```

What the program expects of it is `Reader`, in
[`sources.py`](../../src/kb_mcp/world/sources.py):

- `list` gives **all** that the scope shows, or raises. What it leaves out is taken as gone from
  its source, so a folder that cannot be read must never look like an empty one: `files.under`
  sees to that.
- `fetch` reads one document that the last list named. It is called by four threads at once.
- `make` turns what was received into a `Document`, and asks nobody. What was received is kept,
  so that a reader that is mended can make its documents again. Raise the number in `made_by`
  whenever `make` changes.
- `key` and `keys` turn what is typed after `kb-mcp follow` into scopes. A site, which has too
  many to follow them all, has no `keys`, but `SUCH_AS`, the example that a message gives.
- `facts` are pairs of a name and a value, by which `--having` narrows a question. Three names are
  the program's own, and no fact may bear them: `kind`, `scope` and `who`.

Read as an untrusting stranger: what stands in a field may be anything. `understood` turns a
field that is missing or of another shape into a refusal that names the field, and none of what
it holds.

A place that is reached over the network is read by [`Site`](../../src/kb_mcp/world/site.py),
which waits for a server that is busy, sends the sign-in to its own site alone, and only ever
asks. [Confluence's reader](../../src/kb_mcp/world/confluence.py) is the example to follow. Its
`WHO_I_AM` is the path at which the site says who asks. Its `list` stands within `knowing_me`,
which asks there before and after: many a site answers a stranger too, and lists less.

## 3. Add it to the table

In [`sources.py`](../../src/kb_mcp/world/sources.py), import the class, and name it among those
that read a folder, or among those that read a site:

```python
FOLDERS = {reader.kind: reader for reader in (WorkLog, Chat, Memos)}
```

`kb-mcp follow` now takes `memos`, and every command and tool works on them.

## 4. Test it from outside

`tests/test_memos.py`, where `office` is an invented office in which the whole program runs:

```python
"""What a folder of memos becomes in the copy."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.office import Office


@pytest.fixture
def memos(office: Office) -> Path:
    """Give a folder with one memo, which the office follows and has read."""
    folder = office.home / "memos"
    (folder / "2026").mkdir(parents=True)
    (folder / "2026" / "stairs.txt").write_text("From: Ada Example\n\nTake the stairs on Monday.")
    office.run("follow", "memos", str(folder), "--yes")
    office.run("refresh", "--yes")
    return folder


@pytest.mark.usefixtures("memos")
def test_a_memo_is_found_by_who_wrote_it(office: Office) -> None:
    """The first line of a memo says whose words the others are."""
    said = office.run("ask", "stairs", "--who", "Ada Example", "--as", "author").out

    assert "[memos:2026-stairs] stairs" in said
    assert "Take the stairs on Monday." in said


def test_what_is_there_no_more_is_gone_and_not_forgotten(office: Office, memos: Path) -> None:
    """GoneFromTheFirstReadingWithoutIt, for this source too."""
    (memos / "2026" / "stairs.txt").unlink()
    office.run("refresh", "--yes")

    assert "gone from its source" in office.run("read", "memos:2026-stairs").out


def test_a_folder_that_is_not_there_is_not_an_empty_one(office: Office, memos: Path) -> None:
    """GoneFromTheFirstReadingWithoutIt: what cannot be looked at proves nothing."""
    (memos / "2026").rename(memos.with_name("elsewhere"))

    assert "memos/2026: broken off" in office.run("refresh", "--yes").aside
    assert "gone from its source" not in office.run("read", "memos:2026-stairs").out
```

The last two hold for any source, whatever it is. Never copy a real memo, page or message into a
test: invent one.

## 5. Tell of it

- A guide, `docs/how-to/`, if there is more to say than `kb-mcp follow memos FOLDER`, and its
  line in [the map](../README.md).
- [The commands](../reference/commands.md), which name the kinds: run `uv run python -m
  tests.reference_pages`.
- [What is kept on disk](../reference/data-layout.md), if it gives facts by new names.
