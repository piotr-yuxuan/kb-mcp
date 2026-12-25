# Follow conversations

How to have what people wrote to each other in Teams, Slack or another such system searched too.
The program knows none of these. Another program, which does, writes the conversations that you
chose into a folder, in [the format of the archive](../reference/conversation-archive.md), and
this one reads them there. It never writes in it.

Give the folder in which the archive's `source.json` stands:

```bash
kb-mcp follow chat ~/chat-archive/teams
```

```bash
kb-mcp refresh
```

This follows every conversation that the archive holds now, each as a scope of its own, such as
`chat/loader-room`. **One-to-one conversations too, if they are in the archive.** To follow some
alone, name them:

```bash
kb-mcp follow chat ~/chat-archive/teams loader-room
```

One that comes to the archive later is followed when you name it, or when you type the first
command again.

## Keep them up to date

First have the other program bring its archive up to date, then refresh. A conversation is as
old as the archive says, and not as your last refresh: `kb-mcp status` and every answer give
that day. Where the archive lacks the beginning of one, `kb-mcp status` says from when on it has
it, and so does an answer that found nothing there.

## Say who is who

A colleague has one identity in the conversations and another in Confluence, which are two
persons until you say otherwise: `kb-mcp person` lists those that bear one name, with what to
type. See [who is who](who-is-who.md).

## Ask

```bash
kb-mcp ask "retry limit" --in chat/loader-room --since 2026-10
```

A document is one file of the archive, such as a week of one conversation. Each message stands
under its author and its time, with whom it answers and whether it was edited. `--having
type=one_on_one_chat` keeps to one type of conversation, as the archive names it.

## When a conversation is refused

It is refused whole, keeps the age that it had, and the others go on. The message names the
file, the line and the field, and never what stands there.

| What is said | What to do |
|---|---|
| `…, line 12: published is off its rule` | have the other program write the conversation again |
| `its source shows it as of …, and the copy already had it as of …` | the archive is an older one, such as a backup: bring it up to date |
| `… no longer has the file of …` | put the file back; or, if it went on purpose, forget the document, as the message says |
| `source.json: the format is not 1` | the archive is of a format that this version does not know |

## Take something out

A message that was deleted, and that the archive marks as deleted, loses its words here at the
next refresh. To take out a whole conversation, take it out of the archive first, so that you do
not follow it again by mistake, then:

```bash
kb-mcp forget chat/loader-room
```
