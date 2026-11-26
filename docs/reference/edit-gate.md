# The edit gate

For contributors. After each edit that Claude Code's Edit, Write or MultiEdit tool makes
to a module under `src/kb_mcp/`, a project hook compares the module with its version at
HEAD and tells the agent when the edit brought in a class that
[the concepts page](concepts.md) names nowhere, a name that holds a word to avoid, or a
name that the concepts retired. Each refusal gives the rule, the reason and the repair. The
script is [`scripts/edit_gate.py`](../../scripts/edit_gate.py); the names to avoid are
[`docs/reference/names-to-avoid.toml`](names-to-avoid.toml);
[`tests/test_edit_gate.py`](../../tests/test_edit_gate.py) holds both to this page. The script imports the standard library alone, nothing of the
package, so that a module that an edit broke never stops it.
[The trade-offs](../explanation/trade-offs.md#each-edit-checked-against-the-concepts) say
why the gate is so and what it costs.

## When it runs

`.claude/settings.json`, tracked at the repository's root, declares one `PostToolUse` entry
whose matcher is `Edit|Write|MultiEdit`, with one command hook, a timeout of 15 seconds and
the status message "Checking the edit against the concepts". The timeout leaves the gate's
two git calls their 5 seconds each, so that the agent reads why one took too long. Its
command, in POSIX shell, runs the project's own interpreter on the script:

```sh
cd "$CLAUDE_PROJECT_DIR" && test -x .venv/bin/python && test -f scripts/edit_gate.py \
  || { echo "edit gate: not checked: no .venv/bin/python or scripts/edit_gate.py in $CLAUDE_PROJECT_DIR; run uv sync there" >&2; exit 1; }
exec .venv/bin/python -I scripts/edit_gate.py
```

With the guard, only the script itself exits 2: `uv run` exits 2 on its own failures,
which Claude Code would hand the agent as a refusal.

The gate reads the event's `tool_input.file_path` alone, so that the three tools' inputs
read alike. The repository is the edited file's own: its absolute path, a relative one taken
from the directory that the hook runs in, up to the last `src/kb_mcp`, so that a session
started in one checkout checks an edit of a worktree against that worktree. The gate checks
a file whose path under that root starts with `src/kb_mcp/` and ends with `.py`, in a root
that holds `docs/reference/names-to-avoid.toml`; any other edit exits 0 at once, silent.
Rule A reads the concepts page beside it, `docs/reference/concepts.md`: a root without that
page has rules B and C alone.

The file as it is now is compared with HEAD's version of the same path, empty when HEAD
lacks it. The concepts page and the names to avoid are read from the working tree, so that
a page edited a moment ago names a class at once. A refusal comes again at each later edit
of the file until the file is mended or committed.

The gate never sees an edit made otherwise: by Bash (`sed -i`, a heredoc, `cat >`), by
NotebookEdit, or by git's own operations (`git apply`, `checkout`, a merge, a rebase).
[The tree mode](#the-tree-mode) holds rules B and C over those when the tests run, before
each review and merge and in CI, and nothing runs at commit; a new class is held then only
by the check of homes of [`tests/test_concepts.py`](../../tests/test_concepts.py), within
the contexts that it holds. The gate reads names, not bodies: a duplicate under a new and
dissimilar name passes, and so does a class that takes the name of a class that another
module defines at HEAD, which the gate takes for a move though that module keeps it, outside
the contexts that the check of homes holds.

## The rules

A name is new when the file binds it now and did not at HEAD: a function's, a class's, an
argument's, an assignment's, a loop's or a `with`'s target, an attribute assigned, an
import's alias (else the name that it imports), an exception's or a pattern's capture, a
`type` statement's, and the module's own name when HEAD lacks the file: its stem, or a
package's folder for its `__init__.py`. A type parameter, such as `T` in `class Box[T]`, is
no name here: the gate errs toward passing. Rules B and C read this one set. A name's words
are its parts split at underscores and at changes of case, lower-cased: `people_count`,
`peopleCount`, `PeopleCount` and `PEOPLE_COUNT` give people and count; a run of capitals
ends before the capital that begins the next word, so `NPeople` gives n and people.

**Rule A, a class named nowhere on the page.** A class (`ast.ClassDef`, nested ones too)
that the file defines now is new when HEAD's version of the file does not define it and no
module of `src/kb_mcp/` at HEAD does (a move is not new). A new class is refused when no
code span of `docs/reference/concepts.md` holds its name as an identifier: a **Home.** list,
an "In the code" link, *Mechanics*, *Kept apart* or a definition alike. Any code span
counts, so that the gate never refuses a class that the check of homes of
`tests/test_concepts.py` accepts; the repair asks for a **Home.**, the form that this check
reads, so that one repair satisfies both. The gate finds a code span by pairing backticks,
which reads the concepts page as Markdown does while the page holds no fence, no span of two
backticks and no escaped backtick, as the tests require. HEAD's classes come from one
`git grep` of the lines under `src/kb_mcp/` that begin with `class`, indented or not, run
only when the edit brings in a class, not from parsing the package: a line of a string that
begins so can only make a class known or add a nearest name, so it errs toward passing.

**Rule B, a word to avoid.** A rule of the names to avoid gives groups of words; a name
holds the word to avoid when each group has a word among the name's words, unless the
module's path under `src/kb_mcp/` matches one of the rule's `allowed` patterns (by
`fnmatch`, whose `*` crosses `/`). A new name that holds one is refused.

**Rule C, a retired name.** A new name that the names to avoid retire is refused, with what
replaces it, wherever the file binds it, a function's local names included: the file retires
names in every sense alone. A new module whose file name the file retires, such as
`vector_store.py`, is refused likewise, and so is a new package of that name,
`vector_store/__init__.py`.

## The message

On stderr, a line headed by the module's path and "compared with HEAD", then one paragraph
per refusal, at most ten, then how many more. A name is refused once per rule, at the first
line that binds it, a module's stem or file name at line 1; the paragraphs follow their
lines, and on one line rule A comes before B, and B before C. Each paragraph has three
lines:

- the line, the rule and its subject: "new class `RankedHit` is named nowhere on the
  concepts page", "`people_count` holds a word to avoid", "`VectorStore` is a retired name";
- `Why:` for rule A, each type has one home among the concepts, so that no concept and no
  duplicate enters unseen; for rule B, the rule's `stated` sentence; for rule C, the
  concepts retired it;
- `Repair:` for rule A, reuse one of the nearest names; else, when the plan's *Concepts*
  declares the concept, name the class in a **Home.** of its entry on
  `docs/reference/concepts.md`, the form that `tests/test_concepts.py` reads, in the same
  commit; for rule B, the rule's `repair`; for rule C, use the replacement, or, for a
  module, put its code in the module that defines the replacement.

Rule A's nearest names are one list of at most five: first the identifiers within the code
spans of the page's links to the edited module, a link's anchor aside, in the page's order;
then, closest first by `difflib`'s ratio of the lower-cased names, ties by name, the
identifiers of the page's code spans that begin with a capital and the classes at HEAD that
share a word with the new name or that this ratio puts at 0.6 or more. Each comes once, with
the heading of the page under which it first appears, or "not on the page". With none, the
repair begins at "when the plan's". A clean edit prints nothing, and costs the agent no
token.

For example, take a page that holds

```markdown
### ranking

**In the code.** [`Ranking`](../../src/kb_mcp/mcp/app/tools.py), and the chunk that
matched, [`Matched`](../../src/kb_mcp/search/domain/search.py).
```

with `class Matched` and `class RankedPassage` in `src/kb_mcp/search/domain/search.py` at
HEAD, and `src/kb_mcp/mcp/app/tools.py`, which holds at HEAD only the first two lines below,
edited to

```python
class Ranking:
    """The ordered answer to a query."""


class RankedHit:
    people_count: int


def shown(excerpts: list[str]) -> str:
    return " ".join(excerpts)
```

With [the example of the names to avoid](#the-names-to-avoid), the edit is refused so:

```text
edit gate: 3 refusals in src/kb_mcp/mcp/app/tools.py, compared with HEAD.

Line 5: new class `RankedHit` is named nowhere on the concepts page.
Why: each type has one home among the concepts, so that no concept and no duplicate enters unseen.
Repair: reuse one of the nearest names: `Ranking` (under ranking), `RankedPassage` (not on the page). Else, when the plan's *Concepts* declares the concept, name the class in a **Home.** of its entry on docs/reference/concepts.md, the form that tests/test_concepts.py reads, in the same commit.

Line 6: `people_count` holds a word to avoid.
Why: a count of persons is never called "people"
Repair: say persons for a count of persons; people are a document's mentions.

Line 9: `excerpts` is a retired name.
Why: the concepts retired it.
Repair: use `passages`.
```

One refusal heads it "1 refusal". Past ten, a last line says how many more, as "And 4 more,
shown once these are mended."

## The input and the exit codes

The input is Claude Code's `PostToolUse` event, as JSON on stdin, such as an Edit's:

```json
{
  "hook_event_name": "PostToolUse",
  "tool_name": "Edit",
  "tool_input": {
    "file_path": "/work/kb/src/kb_mcp/mcp/app/tools.py",
    "old_string": "class RankedHit:\n    pass\n",
    "new_string": "class RankedHit:\n    people_count: int\n"
  },
  "tool_response": {"filePath": "/work/kb/src/kb_mcp/mcp/app/tools.py", "success": true}
}
```

A Write's `tool_input` holds `content` and a MultiEdit's `edits` beside `file_path`; the
gate reads none of them. It exits as Claude Code reads the codes of a `PostToolUse` hook,
which hands stderr to the agent on exit 2 alone, the edit being made already, and takes
any other code for a non-blocking error:

| Exit | When | stderr |
|---|---|---|
| 0 | nothing is refused, or the edit is not the gate's | nothing |
| 2 | something is refused | [the message](#the-message) |
| 1 | the gate could not check | one line, "edit gate: not checked:" then what was wrong, the value and what to do next |

No path but a refusal exits 2, and the script takes no argument parser, whose errors exit
2. An unexpected exception exits 1 too, as Python does, its traceback the message. Each
git call runs under `LC_ALL=C` with a timeout of 5 seconds. The lines, for a repository
at `/work/kb`:

| Case | The line |
|---|---|
| stdin is not JSON | `edit gate: not checked: stdin is not JSON: Expecting value: line 1 column 1 (char 0); run the hook by hand with an event, as docs/reference/edit-gate.md shows` |
| the event holds no string at `tool_input.file_path` | `edit gate: not checked: the event holds no string at tool_input.file_path; run the hook by hand with an event, as docs/reference/edit-gate.md shows` |
| the file cannot be read | `edit gate: not checked: cannot read src/kb_mcp/mcp/app/tools.py: Permission denied; the gate checks it at its next edit` |
| the file does not parse | `edit gate: not checked: src/kb_mcp/mcp/app/tools.py does not parse at line 9: expected ':'; the gate checks it once it parses` |
| the names to avoid do not parse | `edit gate: not checked: docs/reference/names-to-avoid.toml does not parse: Expected '=' after a key in a key/value pair (at line 3, column 7); mend it` |
| the names to avoid hold no `[retired]` table whose values are strings | `edit gate: not checked: docs/reference/names-to-avoid.toml's [retired] is no table of names to names; mend it as docs/reference/edit-gate.md shows` |
| a `[[word]]` table, counted from 1, or the first when there is none, is not of [the shape below](#the-names-to-avoid) | `edit gate: not checked: docs/reference/names-to-avoid.toml's [[word]] table 2 is missing or lacks stated, repair, words as lists of single words in lower case, or allowed as a list; mend it as docs/reference/edit-gate.md shows` |
| git is not on `PATH` | `edit gate: not checked: git is not on PATH; install it` |
| git fails otherwise than for a path that HEAD lacks, or takes over 5 seconds | `edit gate: not checked: git show HEAD:src/kb_mcp/mcp/app/tools.py failed: fatal: not a git repository (or any of the parent directories): .git; run it in /work/kb to see why`, or `... failed: timed out after 5 s; ...` |
| no interpreter or no script, said by the settings' command | `edit gate: not checked: no .venv/bin/python or scripts/edit_gate.py in /work/kb; run uv sync there` |

Each path is the file's under the repository's root; git's failure gives the command
without its `-C`, and git's first line of stderr.

## The names to avoid

`docs/reference/names-to-avoid.toml`, beside the concepts page, read by `tomllib`. The
concepts page stays the one source of definitions: the file names what the page or
[`AGENTS.md`](../../AGENTS.md) states, and its opening comment says what it is and who
reads it. It has two parts:

- `[[word]]`, one table per word to avoid: `stated`, the sentence of the concepts page or
  of `AGENTS.md` that states it, verbatim but for white space; `words`, a list of groups,
  each a list of words in lower case, as the gate splits a name into words; `allowed`,
  optional, patterns of the modules' paths under `src/kb_mcp/` where the word may stand;
  `repair`, what to do instead.
- `[retired]`, each retired name, as a key, with the name that replaces it, as its value: a
  name that the package binds, never a module's path, so that a module's move leaves the
  file true. A key ending in `.py` retires a module's file name.

The gate checks this shape before any rule, in both modes: `stated` and `repair` are
strings, `words` a list of groups, none empty, each a list of single words in lower case,
as the gate splits a name into words, `allowed` a list of strings, and `[retired]` a table
whose values are strings. A file of another shape is not checked, since a group written as
a plain string would compare a name's words with letters, a word such as `head_count` would
never be among a name's words, and a pattern written as a plain string would be read as
characters.

For example:

```toml
# The names to avoid in src/kb_mcp/: the words that the concepts page or AGENTS.md
# rules out, and the names that the concepts retired, each with its replacement. Read by
# scripts/edit_gate.py after each edit and by its tree mode in the tests.

[[word]]
stated = '"Identity" is kept for persons.'
words = [["identity", "identities"], ["document", "documents", "doc", "docs"]]
repair = "say id for a document's (source, id), as in document_id; identity is kept for persons"

[[word]]
stated = 'a count of persons is never called "people"'
words = [["people"], ["count", "counts", "n", "num", "number", "total", "many"]]
repair = "say persons for a count of persons; people are a document's mentions"

[[word]]
stated = "an origin's own words to define a concept in general, such as Confluence's node or space tree"
words = [["space", "spaces"], ["tree", "trees"]]
allowed = ["sources/*/*"]
repair = "use the concepts' words, such as scope and document; an origin's own words stay in its connector's package"

[retired]
VectorStore = "VectorCache"
excerpts = "passages"
"vector_store.py" = "VectorCache"
```

`sources/*/*` is every connector's package, never the modules of `sources/` itself, which
serve every connector.

How it changes, as `AGENTS.md` rules: a plan that retires a name adds it here with its
replacement, a plan that renames or retires a replacement updates it, and a word to avoid
is stated on the concepts page or in `AGENTS.md` before the file holds it. The file holds
only names retired in every sense, each with one replacement: a single English word retired
in one sense, and a name with no one replacement, stay out, since a name cannot show its
sense. It keeps names, never a record's text. The tests hold it: each `stated`, white space
folded, is on the concepts page or in `AGENTS.md`; no retired name, nor a retired module's
stem, is named in a code span of the concepts page, case aside; each replacement is bound
in the package.

## The tree mode

`scripts/edit_gate.py --tree`, the one argument that the script takes, applies rules B and
C to every module of `src/kb_mcp/` under the script's own repository, every name counting
as new, every module's stem and file name among them. It writes every finding to stderr
as the paragraph of [the message](#the-message) whose first line opens with
`<path>:<line>: ` in place of `Line <n>: `, such as
``src/kb_mcp/mcp/app/tools.py:9: `excerpts` is a retired name.``, and no heading line. It
exits 0 when there is none, and 1 when there are some, or when a line of "edit gate: not
checked:" says why it could not check. Rule A needs a base, which a commit and CI lack: it
stays the hook's. `tests/test_edit_gate.py` runs the tree mode on the repository, so CI's
`pytest` holds rules B and C over every edit, however it was made.

## Trying it by hand

From the repository's root, after `uv sync`:

```bash
.venv/bin/python -I scripts/edit_gate.py --tree; echo "exit $?"
printf 'class EditGateProbe:\n    pass\n' > src/kb_mcp/kernel/edit_gate_probe.py
echo '{"tool_name": "Write", "tool_input": {"file_path": "'"$PWD"'/src/kb_mcp/kernel/edit_gate_probe.py"}}' \
  | .venv/bin/python -I scripts/edit_gate.py; echo "exit $?"
rm src/kb_mcp/kernel/edit_gate_probe.py
```

The tree mode prints nothing and exits 0 while the package holds no word to avoid nor
retired name, as the tests require. The probe is a new module whose class the concepts page
names nowhere: the event that Claude Code would send after writing it makes rule A refuse
`EditGateProbe`, with exit 2. The same event naming `"$PWD/README.md"` exits 0, silent.
