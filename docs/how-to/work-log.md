# Add the work log

Your work log, a folder of org files, is written as Markdown beside Confluence and Jira,
under `<data>/docs/worklog/`, indexed with them, and served to agents. It is read in
place, never written, and never through git: its folder may be a git repository or
under a synchronised folder, as the data directory may not be. `fetch` reads it whole
into its copy store, `<data>/copies/worklog/`, and `prepare` writes the mirror from that
store alone.

## 1. Point to the folder

```toml
[sources.worklog]
path = "~/todo"   # absolute or under ~
archives = true   # false leaves out todo.org_archive, the archive/ folders and ARCHIVE subtrees
```

Or by variable: `KB_MCP_SOURCES__WORKLOG__PATH` and
`KB_MCP_SOURCES__WORKLOG__ARCHIVES`. Check it with:

```bash
kb-mcp check
```

## 2. What is read

- `todo.org` and `todo.org_archive`: the journal's **days** and **meetings**, below;
  every other top-level heading, with everything below it, is an **entry**.
- Every `*.org` file under `transcripts/` and `meetings/`, at any depth, is a
  **transcript**: the word-by-word record. `meetings/` is where a meeting's file, which
  its `:MEETING:` property links, is kept, such as `meetings/2026-10-27 Tue/1.org`.
- HTML transcripts are counted, not read.
- Names beginning with `.` or `#`, or ending in `~`, are passed over: hidden files, and
  Emacs's lock, autosave and backup files. A link is followed only inside the folder.
- A file over 32 MiB, a link out of the folder, or a file that is not UTF-8 is named by
  its path, never by its content, in a warning, `worklog.problem`, that says what it
  held back, at each run until it is fixed, and `fetch` exits 1. The fetch finds no
  document gone, nor takes what the file builds: for `todo.org` or its archive, every
  document; for a transcript, its own, whose last copy stays, in the store and so in the
  mirror, while its meeting is taken and links it as before. Past 20,000 transcripts in
  the two folders, the first in path order are read and the rest are a problem, which
  holds back those files alone: a meeting that links one is written without the link.
  Count them before a first run, with `find transcripts meetings -name '*.org' | wc -l`
  in the folder.

Keywords are those `todo.org` declares, as org reads them: put the line that your Emacs
configuration holds in the file, such as `#+TODO: TODO WAITING | DONE`, else only `TODO`
and `DONE` are known, and another keyword stays in the title. `COMMENT` and `noexport`
subtrees are prepared too: they are your notes.

### The journal: days and meetings

The journal is found by its shape, whatever its title ("Entries", "Daily notes"): a
top-level heading with a day among its children.

```org
* Entries
** <2026-10-27 Tue>
A note of the day.
*** Payments stand-up
:PROPERTIES:
:MEETING: [[./meetings/2026-10-27 Tue/1.org]]
:PARTICIPANTS: Alex Example, Sam Sample, Kim (not in the header)
:END:
**** Summary
**** Details
**** Actions
***** TODO Send the rollback figures
** From <2026-10-05 Mon> to <2026-10-09 Fri> (summary)
```

- A **day** is a heading at level 1, or 2 below the journal, whose title is one active
  timestamp of a date alone: `<2026-10-27 Tue>`, not `<2026-10-27 Tue 10:00>` nor
  `[2026-10-27 Tue]`. It holds its own lines and its other children, such as a note or
  a task, then a section *Meetings* that lists each of its meetings by title, so that a
  meeting's title finds its day too, without scoring there as a heading.
- A **meeting** is a child of a day with `:MEETING:` or `:PARTICIPANTS:` in its drawer.
  It holds its subtree whole, its sections Summary, Details and Actions kept as
  headings, which search cuts at and `read` opens by number.
- The journal's other children, such as the range of days above, are entries; its own
  lines above its first child make one only when they hold text besides its planning
  line and property drawer.
- Any other top-level heading with a child titled by a date alone is a journal too: that
  child joins the day of its date, after the other parts of that day, under its own
  heading line, and the heading's title is lost, in neither the day's text nor its
  breadcrumb, which are its first part's. Give such notes a title of words, such as
  `** Sync of <2026-10-13 Tue>`, to keep them in their heading's entry.
- `:PARTICIPANTS:` names the meeting's people, separated by commas outside brackets,
  each kept as written, annotation included. `:MEETING:` links its transcript, as org
  writes a link to a file (`[[./path]]`, `[[file:path][text]]` or a path alone), from
  the folder of the org file that holds the meeting. Org rewrites no link when you
  move a file, so a link to a file under `transcripts/` or `meetings/` that moved, as
  under `archive/`, reaches it by the id that its path gives, which the move kept. A
  `:TRANSCRIPT:` URL is no link here.
- A transcript's people are its speakers: each line such as
  `[09:31] Alex Example: Morning.`, the time optional and dating nothing, read inside
  the file's `#+begin_quote` blocks when it has any, so that your notes outside them
  name nobody; else on every line, where a line of prose such as `Decision: we wait`
  reads as a speaker too.
- Archiving keeps all this: org writes a day archived at level 1 of `todo.org_archive`,
  and a meeting or a task archived alone with `:ARCHIVE_OLPATH:` naming its day, which
  it joins again, or its meeting. Every part of one date, `todo.org` first, makes one
  day. A task archived from one of two meetings of one day and title stays in the day,
  as its path names both alike.

## 3. Keep each document in its file

An entry's title is its heading without keyword, priority, tags and statistics cookies
(`[1/3]`). Its id, and so its file, come from its `:ID:` property; else from its title
and `:CREATED:`; else from its title alone, the second of a title numbered `-2`. Closing,
retagging, ticking or archiving an entry keeps its file; renaming one keeps it only with
an `:ID:` (`M-x org-id-get-create` adds one). Two entries of one title and neither
property may swap files when reordered.

A day's id is `d-` and its date, `d-20261027`. A meeting's is `m-`, its day's date and
its title's slug, `m-20261027-payments-stand-up`; a second meeting of one day and slug
takes `--2`, a third `--3`, in the order in which they are read, `todo.org` first, then
the archive in the order org appended to it, never by a time or a transcript: two
dashes, which no slug holds, so that `Stand-up 2`, `stand-up-2`, keeps its id beside
two `Stand-up`. Archiving a day or a meeting keeps its id, but for two meetings of one
day and one slug, such as two of one title, or `Réunion d'équipe` and
`Reunion d'equipe`: they swap ids whenever that order changes, with transcripts or
without. So reordering them, archiving the first alone, or the second alone and its
day later, swaps them, each time; linking a transcript swaps nothing. A title of
another slug avoids it. Renaming a meeting gives it a new id.

A transcript's id is the day that begins its folder's name (or its own) and its name:
`transcripts/current/2026-10-20 Tue/1.org` is `t-20261020-1`, kept when the file moves
under `transcripts/archive/`. A name holding other characters than ASCII letters,
digits, `_` and `-` takes its slug, as a file name does: `notes on x.org` of 21 October
is `t-20261021-notes-on-x`. A file under `meetings/` takes `meeting-` before its name,
so that `meetings/2026-10-27 Tue/1.org` is `t-20261027-meeting-1`. A name is a label
alone, a number or words: `meetings/2026-10-27 Tue/Vendor call.org` is
`t-20261027-meeting-vendor-call`, and no order or time is read from it. A file without
a day takes a digest of its name. Of two files of one id, such as a copy and its
original, or two `notes.org` in two folders, the file whose folder comes first by name
keeps it, then whose own name does, then the first in path order, read or not, and a
warning names both; while the first is not read, a link to the id reaches the copy that
the id last named, which may be the other file's. So
archiving one, with its folder, never hands its id to the other, unless the two folders
have one name, as a copy's may.

## 4. Add it

```bash
kb-mcp fetch worklog
kb-mcp prepare worklog
kb-mcp index
```

`fetch` reads the folder whole and keeps each document's text and what its front matter
says in the copy store; `prepare` converts from there, and needs no folder. A folder not
there, such as one not mounted yet, fails the work log's unit of `fetch`, by its setting,
exit 1, and the other sources are fetched all the same. The files go
to `<data>/docs/worklog/`: `entries/` and `transcripts/` as `<id>-<title>.md`, `days/`
and `meetings/` as `<id>.md`. Each holds the usual front
matter: the heading's keyword as its `status` (else `current`), its tags and those of
the headings above it, the file's `#+FILETAGS` and `ARCHIVE` as `labels`, its file and
the titles above it, or a transcript's folders, as `breadcrumb`. A meeting's
participants and a transcript's speakers are its `people`, and each names the other in
`links`:

```yaml
people:
- {role: participant, name: Alex Example}
- {role: participant, name: Sam Sample}
- {role: participant, name: Kim (not in the header)}
links:
- {relation: transcript, ref: t-20261027-meeting-1}
```

The transcript's file has `{relation: summary, ref: m-20261027-payments-stand-up}`.

A transcript's file is cut into sections, which search finds and `read` opens by number.
Before each group of consecutive turns, of about 900 characters, a turn longer alone
being a group alone, goes a heading that names its first time and its speakers, such as
`## Transcript 09:31: Alex Example, Sam Sample`, or `## Transcript: Alex, Sam` for
turns without times, or `## Transcript` for a capture without speakers; before your
notes outside the `#+begin_quote` blocks, `## Notes`. Under one of your own headings,
those added go one level below it, and your notes take none. A transcript without quote
blocks is grouped all the same, its notes among its turns, with no `Notes` heading. The
headings are prepare's alone: your org file is never written, and its revision, the
digest of what fetch kept, does not change.

Dates, as `created` and `updated`:

- An entry: its earliest and latest timestamps (a timestamp after the file's last change
  is a plan, and does not count).
- A day, a meeting, and a transcript whose folder's name or its own begins with a date:
  their day, at its midnight UTC, whatever their lines hold. The work log gives the day
  a meeting was held, never its time, so a turn's time, such as `[09:31]`, and a
  timestamp of the day date nothing. `read` and search show such a date as
  `2026-10-27 00:00 UTC`, which stands for the day. A meeting copied with its link to
  another day's transcript, as a recurring meeting may be, keeps the link and its own
  day, and that transcript names both meetings.
- A transcript without a day, such as `transcripts/misc/a.org`: as an entry.

A document whose text did not change keeps its dates in the store, so an edit to one
entry moves no other. A day's, a meeting's and a dated transcript's dates and links are
found afresh at each fetch: a transcript saved later links its meeting without
converting it again. pandoc converts each document, and `<data>/conversions.sqlite`
keeps each conversion by its input, so that a prepare converts only the texts that
changed; a transcript's lines stay apart.

Deleting `<data>/docs/worklog/` costs nothing once a fetch has read the work log without
a problem since the upgrade: the next `prepare` writes the same files from the store,
converting nothing. Before, the file of a document that no read has taken yet, below, is
in no store: deleting the mirror loses it, and the others' links to it, until its org
file reads. Deleting `<data>/copies/worklog/` costs one read: the next `fetch` reads the
folder whole and takes the dates from the mirror again, as below. A `prepare` that finds
no copy store fails the work log's unit, exit 1, naming `kb-mcp fetch worklog`, and
prepares the other sources.

### After an upgrade from a version without the copy store

Run `fetch` before `prepare`. The first `fetch` of the work log on a data directory
without its copy store first takes, from each of its files of the mirror, its
document's dates, `created` and `updated`, and keeps them in the store before it reads
the folder, with the as-of time that `<data>/docs/worklog/_source.json` holds, so that a
fetch that meets a problem leaves the time served as it was. A document without a day
keeps both dates, as the text that this fetch reads, so that an entry without a
timestamp, whose dates the file of the mirror alone held, keeps them, and no document is
dated afresh by its org file's time. One edited since the former version last prepared
keeps them too, until its text changes again. A file of the mirror that does not read is
a problem by its path, and the fetch ends failed, exit 1: what it holds is lost, a
document's dates taken afresh from its org file, and the next fetch, its store begun,
does not meet it again. Until a fetch reads the work log without a problem, `prepare`
removes no file but the old one of a document retitled, so that the file of a document
that the first fetch could not read stays where that fetch found it.

`index` then brings the index of the mirror's words up to the mirror, without a model,
reading only the files that changed. For search by meaning, `kb-mcp embed`, after it,
gives the index's chunks their vectors, which needs the embedding model, served by
Ollama on this machine or any other OpenAI-compatible API
([embeddings](embeddings.md)): without it, `embed` exits 1 and the index in place stays.
Its first run embeds the whole mirror.

## 5. What a change does at the next fetch and prepare

- An entry edited, closed, retagged, ticked or archived keeps its id and its file. The
  file is written again only when what the entry says changed, its text above all, whose
  digest is its revision; an edit to one entry leaves every other entry's file, dates
  included, as it was. An entry renamed without an `:ID:` takes a new id: its old file
  goes and a new one is written.
- A day or a meeting archived keeps its id and its file, but for the swaps of two
  meetings of one slug above. A meeting renamed takes a new id, as an entry without
  `:ID:` does.
- A transcript added or removed changes the link of the meeting whose `:MEETING:`
  names it, whose file is written again without a conversion; one moved
  under `archive/`, its id kept, changes neither.
- A `:MEETING:` that links no transcript found, through `..`, absolute, of another
  type, or to a file not found, such as one outside `transcripts/` and `meetings/`, or
  one there whose id no transcript found has, leaves its meeting without a link. The run
  warns once, `worklog.unlinked`, with how many and the first: the file that its link
  names when it is in brackets or begins `file:` or `./`, else the meeting's id, a path
  alone included, since any text, a meeting room's URL among them, reads as one; never
  the link itself ([fetch's telemetry](../reference/telemetry/fetch.md)). It goes on: the
  warning holds no removal back.
- A document removed leaves the store at the next fetch that reads the work log without
  a problem, and its file goes at the next prepare. A fetch that met a problem, a file
  not read, finds no document gone, and the warning says why at each run: so, meanwhile,
  a meeting renamed, or an entry renamed without `:ID:`, is found under its old id and
  its new, and one deleted stays, its file still naming the transcript or the meetings
  that no longer name it back. A prepare whose conversion failed removes no file but the
  old one of a document retitled, until a prepare converts it, and only when that file's
  name could be no other document's: the second of two entries of one title keeps its
  old file beside its new one while the first fails. The document whose conversion
  failed keeps its file and its links, and the others' links to it; one retitled in that
  run keeps its old file, which the others link again once its new file is written. A
  document not read before it has a copy, or whose conversion fails before it has a
  file, is named in no other's `links` until a run reads and converts it, unless another
  document's old file lies at its place, as when two names are alike.
- A file not read also holds back the files that it builds, which stay as they were: for
  `todo.org` or its archive, every file; for a transcript, its own; for a folder that
  cannot be listed, the transcripts under it, but one whose id a file elsewhere takes,
  whose copy then replaces it. The others are written as usual. A meeting that links a
  transcript not read names it, whose last copy names the meeting back; a link added or
  removed meanwhile is written on the meeting alone until a run reads the transcript.
- `archives = false` removes, at the next fetch and prepare, the files of what the
  archive file holds, of `transcripts/archive/` and `meetings/archive/`, and of the
  headings tagged `ARCHIVE`; a meeting that links an archived transcript then links
  nothing, and is counted in the warning.
- Search: `index` reads each file whose bytes changed and leaves out each file gone, so
  a document's old text, its chunks with it, leaves search, and a document removed
  leaves search; until `embed`, an edited document is found by its words alone. Each
  chunk's vector is kept in `<data>/vectors.sqlite` by its model and its text, so
  `embed` embeds again only the chunks whose text changed, then prunes the vectors of
  text no longer in the mirror, unless an evaluation's index reads them.

## 6. Search it

Once `index` has run, a server started afterwards, or already running, finds the work
log from its next call on. `search` and `ask` narrow to it with
`filters={"source": "worklog"}`; each hit's ref is the document's id, `e-…` for an
entry, `d-…` for a day, `m-…` for a meeting and `t-…` for a transcript, which `read`
opens. `read` of a meeting names its participants and its transcript, such as
`transcript: t-20261027-meeting-1`, and of a transcript each meeting that links it, as
`summary:`, so that an agent goes from a summary to its record in one call.

`filters={"participant": "Sam Sample"}` keeps the meetings that name Sam Sample and the
transcripts in which Sam Sample speaks, under any name that joins them, such as `Sam` in
the transcript of Sam Sample's meeting ([below](#7-join-a-speaker-to-a-colleague)); the
name matches whole, in any case, and `Kim` matches `Kim (not in the header)`. With
`"created_after": "2026-10-26"` beside it, those since that day. A name that no
document holds is refused with the valid ones, those that the most meetings name first
([the tools](../reference/mcp-tools.md)). `filters={"person": "Sam Sample"}` keeps
Sam Sample's documents in every role, their issues and pages among them.

The server tells agents what each type is: days, meetings and entries are your notes and
the summaries an AI wrote, a meeting linking its transcript; transcripts are the
word-by-word record, which they should prefer when quoting and check a summary against.
Its text comes to them as untrusted reference data, as a page's does. `browse` lists
spaces and projects, not the work log:
`search(sort="updated", filters={"source": "worklog"})` lists its entries by their last
change, but its days, meetings and dated transcripts by their day, so that an edit to
an old meeting does not surface there and a day written ahead sorts first; one day's
documents tie, and come by path.

## 7. Join a speaker to a colleague

Each `index` that writes the index joins the names of every source into persons, so
that one colleague is one person to an agent:

- a Jira or Confluence identity, its account id, under each name that the site gave it;
- a name written in a meeting's `:PARTICIPANTS:` or by a transcript's speaker, joined to
  the one identity of that name, or else to the same name elsewhere in the work log,
  whatever its case, accents, spaces or trailing part in brackets:
  `Kim (not in the header)` is `Kim`, but `Alex (Ops)` and `Alex (Sales)`, which the
  brackets tell apart, stay two, as do two notes of one name, `Kim (not in the header)`
  and `Kim (late)`, which the build warns of;
- a speaker of one word, such as `Sam`, joined to the one participant whose name's
  first word it is, whole, `Sam Sample` but not `Samuel Sample`, among the meetings
  that link its transcript.

The rest stays apart: a first name in a transcript that no meeting links, a nickname,
`You` as the caption tool writes you, and two identities of one name. A name that could
be two people, such as a meeting's `Sam Sample` when two identities have that name, or a
speaker `Sam` whose meeting names `Sam Sample` when an identity is named `Sam`, is
joined to neither, but to the same name alone. To see what stays apart:

- `index` warns, at each write, of each name that could be several people,
  `index.person_ambiguous`, and of each alias that changes nothing,
  `index.alias_unused` ([index's telemetry](../reference/telemetry/index.md));
- the server's `status` counts the persons, those in more than one source and those by
  name alone, and lists the names of several identities;
- `search` with `filters={"person": "Sam Sample"}` opens with Sam Sample's names, how
  each joined, and each one-word name alone that is perhaps the same person, with the
  line that would join it.

Then write `aliases.toml` in the data directory,
`~/kb-mcp/aliases.toml` by default: a line per name as a source writes
it, or per identity as the front matter writes it, then the person it means, by a name,
an identity, or the id that an answer gives where a name is several people's:

```toml
"Sam" = "Sam Sample"
"You" = "Robin Example"
"Alex" = "p-0123456789abcdef"
"Kim" = "Kim"
"atlassian:acct-0003" = "atlassian:acct-0002"
```

An alias takes effect by `index`, whichever mode you search in: with the alias file
changed and no file of the mirror, it writes a new build, every document copied with
its vectors and the names joined again, and the next `embed` has nothing to write.
`embed` never reads the file.

```bash
kb-mcp index
```

- An alias of a name joins names without an identity alone: an identity's names are
  the site's. An alias of an identity, quoted for its colon, joins that identity's
  documents to the person it names, which keeps its id: two Jira identities of one
  colleague, the last line above, become one person.
- It joins its name anywhere but a transcript's speaker whom its meeting's
  participants give someone else: to change that, change the meeting's
  `:PARTICIPANTS:`. Its name ignores brackets: `"Alex"` joins `Alex (Ops)` and
  `Alex (Sales)` alike, and `"Kim" = "Kim"` joins two notes of Kim to Kim.
- Its value is a name, an identity or a person's id, never another alias: a name that
  another alias, or the meeting of each transcript, joins to someone else names nobody.
- A file that breaks a rule stops the build, naming the file and the alias, and the
  index in place stays: a file that is not UTF-8 TOML, a value that is not a string in
  quotes, an empty name, a name or value of several lines or longer than 200
  characters, or two names that differ by case, accents or spaces alone.
- An alias whose name no document writes without an identity, an alias of an identity
  that no document holds or whose value is that identity's own person, or one whose
  value names nobody or several people, changes nothing, and the build warns of it.
- To undo an alias, delete its line and run `index`. The program never writes the file.
