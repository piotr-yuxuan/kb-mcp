# Follow a work log

How to have your own notes and meetings searched beside what your colleagues write. A work log
is a folder of [org](https://orgmode.org) files, which Emacs writes. The program reads them
where they are, and never writes there.

```bash
kb-mcp follow worklog ~/worklog --name log
```

```bash
kb-mcp refresh
```

The folder may be one that a program synchronises; only the copy may not.

## What the folder holds

| File | What it is |
|---|---|
| `todo.org` | the journal; the folder must have it |
| `todo.org_archive` | what org's own command moved out of the journal |
| `transcripts/`, `meetings/` | what was said at meetings, one `.org` file for each, in folders of any depth |

They make two scopes, `log/notes` and `log/transcripts`. To follow one alone, name it at the
end: `kb-mcp follow worklog ~/worklog --name log notes`.

## What becomes a document

| In the files | Document | Ref |
|---|---|---|
| a heading whose title is a date, such as `<2026-10-26 Mon>` | a day | `log:d-20261026` |
| below a day, a heading with the property `PARTICIPANTS` or `MEETING` | a meeting | `log:m-20261026-ledger-review` |
| any other heading at the top of a file | an entry | `log:e-` and sixteen characters |
| a file of a transcript | a transcript | `log:t-20261026-1` |

```text
* <2026-10-26 Mon>
A note of the day.
** Ledger review
:PROPERTIES:
:PARTICIPANTS: Robin Example, Kim
:MEETING: [[./transcripts/2026-10-26 Mon/1.org]]
:END:
What we decided.
* WAITING Vendor contract renewal                            :vendor:
```

- **Those who took part** are asked for by name: `--who "Robin Example" --as participant`.
  Commas part the names.
- **The words that say where a task stands**, such as `WAITING`, are taken from the line
  `#+TODO:` of the journal, and asked for with `--having status=WAITING`. Tags are asked for
  with `--having label=vendor`.
- **`MEETING` links to the transcript.** If it holds anything else, such as the passcode of a
  call, that is never copied.

**A ref stays when you archive, close or tag** what it leads to. An entry is known by its title,
and by its property `CREATED` if it has one. So a new title makes another document of it, and
the old one is said to be gone. Give an entry that you mean to retitle the property `ID`, as
`M-x org-id-get-create` does: its ref changes once more, and then no more, whatever its title.

## What was said, and by whom

A transcript is parted by who speaks. A line that begins with a name and a colon, perhaps after
a time, begins what somebody says:

```text
[09:31] Robin Example: The rollback is done.
Kim: Then the retry budget stays at three.
```

Where a transcript holds quotes, between `#+begin_quote` and `#+end_quote`, only these are
speech, and what stands outside is your own notes. Words whose speaker is in doubt are given to
nobody, never to whoever spoke before.

```bash
kb-mcp ask "retry budget" --who "Kim" --as speaker
```

If your notes say "Kim" and the transcripts "Kim Example", [say who is who](who-is-who.md).

## What to know

- **All that stands below a heading is copied**, also what org would not publish, such as
  `COMMENT` and `:noexport:`, but for drawers of properties. Keep what must not be found in
  another folder.
- **What stands before the first heading** of `todo.org` is not copied, and no answer says so.
- **Two entries alike in title** are told apart by their text: change the text of one, and its
  ref changes.
- **A disk that is not there** empties nothing: without `todo.org`, the scope is not read, and
  keeps its age. If you delete `todo.org_archive`, on the other hand, what stood there alone is
  said to be gone. It is still found.
