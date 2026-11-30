# read

What `read` records, besides what every command does ([README](README.md)): its run is a
trace of one span, `read`, between `run.start` and `run.end`, as reading a document asks
no server. It opens the index first, then calls the tool `read` as `serve` does, and
prints its answer: a ref that names no document is an answer, `Not mirrored`, exit 0.

## Events

| Event | Level | Fields | When |
|---|---|---|---|
| `read.refused` | error | | The tool cannot answer as asked, as `serve` would refuse the call: a ref too long, or one that names several documents, a section that the document lacks or a container's, which has no body, an offset outside the section, words to find beside an offset or with no word in them; exit 2. Its message, which says what was wrong and what would do, follows on stderr alone, never in the log file, as it may quote what the run keeps out of it |
| `read.index_unavailable` | error | `reason` | No index in the data directory, a file there that cannot be read, or one that this version cannot read, opened before the call: the reason says which and what to do, build the index with `kb-mcp index`, or check the file's permissions or rebuild it; exit 1 |

## Spans

| Span | Kind | Attributes | What |
|---|---|---|---|

## Instruments

| Instrument | Kind | Unit | Attributes | What |
|---|---|---|---|---|
