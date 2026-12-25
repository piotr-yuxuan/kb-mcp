# Settings

There are few, and each has a value that works. What to follow is no setting: `kb-mcp follow`
says it.

An option of the command goes before the environment, the environment before the file, and the
file before the value that stands when nothing is said.

## In the file

`~/.config/kb-mcp/settings.toml`, or `kb-mcp/settings.toml` below `XDG_CONFIG_HOME` where that
is set. It is TOML, need not be there, and takes these four, each a text:

| Name | Variable | When nothing is said | What it is |
|---|---|---|---|
| `data_dir` | `KB_MCP_DATA_DIR` | `~/.local/share/kb-mcp` on Linux, or below `XDG_DATA_HOME`; `~/Library/Application Support/kb-mcp` on macOS | the folder that the copy is kept in; `--data-dir` names it for one command |
| `model` | `KB_MCP_MODEL` | `qwen3-embedding:0.6b` | the model that says what texts mean, by the name that its server gives it |
| `limits` | `KB_MCP_LIMITS` | `0 0`, which leaves nothing out | where an answer ends: how good a passage must be, as a share of the best one, by its words and by its meaning; [how to choose them](../how-to/judge-the-search.md#shorten-the-answers) |
| `model_url` | `KB_MCP_MODEL_URL` | `http://127.0.0.1:11434` | the address of the model's server, which is Ollama or answers as OpenAI's does at `/v1/embeddings` |

```toml
data_dir = "~/kb"
model = "embeddinggemma"
```

Any other name in the file is refused, a key or a token among them.

The folder of the copy may not lie in a source, nor in a folder that git follows, nor in one that
looks synchronised by its name, such as `Dropbox`, `OneDrive`, `Google Drive`, `iCloud`,
`Nextcloud`, `Box` or `Mega`. `Desktop`, `Documents` and the folders of cloud storage in `Library`
count as such, on Linux too: a Mac may synchronise them.

## In the environment alone

They are credentials, or go with one, so no file of this program holds them:

| Variable | What it is |
|---|---|
| `KB_MCP_MODEL_KEY` | the key that the model's server asks for, if it does |
| `KB_MCP_SITE` | with the next two, a token that is lent for one run: the site, such as `example.atlassian.net` |
| `KB_MCP_SITE_EMAIL` | the address of the account |
| `KB_MCP_SITE_TOKEN` | the token; [sign in to a site](../how-to/sign-in.md) says how to have one |

## What the libraries read

- `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` hold for a site, and for a model's server that is
  elsewhere. A server of this machine is always asked directly.
- The certificates that this machine trusts are those of its own store, so that a company's
  proxy is trusted here where it is trusted in the browser.
- `COLUMNS`, `NO_COLOR` and `FORCE_COLOR` hold for what `--help` prints.
