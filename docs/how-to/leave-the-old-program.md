# Leave the old program

How to go from kb-mcp 0.1, which was called atlassian-offline-mcp at first, to this one. It was
written anew, and shares no settings and almost no command with the old one.

**The new program never changes nor deletes what the old one kept.** A script brings over the
pages and the issues that the old one downloaded, so that your site need not send them again.
Attached files are not brought, so do not delete the old folder before you are sure to need
nothing of it.

## 1. Install it

From a clone of this repository:

```bash
uv tool install --force .
```

## 2. Set what you had set

`~/.config/kb-mcp/config.toml` is read no more, and stays as it is. Of its settings, `data_dir`
and `model` go in `~/.config/kb-mcp/settings.toml`, and `embedding_url` becomes `model_url`
there. The others are gone.

## 3. Follow your sources again

They are named by commands now, and not in a file:

| In the old settings | Now |
|---|---|
| `[sources.confluence]`, `site`, `spaces` | `kb-mcp follow confluence SITE SPACE …` |
| `[sources.jira]`, `site`, `projects` | `kb-mcp follow jira SITE PROJECT …` |
| `[sources.worklog]`, `path` | `kb-mcp follow worklog FOLDER` |
| `[sources.chat]`, `path` | `kb-mcp follow chat FOLDER` |

Give the names that the refs began with, such as `--name confluence`, if you wrote any down:
`confluence:1234` then leads to the same page. So do the refs of a work log and of
conversations, but for entries of a log, or meetings of one day, that share one title: these are
told apart otherwise.

The copy goes to a new folder, which [the settings](../reference/settings.md) name. If your
shell still sets `KB_MCP_DATA_DIR` to the old one, the program refuses it, and says so.

## 4. Bring what was downloaded

Let nothing refresh the old copy meanwhile. In the same clone, name its folder, which was
`~/kb-mcp` unless you had set another:

```bash
uv run scripts/bring_old_copy.py ~/kb-mcp
```

It only reads that folder. It brings the pages, the blog posts and the issues of what you follow,
each as of the day on which it was downloaded, and names what it could not bring, and the spaces
and the projects that you did not follow. The old program did not always keep the name of who
changed a page last: such a page is left to the refresh. A work log and conversations need no such
step, since they lie on this machine.

Do it before the first refresh: what was read from its site already is left as it is. Then sign
in, and refresh:

```bash
kb-mcp sign-in example.atlassian.net
```

```bash
kb-mcp refresh
```

The refresh asks the site what there is now, and reads only what is new or has changed since. A
page that was brought, and that the site shows no more, stays in the copy, and is said to be gone
since the day of this refresh, even if it went before. Your model then learns what each passage
means, which takes a while and downloads nothing.

## 5. Tell your agents

The server is now started by `kb-mcp serve`, where the command stood alone before, and its tool
`search` is gone: `ask` does its work. Register it again:

```bash
claude mcp remove kb-mcp --scope user
```

```bash
claude mcp add --scope user --transport stdio kb-mcp -- kb-mcp serve
```

Then see [the guide for agents](agents.md) for the four tools to allow. Instructions of yours
that send an agent to the folder of Markdown files lead nowhere now: have them name the tools.

## 6. Take along what you said of names and questions

`aliases.toml`, in the folder of the old copy, is read as it is, after the first refresh:

```bash
kb-mcp join --file ~/kb-mcp/aliases.toml
```

What cannot be taken is named, with the reason. Mend these lines in a copy of the file: an id such as
`p-0123456789abcdef` means nothing here, and an identity needs another identity on its right, which
`kb-mcp person NAME` gives, and not a name. See [who is who](who-is-who.md).

A file of golden questions of the old program is read as it is, where every document that it
expects has words as its `evidence`:

```bash
kb-mcp judge --file golden.yaml
```

## Scripts

| The old command | Now |
|---|---|
| `fetch`, `prepare`, `index`, `embed`, `refresh` | `refresh`, which does all |
| `search`, `ask` | `ask` |
| `login` | `sign-in` |
| `eval` | `judge`, `evaluate` |
| `doctor`, `check` | none: each command says what is wrong when it meets it, and `status` how old all is |
| no command, to serve agents | `serve` |
