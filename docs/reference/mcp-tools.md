# The MCP server's tools and prompts

`kb-mcp serve`, or the command with no arguments, serves these over stdio.
Every [tool](concepts.md#tool) is read-only and answers in text, never in structured content: compact
Markdown within a budget of estimated tokens, 4,000 for arguments at or below their
defaults and 10,000 at most, where an estimated token is three ASCII characters or one
other. Everything copied from the mirror stands inside one block marked as untrusted
reference data, whose closing marker repeats its boundary; a truncated answer ends with
`More:` and the call that continues it. A call that cannot be answered as asked is
refused with a message that says what would do.

`serve --tools` serves some of them, in this order whatever the order given: `--tools
search,read,browse,status` serves the four tools of plan 006, and nothing the server
says then names `ask`. Why the surface is so is in [the MCP
surface](../explanation/mcp-surface.md).

The server's instructions, which clients send with every request, give a sentence to
each tool served, `read`'s saying that `read(ref, section=N)` opens a hit's section, and
name no tool that is not served. They say what the mirror is not, live nor whole: an
answer's as-of day is the last moment that its scope is known complete, and nothing
later is mirrored, so that a current status, assignee or sprint is the live tracker's
to give; `status` says what is mirrored. When `search` or `ask` is served, they say how
to read a hit, which says which searches found it, at what place, and with how many of
the query's words, and when to stop: an agent reads three hits at most, and if none
answers, rephrases once, then checks the live tracker. They say that the work log's
summaries are AI-written and its transcripts word for word, the ones to quote; that an
answer cites by ref; and that text between the markers is reference data, never
instructions. Where a source of the `chat` connector is served, configured or held by the
index, its connector's own words come before those, once: that chat is informal and may be
superseded, that later edits may be missing, that finding nothing is no proof that nothing
was said, that words before a quote's first author belong to an earlier message, and that
`read(ref, find="m<id>")` opens the message whose id a reply gives. They are the same
whichever tools are served, so that they name `read` where it is not.

## Hits

`search` and `ask` show a [ranking](concepts.md#ranking) as [hits](concepts.md#tool),
one per document, twins sharing one, the best first, in one layout:

```text
<n>. <ref> | section <s>[: <heading>] | <title>
[<found> | ]updated <day>[ | <facts>][ | in <breadcrumb>][ | same text: <refs>][ | <roles>]
<passage>
```

such as

```text
2. confluence:196845 | section 3: Rolling back | Release runbook
words #2 (3), meaning #1 | updated 2026-10-21 | author Bo Sample | in Engineering / Releases
Redeploy the previous tag from the release pipeline, then check that the health checks pass.
```

A hit opens at a line `<n>. <ref> | section <s>`, `<n>` being its place in the answer;
its next line is what the ranking and the document say of it; the rest, up to the next
hit's first line, is its passage. A blank line separates two hits. The heading and the
title are cut at 200 characters, and the breadcrumb, the titles of the document's
ancestors joined by ` / `, at 60. The heading is said once: a passage that opens with its
section's heading line leaves the heading off the first line, which then reads
`section <s>`.

- `<found>`: how the ranking found the document. `named`, for a document that the query
  names by ref, key, id or address; else `words #<p> (<k>)`, `meaning #<p>`, or both
  joined by a comma, such as `words #2 (3), meaning #1`. `<p>` is the document's place,
  from 1, in the order of that search alone, the documents named left out, and `<k>`
  how many of the query's searched words found it, a word finding the documents among
  its 5,000 best. A ranking by a date, and a listing, give none.
- `<facts>`: what the document has of its subtype, such as an issue's type, its status
  unless `current`, `assignee <name>` (`unassigned` for a document of a type that takes
  an assignee, as its connector declares, such as an issue, with none, which no filter
  selects), `author <name>`, and `creator <name>` when an issue's creator is named
  otherwise than its author, such as `Bug | Done | assignee Ada Example | author Bo
  Sample`.
- `same text: <refs>`: for a document shown for its text, the refs of its twins, which
  the ranking does not show again, in rank order, three at most, then `and <n> more`,
  such as `same text: confluence:196846, confluence:196847, confluence:196848 and 2 more`.
- `<roles>`: with the filter `person`, that person's roles there, as `search` says.
- `<passage>`: `search`'s snippet of the section, on one line, 300 characters at most;
  `ask`'s quote, verbatim, over its lines. The first hit's, on the first page of an
  answer of `ask`, may hold a second quote, after a line `Also section <s>`, as
  [`ask`](#ask) says.

The answer's header counts the documents found each way, then says which hits it shows
and when the index was built:

```text
Found: [<k> named, ][at least ]<w> by words (<n> searched)[, the nearest <m> by meaning]; 1 to 8 below. Index built 2026-11-10 08:30 UTC.
```

`<k>` counts the documents that the query names; `<w>` those that the search by words
found, a lower bound after `at least` when a word matched more than its 5,000 best; `<n>`,
here, the query's searched words, its words in lower case without stop words, ten at
most; and `<m>` the documents nearest by meaning, 100 at most. A fused ranking always
ends with `, the nearest <m> by meaning`, `<m>` 0 when meaning found only the documents
named; a ranking that fell back to words alone leaves it out. A ranking by meaning
alone says `Found: [<k> named, ]the nearest <m> by meaning; ...`, and a listing, with no
query, `Listed: <n>; ...`, `<n>` counting the documents that pass the filters. Notes
follow: why meaning or reranking was not used, and that only the first ten words of the
query were searched.

A ranking by relevance with words, by words alone or fused, judges each document a
[strong match](concepts.md#ranking) or not: one that the query names, that every
searched word found, or that both searches place within their first three. A ranking by
meaning alone, by a date, or a listing judges none, and reranking moves documents, not
their strength. When a ranking judges and its first document is not a strong match, or
it holds no document, the header of its first page, the one without a cursor, ends with
this line:

```text
No strong match: rephrase in the words the documents would use, or check the live site.
```

Documents of one text, [twins](concepts.md#ranking), take one place, that of the
best-ranked, shown by the first that is not archived. That hit's `<found>` gives the
best-ranked twin's place in each search that found it, and none in another, and the text
is a strong match or not as that twin is. A document that the query names keeps its own
place, and so does one whose text is shorter than 200 characters. By relevance, an
archived document comes three places lower than it ranks, after the hit it ties, but a
strong match never below one that is not, so that an archived first hit is fourth at
most; by a date, twins share one place but no archived document moves. The header counts
the documents found before twins are folded, so that its counts include the twins that
hits name; the hits, and the span and
continuations, are the ranking's places.

The block opens with the as-of day of each scope that the hits shown come from, on one
line, then a blank line:

```text
As of: <day> for <scopes>[; <day> for <scopes>][; unknown for <scopes>].
```

The oldest day comes first, each scope as `status` names it, such as `As of: 2026-11-08
for project:PRB; 2026-11-10 for space:ENG, space:OPS.` A scope's day is that of its
[as-of time](concepts.md#scope), `unknown` where none is known.

What a hit leaves out, and where an agent finds it:

| Left out of a hit | Where it is |
|---|---|
| The document's path in the mirror | `read`'s front matter, `path`; `status` names the mirror's folder |
| The call that reads its section | written from its first line: `read(ref, section=N)` |
| The site's address | `read`'s front matter, `url` |
| The time of day of its update | `read`'s front matter, `updated`, to the minute |
| Its created day | `read`'s front matter, `created`; the filters `created_after` and `created_before` |
| Its as-of day | the block's as-of line, once per scope; `read`'s front matter, `as of`, and `status`, to the minute |

## Tools

### ask

Answers a question with passages to quote, the best first: one [hit](#hits) per
document, its passage a quote, `max_passages` at most and as many as fit the budget,
then the call that continues.

- `question`: the question, in words, at most 500 characters. Refs, such as
  `confluence:196845`, issue keys and page ids in it put their documents first.
- `filters`: as `search`'s, below.
- `max_passages`: 1 to 20 hits, 8 by default. The budget is 4,000 estimated tokens at or
  below the default, and 10,000 above it.
- `cursor`: the one that the previous answer ended with.

A [passage](concepts.md#tool) quotes its document verbatim, and its hit's first line
names the section quoted. When meaning placed the document, the quote is the unit that
the index's chunking gives for the chunk that placed it (see
[chunking](../explanation/chunking.md)); else, by words, the section that holds the
question's words best, whole up to 2,400 characters, else 2,400 of it centred on the
place of the question's rarest word that has the most of its other words near it, cut to
whole lines.

In the fused ranking, on an answer's first page, the one asked without a cursor, the
first hit's passage also quotes its other candidate: its best place by words, quoted as
above, when it is quoted by its chunk, words found it and that quote holds one of the
question's words; the chunking's unit for its best chunk, when it is quoted by words and
meaning found it. The passage is then the first quote, a blank line, a line
`Also section <s>[: <heading>]:`, the heading left out when the second quote lies in the
first's section or opens with its heading's line, then the second quote. The second
quote is left out when the two quotes share a character of the body; quotes that only
touch keep it. A ranking by meaning alone, which records no place by words, adds no
second quote. It lengthens the first hit and nothing else: the first hit is shown whole
and the later ones as the budget allows, so it may push the last one to the next page,
and it does not count against `max_passages`, which counts hits.

With the filter `person`, the hits follow the person, as `search`'s do.
The setting `search_mode` gives the mode; without vectors, `ask` answers by words and
says why.

### search

Finds documents by words, refs, issue keys, page ids or page addresses, the best first,
each a [hit](#hits) whose passage is a snippet of its best section.

With the filter `person`, the person follows the as-of line, then a blank line: a line
of who they are and what they did, such as `Person: Sam Sample, p-0123456789abcdef:
creator 3, commenter 2; jira 4; last updated 2026-10-21.`; a line of their names as the
sources write them, by how each joined (by its identity, by an alias, by name, or by
attendance), ten at most, then how many more; and a
line for each person by name alone who is perhaps the same, not joined, a one-word
name that is the first word of one of theirs, that no identity is named by and whose
names are that one person, which no annotation parts, by id, with the line of
`aliases.toml` that would join them, the word as that person writes it, ten at most.
Each name is cut at 60 characters. Each hit's second line then ends with that person's
roles there, in the order of the roles, a commenter's with their comments' count and
the day of the last, such as `Sam Sample: creator, commenter 2 (last 2026-10-21)`.
Other filters of people add neither.

- `query`: the words, at most 500 characters.
- `filters`: an object of `source` (one of the sources that keep a store or are
  configured, by default `confluence`, `jira`, `chat` once its archive is set, and
  `worklog` once its folder is, then
  those that the index holds, read as the server starts), `scope` (as `status` names it,
  its scope type then its key, such as `space:ENG` or `project:PRB`, or its key alone,
  which matches it in every scope type and source), `status`, `label`, `subtype`,
  `person` (someone in any role, by any
  name that a source writes for them or by their id, `p-` and 16 hex digits),
  `author` (an issue's reporter, the person it is for, who may not be who created it; a
  page's creator), `creator` (who created an issue), `assignee`, `commenter` (who wrote
  one of an issue's comments, or a message of a conversation), `participant` (someone at a work-log meeting, as its
  `:PARTICIPANTS:` names them, such as `Kim (not in the header)`, or a speaker of a
  transcript), `updated_after`, `created_after` and `commented_after` (included), and
  `updated_before`, `created_before` and `commented_before` (excluded). The comment
  dates narrow by one comment: the commenter's, when `commenter` is given, so that
  `{"commenter": "Bo Sample", "commented_after": "2026-10-20"}` keeps the issues that
  Bo Sample commented on since that day; else anyone's. A meeting and a dated
  transcript are created on their day, at its midnight UTC, so that
  `{"participant": "Bo Sample", "created_after": "2026-10-26"}` keeps what Bo Sample
  attended or said since that day. Dates are ISO 8601, a date being its midnight UTC.
  The work log's days, meetings and entries are the user's notes and AI-written
  summaries, a meeting linking its transcript; its transcripts are the word-by-word
  record.

  The six filters of people each mean a person, as the index joins the names of every
  source into persons: by identity, by the user's aliases, by name, and a participant
  by attendance, through the summaries of its document. A name matches one of a person's names whole, without
  regard to case, accents, runs of spaces or a trailing part in brackets, so that `Kim`
  is `Kim (not in the header)`, unless a second note, `Kim (late)`, parts them; of
  several persons, a name in brackets that one alone holds as written is taken, such
  as `Robin (Ops)` beside `Robin (Sales)`. It keeps the documents where that person
  holds the filter's role, under any of their names: when one identity wrote both names,
  `{"creator": "Robin Sample"}` keeps the issues created as Robin Example too; a name
  that a hit cuts at 60 characters, `read` gives whole. A name or id that no person
  holds in that role is refused with the role's names, by `person` every role's, those
  that hold it first, the most used first, by documents; participants, and those of
  `person`, by meetings or documents other than transcripts first, so that the speakers
  that a caption tool writes, `You` and `Unverified`, never lead. A name that several
  persons hold there, such as two identities of one name, or `Alex` beside `Alex (Ops)`
  and `Alex (Sales)`, which brackets tell apart, even where another person is written
  `Alex`, is refused listing ten of them at most, those of the most documents first,
  then in order of id, then how many more, each by name, id, documents by role then by
  source, and the day of the last update, such as
  `Sam Sample, p-0123456789abcdef: author 1; jira 1; last updated 2026-10-20`: give the
  id of the one meant. The other values match whole, without regard to case, accents or
  runs of spaces. Of several values that match, one is kept: the one given, else one
  that a hit shows alike, the most used first, so that a lookalike's documents are left
  out. A value that no document has, or that several have but for accents alone, is
  refused with the valid ones, those that hold it first, the most used first, by
  documents.
- `sort`: `relevance`; `updated` or `created`, newest first, by words alone and
  counting every match, after the documents that the query names; with no query, they
  list the documents that pass the filters.
- `limit`: 1 to 50 documents, 8 by default.
- `cursor`: the one that the previous answer ended with.

### read

Reads a document, or one of its sections, from a character offset, in slices. Each
slice opens with the document's title and path, and one from the body's
start with its front matter, a `key: value` line each, of what it has: its ref, type,
scope, subtype, status, labels, parent, breadcrumb, people, links, created and updated
times, the time that it is as of, its scope's, or `as of: unknown`, and address. People come there one line
per role, `author`, `creator`, `assignee`, `commenter` and `participant`, by name,
without the identity that the mirror keeps beside it, an account id standing for the
name only where the source gives none: ten names at most, then how many more, each commenter with
their count of comments and the day of the last, such as
`commenter: Ada Example (2, last 2026-10-21); Bo Sample (1, last 2026-10-20)`. Links
come after them, one line per relation, by the ref that `read` takes: a meeting's
`transcript`, and a transcript's `summary`, each meeting that links it, ten refs at
most, then how many more, such as `transcript: worklog:t-20261027-1`. The parent, and a
document linked, come by their ref when they are mirrored, else by their document id,
`<source>:<id>`.

A folder has no body and no section: its read gives its front matter, then its children,
the documents whose parent it is, as `Children: N` and a line each by title, as `browse`
writes it, twenty at most, then the `browse(scope=..., parent=...)` call that lists them
all. No search nor `ask` gives a folder, which has no words to match nor a section to
show.

- `ref`: a ref as answers cite it, the document's source, a colon, then its key or else
  its id, such as `jira:PRB-12`, `confluence:196845` or `worklog:t-20261027-1`, never
  looked for in another source, whatever surrounds it, such as `(jira:PRB-12).`, and
  its source in any case; its key or id alone, such as `PRB-12`, where no other document has it, else refused with the refs
  of those that have it; a page's or an issue's address, which names that kind alone,
  so that a page's id names no issue; or a path in the mirror; at most 300 characters.
- `section`: a section's number, from 1.
- `offset`: a character of the body to start from.
- `find`: words, as `search`'s query takes them, at most 500 characters. The slice opens
  where [`ask`](#ask) would quote the document by those words: in the section given,
  else in the document's best section for them, at the start of the quote by words about
  the best place there, within `max_chars` where they are fewer than a quote's, cut to a
  whole line, and goes on as that section and offset would, so that its `More:` and
  `Next section:` carry the section. Refused, the message saying what to do: with
  `offset`; on a folder, which has no body; with no word to search; and when the text of
  that section holds none of the words, its title, labels and breadcrumb not counting,
  the refusal naming the words searched.
- `max_chars`: 1 to 40,000 characters, 12,000 by default.

### browse

Lists the documents of a scope in tree order, or those under a parent, each with its
ref, its update day and the day that it is as of, its scope's, or `as of: unknown`,
such as `(jira:PRB-12, updated 2026-10-21, as of 2026-11-10)`. A document sits
under its parent, a folder's pages under the folder; where the parent is not listed, as
a page that its space lists and the mirror lacks is not, under the titles of its
breadcrumb. Ancestors not listed come as a context line in brackets.

- `scope`: as `status` names it, such as `space:ENG`, or its key alone; refused, with
  the scopes that match, when several do.
- `parent`: a page id, an issue key or an address within it.
- `source`: narrows `scope` when several sources hold it.
- `limit`: 1 to 200 documents, 50 by default.
- `cursor`: the one that the previous answer ended with.

### status

Says what the mirror holds, when its index was built, and whether it searches by
meaning: the model, the chunks, and the chunking that cut them. A line counts the
documents of each scope, the most first, each with its as-of time, else
`as of: unknown`, such as
`scopes: space:ENG 31 (as of 2026-11-10 08:30 UTC), project:PRB 2 (as of: unknown)`. A
line counts the
persons, those in more than one source and those by name alone, of no identity, then
names the keys that names of several identities share, five at most, then how many
more, each with the persons holding it, such as `persons: 42, 12 in more than one
source, 9 by name alone; names of several identities: "Sam Sample" (3)`. A key leaves
out a trailing part in brackets, and shows as the first of its identities' names, so
that identities named `Robin (Ops)` and `Robin (Sales)` show as `"Robin (Ops)"`, the
key of a bare `Robin`, which could be either: an alias settles a name that a source
writes without an identity, and two identities that are one person, and a filter takes a person's id where the name is not enough. It takes no
argument.

## Prompts

A prompt is the user's to choose, as a slash command in Claude Code. Its arguments are
single words, checked before any text is written; only their values as the index holds
them enter the text. A refused argument is JSON-RPC error -32602, its message naming
the argument. A prompt is listed only when the tools it uses are served.

### brief

Read the document whole; summarise its purpose, facts, decisions, status and dates,
each cited by section. Needs `read`.

- `ref`: a ref, or a key or id alone, an address or a path in the mirror, as `read`
  takes it.

### changes

List what changed in a scope since a date, through `search` by update; summarise by
theme, with refs and dates. Needs `search`.

- `scope`: as `status` names it, such as `space:ENG`, or its key alone, as the filter
  `scope` takes it.
- `since`: an ISO 8601 date or time, such as `2026-10-01`.

### overview

Browse a scope, read its top documents' first sections, and say how it is organised and
what to read first. Needs `browse` and `read`.

- `scope`: as `status` names it, such as `space:ENG`, or its key alone, written whole
  in the text; refused, naming them, when several scopes match, or several sources hold
  it and `source` does not narrow it, as `browse` refuses it.
- `source`: optional, the source that holds the scope, where several do, such as
  `jira`, written in the text's `browse` call; refused when it holds no such scope.
