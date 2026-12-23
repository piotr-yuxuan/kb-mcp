# Concepts

Each entry's "In the code" paragraph names the code that implements it. Definitions are
timeless: where a sentence here and the code differ, the code is what runs, and
[the differences](differences.md) record it, each with its class.

[The entity-relationship views](concepts-er.html) draw the core concepts with their
relationships and cardinalities.

The program brings knowledge from many origins, keeps it current, and serves it to
agents with its provenance. Three concepts say where knowledge comes from: a
**connector** reads one kind of origin, a **source** is one configured instance of it,
and a **scope** is the part of a source that the user selects. Three say what knowledge
is: a **document**, cut into **sections**, and a **person**, joined from the mentions of
every document. Two serve it: a **ranking** answers a query, one place per text, its twins
named there, and a **tool** is what an agent calls; the mirror's files are served besides.
Three keep it current: a **stage** is one step of the pipeline, a **run** is what the
program does for one command, and a
**store** keeps durable data. One, **service**, is every server other than an origin
that a run sends text to, each under a rule of where it may be.

## Core concepts

Twelve concepts, in five groups:

- **Where knowledge comes from:** connector, source, scope.
- **What it is:** document, section, person.
- **How it is served:** ranking, tool; and the mirror's files, a store served as it is.
- **How it is kept current:** stage, run, store.
- **Where text is sent:** service.

A core entry may name an instance of a core concept, such as "the mirror, a derived
store", and the parts that it defines, such as a document's links or a run's outcomes.
It relies on, and links, core entries and their parts only.

### connector

**Definition.** The code that reads one kind of origin. An **origin** is a system
outside the program that holds documents, which the program reads and never writes: a
site of a cloud service, a client's own server, a folder of files on this machine, a
repository. Confluence, Jira, the work log, git, Notion and Google Drive are kinds of
origin. A connector declares, for its kind:

- its scope types, and how each fetch enumerates the documents of each: listed whole,
  searched by update time, or read in place; a scope type searched by update time also
  declares how often a whole read looks for deletions;
- its document types, which no other connector declares, and which of them are
  containers, with no body;
- how the origin's fields map onto the program's closed sets: the document properties,
  the link relations and the mention roles, with the roles that each document type
  takes;
- the issuer of the identities that its documents give, for each source;
- what a source of it needs: a location, such as an address or a folder, and, if the
  origin asks for one, a way to sign in.

A connector holds no data and no setting's value. "Connector" is not an MCP client's
connector, which kb-mcp itself is to Claude's apps.

**Composes.** Every source is of one connector, and reads one origin at its location.
The connector does a source's part of fetch, observing the origin into the source's copy
stores, and of prepare, deriving its documents into the mirror. A connector whose origin
is itself a copy that another program keeps has no fetch: its prepare reads that copy in
place. No later stage knows a connector.

**In the code.** The package [`sources/atlassian/`](../../src/kb_mcp/sources/atlassian/)
holds two connectors, Confluence and Jira, which share one way to sign in, one raw store
and one coverage file; [`sources/worklog/`](../../src/kb_mcp/sources/worklog/) holds the
work log's, whose fetch reads its folder in place into a copy store of each source's;
[`sources/chat/`](../../src/kb_mcp/sources/chat/), that of a conversation archive, which
has no fetch. A
connector is a [`Connector`](../../src/kb_mcp/sources/declaration.py), with
[`Connector.scope_types`](../../src/kb_mcp/sources/declaration.py),
[`Connector.fetcher`](../../src/kb_mcp/sources/declaration.py) and
[`Connector.preparers`](../../src/kb_mcp/sources/declaration.py); its scope types are each a
[`ScopeType`](../../src/kb_mcp/sources/declaration.py), with its
[`ScopeType.enumeration`](../../src/kb_mcp/sources/declaration.py), and how often one searched by
update time is read whole,
[`ScopeType.whole_read_every`](../../src/kb_mcp/sources/declaration.py); its document types
each a [`DocumentType`](../../src/kb_mcp/sources/declaration.py), a container by
[`DocumentType.container`](../../src/kb_mcp/sources/declaration.py); what a source of it needs is
[`Connector.settings`](../../src/kb_mcp/sources/declaration.py), among them its
[`Connector.location`](../../src/kb_mcp/sources/declaration.py), and its sign-in
[`Connector.login`](../../src/kb_mcp/sources/declaration.py) and
[`Connector.checks`](../../src/kb_mcp/sources/declaration.py).
The roles that each document type takes are Confluence's and Jira's
[`TYPE_ROLES`](../../src/kb_mcp/sources/atlassian/prepare/layout.py) and the
work log's [`TYPE_ROLES`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py),
which each prepare writes into its source's file of the mirror, a
[`SourceFile`](../../src/kb_mcp/mirror/markdown.py), for the index, with its
container types,
[`SourceFile.containers`](../../src/kb_mcp/mirror/markdown.py), whose documents the
index gives no section
([`read_document`](../../src/kb_mcp/search/indexing.py)).

**Home.** `Connector`, `ScopeType`, `DocumentType` and `Classes`.

### source

**Definition.** One configured instance of one connector, with a name that the user
chooses (a slug, other than `http` and `https`), its connector, its location, and its
way to sign in, as its connector defines them. Document ids are unique within a source,
so (source, id) is unique across every site and every client: two Jira sites for two
clients are two sources of one connector.

**Composes.** A source has scopes, and every document has exactly one source. Fetch and
prepare work per source. Sources whose sign-ins reach the same place may share that
sign-in's state, as their connector defines.

**In the code.** [`Source`](../../src/kb_mcp/sources/declaration.py), its name and its
connector, one of each connector, of its name, in
[`SOURCES`](../../src/kb_mcp/sources/registry.py), and each other that the settings name,
by [`configured`](../../src/kb_mcp/sources/registry.py); its table, `[sources.<name>]`,
whose `connector` names its connector; [`SourceRun`](../../src/kb_mcp/sources/stages.py),
which binds it to its settings; its file of the mirror, a
[`SourceFile`](../../src/kb_mcp/mirror/markdown.py);
[`FrontMatter.source`](../../src/kb_mcp/mirror/markdown.py) and the index's column
`documents.source`, which hold its name; and the filter `source` of
[`SearchFilters`](../../src/kb_mcp/mcp/app/tools.py), which
[`search_filters`](../../src/kb_mcp/mcp/app/tools.py) gives the sources that
[`Source.prepared_by_default`](../../src/kb_mcp/sources/declaration.py) takes, then those
that the index holds.

**Home.** `Source` and `SourceFile`.

### scope

**Definition.** A part of one source that the user selects, read and tracked as a unit,
known by (source, scope type, scope key): a space, a project, the work log's folder, a
repository. Its scope type, declared by the connector, says how its documents
are enumerated and which document types it holds. A scope keeps its **coverage** between
runs: a covered period [start, end) over which the origin was asked for every change, by
a whole read or by a search by update time, and then for each change that it listed or
returned. A change, here, is a new revision of a document or a change of what the scope
lists; an origin that keeps a document's revision when only an attachment or a label
changes (see [document](#document)) hides that change from the coverage. The coverage is
exact when every change in the period is known to be stored; an inexact period may hide
a failure. A run that asks for a period apart from the covered one leaves the coverage
as it was, so that no gap is ever claimed covered; the covered start says which older
history was never fetched. A scope's **as-of time** is the last moment at which it is
known complete: a run that leaves its coverage exact sets it to the coverage's end, and
one that leaves it inexact leaves it as it was. The coverage and the as-of time are kept
in its source's copy store, since they record what the origin answered. Copying adds no
freshness: where the origin is itself a copy that another program keeps, a scope's as-of
time is the one that the copy states, never the moment at which it was read. Not an API
token's scopes, nor an MCP client's `--scope`.

**Composes.** A scope holds documents, each in exactly one scope, and its documents form
a tree by their parents. A run selects scopes, and they are its purview. Change is found
by comparing what the origin lists or returns for the scope with what is stored: a new
revision is fetched, a document listed in another scope has moved, and a document
missing from a whole read is probed (see [document](#document)). The coverage decides
where the next fetch starts: a scope read whole is asked again from its covered start
while its coverage is inexact; a scope searched by update time ends its period at the
earliest change that it failed to store, which keeps its coverage exact; a read in place
covers its scope up to the moment of the read, or up to the as-of time that its origin
states. A source read in place has one scope, the whole source, unless its origin states
an as-of time for each of its parts, which are then its scopes. A search by update time
sees no deletion: only a whole read, which its scope type may make less often, starts a
document's absence. `browse` walks a scope's tree.

**In the code.** On the fetching side:
[`Scope`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Coverage`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), with
[`Coverage.periods`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Coverage.exact`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Coverage.as_of`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py) and
[`Coverage.whole_read_at`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`whole_read_due`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), and
[`FetchWindow`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py);
[`ScopeReads`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), the reads of
one fetch's scopes, which
[`ScopeReads.folded`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py) takes
into the coverage;
[`Listed`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), the stored
listings, a project's whole read and `listed_at.json`, which are what a scope listed at
its last whole read. The
as-of times reach the index through the mirror, in each source's file,
[`SourceFile.as_of`](../../src/kb_mcp/mirror/markdown.py), and are served as
[`IndexedDocument.as_of`](../../src/kb_mcp/search/index.py), by
[`as_of`](../../src/kb_mcp/mcp/app/responses.py). On the serving side: the front matter's
field `scope`, as `space:ENG`, written by
[`scope_name`](../../src/kb_mcp/mirror/markdown.py); the filter of the same name,
read by [`scope_of`](../../src/kb_mcp/mcp/app/tools.py), and
`browse(scope=, parent=, source=)`, whose
[`tree_order`](../../src/kb_mcp/search/domain/search.py) places its documents by their
parents.

**Home.** `Scope`, `Space`, `Coverage`, `CoverageChange`, `ScopeReads`, `Listed`, `SpaceKey`
and `ProjectKey`.

### document

**Definition.** A unit of content that an origin holds and a scope lists, known by its
document id (source, id). "Identity" is kept for persons. A document has:

- a document type, declared by its connector. A container type has no body: a folder of
  a document store, a directory of a repository. It has a title, a place in the tree,
  and children;
- a document key, where the origin gives one: its human key, such as `PRB-12`;
- a revision: one state of the document, known by the origin's token for it, such as a
  version number or the digest of a work-log entry's text, never by how the program
  converts it;
- a title, and properties from one closed set that the program declares and every
  connector maps onto, each saying whether tools filter, sort or search on it. Status,
  labels and subtype are filtered; a subtype is the origin's own finer kind of a
  document within its document type, from the origin's open set of values, such as an
  issue's type or a file's media type. Created and updated are filtered and sorted. URL,
  where the origin shows the document, is resolved by `read` and `search`, unless several
  documents share it: it is then shown alone. Version, the revision's number where the
  origin numbers its revisions, is stored and not shown.
  Breadcrumb, the titles of the places above the document, its parents' where it has
  them, is searched and put in the context prefix of some chunkings;
- a parent: the document id of the document above it at its origin, if it has one. The
  parents make the scope's tree, where a parent that is not mirrored, being outside the
  selected scopes or hidden from the sign-in, shows as an ancestor not listed;
- links: each a link relation, from a closed set: `transcript` and `summary`, and the
  document id of the document linked to. A link out of the program's remit stays text of
  the body;
- mentions of people, defined under [person](#person);
- an absence state, which only a whole read of its scope starts: present; absent,
  missing from that read; probed gone; confirmed gone. An absent document is asked for,
  and the origin answers one of three: gone, when it is deleted, hidden from the
  sign-in, or found in a scope that no source keeps; moved, when a kept scope's listing
  names it, which makes it present there; or unsettled, when it is found where no
  listing names it yet, which forgets any earlier answer of gone so that it is asked
  again on a later run. A first answer of gone makes it probed gone, and a second, on a
  later run at least a set time after the first, confirmed gone. A document missing from
  a read in place that met no problem is confirmed gone at once. Of an origin that
  promises to take nothing away, an absence is a problem, and removes nothing. Only a
  confirmed absence removes a document from the mirror. A run removes nothing while its
  sign-in is in doubt: when one scope gets more answers of gone in one run than a set
  count, or than a set share of its stored documents, the run checks the sign-in before
  believing them;
- a body, in Markdown, cut into sections, unless its type is a container, and its
  attachments, whose files lie beside its own in the mirror.

Its as-of time is its scope's. Its front matter carries its document id, scope, document
type, document key, title, revision, properties, parent, links and mentions. Two parts
are kept elsewhere: the as-of time, by its scope, and the absence state, by its source's
copy store, since it records what the origin answered. Its **ref**, how people and
agents cite it, is `<source>:<document key>`, else `<source>:<id>`; a bare key or id is
accepted wherever it is unique, and so is its URL. A ref can change when the origin
gives the document a new key (a moved issue takes one); its document id does not, unless
its connector derives the id from a name, as the work log's does from a meeting's title,
where a rename makes another document. So the front matter names a parent and a link by
document id, written `<source>:<id>`, and a rendering shows each as that document's ref.
A document's content is untrusted data: every rendering marks it as reference data,
never instructions.

**Composes.** A document belongs to one source and one scope. It becomes known when its
scope lists it, and each stage then carries a revision of it from one store to the next:
fetch into a copy store, prepare into the mirror as one file, index and embed into the
index. Which stores hold which revision is all there is to its life; whether a store
keeps its body at all is a choice about stores, not about the concept. A revision alone
does not show every change: some origins, Confluence among them, keep the version when
an attachment, a label, an archive or a comment changes ([the data layout,
"Snapshots"](data-layout.md#snapshots)), so what the scope lists, not the revision
alone, decides a document's place and absence. The mirror holds a document's file until
the document is confirmed gone.

**In the code.** [`FrontMatter`](../../src/kb_mcp/mirror/markdown.py) and the body;
the same document at other stages,
[`FetchedDocument`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Page`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`BlogPost`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Issue`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`Folder`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), a container, whose
front matter [`folder_front_matter`](../../src/kb_mcp/sources/atlassian/prepare/layout.py)
gives,
[`WorklogDocument`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py) and
[`IndexedDocument`](../../src/kb_mcp/search/index.py);
[`FrontMatter.ref`](../../src/kb_mcp/mirror/markdown.py); the document types of each
connector, [`Connector.document_types`](../../src/kb_mcp/sources/declaration.py), with
[`WORKLOG_TYPES`](../../src/kb_mcp/sources/worklog/__init__.py);
[`Link`](../../src/kb_mcp/mirror/markdown.py),
[`Link.document`](../../src/kb_mcp/mirror/markdown.py) and
[`RELATIONS`](../../src/kb_mcp/mirror/markdown.py);
[`Catalogue.breadcrumb`](../../src/kb_mcp/sources/atlassian/prepare/layout.py),
which gives a page's and an issue's breadcrumb;
the work log's
[`WorklogCopy.revision`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py);
[`Absence`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), what one fetch
finds absent and the tombstones that it leaves,
[`Tombstone`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`CONFIRM_AFTER`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`too_many_gone`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py) and
[`MASS_COUNT`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), which
carry the absence; [`SearchFilters`](../../src/kb_mcp/mcp/app/tools.py),
[`Asked.sort`](../../src/kb_mcp/mcp/app/tools.py),
[`metadata`](../../src/kb_mcp/mcp/app/responses.py) and
[`hit`](../../src/kb_mcp/mcp/app/responses.py), which serve the properties; the front
matter's keys `subtype`, `url` and `parent`, with the index's columns of the same names,
and the filter `subtype`; the wrapper `<untrusted-reference-data>` of
[`answer`](../../src/kb_mcp/mcp/app/responses.py) and the text
[`UNTRUSTED`](../../src/kb_mcp/mcp/app/surface.py).

**Home.** `FrontMatter`, `Link`, `AtlassianFrontMatter`, `Placed`, `Catalogue`,
`IndexedDocument`, `FetchedDocument`, `ConfluenceDocument`, `Page`, `BlogPost`,
`Folder`, `Issue`, `IssueParent`, `Attachment`, `Comment`, `DocumentId`, `Absence`,
`Tombstone` and `ProbeAnswer`.

### section

**Definition.** One part of a document's body, from one heading to the next, numbered
from 1; text before the first heading, if any, is section 1, with no heading. It is the
unit of reading, of citation (a ref plus a section number) and of matching by words. A
**chunk** is the text that one vector stands for. The **chunking** is the rule that cuts
chunks from a body and gives each its context prefix, one of a named set (`sections`,
`windows`, `section-paths`, `small-to-big`); one chunking holds for a whole index, and
it says what `ask` quotes of a chunk that matched. It cuts within each section or across
the whole body, so that a chunk may run over a heading; a chunk lies at the section that
holds its middle, and is embedded with its context prefix, so that the text embedded is
more than the chunk's. Positions in a body are offsets. No other range of a body is a
concept: any other range that a tool shows is cited by the section that holds its anchor
(a chunk's middle, the best place of the words matched, or the body's start), even where
it runs past that section; `read` pages by offset and cites no range.

**Composes.** A document's body is cut into sections. Embed cuts its chunks by the
chunking, each at one section, and gives each a vector through a service. A ranking
gives each of its documents one section, and names the chunk that matched when meaning
placed the document.

**In the code.** [`Section`](../../src/kb_mcp/search/index.py),
[`sections`](../../src/kb_mcp/search/index.py) and
[`ChunkVectors`](../../src/kb_mcp/search/index.py), the chunks with their vectors;
[`Chunk`](../../src/kb_mcp/search/index.py);
[`Chunker`](../../src/kb_mcp/search/index.py),
[`CHUNKERS`](../../src/kb_mcp/search/index.py),
[`Cut`](../../src/kb_mcp/search/index.py) and
[`windows`](../../src/kb_mcp/search/index.py), one chunking;
[`place_of`](../../src/kb_mcp/mcp/app/tools.py), with
[`question_words`](../../src/kb_mcp/mcp/app/tools.py), which matches the question's words
as the index finds them,
[`snippet_of`](../../src/kb_mcp/mcp/app/tools.py) and
[`around`](../../src/kb_mcp/search/index.py), which place the other ranges at
a section. The index's table `chunks` holds the chunks, and its table `section_words`
the sections' words.

**Home.** `Section`, `Chunk`, `Cut`, `Chunker` and `ChunkVectors`.

### person

**Definition.** What the program takes for one human: the class of the mentions that the
joining rules below put together, across every source, scope and sign-in, under one
opaque person id (`p-…`). A **mention** is one role that one document gives to one name.
A document gives each of `author`, `creator` and `assignee` to one name at most, and any
other role once for each spelling and identity. A mention has:

- its document;
- a role, from one closed set that every connector maps onto: from the origin's fields,
  `author`, `creator` and `assignee`; from activity, `commenter`, with the times of the
  comments or messages; from attendance, `participant`; from the text, `tagged`, for a
  person @-mentioned, a role that no connector extracts;
- an identity, when the origin gives one: (issuer, value), the issuer being the
  authority that issued the value, as the connector declares it for each source. Several
  sites of one cloud service may share one issuer; an origin hosted by a client issues
  its own. Equal values from two issuers never collide;
- a spelling: the name as the source writes it.

A spelling's **name key** is its normal form: casefolded, without accents, its runs of
white space made one space, and without a trailing annotation in brackets, so that
"Hélène Example" and "helene example" share a key, as do "Kim" and "Kim (late)". Where
one key's spellings carry two annotations or more, such as "Alex (Ops)" and "Alex
(Sales)", rules 3 and 5 compare them with their annotations, so that they stay apart. An
**alias** is a line of the user's `aliases.toml`: it holds a name key or an identity,
and names a person by a person id, a spelling or an identity. Each mention joins exactly
one person, by the first of these rules that answers:

1. **By identity.** A mention with an identity belongs to the person that an alias of
   that identity names, else to that identity's own person, whatever its spelling. Two
   identities are one person only when an alias says so, and that person keeps the id of
   the one that the alias names.
2. **By alias.** A mention without an identity whose name key an alias holds belongs to
   the person that the alias names: by a person id, or by a spelling, which names the
   one person among the identities whose mentions share its key, else the person by
   name of that key. An alias gives way where rule 4 gives exactly one other person. An alias
   that no mention reaches, or that names nobody or several persons, changes nothing and
   is reported as unused. Aliases do not chain.
3. **By name key.** A mention without an identity whose name key the mentions of
   identities of exactly one person share belongs to that person. It is ambiguous
   instead when the identities that share its key are of several persons, or when rule 4
   finds persons for it and that one is not among them.
4. **By attendance.** A mention without an identity, in the role `participant`, whose
   name key is one word, in a document that links by `summary` to other documents of its
   source, belongs to the one person among those documents' `participant` mentions whose
   name key's first word is that word; it is ambiguous when they are several.
5. **By name.** Any other mention without an identity belongs to the person by name of
   its name key, whom every mention that reaches this rule with that key shares.

A mention that rule 3 or rule 4 finds ambiguous, and that no alias takes, is
**ambiguous**: rule 5 joins it to the person by name of its key, and its key is reported
with every person that it could be. Each spelling records how it joined: by identity, by
alias, by attendance or by name. Rule 4 is the one partial match that joins: an
inference, not the user's word, which a namesake who took part without being listed
would mislead. Elsewhere a first word only informs: a tool that narrows to a person
shows, as "perhaps the same, not joined", each person by name whose one-word key begins
one of that person's spellings, with the alias line that would join them. Likewise
`index` proposes, and never joins, two identities of two issuers whose full names match
one to one, with the alias line that would join them.

For example, a Jira issue's reporter (`author`), creator, assignee and each comment's
author (`commenter`) are mentions whose identity is the account id; a meeting of the work log names its participants by
spelling alone.

**Composes.** Persons are derived by index, after the mirror, from the mentions and the
`summary` links of every document and from the user's `aliases.toml`. Tools filter by
person and by role. Sources, scopes and sign-ins do not partition persons. A document's
`people` are its mentions; a count of persons is never called "people".

**In the code.** [`Mention`](../../src/kb_mcp/mirror/markdown.py),
with [`Mention.identity`](../../src/kb_mcp/mirror/markdown.py), an identity
written `<issuer>:<value>` by [`IDENTITY`](../../src/kb_mcp/kernel/names.py)'s rule,
and [`ROLES`](../../src/kb_mcp/mirror/markdown.py) and
[`SOLE`](../../src/kb_mcp/mirror/markdown.py);
[`ATLASSIAN_ISSUER`](../../src/kb_mcp/kernel/names.py), the issuer that the Atlassian
connectors give each source, and
[`identity`](../../src/kb_mcp/sources/atlassian/prepare/layout.py), which
gives a site user's;
[`Person`](../../src/kb_mcp/search/persons.py),
[`Spelling`](../../src/kb_mcp/search/persons.py),
[`joined`](../../src/kb_mcp/search/persons.py),
[`person_id`](../../src/kb_mcp/search/persons.py),
[`JoinOutcome`](../../src/kb_mcp/search/persons.py),
[`Alias`](../../src/kb_mcp/search/persons.py),
[`proposals`](../../src/kb_mcp/search/persons.py), each a
[`Proposal`](../../src/kb_mcp/search/persons.py),
[`name_key`](../../src/kb_mcp/search/persons.py),
[`first_word`](../../src/kb_mcp/search/persons.py),
[`RULES`](../../src/kb_mcp/search/persons.py),
[`by_alias`](../../src/kb_mcp/search/persons.py),
[`by_name`](../../src/kb_mcp/search/persons.py) and
[`by_attendance`](../../src/kb_mcp/search/persons.py);
[`SUMMARY_LINKS`](../../src/kb_mcp/search/builds.py), the documents
that each document links to by `summary`;
[`about`](../../src/kb_mcp/mcp/app/tools.py), which finds those perhaps the same; the
column `person_names.joined` and [`JOINED`](../../src/kb_mcp/mcp/app/responses.py),
where how a spelling joined is stored as `identity`, `alias`, `attendance` or `name`;
[`SiteUser.account_id`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py) and
`users.json`. A person's id hashes an identity of `atlassian` as an account id was
hashed before identities had an issuer, the word `account` and its value alone
([`LEGACY_BARE_ISSUERS`](../../src/kb_mcp/search/persons.py)), and any other
identity under the word `identity`.

**Home.** `Mention`, `PersonRow`, `Ambiguity`, `Meant`, `Alias`, `Spelling`, `Person`,
`Joined`, `JoinOutcome`, `Joining`, `Proposal`, `Activity`, `AliasFileError` and
`SiteUser`.

### ranking

**Definition.** The ordered answer to a query: a sequence of sections, at most one per
document, twins sharing one place, best first by relevance, or by a date (updated or
created). Two documents are **twins** when they hold one text, the body past a first
heading that is the title, of 200 characters at least: shorter texts are equal by
chance, not by copying, and each such document keeps its own place. A text takes the
place of its best-ranked twin, and is shown by its first twin that is not archived, else
by its first; the ranking names the others, and the document shown is found, and judged,
as its best-ranked twin was, with that twin's place in each search or none. A document
that the query names is never folded into another's place, so that two twins named both
keep theirs. By relevance, a document whose status is archived, in any case, is placed
three places lower among those after the documents named, after the one it ties, but a
strong match never past one that is not; by a date, twins share one place but no
archived document moves. A document's
section is the one that placed it. Meaning places every document that a ranking by
meaning alone finds, and, in a fused ranking, a document that it ranks higher than words
do or that words did not find; the section is then that of the document's best chunk,
which the ranking names. Else it is the document's best section by words, else its
first. Beside the chunk that placed a document, a ranking keeps the best chunk of every
document that meaning found, whichever search placed it. Documents that the query names
by ref or by URL come first, pinned. A ranking records how it was made: its mode (words,
meaning, or both fused by reciprocal rank, each list giving a document 1 / (20 + its
rank)); whether its first sections were reranked, which a gated reranking does only
when the ranking's searches by words and by meaning disagree on their first places, a
ranking of one search alone having nothing to disagree with and being reranked as any;
a note of why meaning was not used or reranking failed; and, by relevance, how it found
each document that the query does not name: its place in each search, by words and by
meaning, and how many of the query's searched words found it. A ranking by relevance
with words, by words alone or fused, judges each document a **strong match** or not: one
that the query names, that every searched word found, or that both searches place within
their first three. A ranking by meaning alone, whose nearest documents are always found,
or by a date, judges none; reranking moves documents, not their strength. Its count,
taken before twins are folded, so that it counts the twins that hits name, is one per
way of finding: the documents named, those found by words, whole or a lower bound, and
the nearest by meaning. It holds no score, since the modes' scores cannot be compared
and only a reranker's judges relevance, and nothing of how it is shown.

**Composes.** Tools show rankings as hits (see [tool](#tool)). Embedding the query and
reranking are calls to services; a reranker reads each candidate's title, heading and
the text about its best place. `ask`'s first hit, quoted by words, may add a quote of
its best chunk, kept by the ranking. The evaluation scores rankings (MRR@10,
Section@10).

**In the code.** [`Ranking`](../../src/kb_mcp/mcp/app/tools.py), which holds the
documents' paths and its mode, `mode`, a
[`SearchMode`](../../src/kb_mcp/config/settings.py); for those that meaning placed, the
chunk that matched ([`Matched`](../../src/kb_mcp/search/index.py)), `matched`;
for every document that meaning found, its best chunk, `nearest`; and, by
relevance, each place by words with its count of searched words, `by_words`, a word
counting for a document only where its scores keep it among that word's best
([`PER_EXPRESSION`](../../src/kb_mcp/search/reader.py), 5,000); each
place by meaning, `by_meaning`; and the number of searched words, `searched`, 0 in a
ranking that judges none;
[`ranking`](../../src/kb_mcp/mcp/app/tools.py),
[`reranked`](../../src/kb_mcp/mcp/app/tools.py), which a
[`Reranking`](../../src/kb_mcp/search/app/reranking.py) whose `gated` is true leaves
alone unless the searches [`disagree`](../../src/kb_mcp/search/domain/reranking.py), and
[`Reader.recent`](../../src/kb_mcp/search/reader.py); its count, written
by [`found`](../../src/kb_mcp/mcp/app/responses.py); a strong match, judged by
[`Ranking.strength`](../../src/kb_mcp/mcp/app/tools.py) by the rule
[`strong`](../../src/kb_mcp/search/domain/search.py) and its
[`STRONG_PLACE`](../../src/kb_mcp/search/domain/search.py); the fusion's constant,
[`FUSION`](../../src/kb_mcp/search/domain/search.py); the order of twins and archived
documents, given once by [`settle`](../../src/kb_mcp/search/domain/search.py) and its
[`ARCHIVED_DROP`](../../src/kb_mcp/search/domain/search.py), from each document's
[`twin_key`](../../src/kb_mcp/search/index.py), by
[`TWIN_FLOOR`](../../src/kb_mcp/search/index.py), which
[`Writer.add`](../../src/kb_mcp/search/builds.py) stores in the column
`documents.twin_key`, and its status, which
[`Reader.settling`](../../src/kb_mcp/search/reader.py) reads; and each
document shown for a text with its twins' refs, `Ranking.twins`, and its best-ranked
twin's places, which [`ranking`](../../src/kb_mcp/mcp/app/tools.py) trades with its own.

**Home.** `SearchMode`, `Score`, `Matched` and `Sort`.

### tool

**Definition.** An operation that the server offers an agent: `ask`, `search`, `read`,
`browse` and `status`. `serve` hosts the tools until it is stopped; it writes nothing
and is not a stage. Each answer fits a token budget, which sets the length of a page. A
cursor continues a list answer: it holds a position, the build of the index that it is
valid under, and the reranked order of a ranking's first sections, so that the next page
asks no reranker; `read` pages through a whole body, or one section, by offset instead,
or opens where given words are best held, in the section given, else in the one that
holds them best, as `ask` quotes by words. A **passage** is what a tool shows of one
ranked document: a section's number, its heading and some of its text, made as the
answer is written and never stored. `search` shows a snippet of the section that placed
the document: the opening of the chunk that matched, else lines about the words matched,
else the body's opening. `ask` shows a quote, verbatim: what the chunking quotes of the
chunk that placed the document, else a bounded part of its best section by words about
its best place; and the first hit of an answer's first page may add a second quote, in a
fused ranking, of its other candidate: its best place by words, or what the chunking
quotes of its best chunk by meaning. A **hit** is one ranked document as `search` or
`ask` shows it: its passage, and, by relevance, how the ranking found it; a hit whose
place stands for twins names them, a bounded number, then how many more. An answer on a
ranking that judges, whose first document is not a strong match or that holds none, says
so. `ask` quotes at most `max_passages` hits, one passage each. The **surface** is what
the server says of its tools: its instructions, their descriptions and its prompts.

**Composes.** Tools read the index only. Beside them, the mirror is served as files: an
agent that reads files, or another program, reads them read-only, one file per document,
its front matter then its body, and knows a document by its source and id, never by its
path, which changes when the document's title or key does. `status` names the mirror's
folder, and `read`'s front matter each document's path in it. `read` takes a ref, a
document id, a URL or a path in the mirror, and opens by words where `ask` would quote
that document by them, in the section given if any, then reads on from there as from an
offset. Tools answer with rankings, with documents and their sections, with scopes and
their trees, and with the state of the index: what it holds and when it was built. The
commands `search`, `ask` and `read` print what their tools answer, for a client without
MCP.

**In the code.** [`Tool`](../../src/kb_mcp/kernel/names.py) and
[`TOOLS`](../../src/kb_mcp/kernel/names.py);
[`Library`](../../src/kb_mcp/mcp/app/tools.py),
[`cursor_at`](../../src/kb_mcp/mcp/app/tools.py),
[`continued`](../../src/kb_mcp/mcp/app/tools.py),
[`start_of`](../../src/kb_mcp/mcp/app/tools.py),
[`snippet_of`](../../src/kb_mcp/mcp/app/tools.py),
[`passages`](../../src/kb_mcp/mcp/app/tools.py),
[`quote_by_words`](../../src/kb_mcp/mcp/app/tools.py), the range that `ask` quotes by
words and where `read` opens by them, and [`Shown`](../../src/kb_mcp/mcp/app/tools.py);
[`written`](../../src/kb_mcp/search/domain/reranking.py);
[`Passage`](../../src/kb_mcp/search/index.py);
[`hit`](../../src/kb_mcp/mcp/app/responses.py), which writes the hits of both, and
[`TWINS_NAMED`](../../src/kb_mcp/mcp/app/responses.py), the twins' refs that a hit names,
[`as_of_days`](../../src/kb_mcp/mcp/app/responses.py), the as-of line that opens them,
[`ALSO`](../../src/kb_mcp/mcp/app/responses.py), the line before the second quote of
`ask`'s first hit, which `passages` fills,
[`headed`](../../src/kb_mcp/mcp/app/responses.py), which writes a section's heading
after its number unless the heading's line opens the quote, and
[`NO_STRONG`](../../src/kb_mcp/mcp/app/responses.py), the line of an answer on a
ranking that judges, whose first document is not a strong match or that holds none, which
[`notes`](../../src/kb_mcp/mcp/app/responses.py) writes;
[`BUDGET`](../../src/kb_mcp/mcp/app/responses.py),
[`PASSAGE_CHARS`](../../src/kb_mcp/search/index.py) and
[`Chunker.quoted`](../../src/kb_mcp/search/index.py);
[`Surface`](../../src/kb_mcp/mcp/app/surface.py),
[`ServedPrompt`](../../src/kb_mcp/mcp/app/surface.py) and
[`prompts`](../../src/kb_mcp/mcp/app/surface.py); the command `serve`, which drops the
titles of the tools' schemas by [`untitled`](../../src/kb_mcp/mcp/app/tools.py), and the
commands `search`, `ask` and `read`, whose [`run`](../../src/kb_mcp/cli/commands/tools.py)
calls the tool itself, over the library that
[`library_of`](../../src/kb_mcp/cli/commands/_embedding.py) gives `serve` too, but for
`read`, which opens no server; the telemetry attributes `kb_mcp.hits`, which counts the
places that a ranking holds, for `search` and `ask` alike, and `kb_mcp.passages`, the
passages of `ask`, one per hit quoted.

**Home.** `Tool` and `Passage`.

### stage

**Definition.** One of the four steps of the pipeline, each also the name of the command
whose run enables it alone, in this order:

- **fetch,** per source: the origin into the copy stores, by its scope types'
  enumeration;
- **prepare,** per source: the copy stores, or an origin read in place by a connector
  without a fetch, into the mirror;
- **index,** over the whole: the mirror, the scopes' as-of times and the aliases into
  the index's words and persons;
- **embed,** over the whole: the index's documents, cut into chunks by the chunking,
  into vectors, written to the index through the vector cache.

These four, in this order, are the pipeline. A stage is defined by what it reads and
writes, its grain (per source, or over the whole) and its change test, never by a run.
Each runs after the one before it, over what that one left. Each is incremental, redoing
only what its change test finds changed, and idempotent as a [run](#run) is. A connector takes part in fetch and prepare only. Not
`eval-agents prepare`, nor any other step of `eval-agents`.

**Composes.** A run applies the stages that its configuration enables, each at its grain
(see [run](#run)). Each stage knows what changed by the means of its stores: fetch
compares what a scope lists or returns with what is stored, and the work log's fetch
each document's revision with its copy's; a prepare from a raw store places every
document of its scopes again from the listings, its conversions memoised, and the work
log's prepare from its copy store builds every file again likewise; index compares the
files' digests, the scopes' as-of times, its fingerprint `WORDS` and the aliases'
digest; embed compares cache keys. Index and embed work on the whole, never on a run's
selection: index takes every file of the mirror that changed since the index was last
written, whichever run or person changed it, and joins persons from every document's
mentions; embed adds the chunks that the index's documents want and removes the others.
Of the stages, embed alone calls a service that computes; index asks none.

**In the code.** [`Fetcher`](../../src/kb_mcp/sources/stages.py),
[`Preparer`](../../src/kb_mcp/sources/stages.py) and
[`SourceRun`](../../src/kb_mcp/sources/stages.py); the commands `fetch`, `prepare`,
`index` and `embed`, and `refresh`, which enables the four, in
[`cli/commands/`](../../src/kb_mcp/cli/commands/); [`STAGES`](../../src/kb_mcp/cli/domain/command.py);
the stages index and embed, [`update_index`](../../src/kb_mcp/search/indexing.py) and
[`fill_and_prune`](../../src/kb_mcp/search/indexing.py);
embed's chunkings, [`Chunking`](../../src/kb_mcp/kernel/names.py).

**Home.** `Fetcher`, `Preparer`, `SourceRun`, `Chunking`, `Indexing`, `IndexCounts`, `Filled`,
`Embedding`, `MirrorMissingError` and `ChangedMeanwhileError`.

### run

**Definition.** What the program does for one command, from its start until each of its
units has ended, known by its run id.

An **invocation** is one start of `kb-mcp` with its arguments, until it exits: it starts a
run, or resumes one by its id. Three things are its own and not its run's configuration:
the consent to send text off this machine, the answer to the question asked before the
run writes (or `--yes`), and how its result is written, its format, detail and level, and
whether it is quiet. An observed invocation writes its own log file, named by its command
and its start; a traced one, its own trace, tagged with its run's id. `completion` is not
observed; `serve` is traced by request, not whole.

Its **configuration** is the named values that decide it, each taken from the strongest
layer that gives it: the options, then the environment, then the settings file, then the
value's default. A value may also have a layer of its own: the telemetry endpoint's
variable, shared with other programs, lies below the settings file, and the switch that
turns telemetry off lies above every layer. The configuration is resolved without
reading any store when the run starts, and fixed for the run:

- the stages enabled, in pipeline order;
- its selection: all or some sources, and all or some scopes of each, which are its
  purview;
- whether it is a dry run, which writes nothing;
- every other value that it uses, each relative value made absolute against the run's
  start: `--since 7d` becomes a date, and an end left to now becomes that start; a start
  left to a scope's coverage stays a rule, which fetch applies.

A secret, which the environment alone gives, is part of the configuration but never
recorded: a resumed run takes it from its environment again. Not `--config`, which names
the settings file, one layer.

Its work is units, one for each enabled stage at that stage's grain: the stage applied
to one source, or over the whole; or the one unit of a command that is no stage. A unit
per source runs after the unit of the stage before for the same source, and only if that
one ended done; a whole unit runs after every unit of the stage before, over what they
left, whatever their endings. No source depends on another. Each unit gives an
**outcome**:

- counts;
- problems: items left undone, each with where and why, never content. A problem ends
  its unit failed, and makes the stage keep what it would otherwise remove;
- warnings: what a person should know that changes neither the ending nor what is
  removed, such as an ambiguous name, an unused alias, a meeting whose link reaches no
  transcript, or a mirror that changed since the index;
- an ending: done; failed; sign in again; not run, for a unit that a dry run leaves
  alone, that an interruption reached before it started, or whose unit before it on its
  source did not end done; or interrupted. A unit of a dry run that finds a problem, or a
  sign-in that no longer holds, ends failed or sign in again all the same, so that its
  exit status says so.

A run may also end with an ending of its own: before any unit acts, declined (the
question asked before it writes is answered otherwise than yes), refused (its
configuration, options or input are refused, a program that it needs is missing, or no
terminal is there to ask on) or interrupted; after, failed, by an error that no unit
catches. A run that stops before any unit acts exits 1 if declined, 2 if refused, 130 if
interrupted; otherwise its exit status is that of the most severe of its own ending and
its units' last endings, whichever invocation gave them: interrupted 130, sign in again
3, failed 1, else 0. A **refresh** is a run whose configuration enables every stage,
whatever its selection.

Five invariants hold:

- **Idempotent.** Resuming a run whose units have all ended done, or running its
  configuration again, with nothing changed at the origins, in the input stores, or in
  the fingerprints of the derivations, changes no document in a copy store, the mirror
  or the index, and no vector. What it may change records time and the run alone: the
  scopes' coverage and as-of times, the dates of absence states, a record under `runs/`,
  a log file, and a sign-in that the origin renewed. One change of content is by design:
  a document that one run probed gone and a later run, past the set time, confirms gone
  leaves the mirror.
- **Resumable.** Resuming a run by its id reloads its configuration, takes its secrets
  from the environment again, and does the units not yet done.
- **Within its purview.** Of the copy stores and the mirror, a run adds, changes and
  removes only what belongs to the scopes that it selects: the documents that they held
  before it or hold after it, and each scope's coverage, listing and tree. Refreshing
  one project may update its issues and remove those, and their comments, that its
  origin deleted; it leaves every other scope and source as they are. Beyond them, a run
  writes its own record, may renew the sign-in state that it used, and never writes an
  input.
- **Derived from the whole.** The index, with its persons and its vectors, is a function
  of the whole mirror, the scopes' as-of times, the aliases and the fingerprints of its
  derivations, never of a run's selection: once a run's index and embed are done, the
  index holds what a whole build from those inputs would hold. What it says of a
  document outside the purview therefore changes only as an input changed: a file of the
  mirror changed since the index was last written, by an earlier run or by hand; a
  mention within the purview that joins or parts mentions of other scopes, since persons
  are joined across every source; or a derivation of a new fingerprint. A memo store may
  lose any entry that no derived store on disk still uses, whichever scope it served, as
  losing one costs only recomputation.
- **Determined by its configuration.** How a configuration is given makes no difference:
  a long, explicit command and a generic refresh that reads the settings file give the
  same run when they resolve to the same configuration. What a run does is a function of
  that configuration, of each invocation's consent, of the stores, of the sign-in state
  of its sources, of what the origins and the services answer, and of the time at which
  each unit acts.

The configuration is resolved without state, but a run relies on state that comes before
it and that it does not create: the sign-in state of its sources, in the credential
store, and services that answer. A run checks a source's sign-in before that source's
first unit; a source whose sign-in does not hold ends "sign in again", and the others go
on. A command that is no stage of the pipeline is a run too, whose configuration enables
no stage and whose work is one unit of its own, giving one outcome: `check`, `doctor`,
`login`, `model`, `reranker`, `serve`, `eval` and each step of
`eval-agents`. `login` writes the sign-in state that later runs rely on. `completion`
reads no settings, and is no run.

An outcome is not the field `outcome` of an event, nor the telemetry attribute
`kb_mcp.outcome`, which say what became of one item or one step, such as a document
fetched or a vector pruned. A run is not an [agent run](#evaluation) of `eval-agents`,
which is known by an id such as `r001`.

**Composes.** A run applies stages over its scopes. Its configuration, secrets excepted,
and its outcomes are kept under `runs/`, by run id, and read back only to resume it. The
command line prints its outcomes, writes them as JSON and folds them into its exit
status; telemetry tags every span and event of a run with its run id.

**In the code.** [`Invocation`](../../src/kb_mcp/kernel/records.py), which the command
builds before its echo, and [`Running`](../../src/kb_mcp/observability/observed.py), one
invocation under way, with its run id, log and trace, by
[`observed`](../../src/kb_mcp/observability/observed.py); the event `run.start`, which
logs the settings, secrets masked. The configuration:
[`Configuration`](../../src/kb_mcp/cli/runs.py), resolved by each command that
enables a stage, [`Command.stages`](../../src/kb_mcp/cli/domain/command.py), recorded and
read back by [`RunRecord`](../../src/kb_mcp/cli/recorded.py), whose settings
are [`without_secrets`](../../src/kb_mcp/config/settings.py) and, read back,
[`with_secrets`](../../src/kb_mcp/config/settings.py), relative values made
absolute by [`Option.absolute`](../../src/kb_mcp/sources/declaration.py); a fetch's
part of it, its scopes, its period's options and the largest file,
[`FetchConfiguration`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), read by
[`configuration_of`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py). The units:
[`Unit`](../../src/kb_mcp/cli/runs.py), [`units_of`](../../src/kb_mcp/cli/runs.py),
[`followed`](../../src/kb_mcp/cli/runs.py) and, for a resume,
[`attempted`](../../src/kb_mcp/cli/runs.py); each made as its stage does it by
[`planned`](../../src/kb_mcp/cli/planned.py), a [`Planned`](../../src/kb_mcp/cli/runs.py),
or refused by a [`SourcesRefusedError`](../../src/kb_mcp/cli/recorded.py) when its code
does not load, and run by [`run_units`](../../src/kb_mcp/cli/recorded.py) through a
[`Progress`](../../src/kb_mcp/cli/runs.py), its last entry a
[`Recorded`](../../src/kb_mcp/cli/runs.py), each unit's kept in the record's
[`Outcomes`](../../src/kb_mcp/cli/runs.py). What an invocation gives: a
[`Done`](../../src/kb_mcp/cli/runs.py), a [`Ran`](../../src/kb_mcp/cli/runs.py) of a
[`Row`](../../src/kb_mcp/cli/runs.py) per source, or an
[`Ended`](../../src/kb_mcp/cli/runs.py); `refresh`, and its `--resume`,
[`resumption`](../../src/kb_mcp/cli/planned.py). The outcome:
[`Outcome`](../../src/kb_mcp/kernel/records.py), with
[`OutcomeWarning`](../../src/kb_mcp/kernel/records.py), whose counts are each
stage's record, such as
[`FetchCounts`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
[`PrepareCounts`](../../src/kb_mcp/mirror/files.py), which each connector's prepare
extends, with the files that it changed, its
[`Changes`](../../src/kb_mcp/mirror/files.py), and
[`IndexCounts`](../../src/kb_mcp/search/index.py); embed's
[`Filled`](../../src/kb_mcp/search/index.py). The ending:
[`Ending`](../../src/kb_mcp/kernel/names.py) and
[`folded`](../../src/kb_mcp/kernel/names.py),
[`Check`](../../src/kb_mcp/sources/stages.py) and
[`Check.state`](../../src/kb_mcp/sources/stages.py),
[`ExitStatus`](../../src/kb_mcp/kernel/names.py) and
[`MEANINGS`](../../src/kb_mcp/kernel/names.py). The problem:
[`Problem`](../../src/kb_mcp/kernel/records.py).

**Home.** `Invocation`, `Running`, `Level`, `Format`, `ConsoleLines`, `CappedFile`,
`Outcome`, `Counts`, `PrepareCounts`, `AtlassianCounts`, `ChatCounts`, `Changes`,
`Problem`, `OutcomeWarning`, `Ending`, `Check`, `ExitStatus`, `Configuration`, `Unit`,
`Recorded`, `Outcomes`, `Planned`, `Progress`, `Done`, `Ran`, `Row`, `Ended`,
`RunRecord`, `SourcesRefusedError`, `FetchConfiguration`, `FetchCounts`, `Fetching` and
`TooManyFailuresError`.

### store

**Definition.** Durable data that the program owns and keeps between runs, with one
owner of its layout; a store that two runs may write at once has a writers' lock. All
the stores of one deployment lie under one folder, the **data directory**, which the
configuration names. A store is one of six sorts:

- **copy:** what was observed of an origin, lost unless it is observed again, kept for
  each source, though the sources of one origin may share a store: the raw store, which
  Confluence's and Jira's sources share; the work log's copy store, which holds the text
  of each document as last read whole and the time that it was first seen;
- **derived:** rebuilt from its inputs by derivations, recording the fingerprint of
  each: the mirror, the index, the evaluated indexes;
- **memo:** the results of one derivation, each under a cache key, the digest of that
  derivation's fingerprint and its input, costing only recomputation to delete: the
  conversion cache, the vector cache;
- **input:** written by the user alone, never by the program: `aliases.toml`, the golden
  files;
- **credential:** sign-in state, private to the user: the session;
- **journal:** what runs configured, did and measured, kept for people and never derived
  again: each run's configuration and outcomes under `runs/`, read back only to resume
  that run, and the evaluations' results under `eval/results/`, never read back.

A **derivation** is a function that a stage, or an evaluation, applies to stored data:
converting a body to Markdown; cutting a body into sections, words and persons; cutting
chunks; embedding a text. Its **fingerprint** names everything but its input that its
output depends on: either a digest, such as a converter's release and arguments, or an
embedding model's name, weights' digest, dimensions and prefixes with the format in
which the program asks; or a number that the code raises when the derivation changes and
a test pins, such as `WORDS`. An output of another fingerprint is stale: a derived store
derives it again, and a memo never serves it. A store's layout version, such as the
index's `SCHEMA`, is no fingerprint: it says how the store is written, and a store of
another layout is rebuilt whole. Each write of the index is a **build**, known by its
build id: a write token, never a revision of content; a cursor is valid under one build,
and a writer whose index another build replaced since it read it starts again.

Durable data outside the data directory is no store, and in no run's purview: a run's
log file belongs to its run and stays in the log folder, `serve`'s for good and any
other's 30 days, each run removing older ones; the folder that `eval-agents` writes,
which the user names, and its `results.json` belong to the evaluation.

**Composes.** Data flows from copies to derived stores, memos serving the derivations on
the way. The mirror is the boundary past which no connector is known. It is also the one
store served as it is: its files' paths, and its front matter's fields, their types and
their order, are an interface ([the data layout, "Reading the mirror from another
program"](data-layout.md#reading-the-mirror-from-another-program)), so that a change to
them is a served change, made by a plan that says what readers must change. Runs read
and write stores as [the data layout](data-layout.md) lists: the copy stores by fetch;
the mirror by prepare; the index by index (words, persons) and embed (vectors); the
vector cache by embed and `eval`; the evaluated indexes by `eval`, and
the results by `eval`; the inputs by the user alone; the credential
store by `login` and by a fetch whose sign-in is renewed; prepare also reads the mirror
as it was, and the conversion cache.

**In the code.**
[`RawStore`](../../src/kb_mcp/sources/atlassian/fetch/raw_store.py) and
[`StoredSnapshot`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py);
the work log's copy store,
[`CopyStore`](../../src/kb_mcp/sources/worklog/fetch/adapters/copy_store.py), with
[`Copies`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py) and
[`WorklogCopy`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py), under
[`Settings.copies`](../../src/kb_mcp/config/settings.py);
[`Settings.data_dir`](../../src/kb_mcp/config/settings.py),
[`Settings.docs`](../../src/kb_mcp/config/settings.py) and
[`write_changed`](../../src/kb_mcp/mirror/files.py);
[`SqliteIndex`](../../src/kb_mcp/search/reader.py) and
[`SCHEMA`](../../src/kb_mcp/search/index.py);
[`Conversions`](../../src/kb_mcp/mirror/conversions.py) and
[`VectorCache`](../../src/kb_mcp/search/vectors.py); the locks
`raw/.lock`, `copies/<source>/.lock`, `index.sqlite.lock` and `vectors.sqlite.lock`. The
fingerprints are [`WORDS`](../../src/kb_mcp/search/index.py), for sections, words
and persons;
[`Embedded.chunking`](../../src/kb_mcp/search/index.py);
[`Embedded.fingerprint`](../../src/kb_mcp/search/index.py), from
[`ApiEmbedder.fingerprint`](../../src/kb_mcp/search/embedding.py); and pandoc's
converter name, version line and arguments
([`Pandoc.html_converter`](../../src/kb_mcp/mirror/conversions.py),
[`Pandoc.org_converter`](../../src/kb_mcp/mirror/conversions.py)); a conversion
that pandoc cannot give raises [`PandocError`](../../src/kb_mcp/mirror/conversions.py).
The cache keys
are [`vector_key`](../../src/kb_mcp/search/vectors.py) and the conversion
cache's key, each the SHA-256 of a fingerprint, a NUL and the input. A server that lists
no digest of its model leaves the embedding's fingerprint blind to new weights under one
name. The writers' lock refuses a second writer by
[`StoreBusyError`](../../src/kb_mcp/kernel/names.py); the data directory's guard refuses
a place where data could leave the machine as it refuses a setting, by
[`load_settings`](../../src/kb_mcp/config/load.py).

**Home.** `Pandoc`, `PandocError`, `StoreBusyError`, `Embedded` and `Prefixes`.

### service

**Definition.** A server, other than an origin, that a run sends text to, whether drawn
from the stores or from a query: the embedding endpoint, the reranking server and the
telemetry endpoint. Each has a locality rule that every call obeys. The embedding
endpoint is on this machine, or off it over https with the user's consent, given to that
invocation alone (`--allow-remote-embeddings`, never a setting). The reranking server
and the telemetry endpoint are on this machine only, and no option widens their rule.
The embedding endpoint and the reranking server compute on the text that they receive;
the telemetry endpoint keeps what a run records, titles and names of persons among it.
An origin is not a service: its connector only reads it, asking for what it holds under
the source's sign-in, and never sends it the mirror's text. Nor is an agent, the client
that `serve` answers, nor pandoc, a program that prepare runs on this machine.

**Composes.** Of the stages, embed alone calls a service that computes: it sends the
chunks' texts to the embedding endpoint, whose results the vector cache keeps under the
embedding's fingerprint. `serve` sends each query to the embedding endpoint unless it
ranks by words alone and, when reranking is on, sends the query with each first
candidate's text to the reranking server. `eval` does likewise for the
indexes that it evaluates and their golden questions, and `model` and `reranker` send
fixed probes. `eval-agents prepare` and each `eval-agents call` start a `serve` that
does likewise, each under its own invocation's consent. Every run sends the telemetry
endpoint what it records, when one is set. A ranking notes when it went without a
service; a failing service is skipped for a while rather than called on every query.

**In the code.** [`Service`](../../src/kb_mcp/kernel/names.py),
[`EMBEDDINGS`](../../src/kb_mcp/kernel/names.py),
[`RERANKING`](../../src/kb_mcp/kernel/names.py) and
[`TELEMETRY`](../../src/kb_mcp/kernel/names.py);
[`refused_endpoint`](../../src/kb_mcp/kernel/names.py), the services' rules, which
[`local_address`](../../src/kb_mcp/config/settings.py) checks too, for the reranking server
and, by [`telemetry_address`](../../src/kb_mcp/config/settings.py), telemetry;
[`loopback`](../../src/kb_mcp/kernel/names.py) and
[`endpoint_host`](../../src/kb_mcp/kernel/names.py);
the embedding service's endpoint, [`endpoint`](../../src/kb_mcp/search/embedding.py), and
its calls, [`send`](../../src/kb_mcp/search/embedding.py) and
[`ApiEmbedder`](../../src/kb_mcp/search/embedding.py);
[`QUIET_S`](../../src/kb_mcp/search/app/meaning.py), how long a failing service is
skipped; the commands `model` and `reranker`; the telemetry exporter
([the telemetry reference](telemetry/README.md)),
[`exporting`](../../src/kb_mcp/observability/telemetry.py).

**Home.** `Service`, `Exported`, `Embedder`, `ApiEmbedder`, `Endpoint`, `Bounds`, `ModelError`
and `EmbeddingRefusedError`.

## Context vocabulary

Words that hold in one part of the program, each with the core entry that it belongs to.
A word that a core entry defines has no entry of its own.

### account

The Atlassian user, by email and API token or by a saved session, that a
[source](#source) of the Atlassian connectors signs in as. A person's identifier on the
site is a mention's identity (see [person](#person)).

- **In the code.** The settings `site`, `email` and `api_token` of each Atlassian
  source's table, such as `sources.jira.site`;
  [`SignIn`](../../src/kb_mcp/sources/atlassian/fetch/site.py), either way to sign in,
  which a site refuses by
  [`SignInNeededError`](../../src/kb_mcp/sources/atlassian/fetch/site.py).
- **Home.** `SignIn`, `SignInNeededError`, `SiteSetting`, `EmailSetting` and
  `TokenSetting`.

### saved session

One way for an Atlassian [source](#source) to sign in: the cookies of a browser sign-in
by `login`, and its browser profile, kept in the credential [store](#store) under
`<data>/session/<host>/`, one per site, which the sources of one site share; a run
writes the cookies back as the site renews them.

- **In the code.**
  [`SavedSession`](../../src/kb_mcp/sources/atlassian/fetch/site.py),
  [`folder_of`](../../src/kb_mcp/sources/atlassian/fetch/site.py),
  [`read_cookies`](../../src/kb_mcp/sources/atlassian/fetch/site.py)
  and
  [`write_cookies`](../../src/kb_mcp/sources/atlassian/fetch/site.py);
  [`login`](../../src/kb_mcp/sources/atlassian/fetch/site.py), each site signed in to a
  [`SignedIn`](../../src/kb_mcp/sources/atlassian/fetch/site.py), a sign-in not done a
  [`SignInFailedError`](../../src/kb_mcp/sources/atlassian/fetch/site.py).
- **Home.** `SavedSession`, `SignedIn` and `SignInFailedError`.

### API token

The other way for an Atlassian [source](#source) to sign in: the account's email and a
token made on the site, a secret that the environment alone gives to each [run](#run),
and that no store keeps.

- **In the code.**
  [`ApiToken`](../../src/kb_mcp/sources/atlassian/fetch/site.py) and
  [`choose_sign_in`](../../src/kb_mcp/sources/atlassian/fetch/site.py).
- **Home.** `ApiToken`.

### raw store

The copy [store](#store) of the Atlassian connectors, under `<data>/raw/`, which
Confluence's and Jira's sources share: the origin's responses as received, with the
store's own records.

- **In the code.**
  [`RawStore`](../../src/kb_mcp/sources/atlassian/fetch/raw_store.py), one
  source's view of it, which holds the source's name,
  [`StoredSnapshot`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py) and,
  for what its adapter refuses, a [`Problem`](../../src/kb_mcp/kernel/records.py).
- **Home.** `RawStore` and `StoredSnapshot`.

### snapshot

A [document](#document)'s revision as received, kept raw in the raw store, stored whole
or not at all.

- **In the code.**
  [`Snapshot`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py) and
  [`StoredSnapshot`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py);
  [`Representation`](../../src/kb_mcp/sources/atlassian/fetch/apis.py), what the site's
  API gives per document class: its listing, snapshot, probe and whereabouts.
- **Home.** `Snapshot` and `Representation`.

### fetch window

The period that one fetch asks of a [scope](#scope), its start included and its end
excluded, and why the period starts there.

- **In the code.**
  [`FetchWindow`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
  [`fetch_window`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py),
  each scope's in
  [`FetchCounts.windows`](../../src/kb_mcp/sources/atlassian/fetch/__init__.py), and
  [`Period`](../../src/kb_mcp/sources/atlassian/__init__.py).
- **Home.** `Period`, `PeriodError`, `FetchWindow` and `Reason`.

### work log

One [source](#source) of the `worklog` connector: the user's folder of Org files, read
in place and never written, with one scope, whose documents are days, meetings, entries
and transcripts. A transcript's body is cut into turn groups and, where they can be
told from its speech, the user's notes, each under a heading of its own: a **turn** is a
line of speech with the lines of speech after it up to the next turn, naming its
speaker if it has one; a **turn group**, consecutive turns under one heading that names
its first time and its speakers, if any; the **notes**, the user's own lines beside the
speech. What is speech, where a heading may go, the bound of a group and the heading's
form are the [data layout](data-layout.md#the-work-log)'s.

- **In the code.** [`WORKLOG`](../../src/kb_mcp/sources/worklog/declared.py),
  [`OrgFile`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py),
  [`WorklogDocument`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py), and its
  fetch, [`fetch_worklog`](../../src/kb_mcp/sources/worklog/fetch/app/fetching.py), which
  keeps each document in its copy store
  ([`fetched`](../../src/kb_mcp/sources/worklog/fetch/domain/copies.py)), the mirror's
  dates carried over when the store begins
  ([`carried_over`](../../src/kb_mcp/sources/worklog/fetch/app/fetching.py)). A
  transcript's speech is read by
  [`speech`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py), over its
  [`blocks_and_drawers`](../../src/kb_mcp/sources/worklog/fetch/domain/org.py), each
  [`Turn`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py) of it by
  [`turns`](../../src/kb_mcp/sources/worklog/fetch/domain/worklog.py), and its prepare
  heads its turn groups and notes
  ([`headed`](../../src/kb_mcp/sources/worklog/prepare/domain/turn_groups.py)).

### conversation

What people wrote to each other in one place of a messaging system: one [scope](#scope)
of a source of the `chat` connector, whose origin is a **conversation archive**, a folder
that another program writes in one [format](conversation-archive.md) whatever that system
is. The archive cuts a conversation into files, each of one period, and each file is a
[document](#document). A **message** is what one author posted at one moment, known by
its id within its conversation; once deleted, it keeps its time and, where known, its
author. A **message group** is whole consecutive messages of one day under one heading: a
[section](#section). Every line of a message is quoted, so that no text passes for a
heading nor for another person's message.

- **In the code.** [`CHAT`](../../src/kb_mcp/sources/chat/declared.py), whose archive the
  one module that knows its format reads, by
  [`read_conversation`](../../src/kb_mcp/sources/chat/prepare/archive.py);
  [`Conversation`](../../src/kb_mcp/sources/chat/prepare/conversation.py), whose files are
  its [`Conversation.periods`](../../src/kb_mcp/sources/chat/prepare/conversation.py), each
  written as a document's body by
  [`Conversation.body`](../../src/kb_mcp/sources/chat/prepare/conversation.py), in groups
  bounded by [`GROUP`](../../src/kb_mcp/sources/chat/prepare/conversation.py);
  [`Message`](../../src/kb_mcp/sources/chat/prepare/conversation.py) and its
  [`Author`](../../src/kb_mcp/sources/chat/prepare/conversation.py).
- **Home.** `Conversation`, `Message` and `Author`.

### conversion cache

The memo [store](#store) of pandoc's output, under `<data>/conversions.sqlite`, each
conversion under its cache key; prepare reads and fills it.

- **In the code.** [`Conversions`](../../src/kb_mcp/mirror/conversions.py).
- **Home.** `Conversions`.

### index

The derived [store](#store) that the [tools](#tool) read, under `<data>/index.sqlite`:
the documents, their sections and words, the persons and the vectors. Not the
[stage](#stage) `index`, which writes its words and persons.

- **In the code.** [`SqliteIndex`](../../src/kb_mcp/search/reader.py).
- **Home.** `SqliteIndex`, `Reader`, `Writer`, `Put`, `Skipped`, `Held`, `Change`, `Whole`,
  `IndexStatus`, `PersonCounts`, `UnavailableIndexError`, `DamagedIndexError` and
  `DuplicateDocumentError`.

### vector cache

The memo [store](#store) of the embedding derivation, under `<data>/vectors.sqlite`:
each vector under its cache key, from the embedding's fingerprint and the text embedded.

- **In the code.** [`VectorCache`](../../src/kb_mcp/search/vectors.py) and
  [`vector_key`](../../src/kb_mcp/search/vectors.py).
- **Home.** `VectorCache` and `Pruned`.

### golden question

A question that the user writes in a golden file, an input [store](#store), with the
refs of the documents that answer it and of those that help, or with none, for a question
**not held**: one that the mirror holds no answer to. The evaluation scores
[rankings](#ranking) against the questions held.

- **In the code.** [`GoldenQuestion`](../../src/kb_mcp/evaluation/golden.py),
  [`Golden`](../../src/kb_mcp/evaluation/golden.py) and
  [`read_golden`](../../src/kb_mcp/evaluation/golden.py), which gives each a
  [`Question`](../../src/kb_mcp/evaluation/golden.py), its refs resolved to paths.
- **Home.** `GoldenQuestion`, `Golden`, `Question` and `GoldenError`.

### measure

A number about a [ranking](#ranking) or about an answer, for one golden question or for
many on average: how the ranking answers the question, such as MRR@10 or Section@10, or
what the answer costs, such as its tokens and E/kT, the evidence that the answers hold
per thousand of their tokens, a ratio of two sums over the questions that have evidence.
Section@10, compared across the [arms](#evaluation) of models, chunkings and modes,
averages the questions that are aligned: those for which every arm found, within the
cutoff, an expected document that has evidence, not necessarily the same one.
A question's first answer is also said to **warn**, or not, that nothing matches strongly,
whether the question is held or not; a ranking by meaning alone judges none.
An agent's answer is graded alike: found, grounded in its quotes, and its evidence quoted.
An agent **declines** a question not held when, having been answered at least once, it says
that the base does not hold it.

- **In the code.** [`Measures`](../../src/kb_mcp/evaluation/measures.py),
  [`measure`](../../src/kb_mcp/evaluation/measures.py),
  [`Quoted`](../../src/kb_mcp/evaluation/measures.py), whose
  [`Quoted.mean`](../../src/kb_mcp/evaluation/measures.py) sums E/kT,
  [`CUTOFF`](../../src/kb_mcp/evaluation/measures.py), and
  [`grade`](../../src/kb_mcp/evaluation/measures.py), which gives
  [`Graded`](../../src/kb_mcp/evaluation/measures.py).
- **Home.** `Measures`, `Quoted` and `Graded`.

### default rule

The rule that keeps a [setting](#setting)'s value unless a challenger, measured on the
same golden questions, qualifies; one per decision. Its control is the value in use, its
family the values that may replace it. Its arms share every other setting, save the
search mode where a rule weighs a value in several modes, each an arm of its own, as the
embedding model's does. A rule is of one of two kinds. Either it asks a
gain, over a family that it fixes whatever a run measures: a challenger qualifies only
if its mean on the rule's deciding measure is higher than the control's, with a p-value
below 0.05 once multiplied by the family's size. Or it asks no gain, over the values
that the run measured but the control, which no list can name; its bound is then to
spend less than the control. Either way, a challenger qualifies when no group of
questions that the rule guards loses more of MRR@10 than it allows, and when what it
spends stays within the rule's bound. Of those that qualify, the cheapest within the
rule's margin of the best mean is kept, else the control. A verdict names the value
kept, or says why there is none, and changes no setting.

- **In the code.** [`DefaultRule`](../../src/kb_mcp/evaluation/measures.py),
  whose `values`, named or not, give its kind,
  [`Verdict`](../../src/kb_mcp/evaluation/measures.py),
  [`verdict`](../../src/kb_mcp/evaluation/measures.py) and
  [`RULES`](../../src/kb_mcp/evaluation/measures.py).
- **Home.** `DefaultRule` and `Verdict`.

### evaluation

A measurement of what the program serves against golden questions, comparing arms on the
same questions, a setting's values under the [default rules](#default-rule) and the tools
offered to agents by the paired test of their successes, its results kept as ids and
numbers, never a question's text. Its parts: the **arm**, one configuration compared (a
search mode over an evaluated index, an index of another model or chunking, a reranking
depth, or a **surface**, a set of tools offered to an agent); the **evaluated index**,
built apart from the served [index](#index), per model and chunking, from the mirror and
the [vector cache](#vector-cache); the **agent run**, one golden question put to an agent
on one surface, bounded in calls and seconds, known by an id, with its prompt, its calls
logged, its answer, its report and its judgement; the **results**, the numbers that a run
of the evaluation keeps: `eval`'s results files, a journal [store](#store), and
`eval-agents grade`'s `results.json`, in the folder that eval-agents writes.

- **In the code.** [rankings.py](../../src/kb_mcp/evaluation/rankings.py), which runs
  `eval`, by index and by depth, and [agents.py](../../src/kb_mcp/evaluation/agents.py),
  which runs `eval-agents`, over the pure [golden.py](../../src/kb_mcp/evaluation/golden.py)
  and [measures.py](../../src/kb_mcp/evaluation/measures.py).
- **Home.** `Costs`, `IndexMeasures`, `Arm`, `Counted`, `EvaluatedIndex`, `Arms`,
  `EvaluationError`, `Asking`, `AgentRun`, `Expected`, `Runs`, `Logged`, `Called`,
  `ServerError`, `Quote`, `AgentAnswer`, `Harness`, `AgentRunOutcome`, `Results`,
  `Difference`, `GradeVerdict`, `AgentsError`, `IndexesEvaluated`, `DepthsEvaluated` and
  `RunsPrepared`.

### command

A subcommand of `kb-mcp`; each invocation of one is a [run](#run), save `completion`'s.

- **In the code.** [`Command`](../../src/kb_mcp/cli/domain/command.py) and
  [`PROGRAM`](../../src/kb_mcp/kernel/names.py).

### echo

What a [run](#run) writes on stderr before it acts or asks: the resolved settings and
their layers, each source's lines, and the command to copy.

- **In the code.** The module [echo.py](../../src/kb_mcp/cli/domain/echo.py), with
  [`before`](../../src/kb_mcp/cli/domain/echo.py).

### detail

One axis of how a [run](#run)'s result is written, beside its format and level: `short`
or `detailed`. JSON ignores it.

- **In the code.** [`Detail`](../../src/kb_mcp/kernel/names.py) and
  [`DETAILS`](../../src/kb_mcp/kernel/names.py); the option `--detail`.
- **Home.** `Detail`.

### setting

One named value of a [run](#run)'s configuration, as a layer gives it: an option, an
environment variable, the settings file or its default.

A value that a layer gives and the run does not use is **ignored**: a variable of the
program's prefix that names no setting or is empty; a shared variable whose value the
setting refuses; a value that a stronger layer replaces; a value that the command
does not apply or does not read. The echo names each, with its layer and why, never its
value.

- **In the code.** [`Settings`](../../src/kb_mcp/config/settings.py), its tables, such
  as [`JiraTable`](../../src/kb_mcp/sources/atlassian/settings.py), and
  its kinds ([`SettingKind`](../../src/kb_mcp/config/settings.py)),
  [`Loaded`](../../src/kb_mcp/config/settings.py) and
  [`Ignored`](../../src/kb_mcp/config/settings.py), by
  [`load_settings`](../../src/kb_mcp/config/load.py), whose layers
  [`settings_of`](../../src/kb_mcp/config/settings.py) merges; a fetch's options, each an
  [`Option`](../../src/kb_mcp/sources/declaration.py), which may replace a setting for one
  run.
- **Home.** `Settings`, `Sources`, `Logs`, `Telemetry`, `Rerank`, `LocalPath`,
  `SettingKind`, `Loaded`, `Ignored`, `SettingsError`, `Option`, `ConfluenceTable`,
  `JiraTable` and `ChatTable`.

## Mechanics

The types that carry no concept: the base of the records, the strict reader of JSON,
the writer of YAML, the site's GETs, the site's HTML made plain, and how a run tells of
itself.

| Role | Home | Why |
|---|---|---|
| utility | `Record` | the base of every record: built by keyword, checked, frozen |
| utility | `RefusedError` | a value that a record's rule refuses, named by its field, never its value |
| adapter | `Fields` and `RepresentationError` | the strict reader of decoded JSON, and what it refuses |
| adapter | `Request` and `ReadPage` | a GET on the site, and the reader of one page of the listing that it answers |
| adapter | `SiteClient` and `SiteError` | the one port to the site: GETs paced and retried within bounds; and one that did not succeed, named by its status or error class |
| adapter | `Dumper` | the writer of a front matter's YAML: each person and link on one line, times in UTC |
| telemetry | `ObservedTransport` | each request to another program, as a span, a duration and an event |
| telemetry | `Task` and `Display` | a long task's progress, as events, and as bars where a display draws them |
| telemetry | `Bars` and `Remaining` | the bars that Rich draws on a terminal |
| adapter | `LinkTargets` and `RenderContext` | what a body of the site can point to in the mirror, and the one document whose HTML is made plain |
| adapter | `Construct` | a construct: a function that rewrites one element of the site's HTML in place |
| adapter | `MarkupError` | a body of the site that the parser cannot read whole, named without its content |

## Not yet modelled

| Concept | Meaning | Home |
|---|---|---|
| filter | what narrows a search to some documents: a source, a scope, a status, a label, a subtype, a person in a role, a span of dates | `Filters` |

## Kept apart

- `LinkTargets` and `RenderContext`: the one, what every body of a prepare can point to,
  built once; the other, one document whose HTML is made plain, which holds them, as a
  record copies the mappings that it is given.
- `Problem` and `OutcomeWarning`: the one fails its unit; the other changes neither its
  ending nor what it removes.
- `GoldenQuestion` and `Question`: the one is a golden question as its author writes it,
  its refs as given; the other is the same question with its refs resolved to the paths
  of the documents that the index holds.
- `AgentRun` and `Running`: an agent run is one golden question put to an agent, and no
  invocation of the program, though each of its calls through the bridge is one; a
  [run](#run) is an invocation.
- `Expected` and `Question`: the one is a golden question as `runs.json` keeps it, read
  strictly and without its text; the other, a golden question read from a golden file,
  its refs resolved.
- `Asking` and `Runs`: what `prepare` is given besides the questions; what it wrote,
  which each later step of `eval-agents` reads back.
- `Arm` and `IndexMeasures`: a reranking depth's measures over the golden questions; an
  evaluated index's, whose arms are its search modes.
- `Row` and `Recorded`: the one is what a run of sources prints of a source's unit, this
  invocation's outcome by its source; the other, a unit's last entry, which the run's
  record keeps whichever invocation gave it, its counts as JSON, naming that invocation.
- `DefaultRule` and `ask_verdict`: both keep a default unless a challenger qualifies;
  but `ask_verdict` decides a tool, not a setting, on a gain alone, by one paired
  difference of agents' successes, its p-value Holm-adjusted over the three measures
  that it compares, where a default rule weighs a family of a setting's values by its
  guards, its bound and its deciding measure, which it tests for a gain only if it asks
  one.
- `PrepareCounts` and `WorklogPlanned`: what a prepare did, its documents, the
  conversions that it ran and reused and the files that it changed, which each
  connector's counts extend; what a dry run of the work log's prepare would do, which
  opens no conversion cache and so counts no conversion.
- `Joined` and `JoinOutcome`: the join's whole answer, the persons and each row's
  person, which the build writes into the index; what a build reports of its join, how
  many persons and what it left apart, which `index` prints.
- `Matched` and `Chunk`: the chunk that placed a document by meaning, its section and
  its range, as a ranking names it; a chunk as the chunking cuts it, with its document
  and its vector's key, as the index stores it.
- `Embedding` and `Embedded`: what gives an index its vectors, a model, the vector cache
  and the chunking, which a build is given; the model and the chunking that embedded
  an index, as the index records them.
- `IndexCounts` and `IndexStatus`: what one build indexed, joined and changed, which
  `index` and the evaluation's whole build report, `embed` reporting `Filled`; what an
  index holds and when it was built, which `status` serves.
