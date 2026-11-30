# Search, ask and read from the shell

How to reach the mirror's index without an MCP client: from a subagent that has Bash
alone, from a script, or from a pipeline. `kb-mcp search`, `kb-mcp ask` and
`kb-mcp read` take the arguments of the [tools](../reference/mcp-tools.md) of the same
names as options, and print the very text that the tool answers, as an agent's MCP
client would receive it.

## 1. Have an index

The commands read the index that `kb-mcp index` builds, with the settings that `serve`
reads: the data directory, the search's mode, the embedding endpoint and the reranking
server; `read`, the data directory alone, as reading a document neither embeds nor
reranks. Nothing else is needed: no server runs, and nothing is written.

```bash
kb-mcp index --yes
```

Without an index, each command exits 1 and says to run `kb-mcp index`.

## 2. Search, ask and read

The query, the question or the ref is the command's argument; every other argument of
the tool is an option, by the same name, `max_chars` as `--max-chars`:

```bash
kb-mcp search "kafka retention"
kb-mcp search kafka --sort updated --limit 3
kb-mcp ask "how do we roll back a release?" --max-passages 4
kb-mcp read jira:PRB-12 --section 2
```

Each filter of the tools is one `--filter KEY=VALUE`, each key once, as the tools take
one value a key:

```bash
kb-mcp search kafka --filter scope=space:ENG --filter updated_after=2026-10-01
```

An option left out is the tool's default. The answer is the tool's, word for word: the
hits in their layout, the note that says why a search by meaning ranked by words alone,
and `Not mirrored` for a ref that names no document, which is an answer, exit 0.

## 3. Page by the footer

A long answer ends with the call that continues it, such as:

```text
More: search(query="kafka", cursor="8@3f2a9c0d1e4b5a6c")
```

Its arguments become the command's as above: the first, here `query`, its argument;
each other, an option. So the next page is:

```bash
kb-mcp search kafka --cursor 8@3f2a9c0d1e4b5a6c
```

`read`'s footer gives an offset, `read(ref="jira:PRB-12", offset=12000)`, which is
`kb-mcp read jira:PRB-12 --offset 12000`.

## 4. Give it to a subagent with Bash alone

Standard output holds the answer alone. Standard error holds what every command says
there: the values of the settings that are ignored, warnings, and why a call was
refused. Keep standard error: `--log-level error` drops the warnings and the ignored
settings, so that it is empty after an answer and holds, after a refusal, what was
wrong and the valid values, what an MCP client would receive. The exit status tells an
answer from a refusal:

```bash
kb-mcp search "kafka retention" --log-level error
```

Dropping standard error, as `2>/dev/null` does, leaves an agent refused with exit 2 and
nothing to read. A sentence in the subagent's instructions is enough, such as: search
the knowledge base with `kb-mcp search "<words>" --log-level error`, read a hit with
`kb-mcp read <ref> --section <n> --log-level error`, follow an answer's `More:` line by
giving its arguments as options, and on exit 2 read standard error, which says what to
change.

| Exit status | Means |
|---|---|
| 0 | The tool's answer is on standard output |
| 1 | No index, a file that cannot be read, or one that this version does not read: the message, on standard error, says which; build or rebuild it with `kb-mcp index`, or check the file's permissions |
| 2 | Refused, as the tool would refuse the call: a filter that is not one, a source or scope that no document has, a cursor not given by an answer, a value too long, a section that the document lacks; the message, on standard error, says what would do |

`-q` silences the answer too, as it does every command's result.

## 5. Pipe it as JSON

With `--format json`, the command prints one JSON document: the tool's name and its
answer, `{"tool": "search", "text": "..."}`. The answer stays text: the hits are not
parsed into records, so that one layout, [the hits'](../reference/mcp-tools.md#hits),
is the contract. With `jq`:

```bash
kb-mcp search kafka --format json | jq -r .text
kb-mcp search kafka --format json | jq -r .text | grep -E '^[0-9]+\. ' | cut -d ' ' -f 2
```

The second lists the refs of the hits, each on the first line of its hit.

## What is kept of a call

A run's log file names its arguments, but the query, the question, each filter, the
ref and the words of `read --find` read `[not logged]` there: a mirror's queries are
private, and a ref may be a page's address, its title in it. So does any other argument equal to one of them, such as
`--limit 5` with the query `5`, but never the command's name. What each command records is in
the reference: [search](../reference/telemetry/search.md),
[ask](../reference/telemetry/ask.md) and [read](../reference/telemetry/read.md).
