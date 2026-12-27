# Your first change

For contributors. You teach the program one more fact: how urgent an entry of a work log is.
Emacs writes it as `[#A]` in the entry's title, and the program shows it, but cannot be asked
for it. On the way you see how a test comes first, where such a change goes, and what refuses a
change that goes elsewhere. It takes half an hour, all of it offline.

You need macOS or Linux, git and [uv](https://docs.astral.sh/uv/).

## 1. Take a clone to play with

From your clone of this repository:

```bash
git clone --no-hardlinks . ~/kb-first-change
```

```bash
cd ~/kb-first-change
```

Every command below is typed there, and the last step deletes it. See that all is well before
you begin:

```bash
uv sync
```

```bash
uv run pytest -q -n 4
```

The last line says how many tests passed, and that none failed.

## 2. Say what you want, as a test

The invented work log in `tests/fixtures/worklog/todo.org` has one urgent entry:

```text
* WAITING [#A] Review the ledger migration [1/3]                :review:ledger:
```

A question that is narrowed to what is urgent should find it, and nothing else. Add this at the
end of `tests/test_worklog.py`:

```python
@pytest.mark.usefixtures("log")
def test_a_question_is_narrowed_to_what_is_urgent(office: Office) -> None:
    """A fact that a source gives narrows a question: here, the priority of an entry."""
    said = office.run("ask", "ledger", "--having", "priority=A")

    assert "Review the ledger migration" in said.out
    assert "Notes on the ledger" not in said.out
```

`office` is an invented office, new for each test: a home, two sites, a model, and the whole
program, which `run` starts as you would by typing. `log` adds the work log to it.

```bash
uv run pytest -q tests/test_worklog.py -k urgent
```

It fails, and the program says why in its own words:

```text
No text has a priority: ask by kind, label, status, transcript.
```

## 3. Find where it goes

Three places could hold the change:

- **Search**, `src/kb_mcp/search/`, which narrows a question. It knows no fact by name: whatever
  name a document gives, it can narrow by.
- **Copy**, `src/kb_mcp/copy/`, which holds documents. Their facts are pairs of a name and a
  value, whichever they are.
- **The reader of work logs**, `src/kb_mcp/world/worklog.py`, which alone knows what `[#A]` is.

So the reader says it, and nothing else changes. In `worklog.py`, below `OWN_NAME = …`, add:

```python
PRIORITY = re.compile(r"\[#([A-Z])\]")
```

and in the function `_note`, after the two lines that add the status:

```python
    if urgent := PRIORITY.search(sent["text"].partition("\n")[0]):
        facts.append(("priority", urgent[1]))
```

`sent` is what the folder held, and its first line is the title as you wrote it. Run the test
again: it passes.

## 4. Think of the copies that exist already

Your test begins with an empty copy. Somebody who uses the program has one already, whose
documents were made before your change. Nothing changed in their work log, so a refresh would
find nothing to read, and the new fact would never come.

Each document remembers which version of its reader made it. Say that this is another one, at
the top of the class `WorkLog`:

```python
    made_by = "worklog 3"
```

The next refresh then makes the documents again, of what it had received for them, and asks no
source.

## 5. See a wall hold

Suppose that you had wanted Person to look something up in Search. Add this line to the imports
of `src/kb_mcp/person/__init__.py`:

```python
from kb_mcp.search import Search
```

```bash
uv run lint-imports
```

```text
kb_mcp.person is not allowed to import kb_mcp.search:

- kb_mcp.person -> kb_mcp.search (l.14)
```

Each concept can be read, tested and changed without another in mind, and this is what keeps it
so. What concerns two of them goes in `src/kb_mcp/syncs/`, which calls both. Take the line out
again:

```bash
git checkout src/kb_mcp/person
```

## 6. Run the checks

These four pass before you hand a change on:

```bash
uv run ruff check
```

```bash
uv run ruff format --check
```

```bash
uv run lint-imports
```

```bash
uv run pytest -q -n 4
```

`AGENTS.md` lists all the checks, with that of the invented company. Whoever has `four-loops` also
runs `four-loops check`, which reads the `CONCEPT.md` of each
folder. You changed none: what a fact is stands there already, and yours is one more.

## 7. Look at what you did

```bash
git diff
```

Four lines of the program, and a test that says what they are for. [The shape of the
code](../explanation/code-layout.md) shows where other changes go.

```bash
cd - && rm -rf ~/kb-first-change
```
