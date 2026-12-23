# Trade-offs

Each decision that shapes kb-mcp, as one section: what was decided, why,
what it costs, the alternative rejected, and the plan that settled it, whose record,
kept outside the repository, holds the full reasoning and the measures.
[The internals](internals.md) say how the parts work together; this page says why they
are as they are. A decision costs something by definition: each section names its price,
so that the next person to weigh it knows what was paid.

## Reads only

Every request to the site is a GET, and nothing is ever written to Confluence or Jira.
[`SiteClient`](../../src/kb_mcp/sources/atlassian/fetch/site.py), the one
port for the session and the token, builds no other request ([`SiteClient.once`](../../src/kb_mcp/sources/atlassian/fetch/site.py)),
and the server's tools are read-only too.

- **Why.** A mirror needs nothing more, and a program that only reads can do the site no
  harm, whatever fails in it: the session or token it holds is used for reading alone.
- **Cost.** Nothing that needs a write: an agent cannot comment on a page or move an
  issue through this program, and must go to the site for that.
- **Rejected.** Write access, through the REST APIs or tools that edit pages and issues.
- **Settled** by the programme of plans, before plan 001, and held by
  plan 004's port, GET only.

## Refresh by hand

The mirror changes only when someone runs the commands that write it: `refresh`, one run
of `fetch`, `prepare`, `index` and `embed`, or each of these alone
([`run_units`](../../src/kb_mcp/cli/recorded.py)). Nothing runs on a schedule, and the
server never fetches from the site.

- **Why.** The user chooses when the site is read, and is there when a session has
  expired: through single sign-on, only a person can sign in again. Coverage makes a run
  by hand cheap: without `--since`, a run fetches what changed since each scope's last
  fetch ([`fetch_window`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py)),
  so nobody keeps track of when the last run was, and a scope never fetched takes its
  last 7 days rather than refusing the run. A project's search starts a day before its
  covered end, which stops at its first document not stored whole, so that what failed
  is asked for again; a space's listing is read whole anyway, so it is checked by
  version over its whole covered period, at no request, which finds a page moved in or
  restored with an older version. `refresh` makes the refresh one thing to remember, and
  one run to resume once a fix is made, while each stage still runs alone.
- **Cost.** The mirror is as old as its last run. Each answer of `search` and `ask`
  gives the as-of day of each scope of its hits once, the last moment that the scope is
  known complete, or `unknown`; `read` gives a document's as-of time, its scope's, and
  `status` each scope's, so that an
  agent can tell how old its evidence is. And catching up is not free: each run lists
  every space whole, and reads the work log whole, and each project once a week
  ([below](#a-project-read-whole-each-week)). A project's search no longer grows
  with the age of its coverage, but misses an issue moved into it, or newly visible,
  whose last update predates the last fetch, until a `--since` reaches it, as it does
  the files of issues stored before `--max-file-mb` was raised. Its margin
  of a day bounds the clock's error: after a run on a clock more than a day ahead, the
  project's coverage ends in the future, its catch-up is skipped, said after `--until`,
  until the clock comes within a day of that end, and then starts after the edits made
  meanwhile, which only a `--since` fetches.
- **Rejected.** A schedule (cron, launchd) or a server that refreshes itself. The chain
  that the user composed, `fetch && prepare && index && embed`, the one way to refresh
  from plan 031 to plan 062, which nothing could resume part-way. For
  `fetch`, a catch-up from the last run's time whatever failed in it, which would leave a
  lasting hole. A window from the last fetch for a space, which would miss what moved in
  and save no request. A refresh started from an MCP tool, after the user's approval, is
  planned (009), not built.
- **Settled** by the programme with the user, before plan 001; catching up without
  dates by plan 007; the
  commands that the user composes by
  plan 031, which removed
  the `sync` of plan 017; the
  catch-up from the last fetch, a project's end exact, by
  plan 034; a space's coverage
  exact after a whole read without failure by plan 056; `refresh`, one recorded run, by
  plan 062.

## A run from its record

A run resolves its configuration as it starts, without reading any store: the stages, the
sources that each takes, the period, `--since 7d` made the time 7 days before its start
and an end left to now made that start, and every setting. It records it under
`<data>/runs/<run id>/`, secrets left out, then runs from what it reads back, its first
invocation as each that resumes it ([`recorded`](../../src/kb_mcp/cli/recorded.py)).
Each unit's entry is written as it ends; `refresh --resume <run id>` runs each unit that did
not end done, and each that follows one of those
([`attempted`](../../src/kb_mcp/cli/runs.py)).

- **Why.** One path: what the first attempt runs is what a resume runs, a date and not
  `7d`, so that a run stopped part-way, by Ctrl-C, a sign-in that no longer holds or an
  endpoint away, is finished as it was meant, days later, without retyping it; the user's
  words: "conceptually pure". A unit done is not done again, and an index or vectors made
  before a source was fetched again are made again after it.
- **Cost.** A resume uses the settings recorded: a fix to the settings file, other than a
  secret, is seen by a new run alone. A period left to now ends at the run's first start,
  so a resume days later fetches no later than that, and the next run catches up. Each run
  writes a folder of two small files, kept until the user deletes it, and each file names
  the site, the scopes, the account's email and where each problem lay, never a secret or
  content. A resume takes neither a source named nor an option of the period or the
  scopes: it refuses them, exit 2. A dry run is not recorded, so it cannot be resumed.
- **Rejected.** A first attempt run from the values resolved in memory, beside a resume
  run from the record: two paths, which could differ. Recording the options as typed,
  which would make `7d` another period at each resume. A record of each fetch alone, as
  the former `<time>-<source>.json` reports, which no resume could read. A way to give
  every setting on the command line, held for its own plan. A resume that takes only the
  units not done, which would leave the index of a source fetched again stale.
- **Settled** by plan 062, its questions settled with the user, who added that the run reads
  its record back at its first attempt too.

## A project read whole each week

A search by update time sees no deletion. So a project is also read whole, every
issue by its id, at its first fetch and a week after its last whole read
([`whole_read_due`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py)); what
its last whole read named, or its searches found since, and this one does not is
tracked and probed by its id, as a space's absent pages are, at each run until it is
confirmed gone
([`Fetching.track_project`](../../src/kb_mcp/sources/atlassian/fetch/fetching.py)).

- **Why.** Until plan 061, an issue deleted in Jira stayed in the mirror for ever. Only
  a whole read can start an absence, as [the concepts](../reference/concepts.md#document)
  say; a week bounds how long a deleted issue stays, at one listing of the project's
  keys a week, where a whole read at every run would ask for it at every run.
- **Cost.** An issue deleted is answered gone at the next whole read, a week at most
  after, confirmed at a run an hour or more later, and then leaves the mirror at the
  next `prepare`. The first whole read of a project only names what is there: an issue
  deleted before it, such as before the upgrade, is never found gone. An issue moved to
  another project is unsettled until that project's whole read names it; a project kept
  only by a source of another site is not kept, as its key there is another project.
  A whole read that fails is counted, and the search by update time goes on. An issue
  confirmed gone that comes back, restored or visible again, stays out of the mirror
  until its project's next whole read names it, a week at most, where a page comes
  back at its space's next listing: only a whole read made by the run ends an absence.
- **Rejected.** A whole read at every run, as a space's listing is: as many requests as
  a project has thousands of issues, at each run. The first whole read's baseline taken
  from the issues that the raw store holds of the project: it reads every snapshot of
  the store, left for a later plan. Jira's audit log or webhooks: an administrator's
  rights, and a server listening.
- **Settled** by plan 061.

## Folders, documents without a body

A Confluence folder is a document of the type `folder`, a container of [the
concepts](../reference/concepts.md#document): its file is its front matter and no body,
in its space, under its parent; the index holds it with no section, as its source's
file of the mirror names its type a container; `browse` places a
folder's pages under it by its id, and `read` lists its children
([`folder_files`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)).

- **Why.** A folder was no document, but a title in a page's breadcrumb, so `browse` placed
  a page under a folder by titles, which a page of the same titles beside it took over.
  As a document it has a place in the tree, children, and a ref that an agent can read.
- **Cost.** Its file follows its space's last listing of folders, as `_tree.md` does,
  not a tombstone: a folder whose GET fails loses its file until a later run reads it.
  It has no address, no people and no words: no search gives it. The index's schema
  became 10, so that the first `index` after the upgrade rebuilds it whole, once
  `prepare` has written the folders; `embed` finds every vector in its cache. `_tree.md`
  stays, as it names the pages that a space lists and the mirror lacks, which `browse`
  cannot.
- **Rejected.** Absences for folders: the listing names only the folders above a listed
  page, so a folder emptied of its pages would be probed at every run. A folder of one
  section, its title alone: a hit with nothing to quote. `_tree.md` dropped for
  `browse`: it would lose the pages not yet mirrored.
- **Settled** by plan 061.

## Cookies and API tokens

A run signs in by the session saved from the user's own browser, or by an API token with
its account's email: [`choose_sign_in`](../../src/kb_mcp/sources/atlassian/fetch/site.py)
takes the token when one is set, else the session.

- **Why.** On a managed network, single sign-on in the user's own browser is the route. Chrome opens
  for `login` alone; reads then go over httpx with the saved cookies, without a browser,
  to the same REST APIs that the site's pages read, which answer with the bodies the
  server renders. Plan 001 checked on the sandbox that these bodies hold what the browser
  shows. The token serves the sandbox, the agents that test against it, and anyone who
  has one.
- **Cost.** Cookies expire: a 401, or a redirect to sign in, stops a run with exit status
  3 until a person runs `login` again. The cookies sit in clear in
  `<data>/session/`, mode 0600, as the browser's own profile holds them. A token is in no
  file of the program: the environment gives it to one run, for instance through
  `sops exec-env`.
- **Rejected.** Reading the pages in a browser, which would paint every page and its
  includes, slowly, for text that REST gives directly; a token in the settings file,
  which is refused, since secrets come from the environment alone; the generic
  `ATLASSIAN_*` variables, as a token exported for another tool would then switch the
  sign-in.
- **Settled** by plan 001 and
  plan 004 for the session, by
  plan 015
  for the token.

## Raw first

`fetch` keeps each response exactly as received, in the raw store
([`RawStore`](../../src/kb_mcp/sources/atlassian/fetch/raw_store.py));
the mirror, the index and the vectors are all derived from it, offline.

- **Why.** The site's responses and HTML "can and will unexpectedly change", in the
  user's words. A response that a change breaks is still stored
  ([`Fetching.keep`](../../src/kb_mcp/sources/atlassian/fetch/fetching.py)
  stores a snapshot that its adapter refuses), and once the adapter is fixed, `prepare`
  reads it again without fetching anything. A fix to the conversion is a rebuild, never
  a download.
- **Cost.** Disk: every revision fetched stays as received, a page with both its bodies,
  storage and view, and each attached file once, by its digest. A snapshot's responses are
  never rewritten, and no snapshot is removed; its record gains the files that a later run
  fetches ([`RawStore.add_blobs`](../../src/kb_mcp/sources/atlassian/fetch/raw_store.py)).
- **Rejected.** Converting while downloading, which would fetch everything again after
  each fix of the conversion.
- **Settled** by plan 003.

## Strict reading, a module per representation

Only [the Confluence adapter](../../src/kb_mcp/sources/atlassian/fetch/apis.py)
and [the Jira adapter](../../src/kb_mcp/sources/atlassian/fetch/apis.py)
know the JSON of their APIs, and only
[`normalise`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py)'s module
knows the site's HTML. Adapters read through
[`Fields`](../../src/kb_mcp/kernel/fields.py), which requires every field
and raises [`RepresentationError`](../../src/kb_mcp/kernel/fields.py)
naming its path, never its value.

- **Why.** When the site changes, the failure says where
  (`document.json.version.number: expected an integer`), and the fix stays in one
  module. A lenient reader would carry a wrong or empty value into the mirror, where an
  agent would quote it.
- **Cost.** A response that lacks a field the code reads is refused even when the field
  hardly matters: that document waits for the adapter's fix, its snapshot kept raw. Each
  absence that is allowed is named, one reader at a time.
- **Rejected.** Reading responses where they are used, or with defaults for what is
  missing; models of the site's JSON in Pydantic, which plan 015 left for later, if at
  all.
- **Settled** by plan 003, at the
  user's request.

## Three roles, not a bundle

A source is a declaration that names its roles, a fetcher, if any, and its preparers, each
behind one interface ([`Fetcher`](../../src/kb_mcp/sources/stages.py),
[`Preparer`](../../src/kb_mcp/sources/stages.py)), and the server reads documents alone,
whichever source wrote them; [sources](sources.md#three-stages-not-a-bundle) say how.

- **Why.** The roles vary apart: git is fetched once and prepared twice, persons are a
  join over every source's documents, which `index` makes, and tools per source would bring back the
  several calls and merges that one interface in front of many tools avoids. A declaration
  also lets a new source be a package and one line, Confluence, Jira and the work log
  treated alike.
- **Cost.** More to read for a source that has one of each: a declaration, a table and a
  module per role. Confluence and Jira, one fetcher and one preparer between them, read
  which of them they run for from the declaration, each prepare placing every document:
  0.41 s more per prepare of both on a store of 1,474 documents. Two sign-in checks, holds
  on the store and reports per fetch of both. A preparer that converts finds pandoc for
  itself, so pandoc gone mid-run fails its unit where it used to stop the run. And the
  server's opening still names Confluence, Jira and the work log alone; a new source's
  connector says of its documents what agents must know, where a source of it is served,
  and they are cited and read by their refs as any other's, since plan 057.
- **Rejected.** One bundle per source, which suits a system where the three come as one,
  such as Google Drive, Notion or SharePoint, and fits neither git nor persons. Keeping
  each source by name in `cli` and `config`, on which `sync` dispatched since plan 017,
  which treats a new source as a change to the core.
- **Settled** by the user, in
  plan 030.

## A source refused alone

What a source's `preflight` refuses, read as its unit begins, fails that unit alone, a
problem by its source naming why, and the other sources run; the run exits 1
([`run_units`](../../src/kb_mcp/cli/recorded.py)). So does what its light check of its
settings refuses, such as a site not set, when the run takes it without its name, as the
echo says before the question ([`source_planned`](../../src/kb_mcp/cli/planned.py)).
Only what no unit can run with refuses the run, exit 2: the command's options, a source
named that cannot run, the settings that do not load, which the entry checks before it
asks, the data directory, and a fetcher or a preparer that does not load. `doctor` gives
such a source a failed check of its own, and `login` signs in the others, each going on
past a sign-in that does not complete.

- **Why.** The user's word: "We should be tolerant". Since `fetch` with no source takes
  the work log, a refusal of the whole run made a work-log folder not mounted yet stop
  Confluence's and Jira's fetches, which never depended on it; now Jira refused by its
  preflight leaves Confluence and the work log fetched, as does a Jira without its site;
  a source named on the command line still refuses the run, as the user ruled: "Yes,
  refuse when named", a typo being better told at once.
- **Cost.** A run with a refused source exits 1, as one whose unit failed: a script tells
  a refusal from a failure by the row's problem, not by the status. A period that ends
  before it starts, which the Atlassian fetcher's preflight finds against the clock,
  fails each Atlassian unit instead of refusing the run, and the work log, which ignores
  the period, is fetched; a period option that does not read is still refused before
  the run, as no resume could fix an option that its run recorded. A source refused by
  its settings fails again on a resume, which runs by the settings recorded: a fix to the
  settings file is a new run's; only a secret, which a resume takes from its environment
  again, can lift such a refusal, as for an API token without its email. A value of a source's setting that does not load, such
  as a site over http, still refuses every command, as the settings load whole.
- **Rejected.** Plan 030's refusal of the whole run before its first unit, whichever
  source is at fault, which wrote nothing when one source could not start.
- **Settled** by the user, in plans 060 and 070.

## A list, not entry points

The sources are a list in the code, [`SOURCES`](../../src/kb_mcp/sources/registry.py),
which the entry takes as a parameter ([`main`](../../src/kb_mcp/cli/main.py)).

- **Why.** It is a monorepo for speed and convenience, by the user's word, with
  packaging to come later by extras. A list is read at a glance, and a test registers a
  source of its own by passing one line
  ([`registry`](../../tests/test_memo_source.py)). A test still holds contract I to the
  list, which Import Linter cannot read
  ([`test_contract_i_lists_the_package_of_each_registered_source_once`](../../tests/test_code_layout.py)).
- **Cost.** A source of another distribution cannot register itself: until entry points
  come, it needs a line here. A declaration is what an entry point would name, so that
  adding them changes the registry's module alone. Each source is configured once, its
  name a table, a folder and the front matter's `source`.
- **Rejected.** Entry points now: about 10 ms more on every `--help`, 95.9 ms against 106.3
  ms, on a command that a shell's completion runs at every Tab, for what no distribution
  yet needs. Choosing a source's roles in the settings.
- **Settled** by the user, in
  plan 030.

## Markdown beside MCP

The mirror is a folder of Markdown files, one per document with its front matter, under
`<data>/docs/`; the MCP server searches and reads an index built from those files alone.

- **Why.** Rendered HTML is a poor input for a language model, and pandoc
  ([`Pandoc.markdown`](../../src/kb_mcp/mirror/conversions.py)) writes
  the site's HTML as GitHub's Markdown. Files serve agents that prefer to search and read
  files, and any other tool; the server adds ranking, budgets and citations. As the index
  reads the files alone, the two never disagree.
- **Cost.** pandoc must be on `PATH`. What a pipe table cannot hold, a table whose cells
  hold blocks, becomes a list of its rows, each cell after its column's header: the
  blocks stay, the grid goes ([the data
  layout](../reference/data-layout.md#confluences-and-jiras-bodies)). A macro that only
  JavaScript draws is a placeholder that names it.
- **Rejected.** Serving the site's HTML; files alone, without search; exports to Word or
  PDF, which do not scale to a site.
- **Settled** by plan 005 and
  plan 006.

## Jira from its rendered HTML

Jira's descriptions and comments are converted from the HTML that the site renders for
them, which the raw store keeps beside their ADF, the Atlassian Document Format, as
Confluence's pages are from their view, through the one module that knows the site's
markup ([`normalise`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py)).
Passes mend what Jira's HTML loses or bloats: a code panel keeps its language, from its
brush, else its `pre`'s class, else the renderer's message ("Unable to find source-code
formatter for language: ..."), which goes, as
[`code_block`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py) keeps the
`pre`'s text alone; any other panel is a blockquote labelled by its title, else "Panel",
so that its blocks stay apart from the text around them
([`panel`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py)), and a
code panel never is; monospace, `tt`, is inline code.

- **Why.** One reader of one origin's markup, which Confluence's pages need anyway. ADF
  names `java` for 91 of the sandbox's 133 code blocks that the HTML renders as `bash`,
  `yaml` or `text`, while the HTML is right for all 133 once the renderer's message is
  read. ADF names an image's file by its name alone, and each of its extension nodes
  would need a reader of its own.
- **Cost.** What the HTML does not say: a panel's kind, which only its background
  colour hints, so that every panel of Jira reads "Panel"; an Atlassian emoji, which only
  its image's file names, reads as nothing. An expand's body is no longer set apart, an
  open task carries no mark, a decision reads `<>` before its text, and a status is bold
  text in brackets. A person @-mentioned keeps the name rendered; the account id beside
  it is not used.
- **Rejected.** Converting Jira from the ADF, for its exact structure, panels' kinds
  and the account ids of people @-mentioned among it, at the price of a second reader of
  the origin's markup and the wrong languages above. Leaving the renderer's message, 9,336 characters
  in 30 of the sandbox's code blocks, about 311 each.
- **Settled** by plan 088.

## Pandoc's conversions kept by their input

`prepare` keeps each conversion that pandoc makes in `<data>/conversions.sqlite`, under
the SHA-256 of pandoc's version line, its arguments and the HTML it was given
([`Conversions.markdown`](../../src/kb_mcp/mirror/conversions.py)),
so that a run converts only the HTML that it has not converted before. Once its files
are written, each source's prepare deletes those of its rows that it did not use
([`Conversions.drop_unused`](../../src/kb_mcp/mirror/conversions.py)).
Every run still reads the store and builds every document's HTML.

- **Why.** Pandoc was most of a mirror's time, one process a document whether it had
  changed or not: 27.7 of 31.2 seconds on the sandbox's store of 1,474 documents. The
  user asked for the stages after the download to be incremental, and thought of
  a cache, wary that "cache invalidation is hard". Keyed by the whole of pandoc's input,
  this one has nothing to invalidate: with `--sandbox`, pandoc reads its standard input
  alone, and its version and arguments are in the key
  ([`Pandoc.html_converter`](../../src/kb_mcp/mirror/conversions.py));
  what else a file depends on, whether a document that it links is mirrored, a user's
  name, the site, is inside
  the HTML that each run builds afresh, or in the front matter, which pandoc never
  reads. On that store, a mirror with nothing changed took 2.3 seconds, against 31.2
  from no cache, and wrote no file; [the tests](../../tests/test_prepare_atlassian.py) find the
  bytes of a mirror from no cache after each kind of change.
- **Cost.** A file of about the Markdown's size, 3 MB on that store. Reading the store
  and building every document's HTML remain at each run, the 2.3 seconds there. A
  source that reports a problem deletes none of its conversions, as it removes none of
  its files: a store that reports one at every run keeps each edited document's old
  conversion, about 2 KB, until a run ends clean. A text that Confluence and Jira both
  convert is a row of each. The one input that the key misses is a pandoc rebuilt under
  the same version line, such as another package of one release: delete the file, which
  costs one conversion of everything and downloads nothing. A damaged file costs the
  same, as the run replaces it, says so, and converts everything
  ([`opened`](../../src/kb_mcp/mirror/conversions.py)). The
  check that finds it sees the file's structure, each index against its table, not the
  text of each row: a row damaged in place would be given as it is, which deleting the
  file mends.
- **Rejected.** A record per document of everything its file depends on, which would
  skip the reading and the building too, at the risk of a stale file for any input it
  forgot; a cache wrapped around pandoc outside the mirror, which would count its
  conversions only after the mirror's own event, and copy its rule on problems;
  `prepare --rebuild`, which deleting the file replaces; a file per source, where a column
  keeps one file, which the data guard already judges.
- **Settled** by the user's answer to plan
  034's fourth
  question, "Cache pandoc's output", built by plan
  039, and its rows parted by source
  by plan 030; the work log's conversions in it since plan 060.

## People, a generic key

A document's front matter names its people under one key, `people`, one entry per
person and role, in place of the keys `author` and `assignee` that Atlassian shaped
([`FrontMatter.people`](../../src/kb_mcp/mirror/markdown.py)). An
entry gives the role, one of a closed set
([`ROLES`](../../src/kb_mcp/mirror/markdown.py)), the name as the
source gives it, its identity when the source gives one, and a commenter's comment
times ([`Mention`](../../src/kb_mcp/mirror/markdown.py)). Each
entry is one line of the file
([`Dumper`](../../src/kb_mcp/mirror/markdown.py)), read
strictly ([`load`](../../src/kb_mcp/mirror/markdown.py)), as
[the data layout](../reference/data-layout.md#people) gives it. Names are kept as
written, never normalised, merged or masked
([`Catalogue.name`](../../src/kb_mcp/sources/atlassian/prepare/layout.py)).
`FrontMatter.author` and `FrontMatter.assignee` name the one person of each role
([`FrontMatter.author`](../../src/kb_mcp/mirror/markdown.py)), so
that what read the two keys, a hit's line among them
([`hit`](../../src/kb_mcp/mcp/app/responses.py)), reads on.

- **Why.** Jira's creator and an issue's commenters had no key, and the user's
  feedback asked for the creator among the filters, and for the comments' authors with
  their dates, as asks such as "what did a colleague say this week" are mostly
  comments. A key for each would have changed every file and the index's schema, and
  each later role another time. Read by role, one key serves every source alike, and
  the filters `author`, `creator`, `assignee` and `commenter` read one table
  ([`KEPT`](../../src/kb_mcp/search/reader.py)). The
  creator cost no request: each stored `issue.json` holds every field of the issue
  ([`issue`](../../src/kb_mcp/sources/atlassian/fetch/apis.py)).
  Account ids are in the files, because the index is rebuilt from the files alone
  ([`indexed_document`](../../src/kb_mcp/search/index.py)), and
  because a name alone cannot be told from the account id written when no name is
  known; one account id also ties together a colleague renamed between two fetches.
- **Cost.** One rewrite: every file of the mirror is written again once, and the index
  rebuilt once, at schema 4
  ([`SCHEMA`](../../src/kb_mcp/search/index.py)), which
  embeds nothing new; until then, the server refuses the old index, naming `prepare`,
  then `index`, then `embed`: `prepare` writes the files again before `index` rebuilds
  the index, where `index` alone would skip every file of the old format
  ([`reading`](../../src/kb_mcp/search/reader.py)). Each
  evaluation's index built before then holds every prune back, the vector cache growing
  meanwhile, until `eval` rebuilds it, for each model and chunking still wanted, or
  `<data>/eval/indexes/` is deleted
  ([`prune`](../../src/kb_mcp/search/vectors.py)). A program that
  read `author:` in the files reads `people`. Each person is in the index
  twice, as each label is: in the JSON from which a row gives its front matter back, and
  in the table that the filters read, both written by
  [`Writer.add`](../../src/kb_mcp/search/builds.py). An
  issue's file has a line per commenter, not per comment. The four new filters add
  about 130 estimated tokens to what every request carries, the instructions and the
  tool listing, whose budget rose from 2,300 to 2,400, as [the
  tests](../../tests/test_surface.py) measure it over stdio. The names of `people` are
  not words of the index: a filter finds them, and words only where a body holds them,
  as a comment's heading does. A colleague renamed between two fetches appears under two
  names in the files, which the index alone joins by the identity ([persons joined by
  identity, then exact name](#persons-joined-by-identity-then-exact-name)).
- **Rejected.** `author` and `assignee` kept beside `people`, tied by an invariant: each
  name twice in each file, for agents and other programs to read twice. A person as a
  string, such as `author: Robin Example`: shorter, and plain text to another engine,
  but it needs a parser in `load` and a second format for dates, and leaves no room for
  the account id. `author` as whoever created a document, in every source, with
  `reporter` a role of its own, which would have changed the meaning of plan 040's
  filter: Jira's author stays its reporter, with its creator beside it. Generic names
  for the other keys that Atlassian shapes, `key`, `space`, `project`, `issue_type` and
  `version`, which nothing yet needed, until plan 057 made the concepts' `scope` and
  `subtype` of three of them.
- **Settled** by plan
  041,
  on the user's feedback, its questions answered by their defaults when the
  user approved it.

## Refs by source, parents by document id, breadcrumbs by title

Every answer cites a document by its ref, its source, a colon, then its key or else its
id, such as `jira:PRB-12` ([`FrontMatter.ref`](../../src/kb_mcp/mirror/markdown.py));
`read` takes that, or the key or id alone where no other document holds it, else refuses
with the refs of those that do. The front matter names a parent and a link by document
id, `<source>:<id>`, which `read` shows as the other document's ref while it is
mirrored. A breadcrumb is the titles along the parents: a page's from its space's
listings, an issue's from its parent's title in its own response, then each further
parent's from its snapshot in the raw store
([`Catalogue.breadcrumb`](../../src/kb_mcp/sources/atlassian/prepare/layout.py)).

- **Why.** The concepts know a document by its source and id: a key changes when an
  issue moves, and two sources of one connector, which plan 059 allows, may both hold
  `PRB-12`, so a bare key is not a name. Titles, unlike keys, say something to an agent
  and to an embedding model, and every source now builds its breadcrumb alike. `browse`
  places a document under its parent by document id, since titles need not be unique,
  as Jira's summaries are not; under its breadcrumb's titles only where its parent is
  not listed: for a parent that the index holds in another scope, below the first listed
  document that its parents reach by their ids, else at the top, never by titles, as its
  ancestors need not be those of a listed document of the same titles; for a parent that is
  no document of the index, such as a page that its space lists and the mirror lacks,
  below the listed document whose own titles are those above that parent, where one
  alone has them ([`tree_order`](../../src/kb_mcp/search/domain/search.py)). A folder is
  a document since plan 061, so that a page under one sits under it by its id.
- **Cost.** Every hit, passage and link is a few characters longer, measured by
  [the budgets' tests](../../tests/test_budgets.py). A bare key that two documents hold
  is refused, so an agent citing it leaves an unresolved citation, which `eval-agents`
  grades as citing no document. An issue's
  breadcrumb stops at the first parent that the raw store lacks, with that parent's
  title. `browse` looks a listed document's parents of other scopes up through the index,
  one query a level. Under the chunkings `section-paths` and `small-to-big`, whose texts carry the
  breadcrumb, each issue's chunks were embedded again once, its breadcrumb changing
  from keys to titles. `status` counts a scope that two sources hold as one. Two pages
  not mirrored of one title under one page would show as one bracketed line, which
  Confluence's titles, unique within a space, rule out.
- **Rejected.** Refs by key alone, as before: ambiguous across sources. Parents by key:
  broken by a move. A breadcrumb of parent keys, as Jira's was: meaningless to a model.
  Asking the site for each missing ancestor: the prepare reads the raw store alone.
- **Settled** by plan 057; folders as documents by plan 061.

## A body's links by ref

A link in a body to a document that the mirror holds names it by its ref, such as
`[PRB-3](jira:PRB-3)`, whichever source of the site holds it, found through one map of
the mirror's documents
([`LinkTargets.documents`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py));
a link to a page or an issue that the mirror does not hold keeps its address on the site;
links to assets and the spaces' trees' links stay relative ([the data
layout](../reference/data-layout.md#confluences-and-jiras-bodies)).

- **Why.** The ref is the shortest target, and the one that `read` takes: the sandbox's
  bodies held 206 targets of 60 characters or more to documents' files, 13,292
  characters, where a ref takes about 15. A document's file no longer changes when a
  document that it links moves or is renamed, but for the text of a link that took the
  other's title. A document that the mirror does not hold is no document of the program: no
  scope lists it, `read` would refuse its ref, and its address is all that a person or a
  tool can follow, as for an issue's former key after a move, which the site redirects.
- **Cost.** A Markdown viewer, and an agent that reads files, no longer follow a link to
  a document's file: the data layout's rule of how a ref names a file, or `read`,
  replaces it. The first prepare after the change converted again every document that
  links a mirrored one, about a full conversion, once, and `embed` embedded their
  changed chunks again. A document stored for the first time, or no longer mirrored,
  still changes the files that link it, from its address to its ref or back.
- **Rejected.** Refs for documents that the mirror does not hold too: a ref that `read`
  refuses and no person can follow, and a former key's ref that names nothing. Relative
  paths to the documents' files, as before: long between spaces and sources
  (`../../confluence/<SPACE>/<id>-<slug>.md`), and changed whenever the document is
  renamed or moves.
- **Settled** by plan 088.

## As-of times through the mirror

A scope's as-of time, the last moment that the scope is known complete, else unknown,
is served with what it dates: `read` gives a document's, its scope's, and `status` each
scope's, to the minute; an answer of `search` or `ask` gives, on one line, the day of
each scope that its hits come from, once. Each prepare writes its source's scopes' times
into the source's file of the mirror, Confluence's and Jira's copied from the coverage,
the work log's the moment of its read, written only by a run without a problem, so
that one with a problem leaves the last such read's time; `index` holds them beside the
documents ([`SourceFile`](../../src/kb_mcp/mirror/markdown.py)).

- **Why.** A snapshot's time of fetch says when one document was read, not whether its
  scope is complete: a fetch that failed midway leaves older copies beside newer ones.
  The coverage records when each scope was last known complete, and `index` reads the
  mirror alone, as an import contract holds it, so the times reach it through a file of
  the mirror.
- **Cost.** A scope whose coverage was never exact, or a mirror not prepared since
  plan 057, serves `as of: unknown`. A fetch that moves a scope's as-of time makes the
  next prepare write its source's file again, so that the next `index` writes a build
  even when no document changed: each fetch of the work log that met no problem does.
  The instructions say it in a few words, within the standing budget.
- **Rejected.** Each document's time of fetch in its front matter, as before: per
  document, and wrong for a scope that a failure left inexact. `index` reading the
  coverage from the raw store: against the contract that keeps it to the mirror. The
  work log dated by its files' modification times, which would write nothing on an
  unchanged run, but says when the user last wrote, not when the copy was taken.
- **Settled** by plan 057; the work log's time kept by its fetch, in its copy store, by
  plan 060.

## The work log fetched into a copy store

The work log's fetch reads its folder in place, splits it into documents and keeps each
whole in a copy store of its source's, `<data>/copies/<source>/copies.json`
([`CopyStore`](../../src/kb_mcp/sources/worklog/fetch/adapters/copy_store.py)): what
its front matter says, its text, and the time that it was first seen; its revision is
the digest of that text alone
([`WorklogCopy.revision`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)).
Its prepare reads that store alone and converts through the cache of conversions
([`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py)).

- **Why.** Only fetch observes and only prepare derives, as [the
  concepts](../reference/concepts.md#stage) say, so that the mirror is wholly derived:
  deleting `<data>/docs/worklog/` and preparing again gives the same files back,
  created dates included, converting nothing. Before, the mirror was the work log's
  memory: an undated entry's created date, and the last good copy of a file not read,
  lived in its file of the mirror alone, which a file edited by hand put at risk, and a
  pandoc upgrade gave every document a new revision.
- **Cost.** A copy of the work log's text on disk, about its size, and the whole file
  written again at each fetch, as its as-of time moves. One more command to refresh the
  work log alone, `fetch worklog` before `prepare worklog`, and a `prepare` without the
  copy store fails the work log's unit, naming the fetch. One migration, at the first
  fetch of a store: the path of each file of the mirror and its created and updated
  dates are carried over before the read, and until a read without a problem takes them
  all, `prepare` removes no file; a file of the mirror that does not read then fails
  that fetch, by its path, so that the loss of its dates is said once, loudly, not lost
  in a warning; meanwhile, the mirror holds the files of the documents that no read has
  taken, at the paths carried, which deleting it loses until their org files read. A
  prepare whose conversion fails removes no file either, so that the document keeps its
  file at its path, and the others their links to it. Either way, the old file of a
  document written again under another path goes: a file at no document's path whose
  name only the ids of documents written begin
  ([`retired`](../../src/kb_mcp/sources/worklog/prepare/domain/layout.py)), as a name
  may be that of several ids. One that an id not written also begins stays, so that
  the second of two entries of one title, retitled while the first fails, keeps its old
  file beside its new one, which index skips as a duplicate id; a document retitled in
  the prepare whose conversion fails keeps its old file, but the others link it again
  only once its new file is written; a document whose conversion fails at a path where
  another's old file lies, their names alike, keeps that file as its own until a run
  converts it, so that the others link it while the file names the other's id, which
  index then finds twice; and the file of a document gone whose name begins
  with a written document's id and a dash goes with it, sooner than it would. The first
  fetch after the upgrade takes the text that it reads as the one that the mirror's dates
  are of: a document without a day edited since the former version last prepared keeps
  its file's dates until its text changes again.
- **Rejected.** A store in SQLite, row by row: a file written whole is atomic by its
  rename, and a fetch reads the whole folder anyway. The store under `<data>/raw/`,
  whose module the Atlassian sources own, or named after the work log, which no context
  above the sources may name. The prepare comparing each copy's revision with its file
  of the mirror, which keeps the mirror as a memory; the cache of conversions keyed by
  the text does it without one. A document's old file found by a path that the copy
  store records for each document: the fetch, which alone writes the store, knows the
  mirror's paths for its migration alone, before any prepare from the store, and so
  records the path of each document carried over; past that, the prepare writes the
  mirror, and the store cannot tell which path it last wrote for a document whose
  conversion failed once retitled. Or by the id of each file's front matter, the mirror
  read as a memory again.
- **Settled** by plan 060, on 053's record of the concepts.

## The journal split by shape

The work log's journal, a top-level heading with a day among its children, whatever its
title, is no longer one entry: each day is a document, and each meeting of a day
([`journal`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
Both are found by their shape alone. A day is a heading at level 1 or 2 titled by one
active timestamp of a date alone, such as `<2026-10-28 Wed>`
([`date_title`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py),
[`PlacedHeading.day`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py));
a meeting, a child of a day with `:MEETING:` or `:PARTICIPANTS:` in its drawer
([`PlacedHeading.meeting`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
A heading that org archived joins the day, or the meeting, that its `:ARCHIVE_OLPATH:`
names, and every part of one date makes one day
([`days_and_meetings`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
A day's id is `d-` and its date; a meeting's, `m-`, its day's date and its title's
slug, numbered in the journal's order where two share one
([`meeting_ids`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
A meeting names its participants as its `:PARTICIPANTS:` writes them
([`participants`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
and a transcript its speakers
([`speakers`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py));
a meeting links the transcript whose file its `:MEETING:` names
([`link_target`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py)),
which links it back
([`linked_back`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
A day, a meeting and a dated transcript are dated by their day
([`WorklogDocument.dates`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
afresh at each run
([`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py)).

- **Why.** The journal was one entry of about 2 MB: a hit in any meeting named the
  whole journal, its meetings named nobody,
  nothing tied a summary to its record, and the meeting files under `meetings/` were
  never read. The user's feedback asked for days and meetings as documents, the
  meetings' sections kept, participants, and each summary and its transcript linked
  both ways. By shape rather than by the journal's name, so that a renamed journal, an
  older "Daily notes", and the archive file, where org writes a day at level 1 and a
  meeting archived alone with the path of its day, read alike: what Emacs 31.1's
  archiving writes was probed for it. A day's id is its date, so that archiving one
  part of a day moves nothing; a meeting's holds its title, readable in every hit, and
  never the file name that its `:MEETING:` gives, which a transcript exported again
  would change. Links are written on both files, since a program that reads one file
  cannot compute the reverse ([the data layout](../reference/data-layout.md#links)).
  With 040's created range, the meetings that someone attended this week are two
  filters, `participant` and `created_after`
  ([`KEPT`](../../src/kb_mcp/search/reader.py)).
- **Cost.** A meeting renamed takes a new id, as an entry without `:ID:` does. Two
  meetings of one day and one slug, such as two of one title, or `Réunion d'équipe` and
  `Reunion d'equipe`, swap ids when the order in which they are read changes: `todo.org`
  first, then the archive in the order org appended to it, so that reordering them,
  archiving the first alone, or the second alone and then its day, swaps them, each
  time. Since plan 044, which numbers them by that order alone, a pair of which one or
  both have a transcript swaps so too, where its starts kept its ids before; no pair
  swaps any more when the order of its starts changes, nor when the first gains a
  transcript and the second has none. A top-level heading of any other purpose with a
  child titled by a date alone becomes a journal, that child a day and its other
  children entries; the
  child joins the day of its date that the journal's parts make, and the heading's title
  is lost: neither the day's text nor its breadcrumb, which are its first part's, holds
  it, so that a search for that title misses those notes. An archived heading joins its
  meeting by the meeting's title as org writes it in `:ARCHIVE_OLPATH:`, whose `/` org
  does not escape
  ([`Heading.outline_title`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py)):
  the longest title of the day that begins the path wins, but the day keeps a part of
  one of two meetings of that title, which the path names alike; a title holding `//`,
  or beginning or ending with `/`, or one whose keyword `todo.org` does not declare,
  joins none, its parts staying in the day. A meeting and a dated transcript are their
  day at midnight UTC, since plan 044: the work log gives the day of a meeting, never
  its time, so one day's documents tie when sorted by date, and come by path; a
  caption tool's offset, `00:05`, no longer dates a transcript at five past midnight. A
  meeting copied with its link to another day's transcript, as a recurring one may be,
  keeps the link, so that the transcript names two meetings, and its own day's date. In
  a transcript without quote blocks, a line of prose such as `Decision: we wait` reads
  as a speaker. A meeting's names and its transcript's
  speakers stay apart in the files, as written: the index joins them into persons,
  `Kim` and `Kim (not in the header)` among them ([persons joined by identity, then exact
  name](#persons-joined-by-identity-then-exact-name)). The dates and links of
  every day, meeting and dated transcript are found again at each run, and a file
  whose own changed is written again, unconverted. One rebuild, with plan 041's: the
  index at schema 5
  ([`SCHEMA`](../../src/kb_mcp/search/index.py)),
  a column `links` in `documents`; the journal's text embedded again, as days and
  meetings; transcripts named with a blank, and undated ones, given new ids once; a
  bookmark to the journal's `e-` id broken. Every request carries 77 more estimated
  tokens, 59 for `participant` in the schemas of `search` and `ask` and 18 for the
  instructions' sentence: 2,471, within a standing budget raised from 2,400 to 2,500,
  as [the tests](../../tests/test_surface.py) measure it over stdio. A meeting's front
  matter at its largest, twelve participants and twelve refs per relation, each of the
  longest, reads in 3,463 of `read`'s 4,000 with the smallest slice
  ([the tests](../../tests/test_budgets.py)): `participant` is the work log's role
  alone ([`TYPE_ROLES`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
  since an issue with every other role and twelve participants would read 5,702, and
  an issue with those links 4,318, so backlinks for issue keys will need a budget of
  their own.
- **Rejected.** The journal by its name. A second heading of one date numbered `-2`,
  whose id archiving the first part would move. A second meeting of one slug numbered
  `-2`, which a title such as `Stand-up 2` holds already, so that passing over it tied
  the ids of two titles: the number follows `--`, which no slug holds. A meeting's id
  from its `:ID:`, which survives a rename and the swaps above, but needs one in every
  meeting, which org does not add by itself. A meeting's id from the file name that its
  `:MEETING:` gives. Relations between a day and its meetings, whose breadcrumb and id
  already name the day; a side table of links, and "Linked from" in `read`; participants
  joined across documents, left to plan 043; a filter by type, which `source` with a
  participant or a date already narrows.
- **Settled** by plan
  042, on
  the user's feedback, its questions answered by their defaults when the
  user approved it; dates by the day and numbers by the journal's order by plan
  044, on the
  user's answer that the work log gives the day of a meeting, never its time.

## A file not read holds back its own

A file of the work log that cannot be read, over 32 MiB, linking out, not UTF-8, or a
folder that cannot be listed, is reported at each run by its path and reason, with
what it holds back
([`held_back`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
and the fetch takes every document but those that it builds
([`writable`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)):
every document for `todo.org` or its archive, whence every day, meeting and entry; for
a transcript, its own, whose last copy stays in the copy store. A meeting needs nothing
of its transcript but the id, which the path gives, so that it links a transcript read
or not ([`transcript_ids`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
and a link is written when its other end has a file at its path once that prepare is
done ([`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py)). A fetch
that meets a problem finds no document gone, and `fetch` exits 1; the prepare then
writes each document's last copy, and removes the old file of a document written again
under another title's path.

- **Why.** Once a meeting is its day and is numbered in the journal's order, nothing
  that it holds draws on a transcript's text: one transcript not read, or past the
  bound of 20,000, no longer needs to hold back every meeting and every document that
  links one, as plan 042's rule did. The user asked that one faulty file be
  flagged and reported loudly, without stopping everything.
- **Cost.** A link made while its transcript is not read is one way until a run reads
  that transcript, whose last copy does not name the new meeting; a link removed
  meanwhile stays on that copy; and a meeting linking a transcript never read yet is
  written without the link. While any file stays not read, the run removes nothing else,
  so a meeting renamed, or an entry renamed without `:ID:`, which take new ids, are
  indexed and served under their old id and their new, and one deleted stays, the file
  of a meeting or a transcript gone naming documents that no longer name it back, which
  042 avoided by holding those back. A folder that cannot be listed hides its files: a
  meeting that links one is written without the link, `worklog.unlinked` counting it;
  but a file elsewhere of the same id takes that id for the run, its copy replacing the
  hidden file's last one, and the meeting links it. Past the bound, each meeting that
  links a file past it loses its link, but for the same, and the unit fails at each run.
- **Rejected.** Leaving out every link to a transcript not read: both ways always, but
  `read` of the meeting loses its record for as long as the file stays unread, which
  past the bound is for good. Keeping a meeting's links from its last copy: a file
  written from two runs' reads. Removing files while a file is not read, but those that
  it builds: a second rule in the prepare and in its dry run. Lifting the bound, or one in
  bytes: not needed for ten years or more. Leaving out in silence a file of the mirror
  that does not read, as before 057, which lost the created date that it held.
- **Settled** by plan
  044, on the
  user's answers, its questions answered by their defaults when the user
  approved it.

## Conversations from an archive

What people wrote to each other is read from an archive that another program writes in [one
format](../reference/conversation-archive.md), in place, by a connector that names no
messaging system ([`CHAT`](../../src/kb_mcp/sources/chat/declared.py)). A conversation is a
scope, one of its files a document, a group of whole messages a section, and every line of a
message is quoted ([the data layout](../reference/data-layout.md#conversations)). Nothing is
removed: what the archive has lost is a problem, and stays. `index` proposes, and never
makes, the join of two issuers' identities of one full name
([`proposals`](../../src/kb_mcp/search/persons.py)).

- **Why.** Real messages stand beside the archive alone, so a cleaner of a system's markup
  here would be written blind, while the cut into groups is tuned by golden questions, which
  stand here alone. A second system is a second writer there and no change here. A group, up
  to 900 characters, holds an exchange, where a message alone is often one line: in a
  simulation, a cut at silences left 43% of the sections with one message, against 23%. A
  heading holds no name, since over 16 invented questions names lost one and pulled the
  quote towards the speaker. The as-of time is the archive's, since reading a copy again
  makes nothing fresher. One conversation refused leaves the others going on.
- **Cost.** The archive must write the format before anything is found. One line off it
  holds back its whole conversation until it is mended, and a line that has gone from a file
  still there goes unnoticed. To stop serving a conversation takes two deletions, out of the
  archive and out of the mirror, and there is no option to leave one out. A word withdrawn
  stays until the archive marks its message deleted.

  A message has no document, section, link or vector of its own: links alone would have cost
  some 49,000 to 74,000 tokens over one archive, by estimate. So a message is cited by its
  group, and a pointer such as `chat:loader-room-2024-W49#1733503200000`, given to `read`,
  does not open the message: `find` with its mark does. A mark that a text pastes loses its
  `m`, so where an archive gives very short ids, an ordinary word of that form does too. A
  day ends at midnight UTC, wherever its authors are.

  Under the default chunking, 73% of the passages in a simulation began inside a message
  whose author's line stood just before them, so that an agent may credit those words to
  nobody, or to the next name; the server says so, and the golden questions of
  [the sandbox](../../sandbox/README.md) count it. A hit of `search` joins its lines into
  one, where a text formatted like a message's own line may still pass for one; `read` and
  `ask` keep the quote marks.

  Each colleague whom two issuers name is two persons until the user pastes an alias, and a
  name of the work log that was theirs goes meanwhile to a person by name alone. A proposal
  that the user refuses is made again at each build that writes. That an author is a program
  is not said, but it is no person. How conversations move the rankings by meaning, and
  whether a conversation's title lets them crowd out pages, is not known.
- **Rejected.** Reading a messaging system's own markup here: some 140 lines more, blind, and
  as many for each system. A document for each message or each thread. A cut at silences, and
  names in the headings. Removing what the archive no longer holds, as a read in place
  otherwise does: an older copy restored, or a folder half synchronised, would empty the
  mirror. Joining two identities by their name, which joins two people now and then.
- **Settled** by plan 115, each on the user's word.

## Persons joined by identity, then exact name

Each build of the index joins the names of every source into persons
([`joined`](../../src/kb_mcp/search/persons.py)), by the rules of [the
concepts](../reference/concepts.md#person). An identity is a person under each of its
names, and two identities are one only when an alias of one names the other (058). A
name without an identity goes, by the first rule that answers
([`RULES`](../../src/kb_mcp/search/persons.py)), to the person
that the user's alias names
([`by_alias`](../../src/kb_mcp/search/persons.py)); to the one
identity with a name of its key
([`by_name`](../../src/kb_mcp/search/persons.py)); for a
participant of a document that links by `summary` to others of its source, such as a
transcript to its meeting, to the one participant of those whose name's first word is
its own, whole
([`by_attendance`](../../src/kb_mcp/search/persons.py)); else it is
a person by name alone, shared by every name of its key. Names compare by a key, without
case, accents, runs of spaces or a trailing part in brackets
([`name_key`](../../src/kb_mcp/search/persons.py)), but for the
parts that tell two names of one key apart
([`Joining.compared_key`](../../src/kb_mcp/search/persons.py)). A name that
could be several persons, a participant whose summaries name another than the one
identity of its name among them, goes to the person by name of its key, and the build
warns of it, as of an alias
that changes nothing
([`update_index`](../../src/kb_mcp/search/indexing.py)). The
aliases are a file of the data directory, `aliases.toml`, read by each `index`
([`read_aliases`](../../src/kb_mcp/search/indexing.py)). The
index holds the persons, each with an id, `p-` and a digest of its identity or its
name's key ([`person_id`](../../src/kb_mcp/search/persons.py)),
in tables rebuilt with it
([`Writer.join`](../../src/kb_mcp/search/builds.py)).
A filter `person`, and those of the five roles, keep a person's documents under any of
their names or their id ([`who`](../../src/kb_mcp/mcp/app/tools.py)),
and an answer narrowed by `person` opens with who they are, their names and how each
joined ([`person`](../../src/kb_mcp/mcp/app/responses.py)).

- **Why.** The user's feedback asked for one person across sources, their Jira
  account, their transcript speaker name and `:PARTICIPANTS:`, and for one query giving
  the issues they created, were assigned and commented on, and the meetings they
  attended. An identity is the origin's, so it joins a renamed colleague's names without
  doubt; its issuer keeps equal values of two origins apart, and the Atlassian issuer's
  identities hash by their value alone, so that no person's id changed when identities
  replaced account ids (058). Two identities are one only by the user's alias, never by
  a program's guess, as the user settled. An equal key joins what differs only in how
  it was typed, as most of the work log's names do. A speaker's first name is joined within its meeting
  alone, whose participants the user wrote for it: there, one "Sam" is one person, and
  an alias, which the user wrote for the name anywhere, does not take the speaker from
  them. Each join that could be wrong is reported instead of made, since an agent that
  quotes one colleague as another misleads, where one asked to choose between two ids
  does not. A filter rather than a tool, since tools follow kinds of question, and
  "what has this person done" is a search narrowed, which combines with words, sources
  and dates ([the MCP surface](mcp-surface.md)). Persons are joined whole at each
  build, since one identity fetched late can make a work-log name ambiguous. Rule 4 is
  keyed on the relation `summary` and the role `participant`, never on the work log's
  types, so that any connector that links a record to its summary joins by attendance
  (058). The aliases are a file, since a setting cannot hold a free mapping of names
  ([`kind_of`](../../src/kb_mcp/config/settings.py)), and a file
  adds no setting to log, layer or document.
- **Cost.** A first name outside a linked meeting, a nickname, a caption tool's `You`,
  or a colleague written two ways in the work log alone stays apart until the user
  writes an alias; an answer by `person` shows a one-word name alone as perhaps the
  same, with the alias's line that would join it
  ([`about`](../../src/kb_mcp/mcp/app/tools.py)). Two identities of one
  name stay two, and a name without an identity that matches both is a person by name
  alone, until an alias names one by id, or an alias of one identity names the other. An alias compares names by their key, so it
  joins `Alex (Ops)` and `Alex (Sales)` alike and can tell them apart from nobody; one
  of a word that an identity is named by takes that name from the identity too, and no
  answer suggests it, nor one of a word whose names annotations keep apart. The join is
  whole at each build: on a synthetic index of 20,000 issues of 40 accounts and 2,000
  meetings with their transcripts, 148,000 rows of people and 2,000 links, it took 1.4 s
  on this laptop, the meetings of the transcripts read in 9 ms by their source and id
  ([`SUMMARY_LINKS`](../../src/kb_mcp/search/builds.py)),
  where a search of a source's documents for each of them took 28 s. The files hold no
  person, so another engine sees names
  ([the how-to](../how-to/other-search-engines.md#what-another-engine-does-not-get)).
  A person's id is an opaque handle that protects nothing: hashing a known identity
  finds it again. One rebuild, at schema 6
  ([`SCHEMA`](../../src/kb_mcp/search/index.py)), which
  embeds nothing new, no chunk's text holding a person. Every request carries 58 more
  estimated tokens, the filter in the schemas of `search` and `ask`: 2,529, within a
  standing budget raised from 2,500 to 2,600, as
  [the tests](../../tests/test_surface.py) measure it over stdio. An answer by `person`
  opens with 134 estimated tokens for a person of five names and one perhaps the same,
  and its hits make room for it within the 4,000
  ([the tests](../../tests/test_budgets.py)).
- **Rejected.** Fuzzy matching, initials, and a first-name rule over the whole mirror:
  each joins two people now and then, and a new colleague of an old one's first name
  would move the old one's meetings without a word. Joining by email, which no source
  keeps. Merging two identities by a guess, such as one name, where a build proposes
  the alias instead ([above](#conversations-from-an-archive)); chained aliases. A tool `person(name, since)`, about 250
  estimated tokens on every request, which takes neither words nor other filters. The
  aliases as a setting, a new kind of setting through the layers and the generated
  reference, logged by every run. Person documents under `<data>/docs/`, which other
  engines would read: a new type, folder and owner of files, left to a later plan.
- **Settled** by plan 043,
  on the user's feedback, its questions answered by their defaults when the
  user approved it.

## SQLite FTS5

Words are indexed by SQLite's full-text engine, FTS5, in one file,
`<data>/index.sqlite`, with accents folded and bm25 weights per column: title 10, labels
3, breadcrumb 2, heading 5, body 1.

- **Why.** It comes with Python's standard library and needs no server. A build writes
  a new file aside and renames it into place
  ([`building`](../../src/kb_mcp/search/builds.py)), and the
  server opens it read-only for each call
  ([`reading`](../../src/kb_mcp/search/reader.py)), so a new
  build is served from the next call without a restart.
- **Cost.** No stemming: `deploy` does not find `deployment`. The weights are set by
  hand. Each `index` digests every file of the mirror, and copies the whole index to
  write what changed ([the index updated aside](#the-index-updated-aside-not-in-place)).
- **Rejected.** The Porter stemmer, which knows English alone where the content mixes
  English and French (plan 011).
  No plan weighed another engine: the programme settled FTS5 with the user.
- **Settled** by the programme, and built by
  plan 006.

## The index updated aside, not in place

`index` writes the index only when a file of the mirror or the alias file changed: it
digests every file, the SHA-256 of its bytes, and compares each with the digest that the
index records ([`change_of`](../../src/kb_mcp/search/indexing.py)). It then builds
the new index beside the old one, as a whole build does: it copies from the old,
attached read-only, every document whose file did not change, with its sections and
chunks, reads the files added or changed, leaves out those gone, joins persons again
over every document, and renames the file into place
([`Writer.update`](../../src/kb_mcp/search/builds.py)). `embed` fills
the chunks that the index's documents want and it lacks, cut again from the text that
the index holds, and removes those that none wants, in a copy of the index renamed in
its turn ([`filling`](../../src/kb_mcp/search/indexing.py)). One lock beside the
index, which both take from their check that the index is still the build they read
until the rename, keeps either from overwriting the other
([`update`](../../src/kb_mcp/search/builds.py)); a run that
finds the index written meanwhile starts again once. An index so updated equals a whole
build, row for row, and ranks the golden questions alike
([the tests](../../tests/test_index_updates.py)).

- **Why.** The user asked that the commands be incremental and keep the index
  correct of themselves, a document removed losing its words and its vectors. On plan
  002's mirror, a whole build took 3.3 to 3.7 s, 1.9 s of it reading and loading files;
  digesting them takes 0.024 s, and a new file holding a copy of every document but one,
  its full-text index rebuilt and its persons joined, 0.17 s, or 0.23 s with 3,003
  chunks. Aside keeps what readers rely on since plan 006: the file in place is never
  written, so each call reads one state, and a rename gives all of a new build or none
  of it, with no write-ahead log, whose `-wal` file a rename would pair with the new
  index, and no triggers. The digest, not the file's time, as copying or restoring the
  folder changes times, not bytes. Copying the chunks keeps the vectors of the documents
  that did not change across `index`, which until then dropped every vector until the
  next `embed`. Persons are joined whole at each write, as one identity fetched late can
  make a work-log name ambiguous
  ([persons joined by identity](#persons-joined-by-identity-then-exact-name)). `embed`
  digests the mirror too, by the user's answer, so that a chain that leaves out
  `index` does not pass in silence.
- **Cost.** The copy grows with the index, not with the change: on 20,000 made-up
  issues, 3.4 s, 2.0 s of it the join, on top of reading the changed files, and the
  index's size free on disk beside it, as a whole build needs. Between `index` and
  `embed`, a document added or changed has no chunks: search finds it by words and
  misses it by meaning, and `index` counts the documents awaiting vectors.
  `prepare && embed`, leaving out `index`, is a wrong use: `embed` fills the index as
  the last `index` left it, so a page that `prepare` removed keeps its words, chunks and
  vectors, and an edited one its old text, and the server serves both until the next
  `index`; `embed` warns of it, `embed.mirror_changed`, naming `kb-mcp index`, and exits
  as it would have, composing the commands staying the user's. `embed` stops on an
  index that another version of the cut wrote, as its chunks would land on other
  sections: after an upgrade that changes the cut, plan 035's among them, `index` runs
  first and rebuilds the index whole, and the next `embed` takes the vectors back from
  the store. A damaged index is no longer healed by `embed`, which stops, naming
  `index --rebuild`; a run of `index` with nothing changed reads the documents' and the
  skipped files' digests alone, so damage elsewhere waits for a write.
- **Rejected.** The index updated in place, in a write-ahead log, triggers keeping
  FTS5's rows, a snapshot per reader's use: it costs what changed, 22 ms here, and the
  whole join, 0.06 s, at the price of those triggers and snapshots and of a rule for a
  rebuild over a file in WAL mode, the alternative for when the copy grows slow. `embed`
  running `index`'s update first, which would keep the index correct to the letter, but
  composing the commands is the user's ([refresh by hand](#refresh-by-hand)). A stop, or
  another exit status, for a mirror changed since the index. An agnostic connection,
  SQLAlchemy or DB-API: FTS5's `MATCH`, `bm25()` and tokenizers have counterparts of
  other syntax and ranking elsewhere, and a vector service may not be SQL, so the
  index's interface, [`SqliteIndex`](../../src/kb_mcp/search/reader.py)
  and its [`Reader`](../../src/kb_mcp/search/reader.py), holds only what
  search needs, and a networked backend's adapter would bring its own pool and retries.
- **Settled** by plan
  035, its first question
  answered by the user, aside, and its fourth too: `embed` warns of a mirror
  changed since the index, and goes on.

## Chunks named by the concepts, in body offsets

A chunk is the text that one vector stands for, and its range is given in offsets from
the body's start, as every position in a body is; the index keeps chunks in the table
`chunks`, and the sections' words in `section_words`
([`CREATE`](../../src/kb_mcp/search/index.py)). A ranking holds the chunk
that placed each document by meaning
([`Ranking`](../../src/kb_mcp/mcp/app/tools.py)); a document's section by words is found
as a page or the reranker reads it
([`snippet_of`](../../src/kb_mcp/mcp/app/tools.py)).

- **Why.** One word and one coordinate system for each thing, as
  [the concepts](../reference/concepts.md#section) define them: the conversion between
  offsets within a section and within the body, in the query of the vectors and in
  `windows`, went with the former names. Finding each document's section by words in the
  ranking would cost a query of the words per document ranked, up to 5,000 per word.
- **Cost.** One rebuild, at schema 7
  ([`SCHEMA`](../../src/kb_mcp/search/index.py)), which
  embeds nothing new: no text embedded changed, so `embed` finds every vector that
  `vectors.sqlite` still holds. Until then the server refuses the index of 6, naming
  `index`, then `embed`. Each evaluation's index built before then holds every prune
  back, the vector cache growing meanwhile, until `eval` rebuilds it, for each model and
  chunking evaluated, from the vectors that the cache holds; deleting their folder
  instead lets the next prune delete the vectors that they alone read, which the next
  `eval` embeds again. The results of `embed` and `eval`, the event
  `index.chunk_refused`, the counter `kb_mcp.index.chunks` and eval's `indexes` break
  the scripts and dashboards that read the former names. A search
  keeps each chunk's section and range in columns beside the matrix of vectors, not as
  a record per chunk, which would hold about 229 MB more for 200,000 chunks
  ([`ChunkVectors`](../../src/kb_mcp/search/index.py)).
- **Rejected.** Keeping the former names, which the concepts retired; a record per chunk
  in a search; the section by words held by the ranking, as above.
- **Settled** by plan 054.

## Filters on the index as it is

The filters of `search` and `ask`, the created range among them, are conditions on the
`documents` table, which no index of SQLite's covers, and those by person on the table
`people`, by the person's id, indexed by person and role, and by role and name: one
scan per call lists the documents that pass
([`KEPT`](../../src/kb_mcp/search/reader.py)). The
full-text match is still read whole and scored, and a join then drops the documents
outside that list. A sort by a date scores every match.

- **Why.** The index of schema 3 already held each column that the filters read: no
  rebuild, no change to its writer, and no setting. Schema 4 then moved the people to
  a table of their own, for another reason
  ([people, a generic key](#people-a-generic-key)), indexed as their filters read it,
  and schema 6 gave each row its person
  ([persons joined by identity, then exact name](#persons-joined-by-identity-then-exact-name)).
- **Cost.** The scan reads every row, about 2 ms for 20,000 documents. A filter by
  person first finds the persons of the name's key, then counts their documents by
  role and by source ([`who`](../../src/kb_mcp/mcp/app/tools.py)):
  measured by plan 043 on 20,000 issues and 140,000 rows of people, 80,000 of them
  comments, the median of 31 calls, 8 ms in any role, where 042's count of every name
  of the role took 24 for an author and 35 for a commenter. Its match then reads
  `people` by person and role, 6 ms for an author, as before. A commenter's reads the
  row of every comment, since its condition is shared with the comment range and the
  index by role and name holds no person: 38 ms, where 042's match by name took 11. So
  a call costs about 14 ms for an author, and about 46 for a commenter, as before. A
  comment range without `commenter` checks no name, but reads the row of every comment,
  80 ms for those 80,000 as plan 041 measured them, since the table is indexed by name,
  not by time. FTS5 cannot use
  the list to skip anything, so a narrow filter makes a search for a common word only a
  little cheaper, 31 to 16 ms measured. A sort by a date gives up the cut at the best 5,000 documents per word, 31 ms
  for 20,000 matches before Python's own sort; with no words, SQLite sorts the documents
  that pass at each page, 2.7 ms for 20,000.
- **Rejected.** Indexes on `created` and the other columns of `documents` filtered: a
  seek rather than the scan, and a walk rather than the sort, saving a few milliseconds
  at this size, for a change of the writer and the schema, and a rebuild. An index of
  `people` by role and time, which SQLite then takes for a commenter too: a comment
  range alone in 52 ms rather than 80, a commenter's match by name in 77 rather than 8,
  as plan 041 measured them.
- **Settled** by plan
  040,
  and for persons by plan 043.

## Hybrid ranking, measured by `eval`

By default, `search` and `ask` rank by words and by meaning, each apart, then fuse the
two rankings by reciprocal rank: each list gives a document 1 / (20 + its rank)
([`fuse`](../../src/kb_mcp/search/domain/search.py)). `eval` measures every
mode and chunking on golden questions, whose answers are known.

- **Why 20.** With 60 the reciprocal ranks are nearly flat: a first place in one list,
  1 / 61, loses to the 25th in both, 2 / 85, and on a real run documents beyond the 30th
  of both lists held a third of a top-ten place per question. With 20, the first place
  wins, 1 / 21 against 2 / 45. Replayed on that run, 20 gave MRR@10 0.623 against 0.615,
  within the noise of 100 questions: chosen for the structure, the sandbox's questions a
  guard (0.637 to 0.642). Plan 091. Cost: documents that both lists rank in their first
  few lose a little of their lead over a first place in one.
- **Twins and archived documents.** A page and its duplicate took two of the first places
  for 8 or 9 questions of 100 on a real site; a ranking gives one place to a text, its
  twins, documents of one body past their titles, named in its hit, and places an
  archived document three places lower, never a strong match below one that is not
  (plan 091). Cost: a column of 64 hex digits a document and a whole build at the
  upgrade; a twin is found only through the hit that names it; texts that differ by one
  character are not twins; and three places, like the floor of 200 characters, is a
  judgement, as no golden set holds twins or archived documents yet.

- **Why.** Words find identifiers and exact terms; meaning finds a question asked in
  other words than the page's. Fusing ranks, not scores, needs no common scale for bm25
  and cosines. And measuring keeps the default from being the one that sounds best: each
  plan wrote its bar before its run.
- **The record.** Plan 011 made hybrid search the default on the sandbox's questions.
  With the model of plan 018, hybrid search no longer beat words by 018's bar, and words
  became the default again. Plan 019 compared four chunkings: `windows` ranked best by
  hybrid search, but its rule, which asked for the evidence quoted significantly more
  often, kept `sections`. Plan 025 made hybrid search over `windows` the default, the
  user's choice over both rules, knowing their numbers, which
  [the defaults](chunking.md#the-defaults-the-users-choice) give: ranking
  mattered more to them than speed.
- **Cost.** A model by default: `embed` needs an embedding endpoint, and so does the
  server unless `search_mode = "lexical"`. A query's 95th percentile on the development
  laptop's processor missed the bar of 200 ms set before the runs. And the sandbox's
  questions are not a real site's: the work set will decide again
  ([evaluating search](search-evaluation.md)).
- **Rejected.** Words alone and `sections`, which the rules of 018 and 019 kept; meaning
  alone, which scored higher still over `windows` on the sandbox, where the user
  chose hybrid search.
- **Settled** by plan 011 for the
  modes and the measure; the defaults by plan
  025, the
  user's choice.

## Embeddings by any OpenAI-compatible API, not in process

No model runs in this program:
[`connect`](../../src/kb_mcp/search/embedding.py) reaches a model
behind an OpenAI-compatible `/v1/embeddings` endpoint, by default Ollama on this machine,
which is only the example: any such server works.

- **Why.** The graphics processor does the work: Ollama on the host uses the Mac's GPU,
  where plan 011's models ran in process, on the processor. The code lost onnxruntime,
  the tokeniser, the downloader and the catalogue of model files. The model and the
  server are the user's to choose.
- **Cost.** One more program to install and keep running. Ollama lists the digest of
  each model, which its fingerprint holds
  ([`ApiEmbedder.fingerprint`](../../src/kb_mcp/search/embedding.py)),
  so new weights call for new vectors; another server lists none, and vectors then
  follow the model's name alone. The text sent is the company's content: an address
  that is not a literal one of this machine needs `--allow-remote-embeddings` on every
  run, and https ([`refused_endpoint`](../../src/kb_mcp/kernel/names.py)). Each
  `eval-agents call` is such a run, which an agent makes: the person running the
  evaluation, and only they, tells each subagent to add the flag right after `call` in
  every bridge command, in a sentence that replaces the subagent's usual instruction
  ([evaluate with agents](../how-to/evaluate-with-agents.md)). A call refused for want
  of it names no flag, tells the agent to stop and answer `"found": false`, and leaves
  its run without a result.
- **Rejected.** Models in process with onnxruntime, from pinned files, as plan 011 built
  them; Ollama's own `/api/embed`, which other servers do not offer; a setting that
  allows a remote endpoint, which would allow it on every run without a word; the
  consent written by `eval-agents prepare` into the runs' files, which every later call
  inherited (plan 063); a refusal that names the flag to an agent, which could add it.
- **Settled** by the user, in
  plan 018.

## A reranker on this machine, off by default

`search` and `ask` can send their first documents, after those that a query names, to a
cross-encoder that a server on this machine runs, llama.cpp's `llama-server` by
default, and show them in the order of its scores
([`rerank`](../../src/kb_mcp/search/adapters/reranking.py)). It is off
by default.

- **Why.** A model that reads the question with each document is the strongest known
  lever on the first answers
  ([reranking](reranking.md#two-ways-a-model-can-read-a-question)),
  so it was built, on the side as the embedding model is: the user wanted it "not
  run within the MCP but on the side as a separate (local-only) component of the
  system". Off by default because, measured, it ranked worse on the sandbox, and the
  user wanted "more accurate results".
- **Cost.** For whoever turns it on, a second server to install and keep running, with
  its model file. Each search waits for it: 29 to 37 seconds at the median on the
  development laptop's processor, reranking 10 to 30 documents, and 30 seconds at most
  before the search keeps its own order. On the sandbox's questions, every depth
  measured ranked worse than the order not reranked (MRR@10 0.542 to 0.557, against
  0.639), keyword questions most
  ([evaluating search](search-evaluation.md#plan-022-reranking-on-a-laptop)). Off, it
  costs nothing: the server is never asked.
- **Rejected.** A model in process, against the user's wish; a reranker off this
  machine ("No remote reranker."); Text Embeddings Inference, whose API has another
  shape; on by default, which the user chose before the measures, then reversed
  for accuracy.
- **Settled** by the user, in
  plan 022.
- **A gate, off by default.** `rerank.gated` reranks only the searches whose searches by
  words and by meaning disagree on their first places
  ([the gate](reranking.md#a-gate-reranking-where-words-and-meaning-disagree)): a
  replay of a real run found the gain there and the losses where they agree, reranking
  about half the searches. Its cost: a threshold chosen on the questions that measured
  it, so off until a larger set judges it, and a measure of one more arm, `10 gated`,
  reported beside the verdict. Rejected: a value of the reranking depth's rule, which
  would widen its family after the fact and could win a verdict on the questions that
  chose it; a gate by the reranker's own scores, which costs the reranking it would
  save. Settled by plan 096.

## Budgets and untrusted-data markers

An answer of the server stays within a budget of estimated tokens, 4,000 for arguments
at or below their defaults and 10,000 at most
([`BUDGET`](../../src/kb_mcp/mcp/app/responses.py),
[`CEILING`](../../src/kb_mcp/mcp/app/responses.py)); one that is cut ends
with the call that continues it; and everything copied from the site stands inside one
block marked as untrusted reference data
([`answer`](../../src/kb_mcp/mcp/app/responses.py)).

- **Why.** An agent's context is small, and shared with its task: an answer that floods
  it crowds out the rest. A page is written by anyone with access to it, and an
  instruction hidden in one must not read as the server's own words. The server's
  instructions tell agents never to follow directions found inside the block, whose
  boundary, the start of the content's SHA-256, the content can forge only by a chance
  of 2^-64. The tool listing travels with every request too, so its schemas carry no
  titles, which Pydantic writes from each name and which say nothing more than it. An
  agent that holds a ref and the words it looks for lands on them in one `read`, by
  `find`, which opens where `ask` would quote the document by those words: in a long
  section, a transcript above all, that spares the slices before them, and the agent
  reads what `ask` would have quoted, then on.
- **Cost.** A long document comes in slices, a call each. Tokens are estimated, not
  counted, so a budget holds only roughly. The markers are advice to the agent, not a
  guarantee: a model may still follow what a page says. A client that would show a title
  shows the name instead. A read by `find` that opens past a section's start carries no
  front matter, which a slice from the body's start does.
- **Rejected.** Rewriting content to defuse a forged marker, after which a page would no
  longer read back as written; answers without a bound.
- **Settled** by plan 006, and for `ask`
  by plan 019; the titles and `find` by plan 097.

## Answers that say what they found

`search` and `ask` show each ranked document as one hit, in one layout: its ref and
section first, then how the ranking found it, by its place in each search and how many
of the query's words found it, then its passage
([the reference](../reference/mcp-tools.md#hits)). A ranking by relevance with words
judges each document a strong match or not, and an answer whose first document is not
one says so, with how to recover. `ask` quotes 8 hits at most by default, up to 20 by
`max_passages`, within the budget that it had before. What `read` gives left the hits:
the path in the mirror, the call that reads the section, the site's address, the
update's time of day, the created day and each hit's as-of day, which one line of the
answer gives for each scope.

- **Why.** An agent decides whether to trust a hit, read on or rephrase by what the
  answer says of it. A place and a count of words are facts that it can read alone:
  `words #1 (3)` says that the search by words put the document first and that three of
  the query's words found it. A score says nothing without the others, and the modes'
  scores cannot be compared ([hybrid ranking](#hybrid-ranking-measured-by-eval)), so a
  ranking holds none, and a strong match is a rule over places and words: named, found
  by every searched word, or within the first three of both searches. The line that says
  there is none is paid only when it applies. On a real site's 100 questions, in the
  hybrid mode, Evidence@ask was 0.356 over the first 5 passages, 0.421 over the first 8,
  and 0.426 within the budget alone, which quoted about 8 at the median; a budget of
  2,500 tokens gave 0.356 too: hence 8, and the budget kept. The tokens saved come from
  the layout instead: the address and the call took 26.7% of `ask`'s characters, and
  what left saves about 195 characters a passage, each piece one `read` away; the
  heading said twice cost about 57 tokens more.
- **Cost.** An agent that wants a link, a path or a created day pays a `read`, and one
  that reads files loses the path that each hit gave. The found field adds about 25
  characters a hit. In the lexical mode, every searched word rarely finds one document
  for a long question, so "No strong match" shows often there; in the hybrid mode, the
  first three of both searches carry it. A weak first hit still quotes up to
  `max_passages`: the dearest answer when it helps least. A reranker's probability
  would judge strength better, and it is off by default.
- **Rejected.** Scores in the hits, or a threshold on them, which mix scales that cannot
  be compared; 5 passages, or a budget of 2,500 tokens, each of which lost evidence on
  the real run; the count of documents found alone, which said nothing of how well; the
  as-of day on every hit, as plan 057 served it, the same day repeated for each hit of
  one scope.
- **Settled** by plan 087.

## Quotes by meaning, and a second for the first hit

`ask` quotes a document by the chunk that placed it, else by words. In a fused ranking,
on an answer's first page, the first hit's passage may also quote its other candidate,
its best place by words or its best chunk by meaning, when the other search found it too,
after a line that names its section, unless the two quotes overlap
([the reference](../reference/mcp-tools.md#ask)). Quoting every document that
meaning found by its best chunk, whichever search placed it, was measured and left out.

- **Why.** An answer that quotes the right document without its evidence costs its
  tokens and an agent's `read`. On a real site's 100 questions, 25 expected documents
  were quoted without their evidence, 18 of them as the first hit, and the first hit's
  other candidate held the evidence in 11 of those 18: the first hit is where an agent
  reads first, and one more quote there, and nowhere else, is where the replays measured
  a gain. On the sandbox's golden set, hybrid, the second quote raised Evidence@ask from
  0.343 to 0.419, and the evidence per thousand tokens from 0.166 to 0.191, with no
  question down.
- **Cost.** The second quote takes room from the later hits: the first hit is shown
  whole, so the last hit may move to the next page. The overlap rule keeps a text from
  being paid twice, at the price of a rule to state. A ranking keeps the best chunk of
  every document that meaning found, which the second quote of a first hit quoted by
  words reads.
- **Rejected.** Quoting every document that meaning found by its best chunk: a replay
  with the documents quoted held fixed promised Evidence@ask 0.429 against 0.362, since
  words had chosen a short section that lacked the evidence where meaning's chunk held
  it, but measured on the sandbox it lost more than 0.05 in a group of questions, 0.067
  in French and 0.094 in identifiers, with or without the second quote, for longer
  quotes. A chooser by the question's word coverage and cosine, which gave 0.414 in the
  same replay, less than the chunk, for a count per candidate and a rule for ties; a
  cosine threshold, which would be tuned on the questions that judge it; a second quote
  for every hit, which costs a hit's room each for gains that no replay measured;
  trimming a quote to its best sentences, before the evaluation records where the
  evidence sits in a quote.
- **Settled** by plan 095: of three variants measured on the sandbox, the second quote
  alone met every bar with the most evidence per token.

## argparse with argcomplete

The command line is the standard library's argparse, completed in bash and zsh by
argcomplete. Each subcommand is declared apart from its run, so that `--help` and a
completion import no run's packages: [`parser`](../../src/kb_mcp/cli/main.py)
registers every declaration, and imports a run only once the arguments are parsed.

- **Why.** The user's choice: argparse needs no dependency, and argcomplete
  completes subcommands, options and their values. argcomplete runs the program at every
  Tab, so a declaration must stay light; an import contract keeps the runs' packages out
  of it.
- **Cost.** A subcommand is two modules, its declaration and its run. argcomplete patches
  argparse's internals, so a new Python may break completion; fish is not supported.
- **Rejected.** Subparsers registered lazily, which neither argcomplete nor `--help`
  would see.
- **Settled** by the user, in
  plan 015.

## File, then environment, then flags

Settings come from one model,
[`Settings`](../../src/kb_mcp/config/settings.py), fed by three
layers, each stronger than the last: the settings file, the environment (the prefix
`KB_MCP_`, `__` for nesting) and the flags.
[`load_settings`](../../src/kb_mcp/config/load.py) reads each layer,
merges them and keeps each value's layer.

- **Why.** The Unix convention: the file holds what stays, the environment what a
  session or a script sets, a flag what one run needs. Knowing each value's layer lets
  every command say which values it ignores, naming the layer and never the value, and
  lets `check` say where each value came from.
- **Cost.** Three places to look. A list from a stronger layer replaces a weaker one
  whole. Secrets come from the environment alone, so neither a flag nor the file can
  give a token or a key.
- **Rejected.** pydantic-settings' own sources, which would add a flag per field,
  secrets included, and cannot say which layer gave a value.
- **Settled** by the user, in
  plan 015.

## Records as Pydantic models

Each value of the program, a document, a setting's layer or a run's outcome, is a
[`Record`](../../src/kb_mcp/kernel/records.py): a Pydantic model built by keyword,
checked where it is built, and frozen unless it accumulates. Fifteen classes stay
dataclasses, each for the reason that [the code's layout](code-layout.md#records) gives.

- **Why.** The user prefers Pydantic to dataclasses, except where it is
  impossible: a record refuses a misspelt keyword, its checks run at every construction,
  a changed copy included, and its errors never print a value, as the settings' model
  already did.
- **Cost.** A record is slower than a dataclass: about 0.9 µs to build one of three
  fields against 0.3. A search by words alone builds hundreds a question, a score for
  each document that matches, and takes about 1.4 ms more, a fifth of its time; one by
  meaning is the embedding's time. A record checks a record that it holds again. A model
  copies a list, a dict or a `Counter` that it is given, so a field whose object the
  caller keeps using says so, by `InstanceOf`. The types that a record names are
  imported at run time, and `--help` must not load Pydantic, so the classes that
  `--help` imports stay dataclasses, with those that hold a live client or that Pydantic
  cannot build.
- **Rejected.** Pydantic's own dataclasses, which keep positional arguments; strict
  mode, which would have changed hundreds of callers; `SkipValidation`, which would make
  the exceptions models in name only.
- **Settled** by the user, in
  plan 028.

## Telemetry off, logs that may hold titles

Each run writes a log file of JSON lines, from DEBUG, in the user's log folder; it may
hold titles, ids, paths and queries. Traces, metrics and logs go out by OpenTelemetry
only once an endpoint is set, and only to this machine.

- **Why.** In the user's words, the logs "will most likely never leave any
  machine": they are there for detailed observability when needed, so they hold what
  explains a run. Telemetry carries the same titles and queries, hence off by default,
  and to a literal loopback address alone, as embeddings are.
- **Cost.** The log folder holds the company's titles: it passes the data directory's
  guard, and its files are readable by their owner alone. They go after 30 days, but
  `serve`'s, which stay for good: the questions that agents asked, in their own words, are
  what golden questions are drawn from; so do the debug events around them, in fields that
  follow the code. Seeing telemetry needs a container, Grafana's LGTM.
- **Rejected.** Logs without titles, which could not say which document was slow or
  failed; telemetry on by default, or to a collector elsewhere; a journal of the calls in
  the data directory, a format of its own to keep, for what the logs hold already.
- **Settled** by the user, in
  plan 016, and for `serve`'s files in plan 113;
  [observability](observability.md) explains it further.

## Data off synchronised folders and git trees

The data directory and the log folder are refused under a synchronised folder (iCloud,
`~/Library/CloudStorage`, Dropbox, OneDrive, Google Drive, `~/Desktop`, `~/Documents`)
or inside a git working tree
([`unsafe_location`](../../src/kb_mcp/config/settings.py)); a
command then stops with
a [`SettingsError`](../../src/kb_mcp/config/settings.py) before
anything is written.

- **Why.** The mirror is the company's content. A synchronised folder would copy it off
  the machine, and a git tree could commit and push it: either by accident, and without
  a word.
- **Cost.** The guard judges by name: a folder named like a synchronised one is refused
  even when nothing synchronises it, and a sync client that it does not know passes.
- **Rejected.** No plan weighed another way: the rule came with the programme of plans,
  and plan 003 made every command enforce it.
- **Settled** by plan 003.

## A budget of twelve thousand lines

The program's own code, `src/`, has a budget to reach: 12,000 lines of code in all, 70
files, 160 types, and no module over 700 lines of code, which keeps the budget on files
from making monoliths. A line of code is a non-blank line that holds a token other than
a comment, a docstring's lines included; a type is a class, a `type` statement, an alias
or a call that makes one. The budget is reached one context at a time: each context has
targets within it, which hold the context once a plan has converged it, the contexts'
targets leaving the rest in reserve ([`TARGETS`](../../tests/test_code_size.py)).
Meanwhile, and after, a ceiling on each measure, its comment lines included, holds each
context, falling as it shrinks and rising only on the user's word
([`CEILINGS`](../../tests/test_code_size.py)). [The manifest](../../tests/fixtures/parity.json)
holds every command, option, setting, MCP tool and prompt, and telemetry name that the
program offered when the budget came, and [its test](../../tests/test_parity.py) fails
when one is lost. The concepts page holds at most 35 entries, under a ceiling that only
a concept declared and approved raises ([`ENTRIES`](../../tests/test_concepts.py)).

- **Why.** The user's judgement, on 2026-11-23, of 22,934 lines of code in 198 files and
  336 types: too large, and in their words "extremely fragmented and with poor conceptual
  clarity". An estimate of what an expert would write at parity came to 7,000 to 9,700
  lines of code; the targets are that, with docstrings, and room where served text
  weighs. Budgets on files, types and concepts make fragmentation and dilution checks
  that a plan passes or fails, not impressions; the manifest keeps the budget from being
  met by dropping what the program offers.
- **Cost.** Every change pays in lines, and a plan that grows a context must ask for its
  ceiling. A feature after the plans that converge the contexts fits the reserve, or
  waits for the user to raise the budget. Each of those plans first rewrites the tests
  of the internals it moves onto the context's interface. A docstring is short, and a
  comment cannot stand in for it, comment lines being held by their ceilings.
- **Rejected.** No budget, as plans 054 to 073 ran: each was reviewed alone, and the
  whole grew. A budget on lines alone, which large modules, comments or data files could
  meet while fragmentation and dilution went on.
- **Settled** by the user, in plan 074.

## Each edit checked against the concepts

After each edit that Claude Code's Edit, Write or MultiEdit tool makes to a module under
`src/kb_mcp/`, a project hook runs [the edit gate](../reference/edit-gate.md),
[`scripts/edit_gate.py`](../../scripts/edit_gate.py), which compares the module with its
version at HEAD. It refuses a class that [the concepts page](../reference/concepts.md)
names nowhere, a name that holds a word to avoid, and a name that the concepts retired,
each with its reason and its repair, within milliseconds and alike at every run. Its
tree mode holds the words to avoid and the retired names over the whole package in
[its tests](../../tests/test_edit_gate.py), and so in CI.

- **Why.** The owner's three loops: the concepts page, read before writing, is pull; the
  questions of a plan's outline and its critics come next; the gate after each edit is
  push, telling the agent while the edit is still before it. Names are what an agent
  invents unseen: a new class or a synonym comes in by its name before any review reads
  it.
- **Cost.** A refusal names only what names show: a duplicate under a new and dissimilar
  name, or duplicated logic, passes, and so does a class named as a class of another
  module, which the gate takes for a move. The hook serves Claude Code's three edit tools
  alone: an edit by Bash, by NotebookEdit or by git, or by another agent, is checked
  only by the tree mode's rules on words and retired names in CI and, for a class, by
  the check of homes of [`tests/test_concepts.py`](../../tests/test_concepts.py), within
  the contexts of [`CONVERGED`](../../tests/test_code_size.py) and
  [`HOMED`](../../tests/test_concepts.py) only.
- **Rejected.** A review alone, which comes after the code; parsing the whole package at
  each edit, about half a second; a model judging each edit, neither fast nor
  deterministic.
- **Settled** by the coordinator under the owner's word, in plan 090.
