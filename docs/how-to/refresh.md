# Keep the copy up to date

```bash
kb-mcp refresh
```

It reads every scope that you follow, one after the other, then has the model say what each new
passage means. What did not change is not read again.

Ctrl-C stops it at any moment, and what came before is kept. **The same command takes up what is
left**, whether you stopped it, the network went, or your sign-in ended.

Questions can be asked meanwhile, and an agent goes on with its work: each answer says how old
it is.

## When a scope could not be read whole

The refresh names it, goes on with the others, and ends with status 1:

```text
worklog/notes: broken off: /home/you/log is no folder: is its disk there?
kb-mcp: worklog/notes: not read whole. The same refresh takes them up again.
```

`kb-mcp status` says it again at any time, with the day as of which each scope is known whole:

```bash
kb-mcp status
```

Until it is mended, every answer that concerns the scope begins by saying that it could not be
looked at to its end.

## What is gone from its source

A page that Confluence shows no more, since it was deleted or closed to you, stays in the copy.
It is still found, and the answer says `gone from its source since` a day.

## Take something out

| To | Type |
|---|---|
| read a scope no more, and keep what you have of it | `kb-mcp unfollow wiki/ENG` |
| remove a scope and all its documents | `kb-mcp forget wiki/ENG` |
| remove one document | `kb-mcp forget wiki:1234` |

`forget` removes the document's words from the search too, and from the questions that you
judged. A document that its scope still shows comes back with the next refresh: to be rid of it
for good, forget the whole scope, and follow others.

## By a script

```bash
kb-mcp refresh --yes
```

`--yes` answers the question that the command would ask, and without a terminal nothing is
written unless you give it. A script cannot sign in for you: when the site asks for a new
sign-in, that scope fails until you [sign in](sign-in.md).
