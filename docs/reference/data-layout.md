# What is kept on disk

All that the program keeps stands in one folder, which [the settings](settings.md) name, in two
files of [SQLite](https://sqlite.org):

| File | What it holds |
|---|---|
| `kb.sqlite` | the copy, its passages with their meanings, whom it names, and what you said of all these |
| `sign-in.sqlite` | what proves to each site that it is you |

Beside a file that is in use, SQLite keeps two more, whose names end in `-wal` and `-shm`: copy
or move the folder only while no `kb-mcp` runs, an agent's server among them.

The files can be read by you alone (mode 0600), and so can the folder that the program makes for
them be entered (0700); one that was there already keeps its mode. They are not encrypted by
themselves: that is for the disk. All can be made again from your sources,
but for two things: what is gone from them, and what you said yourself, of persons and of
questions.

`PRAGMA user_version` gives the format of a file, which is 2. A program refuses a file of any
other format, and changes nothing in it. What you typed can go to another copy all the same: the
version that wrote the file prints it, by `kb-mcp person --toml` and `kb-mcp questions --yaml`.

Any tool that reads SQLite can read them. Open them for reading alone: the tables may change
with any version.

## A ref

A ref names one document for good: the name of its source, a colon, and what the source knows it
by.

| Source | After the colon | Such as |
|---|---|---|
| `confluence` | the number of the page, the blog post or the folder | `wiki:1234` |
| `jira` | the key of the issue | `tickets:PAY-12` |
| `chat` | the conversation, then the period of the file | `chat:loader-room-2026-W50` |
| `worklog` | `d-`, `m-`, `e-` or `t-`, as [the guide](../how-to/work-log.md) says | `log:d-20261026` |

A scope is the name of its source, a slash and its key: `wiki/ENG`.

A page that moves to another space keeps its number, and so its ref. An issue that moves to
another project gets another key there: it is another document from then on, and the one with the
old key is said to be gone.

## What is not copied

No answer knows of these, and none says so:

- of Confluence, the whiteboards and the databases; the comments on a page; and what its attached
  files and its images hold: only the names of these stand in the text;
- of Jira, attached files, and the fields that a site adds of its own;
- of a work log, what stands in `todo.org` before its first heading, and the drawers of
  properties.

## The tables

Each belongs to one concept, whose name it begins with, and which alone reads and writes it. The
`CONCEPT.md` of its folder in `src/kb_mcp/` says what its words mean. Moments are ISO 8601 texts
in UTC.

| Table | One row for each | Columns to know |
|---|---|---|
| `copy_source` | source | `kind`; `location`, the site or the folder |
| `copy_scope` | scope | `number`, never given twice, which tells one that was forgotten and followed anew; `followed`; `as_of`, when it was last known whole; `whole_from`, from when on, empty where that is from its beginning; `broken`, why its last reading did not end |
| `copy_document` | document | below |
| `search_passage` | passage | `ref`, of its document; `words`; `start`, the character that it begins at; `cut_by`, the way of cutting that made it |
| `search_words` | passage | the index of words, by SQLite's FTS5 |
| `search_part`, `search_tag` | part of a passage that one person wrote | `at`, when; `name` and `value`, what a question may be narrowed by |
| `search_meaning` | passage and model | `made_by`, the model; `meaning`, its numbers, 16 bits each |
| `person_mention` | name in a document | `ref`, of the document; `identity`, empty where the source gives none |
| `person_joined`, `person_meant` | thing that you said | two identities; a name and whom it means |
| `evaluation_question`, `evaluation_expected` | question; words that answer one | `judged`; `narrowed`, what a question looks at alone, in JSON, and empty where at everything |
| `evaluation_known`, `evaluation_helps` | question of a file of yours; document that helps in part | `name` and `in_groups`, as the file has them; `unkept`, why nothing could be judged by it |
| `evaluation_trial`, `evaluation_asked`, `evaluation_came`, `evaluation_words` | trial; question asked in it; words that came | `chosen` and `tuned`, the way of searching; `rank`, in which order; `ref`, of the document |
| `sign_in_credential` | site, in `sign-in.sqlite` | `headers`, what a request shows; `refused`, whether the site takes them no more |

### `copy_document`

| Column | What it holds |
|---|---|
| `ref`, `source`, `scope`, `title`, `address` | which document it is, and where it stands |
| `kind` | `page`, `blogpost`, `folder`, `issue`, `messages`, `entry`, `day`, `meeting` or `transcript` |
| `above` | the ref of the document that it stands below |
| `revision` | what the source changes whenever the document changes |
| `parts` | the text, in JSON: for each part its Markdown, who wrote it, as in `mentions`, and when |
| `mentions` | who has to do with the whole, in JSON: name, identity, role, and whether it is a program |
| `facts` | pairs of a name and a value, in JSON |
| `received`, `made_by` | what the source sent, and the version of the reader that made this row of it |
| `dated` | when the source says that it last changed or, for what tells of one day, that day |
| `as_of`, `gone` | when it was last known so; since when its source shows it no more |

The facts that sources give, each of which narrows a question by `--having`:

| Source | Facts |
|---|---|
| `confluence` | `label`; `status` where the page is not current, such as `archived` |
| `jira` | `type`, `status`, `priority`, `resolution`, `label`, `component`, `version`; `link`, such as `blocks tickets:PAY-9` |
| `chat` | `type`, that of the conversation |
| `worklog` | `label`, a tag; `status`, such as `TODO`; `transcript`, the ref of the one that a meeting names |
