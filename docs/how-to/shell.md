# Use it from the shell

What you asked for goes to the standard output, and all else to the standard error, so that
answers can be piped. [The commands](../reference/commands.md) lists every option.

## Look for something

```bash
kb-mcp ask "How do we roll back a release?" | less
```

| To look | Add |
|---|---|
| in one source, or one scope | `--in wiki`, `--in wiki/ENG`; several times for several |
| for what somebody wrote, said or took part in | `--who "Ada Example"`, and `--as author` for what they wrote alone |
| in a time, when it was said or, for a page, last changed | `--since 2026-10`, `--until 2026-10-19` |
| for a fact of the documents | `--having status=Done`, `--having label=api`; both, for both |

These add up: a passage must fit them all. Which facts there are, a wrong one tells you:

```console
$ kb-mcp ask "ledger" --having colour=red
kb-mcp: No text has a colour: ask by kind, label, scope, source, status, transcript, who.
```

An answer holds about four pages. When there is more, its last line says how to go on, such as
`Ask again with skip 8-ab12cd34`:

```bash
kb-mcp ask "How do we roll back a release?" --skip 8-ab12cd34
```

## Read, and look around

```bash
kb-mcp read wiki:1234
```

It takes a ref, the address of the page in your browser, or the name of an issue, such as
`PAY-12`. A long document comes in several answers: the last line gives the `--start` of the
next.

```bash
kb-mcp browse wiki/ENG
```

lists what stands at the top of a scope; with a ref, what stands right below that document.

## In a script

| Status | What it means |
|---|---|
| 0 | all was done; for `ask`, also when nothing was found |
| 1 | something was refused, or could not be read; the standard error says what |
| 2 | the command was mistyped |
| 130 | you stopped it with Ctrl-C |

A command that writes asks first, and without a terminal refuses: give it `--yes`.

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
