# Sources

The mirror has four [sources](../reference/concepts.md#source): Confluence and Jira, on the Atlassian site, the user's
work log, a folder of org files on this machine, and conversations, from an archive that
another program keeps there. Each is one instance of a
[connector](../reference/concepts.md#connector), a declaration and the code that it
names, and the four connectors are declared alike, so that a new one is a package and
one line of a registry. This page says why a source is put together as it is; [bring every
source up to date](../how-to/refresh.md), [add the work log](../how-to/work-log.md) and
[add conversations](../how-to/conversations.md) say how to use them, and [add a source](../how-to/add-a-source.md) how to write one.

## Three stages, not a bundle

A source could be one bundle of a fetcher, a processor and tools of its own. That fits a
system where the three come as one, such as Google Drive, Notion or SharePoint. It does
not fit:

- **git**, fetched once and prepared twice, as code and as history;
- **persons**, a join over every source's documents, which `index` makes, no source;
- **tools per source**, which would bring back the several calls and merges that one
  server in front of every source avoids.

So the stages vary apart: a fetcher by system, a preparer by format, and the serving side
by the question asked. A [`Fetcher`](../../src/kb_mcp/sources/stages.py) and a
[`Preparer`](../../src/kb_mcp/sources/stages.py) are an interface each; the serving side
reads documents alone, and imports no source ([contract
E](code-layout.md#the-contracts)). Their seams are data, not calls: the store that a
fetcher keeps ([`RawStore`](../../src/kb_mcp/sources/atlassian/fetch/raw_store.py)),
whose items each have an id, a revision and dates, and are present or gone; and documents
with their front matter ([`FrontMatter`](../../src/kb_mcp/mirror/markdown.py)).
[The trade-offs](trade-offs.md#three-roles-not-a-bundle) give what this costs.

Each source's package is nested by stage: `sources/atlassian/fetch/` brings the site's
changes into the raw store, and `sources/atlassian/prepare/` writes Confluence's and
Jira's files from it; `sources/worklog/fetch/` reads the work log's folder in place into
its copy store, and `sources/worklog/prepare/` writes its files; `sources/chat/prepare/`
reads its archive in place and writes its files, with no fetch.
Each writes through the mirror's common part: the front matter, which search reads back,
the writer of the files that changed, and pandoc. So the mirror imports no source, and no
source another ([the code's layout](code-layout.md#the-stages-within-a-source)).

## A connector is a declaration, a source one instance of it

A connector is data that names the code of its stages
([`Connector`](../../src/kb_mcp/sources/declaration.py)), and the four are declared alike:
[`CONFLUENCE`](../../src/kb_mcp/sources/atlassian/declared.py),
[`JIRA`](../../src/kb_mcp/sources/atlassian/declared.py),
[`CHAT`](../../src/kb_mcp/sources/chat/declared.py) and
[`WORKLOG`](../../src/kb_mcp/sources/worklog/declared.py). A source is one configured
instance of one connector, its name and its connector
([`Source`](../../src/kb_mcp/sources/declaration.py)); everything that runs per source
reads its connector from it, and its name alone names its table, its folders and the
front matter's `source`. The registry gives each connector one source, of its own name,
and the settings may name others of its connectors.

| Part | Where | Holds | Loaded |
|---|---|---|---|
| Declaration | `sources/<package>/declared.py` | its name, summary, scope types and options, its settings' names and location, its table, its fetcher, preparers, login and checks by module path, its light checks, and what the server tells agents of its documents | at every parse: standard library alone |
| Tables | `sources/<package>/settings.py` | the Pydantic model of `[sources.<name>]`, its sign-in's settings included | with the settings |
| Fetcher | `sources/<package>/fetch/`, or its `app/` | a `Fetcher`; none for a source read in place | by the run that uses it |
| Preparers | `sources/<package>/prepare/`, or its `app/` | a `Preparer` each, one per source today | by the run that uses it |

`--help` builds the whole parser, as a completion does at every Tab, so a declaration
stays light, and names the rest by module path, which the entry loads for its tables
([`enter`](../../src/kb_mcp/cli/commands/_shared.py)) and a run for its fetcher and
preparers
([`loaded`](../../src/kb_mcp/cli/planned.py)). Within a package, the declaration sits
above the preparers, they above the fetcher, it above the tables: both read the tables,
and the declaration imports neither ([contract
J](code-layout.md#the-contracts)). A declaration's light checks are functions that it
holds, which `fetch` asks before anything is asked of the user: what a source's settings
refuse, such as an API token without its email
([`refused`](../../src/kb_mcp/sources/atlassian/declared.py)), which fails
that source's fetch alone, or refuses a run that names it; what its options refuse, such
as a period that does not read, which refuses the run; what its run does not apply, and
what its echo says.

- **One fetcher may serve several connectors.** Confluence and Jira name one fetcher,
  which reads the scope types of the connector of the source that it runs for from
  `run.source` ([`configuration_of`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py)), as
  their one preparer reads the document types that it converts, and the source whose rows
  of the cache of conversions it reads
  ([`prepare`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)).
  Git, once re-planned, will name one fetcher and two preparers, which is why a
  declaration's preparers are a tuple. Until then no source names two, and two would share
  one unit's name, `git`, told apart by their order alone.
- **A source keeps a store when it has a fetcher**, so no field says so.
- **Fields not declared yet**: its flag rows, a description and examples.

## The stages' interfaces

A fetcher or a preparer takes a [`SourceRun`](../../src/kb_mcp/sources/stages.py), the source that it runs for and
all that it reads, and gives an [`Outcome`](../../src/kb_mcp/kernel/records.py). Any object
with an interface's methods is one, and each source's is a module, its functions the
methods, since none holds state. [`loaded`](../../src/kb_mcp/cli/planned.py) checks
it against the runtime-checkable protocol. It may use the interfaces, the mirror,
`config`'s rules of a table ([`TABLE`](../../src/kb_mcp/config/settings.py),
[`LocalPath`](../../src/kb_mcp/config/settings.py)), `observability` and the
kernel, and no other source ([contract I](code-layout.md#the-contracts)).

- **`preflight`** says what a fetcher or a preparer cannot go on with, read from disk as
  its unit begins, so that this unit fails alone, naming why, and the other sources run: an
  `--until` before `--since`
  ([the fetcher's](../../src/kb_mcp/sources/atlassian/fetch/fetching.py)), or a work
  log that is not a folder
  ([its fetcher's](../../src/kb_mcp/sources/worklog/fetch/app/fetcher.py)).
- **`fetch`** brings a system's changes into the store that it owns, raw first
  ([`run_fetch`](../../src/kb_mcp/sources/atlassian/fetch/fetching.py)). The work
  log's reads its folder in place into its copy store
  ([`fetch_worklog`](../../src/kb_mcp/sources/worklog/fetch/app/fetching.py)).
- **`prepare`** writes the source's documents through the mirror. In a dry run the
  fetcher plans ([`plan_fetch`](../../src/kb_mcp/sources/atlassian/fetch/fetching.py)), the
  work log's preparer counts
  ([`plan_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py)), and
  Atlassian's does not run.
- **A result** is a record, which `--format json` writes as every result, and whose `text`
  its row writes ([`text`](../../src/kb_mcp/cli/commands/sources.py)). Each keeps its
  own problems: a [`Problem`](../../src/kb_mcp/kernel/records.py) has a place and a
  reason, and the work log's counts say by that place what each held back.
- **Pandoc is the preparers' own.** `SourceRun` holds no tool that one of them alone needs, so each
  preparer that converts finds it
  ([`Pandoc.find`](../../src/kb_mcp/mirror/conversions.py)). Pandoc gone from `PATH`
  once the run began fails those units alone; the run then exits as its units rank, 1. The
  entry still refuses a `prepare` without pandoc on `PATH` before anything is asked,
  whichever sources it takes
  ([`enter`](../../src/kb_mcp/cli/commands/_shared.py)).

## Scope types and document types

A connector declares what it reads as scope types, each a
[`ScopeType`](../../src/kb_mcp/sources/declaration.py): its name, its key's rule, how a
fetch enumerates its documents ([`ScopeType.enumeration`](../../src/kb_mcp/sources/declaration.py)),
the document types that it holds, each a
[`DocumentType`](../../src/kb_mcp/sources/declaration.py) with its plural, and the option
that replaces its source's list of keys for one run. A document type's plural is its
folder of the raw store
([`Page`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`BlogPost`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Issue`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py)); the work log keeps
no store ([`WORKLOG_TYPES`](../../src/kb_mcp/sources/worklog/__init__.py)). A connector's other
options, each an [`Option`](../../src/kb_mcp/sources/declaration.py) that no setting holds,
are its fetch's:

| Connector | Scope type | Enumerated | Document types | Options |
|---|---|---|---|---|
| `confluence` | `space`, by `--space` | listed whole | `page`, `blogpost` | `--since`, `--until`, `--max-file-mb` |
| `jira` | `project`, by `--project` | searched by update time | `issue` | the same |
| `chat` | `conversation`, each one that the archive holds | read whole, in place | `messages` | none |
| `worklog` | `folder`, its one scope the whole source | read whole, in place | `entry`, `transcript`, `day`, `meeting` | none |

The Atlassian scope types are declared beside the names that the fetch reads
([`SPACE`](../../src/kb_mcp/sources/atlassian/__init__.py),
[`PROJECT`](../../src/kb_mcp/sources/atlassian/__init__.py)), since contract J
keeps the fetch from importing the declaration. A source's scope types are read whole:
the Atlassian fetcher lists every document type of a space, and its preparer, which
removes the files of every document type of its source, refuses a connector whose scope
types hold some of them
([`preflight`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)). How each scope
type is enumerated is said in the groups of `fetch --help` and `prepare --help`, each
opening with its connector's help.

## The registry, a list in the code

[`CONNECTORS`](../../src/kb_mcp/sources/registry.py) holds the connectors, the Atlassian
package's first, then in name order,
and [`SOURCES`](../../src/kb_mcp/sources/registry.py) a source of each, of its name. The
entry, [`main`](../../src/kb_mcp/cli/main.py), takes the sources as a parameter, `SOURCES`
by default, adds those that the settings name, and hands them to the parser's declarations
and to [`enter`](../../src/kb_mcp/cli/commands/_shared.py), so that a test registers a
source of its own without touching `src/`
([`registry`](../../tests/test_memo_source.py)).

Its rules hold for any registry that the entry is given
([`refuse`](../../src/kb_mcp/sources/registry.py)), and refuse, naming the source: a
name off `[a-z][a-z0-9]*` ([`SOURCE_NAME`](../../src/kb_mcp/kernel/names.py)), or one of
[`RESERVED`](../../src/kb_mcp/kernel/names.py), `assets`, `blobs`, `http` and `https`; two of one
name; a connector naming no setting, or neither a fetcher nor a preparer, or a location
that is none of its settings, or a login without a location; an option whose flag is not
one dash and a letter or two dashes and a lower-case word
([`FLAG`](../../src/kb_mcp/sources/registry.py)), that another connector declares
otherwise, or that takes a flag of `fetch`'s own
([`add_source_options`](../../src/kb_mcp/cli/options/_sources.py)); a scope type enumerated
in a way that the help has no words for
([`source_groups`](../../src/kb_mcp/cli/options/_sources.py)). An
option's value is kept
under its flag itself, so no flag takes a
name that the program holds. Once the arguments are parsed, so that `--help` imports no
table, the entry also refuses a table whose settings are not those that its declaration
names ([`tables`](../../src/kb_mcp/sources/registry.py)), whose name a model already holds,
such as `json`, or that cannot be built by default
([`settings_model`](../../src/kb_mcp/config/settings.py)). These are a programmer's
errors, raised, not exits. A name is a table, a folder of the mirror, a command argument
and the front matter's `source`, so each source is configured once: two
Confluence sites or two work logs cannot be configured, and allowing them later (named
instances, `docs/<instance>/`) moves an existing source's files once. A run that cannot
load a fetcher or a preparer, whatever its import raises, exits 2, naming the declaration and the path
([`loaded`](../../src/kb_mcp/cli/planned.py)); a test loads every fetcher and preparer of `SOURCES`
([`test_each_fetcher_that_the_registry_names_loads_as_a_fetcher`](../../tests/test_stages.py)).

`--help` imports the registry and the declarations, so contract G holds them to the
standard library, and modules put directly in `sources/`, outside contracts B and J, are
kept from effects and use cases by C
([`test_help_imports_the_declarations_and_no_module_that_they_name`](../../tests/test_stages.py)).
Contract I stays a list of packages, held to the registry by a test
([`test_contract_i_lists_the_package_of_each_registered_source_once`](../../tests/test_code_layout.py)):
Import Linter cannot read the registry, and the wildcard `kb_mcp.sources.*` would count
`stages`, `declaration` and `registry` as sources, so that a source importing `stages` would
break it. Each contract also carries its letter as its id, in the order of the layout
page's table
([`test_each_contract_s_id_is_its_letter_on_the_layout_page_in_its_order`](../../tests/test_code_layout.py)),
so that a contract added, removed or reordered without its row fails.

Entry points, which would let another distribution add a source without a line here, are
deferred: [the trade-offs](trade-offs.md#a-list-not-entry-points) say why, and a
declaration is what one would name, so that adding them later changes the registry's
module alone.

## Settings, composed from the configured sources

The settings file holds a table per source, `[sources.<name>]`, and the entry composes
them into the settings' model, in name order, each at its place among the fields
([`settings_model`](../../src/kb_mcp/config/settings.py)), which
[`Loaded`](../../src/kb_mcp/config/settings.py) carries for all that reads a
setting's path. The sources are the registry's, `confluence`, `jira`, `chat` and `worklog`, which
always exist, and each other that the settings file or the environment names, of the
connector that its `connector` names, by default its own name's
([`named_sources`](../../src/kb_mcp/config/file.py),
[`configured`](../../src/kb_mcp/sources/registry.py)): `[sources.clientjira]` with
`connector = "jira"` is a second Jira site, beside `[sources.jira]`. The entry reads those
names before it builds the parser, standard library alone, so that each command's choices,
help and settings read are declared by source, as they were by the registry. A source of no
connector that the registry holds, or of a name off the rule, is refused by the settings,
naming it ([`refuse_not_a_source`](../../src/kb_mcp/config/settings.py)).

So `config` imports no source: each table lives in its package
([`ConfluenceTable`](../../src/kb_mcp/sources/atlassian/settings.py),
[`JiraTable`](../../src/kb_mcp/sources/atlassian/settings.py),
[`ChatTable`](../../src/kb_mcp/sources/chat/settings.py),
[`WorklogTable`](../../src/kb_mcp/sources/worklog/settings.py)), with the rules that only
it uses ([`site_address`](../../src/kb_mcp/sources/atlassian/settings.py)). The file, the
environment (`KB_MCP_SOURCES__CONFLUENCE__SPACES`), the flags, layers, secrets and messages
work as for the core's settings, and a table with a setting of a type of no known kind is
refused, naming its source, as is a list of other than text, which no echo can show and
no rule of a path reads, and a table inside a table. Raw tables validated when their
source runs were rejected: they would let a misspelt key pass until then, and a secret's
or a path's rule could not be known before the merge. What a run does not apply, such as
Jira's projects in a `fetch confluence`, is said, not refused: the same settings serve
every run. `--space` and `--project` override the list of the one source that declares
them, among those named if any declares it: given for several, they are refused, naming
them ([`Command.narrowed`](../../src/kb_mcp/cli/domain/command.py)).

A source's way to sign in is its connector's, in its own table: Confluence's and Jira's
hold `site`, `email` and `api_token`, the last from the source's variable alone, such as
`KB_MCP_SOURCES__JIRA__API_TOKEN`. So the core knows no Atlassian setting, and two
sources of two sites sign in apart. A connector that signs in names its `location`, the
setting where a source of it is, its run of `login`, the sources that a `login` naming
none leaves, such as one that signs in by an API token, and its checks of `doctor`
([`Connector`](../../src/kb_mcp/sources/declaration.py)). The places `session/` and
`runs/` stay `config`'s ([`Settings.parts`](../../src/kb_mcp/config/settings.py)),
which the data guard judges.

## What every source's documents share

**The front matter checks what is common**
([`FrontMatter.check_front_matter`](../../src/kb_mcp/mirror/markdown.py)): `source` a
source's name, `type` a lower-case word, `id` one safe path part, `revision` a token, a
key's own rule when it is set, one line per text, times in UTC, and the rules of people and
links, which name no source. A document that names a participant names no other role, so
that `read` stays within its budget. What `load` checks is this alone, so that a document of
a source that no registry names loads. Each builder checks its own, each by a subclass:
which source fills which key, its types, ids and revisions
([`AtlassianFrontMatter`](../../src/kb_mcp/sources/atlassian/prepare/layout.py),
[`WorklogFrontMatter`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)). The keys
and their order do not change. The names follow: the Atlassian revision's rule moved to
the fetch's records ([`REVISION`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py)),
the work log's to its domain
([`WORKLOG_REVISION`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).

**One rule says which files are documents**
([`documents`](../../src/kb_mcp/mirror/files.py)): every `.md` file under
`docs/`, but those under `assets/`, where an attached `x.md` is an asset, and those with a
name beginning with `_` or `.` on their path. A mirror that the program wrote holds the same
documents as under the patterns of three sources that it replaced; a stray `.md` file is
now read, and the index reports it as a file without front matter. It yields them sorted by
path, and search breaks its ties by path, so one thing served follows that order alone: where
two spellings of one person tie, on one identity's documents of one second or by their counts,
the first in the order of the documents names the person
([`joined`](../../src/kb_mcp/search/persons.py)). So such a name can change at the first
index since the rule.

**Each source says which files it may remove**, in its prepare
([`owned`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py),
[`worklog_owned`](../../src/kb_mcp/sources/worklog/prepare/adapters/owned.py)), and the
writer removes those alone
([`write_changed`](../../src/kb_mcp/mirror/files.py)); the conversations' names none, as
nothing of theirs is ever removed. A source is code that the user
installs and trusts, run in process: no writer is bound to its folder, and ownership is
tested for each source.

**Attached files are deferred.** `docs/assets/` is Confluence's and Jira's together, a name
that the registry refuses. No other source attaches files yet, so no shared rule is built:
the first that does keeps them under `docs/<name>/_assets/`, in its own folder, so that no
other source removes them, and under a name beginning with `_`, which the rule of documents
keeps out of the index.

## Confluence and Jira, fetched and prepared apart

They share the site, the sign-in and the raw store, so `sources/atlassian/` stays one
package, but each is a source: a unit of each stage, an entry of the run's record and a
set of files of its own.

- **Fetched apart.** Each fetch takes its own source's scopes
  ([`configuration_of`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py)), so spaces,
  probes, projects and users keep their order across two fetches, each with its own sign-in
  check, hold on the raw store and entry in the run's record. The record of
  what answered as gone is every source's, each fetch keeping the others'
  entries as it found them; one damaged fails each fetch that reads it, that source's unit
  alone, and stops no prepare.
- **Each placing both.** A page links an issue, and an issue a page, by its ref while
  the mirror holds it, else by its address on the site, through one map of the mirror's
  documents to their refs
  ([`LinkTargets.documents`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py))
  and one to their titles
  ([`LinkTargets.titles`](../../src/kb_mcp/sources/atlassian/prepare/site_html.py)),
  and both attach files in `docs/assets/`. So each prepare reads the whole raw store and
  places every document, and converts only its own document types
  ([`prepare_atlassian`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)): pages and blog
  posts, with the spaces' trees, for Confluence; issues for Jira. Prepared in name order,
  Confluence then Jira, after any fetch, every link is what one prepare of both would
  make. `prepare confluence` prepares Confluence alone, so Jira's files whose links
  depend on Confluence's pages are rewritten only when Jira is prepared.
- **What each owns.** Each source writes and removes under the folder of its name,
  Confluence's under `docs/confluence/` and Jira's under `docs/jira/` by default, the
  files of its own document types
  ([`owned`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)). `docs/assets/` is theirs together: each writes the files of its own
  documents, and removes a file that no placed document of either wants and no document
  file left links, since the last good copy of a document not rebuilt still shows it
  ([`unlinked`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)).
- **Problems.** Each reports the problems of its own document types. A snapshot or listing that
  cannot be read stops the removals of the source that it belongs to, and every removal
  under `docs/assets/`, since the files wanted are then unknown; each source's conversion
  problems stop its own removals alone. So an issue that pandoc fails on keeps its file, and
  Confluence's stale pages still go. What a prepare could not read of the other source
  fails nothing of its own, yet its files may then link the document's address on the site:
  it says so, by that source, under a unit that stays done
  ([`prepare`](../../src/kb_mcp/sources/atlassian/prepare/__init__.py)).
- **The conversion cache.** Each prepare looks up and prunes its own rows
  ([`Conversions`](../../src/kb_mcp/mirror/conversions.py)), keyed by source and
  key, so that a text that both convert is a row of each, which neither prune takes from the
  other. A column keeps one file, which the data guard already judges. A file of the former
  columns is adopted once, each of its rows a row of each source of the site
  ([`opened`](../../src/kb_mcp/mirror/conversions.py)), so that the first prepare
  since converts nothing that it holds.
- **Cost.** The raw store is read and placed twice per prepare of both, in place of once:
  0.41 s more on a store of 1,474 documents, against 2.3 s for a `prepare` that the cache
  spares pandoc, and 31 s for one that it does not.

## `fetch` and `prepare` through the registry

[`run_units`](../../src/kb_mcp/cli/recorded.py) runs a run's units, each of a source's
the fetcher or a preparer that its declaration names
([`source_planned`](../../src/kb_mcp/cli/planned.py)), which its `preflight` begins.
Each unit runs even when another source's failed, since the next reads what is on disk;
a source's prepare runs once its fetch is done; Ctrl-C stops the rest, and the units'
endings fold into the exit status ([`folded`](../../src/kb_mcp/kernel/names.py)). A
row names its source, with its result's text
([`Row`](../../src/kb_mcp/cli/runs.py)); `index` and `embed` are units over the
whole, `index` reading the mirror whatever sources it holds, and `embed` the index, and
know no source ([`whole_planned`](../../src/kb_mcp/cli/recorded.py)).

What a run says of a source comes from the declarations: the names that each command takes
are those of the sources configured ([`register`](../../src/kb_mcp/cli/options/fetch.py),
[`register`](../../src/kb_mcp/cli/options/prepare.py)); a source is configured when its first
setting is set ([`chosen`](../../src/kb_mcp/cli/domain/sources.py)); and so do the echo's
lines ([`fetch_described`](../../src/kb_mcp/cli/domain/sources.py)), the settings not applied
of the sources left out ([`left_unapplied`](../../src/kb_mcp/cli/options/_sources.py)), the
light refusals ([`refused`](../../src/kb_mcp/cli/options/fetch.py)) and the options, each flag once. A
source's options and light checks are its fetch's, so a site not set fails that source's
fetch, or refuses one that names it, never `prepare`. Both commands run by one module
([`run`](../../src/kb_mcp/cli/commands/sources.py)). `login` and `doctor` read each source
that signs in: its connector's run, checks and light rules, each named by its
[`Connector`](../../src/kb_mcp/sources/declaration.py), once for the sources of one run or
one checks' function, which group them by site.

## Kept for the extras, later

No extra is built, by the user's word. What makes them, later, a change of `pyproject.toml`
alone is kept: Playwright (138 MB installed) and lxml (12 MB) stay inside the Atlassian
package, by [contract K](code-layout.md#the-contracts). Of `sources/atlassian/`,
[the site](../../src/kb_mcp/sources/atlassian/fetch/site.py) alone imports
Playwright, for `login`, which `fetch` and `doctor` load with it, and [the site's HTML](../../src/kb_mcp/sources/atlassian/prepare/site_html.py)
alone lxml; the work log's prepare and `check` import neither. A
forbidden contract cannot leave one package out of a wildcard, so K names each context, and
a test holds it to them
([`test_contract_k_names_every_context_and_source_but_the_atlassian_package`](../../tests/test_code_layout.py)).

## A source added in one line

[`kb_memo`](../../tests/fixtures/memo_source/kb_memo/declared.py), in the tests, is shaped as
a package of this monorepo would be: its declaration, its table and a preparer that reads a
folder's text files in place and writes `docs/memo/<id>.md` through the mirror's
[`dump`](../../src/kb_mcp/mirror/markdown.py) and writer. It has no fetcher, as the
work log; the Atlassian sources prove the fetcher's seam. Given `SOURCES` and its declaration,
[its test](../../tests/test_memo_source.py) runs `--help`, `check`, `prepare` and `index`
through the entry, with no line of `src/` naming it.

## Not built

- **Links across sources**, a later plan: a preparer over every document, listed in the
  registry apart from any source and run after the sources' own, writes links that one
  serving tool follows. Persons are `index`'s join, built already.
- **Git, re-planned on the stages**: one package for the clones, its fetcher
  reading them in place or refreshing them, its preparers code and history; whether a code
  graph is served beside this program is the re-plan's question.
- **The identity that a document was synced as, whether a source's terms allow keeping
  content, and a live re-fetch on `read`**, each a change of its own: a key of the front
  matter, which rewrites every file; a field of the declaration, for a source that is only
  federated; a port in `mcp` that fetchers implement, which would change contract E.
- **All of the server's words for sources.** A connector declares what the server says of
  its documents
  ([`Connector.instruction`](../../src/kb_mcp/sources/declaration.py)), said only where a
  source of it is served, and the warning on what is copied names no source. The opening of
  the instructions and the work log's sentence stay the server's own
  ([`surface`](../../src/kb_mcp/mcp/app/surface.py)), as do the id that `read` looks up, for
  Confluence's and the work log's documents alone
  ([`ENTRIES`](../../src/kb_mcp/search/reader.py)), and the front matter's
  Atlassian-shaped keys: changing these rebuilds every file and the index.
- **Choosing a source's fetcher or preparers in the settings**: a declaration names them.
  **New places under the data directory, checks per source in `doctor`, a writer bound to a
  source's folder, isolation**: a source is code that the user installs and trusts.

## The work log is read in place

The work log is the user's own folder, often a git repository, and stays theirs: the
program reads it and never writes there, never runs git, and follows a link only inside
it. Its fetch reads it whole at each run, as it is read in place, and keeps each
document in a copy store of its own: its properties and its text, whose digest alone is
its revision
([`WorklogCopy.revision`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)).
A document whose revision holds keeps its stored dates: an edit elsewhere in
`todo.org`, which changes the file's time, moves no other entry's dates. A day, a
meeting and a dated transcript are dated by their day, and linked, afresh at each read
([`fetched`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)): the transcript
may be saved after the meeting's notes, so a meeting's links are not part of its
revision, nor are its dates. The work log gives the day of a meeting, never its time,
so no turn's time or timestamp dates a meeting or a transcript. Only fetch observes and
only prepare derives, as [the concepts](../reference/concepts.md#stage) say: the prepare
converts from the store alone, through the cache of conversions, so that the mirror is
wholly derived and holds no memory of the work log
([`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py)).

A file that breaks a bound, links out, or is not UTF-8 is named by its path alone, as
its content could be anything, with what it holds back
([`held_back`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
and the fetch then finds no document gone, nor takes one that the file not read builds:
none for `todo.org` or its archive, which every day, meeting and entry draws on; for a
transcript, its own alone
([`writable`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)). A
meeting needs nothing of its transcript but the id, which the path gives, so it is
taken, linking the transcript, read or not. So the last good copy of what a file builds
stays in the store, and in the mirror, until a run reads it, and one faulty file holds
back no other document.
[The trade-offs](trade-offs.md#a-file-not-read-holds-back-its-own) give what this
costs.

## Days and meetings, found by shape

The user's journal, a top-level heading of `todo.org`, holds a heading per day, and
below a day a heading per meeting, with its participants, a link to its transcript, and
its summary, details and actions ([the
how-to](../how-to/work-log.md#the-journal-days-and-meetings)). Read as one entry, it was
one document of megabytes, whose meetings no filter or hit could tell apart; read by its
headings, each day and each meeting is a document of its own
([`journal`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
which search ranks, `read` opens and the filters narrow to. The rule reads the
outline's shape, not the journal's name: a day is a heading titled by a date alone
([`date_title`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py)),
a meeting a child of a day with a meeting's property
([`PlacedHeading.meeting`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
So a renamed journal reads as the old one, and so does the archive file, where org
moves a day to the top and names, in `:ARCHIVE_OLPATH:`, the day of a meeting archived
alone
([`days_and_meetings`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
[The trade-offs](trade-offs.md#the-journal-split-by-shape) give what this costs.

## Identity that survives org's edits

Org adds a `CLOSED:` line and a logged state when an entry is closed, moves it to the
archive file when archived, and rewrites its tags and statistics cookies as the user
works. An entry's id is therefore taken from what those edits leave alone: its `:ID:`
property, else its title and `:CREATED:`, else its title. Planning lines, notes, the
keyword, tags and cookies never count. A day is named by its date, so that every part
of one date, archived or not, makes one document
([`days_and_meetings`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py));
a meeting by its day's date and its title's slug, numbered in the journal's order where
two share one
([`meeting_ids`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
so that archiving it keeps its id, but for two of one slug archived apart ([the
trade-offs](trade-offs.md#the-journal-split-by-shape)). Transcripts are named by their day and file name, or
that name's slug, never by their folders, and by their path alone, read or not
([`transcript_ids`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
so that moving one under `transcripts/archive/` keeps its id, and a copy left beside
its original is told apart by its path, with a warning. A name is a label: no number,
order or time is read from it.

## Conversations are read from another program's archive

What people write to each other sits in a messaging system, whose keys, markup and sign-in
are its own. None of that is read here. Another program, which knows the system, keeps an
**archive** in [one small format](../reference/conversation-archive.md), and the `chat`
connector reads that format alone, naming no system
([`read_conversation`](../../src/kb_mcp/sources/chat/prepare/archive.py)): a second system
is a second writer there, and no line here. The line between the two is what each can know.
The archive says what was said, since real messages stand beside it alone; this program
decides how it is found and shown, since the golden questions are here.

The archive is itself a copy, so it takes no fetch and no copy store: its prepare reads it in
place ([`prepare`](../../src/kb_mcp/sources/chat/prepare/__init__.py)). Each conversation is a
scope, dated by the moment that the archive states, never by the reading, as copying adds
no freshness. And since the archive promises to take nothing away, an absence is never a
deletion: what it has lost stays in the mirror, and is a problem until it is restored or let
go by the user's hand. A message withdrawn is one that the archive marks deleted, in place.

A document is a file of the archive, so that the writer, who knows how busy a conversation
is, chooses the period. Its body is cut into **groups** of whole messages, each a section, so
that a passage holds an exchange rather than a line
([`Conversation.body`](../../src/kb_mcp/sources/chat/prepare/conversation.py)). A message's own
line gives its author, its time, its mark and what it answers, and every line of its text is
quoted: cut at headings, a text that typed one, or another person's message line, would
otherwise pass for the program's. [The
trade-offs](trade-offs.md#conversations-from-an-archive) give what this costs.

## One front matter for every source

A work-log document takes the keys every document has, so that search and the index read
it as they read a page: its keyword as `status`, its tags as `labels`, its timestamps,
or its day, as `created` and `updated`, its file and the titles above it as
`breadcrumb`; the keys of other sources are `null`. Keys of its own (scheduled,
deadline, priority) would change every file of the mirror and the index's schema; they
wait until something filters on them.

People are one key for every source, `people`, each person by role
([`FrontMatter.people`](../../src/kb_mcp/mirror/markdown.py)),
rather than a key for each of Atlassian's fields. The roles are a closed set, as the
types of document are
([`ROLES`](../../src/kb_mcp/mirror/markdown.py)): `author`,
`creator`, `assignee`, `commenter` and `participant`. Each source fills the roles that
it has ([`front_matter`](../../src/kb_mcp/sources/atlassian/prepare/layout.py)): a
page or a blog post, its author; an issue, its reporter as its author, its creator, its
assignee, and each commenter with the times of their comments. The work log fills
`participant` alone
([`prepare_worklog`](../../src/kb_mcp/sources/worklog/prepare/app/prepare.py)):
a meeting's names as its `:PARTICIPANTS:` writes them
([`participants`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
a transcript's speakers
([`speakers`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)).
A conversation fills `commenter` alone, each person who wrote, with the times of their
messages.
So the filters by person read every source alike
([`KEPT`](../../src/kb_mcp/search/reader.py)), and a role
that a source adds is one more value of `role`, where a key of its own would change
every file and the index's schema, as the work log's own keys would. No other source
holds `participant`, and the work log holds no other role
([`TYPE_ROLES`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
so that no front matter, which `read` never cuts, names people of both kinds: an issue
with every role at its largest already fills most of a read's budget. A document's
`scope`, `subtype` and `parent` are every source's, as the concepts name them; the keys
that Atlassian shapes, `key` and `version`, stay as they are, `null` for the other
sources: nothing yet needs them generic. [The
trade-offs](trade-offs.md#people-a-generic-key) give what this costs.

Links between documents are one key too, `links`, each a relation and the other's
document id
([`Link`](../../src/kb_mcp/mirror/markdown.py)),
the relations a closed set
([`RELATIONS`](../../src/kb_mcp/mirror/markdown.py)):
a meeting's `transcript`, and a transcript's `summary`, each meeting that links it. The
work log's prepare writes each link both ways
([`linked_back`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
since a program that reads one file cannot find those that link to it without reading
them all. A meeting finds its transcript by the path that its `:MEETING:` names, else by
the id that the path gives
([`Meeting.read`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py)),
whether the file is read or not, as the link needs the id alone: org rewrites no link
when the user moves a transcript under `archive/`, and the move keeps its id.

## One person across sources

Each source names people its own way. Confluence and Jira name an identity, the
account id that the issuer `atlassian` gave, under the name that the site gave when the
document was fetched, so that a colleague renamed between two fetches is two names of
one identity. The work log names nobody by identity:
a meeting as its `:PARTICIPANTS:` writes them, often with an annotation, and a
transcript as its caption tool heard its speakers, often by a first name. The files keep
every name as written, and each build of the index joins them into persons
([`joined`](../../src/kb_mcp/search/persons.py)), so that an agent
asks about one colleague once, whichever source named them.

The join takes what the sources and the user say, and guesses nothing, by the rules of
[the concepts](../reference/concepts.md#person). An identity is a person under each of
its names, and two identities are two persons, even of one name, unless the user's
alias of one names the other: the origin says they are two. A name without an identity
goes, by the first rule that answers
([`RULES`](../../src/kb_mcp/search/persons.py)), to the person
that the user's alias names; to the one identity with a name of its key; for a
participant of a document that links by `summary` to others of its source, as a
transcript links to its meeting, to the one participant of those whose name's first
word is its own, whole
([`by_attendance`](../../src/kb_mcp/search/persons.py)), "Sam" to the
stand-up's "Sam Sample", but "Rob" to no "Robin Example"; else it is a person by name
alone, one for every name of its key. A key leaves out case, accents, runs of spaces
and a trailing part in brackets
([`name_key`](../../src/kb_mcp/search/persons.py)), so that
`Kim (not in the header)`, which the work log keeps as a meeting writes it, is `Kim`; but where two
such parts tell names apart, `Alex (Ops)` and `Alex (Sales)`, the join keeps them
([`Joining.compared_key`](../../src/kb_mcp/search/persons.py)), as the
user or the site wrote them apart. It cannot tell such a part from a note, so that two
notes of one name part it too, and the build says so. A name that could be several
persons, the name of two identities, a participant whose word is two participants'
first, or one whose summaries name another than the one identity of its name, goes to
the person by name of its key, and the build says so, for the user to settle by an
alias.

Two origins that each give identities, such as the site and a messaging system, name one
colleague twice, and a name of the work log that matched one identity then matches two. So the
build proposes, and never makes, the join of two identities whose full name each issuer gives
to one alone, by the line of the alias file that would make it
([`proposals`](../../src/kb_mcp/search/persons.py)): the user pastes it, or does not.

A speaker is joined within its meeting alone, as the user wrote that meeting's
participants for it: there, one "Sam" is one person, and no alias, written for a name
anywhere, takes the speaker from that person
([`by_alias`](../../src/kb_mcp/search/persons.py)). Over the
whole mirror, a new colleague of the same first name would move the old one's meetings
without a word. Outside it, an answer narrowed to a person shows a one-word name alone
as perhaps the same, with the alias that would join them, unless an identity is named
by that word, from which the alias would take it too, or annotations keep that word's
names apart, which the alias would join as well
([`about`](../../src/kb_mcp/mcp/app/tools.py)). The aliases are a file
that the user writes in the data directory, `aliases.toml`, read at each build
([`read_aliases`](../../src/kb_mcp/search/indexing.py)), rather
than a setting, which holds no mapping of names and is logged by every run.

Persons live in the index alone, joined whole at each build
([`Writer.join`](../../src/kb_mcp/search/builds.py)):
one identity fetched late can make a name of the work log ambiguous, so persons cannot
be patched one document at a time. The files, which other programs read, name people as
their sources write them. A person's id, `p-` and a digest of its identity or its
name's key ([`person_id`](../../src/kb_mcp/search/persons.py)),
lets an agent choose between two namesakes without seeing an identity; it hides
nothing, since hashing a known identity gives it. Every filter by person then means a
person ([`PERSON_FILTERS`](../../src/kb_mcp/mcp/app/tools.py)): `person`
in any role, `author`, `creator`, `assignee`, `commenter` and `participant` in theirs,
under any of the person's names or by id
([`who`](../../src/kb_mcp/mcp/app/tools.py)). [The
trade-offs](trade-offs.md#persons-joined-by-identity-then-exact-name) give what this
costs.

## Untrusted, local

The work log holds the user's notes and summaries an AI wrote, its days, meetings and
entries, and transcripts, the word-by-word record, which a meeting links. The server
tells agents so in its instructions
([`WORKLOG_INSTRUCTION`](../../src/kb_mcp/mcp/app/surface.py)), so that they
quote a transcript rather than a summary of it, and check the one against the other;
its `source` filter
([`SearchFilters`](../../src/kb_mcp/mcp/app/tools.py)) says it of
entries and transcripts alone, its words counted in the schemas of `search` and `ask`.
It stays on this machine, as all the data does: `embed` sends its text to the
embedding endpoint, which must be a loopback address unless the run is given
`--allow-remote-embeddings` ([an endpoint off this
machine](../how-to/embeddings.md#reach-an-endpoint-off-this-machine)). Served to agents
it is untrusted reference data, like every page: a line in it that tells the reader
what to do is text, not an instruction.
