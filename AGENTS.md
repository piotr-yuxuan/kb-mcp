# Instructions for coding agents

A copy, on one person's machine, of what they can read in Confluence, Jira Cloud, a work
log and an archive of conversations, served to coding agents over MCP. The repository is
meant to become public: never commit an employer's name, a site URL other than the
sandbox's, identifiers or content. Fixtures come only from the sandbox site or are
invented for it, as `tests/fixtures/worklog/`, `sandbox/worklog/` and `sandbox/chat/` are,
never from a real site or employer; `sandbox/corpus/`, `sandbox/jira/`, `sandbox/worklog/`
and `sandbox/chat/` are the fixtures of a fictional company, never this project's docs.

## Workflow

The program is being written again from its concepts, on the branch `concepts`, in the
worktree `.worktree/concepts`; make no other worktree for it. Its plan is the owner's
brief, `docs/work/concepts-brief.md` in the primary checkout, approved as it stands: read
it before you change anything. It is the plan that the skill `workflow:plans` asks for,
and that skill's invariants hold; write no other plan, critic, estimate or script of
checks. What the brief says of features, reviews and size rules here. Where you cannot read
it, as in a fresh clone, change nothing before you have asked the owner.

- `docs/work/` stands in the primary checkout alone. It is git-ignored and never
  committed, and no text of it is copied into a tracked file. But for the brief, its records
  are history, never a contract. Once this work has merged, plans are again
  `docs/work/plans/NNN-slug.md`, each beside its `NNN-checks.sh`; parked ones are under
  `docs/work/held/`, done ones under `docs/work/changelog/`.
- Checks, `four-loops check` before each commit, and these in full before each review and
  each merge:
  - `uv run ruff check` and `uv run ruff format --check`;
  - `uv run lint-imports`;
  - `uv run pytest -n 4`, on four workers by pytest-xdist, to keep a laptop cool, where CI
    spreads over every core;
  - `uv run --with-requirements sandbox/seed_corpus.py --with pytest pytest sandbox`,
    which needs pandoc on `PATH`.
- The old program is at the tag `before-rewrite`, and is no model for the new one. Write
  new code from the entry of its concept, which is `CONCEPT.proposed.md` until the owner has
  accepted it, the hand-written pages of `docs/reference/` and [the
  trade-offs](docs/explanation/trade-offs.md), never from an old module. [The shape of the
  code](docs/explanation/code-layout.md) shows the new one in a page.
- Why each decision was taken, and what it costs, is in [the
  trade-offs](docs/explanation/trade-offs.md); the formats of what is stored, in [the data
  layout](docs/reference/data-layout.md). Only the reader of a source reads its JSON, and
  only one module knows the site's HTML.
- `src/` aims at 12,000 lines of code, 70 files and 160 types. That is a direction, and no
  check holds it: say where the count stands at the end of each step.
- A new page goes in the folder of `docs/` named by its Diataxis kind, and [the
  map](docs/README.md) links it in the commit that writes it. The reference of the
  commands and of the server's tools is generated from the code: after changing one, run
  `uv run python -m tests.reference_pages` and commit the pages it rewrites; else the
  reference test fails, naming them.
- Messages: an error or a refusal says what was wrong, the value or the valid ones, and
  what to do next; none is shortened to save lines.
- After this work has merged, a quality plan, one that improves what agents receive or
  what it costs them, has its lines under `src/` estimated before its approval by three
  estimators that read the plan and the documents, never the code; from the second such
  plan on, their median is scaled by the ratio that the last one measured. Its checks fail
  above that figure plus 20% or plus 50 lines, whichever is more; only the user raises it.
  Its record gives the ratio of its measured lines to the median.
- At most three review rounds.

## The concepts

Each concept has one entry, `CONCEPT.md`, in its folder; once the owner has accepted it,
it alone says what the concept means, and [the words of this
project](#the-words-of-this-project), below, say how it is read and changed. That section is
written by `four-loops`, a program of the owner's that is not published yet: it reads the
entries, tries their claims, and watches what one concept imports of another. Where it is not
installed, say so, and go by the contracts of import-linter.

- The concepts are being settled anew. Until the owner accepts the entry that takes a word
  over, [the concepts page](docs/reference/concepts.md) says what the word meant in the
  old code: it is material for the entries, and binds neither how many concepts there are
  nor where one ends. A definition leaves that page in the step that accepts its entry.
- No concept is defined by a source's own words, such as Confluence's space tree: every
  source is an equal.
- Definitions are timeless: an entry says what a word means, and not what changed.
- Tests take their expectations from the entries, the trade-offs and the reference written
  by hand, never from the implementation nor from a page generated from it, such as the
  commands and the tools.

## Layout

The top-level folders; [the map](docs/README.md) lists the pages. What each folder of the
package is for, what may import what, and which tool holds that, is in [the shape of the
code](docs/explanation/code-layout.md).

```
src/kb_mcp/  the package
tests/       the tests and their fixtures
sandbox/     the fictional company seeded into the sandbox site, and its tests
scripts/     release.py, which CD runs to release the commit that CI checked;
             evaluate.command, which Finder opens to run evaluate.py's evaluations;
             bring_old_copy.py, which leaves once the owner has run it, with its test
docs/        the pages, a folder for each Diataxis kind
docs/work/   plans, their checks and notes, and the roadmap; not tracked
.claude/     the hook, the skills and the agents of four-loops
.github/     the workflows of CI and CD, the code owners, the security policy
```

## Sandbox credentials

`atlassian-test-credientials.sops.json`, at the root of the primary checkout, holds the
sandbox site, account email and API token, encrypted with sops, under the generic names
`ATLASSIAN_SITE`, `ATLASSIAN_EMAIL` and `ATLASSIAN_API_TOKEN`. It is the user's own test
account, on the free plan, made for this. Agents may decrypt it and use its values against
the sandbox only, by `sops exec-env <absolute path> '<command>'`, the quoted command
mapping the names to the program's variables as [the
how-to](docs/how-to/sign-in.md#with-a-token) does, such as, from a worktree, once `kb-mcp
follow` has named the space MFS and the project PRB in the same `--data-dir`:

```bash
sops exec-env <primary-checkout>/atlassian-test-credientials.sops.json \
  'KB_MCP_SITE="$ATLASSIAN_SITE" \
  KB_MCP_SITE_EMAIL="$ATLASSIAN_EMAIL" \
  KB_MCP_SITE_TOKEN="$ATLASSIAN_API_TOKEN" \
  XDG_CONFIG_HOME=<scratch>/none \
  uv run kb-mcp refresh --yes --data-dir <scratch>/data'
```

Never commit a value, nor write one into a tracked file, a log or a command line. Never
sign in with a password: browser sign-ins, `sign-in` included, are the user's.

<!-- four-loops:page: written by `four-loops page` from the CONCEPT.md files; edit those, not this -->
## The words of this project

Each concept of this project is one idea, with one folder. Its entry, the `CONCEPT.md` of that folder, says
in the owner's words what it means: read it before you write there.

- Use each word for what it means here, in names, comments and conversation. For a word to avoid, say what
  stands beside it.
- Before you add a type or a function, look for the concept that already holds the idea, and extend it.
- Before you name a new type or function, run `four-loops ask <word>`: it says what the word means here and
  which names hold it.
- What is done in one concept is done there and nowhere else.
- No concept's folder imports another's. A reaction between concepts lives in `src/kb_mcp/syncs/`; a name, a path or
  another value without meaning lives in `src/kb_mcp/shared/`.
- A value with meaning stays in the concept whose actions produce it. Others reach it through a
  synchronization, never by a copy.
- Only the owner changes an entry, or its claims, `CONCEPT.als`. To propose a change, write the whole new text
  to `CONCEPT.proposed.md`, or `CONCEPT.proposed.als`, in the same folder, and ask the owner to run
  `four-loops accept <concept>`. Where such a file is there already, go on from it: it waits for the owner too.
  When an edit is refused with "File is in a directory that is denied by your permission settings", this is why.
- Before each commit, run `four-loops check` and mend every error. What awaits the owner is no error.

The concepts, each with its folder:

- **Answer** (`src/kb_mcp/answer/`): let whoever reads an answer, an agent above all, rely on what it quotes as far as it deserves and no further: know from where it comes and how old it is, take no order from it, and take no silence for proof that there is nothing. Avoid: response (say answer), result (say answer), cursor (say what is left over). Done only there: marking the words that come from a source, and saying whether nothing was found or something could not be looked at.
- **Consent** (`src/kb_mcp/consent/`): let the program send no text off this machine unless I have said yes to that in the same run, but for what a source needs in order to show me what I follow there, so that what I was given to read, and what I ask about it, stay with me. Avoid: permission (say consent), remote (say elsewhere). Done only there: saying whether the program may send text off this machine.
- **Copy** (`src/kb_mcp/copy/`): bring what I can read in different sources together on my own machine, and say how old each part of it is, so that nobody who relies on it has to go to each source again, or to guess whether it was looked at. Avoid: mirror (say copy, since it also holds what its source no longer shows), stale (say as of when), sync (say refresh), origin (say source). Done only there: saying which documents there are, how old a scope is, and that a document is gone.
- **Evaluation** (`src/kb_mcp/evaluation/`): know whether a change makes the answers to my own questions better before I live with it, instead of trusting that it sounds better. Avoid: benchmark (say evaluation), test (a test says that the program does what it promises). Done only there: saying whether one way of searching answers better than another.
- **Person** (`src/kb_mcp/person/`): know which names are of one human, so that a question about somebody reaches all that they wrote, said or took part in, under whatever names the sources know them, and nothing of somebody else's. Avoid: people (say persons, when they are counted), user (say person), account (say identity). Done only there: saying whether two names are of one human.
- **Search** (`src/kb_mcp/search/`): find, among more text than anybody can read, the few passages that answer a question, even when the question is asked in other words than theirs. Avoid: chunk (say passage), hit (say passage), score (two ways of finding give numbers that cannot be compared, so none is shown), embedding (say meaning). Done only there: cutting a text into passages, and saying which passage comes before which.
- **Sign-in** (`src/kb_mcp/sign_in/`): let the program read as me at a place that asks who I am, without my password, and without letting anybody else use what proves that it is me. Avoid: log in (say sign in), session (say sign-in), authenticate (say sign in), secret (say credential). Done only there: keeping what proves that it is me, and saying whether a site still takes it.
<!-- /four-loops:page -->
