# The shape of the code

How the program is laid out, how a refresh and a question go through it, and what holds this
shape. What each idea means stands in one place only, the `CONCEPT.md` of its folder.

## The folders

```
command.py  server.py      the two ways in: what I type, and what an agent asks
        │
     syncs/                what ties the concepts together: it calls, and decides nothing
        │
        ├── world/         whatever touches the world: sites, folders, disk, model, browser
        │
     copy/  search/  answer/  consent/  sign_in/  person/  evaluation/
        │                  the concepts: each decides one thing, and imports no other
     shared/               a moment as text, a whole name, a refusal: values without a meaning
```

What stands higher may use what stands lower, never the reverse. A concept imports `shared/` and
nothing else of the program; it is given the open database that its tables are in, and opens
nothing by itself.

| Folder | What is decided there | Its tables |
|---|---|---|
| `copy/` | which documents a scope has, which changed, which are gone, how old all of it is | `copy_*` |
| `search/` | how a text is cut into passages, and which passage comes before which | `search_*` |
| `answer/` | what fits in an answer, how the words of others are marked, when nothing was found | none |
| `consent/` | whether a text may leave the machine, and which folder may hold the copy | none |
| `sign_in/` | what proves to a site that it is me, and whether the site still takes it | `sign_in_*` |
| `person/` | which names and identities are of one person | `person_*` |
| `evaluation/` | which way of searching gave more of what I expected | `evaluation_*` |

Everything is kept in two files of SQLite: `kb.sqlite`, and `sign-in.sqlite` for the sign-ins
alone, which neither a question nor the server opens. There is no other store, and no format of
files to keep in step with them.

## How a refresh goes

`syncs/refreshing.py`, one scope after the other:

1. Its reader in `world/`, such as `confluence.py` or `worklog.py`, lists what the source shows:
   for each document its ref, and a revision that changes when the document does.
2. Copy compares that with what it holds, and says which documents to read.
3. The reader fetches these, a few at once, and makes a `Document` of each: its title, its parts,
   who wrote them and when.
4. For each, in one transaction: Copy keeps it, Search cuts it into passages, Person takes note
   of whom it names. One that cannot be read is counted, and the others go on, until so many
   fail in a row that the source itself must be at fault.
5. When all of the scope came, Copy marks as gone what the source shows no more, and the scope
   is known whole as of now. Else it keeps its age, and says why.
6. At the end, if Consent agrees to the model's server, the model says what each new passage
   means, and Search keeps it.

## How a question goes

`syncs/asking.py`:

1. Evaluation keeps the question, with what it is narrowed to, for the day when I say what answers
   it, also where it is then refused.
2. If Consent agrees, the model says what the question means; if not, the answer says that only
   words were looked for.
3. Copy says how old each scope is: Answer begins with what could not be looked at. From here to
   the end, all is read as at one moment.
4. What the question is narrowed to is made into tags: Person turns a name into what one
   person is known by, Search checks that a status or a label exists.
5. Search finds passages by their words and by their meaning, and joins the two orders.
6. Answer quotes them, the best first, until it is full, and says what is left over.

## Where a change goes

- **Another kind of source**: a reader in `world/`, with the methods of `Reader` in
  `world/sources.py`, and one line of the table there. No concept changes.
- **Another cut of the texts, or another order of the passages**: `search/` alone.
- **Another fact of a document**, such as a priority: the reader gives it, and a question can be
  narrowed by it at once. No other code knows its name.
- **How long an answer is**: `ROOM`, in `answer/`. Five pages reckon with it, and are changed with
  it: [the first copy](../tutorials/first-copy.md), [ask from a shell](../how-to/shell.md), [a
  model on this machine](../how-to/local-model.md), [why that model](local-models.md) and [the
  trade-offs](trade-offs.md).
- **What a word means**: the entry first, which only the owner of the project accepts, then the
  code of its folder.

## What holds it

- `four-loops check` reads each entry, has a solver look for a case that breaks its claims, and
  refuses an import from one concept to another. four-loops is a program of the owner's that is
  not published yet; whoever has it not goes by what is below.
- Import Linter, by three contracts in `pyproject.toml`: the order of the folders; that a reader
  of a source knows the documents of Copy and no other concept; that no concept imports what
  reaches the network, the disk or another program.
- Ruff, by the names that `ruff.toml` bans: `world/` alone opens a database or reads the clock.
  No tool sees a concept that opens a file through a path that it was given: a review must.
- Each claim of an entry is named by the test that holds it, and a test of its own refuses a claim
  without one, or a test that names a claim which is no more. The tests call a concept by its
  interface, or the whole program from outside, with an invented office in `tests/office.py` in the
  place of the sites, the model and the machine.
