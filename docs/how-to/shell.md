# Use it from the shell

Answers can be piped. [The commands](../reference/commands.md) lists every option, and says what
goes to which output and what each status means.

## Look for something

```bash
kb-mcp ask "How do we roll back a release?" | less
```

| To look | Add |
|---|---|
| in one source, or one scope | `--in wiki`, `--in wiki/ENG`; several times for several |
| for what somebody wrote, said or took part in | `--who "Ada Example"`, and `--as author` for what they wrote alone |
| in a time, when it was said, the day that a note is about or, for a page, its last change | `--since 2026-10`, `--until 2026-10-19` |
| for a fact of the documents | `--having status=Done`, `--having label=api`; both, for both |

Days, and all times that an answer gives, are in UTC.

These add up: a passage must fit them all. Which facts there are, a wrong one tells you:

```console
$ kb-mcp ask "ledger" --having colour=red
kb-mcp: No text has a colour: ask by kind, label, status, transcript.
```

An answer holds about four pages, or less where you have [set
limits](judge-the-search.md#shorten-the-answers). When there is more, its last line says how to go on, such as
`Ask again with skip 8-ab12cd34`:

```bash
kb-mcp ask "How do we roll back a release?" --skip 8-ab12cd34
```

## Read, and look around

```bash
kb-mcp read wiki:1234
```

It takes a ref, the address of the page in your browser, or the key of an issue, such as
`PAY-12`. A long document comes in several answers: the last line gives the `--start` of the
next.

```bash
kb-mcp browse wiki/ENG
```

lists what stands at the top of a scope; with a ref, what stands right below that document.

## See what has changed

```bash
kb-mcp browse --since 2026-12-21
```

lists every document that has changed since that day, the newest first, with who has to do with
it, its date and its status. `--who`, `--as`, `--until` and `--having` narrow it as they do a
question, and a source, a scope or a ref says where to look: all that stands there is listed, at
any depth.

The date of a document is when it last changed or, for a day of a work log, that day. So
`--until` leaves out what has changed again since, and says how many these are. A page that was
deleted has not changed: `kb-mcp status` counts those that are gone.

## In a script

A command that changes something of yours asks first, and without a terminal refuses: give it
`--yes`. `ask` alone writes without asking: it keeps the question, by which you can [evaluate
the search](judge-the-search.md).

```bash
kb-mcp refresh --yes 2> ~/kb-refresh.log || echo "See ~/kb-refresh.log"
```

What an answer quotes was written by others, and holds whatever they wrote. Never have a shell
run it.

## Complete what you type

For bash, in `~/.bashrc`; for zsh, in `~/.zshrc`, below the line that runs `compinit`:

```bash
eval "$(kb-mcp completion)"
```

Open a new terminal, type `kb-mcp ref`, then the Tab key.
