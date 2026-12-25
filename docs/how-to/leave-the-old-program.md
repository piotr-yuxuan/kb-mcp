# Leave the old program

How to go from kb-mcp 0.1, which was called atlassian-offline-mcp at first, to this one. It was
written anew, and shares no data, no settings and almost no command with the old one.

**The new program never changes nor deletes what the old one kept.** It also cannot read it:
your sources are read again. What the old copy holds and your sources no longer show stays in
the old copy alone, so do not delete that folder before you are sure to need nothing of it.

## 1. Install it

From a clone of this repository:

```bash
uv tool install --force .
```

## 2. Follow your sources again

They are named by commands now, and not in a file:

| In the old settings | Now |
|---|---|
| `[sources.confluence]`, `site`, `spaces` | `kb-mcp follow confluence SITE SPACE …` |
| `[sources.jira]`, `site`, `projects` | `kb-mcp follow jira SITE PROJECT …` |
| `[sources.worklog]`, `path` | `kb-mcp follow worklog FOLDER` |
| `[sources.chat]`, `path` | `kb-mcp follow chat FOLDER` |

Give the names that the refs began with, such as `--name confluence`, if you wrote any down:
`confluence:1234` then leads to the same page. The refs of a work log and of conversations are
made otherwise, and do not carry over.

```bash
kb-mcp sign-in example.atlassian.net
```

```bash
kb-mcp refresh
```

The copy goes to a new folder, which [the settings](../reference/settings.md) name. If your
shell still sets `KB_MCP_DATA_DIR` to the old one, the program refuses it, and says so.

## 3. Set what you had set

`~/.config/kb-mcp/config.toml` is read no more, and stays as it is. Of its settings, `data_dir`
and `model` go in `~/.config/kb-mcp/settings.toml`, and `embedding_url` becomes `model_url`
there. The others are gone.

## 4. Tell your agents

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

## 5. Take what you judged along

A file of golden questions of the old program is read as it is, where every document that it
expects has words as its `evidence`:

```bash
kb-mcp judge --file golden.yaml
```

What cannot be taken is named, with the reason.

## Scripts

| The old command | Now |
|---|---|
| `fetch`, `prepare`, `index`, `embed`, `refresh` | `refresh`, which does all |
| `search`, `ask` | `ask` |
| `login` | `sign-in` |
| `eval` | `judge`, `evaluate` |
| `doctor`, `check` | none: each command says what is wrong when it meets it, and `status` how old all is |
| no command, to serve agents | `serve` |
