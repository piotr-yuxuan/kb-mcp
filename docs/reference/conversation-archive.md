# The conversation archive, format 1

One program writes this archive; any number read it. The writer knows the messaging system.
A reader knows none, and needs nothing but these files: whatever a reader would have to know
of Teams, Slack or Matrix to read them is a defect of the writer.

## Files

```
<archive>/<source>/source.json
<archive>/<source>/<conversation id>/conversation.json
<archive>/<source>/<conversation id>/messages/<period>.jsonl
```

- Every folder beside `source.json` that holds a `conversation.json` is a conversation. A
  conversation never fetched has none.
- A reader opens no other file, and opens a conversation's `conversation.json` before its message
  files, so that newer messages may stand beside an older `as_of`, never the reverse. `raw/` stays
  the writer's own.
- In `messages/`, a reader looks only at names that end in `.jsonl` and do not begin with a dot; the
  writer's temporary file is never one of them.
- UTF-8. Times are ISO 8601 in UTC, ending in `Z`, to the second or finer.
- A field without a value is left out, never `null`.
- The writer chooses the period and names the file by it, beginning with the year, in digits,
  capitals and hyphens, 40 characters at most: `2026-W51` today; a day, or numbered parts, for a
  busy channel. A message never changes file, so a finer cut applies to new periods only. A
  period without messages has no file.

## `source.json`

`format`, the integer `1`, is required. A reader ignores every other field.

## `conversation.json`

| field | | rule |
|---|---|---|
| `id` | required | `[a-z0-9]+(-[a-z0-9]+)*`, 40 characters at most, and the folder's name. The user chooses it once, and it never changes: every citation holds it. It names no person and no employer |
| `title` | required | one line, the user's label; it may change |
| `type` | required | one line, such as `group_chat`, `meeting_chat`, `one_on_one_chat` or `channel` |
| `as_of` | required | the moment up to which the conversation is known whole |
| `complete_from` | optional | the moment from which it is; left out when that is its first message |
| `url` | optional | opens the conversation; https, percent-encoded, 200 characters at most, and left out when longer |
| `key`, `participants`, `coverage`, others | free | a reader ignores them |

## `messages/<period>.jsonl`

One JSON object a line. Each line ends with `\n`, the last one too, and a reader splits at `\n`
only. The lines are in the conversation's own order, their `published` never decreasing. Periods do
not overlap, and a reader orders them by `published`, not by their names.

| field | | rule |
|---|---|---|
| `type` | required | `Note`, or `Tombstone` for a deleted message |
| `id` | required | `[A-Za-z0-9]{1,64}`, unique in its conversation whatever the case of its letters, lasting. The writer drops any other character from the origin's id and refuses a clash; the origin's own form may stand in a free field |
| `published` | required | when it was posted |
| `attributedTo` | required on a `Note` | `type`: `Person`, or `Application` for a bot, whose words are then marked as a program's; `name`: the full display name, one line, never blank, `Unknown` where the origin gives none; `identity`, if known |
| `identity` | | `issuer`, `[a-z][a-z0-9-]*`, the authority that issued the value: for Teams, `entra-<tenant id>`; `value`, one line |
| `content`, `mediaType` | required on a `Note` | the text, by the profile below; `mediaType` is `text/markdown` |
| `updated` | optional | the last edit that `content` reflects |
| `inReplyTo` | optional | the `id` of the one message explicitly answered or quoted, which this conversation's files hold |
| `thread` | optional | the `id` of its thread's root, on every message of a thread but the root |
| `tag`, `attachment`, `reactions`, others | free | a reader ignores them, so `content` never depends on them |

A reader names what a message answers by `inReplyTo`, else by `thread`.

## The profile of `content`

GitHub's Markdown, complete by itself.

1. What the author typed is escaped by a backslash, only where Markdown would read it as markup: `#
   1` stays text, and `dim_customer` stays whole.
2. No raw HTML and no heading: a heading becomes bold.
3. A mention is `@` and the person's full name, as on their latest message in the source, else the
   name as typed; once, even where the system splits it. A group is as typed: `@everyone`.
4. An emoji is its character; a custom one, `:name:`.
5. A link is `[text](address)`, for http, https and mailto alone; any other is its text. An
   address typed bare is a link whose text is itself.
6. An image is `[image: <name>]`. A file or an app's card is a link by its name, or
   `[file: <name>]` or `[card: <app>]` without an address that a person can open. One that the
   text does not show is added at its end, on a line of its own.
7. A block of code is fenced, with its language when known; within a line or a table's cell, code is
   a code span. A table is a pipe table.
8. A reply does not repeat its parent: with `inReplyTo`, the system's quote is removed. When the
   parent is not in the archive there is no `inReplyTo`, and the quote stays, as a block quote that
   begins with `<name>, <time>:`. A `Tombstone` is in the archive.
9. A forward is `Forwarded from <name>, <time>:` and a block quote, so that nobody's words pass
   for the forwarder's.
10. `content` is never empty: a message with nothing left says what it was.

## What the writer promises

- Each file is written whole, by a rename; in a conversation, the message files first and
  `conversation.json` last, so that `as_of` may lag and never leads.
- **Nothing disappears.** No conversation, file or line is ever taken away. A message holds the
  latest state that the writer knows, and a deletion that it knows of is a `Tombstone`, in place.
- When `format` changes, `source.json` is removed first and written last.

## What a reader refuses, and what it tolerates

| found | refused | effect |
|---|---|---|
| no `source.json`, or a `format` that it does not know | the source | nothing read, nothing removed |
| a conversation or a period that the reader took before and that is gone, or an `as_of` earlier than the one it took, as after a restore | that conversation | reported; its documents and its former as-of time stay until the user removes them |
| in a conversation, a file that is not JSON, a required field missing, any field of this page off its rule, a file's name off its rule, lines out of order, an empty file, a last line without its end, an unknown `type` or `mediaType`, an `id` given twice, an `id` that is not the folder's name | that conversation | the same; the others go on; the message names file, line and field, never the value |

Tolerated: a line gone from a file that is still there, which a reader does not notice and the
writer's own check looks for; unknown fields, absent optional fields, an unknown conversation type,
an `inReplyTo` or a `thread` that finds nothing, and content off its profile, which the reader makes
harmless.

A new optional field that readers may ignore keeps `1`. A changed meaning, a new required field or
a new `type` raises it.

## Example

`source.json`

```json
{"format":1}
```

`orchard-rota/conversation.json`

```json
{"id":"orchard-rota","title":"Orchard rota","type":"group_chat","as_of":"2024-12-14T18:00:00Z","complete_from":"2024-12-02T08:00:00Z","url":"https://chat.example.invalid/l/orchard"}
```

`orchard-rota/messages/2024-W49.jsonl`

```json
{"type":"Note","id":"1733390400000","published":"2024-12-05T09:20:00Z","attributedTo":{"type":"Person","name":"Bo Example","identity":{"issuer":"entra-11111111-0000-4000-8000-000000000000","value":"22222222-0000-4000-8000-00000000000b"}},"content":"At what time does the export stop?","mediaType":"text/markdown"}
```

`orchard-rota/messages/2024-W50.jsonl`

```json
{"type":"Note","id":"1733738400000","published":"2024-12-09T10:00:00Z","attributedTo":{"type":"Person","name":"Ada Example","identity":{"issuer":"entra-11111111-0000-4000-8000-000000000000","value":"22222222-0000-4000-8000-00000000000a"}},"content":"The loader failed twice this morning. @Bo Example, did you change the retry limit?","mediaType":"text/markdown"}
{"type":"Note","id":"1733738880000","published":"2024-12-09T10:08:00Z","updated":"2024-12-09T10:11:00Z","attributedTo":{"type":"Person","name":"Bo Example","identity":{"issuer":"entra-11111111-0000-4000-8000-000000000000","value":"22222222-0000-4000-8000-00000000000b"}},"content":"Yes, on Friday:\n\n```yaml\nretries: 2\n```","mediaType":"text/markdown","inReplyTo":"1733738400000"}
{"type":"Tombstone","id":"1733739000000","published":"2024-12-09T10:10:00Z","attributedTo":{"type":"Person","name":"Cleo Sample"}}
{"type":"Note","id":"1733739300000","published":"2024-12-09T10:15:00Z","attributedTo":{"type":"Application","name":"Pipeline Watch"},"content":"Run 418 of [nightly loader](https://ci.example.invalid/418): passed","mediaType":"text/markdown"}
{"type":"Note","id":"1733997600000","published":"2024-12-12T10:00:00Z","attributedTo":{"type":"Person","name":"Cleo Sample"},"content":"Forwarded from Dee Sample, 2024-12-11 16:02Z:\n\n> The runbook still says 15:00.","mediaType":"text/markdown","inReplyTo":"1733390400000"}
```

The last line answers a message of the week before. In a threaded channel, a reply would hold
`"thread":"<the root's id>"`.
