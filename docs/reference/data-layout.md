# Data layout

What each part of the program writes and reads under the data directory, so that the
fetch (plan 004), the mirror (005) and search (006) can be built apart.
Where this file and the code disagree, the code named here is right and this file is
fixed.

## The data directory

`<data>` is the setting `data_dir`, by default `~/kb-mcp`. It is never
under a synchronised folder (iCloud, `~/Library/CloudStorage`, Dropbox, OneDrive, Google
Drive, `~/Desktop`, `~/Documents`) and never inside a git working tree. Settings come
from `config.load.load_settings`, which merges the settings file, the
environment and the flags given, then resolves the data directory and each of the places
below that the program writes (links followed, `..` removed), judges each resolved path
with names compared regardless of case, and raises `SettingsError` when one is
refused; `aliases.toml`, which the user alone writes, is not judged. Links deeper
inside those places are not followed. Every command loads its settings that way, in its
entry; `config.settings.settings_of`, which builds them from the layers, checks
no location and is not for commands.

| Path | `Settings` | Written by | Read by |
|---|---|---|---|
| `<data>/raw/` | `raw` | `fetch` (004) | `prepare` (005) |
| `<data>/copies/` | `copies` | `fetch`, of a work log (060) | `prepare`, of a work log (060) |
| `<data>/docs/` | `docs` | `prepare` (005) | agents, and `index` (006); `embed`, for the files' digests alone (035) |
| `<data>/conversions.sqlite` | `conversions` | `prepare` (039) | `prepare` (039) |
| `<data>/index.sqlite` | `index` | `index` (006), `embed` (031) | the MCP server (006), `embed`'s prune (023), `index` and `embed`, which update it (035), [below](#the-indexs-tables) |
| `<data>/index.sqlite.lock` | `index`, by `vectors.lock_of` | `index`, `embed` (035) | `index`, `embed` (035), [below](#updates) |
| `<data>/aliases.toml` | `aliases` | the user (043) | `index` (043), [below](#the-alias-file) |
| `<data>/vectors.sqlite` | `vectors` | `embed`, `eval` (011) | `embed`, `eval` (011), [below](#the-vector-cache) |
| `<data>/vectors.sqlite.lock` | `vectors`, by `vectors.lock_of` | `embed`, `eval` (023) | `embed`, `eval` (023) |
| `<data>/eval/` | `evaluations` | the user, `eval` (011); its `logs/`, `scripts/evaluate.py` | `eval` (011); its indexes, `embed` (023); its results, `scripts/evaluate.py` |
| `<data>/session/` | `session` | `login`, a `fetch` whose site renews its cookies (004) | a run signed in by the saved session (004, 015) |
| `<data>/session/.lock` | `session`, by `adopt_former_session` | `login`, a `fetch` that moves the former session (059) | the same, which leaves the move to a run holding it (059) |
| `<data>/runs/` | `runs` | each run of `fetch`, `prepare`, `index`, `embed` and `refresh` but a dry run (062); `fetch` before (004) | `refresh --resume` (062), [below](#runs) |

No code builds these paths otherwise.

## The log folder

Outside the data directory, each run but `completion`'s, unless it is refused or
declined before it starts, writes one file of JSON lines into the setting `logs.dir`,
by default the user's log folder as platformdirs places it:
`~/Library/Logs/kb-mcp` on macOS,
`$XDG_STATE_HOME/kb-mcp/log` on Linux. `load_settings` resolves and
judges it as it does the data directory, and names `logs.dir` when it refuses it.
`observability.observed.log_file` alone writes there: one file a run,
`<command>-<start>-<pid>.jsonl`, 0600, in a folder that it makes 0700, and it removes
the files of that pattern, named after any of the program's commands but `serve`, whose
run started more than 30 days before. `serve`'s hold the questions that agents asked, and
the program removes none, whatever its age; the user may. The program reads none back.
[The telemetry reference](telemetry/README.md) gives the file's fields.

## The ontology, and where details of the site live

The site's responses and its HTML change without notice. So that a change stays local:

- **One vocabulary.** [The concepts](concepts.md) define each word; this bullet says
  which module holds which record. `sources.atlassian.fetch`, the package's root, holds what
  the fetch of Confluence and Jira stores and their prepare reads: `Space`, `Folder`,
  `Page` and `BlogPost` (both `ConfluenceDocument`), `Issue`, `Attachment` (an
  [attachment](concepts.md#document)), `Comment`, `SiteUser` (a site user, whose account id is a
  mention's [identity](concepts.md#person)), and `Snapshot` (a [snapshot](concepts.md#snapshot),
  with its rendered body). `Listed` is what a [listing](concepts.md#scope) says of a
  document (its type, id, revision, update time and Confluence version), read apart from
  the rest of the entry, so that an entry whose other fields have changed still lets the
  document be fetched. `mirror.markdown.FrontMatter` holds what the mirror says of
  each [document](concepts.md#document). A fetched document knows its document type,
  whose plural names where its source's view of the raw store keeps it
  (`document_type`), and names its state (`revision`). Every layer above the adapters
  works with these types alone.
- **One module of the representations.** `sources.atlassian.fetch.apis` holds all that
  the code knows of Confluence's and Jira's JSON responses: field names, which response
  holds what, and the file names a snapshot uses.
  The API paths, query parameters and paging that 004 needs go into the same module.
  `mirror.markdown` alone writes and reads front matter. No other code indexes
  into a response or a front matter.
- **Strict reading.** Adapters read through `kernel.fields.Fields`. Every field must be
  present: a missing field, a wrong type or a time without an offset raises
  `RepresentationError` with the field's path, such as
  `document.json.version.number: expected an integer`. The `optional_` readers also
  accept null, and accept absence only where the documented response may leave the field
  out (labels in a listing, an issue's `parent`). A value that a domain type refuses
  (`kernel.names.RefusedError`) is reported the same way, through `Fields.refusals`,
  as `page: id: does not match <rule>`. Messages never hold the value, so reports can
  print them.
- **Raw first.** The raw store keeps responses exactly as received, reading only what
  names their folder. A response whose other fields have changed is therefore kept; it
  reads as a `Problem` until its adapter is fixed, and then `prepare` reads it again
  without fetching anything.
- **HTML likewise.** The site's markup (class names, data attributes, macro names) is
  known to one module of 005, as named constants. Markup it does not know becomes a
  visible placeholder naming the construct, not an error.
- **Ids are checked by the domain.** The domain types refuse an id or a space id that is
  not one safe path part (`[A-Za-z0-9_-]+`), a space key, project key or issue key that
  does not look like one, and a download or web page that is not a path on the site.

## The raw store

Owned by `sources.atlassian.fetch.raw_store.RawStore`; nothing else reads or
writes under `<data>/raw/`. One run at a time writes, inside `RawStore.writing()`, which
holds a lock on `<data>/raw/.lock` and raises `StoreBusyError` when another run holds
it; every method that writes refuses to run outside it.

### Snapshots

A [snapshot](concepts.md#snapshot) lies at:

```
<data>/raw/<source>/<plural>/<id>/<revision>/<file>.json
```

- `source` and `plural`: the source's name, whose view of the store `RawStore` is, and the
  plural of its document type: `confluence/pages`, `confluence/blogposts`, `jira/issues`
  for the default sources, of `Page`, `BlogPost` and `Issue`.
- `id`: the content id (Confluence) or the issue id (Jira, which stays when the key
  changes).
- `revision`: the version number padded to six digits for Confluence (`000003`), the
  update time in UTC to the microsecond for Jira (`20261020T213758.027000Z`). Names sort
  as text in the order of revisions; the newest snapshot is the last name.
- A snapshot is written into a hidden folder and renamed into place: it is complete or
  absent. Its responses are never written again. Only names the store writes are read:
  ids, revisions and response files that match their rules. Hidden leftovers of a crash,
  Finder's `.DS_Store`, AppleDouble `._` files and copies are skipped.

Files of a Confluence snapshot, named by constants of
`sources.atlassian.fetch.apis`, both GETs pinned to the version the
listing gave (`version=N`):

| File | Content |
|---|---|
| `document.json` (`DOCUMENT`) | `GET /wiki/api/v2/{pages,blogposts}/{id}?version=N&body-format=storage&include-labels=true` |
| `view.json` (`VIEW`) | `GET /wiki/api/v2/{pages,blogposts}/{id}?version=N&body-format=view` |
| `attachments.json` (`ATTACHMENTS`) | the `results` of every page of `GET /wiki/api/v2/{pages,blogposts}/{id}/attachments`, as one list |

`apis.id_and_revision` refuses a view of another page or version than the document,
so a page edited between the two GETs is never stored as one snapshot.

Files of a Jira snapshot, named by constants of
`sources.atlassian.fetch.apis`:

| File | Content |
|---|---|
| `issue.json` (`ISSUE`) | `GET /rest/api/3/issue/{id}?expand=renderedFields` |
| `comments.json` (`COMMENTS`) | the `comments` of every page of `GET /rest/api/3/issue/{id}/comment?expand=renderedBody`, as one list |

Every snapshot also has the store's own record, `store.json` (`raw_store.RECORD`), which
only the store reads and writes:

```json
{"fetched_at": "2026-10-22T08:15:00Z", "blobs": [{"attachment": "att196895", "sha256": "<digest>"}]}
```

The store's interface for snapshots:

- `put(document_class, responses, fetched_at, blobs)`, with `document_class` one of `Page`, `BlogPost` and
  `Issue`, refuses a snapshot without one of the type's files (above), reads only the
  id and the revision (the type's `id_and_revision`), stores the responses as received, and
  returns the folder. `blobs` maps attachment ids to digests
  of files already stored with `put_blob`: files first, snapshot last, so a record never
  names a missing file. For a revision stored already, `put` keeps the responses and
  records the new blobs.
- `add_blobs(document, blobs)` records files downloaded later, such as on a retry,
  replacing the record alone, whole. It, `has` and `read` take a `FetchedDocument` or a
  `Listed`.
- `has(document)`; `read(document)`, which returns a `StoredSnapshot` or raises one of
  `raw_store.UNREADABLE` (`RepresentationError` for a refused field, another
  `ValueError` or an `OSError` for a damaged file); and `latest(document_class)`, which yields
  the newest snapshot of each document of its type as a `StoredSnapshot`, or as a `Problem`
  (where it is, and the refused field's path or the error's class) when it cannot be
  read. The others still follow.
- `StoredSnapshot` is the snapshot read into the domain (`Snapshot`), its folder, `fetched_at`
  and `blobs`, the files of its own attachments only. An attachment absent from `blobs`
  was not downloaded: a media type not kept, over the size cap, or a failed download.
- `responses(folder)` gives the responses as received, for adapters to read what the
  domain does not yet carry (a macro's parameters in the storage body, say).

Known limits, for a later plan: a change that makes no new version (an attachment added
without an edit, labels changed, a page archived, a comment) leaves the stored snapshot
as it was, as does an edit of a page that this page includes; the mirror takes a page's
status from the space's listing, which is fresher; labels beyond the first page that
`include-labels` returns are not seen.

Known faults, which no check guards: **a store that cannot be read reads as an empty
one.** `prepare` keeps the files that it builds and, when it finds no problem, removes
every other file of its source. A raw store that is missing, a regular file, a dangling
link or unreadable yields no snapshot and no problem, so `prepare` removes every file of
the Confluence and Jira sources from the mirror, with their attached files and their
conversions, and exits 0; the next `index` then drops their documents. The work log
alike: a fetch of a folder that lists no file finds every document gone, and a journal
(`todo.org`) that is missing, not a regular file or empty, the documents drawn from it,
whose files the next `prepare` removes. Check that `raw/` is in place before a
`prepare`, and the work log's folder before a `fetch`; `kb-mcp fetch`, with a `--since`
that reaches back far enough, fills the raw store again, and reads the work log again.

**Some broken files end in a traceback, not a refusal.** A damaged vector cache ends
`embed` and `eval`; an attached file missing from the raw store ends `prepare`; one
source's exception ends a `fetch` or `prepare` of several sources, the other sources'
rows unreported. Each traceback names the file, but it reads as a bug would. A golden
file that is not UTF-8 is refused, exit 2, by `eval`, with or without `--depth`, and `eval-agents
prepare`, naming it and saying to save it as UTF-8.

### A space's listings, and users

Each run that fetches a space replaces that space's listings, each as received, every
result of every page of each list:

```
<data>/raw/<source>/spaces/<space id>/space.json      the space, from GET /wiki/api/v2/spaces?keys=KEY
<data>/raw/<source>/spaces/<space id>/pages.json      every page, from GET /wiki/api/v2/spaces/{id}/pages, without bodies
<data>/raw/<source>/spaces/<space id>/blogposts.json  every blog post, likewise
<data>/raw/<source>/spaces/<space id>/folders.json    every folder that is an ancestor of a listed page, from GET /wiki/api/v2/folders/{id}
<data>/raw/<source>/users.json                        every author seen, from GET /wiki/rest/api/user/bulk
```

Each folder's response is read as a page's listing entry is: its id and title, and its
`parentId` and `parentType` when given; since plan 061, as a folder is a document
([the mirror's tree](#the-markdown-mirror)), also its status, `createdAt` and `version`
(`number` and `createdAt`), each only when given, as the sandbox site never showed
them (`apis.folder`).

`<source>` is the name of the source of spaces, `confluence` by default; the users are
its site's, which one source of spaces lists, so that two sites keep theirs apart and a
store of before keeps its file, `confluence/users.json`, where it was.

`put_space(space, pages, blog_posts, folders, listed_at=...)` replaces one space's
listings, each file whole, one after another, and records in `listed_at.json` when they
were listed (`listed_at(space_id)`); other spaces' are kept. `put_pending(space_id, ids)`
keeps in `pending.json`, beside them, the ids of the documents that joined the space and
are not stored whole yet, or removes the file when none (`pending(space_id)`, which
refuses by name a file that does not read, as the store's other records); a fetch writes
it just before the listings, after its documents. Of each listing entry it
reads only the space's id, and of each user only the account id. `put_users(users)` merges users into those kept, by account id, so the
newest name wins. They are read, each entry by its adapter, with `spaces()`,
`listed(space_id, Page | BlogPost)`, `folders(space_id)` and `users()`; an entry that its
adapter refuses comes back as a `Problem` at its index, and the others are read.

Listings give 005 the whole tree, titles and breadcrumbs, even of pages whose bodies are
outside the period fetched, folders included (`Page.parent_type` says whether a parent
is a page or a folder), and the names of Confluence authors, whom v2 gives by account id
only.

### A project's whole reads

A project is searched by update time, which sees no deletion; a week after its last whole
read (`ScopeType.whole_read_every`, by `coverage.whole_read_due`), and at its first fetch,
a run also reads it whole (061), every issue by a search without a date bound that asks
for the issues' keys alone (`apis.project_listing_request`), and replaces its last whole read:

```
<data>/raw/<source>/projects/<KEY>/issues.json     every issue of the project, as the search returned it
<data>/raw/<source>/projects/<KEY>/searched.json   the ids of the issues that its searches found since
```

`put_project(key, issues)` replaces the file whole; `listed_ids(holder, Issue)` reads
the ids of its entries alone (`apis.entry_ids`), as `listed_ids(space_id, Page |
BlogPost)` reads a space's listing, and `holders(document_class)` gives the scopes whose
last whole read of a type is kept: the spaces by id, the projects by key. A whole read
that fails is counted, `fetch.scope_failed`, and the project's search goes on; its last
whole read stays. Each search by update time adds the ids of its entries to
`searched.json` before it fetches them (`put_searched(key, ids)`, `searched(key)`, which
refuses by name a file that does not read, as `pending` does, when the fetch reaches its
project: one damaged fails the source's unit once the projects before it are fetched),
and a whole read removes the file, so that the next whole read is compared with every issue that the project
held, a new issue deleted within the week among them.

### Files

Attached files: `<data>/raw/blobs/<sha256[:2]>/<sha256>`, written once, by
`put_blob(data)`; `blob(digest)` gives the path.

### Coverage and tombstones

Two more of the store's own records, each replaced whole:

- `<data>/raw/coverage.json`, read by `coverage()` and written by `put_coverage()`: for
  each scope, by its `source`, its scope `type` (`space` or `project`) and its `key`
  (`sources.atlassian.fetch.Scope`), the one period over which every
  change was asked for, `start` and `end` (`sources.atlassian.fetch.Coverage`),
  `"exact": true` on an exact entry, a project's since plan 034 and a space's since plan
  056, `as_of`, the period's end
  when a run last left it exact, which each prepare copies into its source's file of
  the mirror ([below](#a-sources-file)), and `whole_read_at`, when a run last read it whole,
  the time that the run started: a space's at each run that lists it, a project's at
  each whole read ([above](#a-projects-whole-reads)), since plan 061; each
  time only once known. A scope read whole and not yet covered, as a project whose
  first search failed, has an entry without `start` and `end`, which keeps its
  `whole_read_at`, so that its next run is no whole read again within the week. An
  entry without `type`, as plan 056 found them, is of its source's scope type, its
  source being its connector's name. A run that listed a scope whole joins its fetch window to that period when the two overlap or touch, or
  replaces an inexact period that the window starts at or before. Without a failure, such a
  run leaves the period exact. A space's period ends at the fetch window's end whatever
  failed, and a failure leaves it inexact, an entry of its listing that the adapter
  refuses among them, so that a run without `--since` starts at its covered start and
  asks again for whatever failed inside; each run of a space also fetches what its
  listing names, by each entry's id, that its stored listing did not, and what
  `pending.json` holds, whatever its update time, as a page moved in keeps its own, and
  keeps in `pending.json` each of those that it did not store whole. A project's ends at
  the update time of its earliest document found and not stored whole (a fetch failed, a
  snapshot that the adapter refuses, a kept file failed, a stored snapshot unreadable),
  even below the old end, else at the fetch window's end; a search entry that the adapter
  refuses leaves it as it was, and a failure at its very start makes it inexact. A run
  without `--since` reads an exact scope from a day before its covered end, and an entry
  without `exact` from its covered start, which takes, after an upgrade, a page that moved
  into a space during its covered period and was never fetched. Versions before plan 034 read the record, and
  ignore `exact`; those before plan 056 ignore `type` and the times, and read a space's
  `exact` as false. Every version before plan 061, 0.1.4 and the tag `pre-kb-mcp` among
  them, refuses the whole record, every source's, rather than ignore it, once it holds
  an entry without a period: keep a copy of `raw/coverage.json` before the first fetch
  to go back to one.
- `<data>/raw/tombstones.json`, read by `tombstones()` and written by
  `put_tombstones()`: each document absent from its scope's whole read, a space's
  listing or a project's, by its `source`, its document `type` and its `id`, with the key of that
  `scope` (`sources.atlassian.fetch.Tombstone`); an entry as plan 056
  found them names the plural `kind` and the space's id, `space`, and is Confluence's,
  of the space that Confluence's view of the store lists under that id; one whose space
  no stored listing names keeps the space's id as its scope's key, until that space's
  next whole read takes it into its scope, and `raw.spaces_unresolved` says so once a
  read. A tombstone is pending until a probe answers,
  then dated by its first answer of gone (404, trashed, or found in a scope whose whole
  read no source of the run's site keeps), and confirmed by a second, at least an hour
  later. A page is probed by `GET /wiki/api/v2/{pages,blogposts}/{id}`, which gives its
  space's id and its status; an issue by `GET /rest/api/3/issue/{id}?fields=project`,
  which gives its project's key, each on its source's own site and sign-in. A document
  found in a kept scope whose last whole read names it has moved, and loses its
  tombstone, as does one that a whole read made by the run names, in any scope of its
  source; one found in a kept scope whose whole read does not name it goes back to
  pending. A document missing from a scope's whole read that another scope of its
  source already found absent keeps that tombstone and its state, so that one confirmed
  gone stays confirmed. The scopes kept are
  those whose whole reads the sources of the run's site keep (`holders`): another
  site's, whose keys may be the same, never counts. The absent are found from the last
  whole read by id alone (`listed_ids(holder, document_class)`), so that an entry the
  adapter would refuse is still followed, with, for a project, what its searches found
  since (`searched(key)`), and the ids that have a snapshot
  (`stored_ids(document_class)`); the record is written before the whole read is
  replaced, so that no absent document is lost to a run that stops, and they are probed
  once every scope of the run is read. A whole read of before neither starts nor ends
  an absence: a project that the run does not read whole keeps its tombstones as they
  are, so that what is absent is still probed at each run. Every fetch reads the record and
  writes it again, each entry of another source or scope as it found it; one that
  cannot be read fails that source's fetch alone, before any request: Confluence's by
  its preflight, Jira's once its fetch has begun, its search by update time too.

## The work log's copy store

Owned by `sources.worklog.fetch.adapters.copy_store.CopyStore`; nothing else reads or
writes under `<data>/copies/`. Each work log, each source of the `worklog` connector, has
a folder of its own, `<data>/copies/<source>/`, which holds one file, `copies.json`, and
its writers' lock, `.lock`: one run at a time writes a source's store, inside
`CopyStore.writing()`, which raises `StoreBusyError` when another run holds it, and `put`
refuses to run outside it. The file is replaced whole, through a hidden file renamed into
place, so that it is the last write or the one before it, never part of one.

```json
{
  "as_of": "2026-11-16T08:30:00.250000+00:00",
  "migrated": {"t-20261021-notes-on-x": {
    "path": "worklog/transcripts/t-20261021-notes-on-x-notes-on-the-ledger.md",
    "created": "2026-10-22T06:00:00+00:00", "updated": "2026-10-22T06:00:00+00:00"}},
  "documents": [
    {"type": "meeting", "id": "m-20261027-payments-stand-up", "title": "Payments stand-up",
     "status": "current", "labels": ["work"],
     "breadcrumb": ["todo.org", "Entries", "<2026-10-27 Tue>"],
     "people": ["Alex Example", "Sam Sample"],
     "links": [{"relation": "transcript", "document": "t-20261027-1"}],
     "created": "2026-10-27T00:00:00+00:00", "updated": "2026-10-27T00:00:00+00:00",
     "file": "todo.org", "text": "#+TODO: TODO WAITING | DONE\n* Payments stand-up\n"}
  ]
}
```

| Key | Value |
|---|---|
| `as_of` | the moment at which the last read of the work log that met no problem began, the as-of time of its one scope; before any, the one that the source's file of the mirror held as the store began ([a source's file](#a-sources-file)), else `null` |
| `migrated` | by document id, what the mirror held of each document that no read has taken since the store began: the `path` of its file, from `<data>/docs/`, and the `created` and `updated` of its front matter ([the work log](#the-work-log)) |
| `documents` | each document as the last read that took it found it, in the order read: its `type`, `id` and `title`, its `status`, `labels`, `breadcrumb` and `people`, each name as written, its `links`, each a relation and the id of the other document, of the same source, its `created` and `updated`, `file`, the org file that holds it, from the work log's folder, and `text`, the org text as the read kept it, which determines what pandoc reads: prepare heads a copy of a transcript's before pandoc reads it, and the store keeps it unheaded ([the work log](#the-work-log)) |

Times are ISO 8601 with their offset, to the microsecond. A document's revision is the
first 16 hex digits of the SHA-256 of its `text` alone
(`sources.worklog.fetch.domain.copies.WorklogCopy.revision`), so it is not written. `read()`
gives the store as a `Copies`, or None for one never written, and raises
`RepresentationError` for a file that cannot be read, is not JSON, or holds a field
missing, of another type, a document off the work log's rules or an id given twice, naming
the file, `<source>/copies.json`, and the field, never its value.

## Runs

Owned by `cli.recorded.RunRecord`; nothing else reads or writes under
`<data>/runs/`. Each run of `fetch`, `prepare`, `index`, `embed` and `refresh` records
itself in a folder of its own, `<data>/runs/<run id>/`, its id 16 lower-case hex digits, as
its result names it (062); but a dry run, which writes nothing, and an `index` or an
`embed` whose data directory does not exist, which has nothing to read and makes none: the
text of each says `, not recorded` after its id.

| File | What it holds | Written |
|---|---|---|
| `configuration.json` | the run's configuration, resolved as it starts | once, before any unit acts |
| `outcomes.json` | each unit's last entry, in the order in which the units run | whole, as each unit ends |
| `.lock` | nothing: the lock of the invocation that holds the run | at each invocation |

Each file is replaced through a hidden file renamed into place, so that a reader finds the
last write whole or the one before it. One invocation at a time holds a run, the first
writing its configuration and every later one resuming it (`kb-mcp refresh --resume <run
id>`); a second is refused, exit 2, by the event `run.busy`. The run reads its
configuration back before any unit acts, its first invocation as each that resumes it,
and its units run from what it read: the period, the scopes and every other setting, all
but the secrets, which each invocation takes from its environment.

```json
{
 "run": "3f2a9c1d0b7e4a65",
 "command": "refresh",
 "started": "2026-11-16T10:00:00.250000Z",
 "stages": ["fetch", "prepare", "index", "embed"],
 "dry_run": false,
 "sources": {"fetch": ["jira", "worklog"], "prepare": ["confluence", "jira", "worklog"]},
 "options": {
  "fetch": {"--max-file-mb": null, "--since": "2026-11-09T10:00:00.250000+00:00",
            "--until": "2026-11-16T10:00:00.250000+00:00"},
  "index": {"--rebuild": false}
 },
 "settings": {"data_dir": "/Users/someone/kb-mcp", "model": "qwen3-embedding:0.6b",
              "sources": {"jira": {"projects": ["PLAT"], "site": "https://x.atlassian.net",
                                   "email": null, "connector": "jira"}}}
}
```

| Key | Value |
|---|---|
| `run` | the run's id |
| `command` | the command that started the run: `fetch`, `prepare`, `index`, `embed` or `refresh` |
| `started` | when the run started, the moment against which each relative value was made absolute |
| `stages` | the stages that the run enables, in pipeline order |
| `dry_run` | whether it plans alone; always false, as a dry run is not recorded |
| `sources` | the sources that each stage per source takes, in their order, by stage |
| `options` | the options of `fetch` and `index`, each when enabled, by flag: each of a fetch's sources' that no setting holds, `--since` as the time it named, or null for each scope's coverage, `--until` as a time, the run's start when none was given; `index`'s `--rebuild`, whether it rebuilds whole |
| `settings` | every setting as the run resolved it, each table nested, its paths made absolute, but each secret, which is absent: the API tokens and the embedding endpoint's key |

```json
{
 "units": [
  {"stage": "fetch", "source": "jira", "ending": "done",
   "counts": {"jira issues: fetched": 3, "windows": [], "dry_run": false},
   "problems": [], "warnings": [], "invocation": "2026-11-16T10:00:00.250000Z"},
  {"stage": "index", "source": null, "ending": "not run", "counts": null,
   "problems": [], "warnings": [], "invocation": "2026-11-16T10:00:00.250000Z"}
 ]
}
```

Each unit's entry holds its `stage`, its `source`, null for `index` and `embed`, its
`ending`, its `counts` as its stage's command writes them in JSON, its `problems` and
`warnings`, by place and reason, never content, and the start of the `invocation` that
gave it, which names that invocation's log file. A unit of a prepare is a source's
preparer: a source of several has an entry for each, in their order, by which a resume
matches them. Ctrl-C ends the unit at work `interrupted`, and an error that nothing catches
ends it `failed`, its problem naming the error's type alone, before the run fails; either
way each later unit that the invocation takes is `not run`, so that a resume runs them. A
unit that no invocation reached has no entry yet. A run that a fetcher or a preparer that
does not load refuses, exit 2, writes nothing, as it is refused before its record is
written. A file that does not read, or that holds a field missing, of another type or
refused, is refused by its path from the data directory and the field, never the value,
and a resume of it with it.

What a run records names its sources and scopes, as its settings do, and the places and
reasons of its problems, as its result does: like the log files, it stays on this
machine. The records of fetches before plan 062,
`<data>/runs/<UTC time as %Y%m%dT%H%M%SZ>-<source>.json`, each a fetch's `ending` and
`counts`, stay where they are: no code reads or writes them since.

## The Markdown mirror

Each source writes under a folder of its own name, through the mirror's writer,
`mirror.files.write_changed`, and removes only the files that its `owned` module
finds there (030):

| Folder | Owned by | Removed by |
|---|---|---|
| `confluence/` | Confluence's prepare (005), of the source of that name, as of any source of Confluence's connector | `sources.atlassian.prepare.owned` |
| `jira/` | Jira's prepare (005), likewise | the same |
| `assets/` | Confluence's and Jira's together: each writes the files of its own documents | `sources.atlassian.prepare.attached`, a file that no placed document of either wants and no document file of either links (`unlinked`), unless a problem was found, of either source |
| `worklog/` | the work log's prepare (017, [below](#the-work-log)), of the source of that name, as of any source of its connector | `sources.worklog.prepare.adapters.owned.worklog_owned` |
| `chat/` | the conversations' prepare ([below](#conversations)), of the source of that name, as of any source of its connector | nothing: no prepare removes a conversation's file, and the user deletes its folder |
| `<name>/` | any other source: `<name>` is its own, which the registry's rule keeps off `assets` | its connector's |

A source that attaches files keeps them under `<name>/_assets/`, in its own folder, so that
no other source removes them, and under a name beginning with `_`, which keeps them out of
the documents. Confluence's and Jira's parts are derived from the raw store and each source's
setting `site` alone, so they can be rebuilt without network, byte for byte:
nothing in them depends on when they were prepared.

```
<data>/docs/confluence/<SPACE>/<id>-<slug>.md        a page, or a folder
<data>/docs/confluence/<SPACE>/blog/<id>-<slug>.md   a blog post
<data>/docs/confluence/<SPACE>/_tree.md              the space's tree
<data>/docs/jira/<PROJECT>/<KEY>.md                  an issue
<data>/docs/assets/<sha256>.<ext>                    an attached file
<data>/docs/worklog/entries/<id>-<slug>.md           a work-log entry
<data>/docs/worklog/days/<id>.md                     a work-log day
<data>/docs/worklog/meetings/<id>.md                 a work-log meeting
<data>/docs/worklog/transcripts/<id>-<slug>.md       a work-log transcript
<data>/docs/chat/<conversation>/<period>.md          a file of a conversation's messages
<data>/docs/<source>/_source.json                    a source's file, beside its documents
```

- The documents are exactly the files that `mirror.files.documents(docs)`
  yields, sorted by path: every `.md` file under `docs/`, but those under `assets/`, where
  an attached `x.md` is an asset, and those with a name beginning with `_` or `.` on their
  path (030). `_tree.md` has no front matter. A stray `.md` file is read too, and the index
  reports it as a file without front matter.
- `<SPACE>` is the space key, `<PROJECT>` the project key, `<KEY>` the issue key.
- `<slug>`: the title decomposed (Unicode NFKD) and lowered, its combining marks dropped
  (`Crème` gives `creme`), keeping ASCII letters and digits; every run of other
  characters becomes one `-`; leading and trailing `-` are removed; it is cut at 60
  characters, and a `-` left at the cut is removed. An empty slug leaves `<id>.md`, as
  does a work-log day or meeting, whose id holds its date or its title's slug already
  (`sources.worklog.WORKLOG_TYPES`, by `named_by_id`). When a title changes, the file
  is renamed and the old name removed.
- `<ext>`: the attachment file name's extension in lower case when it matches
  `[a-z0-9]{1,8}`, otherwise none. Links from documents to assets are relative; links
  to documents name them by their refs ([below](#confluences-and-jiras-bodies)).
- `_tree.md`: one nested list item per page and folder of the listings, linking the
  page's or the folder's file, or naming the page as "not yet mirrored" when its body
  was not downloaded. It stays beside the documents' parents, which `browse` follows,
  as it names the pages that a space lists and the mirror lacks.
- A folder (061) is a container: its file holds its front matter and no body, `type:
  folder`, in the space whose freshest listing names it, as a page is. Its file follows
  its space's last listing of folders, as the tree does, with no tombstone: that listing
  names only the folders above a listed page, so a folder emptied, deleted or whose GET
  failed loses its file at the next prepare that finds no problem. A folder whose
  response gave no status has an empty one; no update time, the epoch,
  `2000-01-01T00:00:00Z`, which no content of the site precedes, so that its file stays
  as it is from run to run; no creation time, its update time; no version, a `version`
  of `null` and a revision by its update time.

Each document starts with front matter written by `mirror.markdown.dump` and
read by `mirror.markdown.load`, from a `mirror.markdown.FrontMatter`;
nothing else writes or reads it. Its keys come in this order, all always present (`null`
when unknown or not applicable). `FrontMatter` checks what every source shares, and so
does `load`: `source` a source's name, `type` a lower-case word, `id` one safe path part,
`revision` a token, each key its own rule when it is set. What a source fills is checked
by the code that builds its front matter
(`sources.atlassian.prepare.layout.AtlassianFrontMatter`,
`sources.worklog.fetch.domain.worklog.WorklogFrontMatter`, and the conversations'
`sources.chat.prepare.document`): a key that one Atlassian
source alone has is `null` for the other and never for its own, and the work log fills
none of them. Every text is one line, with no line break of any kind;
times are in UTC, written as quoted strings to the second; strings that YAML 1.1 could
read as another type (`'000003'`, `'Yes'`) are quoted; `load` refuses any other key,
order or type, by name.

| Key | Type | Value |
|---|---|---|
| `source` | string | the source's name: `confluence`, `jira`, `chat` or `worklog` today |
| `type` | string | `page`, `blogpost` or `folder` (Confluence), `issue` (Jira), `messages` (conversations), `entry`, `day`, `meeting` or `transcript` (work log) |
| `id` | string | the content id or issue id; a file of messages', [below](#conversations); a work-log document's, [below](#the-work-log) |
| `key` | string or null | the issue key; `null` for Confluence |
| `title` | string | the title |
| `scope` | string | the scope that holds the document, its scope type, a colon, then its key (`kernel.names.SCOPE`): `space:ENG` (Confluence), `project:PRB` (Jira), `conversation:loader-room` (conversations), `folder:worklog`, the work log's one scope, the whole source |
| `status` | string | as the site names it; a work-log entry's, day's or meeting's keyword, else `current`, as a transcript's; empty for a file of messages |
| `subtype` | string or null | the origin's own finer kind of the document: an issue's type, such as `Bug`; a conversation's, such as `group_chat`; `null` for Confluence and the work log |
| `labels` | list of strings | the labels, `[]` when none; a work-log document's tags, its file's `#+FILETAGS`, and `ARCHIVE` when archived |
| `people` | list of mappings | each person by role, one line each, [below](#people); `[]` when none |
| `parent` | string or null | the document id of the document above it at its origin, `<source>:<id>` (`kernel.names.DOCUMENT_ID`), mirrored or not: a page's parent page or folder, from its listing when it is listed; an issue's parent issue; `null` at the top, and for blog posts and the work log |
| `links` | list of mappings | each link to another document of the mirror, by relation, one line each, [below](#links); `[]` when none |
| `created`, `updated` | string | ISO 8601 times in UTC, such as `'2026-10-20T21:52:41Z'`; a file of messages', [below](#conversations); a work-log document's, [below](#the-work-log) |
| `version` | integer or null | the Confluence version number, a folder's too, unless its response gave none; `null` for Jira |
| `revision` | string | the raw store revision that the file was written from; a work-log document's, 16 hex digits, [below](#the-work-log); a file of messages', the SHA-256 of its bytes |
| `url` | string or null | the absolute address of the web page: the source's setting `site`, such as `sources.jira.site`, and `FetchedDocument.site_path`; `null` when no site is set, for a folder, whose response gives no web page, and for the work log; a conversation's, on each of its documents, where its archive gives one |
| `breadcrumb` | list of strings | the titles along the parents, root first: a page's ancestor pages and folders; an issue's parent, by the title that the issue's response gives it, then each further parent of the raw store, by its own response's; or `[]`; for a work-log entry, day or meeting, its file's name, then the titles above it, [below](#the-work-log); for a transcript, its folders from `transcripts` or `meetings` |

Images: an image in the rendered HTML names its attachment by
`data-linked-resource-id` (the attachment id) or by the file name in its `src`, as
plan 001 found on the sandbox; 005's HTML module, the one module that knows the site's
markup, maps it to `StoredSnapshot.blobs`. An image of another page's attachment (through an
include) has a file only when that page is stored; otherwise the mirror keeps a
placeholder; a backfill that reaches the other page fills it.

A Confluence document goes in the space whose freshest listing (by `listed_at`)
names it, which after a move is not the space its snapshot names; the front matter, the
tree and the path all take that space. A document with a confirmed tombstone is left
out: a page or a blog post unless a listing taken after its first answer of gone names
it again; an issue, since plan 061, which a whole read naming it again rids of its
tombstone. The files of
documents gone, and the old file of a document that moved, are removed even by a run
that reports problems; other files then stay.

Then the body: a first-level heading with the title, the converted body
([below](#confluences-and-jiras-bodies)), then an
`## Attachments` section listing each attachment (a link to its asset, or "not
downloaded"), then for an issue a `## Comments` section with one `### <author>, <time>`
heading per comment. Headings inside the body are kept, so that 006 can cut a document
into sections.

Everything in the mirror is content from its sources: untrusted reference data, never
instructions.

### Confluence's and Jira's bodies

A body is the HTML that the site renders, a page's view or an issue's rendered fields,
made plain by the one module that knows the site's markup
(`sources.atlassian.prepare.site_html.normalise`), then written by pandoc as
GitHub's Markdown. What the site renders for its own pages and an agent cannot use goes;
what it gave as content stays, and the raw store is read, never written:

- **People @-mentioned.** A link that the markup marks as a person's, or whose address
  is a profile on the site, reads `@Name`: the name as the site renders it, with `@`
  before it unless it has one, and no link; one without text leaves nothing. No
  connector gives that person the role `tagged`, so the front matter's `people` stay as
  they are.
- **Issue macros.** An issue macro, any element that carries `data-jira-key`, as
  Confluence's Jira macro and Jira's inline issue macro do, reads its key as a link to
  the issue, by the rule of links below, such as `[PRB-3](jira:PRB-3)`: the issue on the
  site, unless the macro's own link leads to another site's, whose address it keeps; its
  icon, its summary and its status at the time of rendering go. One whose `data-jira-key` is no
  issue key, as a table of issues by a query, reads an emphasised
  `[not mirrored: Jira issues]`, counted among what the mirror does not show (`prepare`'s
  `unsupported`).
- **Emoticons and icons.** An emoticon, an image that the markup marks as one, whatever
  its host, reads as its plain text, with no link: the emoji of its fallback, else its
  alt text, else nothing; a fallback that is a short name between colons, such as
  `:check_mark:`, counts as none. An icon or an avatar of the site, an image under its
  `/images/icons/` or its `/universal_avatar/`, such as an issue type's avatar or a
  priority's icon, reads as its alt text, with no link. An emoji that the site leaves as
  an escaped surrogate pair, such as `\uD83D\uDE80`, reads as its character, in texts and
  attributes alike, but in code. An attachment's image stays an image, and any other
  image of the site or of another host a link to its address, its alt text, else
  `image`, as its text.
- **Tables.** The empty paragraphs that Confluence's editor leaves in cells go, and so
  does the wrapper that it puts around a cell's image or macro (`content-wrapper`). A
  merged cell (`colspan`, `rowspan`) of inline content is copied into each position that
  it covers, so that every row reads alone; one that holds blocks stays in its first
  position alone, the others empty. A table whose cells hold inline content alone is a
  pipe table. A table with a cell that holds what a pipe table cannot (more than one
  paragraph, at any depth, or one beside other content, a line break, any block other
  than a paragraph, or code that holds a `|`) is a list of its rows: one item per row,
  its blocks kept as blocks, and the table's caption, if any, a paragraph before the
  list; a row or a cell that shows nothing, neither text nor an image, is left out. When
  the table's head is a row of inline cells and another row shows something, that row is
  no item: each other row's cell follows its column's header in bold; else the head's
  rows are items as the others are. No body holds an HTML table.
- **Links.** A link to a document that the mirror holds names it by its ref, whichever
  source of the site holds it: `<source>:<key>`, else `<source>:<id>`, as
  [the concepts](concepts.md#document) define it, such as `[Its title](confluence:65664)`
  or `[PRB-3](jira:PRB-3)`. The document is found by the link's data attributes or by its
  address on the site, and a link whose text is a web address takes the document's title
  as its text. A link to a page or an issue that the mirror does not hold keeps its
  address on the site: no scope lists it, so it is no document of the program, and that
  address is all that a reader can follow, as for an issue's former key after a move.
  Links to assets and the links of a space's `_tree.md` stay relative; any other link
  keeps its address, as a reader follows it. So a document that is renamed or moves
  changes no other document's file, but the text of the links that took its title; one
  stored for the first time, or no longer mirrored, changes the files that link it.
- **How a ref names a file**, so that a reader of files follows a link as `read` does,
  under `<data>/docs/`: a page's or a blog post's ref, `<source>:<id>`, names
  `<source>/<SPACE>/<id>-<slug>.md`, or `<source>/<SPACE>/blog/<id>-<slug>.md`, in
  whichever space holds it now (`<id>.md` when the slug is empty); an issue's,
  `<source>:<KEY>`, names `<source>/<PROJECT>/<KEY>.md`, `<PROJECT>` being the key's part
  before its `-`.
- **Macro marks.** An anchor, a table of contents and a file view, the macros `anchor`,
  `toc` and `view-file`, leave no mark: the first two carry nothing that the text lacks,
  and a file view's file is in the document's `## Attachments` section, which links it.
  Any other macro that no construct knows reads an emphasised
  `[unsupported macro: <name>]`, counted by name in `prepare`'s `unsupported`. A panel
  of Jira's that no construct reads, having no name, reads `[unsupported panel]`.

An upgrade that changes these rules changes no format, no layout and no argument of
pandoc's, so the cache of [conversions](#pandocs-conversions) stays valid: the first
prepare after it converts again each document whose HTML it changes, and reuses the
others' conversions. The links by ref changed every document that links a mirrored one,
about a full conversion, once; `index` then reads those files again, and `embed` embeds
the chunks whose text changed, the vector cache keeping the others'. Nothing is fetched
again, and every former format of the raw store is still read.

### People

The key `people` (041) names the people of a document by role: one entry per person
and role, in the order of the roles below, then in the order that the source gives,
commenters by their first comment. `dump` writes each entry on one line, in YAML's flow
style, so that forty comments by three commenters make three lines:

```yaml
people:
- {role: author, name: Robin Example, identity: 'atlassian:acct-0001'}
- {role: creator, name: Sam Sample, identity: 'atlassian:acct-0002'}
- {role: commenter, name: Sam Sample, identity: 'atlassian:acct-0002', at: ['2026-10-20T09:12:00Z']}
```

| Field | Value |
|---|---|
| `role` | one of `mirror.markdown.ROLES`, a closed set: `author`, `creator`, `assignee`, `commenter`, `participant` |
| `name` | the name as the source gives it, one line, never empty: Jira's as it was when the issue was fetched, Confluence's from `users()`, else the account id |
| `identity` | the issuer, a colon, then the value that the issuer gave, when the source gives one: `atlassian:` and the account id for Confluence and Jira, whose sites share the issuer `atlassian` (058); absent otherwise. Plan 041's `account`, the account id alone, which the Atlassian connectors alone wrote, reads as `atlassian:` and that id (`mirror.markdown.load`), until every file has been prepared once after the upgrade; a later plan removes that reader |
| `at` | a commenter's comment times, written as `created` is, ascending; absent for any other role |

| Role | Who |
|---|---|
| `author` | a page's or a blog post's author (v2's `authorId`); an issue's reporter, not necessarily who created it |
| `creator` | who created an issue, who differs from the reporter when someone files an issue for another |
| `assignee` | an issue's assignee; nobody when unassigned |
| `commenter` | the author of an issue's comments, with the time of each; a comment without an author names nobody |
| `participant` | someone at a work-log meeting, as its `:PARTICIPANTS:` names them, or a speaker of a transcript (042) |

A document has one `author`, one `creator` and one `assignee` at most, and each
commenter and each participant once by name and identity. Each connector declares the roles that each of its document types takes, in the order
of the roles, and its front matter's check refuses any other
(`sources.atlassian.prepare.layout.TYPE_ROLES`,
`sources.worklog.fetch.domain.worklog.TYPE_ROLES`): a page and a blog post take
`author` and `commenter`, an issue every role but `participant`, a work-log meeting
and transcript `participant` alone, and an entry and a day none, so that no document
names people of both kinds. Each prepare writes them into its source's file of the
mirror, [below](#a-sources-file). `load` refuses any
other role, a field other than these or out of their order, a `null`, an empty `at` and
any other broken rule of one entry, naming the entry, such as `people[1]`; and a second
author, creator or assignee, a commenter or a participant twice, a participant beside
another role, or people out of the order of the roles, naming `people`. Names are
kept as written, never normalised, merged or masked: a colleague renamed between two
fetches appears under two names, with one identity, which the index alone joins into
one person ([persons](#persons)). `FrontMatter.author`,
`FrontMatter.creator` and `FrontMatter.assignee` name the one person of that role, or
nobody.

Names, and the identities beside them, are personal data, kept wherever the content
is:

- `<data>/raw/`, the responses as the site gave them: an issue's reporter, creator,
  assignee and comments' authors, by name and account id, in `issue.json` and
  `comments.json`; Confluence's authors by account id, named in `users.json`; and a
  person's email address wherever the site gives one, which the adapters leave behind;
- `<data>/docs/`: `people`, by name and identity; each comment's heading, by name;
  and whatever a body says;
- `<data>/conversions.sqlite`: the bodies' Markdown, the comments' headings in it;
- `<data>/index.sqlite`, and each index under `<data>/eval/indexes/`: the column and
  the table `people`, by name and identity, and the bodies' words; the tables
  `persons` and `person_names`, each person's names and their keys, and its id, a digest
  of an identity or of a name's key ([persons](#persons));
- `<data>/aliases.toml`, the user's own: names as the sources write them, and the
  persons they mean;
- the texts sent to the embedding endpoint, on this machine unless a run is given
  `--allow-remote-embeddings`, and to the reranking server when it is on, which are
  chunks of the bodies; `<data>/vectors.sqlite` keeps vectors under a digest, never a
  text;
- the log folder, `serve`'s files for good and any other's for 30 days: `serve.call` gives
  each tool call's arguments at DEBUG, a name given to a filter or in a query among them,
  and the refs of the documents that it showed; `index.person_proposed`,
  `index.person_ambiguous` and `index.alias_unused`, at WARNING, the names and identities
  that are perhaps one person's, the names that the join could not give one person
  and the aliases that changed nothing, which stderr shows too, as does telemetry's
  endpoint when one is set;
- the folder given to `eval-agents` by `--out`, whose calls and answers hold what the
  server answered.

The MCP server serves no entry's `identity` (`mcp.app.responses.metadata`); the files
that agents may read hold it. It serves a person by name and id, never by identity,
although hashing a known identity gives its person's id. Deleting `<data>/docs/` and
`<data>/index.sqlite` removes the people from all that agents and the server read,
until the next `prepare` and `index` write them again from the raw store.
Persons live in the index alone: deleting `<data>/index.sqlite` removes them, until the
next `index` joins them again; `<data>/aliases.toml` stays until the user
deletes it. Deleting every copy is deleting the data directory, the log folder and the
folders of `eval-agents`, after which the mirror is fetched again, as from a first
run.

### Links

The key `links` (042) names the documents of the mirror that a document links to, by
relation: one entry per link, in the order that the source gives. `dump` writes each
entry on one line, in YAML's flow style, as it does a person:

```yaml
links:
- {relation: transcript, document: 'worklog:t-20261027-meeting-1'}
```

| Field | Value |
|---|---|
| `relation` | one of `mirror.markdown.RELATIONS`, a closed set: `transcript`, `summary` |
| `document` | the other document's id, its source, a colon, then its id, of the rule `kernel.names.DOCUMENT_ID` |

| Relation | On | Document |
|---|---|---|
| `transcript` | a work-log meeting | the transcript that its `:MEETING:` property names |
| `summary` | a work-log transcript | each meeting whose `:MEETING:` property names it |

The two relations are each other's reverse, and a link is written on both documents,
so that a program that reads one file finds the other without reading them all. A link
names a document whose place holds a file once the prepare is done, never one found by
its name alone, though that file may be another document's, left at that place when two
names are alike and the document's conversion fails (see the trade-offs' cost): for a document of the store, the path of its id and title, where the
prepare writes it, or where it stays when its conversion fails in that prepare, which
keeps its file and its links; for one carried over from the mirror that no read has
taken, the path where the store's first fetch found its file, while the file is there.
A document of the work log without a file there then, not read before it has a copy,
or whose conversion fails before it has one at its path, as in the prepare after a new
title, whose old file stays, is left out of the other documents' links until a run
reads and converts it. A link added or removed while a work-log
transcript is not read is written on its meeting alone until a run reads the
transcript, whose last copy stays as it was; and while a fetch's problem keeps a meeting
or a transcript gone from the work log in the copy store, its file stays, naming
documents that no longer name it back.
`load` refuses any other relation, a field other than these or out of their order, a
`null` and a document off its rule, naming the entry, such as `links[0]`; and a link to
the document itself, by its document id, or a link given twice, naming `links`.

### Pandoc's conversions

Owned by `mirror.conversions`, which each prepare of Confluence, Jira and the
work log opens around the mirror, which converts through it (039, 060):
`<data>/conversions.sqlite`, one table, `conversions`, a row per conversion, its `source`
the source whose prepare asked for it, `source` and `key` the primary key, and its
`markdown` what pandoc wrote; each prepare reads and prunes its own source's rows alone, so
that a text that both convert is a row of each, which neither prune takes from the other
(030). The key is the SHA-256, in hex, of
the UTF-8 bytes of the converter's name, a NUL, then the HTML or the org text given to
pandoc; the name is pandoc's version line, then its arguments, one a line
(`mirror.conversions.Pandoc.html_converter`, `Pandoc.org_converter` for the work
log's org). A document's file and a space's tree
are one conversion each; the front matter, written after pandoc, is outside the key. A
conversion is committed as soon as it is made, in WAL mode with `synchronous = NORMAL`,
and a write waits up to 60 seconds for another run's. Once its files are written, a
prepare that reports no problem deletes every row of its source that it did not use; one
that reports a problem deletes none, as it removes none of its source's files.

The file changes no byte of the mirror while its rows are sound. Deleting it costs one
conversion of everything at the next run, and downloads nothing: the one way to start
afresh after installing a pandoc rebuilt under the same version line, which the key
cannot tell apart. A file of rows that name no source, adopted by the work log's prepare
when it opens the file first, gives its rows to every source configured.

As the file is opened, the run takes its write lock, then `PRAGMA integrity_check`
judges it, each index against its table. A file whose one table holds `key` and
`markdown` alone, as one written before plan 030 does, is first adopted, under the lock:
each of its rows becomes a row of each Atlassian source, and `prepare.cache_adopted` says
how many rows each took. One that the check finds damaged, or that
SQLite finds damaged, no database, or of a format that it cannot read or may not write
(`SQLITE_CORRUPT` and `SQLITE_NOTADB` by their primary codes, `SQLITE_ERROR` and
`SQLITE_READONLY` exactly, since their extended codes, such as
`SQLITE_READONLY_DIRECTORY` for a folder that the run may not write, say nothing of the
file), or whose schema names columns other than `source`, `key` and `markdown`, or a
name that is no longer UTF-8 text, is deleted with its
`-wal` and `-shm`, `prepare.cache_replaced` says why ([prepare's
telemetry](telemetry/prepare.md)), and an empty file takes its
place, so that the run goes on and converts everything. Damage that SQLite finds during
the run, `SQLITE_CORRUPT` or `SQLITE_NOTADB`, fails it, once the file is deleted, so
that the next run starts a new one. The check sees the file's structure, not the text of
each row: a row whose Markdown was damaged in place, such as by a file cut short within
its last page, is given as it is, or fails every run if its text no longer reads as
UTF-8. Deleting the file is the remedy for a mirror that looks wrong, or a run that
fails on the file.

A file locked past the wait, or in a folder that the run may not write, is not
replaced: the run fails, and the file stays. Nor does
the wait cover the file's creation: of two runs that create it at the same moment, one
may fail at once, seldom, as SQLite's switch of a new file to WAL mode does not wait.

### The work log

Owned by the work log's unit of `prepare` (017, 060), in
`sources.worklog.prepare.app.prepare`: `<data>/docs/worklog/`, from the work log's copy
store alone ([above](#the-work-logs-copy-store)), which its unit of `fetch`
(`sources.worklog.fetch.app.fetching`) fills from the folder that `sources.worklog.path`
names, read in place and never written. `sources.atlassian.prepare.owned`
and `sources.worklog.prepare.adapters.owned.worklog_owned` tell each owner's files
apart, so that Confluence's and Jira's units and the work log's never remove each
other's.

The fetch keeps each document read, as the rules below give it, its properties and its
text, and finds each document gone at once that a read without a problem no longer
reads, as the work log is read in place; such a read's moment is the store's `as_of`. A
read that meets a problem, a file not read, takes no document that the file builds,
every one for `todo.org` or `todo.org_archive`, on which days, meetings and entries'
numbers draw, for a transcript its own, for a folder not listed, or the files past the
bound, the transcripts under it, but one whose id a file found takes, whose copy then
replaces it; it finds no document gone, and leaves `as_of` as it was. So each last copy
stays in the store, and in the mirror, which prepare writes from it. Each problem says
what it held back, as `worklog.problem` ([fetch's telemetry](telemetry/fetch.md)), at
each run until it is fixed. A store's first fetch, on a data directory without the
source's copy store, first reads the path, `created` and `updated` of each file of the
source's folders of the mirror that prepare writes, one of each document type
(`worklog_globs`), in today's front matter or plan 058's, and writes them into the
store, as `migrated`, with the as-of time that the source's file of the mirror holds
([below](#a-sources-file)), as `as_of`, before it reads the folder: a document read
takes its dates from there as its stored copy's, its text read then taken as theirs, one
that no read takes yet keeps its file of the mirror at the path found, which prepare
removes nothing of meanwhile but the old file of a document written again under another
path, and a fetch with a problem leaves the as-of time as the former version served it. A file of the
mirror that does not read then is a problem of the fetch by its path, never its content:
what it holds is lost, a document dated afresh when read, and, as by any problem, the
read finds no document gone and leaves `as_of`.

Prepare converts each document's text, a transcript's once its turn groups and notes are
headed (below), through the source's rows of the cache of
conversions ([below](#pandocs-conversions)), and writes every file again, those whose
bytes changed: deleting `<data>/docs/worklog/` and preparing again gives the same files
back, converting nothing, but while a carried date waits: the file of a document that no
read has taken yet is in no store, so that deleting the folder loses it, and the links to
it, until its org file reads. A prepare whose conversion fails is a problem by the
document's org file and id, and removes no file but the old file of a document written
again under another path: a file at no document's path (`places`), that of each
document of the store and the one found for each carried over, whose name only the ids
of documents written begin, alone or before a dash (`retired`). A name that the id of
a document of the store not written, or carried over, also begins stays, such as
`e-<digest>-2-notes.md`, which `e-<digest>` titled `2 notes` would take as well as
`e-<digest>-2` titled `Notes`. A prepare that finds no copy store is a problem naming
`kb-mcp fetch worklog`, its unit failed and the others going on.

- The **journal** (042) is a top-level heading of `todo.org` or `todo.org_archive` with
  a day among its children, whatever its title. A **day** is a heading at level 1, or 2
  below the journal, whose title is one active timestamp of a date alone, such as
  `<2026-10-28 Wed>`; a **meeting**, a child of a day with `:MEETING:` or
  `:PARTICIPANTS:` in its drawer. A top-level heading whose `:ARCHIVE_OLPATH:`, which
  org writes when it archives a subtree, names a day joins that day: a meeting archived
  alone is one of its meetings; anything else joins the meeting whose title, as org
  writes it there (each link its description, else its target; filled statistics
  cookies left out; a `/` within unescaped), is the path after the day or begins it
  before a `/`, the longest such title, if one meeting of the day alone has it; else
  the day.
- A **day** is one document per date: each of its headings, `todo.org` first, each
  meeting among their children cut to its heading line, then what joins it. Its id is
  `d-` and the date, `%Y%m%d`; its title, its first heading's, else the path's part.
- A **meeting** is its subtree, then what joins it. Its id is `m-`, its day's date, `-`
  and its title's slug, as a file name's, else the first 16 hex digits of the title's
  SHA-256; of one day and id, the meetings take `--2`, `--3` in the journal's order,
  `todo.org` first, then the archive, each in its file's order, never by a time or a
  file's name: two dashes, which no slug or digest holds, so that a numbered id is
  never another title's. Its people are the names that its `:PARTICIPANTS:` gives,
  split at commas outside brackets, each once and as written, in the role
  `participant`; its link
  `transcript` names the transcript whose file its `:MEETING:` names, from the folder of
  its org file, when that file is found, read or not, by the id that its path gives;
  else, for a file under `transcripts/` or `meetings/`, the transcript found of the id
  that the file's path gives, since a move under `archive/` keeps the id and org
  rewrites no link; that transcript's link `summary` names it back; a `:MEETING:` that
  reaches no file found links nothing, and
  `worklog.unlinked` counts it, a warning that holds no removal back ([prepare's
  telemetry](telemetry/prepare.md)). A day and a meeting begin at level 1, what joins them
  at level 2.
- An **entry** is any other top-level heading, a child of the journal that is no day, or
  the journal's own lines above its children when they hold text besides its planning
  line and property drawer, with what lies below it, beginning at level 1. Its id is
  `e-` and the first 16 hex digits of the SHA-256 of its `:ID:` property; else of its
  title, a line feed, and its `:CREATED:` property; else of its title alone. The title
  is the heading without keyword, priority, tags and statistics cookies. The second
  entry of one digest takes `-2`, the third `-3`, in file order, `todo.org` first.
- The breadcrumb of an entry, a day or a meeting is its file's name, then the titles
  above it: the journal's, then a meeting's day's; for a heading at the top of a file,
  its `:ARCHIVE_OLPATH:` instead. Its labels are its tags and those of the headings
  above it in its file, as org inherits them (not the `:ARCHIVE_ITAGS:` that archiving
  writes), its file's `#+FILETAGS` and `ARCHIVE` when it, or a heading above it, is
  archived; a day's are those of each of its headings, in order, else, when it has
  none, its first part's file's `#+FILETAGS` and `ARCHIVE`.
- A **transcript** is an `*.org` file under `transcripts/` or `meetings/`, where the
  user's meeting-notes tool saves the file that a meeting's `:MEETING:` names, both read
  by the same rules, their 20,000 files shared. Its id is `t-`, the day that begins its
  folder's name, else its own, as `%Y%m%d`, `-`, then `meeting-` for a file under
  `meetings/`, then its name without `.org` when the id so matches the rule below, else
  that name's slug, as a file name's, else the first 16 hex digits of the SHA-256 of its
  name: `notes on x.org` of 21 October is `t-20261021-notes-on-x`,
  `meetings/2026-10-27 Tue/1.org` is `t-20261027-meeting-1`. Without a day, it is `t-`
  and the digest of its name, `meeting-` before it under `meetings/`. No folder below
  the first is in an id, so a move under `archive/` keeps it. The name is a label
  alone, from which no number, order or time is read. Of two files of one id, the
  second in order of first folder, the folder that holds it, name, then path takes the
  digest of its whole path from the work log's root, written with a leading `/`, which
  no name has: a move under `archive/` with the folder that holds a file never hands
  its id to the other, unless both folders have one name. Each file found, read or
  not, takes its id from its path alone, so that a file not read moves no other's; that
  order decides nothing else.
- A transcript's people are its speakers, in the role `participant`, each once, in
  order of first speech, read in its speech, below: inside its `#+begin_quote` blocks
  when it has any, the notes outside them being the user's, else on any line of text
  between its headings, each line that holds an optional
  `[time]`, which dates nothing, and a blank, then a name of at most 64 characters that
  begins with a letter and holds no colon or bracket, then `: `, blanks before the
  colon not the name's; the name is none of `SCHEDULED`, `DEADLINE`, `CLOSED` and
  `CLOCK`.
- A transcript's body is cut into **turn groups** and **notes**, each under a heading of
  its kind, which prepare writes into a copy of its org text before pandoc converts it,
  so that its sections, and so search and `read(section=n)`, are a turn group's or its
  notes'. Its **speech** is what its people are read from, in stretches: the inside of
  each of its closed quote blocks when it has any, a `#+begin_quote` line with a later
  `#+end_quote`, one never closed being text, and one within another part of it, but
  one within a block of another name, such as an example, being one all the same; else
  the lines of text, below, between two of its headings. A **turn** is a line of speech
  that names a speaker, as above, with the lines of speech after it up to the next
  turn; a line of speech before any turn of its stretch is a turn too, that names no
  speaker. A stretch of blank lines alone takes no heading. Any other, a quote block
  whose turns name nobody included, such as a capture without speakers, is cut into
  turn groups of consecutive turns: a group ends before the turn that would take it
  past 900 characters of org text, each line's line feed counted, about what a window
  of 1,200 holds once the heading, each line's `> ` and Markdown's escapes are added; a
  turn longer alone is a group alone, and no turn is split.
- No heading goes inside a block, a line `#+begin_<name>` to the next `#+end_<name>`,
  of any name and within a quote block too, nor inside a drawer, a line `:<NAME>:` to
  the next `:END:`, nor after a line that names or captions the element below it, such
  as `#+caption:` or `#+name:`: org would end the block or the drawer there, or part
  the element from its name, and pandoc drop what follows. A turn group that would
  begin there takes the turns up to the next place where one may begin, and the turns
  of a stretch before any such place are in no group; but a quote block's first group
  takes its heading before the lines that name or caption the block.
- A turn group's heading is `Transcript HH:MM: <speakers>`: `HH:MM` is the first time
  that one of its turns gives, the `H:MM` or `HH:MM` that begins its brackets, as
  written, `[01:02:03.5]` giving `01:02` and `[Capture 2: resumed]` none, left out with
  its blank when none does; `<speakers>` are its speakers, in order of first speech,
  each once, joined by `, `, left out with `: ` when it has none, so that a quote block
  whose turns name nobody is under `Transcript` alone. A quote block cut into several
  groups is closed and opened again, by its own delimiter lines, around each heading,
  since pandoc drops a block that holds a heading.
- A line of **text** is one that is not blank and that org does not read as a setting,
  such as `#+TITLE:`, but for one that names or captions the element below it, such as
  `#+caption:`; nor as a drawer's line, such as `:PROPERTIES:`, a planning or clock
  line, `SCHEDULED:`, `DEADLINE:`, `CLOSED:` or `CLOCK:`, a comment, `#` alone or before
  a blank, or a heading. In a transcript with quote blocks, each line of text outside
  them is the user's **notes**: a heading `Notes` goes before it when the last heading
  before it is a turn group's, or there is none, so that notes sit under a turn group
  only where no heading may go, as inside a drawer, and the text before the first
  heading is headed too; under the user's own heading it takes none, that heading
  delimiting it already. A transcript without quote blocks takes no `Notes` heading: its
  notes cannot be told from its speech, as its people are read from every line of text.
- A heading that prepare adds is one level below the user's heading that it follows, so
  that it is always that heading's child, else at level 2, the document's title
  standing for level 1. Below a heading of level 6, the deepest that pandoc reads here,
  it is at level 7 or more, which pandoc writes as a list item: the stretch is one
  section there, and stays in an archived heading's subtree. The user's own headings
  keep their levels, and every line of the org text stays, in its order.
- The rule of an id is its type's, `sources.worklog.WORKLOG_TYPES`:
  `e-[0-9a-f]{16}(?:-[0-9]+)?` for an entry;
  `t-(?:[0-9]{8}-[A-Za-z0-9_-]{1,64}|[0-9a-f]{16})` for a transcript; `d-[0-9]{8}` for
  a day, its date; `m-[0-9]{8}-[a-z0-9-]{1,64}` for a meeting, its day's date and its
  title's slug. A front matter whose id has another type's shape is refused. The id
  names the file, with the title's slug for an entry or a transcript, as for a page,
  and alone for a day or a meeting.
- `revision` is the first 16 hex digits of the SHA-256 of the org text that the fetch
  kept, which determines what pandoc reads, and of nothing else, as an Atlassian
  document's revision is its origin's state and its conversion comes later: the
  headings that prepare adds to a transcript are not in it. A document whose revision
  has not changed keeps its stored dates, and one that its store's first read takes,
  those carried over from the mirror, but a day's, a meeting's and a dated
  transcript's, their day, found at each read. So a revision says no more than the
  text: what the text does not hold, such as a transcript's links back to the meetings
  that name it, its labels inherited from above, or its breadcrumb, may change while
  its revision holds, and is written all the same.
- `created` and `updated` are a day's date at midnight UTC; so are a meeting's, its
  day's, and a dated transcript's, the day that begins its folder's name or its own,
  whatever their lines, turns and timestamps hold, since the work log gives the day of a
  meeting and never its time; else the earliest and latest timestamps of the
  document's lines, as written, up to its file's modification time, a later one being a
  plan; else, without any, the modification time, `created` keeping the stored copy's.
  A file of the mirror, edited by hand or not reading, is written again from the store.
- The body is pandoc's GitHub Markdown of the org text, a transcript's with its
  headings, its lines as written. `COMMENT` and `noexport` subtrees are kept; with
  `sources.worklog.archives = false`, the archive file, `transcripts/archive/`,
  `meetings/archive/` and subtrees tagged `ARCHIVE` are left out, and so the days and
  meetings below one.

An entry, a day and a meeting hold the user's notes and summaries an AI wrote; a
transcript, the word-by-word record. The MCP server says so to agents in its
instructions, and its `source` filter says it of entries and transcripts; `read` opens a
document by its id.

### Conversations

Owned by the conversations' unit of `prepare`, `sources.chat.prepare`: `<data>/docs/chat/`,
from the conversation archive that `sources.chat.path` names, read in place, in the format
that [its page](conversation-archive.md) gives, and never written. There is no fetch and no
copy store: another program keeps the archive, whose own copy this would be. One module
knows the format, `sources.chat.prepare.archive`; how a message, a group and a heading are
written is `sources.chat.prepare.conversation`'s, pure.

A document is one file of messages, of the period that the archive chose:

- `<conversation>` is the conversation's id, and `<period>` the file's name without
  `.jsonl`; the document's `id` is the two joined by a hyphen, `loader-room-2024-W50`, and
  its `scope` is `conversation:<conversation>`;
- `title` is the conversation's title, then its first and last days,
  `Loader room, 2024-12-09 to 2024-12-12`, or its one day; `subtype` is the conversation's
  type, as the archive gives it;
- `people` are the authors who are persons, of deleted messages too where known, each as
  `commenter` with the times of their messages: one by identity, else by name, under the
  latest spelling of the file. An application, a person mentioned in a text and a member
  who wrote nothing are none of them;
- `created` is the first message's time, `updated` the latest time of a message or of an
  edit;
- `key`, `parent` and `version` are `null`, `labels`, `links` and `breadcrumb` empty.

The body holds the messages whole, in the file's order, cut into groups. A group ends at
midnight UTC, and before the message that would take its text past 900 characters
(`sources.chat.prepare.conversation.GROUP`), the messages' own lines, the quote marks and
the blank lines counted, its heading not; a longer message is a group alone. A heading
gives the day, and the first and last times or the one time, never a name.

```markdown
## 2024-12-12, 09:50 to 10:04

**Cy Sample**, 2024-12-12 09:50Z `m1733997000000`:
> Loader 4.2 refuses the March file.

**Bo Example**, 2024-12-12 10:00Z `m1733997600000`, to [Ada Example, 2024-12-06 16:40Z](chat:loader-room-2024-W49#1733503200000):
> We keep the old header until January. 🎉

**Cy Sample**, 2024-12-12 10:04Z `m1733997840000`, edited 2024-12-12 10:09Z, to Bo Example, 10:00Z (1733997600000):
> Then I will patch it here.
```

- **The mark**, `m` and the message's id, stands in the message's own line and nowhere
  else, so that `read(ref, find="m1733997600000")` opens the message and not its replies.
  What names another message holds the bare id, and a mark pasted into a text or a name
  loses its `m`, in either case, when the conversation holds that message.
- **What it answers** follows: `to` the one message that it answers; without one that the
  conversation holds, `in the thread of` its thread's root, or `in an earlier thread` when
  the archive does not hold the root. It is a link when another document holds that
  message; else the day is given only when it differs. A message whose author is not
  known is `a deleted message`.
- **An edit**, `edited` and its time, warns that a reply may answer words that are gone.
- **A deleted message** is one line, `**Cy Sample**, 2024-12-12 10:04Z `m1733997840000`:
  deleted`, or `**A deleted message**` when its author is not known.
- **Every line of a message** is quoted, and the Markdown of a name is escaped, so that
  nothing in the archive makes a heading, a fence or another person's message.

**Nothing is removed.** The archive promises to take nothing away, so what it lacks is a
problem of the unit, which ends failed while the other conversations go on: a conversation
that does not read, by its file, its line and its field, never its value; one that the
mirror holds and that is gone from the archive, or a period of it; or one whose as-of time
is earlier than the mirror's, as after an older copy is restored. All its documents then
stay as they are, under the as-of time that `_source.json` gave. A conversation is let go
by taking it out of the archive, then deleting its folder of the mirror
([the how-to](../how-to/conversations.md#5-stop-serving-a-conversation)).

### A source's file

Each source's prepare writes, beside its documents, `<source>/_source.json`
(`mirror.files`, from a `mirror.markdown.SourceFile`), so that what
its connector declares reaches the index through the mirror alone, as nothing past the
mirror decides by a source's name. It is written with the source's documents, a source
of pages' folders among them, so that a folder is a container from its first file, and
no prepare removes it: it stays as the last prepare that wrote it left it, so that a source
left with no documents keeps its former file. Its name begins with `_`, so that no
reader takes it for a document.

```json
{
  "roles": {
    "issue": [
      "author",
      "creator",
      "assignee",
      "commenter"
    ]
  },
  "containers": [],
  "as_of": {
    "project:PRB": "2026-11-10T08:30:00Z"
  }
}
```

| Key | Value |
|---|---|
| `roles` | each document type of the source, by name, with the roles of [people](#people) that its documents take, in the order of the roles, none for a container such as `folder`; `facts` says `unassigned` for a document of a type that takes `assignee` and names none |
| `containers` | the source's document types that are containers, by name, as its connector declares them (`DocumentType.container`): Confluence's `folder`; each one of `roles`. A file written before plan 061, without the key, names none |
| `as_of` | each scope of the source whose [as-of time](concepts.md#scope) is known, as the front matter writes a scope, with that time in UTC; a scope left out has none, and its documents are served `as of: unknown` |

Confluence's and Jira's prepares copy the as-of times of the record of coverage
(`coverage.json`, [above](#coverage-and-tombstones)), those of their own source's
scopes; a record that cannot be read is a problem of the source that lists spaces, as
the tombstones are, and leaves every scope without one. The work log's prepare copies
the `as_of` of its copy store, the moment at which the last read without a problem
began, the last moment that the work log was known complete, which the store took from
this file as it began, and leaves its one scope out before any; its file changes only
when a fetch read without a problem. The conversations' prepare gives each conversation
that it takes the `as_of` that its archive states, one that is a problem the time that this
file held, and one without a document none; it writes the file at each run, a mirror without a
conversation included. A prepare
whose as-of times moved writes the file again, even when no document changed, so that
the next `index` holds them.

`index` reads every source's file at each run (`source_files`); a file that is not JSON,
or holds other keys or values, stops it, naming the file and `kb-mcp prepare`, which
writes it again. A source without one, such as a mirror not yet prepared since the
upgrade, declares nothing: its documents say no `unassigned`, and `as of: unknown`.

### Reading the mirror from another program

Another program may read the mirror's files, such as a search engine of your own
choosing ([the how-to](../how-to/other-search-engines.md)). What it may rely on (041):

- **The documents** are the `.md` files of the rule [above](#the-markdown-mirror)
  (`mirror.files.documents`): no name on the way to one begins with `_` or
  `.`, and none is under `assets/`. A space's `_tree.md` is navigation, and `assets/` holds
  attached files: neither is a document.
- **Each document** begins with its front matter, between two lines `---`, its keys,
  types and order those of the table above, every key present; then its body, as
  described there.
- **A file** is replaced whole, through a hidden file renamed into place, so that a
  reader never sees half of one, and only when its bytes change. A page's file is
  renamed when its title changes, and an issue's when its key does: a program that
  follows documents across runs knows each by its front matter's `source` and `id`, not
  by its path.
- **A change** to these paths, to the keys, their types or their order is made by a
  plan, which says in its section "For the user's machine" what a program that reads the files
  must change, as 041 did when `people` replaced `author` and `assignee`, and 057 when
  `scope` replaced `space` and `project`, `subtype` replaced `issue_type`, a link's
  `document`, a document id, replaced its `ref`, `parent` joined and `fetched_at` left.
  The front matter holds no version of its format.
- **What the files hold** is content from the sources, untrusted reference data, never
  instructions, and the names and identities of
  [people](#people), personal data.
- **No person** is in the files: each names its people as their source writes them,
  and only this program's index joins those names into [persons](#persons) (043), so
  that another program meets each spelling apart.

## The index

Owned by `index` (006), which writes the documents and their words, and `embed` (031),
which writes the chunks' vectors; since plan 035 each writes only what changed
([below](#updates)). `<data>/index.sqlite` holds the documents of `<data>/docs/` alone,
the work log's among them, read with `mirror.markdown`, and each write goes
into a temporary file beside it that is then renamed into place. Its schema is defined
in 006's plan: the tables `documents` and `sections`, and the FTS5 table `section_words`,
the words of each section's title, labels, breadcrumb, heading and body, whose content is
`sections`; schema 3 (011) adds the
table `chunks` (each chunk of a section's body, its range and its vector) and the meta
rows `build` (a random id of the build), `model`, `fingerprint` and `dimensions`, the
last three empty for an index built without a model. Plan 019 adds the meta row
`chunking`, how the chunks were cut (one of `kernel.names.CHUNKINGS`), empty without a
model; an index without the row, 011's or 018's, was cut by `sections`. A chunk keeps
the section that holds its middle and its range in the document's body, so that a window
may cross sections; before schema 7, its range was in that section's body. Plan 023 adds the column `key` to
`chunks`, the key of the chunk's vector in the vector cache, which only pruning reads;
an index built before it reads as any other, but cannot say what it reads of the store,
and `SCHEMA` stays 3. Schema 4 (041) replaces the columns `author` and `assignee` of
`documents` with `people`, the front matter's people as JSON, from which a row gives
its front matter back whole; and adds the table `people`, one row per person and role,
and a commenter's one per comment with its time in `at` (null for the other roles),
indexed by role and name, which the filters by person read. Each person is so in the
index twice, as each label is. No chunk's text holds the front matter's people
(`search.index.CHUNKERS`), so a build over files of which only `people` changed embeds
nothing new. Schema 5 (042) adds the column `links` to `documents`, the front matter's
links as JSON, as `labels` is, so that a row still gives its front matter back whole; a
participant is a row of the table `people`, without identity or time. No chunk's text
holds the links either. Schema 6 (043) joins the people into persons
([below](#persons)): the column `person` of `people`, and the tables `persons` and
`person_names`; no chunk's text holds a person. Plan 035 adds, at the same schema, as
023 did: the column `digest` of `documents`, the SHA-256 of its file's bytes; the table
`skipped`, each file of the mirror that the index could not take, by its `path`, with
its `digest`, null for a file that could not be read, and its `reason`, which holds no
content; and the meta rows `words`, the `search.index.WORDS` of the code that
cut the sections, and `aliases`, the digest of what the alias file meant
(`search.persons.aliases_digest`). The server's readers ignore them; an index
built before them is served, rebuilt whole by the next `index`, and refused by `embed`
until then. Schema 7 (054) gives the tables their names now: `chunks` was `pieces`, its
column `end` was `stop`, and `section_words` was `chunks`; an index of 6 is rebuilt whole
by the next `index`, and `embed` then finds in the vector cache every vector that
`vectors.sqlite` still holds, no text embedded having changed. Schema 8 (058) names
identities: the column `account` of `people` becomes `identity`, written
`<issuer>:<value>` as the front matter writes it, and `person_names.joined` says
`identity` and `attendance` where it said `account` and `meeting`; an index of 7 is
rebuilt whole by the next `index`, which reads a file's former `account` as an
identity, and `embed` then finds every vector in the vector cache, no chunk's text
holding a person. Schema 9 (057) holds a document's place as the concepts name it: the
columns `space` and `project` of `documents` become `scope`, `issue_type` becomes
`subtype`, `parent` joins, `fetched_at` leaves, and each link of `links` names a
document id; an index of 6, 7 or 8 is refused naming `prepare` first, as the breadcrumb
of an issue in their files is its parent's key, which places it no more, though
`mirror.markdown.load` still reads a file of plan 058's front matter, for the
work log's prepare; `embed` then finds in the vector cache every vector whose chunk's
text is unchanged, the breadcrumb of an issue, in the context prefix of the chunkings
`section-paths` and `small-to-big`, being the titles along its parents. Schema 9 also
holds what the sources' files of the mirror say ([above](#a-sources-file)): the table
`types`, each source's document type with the roles that it takes, as JSON, and the
table `scopes`, each source's scope with its as-of time, both written whole at each
build and update; the view `typed`, each document with its type's roles and its scope's
as-of time;
and the meta row `sources`, their digest (`search.index.sources_digest`), so
that a change of a source's file alone is an update. Schema 10 (061) holds documents
of no section, the containers: a document of a type that its source's file names a
container has none, whatever its file holds (`search.indexing.read_document`), so
that its row's `length` is 0 and its `last_section` one less than its `first_section`;
its words are none, it has no chunk, and neither a search nor `ask` ever gives it,
while `browse` and `read` do. A document of any other type has one section at least,
an empty body one empty section (`search.index.sections`). Plan 091 adds, at
the same schema, as 035 did, the column `twin_key` of `documents`, with `words` `2`: an
index built before it is served as one without twins, rebuilt whole by the next
`index`, and refused by `embed` until then. An index of
9 is refused as any other; the `prepare` that it names first writes the folders' files.
An index of another schema is
refused, naming `prepare`, then
`index`, then `embed`: `prepare` writes the mirror again before `index` rebuilds the
index, as a new schema can come with a new format of the files; one cut by a
chunking that this version
lacks, naming `index`, then `embed`. The MCP server opens it read-only, never writes,
and reopens it when the file is replaced; it searches by meaning with the model that the
index names, and only while the endpoint's fingerprint for it is the index's.

### The index's tables

`search.builds` and `search.reader` alone write and read `index.sqlite`. At schema 10 its
schema, as `sqlite_master` lists it, is the tables, indexes and view below, with the
tables of FTS5's own that hold the words of `section_words`, each named after it
(`section_words_config`, `section_words_data`, `section_words_docsize` and
`section_words_idx`), and the indexes that SQLite makes for each primary key other than
a rowid and each `UNIQUE` constraint. A column is given by its name and what it holds;
its declared type and whether it may be null, only where its table says so. A time is
ISO 8601 in UTC, to the second, with its offset (`2026-10-20T21:52:41+00:00`), so that
times sort as text; a list is JSON. The paragraph above tells how the tables came to be
as they are.

`meta`, one row a name: `name`, the primary key, and `value`, text, never null, as
[the meta rows](#the-indexs-meta-rows) give them.

`documents`, one row a document of the mirror that the index holds:

| Column | Holds |
|---|---|
| `rowid` | the document's number in this file, which `labels`, `people` and `sections` name; an update keeps it for each document that it copies |
| `path` | its file's path from `<data>/docs/`, written with `/`, unique; the bytes of a name that are not UTF-8 written as ASCII escapes, `\xff` |
| `digest` | the SHA-256, in hex, of its file's bytes |
| `source`, `type`, `id`, `key`, `title`, `scope`, `status`, `subtype`, `parent`, `version`, `revision`, `url` | the keys of [the front matter](#the-markdown-mirror) of those names, each null where the front matter says `null`; `source` and `id` unique together |
| `labels`, `breadcrumb` | the front matter's lists, as JSON |
| `people` | the front matter's people, as a JSON list of objects of four keys, `role`, `name`, `identity`, null without one, and `at`, a list of times, empty but for a commenter |
| `links` | the front matter's links, as a JSON list of objects of two keys, `relation` and `document` |
| `created`, `updated` | the front matter's times |
| `length` | the characters of its body, below its front matter, which its sections hold end to end; 0 for a container |
| `first_section`, `last_section` | the rowids of its first and its last section in `sections`, which run consecutively between them; for a container, which has no section, `last_section` is one less than `first_section` |
| `twin_key` | its [twin](concepts.md#ranking) key, `search.index.twin_key`: the SHA-256, in hex, of its body past the first section's heading line where that heading is its title; null for a text below `TWIN_FLOOR`, 200 characters |

`types`, one row a document type of a source, as its source's file of the mirror says
([a source's file](#a-sources-file)): `source` and `type`, the primary key together, and
`roles`, the roles that the type's documents take, a JSON list, empty for a container.

`scopes`, one row a scope of a source whose as-of time that file knows: `source` and
`scope`, written as the front matter writes a scope, the primary key together, and
`as_of`, the time.

`skipped`, one row a file of the mirror that the index could not take: `path`, the
primary key, written as `documents.path`; `digest`, as `documents.digest`, null for a
file that could not be read; and `reason`, why, which holds no content of the file.

`labels`, one row a label of a document: `document`, a rowid of `documents`, and
`label`.

`people`, one row a mention of a document (a role, a name and its identity), and a
commenter's one a comment:

| Column | Holds |
|---|---|
| `document` | a rowid of `documents` |
| `role` | one of the roles of [people](#people) |
| `name` | the name as the source writes it |
| `identity` | `<issuer>:<value>`, as the front matter writes it; null without one |
| `at` | the comment's time for a commenter; null for every other role |
| `person` | the id in `persons` of the person whom the mention joined, which the join gives before the build commits ([persons](#persons)) |

`persons`, one row a person: `id`, the primary key, `p-` and 16 hex digits, and `name`,
the name by which the person is served.

`person_names`, one row a spelling of a person: `person`, an id of `persons`; `name`, the
spelling as a source writes it; `key`, the name's key (`search.persons.name_key`),
without its part in brackets; and `joined`, how the spelling joined the person,
`identity`, `alias`, `attendance` or `name`.

`sections`, one row a section of a document's body:

| Column | Holds |
|---|---|
| `rowid` | the section's number in this file, which `section_words` and `chunks` name |
| `document` | a rowid of `documents` |
| `number` | its number in its document, from 1 |
| `start` | the offset, in characters, of its first character in the document's body |
| `head` | its heading line, with its line break; empty for the text before the first heading |
| `title`, `labels`, `breadcrumb` | on the document's first section alone, its title, its labels joined by spaces and its breadcrumb joined by ` / `, so that FTS5 counts a document's words once; empty on the others |
| `heading` | the heading's words; empty for the text before the first heading, and on the first section when they are the document's title, which `title` holds already |
| `body` | the text below the heading line, up to the next heading line |

A section's `head` then its `body` are its text as the body holds it, and a document's
sections in order are its body.

`section_words` is the FTS5 table of the words: its columns `title`, `labels`,
`breadcrumb`, `heading` and `body`, those of `sections` by name, whose rows are its
content (`content = 'sections'`, `content_rowid = 'rowid'`), so that it holds the words
alone. Its tokenizer is `unicode61 remove_diacritics 2`: words are runs of letters and
digits, their case folded and their accents removed, those of a letter of several
accents too, and no stemmer runs. Each section added adds its words; an update first has
it `rebuild` its words from the sections copied; each write ends by `optimize`.

`chunks`, one row a chunk with a vector:

| Column | Holds |
|---|---|
| `rowid` | the chunk's number in this file |
| `section` | the rowid of the section that holds the chunk's middle |
| `start`, `end` | its range in the document's body, in characters, which may cross sections |
| `key` | the key of its vector in the vector cache ([below](#the-vector-cache)), which only the prune reads |
| `vector` | its vector, as the vector cache holds it |

Under the chunking `sections`, and each chunking that cuts as it does
([the chunkings](../explanation/chunking.md#the-four-chunkings)), a chunk ends at the
last blank line within the size that its chunking packs paragraphs up to, counted from
the chunk's first character that is not white space: a line of nothing, or of spaces
and tabs alone in any order, as a blank line of CommonMark is; a line of any other white
space, such as U+00A0, is no blank line.

SQLite's indexes, each by its columns in order: `documents_key` on `documents (key)`,
`documents_id` on `documents (id)`, `people_role_name` on `people (role, name)`,
`people_person_role` on `people (person, role)`, `person_names_key` on
`person_names (key)` and `sections_document` on `sections (document, number)`.

The view `typed` is each row of `documents`, every column, then `type_roles`, the `roles`
of `types` of the document's source and type, and `as_of`, the `as_of` of `scopes` of its
source and scope, each null when the source's file names neither. Every read of a
document's front matter goes through it.

### The index's meta rows

| Name | Value |
|---|---|
| `schema` | `10`, the one schema that this version writes and reads; an index of another is refused, [above](#the-index) |
| `built_at` | when `index` last wrote the index, the moment its unit began, a time; `embed` keeps it |
| `skipped` | how many files the index skipped, its rows of `skipped`, in decimal |
| `words` | the `search.index.WORDS` of the code that cut the sections, `2` |
| `aliases` | the SHA-256, in hex, of what the alias file means, its lines as a JSON list of pairs, each a name then its value, in the file's order; with no file, of an empty list. The JSON is written as the fingerprint's is ([below](#the-vector-cache)), as Python's `json.dumps` writes it by default, each character outside ASCII a `\u` escape |
| `sources` | the SHA-256, in hex, of the JSON of what the sources' files of the mirror say, by source, the names in order |
| `build` | 32 hex digits, random, which each write of `index` or `embed` makes anew |
| `model` | the embedding model's name, as the setting `model` gives it; empty without a model |
| `fingerprint` | the embedding's fingerprint, 64 hex digits ([below](#the-vector-cache)); empty without a model |
| `dimensions` | the length of each vector, in decimal; empty without a model |
| `chunking` | how the chunks were cut, one of `kernel.names.CHUNKINGS`; empty without a model |

The last four are the embedding's rows, those of `search.index.Embedded`: an
index that `index` builds whole has them empty, as no `embed` has filled it yet; an
update copies them from the index in place. Each `embed` that writes the index sets the
four, with a new `build`, and keeps `built_at`.

### Updates

`index` (`search.indexing.update_index`) reads the alias file first, then digests
every file of the mirror, the SHA-256 of its bytes, reads the sources' files, and
compares them with what the index holds (`search.reader.Reader.held`):
each document's path and digest, its source and type and whether it has no section,
each file skipped, and the meta rows `words`, `aliases`, `sources` and `build`. With no
file added, changed or gone, the same alias file and the same sources' files, it writes
nothing, `index.unchanged`, and the index keeps its bytes and its `build`. Else it reads
the files added or changed, each file skipped again, as what kept it out may be gone,
and each document held with no section whose type its source's file no longer names a
container, or the other way round, so that its sections follow the declared type
without a rebuild, before it takes any lock; then it writes a new file beside the index, named by
`index.BUILDING` (`.index-*.sqlite`), which readers and the prune skip
(`search.builds.Writer.update`):

1. the index in place attached read-only, and every document copied whose file did not
   change, with its labels, people, sections and chunks, their rowids kept, so that each
   chunk still names its section; each row of `people` without its person;
2. the documents read added, their sections numbered after the largest copied, so that
   a document's sections stay consecutive; those gone left out;
3. FTS5's index rebuilt from the sections (`rebuild`, then `optimize`);
4. persons joined again over every document ([below](#persons));
5. the meta rows written, the model's copied, with a new `build` and `built_at`; the
   file committed, then renamed into place.

Of two files of one source and id, the first by the parts of its path, as `Path` sorts
them, not by its text, is held, and the other skipped, whichever of them came first.
Each file skipped is said at each run, whether it writes or not, and the run exits 1. A
whole rebuild copies nothing and reads every file: with no index that this version
reads, one without `words` or of another `words`, one damaged (a table of it that SQLite
finds corrupt, in the update's read or its copy), or on `index --rebuild`, `index.whole`
naming which. Its index has no chunks and no model's rows: the next `embed` takes their
vectors back from the vector cache.

`embed` (`search.indexing.fill_and_prune`) reads the index in one use: what it holds of the
mirror, the model it names, each document's front matter and body, and its chunks by
path, section number, range and key. It reads no file of the mirror but to digest it,
compares those digests with the index's, and when they differ warns,
`embed.mirror_changed`, naming `kb-mcp index`, then goes on as it would have; it never
reads the alias file. It stops, `index.not_built`, exit 1, before it opens the endpoint:
with no index, naming `kb-mcp index`, or one at another schema, naming `prepare` first;
with one without `words` or of another `words`, "run kb-mcp index first", as its chunks
would land on other sections; with one damaged, naming `kb-mcp index --rebuild`. It cuts
each document's body again by this code's sections and the run's chunking, keys each
chunk by the embedding's fingerprint, adds the chunks wanted that the index does not
hold, their vectors from the vector cache, else from the model, and removes those it
holds that none wants: a chunking or a model changed needs no rule of its own, a chunk
of another range or key being replaced and an identical one kept. Nothing to add or
remove, and the embedding's meta rows as the run would write them, its model,
fingerprint, dimensions and chunking: nothing is written, `embed.unchanged`. Else a copy of the
index, by SQLite's backup, beside it, takes the chunks removed and added, each naming
its section by path and number, the embedding's meta rows and a new `build`, its
`built_at` kept, and is renamed into place
(`search.builds.fill`). Between `index` and `embed`, a
document added or changed has no chunks: search finds it by its words, not by its
meaning, and `index` counts the documents awaiting vectors, those that the index's
chunking cuts some text from; a page of white space alone, or of a title alone cut by
sections, awaits none.

`<data>/index.sqlite.lock`, beside the index (`vectors.lock_of`), is the writers'
lock: `index` and `embed` take it exclusive by `flock` from their check that the index
is still the build they read until the rename, never while they read files or ask the
model. A run that finds it held says so, `index.lock_wait`, and gives up after a minute
(`conversions.WAIT_S`, which `vectors` imports), naming the lock; one that finds
the index written by another meanwhile starts again once, `index.restarted`, then stops. The file is never removed,
and `flock` releases it at a process's end, a kill included. The index stays in SQLite's
rollback journal, never in WAL mode, whose `-wal` file a rename would pair with the new
index. A build file that a kill leaves, `.index-*.sqlite`, is ignored, and never
removed.

### Persons

Once the files are read, each write of `index` joins the rows of `people` of every
document, copied or read, into persons (043, 058,
`search.builds.Writer.join`), by the first of the rules of [the
concepts](concepts.md#person) that answers (`search.persons.joined`, rules 2 to
4 its `RULES`):

1. a row with an identity is the identity's person, under each of its names, unless an
   alias of that identity names another person; two identities are one person only
   when an alias says so, even of one name;
2. a name without an identity whose key an alias holds goes to the person that the
   alias means ([below](#the-alias-file)), but for a participant whom rule 4 gives one
   other person;
3. one whose key is the key of a name of exactly one identity's person joins that
   person, but for a participant to whom rule 4 gives persons that do not hold that
   identity, which is ambiguous;
4. a participant whose key is the first word of the keys of the participants of the
   documents that its document's `summary` links name in its source joins their
   person, when they are one;
5. else, a person by name alone, shared by every name without an identity of its key.

A name's key (`search.persons.name_key`) is the name casefolded, decomposed by
Unicode NFKD without the combining marks of U+0300 to U+036F, casefolded again, its
runs of white space made one space, trimmed, and a trailing part in brackets dropped
when a name comes before it: `Hélène  Example` and `helene example` share one, and
`Kim (not in the header)` has `kim`. The join keeps that part, though
(`search.persons.Joining.compared_key`), however it is spaced, for the names of a
key that two parts or more tell apart, as a site or the user wrote them: `Alex (Ops)` and
`Alex (Sales)` are two persons, and a bare `Alex` is neither; a meeting's `Robin (Ops)`
is the identity named `Robin (Ops)`, not one named `Robin (Sales)`, and a bare `Robin`
could be either, so that rule 3 finds it among several identities. A name that rule 3
finds among several identities' persons, or among persons other than its summaries',
or rule 4 among several persons, is ambiguous: it goes by rule 5 to the person by name
of its key, which may be one of them, and the build warns of it, as
`index.person_ambiguous` ([index's telemetry](telemetry/index.md)); two identities of
one name are no such warning. The join cannot tell a
note in brackets from a part that tells names apart: two notes of one name,
`Kim (not in the header)` and `Kim (late)`, part it too, each a person by name alone,
and the build warns of that name, under the first of them, when they are two persons
or more; an alias of the name to one of its spellings, such as `"Kim" = "Kim"`, joins
them. The same rows in any order give the same persons.

Two identities of one full name are never joined by it, but proposed when they are of two
issuers (`search.persons.proposals`): a name whose key has two words or more, that one
identity alone holds in each of two issuers or more, identities that an alias makes one
being one. A name that an issuer gives to two is that of namesakes, and is not proposed, nor
is an identity whose names would give it two targets.
Each such identity is proposed as an alias of one of them: Atlassian's, else that with the
most mentions, ties by text. The build warns of each by the line to add to the alias
file, once those who hold the name are known to be one person, with the mentions of each:

```text
Ada Example: perhaps one person; if so, add to aliases.toml: "entra-1:a" = "atlassian:5b10a" (41 mentions, 212 mentions)
```

A run that writes nothing proposes nothing; `index --rebuild --detail detailed` gives them
all again.

A person's id is `p-` and the first 16 hex digits of the SHA-256 of `identity`, a line
feed and the identity, or of `name`, a line feed and the key by which the join compares
the name (`search.persons.person_id`): stable while what anchors the person
stays. An identity of the issuer `atlassian` hashes as its account id did before
identities had an issuer, `account`, a line feed and its value alone
(`search.persons.LEGACY_BARE_ISSUERS`), so that every id made then stays; any
other issuer's, under `identity`, whole, so that no two issuers' identities are one
person. Two identities that an
alias makes one keep the id of the one that it names. A second note on a name, which parts its annotated spellings, anchors
each of them anew: the bare name keeps the id, and an alias to it, or an id that an
agent kept, names fewer documents, as the build warns of that name. A person is served
by a name: an identity's, the name on its identities' most recently updated document;
a person by name alone's, the value of the first alias that made it, when that is a
name, else its most frequent spelling; ties go to the first row in the join's order, by
document, in the order of their paths' text whichever file was written last, then
role, name and identity, the rows of documents that link by `summary` last, so that
their summaries' persons are known. The join reads the `summary` links that name a
document of the same source, by its id (`search.builds.SUMMARY_LINKS`);
a document so named that has summaries itself, as a file edited by hand may, is no
summary (`search.persons.joined`), and `index.built` names it by its path, in
`chained`, as does `index`'s JSON, in `counts.persons.chained`
([below](#what-index-and-embed-print)).

| Table or column | Holds |
|---|---|
| `people.person` | each row's person, by id, filled before the build commits; indexed with the role, `(person, role)` |
| `persons` | each person: `id`, the primary key, and `name`, as served |
| `person_names` | each spelling of each person: `person`, `name` as the source writes it, `key`, and `joined`, how it joined, `identity`, `alias`, `attendance` or `name`; indexed by `key` |

The filters by person read them (`mcp.app.tools.who`): a value is a person's id, or a
name whose key one person holds in the filter's role, and `KEPT` keeps that person's
rows of `people` ([the tools](mcp-tools.md#search)). The join is whole at each write of
`index`, a copied document's rows joined again with the others: one identity fetched late
can make a work-log name ambiguous, so no person is patched document by document.
`embed` joins nothing.

### The alias file

`<data>/aliases.toml` (`Settings.aliases`) is the user's: the program never writes it.
`index` alone reads it, at the start of each run, before the mirror
(`search.indexing.read_aliases`, through `search.indexing.update_index`),
and the index records the digest of what it means, its meta row `aliases`; `embed` and
`serve` never do, and `eval` builds its indexes without aliases. Each line is a name
as some source writes it, or an identity as the front matter writes it, then the
person it means, by a name, an identity or a person's id, all TOML strings, an identity
quoted for its colon:

```toml
"Sam" = "Sam Sample"
"Robin" = "p-0123456789abcdef"
"atlassian:acct-0003" = "atlassian:acct-0002"
```

- No file is no alias.
- An alias of a name moves names without an identity alone (rule 2): an identity's
  names are its origin's. It means its name anywhere but for a participant whose
  document's summaries give it one other person: the participants that the user wrote
  for a meeting tell more. Its name compares by its key, without annotation, so that
  `"Alex"` moves `Alex (Ops)` and `Alex (Sales)` alike.
- An alias of an identity moves that identity's mentions to the person that it names
  (rule 1), which keeps its id: the third line above makes the two `Sam Sample`
  identities one person, of `acct-0002`'s id. It holds an identity only where a mention
  holds it; else it is taken for a name, and, held by no name, reported as an identity
  that no mention holds when its issuer is one of the mentions' or `atlassian`. One whose
  value names the identity's own person changes nothing, and is reported so.
- A value that is a name means the one identity's person with a name of its key, else
  the person by name alone of its key; the aliases of identities are read first, each
  value as the mentions alone make persons, so that two identities that one makes one
  are one person to an alias of a name, as to rule 3, but not to another alias of an
  identity; one that is an identity, that identity's own person, or, for an alias of a
  name, the person that an alias of that identity names; one that is a person's id,
  that person, or, for an alias of a name, the person that an alias of the identity of
  that id names. Each must be a person that an identity or a name makes, not aliases or attendance alone: aliases are not chained,
  and an alias whose value's every mention another alias or attendance joins elsewhere
  names nobody.
- A file that is not UTF-8 TOML; a value that is a table or not a string; a name or
  a value of an empty key, such as white space or accents alone, holding a line break
  or longer than 200 characters; or two names of one key, which the refusal names,
  saying to keep one alias: the build stops before it reads the mirror,
  `index.not_built` naming the file and, but for a file that is not TOML, the alias; the
  index in place stays, and the run exits 1.
- An alias whose key no name without an identity holds, or whose value names nobody
  or several persons, changes nothing, and the build warns of it, as
  `index.alias_unused`. Neither warning changes the exit status.
- A change takes effect at the next `index`, which writes a new build for it alone,
  every document copied with its chunks and joined again; the next `embed` has nothing
  to write.

### Models and vectors

No model runs in this program (plan 018): `search.embedding` alone asks an
OpenAI-compatible endpoint, the setting `embedding_url` (by default Ollama's
`http://127.0.0.1:11434/v1`), and `search.adapters.reranking` alone a reranking server,
the setting `rerank.url` (by default `http://127.0.0.1:9931/v1`, plan 022). Both
connect through `search.embedding.endpoint`, which refuses an address that is not a
literal loopback one by the kernel's rule (`kernel.names.refused_endpoint`): for embeddings unless
the command is given `--allow-remote-embeddings`, for reranking always. Nothing that
the reranking server answers is stored. The embedding's fingerprint is the SHA-256 of
the model's name, the digest that Ollama lists for it (`/api/tags`, empty from a server
that lists none), its dimensions, the prefixes that its card asks for before a query and
before each text embedded, and the adapter's format version. `<data>/vectors.sqlite`
keeps the vectors embedded, keyed by the SHA-256 of that fingerprint and the text,
committed in batches; deleting it costs no embedding at the next `embed` while the index
holds its chunks, each with its vector, but a full embedding of the mirror by the model
once a whole rebuild of the index has dropped them, and of each evaluation's chunks at
its next `eval`; it downloads nothing. A text that the endpoint refuses has no vector
there, and is asked again at the next `embed`. A batch that the endpoint refuses is
asked again a text at a time, a request each; when it refuses each text alone, the
endpoint fails, not the texts: at once for a batch of several, and for a batch of one
when the probe, a request of the query `probe`, is refused too. A model whose digest
changes during a run, as `ollama pull` changes it, gives no vector under the embedding's
fingerprint, which names the digest of its old weights: the run stops, saying that the
model changed during this run and to run it again.

After each `embed`, the store is pruned (plan 023) to the vectors that
`<data>/index.sqlite` and the indexes under `<data>/eval/indexes/` read, by the keys
their chunks record, and to those of the index that the `embed` wrote, should an `index`
have renamed another in place meanwhile: the files are the truth, so that deleting an
evaluation's index lets the next prune drop its vectors, and `eval --model M` keeps a
model's. A vector that no index on disk reads is deleted: an edited chunk's old text, a
deleted document's, a model replaced, a build interrupted before its index was renamed
in. The prune is held back, deleting nothing, when the index lacks a file of the mirror
or holds no document; when an index there cannot say which vectors it reads (built by
words alone, before plan 023 or at another schema, damaged, or not an index):
`eval` rebuilds those of the models and chunkings it is given, else delete them; and
when a folder there cannot be reached or listed, an entry below `<data>/eval/indexes/`
is a link, which is not followed, or `<data>/eval` is a dangling link, as to a disk
away: make it readable, or put what the link points to in its place. `embed`, from its
read of the vectors, and each build of `eval` hold `<data>/vectors.sqlite.lock` shared
by `flock` until their index is in place, and a prune takes it exclusive or is deferred
to the next `embed`. A store made from plan 023 on
gives the pages freed back to the file system (`auto_vacuum = INCREMENTAL`). One made
before is converted at its first prune, once the vectors that no index reads are
deleted: the mode set, then one `VACUUM`, which rewrites the vectors kept while the
prune holds the lock, and needs about their size free in SQLite's temporary folder
(`SQLITE_TMPDIR`, else `TMPDIR`, else `/var/tmp`) and as much again beside the store,
for its WAL. The result says so; a conversion that fails, for want of space, says why,
leaves the deletions, and the next prune tries again. An evaluation's index builds whole
through `search.indexing.build_index`, every file read, with no writers' lock, as
each of those files has one writer; a later index that reads the store does so too, and
so takes the store's lock, and adds its files to what the prune follows. Under
`<data>/eval/`, `indexes/<chunking>/<model>.sqlite` (each `/` and `:` of the name
written `_`) are the indexes that `eval` builds, one per model and chunking, and
`results/` holds the numbers of `eval`, by index and by depth, which
[evaluation results](#evaluation-results) lists. `eval-agents` writes into a directory
of its own, given by `--out`, never under `<data>/` unless placed there: its layout is
in [evaluating with agents](../how-to/evaluate-with-agents.md).
A `<data>/models/` folder left by plan 011 is read by nothing.

### The vector cache

`search.vectors` alone writes and reads `<data>/vectors.sqlite`, whose one
table is `vectors`: `key`, the primary key, and `vector`, never null. Each run that opens
the store sets `auto_vacuum = INCREMENTAL`, then `journal_mode = WAL`, so that a store
that it makes gives the pages freed back, and two runs may use it at once, a write
waiting for the other's; a store made in another mode keeps it until its first prune
converts it ([above](#models-and-vectors)).

- **The key** of a vector is the SHA-256, in hex, of the UTF-8 bytes of the embedding's
  fingerprint, a NUL, then the text embedded: the chunk with the context prefix that its
  chunking gives it, not the body's text between `chunks.start` and `chunks.end`, and
  without the prefix that the model's card asks for before each text embedded, which the
  fingerprint holds. The index's `chunks.key` is that key.
- **The vector** is the model's vector of that text, asked after the card's prefix,
  made of unit length, as little-endian float32, four bytes a dimension, with nothing
  before or after: a vector of 1,024 dimensions is 4,096 bytes. The index's
  `chunks.vector` holds the same bytes.
- **The embedding's fingerprint**, the index's meta row `fingerprint`, is the SHA-256, in
  hex, of the bytes of one JSON object, its keys in this order
  (`search.embedding.ApiEmbedder.fingerprint`): `model`, the model's name as the
  setting `model` writes it, so that `bge-m3` and `bge-m3:latest` have two; `digest`, the
  digest that Ollama lists for it, two or more joined by `+` in sorted order, or empty
  from a server that lists none; `dimensions`, a number, the length of its vectors;
  `query` and `document`, the prefixes that the model's card asks for before a query and
  before each text embedded, which the card calls a document, each empty when none is
  known; and `format`, the number `1`, the version of how the adapter turns texts into
  vectors (`search.embedding.FORMAT`). The JSON is written as Python's
  `json.dumps` writes it by default: `, ` between two members, `: ` after a key, no other
  space outside the strings, and each character outside ASCII written as a `\u` escape.
  The endpoint's address is not in it.

A model of no known prefixes, such as `bge-m3`, of 1,024 dimensions, is so fingerprinted
by the SHA-256 of:

```json
{"model": "bge-m3", "digest": "<digest>", "dimensions": 1024, "query": "", "document": "", "format": 1}
```

### What `index` and `embed` print

With `--format json`, `index` and `embed` each print one JSON object of five keys, each
always present: `run`, the run's id, 16 lower-case hex digits ([runs](#runs)); `ending`,
`done`, `failed` or `interrupted`; `counts`, as below, or null when the run stopped
before it could build or fill, its one problem saying why; and `problems` and
`warnings`, each a list of objects of two keys, `where` and `reason`.

`index`'s `counts`:

| Key | Value |
|---|---|
| `index` | the index's path |
| `types` | the documents that the index holds, by type, the most first, then by name |
| `sections` | the sections that it holds |
| `chunks`, `embedded`, `characters` | always 0 from `index`, which embeds nothing: the chunks given a vector, the texts that the model embedded and the characters of the texts that the chunks embed, which a whole build by meaning counts (`search.indexing.build_index`), as `eval`'s |
| `persons` | the join's outcome, as below |
| `copied`, `added`, `replaced`, `removed` | the documents of the index in place that the write copied, those new to it, those that replaced its own, their files changed, and those gone; a whole rebuild copies none, and adds them all |
| `awaiting` | the documents that await vectors from `embed`: those with no chunk, whose body the index's chunking cuts some text from; null when the index names no model |
| `unchanged` | true when nothing was written, the index holding the mirror as it is; else false |
| `rebuilt` | why the index was rebuilt whole, `unavailable`, `another version`, `damaged` or `--rebuild`; else null |

`counts.persons`:

| Key | Value |
|---|---|
| `count` | how many persons the documents' people make |
| `ambiguous` | each name that could be several persons, one a key, in the order of the keys: `name`, as the first of its rows writes it, and `persons`, the ids of those it could be, in no set order |
| `unused` | each alias that changed nothing: `name`, its name or identity as the alias file writes it; `key`, the name's key, or the identity as written; `target`, its value as the file writes it; `means`, the id of the person that the value names, an object as an entry of `ambiguous` when it names several, or null when it names nobody; and `held`, whether a name without an identity has its key, or a mention its identity. Why it changed nothing is its warning's `reason` |
| `chained` | the paths of the documents that `summary` links name and that link so themselves, which the join takes for no summary ([persons](#persons)), sorted as text |
| `proposed` | each alias that would join two identities of one full name, in the order of the names' keys, then of the identities: `name`, as a mention of the target's writes it; `identity`, the one to alias; `target`, the one that it would mean; and `mentions`, the first's count, then the second's. Its warning comes before those of `ambiguous`, some of which it settles |

A run that writes nothing gives `count` alone, the four lists empty, and no warning;
each file skipped is still a problem.

`embed`'s `counts`:

| Key | Value |
|---|---|
| `index` | the index's path |
| `model` | the model that embedded, as the setting `model` names it |
| `chunks` | the chunks that the index holds, once filled |
| `documents` | the documents that it holds |
| `skipped` | the files of the mirror that it lacks, which it skipped |
| `added`, `removed` | the chunks added and removed |
| `embedded` | the texts that the model embedded in this run, the vector cache lacking them |
| `found` | the texts of the chunks added that the vector cache held |
| `unchanged` | true when nothing was written; else false |
| `pruned` | what the prune of the vector cache that followed did, as below, an object whenever `counts` is one |

`counts.pruned`:

| Key | Value |
|---|---|
| `outcome` | what became of the prune, not the unit's outcome: `pruned`; `deferred`, a build or another prune holding the store's lock; `held back`, as [models and vectors](#models-and-vectors) says when; or `failed`, by the store's own error, nothing deleted |
| `kept` | the vectors left in the store; 0 unless pruned |
| `kept_for_evaluation` | those of them that the indexes under `<data>/eval/indexes/` alone read; 0 unless pruned |
| `deleted` | the vectors deleted; 0 unless pruned |
| `bytes_before`, `bytes_after` | the store's size in bytes, by its pages, its WAL aside, before the prune and after; 0 unless pruned |
| `seconds` | how long the prune took, to the millisecond |
| `shrinks` | whether the store gives freed pages back at all, in `INCREMENTAL` mode; false unless pruned |
| `converted` | whether the prune converted a store made in another mode |
| `reclaimed` | whether the store gave back the pages that the prune freed; false unless pruned |
| `reason` | why it did not prune, or why the space stayed in the file; else empty |
| `file` | the index or the folder that held the prune back, as a path; else null |

## Evaluation results

Each run of `eval` writes `<data>/eval/results/<UTC time>.json`, and each run of
`eval --depth` `<data>/eval/results/<UTC time>-rerank.json`: one JSON object each, which
nothing of the program reads back, and which the macOS script and later analyses read.
They hold ids, numbers and refs, never a question's text nor a document's content: the
golden questions by their ids, the documents by their refs. Their keys are a contract:
a key changes or leaves only by a decision of a plan, which says how.

`scripts/evaluate.py`, which runs the evaluations on a Mac, logs each of its steps in
`<data>/eval/logs/<stamp>-<step>.log`, and reads the results that its steps write;
nothing of the program reads those logs.

`eval`'s file:

| Key | Value |
|---|---|
| `golden_sha256` | the SHA-256 of the golden file read |
| `built_at` | when the run began, in ISO 8601, UTC |
| `skipped` | the golden questions left out, each `{"id", "ref", "why"}`: the first of its expected refs that names no document of the index, and why |
| `not_held` | the ids of the golden questions that the mirror holds no answer to, `expected: []`; an empty list for none; absent from files written before plan 114 |
| `test` | the paired test: its `kind`, its `samples` and its `seed` |
| `indexes` | each evaluated index, a model and a chunking, as below |
| `verdicts` | the default rules' verdicts, as below: the search mode's for each index, then the chunking's for each model, then the embedding model's for each chunking over which two models or more were measured |

Each of `indexes`, its measures by mode (`lexical`, `semantic`, `hybrid`):

| Key | Value |
|---|---|
| `model`, `chunking`, `fingerprint` | the index's model, its chunking, and the embedding's fingerprint |
| `embedded`, `seconds` | the texts that the model embedded for it in this run, and how long its build took, in seconds |
| `costs` | `chunks`; `characters`, of the texts that the chunks embed; `tokens`, that the endpoint reported, or null; `bytes`, of the index file; `estimated`, the characters at four a token |
| `documents` | the documents indexed, counted by source, then by type |
| `documents_sha256` | the SHA-256 of the JSON list of the documents indexed, each its path and its file's digest, sorted by path |
| `times`, `ask_times` | by mode, `[median, 95th percentile]` in seconds of a `search` as the server answers it, and of an answer of `ask` |
| `groups` | by mode, then group, `all` among them: the means of `recall`, `reciprocal_rank`, `ndcg`, `success`, `section` and `tokens`, `section` over the questions that `aligned` counts, null when none |
| `asked` | by mode, then group: the means of `found`, `evidence`, null without evidence, and `tokens`, and `per_kilotoken`, E/kT, the evidence held over the thousands of tokens that the answers of the questions with evidence cost, null when they cost none |
| `ranks` | by mode, then question id: each expected document's rank in the first ten, null past it |
| `per` | by mode, then question id: the question's own measures, as `groups` has them, `section` its own, null when no expected document with evidence was found |
| `asked_per` | by mode, then question id: the question's own measures of `ask`, as `asked` has them |
| `aligned` | how many questions `groups`' `section` averages: those whose expected document, with evidence, every index and mode of the run found in its first ten |
| `raw` | by mode, then question id: `hits`, `passages` and `ranking`, as below |
| `warned` | by mode, then question id, those of `not_held` among them: whether `search`'s first answer warns that nothing matches strongly; null by meaning alone, which judges none; absent from files written before plan 114 |

Each question's `raw`:

| Key | Value |
|---|---|
| `hits` | the hits of `search`'s first answer, at most 8, the first first: each `ref`; `section`, the number of the section shown; `read_tokens`, the tokens of `read`'s answer for that section; `snippet_evidence` and `section_evidence`, whether its snippet, and its section, hold the evidence of an expected document; `section_characters`, the length of that section's text, which `read` of that section serves after the document's title and path, and its front matter for the first section; `section_evidence_at`, the offsets `[start, end]` of the hit's own document's evidence in that text, the end excluded, null where it does not hold it |
| `passages` | the passages of `ask`'s first answer: each `ref`, its `characters` and whether it holds the `evidence` of an expected document; `evidence_at`, the offsets `[start, end]` of its own document's evidence in the passage as `ask` quotes it, the end excluded, null where it does not hold it |
| `ranking` | the refs of the mode's first 30 documents, the first first |

Each of `verdicts`:

| Key | Value |
|---|---|
| `rule` | the rule's name: `search mode`, `chunking`, `reranking depth` or `embedding model` |
| `fixed` | what the arms share: the `model` and the `chunking` for the search mode, the `model` for the chunking, nothing for the depth, the `chunking` for the embedding model |
| `control` | the control's value; for the embedding model, `<model>, <mode>`, as each of its values, or the setting's model alone when it was not measured |
| `kept` | the value kept, the control's when no challenger qualifies; null when there is no verdict |
| `reason` | why there is no verdict; else null |
| `untested` | the values of the rule's family that the run did not measure |
| `means` | by value measured: the mean of the deciding measure, to three decimals |
| `adjusted` | by challenger: its p-value times the size of the rule's family, at most 1; empty for a rule that asks no gain, the embedding model's |
| `losses` | by challenger, then guarded group: the MRR@10 that it loses against the control |
| `spent` | by value measured: the tokens that its index embeds, or a search's 95th percentile in whole milliseconds |
| `failed` | by challenger: the clauses that it fails, of `gain`, `guards` and `bound` |

`eval --depth`'s file:

| Key | Value |
|---|---|
| `golden_sha256`, `test`, `built_at`, `skipped` | as in `eval`'s |
| `mode`, `model`, `chunking` | the settings measured |
| `fingerprint`, `costs`, `documents`, `documents_sha256` | of its index, as in `eval`'s |
| `reranker` | the setting `rerank.model` |
| `served` | the ids that the reranking server lists |
| `sample` | `{"questions", "seed"}`, or null for every question |
| `arms` | 0 for the order not reranked, then, in the hybrid mode with depth 10 measured, depth 10 gated, then each depth measured, as below |
| `verdicts` | the reranking depth's verdict, as `eval`'s verdicts, its values `none` and the depths |

Each of `arms`:

| Key | Value |
|---|---|
| `depth` | the depth, 0 for the order not reranked |
| `gated` | whether the arm reranked only the questions whose searches by words and by meaning disagree, `10 gated` in the table; absent from files written before plan 096 |
| `reranked` | how many questions the arm reranked, the server having scored their texts: 0 for the order not reranked; absent from files written before plan 096 |
| `groups`, `asked` | by group: the means of `search`'s measures and of `ask`'s, as in `eval`'s, but their `tokens`, not counted: 0, and `per_kilotoken` null |
| `times` | `[median, 95th percentile]` in seconds of a `search` as the server answers it, reranked at the depth |
| `tokens` | the tokens that the reranking server counted for the arm's requests, null when an answer counted none |
| `recall` | by each depth N measured: the share of the expected documents in the arm's first N; the order not reranked's is the most that reranking N documents can bring into the first ten |
| `ranks` | by question id: each expected document's rank in the first ten, null past it |
| `failed` | the questions whose reranking failed, measured in their order not reranked |

`eval-agents grade` writes `results.json` into the runs' directory: `golden_sha256`;
`agents`, the alias of the agents' model; `models`, those that the harness reported;
`model`; `outcomes`, each run's outcome, as `--format json` gives it; `verdict`, with
`keeps_ask`, null when no question is in the tests, and `differences`, B less A on
`success`, `calls` and `tokens`; `counted`, the runs by outcome; `pairs`, the questions
in the tests; `left_out`, those that a run never attempted leaves out; `no_result`,
by surface, `A` and `B`, the runs in the tests that were attempted and gave no result,
each counted as a failure; and `declined`, by surface, `[declined, attempted]` over the runs
on questions not held, which no test reads. In an outcome, `graded` has `declined`, null for
a question held; for one not held, its `recall` and `precision` are null.

## The session

Owned by `login` (004). `<data>/session/` has mode `0700`; it holds a folder per site,
named after its host, `<data>/session/<host>/`, mode `0700` too, which two sources of one
site share (059): the browser profile of the sign-in window, `browser/`, and the saved
session cookies, `cookies.json` (mode `0600`). Agents are never given access to it: only
`<data>/docs/` is shared with them.

A session kept before sessions were a site's, `<data>/session/cookies.json` and
`<data>/session/browser/`, still signs in the site whose host its cookies are of, while that
site has none of its own, and no other; the first `fetch` that writes, or `login`, of that
site moves it into the site's folder, once (`session.moved`), the profile first and the
cookies last, holding `<data>/session/.lock`, an empty file, which a run that finds it held
leaves the move to; a dry run, `doctor` or `serve` moves nothing. Cookies of no site that
the settings name, or of several, or of a site with cookies of its own, stay, with one
warning a run (`session.not_moved`), by the first source of the site, until removed;
none when that source signs in by an API token. A move that fails is a warning of each
source that tries it, and a run signed in by the session not moved keeps its cookies there,
for the next run to move.

`sources.atlassian.fetch.site` chooses how each source signs in (015, 059): by
an API token when its setting `api_token`, such as `sources.jira.api_token`, is set, else
by the saved session of its site, whose cookies a run writes back as the site renews them. A run signed in by a token reads and writes
nothing under `<data>/session/`, and keeps nothing of the token, which the environment
gives to each run and no file under `<data>` holds.
