# Add conversations

What people wrote to each other in a messaging system is written as Markdown beside
Confluence, Jira and the work log, under `<data>/docs/chat/`, indexed with them, and served
to agents. kb-mcp knows no messaging system: another program, which does, keeps an
**archive** of the conversations that you chose, in [the format that this one
reads](../reference/conversation-archive.md). It is read in place and never written, and may
be under a synchronised folder, as the data directory may not be.

Everything in the archive is served, one-to-one conversations included. To leave a
conversation out, leave it out of the archive.

## 1. Point to the archive

```toml
[sources.chat]
path = "~/chat-archive"   # absolute or under ~: the folder that holds source.json
```

Or by variable: `KB_MCP_SOURCES__CHAT__PATH`. Check it with:

```bash
kb-mcp check
```

A second archive, of another system, is a second source of the same connector, under a name
of lower-case letters and digits:

```toml
[sources.rooms]
connector = "chat"
path = "~/rooms-archive"
```

## 2. The first time

Conversations change what every search finds, and give your colleagues a second identity
each. So take the first run step by step, on the machine that holds your data.

1. If you keep [golden questions](golden-questions.md), run them now, for a figure to compare
   with:

   ```bash
   kb-mcp eval golden.yaml
   ```

2. Prepare the conversations, then index them:

   ```bash
   kb-mcp prepare chat
   kb-mcp index --detail detailed
   ```

3. Read the warnings of `index`. A colleague whom Confluence or Jira names and who also
   writes in chat has two identities, which are two persons until you say otherwise. Where
   one full name is held by one identity of each, `index` proposes the line that joins them:

   ```text
   warning: Ada Example: perhaps one person; if so, add to aliases.toml: "entra-1:a" = "atlassian:5b10a" (41 mentions, 212 mentions)
   ```

   Paste into `<data>/aliases.toml`, one a line, those that you know to be one person:

   ```toml
   "entra-1:a" = "atlassian:5b10a"
   ```

   Until then a name in your work log that was that colleague's goes to nobody's identity,
   since it could be either, and a warning says so. Nothing is joined for you: two colleagues
   may share a name.

4. Index again, and give the new text its vectors:

   ```bash
   kb-mcp index --detail detailed
   kb-mcp embed
   ```

   A proposal that you did not take comes back whenever the index is written, and
   `kb-mcp index --rebuild --detail detailed` shows them all.

5. Run the same golden questions, and compare.

## 3. Keep them current

Bring the archive up to date with its own program, then:

```bash
kb-mcp refresh
```

It fetches the sources that have a fetch, prepares the conversations beside them, then
indexes and embeds. Conversations have no fetch, so with no other source configured `refresh`
has nothing to refresh and says so: run `prepare`, `index` and `embed` instead. A new
colleague shows as a new proposal.

An answer's as-of day, for a conversation, is the moment up to which the archive says that
it is known whole, however often it is prepared.

## 4. When a conversation is a problem

A conversation that cannot be taken is named, and `prepare` exits 1; the others go on. If the
mirror holds it already, all its documents stay as they are.

| What `prepare` says | What to do |
|---|---|
| a file, a line and a field, then what is wrong with it | mend the archive: have its program write that conversation again |
| `as_of: earlier than the mirror's` | the archive is an older copy, such as a backup restored: bring it up to date |
| `gone from the archive` | restore the conversation or the file; or, if it is gone on purpose, stop serving it, below |
| `chat/_source.json: not JSON` | nothing: the file is written again, and the next run says nothing of it. A conversation that was a problem in that same run has lost its as-of day until it is taken again |

When nothing is prepared at all, the message names `sources.chat.path`: it is not a folder,
holds no `source.json`, or holds one of a format that this version does not read.

A message deleted in the messaging system leaves the mirror when the archive marks it as
deleted: its line stays, with its time, and its text goes at the next `prepare`, then
`index`.

## 5. Stop serving a conversation

1. Take it out of the archive, with its program, so that no later run brings it back.
2. Delete its folder of the mirror, `<data>/docs/chat/<conversation>/`, which `prepare`
   names while it still reports the conversation as gone.
3. Prepare and index, so that search no longer finds it:

   ```bash
   kb-mcp prepare chat
   kb-mcp index
   ```

Deleting the folder alone is not enough: the next `prepare` writes it again from the archive.

## How agents read them

A document is one file of the archive, such as a week of one conversation, and a section a
few messages of one day. Each message has its author, its time and a mark, `m` and its id;
a reply names the message that it answers by the id alone. To open a message, an agent asks
for its mark within its document, as you can from [the shell](search-from-the-shell.md):

```bash
kb-mcp read chat:loader-room-2024-W50 --find m1733997600000
```

[The data layout](../reference/data-layout.md#conversations) gives the form in full, and
[the trade-offs](../explanation/trade-offs.md#conversations-from-an-archive) what it costs.
