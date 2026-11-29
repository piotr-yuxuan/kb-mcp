# Internals

How the program turns its sources into answers for agents: Confluence and Jira, on the
site, and the user's work log, a folder of org files on this machine
([sources](sources.md) says why these three are put together as they are). Four stages,
each reading what an earlier one wrote, which `refresh` runs as one run and each of which
is a command of its own, then `serve`, which answers agents from what they wrote. Only
`fetch` reads the site; every
later command can be run again offline, from what is on the disk. This page follows the data through them, then follows one change, from a
page edited on the site, or an entry of the work log closed, to the next search. The
formats of what each stage writes are in [the data layout](../reference/data-layout.md);
where the code of each lives, in [the code's layout](code-layout.md), and the code itself,
step by step, in [the walkthrough](code-walkthrough.md); why it is built so, in [the
trade-offs](trade-offs.md).

```mermaid
flowchart LR
    site["Confluence and Jira Cloud"]
    worklog["work log, org files"]
    raw[("raw store")]
    copies[("copy store")]
    docs[("Markdown mirror")]
    vectors[("vector cache")]
    index[("index")]
    endpoint["embedding endpoint"]
    reranker["reranking server, when on"]
    server["MCP server"]
    agents["coding agents"]
    site -- "fetch, GET only" --> raw
    raw -- "prepare, offline" --> docs
    worklog -- "fetch, read in place" --> copies
    copies -- "prepare, offline" --> docs
    docs -- "index, embed" --> index
    endpoint -- "vectors of new texts" --> vectors
    vectors -- "embed" --> index
    index -- "serve, read-only" --> server
    endpoint -- "vectors of queries" --> server
    reranker -- "scores of the first documents" --> server
    server -- "MCP over stdio" --> agents
    docs -- "files, read-only" --> agents
```

| Command | Reads | Writes | Never half-written, by | When one thing fails |
|---|---|---|---|---|
| `fetch` | the site, GET only | `<data>/raw/` | a lock, and each snapshot renamed into place | the document is counted and skipped; the run goes on |
| `prepare` | the raw store | `<data>/docs/`, `<data>/conversions.sqlite` | each file renamed into place, each conversion committed as it is made | the document is reported, its last good file kept; a damaged cache is replaced |
| `fetch`, of the work log | its folder, in place; the mirror's dates, once, when its copy store begins | `<data>/copies/worklog/` | a lock, and the store's file renamed into place | the file is named by its path, its documents keep their last copies; none is found gone |
| `prepare`, of the work log | its copy store | `<data>/docs/worklog/`, `<data>/conversions.sqlite` | each file renamed into place, each conversion committed as it is made | the document is named by its file and id, and no file is removed; without a copy store, the unit fails, naming `fetch` |
| `index` | the index; the mirror, each file digested and those changed read; the user's alias file, if any | `<data>/index.sqlite`, only when something changed | the index built aside, what did not change copied from the old, then renamed into place under the index's lock | the file is skipped and named; a name that could be several persons is the person by name of its key, and named; with an alias file refused, the old index stays |
| `embed` | the index; the mirror's digests alone; the endpoint, for new texts | `<data>/index.sqlite`, only when its chunks or model changed, `<data>/vectors.sqlite` | as `index`, the index copied whole aside; the vector cache pruned under its own lock, its deletions one transaction | a chunk refused is named and asked again; without the endpoint, or with an index of another cut, the old index stays; a prune it cannot trust deletes nothing |
| `serve` | the index; the endpoint, for queries; the reranking server, when on | nothing | the index opened read-only for each call | without meaning, the search ranks by words and says why; without the reranker, it keeps its order and says why |

## The stages, as units of a run

A run is what the program does for one command ([run](../reference/concepts.md#run)):
`refresh` enables the four stages, `fetch`, `prepare`, `index` and `embed` each its own. Its
work is units, in pipeline order
([`units_of`](../../src/kb_mcp/cli/domain/runs.py)): `fetch`, a unit per source taken that
has a fetcher, a fetch of the spaces or projects that its table names
([`run_fetch`](../../src/kb_mcp/sources/atlassian/fetch/app/fetching.py)), or a read of
the work log's folder
([`fetch_worklog`](../../src/kb_mcp/sources/worklog/fetch/app/fetching.py)); `prepare`, a
unit per source's preparer,
[`prepare_atlassian`](../../src/kb_mcp/sources/atlassian/prepare/app/prepare.py) for
Confluence's and Jira's,
[`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py) for the work log;
`index`, the words of the mirror's files that changed, whichever sources were prepared
([`update_index`](../../src/kb_mcp/search/app/indexing.py)); and `embed`, the vectors of
the chunks that the index lacks, then the prune
([`fill_and_prune`](../../src/kb_mcp/search/app/indexing.py)). One runner runs them
([`run_units`](../../src/kb_mcp/cli/app/units.py)). A
[source](../reference/concepts.md#connector)'s declaration names its table, its fetcher and
its preparers ([`SOURCES`](../../src/kb_mcp/sources/registry.py)), and the names given
choose among those that a command can take
([`chosen`](../../src/kb_mcp/cli/domain/sources.py));
[sources](sources.md#three-stages-not-a-bundle) says why a source is put together so.

- **Recorded.** The run resolves its configuration as it starts, from the settings and the
  options, reading no store: the stages, the sources that each takes, `--since 7d` made a
  time, an end left to now made the start
  ([`fetch_options`](../../src/kb_mcp/cli/domain/sources.py)). It writes it under
  `<data>/runs/<run id>/`, every secret left out
  ([`without_secrets`](../../src/kb_mcp/config/settings.py)), then reads it back,
  takes the secrets from its environment
  ([`with_secrets`](../../src/kb_mcp/config/settings.py)), and runs its units from
  that alone ([`recorded`](../../src/kb_mcp/cli/commands/_runs.py)); each unit's entry is
  written as it ends ([`Progress`](../../src/kb_mcp/cli/app/units.py)), as [the data
  layout](../reference/data-layout.md#runs) says. A dry run records nothing.
- **Resumed.** `refresh --resume <run id>` reads the record of any run, checks it
  ([`resumption`](../../src/kb_mcp/cli/app/resumption.py)), and runs each unit that did not
  last end done, and each that follows one of those
  ([`attempted`](../../src/kb_mcp/cli/domain/runs.py)), from the configuration recorded.
- **Writes** what each stage writes, as the sections below say.
- **One unit's failure** stops no other source: each fetcher or preparer reads what is on
  disk, so that the work log is fetched and prepared while the site asks to sign in again.
  A source's prepare runs only once its fetch is done, else it is `not run`, its files of the
  mirror kept; index and embed run whatever the units before them ended
  ([`followed`](../../src/kb_mcp/cli/domain/runs.py)). What a source's preflight refuses
  fails its unit alone: a space or project with nowhere to start
  ([`PeriodError`](../../src/kb_mcp/sources/atlassian/fetch/domain/period.py)),
  or a work log that is not a folder; a fetcher or a preparer that does not load refuses the
  run, before its first unit
  ([`SourcesRefusedError`](../../src/kb_mcp/cli/app/units.py)). A source's light check of
  its settings, such as a site not set, fails its fetch's unit alone, by the settings that
  the run recorded ([`source_planned`](../../src/kb_mcp/cli/app/sources.py)), unless the
  source is named on the command line: the entry then refuses the run, exit 2, as it does
  an option of the period that does not read. Ctrl-C ends the unit it stops interrupted,
  and runs no later one; an
  error that nothing catches ends it failed, by the error's type, runs no later one, and
  fails the run, exit 1, with its traceback, the units that it did not run left to a
  resume ([`run_units`](../../src/kb_mcp/cli/app/units.py)). The exit status folds how
  every unit last ended, whichever invocation ended it, and the run's own: interrupted,
  then sign in again, then failed
  ([`folded`](../../src/kb_mcp/kernel/names.py)).
- **Offline**, all but `fetch`: `prepare`, `index` and `embed` read nothing from the site.

## Fetch: from the site to the raw store

[`run_fetch`](../../src/kb_mcp/sources/atlassian/fetch/app/fetching.py) reads the
site through one port, [`SiteClient`](../../src/kb_mcp/sources/atlassian/fetch/adapters/http.py),
which makes GETs alone, one at a time and paced, signed in by the saved session or an API
token ([`choose_sign_in`](../../src/kb_mcp/sources/atlassian/fetch/adapters/sign_in.py)).
For each Confluence space, it lists every page, blog post and folder, and stores the
listings whole; for each Jira project, it searches the issues updated in its fetch window,
and, at its first fetch and a week after its last whole read, first reads it whole, every
issue's id, which it stores as a space's listing
([`whole_read_due`](../../src/kb_mcp/sources/atlassian/fetch/domain/coverage.py)). What a
scope's whole read no longer names is probed, by its id
([`Fetching.probe_absent`](../../src/kb_mcp/sources/atlassian/fetch/app/fetching.py)).
Then it fetches each document updated in the fetch window whose revision the raw store
lacks, and each that joined a space since its stored listing, or joined before and is
still to fetch, whatever its update time
([`Fetching.fetch_listed`](../../src/kb_mcp/sources/atlassian/fetch/app/fetching.py)),
its files first, the snapshot last
([`Fetching.keep`](../../src/kb_mcp/sources/atlassian/fetch/app/fetching.py)),
and counts what it fetches apart from what it lists. Without `--since`, each scope
fetches what changed since its last fetch
([`fetch_window`](../../src/kb_mcp/sources/atlassian/fetch/domain/coverage.py)): a scope
whose coverage is exact from a day before the end of the period it covers, which for a
project ends at its earliest document not stored whole, so that a run asks for that
again; a space with a failure in its period from the start of that period, its listing
being read whole anyway; a scope never fetched, its last 7 days. A catch-up that would start after `--until` skips its scope.

- **Writes**, into `<data>/raw/` alone, through
  [`RawStore`](../../src/kb_mcp/sources/atlassian/fetch/adapters/raw_store.py):
  snapshots, listings, files by digest, the coverage and the tombstones of documents
  gone. One run at a time:
  [`RawStore.writing`](../../src/kb_mcp/sources/atlassian/fetch/adapters/raw_store.py)
  holds a lock, and a second run stops at once with
  [`StoreBusyError`](../../src/kb_mcp/kernel/names.py).
  A snapshot is written into a hidden folder and renamed into place
  ([`RawStore.put`](../../src/kb_mcp/sources/atlassian/fetch/adapters/raw_store.py)):
  complete or absent. Its responses are never written again; its record gains the files
  that a later run fetches, such as one that failed
  ([`RawStore.add_blobs`](../../src/kb_mcp/sources/atlassian/fetch/adapters/raw_store.py)).
- **One document's failure** is counted, logged with its id, and skipped; the run goes
  on. A response that its adapter refuses is stored all the same, raw, for a fixed
  adapter to read. Only ten GETs in a row without an answer
  ([`MAX_FAILED_IN_A_ROW`](../../src/kb_mcp/sources/atlassian/fetch/adapters/http.py)),
  or a session that no longer holds
  ([`SignInNeededError`](../../src/kb_mcp/sources/atlassian/fetch/adapters/http.py)),
  stop a run; its report is saved even then.
- **Offline**, nothing: this is the one stage that reads the site.

## Prepare: from the raw store to Markdown

[`prepare_atlassian`](../../src/kb_mcp/sources/atlassian/prepare/app/prepare.py) reads the newest
snapshot of each document
([`RawStore.latest`](../../src/kb_mcp/sources/atlassian/fetch/adapters/raw_store.py)),
the listings, the users, the tombstones and the record of coverage, and the source's
setting `site`, such as `sources.confluence.site`: nothing else shapes its files. Each
document's front matter names its scope, its parent and its links by document id, and
its breadcrumb is the titles along its parents, an issue's climbing the parents that
the raw store holds
([`Catalogue.breadcrumb`](../../src/kb_mcp/sources/atlassian/prepare/domain/catalogue.py));
beside the documents, the source's file says the roles that each of its types takes,
which of them are containers, and its scopes' as-of times, copied from the coverage
([`SourceFile`](../../src/kb_mcp/mirror/markdown.py)). Confluence and Jira are prepared apart, Confluence first,
each its own document types, and each places every document, since a page links an issue, and an
issue a page. It places each document in the space whose freshest listing names it,
leaving out those confirmed gone, issues as pages
([`place`](../../src/kb_mcp/sources/atlassian/prepare/app/prepare.py)), and writes each folder
of the spaces as a document without a body
([`folder_files`](../../src/kb_mcp/sources/atlassian/prepare/app/prepare.py)); for its own, it turns the site's HTML
into plain HTML, the one module that knows the site's markup
([`normalise`](../../src/kb_mcp/sources/atlassian/prepare/adapters/site_html.py)); and has
pandoc write it as Markdown, one process a document
([`Pandoc.markdown`](../../src/kb_mcp/mirror/conversions.py)), unless
that HTML was converted before.

Pandoc's conversions are kept in `<data>/conversions.sqlite`, which each prepare opens
on its own source's rows
([`opened`](../../src/kb_mcp/mirror/conversions.py)). Each is
kept under a key that holds the whole of pandoc's input: its version line and its
arguments ([`Pandoc.html_converter`](../../src/kb_mcp/mirror/conversions.py)),
then the HTML
([`Conversions.markdown`](../../src/kb_mcp/mirror/conversions.py)).
With `--sandbox`, pandoc reads nothing else, so a conversion kept cannot go stale. What
else a file depends on is either inside that HTML, which each run builds afresh from the
store and the settings, such as whether a document that it links is mirrored or a
user's name, or in the front matter, which is written after pandoc. So a run converts
only the HTML that it has not
converted before, and writes the same bytes as a run without the cache; reading the
store and building the HTML are what remain ([the
trade-offs](trade-offs.md#pandocs-conversions-kept-by-their-input) give the cost).

- **Writes**, into `<data>/docs/` alone, through
  [`write_changed`](../../src/kb_mcp/mirror/files.py): each file
  whose bytes differ, through a hidden file renamed into place, so that no reader sees
  half of one. A file whose bytes are the same keeps them and its time. No lock: the
  snapshots read are each complete, and each file is replaced whole. Each source writes
  and removes under its own folder
  ([`owned`](../../src/kb_mcp/sources/atlassian/prepare/adapters/owned.py)), and
  `docs/assets/` is theirs together
  ([`attached`](../../src/kb_mcp/sources/atlassian/prepare/adapters/owned.py)). Into
  `<data>/conversions.sqlite`, each conversion as soon as it is made, so that an
  interrupted run keeps those it made; once the files are written, the conversions of
  its source that the run did not use are deleted, unless it reported anything
  ([`Conversions.drop_unused`](../../src/kb_mcp/mirror/conversions.py)).
- **One document's failure**, a field refused or pandoc failing, is reported by its place
  in the raw store, never its content; the run goes on. A source that reported anything
  removes no file of its own but those of documents gone or moved, and no conversion, so
  that the last good copy of each stays; the other source's removals go on, but under
  `docs/assets/`, where any snapshot or listing not read stops them, since the files
  wanted are then unknown. A cache that SQLite finds damaged, or no database at all, is
  deleted and started empty, with a warning, and the run converts everything
  ([`opened`](../../src/kb_mcp/mirror/conversions.py)).
- **Offline**, everything: the mirror is rebuilt from the raw store, byte for byte, as
  long as pandoc's version is the same.

## The work log: from org files to its copy store, then to Markdown

[`fetch_worklog`](../../src/kb_mcp/sources/worklog/fetch/app/fetching.py), the work log's
unit of `fetch`, reads its folder in place and never writes there, following a link only
inside it ([`listed`](../../src/kb_mcp/sources/worklog/fetch/adapters/files.py)). Its
files become documents, one per day of the journal, one per meeting of a day, one per
other top-level entry of `todo.org` and of its archive
([`journal`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)), and one per
transcript
([`transcripts`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)), each
with an id that org's own edits leave alone. The fetch keeps each document whole in the
source's copy store ([`CopyStore`](../../src/kb_mcp/sources/worklog/fetch/adapters/copy_store.py)):
the properties of its front matter, and the org text that determines what pandoc reads,
whose digest alone is its revision
([`WorklogCopy.revision`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)). A
document whose revision holds keeps its stored dates, but a day, a meeting or a dated
transcript, dated afresh by its day; another takes its own, an undated one keeping its
stored created date ([`fetched`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py),
[`WorklogDocument.dates`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)). A
read without a problem finds each document gone at once that it no longer reads, and its
moment is the store's as-of time. A store's first fetch first takes the paths of the
mirror's files and the created and updated dates that they hold, of today's front
matter or the former one
([`carried_over`](../../src/kb_mcp/sources/worklog/fetch/app/fetching.py)), and writes
them before it reads: a document that its first read takes keeps them as its stored
dates, its text read then taken as theirs.

[`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py), the work
log's unit of `prepare`, reads that store alone. It converts each document's text, a
transcript's once
[`headed`](../../src/kb_mcp/sources/worklog/prepare/domain/turn_groups.py) has put a
heading before each of its turn groups and its notes, in a copy that the store never
holds, through the source's rows of the cache of conversions
([`Conversions.markdown`](../../src/kb_mcp/mirror/conversions.py)), keyed by
pandoc's version and arguments
([`Pandoc.org_converter`](../../src/kb_mcp/mirror/conversions.py)) and the text,
builds every file again, and hands them to the mirror's writer. So the mirror holds no
memory of the work log: deleting the source's folder of it and preparing again gives the
same files back, converting nothing, but those of documents carried over from the mirror
that no read has taken yet, and its source's file says the store's as-of time.

- **Writes**, by `fetch`, the source's file of `<data>/copies/` alone, under its lock,
  replaced whole through a hidden file renamed into place; by `prepare`, the source's
  folder of `<data>/docs/` alone, through the mirror's
  [`write_changed`](../../src/kb_mcp/mirror/files.py), each file whose
  bytes differ, and the files of documents gone removed
  ([`worklog_owned`](../../src/kb_mcp/sources/worklog/prepare/adapters/owned.py)), and
  `<data>/conversions.sqlite`.
- **One document's failure**, a file that links out of the folder
  ([`listed`](../../src/kb_mcp/sources/worklog/fetch/adapters/files.py)), is
  over 32 MiB or is not UTF-8
  ([`org_text`](../../src/kb_mcp/sources/worklog/fetch/adapters/files.py)), is named by
  its path, never by its content, with what it holds back
  ([`held_back`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)): the fetch
  takes no document that the file builds, none for `todo.org` or its archive, else that
  file's own
  ([`writable`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)), finds none
  gone, and leaves the as-of time as it was, so that the last good copy of each stays.
  A conversion that fails is the prepare's, named by the document's org file and id;
  that prepare removes no file but the old one of a document written again under
  another path, at no document's path and of a name that only the ids of documents
  written begin ([`retired`](../../src/kb_mcp/sources/worklog/prepare/domain/layout.py)).
  A prepare whose store no fetch wrote fails its unit,
  naming `kb-mcp fetch` and the source, and the other units go on.
- **Offline**, everything: the work log is on this machine.

## Index and embed: from Markdown to words and vectors

[`update_index`](../../src/kb_mcp/search/app/indexing.py), `index`'s, reads the files
of the mirror alone, never the raw store (an import contract holds it): every source's
alike, by one rule of which files are documents
([`documents`](../../src/kb_mcp/mirror/files.py)), and each source's file
([`source_files`](../../src/kb_mcp/mirror/files.py)), whose roles and
as-of times it holds beside the documents. It digests each file and
compares it with what the index holds
([`change_of`](../../src/kb_mcp/search/app/indexing.py)), reads only those added or
changed, cuts each body into sections before each heading
([`sections`](../../src/kb_mcp/search/domain/search.py)), and indexes them by words.
[`fill_and_prune`](../../src/kb_mcp/search/app/indexing.py), `embed`'s, reads the index alone,
cuts each document's body again into chunks by the setting `chunking`
([`CHUNKERS`](../../src/kb_mcp/search/domain/chunking.py)), and gives a vector to each
chunk that the index lacks
([`filling`](../../src/kb_mcp/search/app/indexing.py)).

- **Writes** a new `<data>/index.sqlite` in a file beside the old one, renamed into
  place once complete ([`aside`](../../src/kb_mcp/search/adapters/sqlite_index.py)); on
  any failure, the old index stays. `index` copies into it, from the old one attached
  read-only, every document whose file did not change, with its sections and chunks, and
  adds those read ([`Writer.update`](../../src/kb_mcp/search/adapters/sqlite_index.py));
  `embed` copies the old one whole, by SQLite's backup, and adds and removes chunks
  ([`SqliteIndex.fill`](../../src/kb_mcp/search/adapters/sqlite_index.py)). With nothing
  changed, neither writes. Each holds the index's lock, `<data>/index.sqlite.lock`, from
  its check that the index is still the build it read until the rename, and starts again
  once when another run wrote it meanwhile
  ([`SqliteIndex.update`](../../src/kb_mcp/search/adapters/sqlite_index.py)). Each write
  has a random id, its meta row `build`. Vectors are kept in `<data>/vectors.sqlite`,
  committed 256 texts at a time
  ([`VectorCache.vectors`](../../src/kb_mcp/search/adapters/vector_cache.py)), so that
  an interrupted `embed` loses little; in SQLite's WAL mode, an `embed` and an `eval`
  can share it, a write waiting for the other's
  ([`opened`](../../src/kb_mcp/search/adapters/vector_cache.py)). `embed` holds the
  store's lock shared from its read of the vectors until its index is in place
  ([`shared`](../../src/kb_mcp/search/adapters/vector_cache.py)); then `fill_and_prune` prunes
  the store (below).
- **Joins** the documents' people into persons, at each write of `index`, over every
  document, those copied included, in the same transaction
  ([`Writer.join`](../../src/kb_mcp/search/adapters/sqlite_index.py)):
  each row of `people` is given its person by the rules of
  [`joined`](../../src/kb_mcp/search/domain/people.py), through the
  aliases of `<data>/aliases.toml`, which `index` reads first, before the mirror
  ([`update_index`](../../src/kb_mcp/search/app/indexing.py)); the
  persons and their names go into tables of their own, which the filters by person read.
  A document's summaries, which a participant may join by, are the documents that its
  `summary` links name in its source, read by their source and id; the join is a span
  of its own. The join is whole at each write: one identity indexed late can make a name
  of the work log ambiguous
  ([sources](sources.md#one-person-across-sources) says why persons are joined so).
  `embed` joins nothing.
- **One document's failure**, a file not UTF-8, front matter refused, or a second
  document of the same source and id, skips that file and names it, with a reason that
  holds no content, at each run, as the index records it; the update completes and
  exits 1. A chunk whose text the endpoint refuses is left without a vector, its
  document named, and asked again at the next `embed`. A name that could be several
  persons, or an alias that changes nothing, is a warning, once a build, and the exit
  status stays. Only an alias file that cannot be read or is refused stops `index`, and
  an endpoint that does not answer, or lacks the model, or an index that another
  version of `WORDS` wrote or that is damaged, stops `embed`: the old index stays.
- **Offline**, the words and the persons: the index is updated from the mirror and the
  alias file alone. Meaning needs the endpoint, but only for texts that the vector cache
  lacks (below).

## Serve: from the index to agents

The server ([`run`](../../src/kb_mcp/cli/commands/serve.py)) answers the
tools of [`Library`](../../src/kb_mcp/mcp/app/tools.py) over stdio. It
writes nothing. Each call opens the index read-only for itself
([`reading`](../../src/kb_mcp/search/adapters/sqlite_index.py)), so a new
build is read from the next call on, and each answer stays within its budget, with what
it copies from the site inside a block marked as untrusted
([`answer`](../../src/kb_mcp/mcp/app/responses.py)). Each document is cited by its ref,
`<source>:<key or id>`, and served with the time that it is as of, its scope's, or
unknown: in a tree by [`as_of`](../../src/kb_mcp/mcp/app/responses.py), once per scope
above hits by [`as_of_days`](../../src/kb_mcp/mcp/app/responses.py). In the lexical mode
it never opens the endpoint. A search ranks in the mode that `search_mode` sets
([`ranking`](../../src/kb_mcp/mcp/app/tools.py)); refs, issue keys and page ids
named in a query put their documents first, in every mode, in the order of their first
mention, each the documents that it cites: a ref after its source, in any case, its
source's alone, where the index holds that source;
after another word and a colon, a key stays bare and an id names nothing.

### By words

The query becomes words ([`plan_query`](../../src/kb_mcp/search/domain/search.py)):
split, in lower case, without the English and French stop words unless nothing else is
left, at most ten, each a quoted string, so that nothing a query holds is read as an
operator; and the whole phrase too, when it has 2 to 16 words. For each word, and the
phrase, the index scores each document that matches by its best section's bm25, with
weights per column, the title first
([`Reader.scores`](../../src/kb_mcp/search/adapters/sqlite_index.py));
a document's score is the sum of its scores
([`rank`](../../src/kb_mcp/search/domain/search.py)).

In every mode, the ranking is then settled once
([`settle`](../../src/kb_mcp/search/domain/search.py)): of twins, documents of one text,
which the index keeps as a digest of each body past its title
([`twin_key`](../../src/kb_mcp/search/domain/search.py)), the best-ranked's place is
kept, shown by a twin not archived, and the others are named in its hit; by relevance,
an archived document is placed three places lower, never a strong match past one that is
not.

### By meaning

The query is embedded, with the model's query prefix, and compared with every chunk of
the index: the vectors are of unit length, so one product of the matrix of chunks by the
query gives every cosine, exactly, with no approximate index
([`ChunkVectors.nearest`](../../src/kb_mcp/search/domain/search.py)). A document
scores by its best chunk, and the 100 nearest are kept
([`Meaning.nearest`](../../src/kb_mcp/search/app/meaning.py)). The model
is the one the index names, never the setting, and only while the endpoint's fingerprint
for it is the index's: vectors of other weights would not compare with the query's.

### Fused

In the hybrid mode, the default, the two rankings are fused by reciprocal rank: each
list gives a document 1 / (20 + its rank), and the sums order them
([`fuse`](../../src/kb_mcp/search/domain/search.py)). Ranks, not scores,
are added, as a bm25 and a cosine have no common scale. With 20, a first place in one
list, 1 / 21, outweighs the 25th in both, 2 / 45. `search` shows a document by the
section of whichever list ranks it higher. `ask` quotes the best chunk of a document
that meaning found, whichever list ranks it higher, and quotes by words only a document
that meaning did not find; on an answer's first page, its first hit adds a second quote,
of its other candidate ([`ask`](../reference/mcp-tools.md#ask)).

### Falling back to words

When meaning cannot be searched, a search in the hybrid or semantic mode ranks by words
alone, and its answer says why, never failing
([`ranking`](../../src/kb_mcp/mcp/app/tools.py)): the index holds no
vectors ([`NO_VECTORS`](../../src/kb_mcp/search/app/meaning.py)), it was
built with other weights of its model
([`STALE`](../../src/kb_mcp/search/app/meaning.py)), or the endpoint does
not answer or lacks the model. A failed connection is not tried again for 30 seconds
([`QUIET_S`](../../src/kb_mcp/search/app/meaning.py)), so that searches in
the meantime answer at once.

### Reranked

Reranking is off by default. Turned on, unless the search is sorted by a date, the
documents after those that the query names, as many as `rerank.depth`, 30 by default,
go with the query to the reranking server, each as its title, the heading of its
section and 1,200 characters about its best place
([`reranked`](../../src/kb_mcp/mcp/app/tools.py)). The server scores each
pair, and they are shown in the order of its scores, the rest after them in their own
([`Reranking.reorder`](../../src/kb_mcp/search/app/reranking.py)). One
adapter knows the server's API
([`rerank`](../../src/kb_mcp/search/adapters/reranking.py)); a search
makes one attempt, within 30 seconds. A cursor carries the order, so that a next page
asks nothing ([`written`](../../src/kb_mcp/search/domain/reranking.py)).
When the server does not answer, or answers amiss, the search keeps its order and says
why, and the server is not asked again for 30 seconds; a refused request is that
search's alone. [Reranking](reranking.md) says why, at what cost, and why it is off.

## How a change reaches search

Follow one page, edited on the site, to the answers of the next search, and beside it
one entry of the work log, closed in `todo.org`. Nothing in the program watches for
changes: `fetch`, `prepare`, `index` and `embed`, each run by hand, take the steps below.

### 1. A new snapshot, or a tombstone

An edit gives the page a new version. The next `fetch` lists its space whole, finds
the page updated within the period it covers, sees that this revision is not stored
([`RawStore.has`](../../src/kb_mcp/sources/atlassian/fetch/adapters/raw_store.py)),
and fetches it as a new snapshot, beside the old one, which stays. An issue edited in
Jira has a new update time, its revision, and is fetched the same way.

- **Moved** to another space that the run keeps, a page is listed there, and the raw
  store notes when each space was listed.
- **Deleted**, a page is absent from its space's listing, an issue from its project's
  whole read, a week apart at most. The run records a
  [`Tombstone`](../../src/kb_mcp/sources/atlassian/fetch/domain/deletions.py) and
  probes the document; a second answer of gone, an hour or more after the first, on a
  later run, confirms it. When many probes of one scope answer that their documents are
  gone, the run first checks that its session still holds
  ([`too_many_gone`](../../src/kb_mcp/sources/atlassian/fetch/domain/deletions.py)),
  so that a lost session deletes nothing.
- **Not yet seen**: a change that makes no new version, such as labels changed or a
  file attached without an edit; [the data
  layout](../reference/data-layout.md#snapshots) lists these limits.
- **A work-log entry closed** is a new copy: the next `fetch` reads the work log's folder
  whole, finds the entry's text changed, and keeps its new text and revision in the copy
  store (below).

### 2. The mirror's file rewritten or removed

`prepare` builds every file again from the newest snapshot of each document, and writes
only those whose bytes changed: the edited page's file is replaced whole, and every
other file keeps its bytes and its time. A changed title renames the file, as its name
holds the title, and the old name goes. A moved page's file goes to its new space's
folder. A confirmed deletion removes the file, even in a run that reports problems with
other documents.

Building every file again costs pandoc only what changed. Each document's HTML is built
anew, then looked up in the cache of conversions by its key
([`Conversions.markdown`](../../src/kb_mcp/mirror/conversions.py)):
the edited page's new body is converted, and every other document's, the same string as
at the last run, is reused. What an edit reaches beyond its own page lies in that HTML
too, and is converted again where it shows: a new title, in the page's own heading, in
the space's tree and in the text of each link that took the page's title, its ref
staying; a page stored for the first time, in the links to it, which then name it by its
ref rather than its address, and in the tree; a user's name changed in
the raw store's users, in the headings of that user's comments. A child's breadcrumb is in
its front matter, written after pandoc, and costs no conversion. The edited page's old
conversion is deleted once the files are written, with those of documents gone, unless
the run reported a problem
([`Conversions.drop_unused`](../../src/kb_mcp/mirror/conversions.py)).

The work log's unit of `prepare` does the same from its copy store. Closing an entry turns its
keyword to `DONE`, or another that means done, and adds a `CLOSED:` line under its
heading. Its id is taken from its `:ID:`, else its title and `:CREATED:`, else its
title, never from its keyword or planning lines
([`journal`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)), so its
file keeps its name. Its text changed, so its revision did
([`WorklogCopy.revision`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)): the
fetch keeps its new copy, its `status` `DONE`, its `updated` the latest of its
timestamps up to the file's time of change, usually the closing one
([`WorklogDocument.dates`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
and the prepare converts its new text. Every other entry keeps its copy as it was, dates
included, though `todo.org`'s time changed
([`fetched`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)), and its file
its bytes, its conversion reused. An entry archived to `todo.org_archive` keeps its id
too: its file is rewritten, labelled `ARCHIVE`, or removed when `archives = false`;
[sources](sources.md#identity-that-survives-orgs-edits) says why identity is kept so.

### 3. The index updated aside, then renamed in

`index` patches nothing in place. It digests every file of the mirror and compares each
with the digest that the index records
([`change_of`](../../src/kb_mcp/search/app/indexing.py)): with no file added, changed or
gone, the same alias file and the same sources' files, it writes nothing. Else it reads the files added or
changed, then builds a new index beside the old one
([`Writer.update`](../../src/kb_mcp/search/adapters/sqlite_index.py)): every document
whose file did not change is copied with its sections and chunks, and so with its
vectors; the edited page is read again, and put in place of its old document, with no
chunks; a deleted page's document is left out, its sections and chunks with it, and a
renamed file is one document removed and one added. FTS5's index is rebuilt from the
sections, persons are joined again over every document, and the file is renamed into
place under the index's lock
([`SqliteIndex.update`](../../src/kb_mcp/search/adapters/sqlite_index.py)). So nothing
stale is left in the index, and a run that fails leaves the old one whole. An index that
cannot be updated, one that records no `WORDS` or another version of it, damaged,
or on `index --rebuild`, is rebuilt whole, with no chunks.

Until `embed` runs, the edited page has no vectors: search finds its new text by words,
and misses it by meaning, and `index` counts the documents awaiting vectors. `embed`
reads the index in one use ([`to_fill`](../../src/kb_mcp/search/app/indexing.py)), cuts
each document's body again into the chunks that the run's chunking and model want, and
compares them with those that the index holds
([`filling`](../../src/kb_mcp/search/app/indexing.py)): it adds the edited page's,
removes those that no section wants, and writes them into a copy of the index, renamed
in its turn ([`SqliteIndex.fill`](../../src/kb_mcp/search/adapters/sqlite_index.py));
with nothing to add or remove, it writes nothing. It reads the mirror's files for their
digests alone, compares them with the index's, and when they differ warns, naming
`kb-mcp index`, then goes on: a chain that leaves out `index` fills the index as it was,
and the server goes on serving the edited page's old text, and the deleted page, until
the next `index` ([the trade-offs](trade-offs.md#the-index-updated-aside-not-in-place)
say why).

### 4. Vectors reused by the key of model and text

Each chunk is embedded as a text that its chunking composes: by `windows`, the default,
the document's title and the window
([`windows`](../../src/kb_mcp/search/domain/chunking.py)). Its vector is
kept under a key, the SHA-256 of the model's fingerprint and that text
([`vector_key`](../../src/kb_mcp/search/adapters/vector_cache.py)). `embed` asks
the vector cache for the key of each chunk that the index lacks, and the endpoint for
the texts that the store lacks alone. So a chunk whose text did not change is never
embedded again, and one that the index holds is not even looked up: a page moved to
another space keeps its vectors, unless its chunking embeds the breadcrumb that the move
changed. What widens the texts embedded again:

- **A chunking whose cuts shift.** `windows` cut the whole body at fixed steps from its
  start, so an edit shifts every window after it, all new texts, while the windows
  before it are reused. `sections`, `section-paths` and `small-to-big` cut each section
  apart, so an edit re-embeds the chunks of its own section. Closing a work-log entry
  writes its `CLOSED:` line just under its heading, so by `windows` nearly every chunk
  of that entry is new, and no other entry's.
- **A renamed title or heading.** Each chunk's text begins with the title, so a new
  title re-embeds the whole page. A renamed heading re-embeds the windows from it on by
  `windows`; its section's chunks by `sections`; and by `section-paths` and
  `small-to-big`, whose texts carry the breadcrumb and the path of headings, the chunks
  of its section and of every section under it, and every chunk of a page whose
  breadcrumb changes.
- **Another chunking**, which cuts other texts: the first `embed` after changing
  `chunking` embeds the whole mirror, unless an `eval` of that chunking with the same
  model embedded it already.
- **Another model, or new weights.** The fingerprint
  ([`ApiEmbedder.fingerprint`](../../src/kb_mcp/search/adapters/embedding.py))
  holds the model's name, the digest that Ollama lists for it, its dimensions, its
  prefixes and the adapter's format, so a change to any of them makes every key new. A
  server other than Ollama, any other OpenAI-compatible one, lists no digest: after
  changing the weights behind a name there, delete the vector cache, then run
  `index --rebuild` and `embed`, as the index holds each chunk under the same key.

[Chunking](chunking.md#when-pages-change) counts what one edit costs by each chunking on
the sandbox's mirror.

### 5. The server picks up the new build

The server needs no restart. Each call opens the index anew, so the call after the
rename reads the new build. The index's handle keeps the vectors of one build in memory
([`SqliteIndex`](../../src/kb_mcp/search/adapters/sqlite_index.py)), and a search by
meaning its connection to the model
([`Meaning.prepared`](../../src/kb_mcp/search/app/meaning.py)), each made again when the
build's id changes, as each write of `index` or `embed` gives a new one. A cursor
given by the old build is refused, with the advice to call again without it
([`start_of`](../../src/kb_mcp/mcp/app/tools.py)). After `ollama pull`
of new weights, a server that connects finds the fingerprint changed and answers by words
until `embed` runs, while one connected before the pull goes on with the new weights
against the old vectors until the index's next build.

### 6. The vector cache pruned

After each `embed`,
[`prune`](../../src/kb_mcp/search/app/pruning.py) keeps in
`<data>/vectors.sqlite` the vectors that the indexes on disk read, by the keys their
chunks record: the index in place, the one that `embed` wrote, should an `index` have
renamed another in meanwhile, and those that `eval` keeps under
`<data>/eval/indexes/`, so that the next evaluation embeds nothing again. The vectors of
deleted pages, of texts since edited, and of chunkings and models that no index uses
go. It takes the vector cache's lock exclusive, or waits for the next `embed` while a build
holds it, so that no build loses what it embedded; and it deletes nothing while the
index lacks a file of the mirror or holds no document, or while an index there cannot
say what it reads. A store whose auto-vacuum is incremental, as a new one's is, gives
the space freed back to the file system
([`VectorCache.prune`](../../src/kb_mcp/search/adapters/vector_cache.py));
any other is converted at its first prune, by one `VACUUM`. A vector of the
default model takes about 4.7 KB on disk. Deleting `<data>/vectors.sqlite` costs
nothing at the next `embed`, as the index holds its own copy of each vector, but one
embedding of the mirror, by the model, once a whole rebuild of the index has dropped its
chunks; it downloads nothing, and the server goes on answering meanwhile.
[The data layout](../reference/data-layout.md) gives the rules.
