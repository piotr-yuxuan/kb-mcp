# read

What `read` records, besides what every command does ([README](README.md)): its run is a
trace of one span, `read`, between `run.start` and `run.end`, as reading a document asks
no server. It opens the index first, then calls the tool `read` as `serve` does, and
prints its answer: a ref that names no document is an answer, `Not mirrored`, exit 0.

## Events

| Event | Level | Fields | When |
|---|---|---|---|
| `read.refused` | error | | The tool cannot answer as asked, as `serve` would refuse the call, such as a filter that is not one, a source or a scope that no document has, a cursor not given by an answer, a value too long; exit 2. Its message, which says what was wrong and what would do, follows on stderr alone, never in the log file, as it may quote what the run keeps out of it |
| `read.no_index` | error | `reason` | No index in the data directory, or one that this version cannot read, opened before the call: what to run, `kb-mcp index` first; exit 1 |

## Spans

| Span | Kind | Attributes | What |
|---|---|---|---|

## Instruments

| Instrument | Kind | Unit | Attributes | What |
|---|---|---|---|---|
