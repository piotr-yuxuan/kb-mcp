# ask

What `ask` records, besides what every command does ([README](README.md)). A run is one
trace: its root `ask`, then the spans of the search that finds its passages, as
`serve`'s call of the tool has them: by words, then by meaning, with the embedding of the
question and its requests, then, when reranking is on, the reranking of its first
documents and its requests. The run opens the index first, then calls the tool `ask`
itself, never through the server: nothing of `serve`'s calls is recorded, but the count
of fallbacks, which the tool keeps.

## Events

| Event | Level | Fields | When |
|---|---|---|---|
| `ask.refused` | error | | The tool cannot answer as asked, as `serve` would refuse the call, such as a filter that is not one, a source or a scope that no document has, a cursor not given by an answer, a value too long; exit 2. Its message, which says what was wrong and what would do, follows on stderr alone, never in the log file, as it may quote what the run keeps out of it |
| `ask.index_unavailable` | error | `reason` | No index in the data directory, a file there that cannot be read, or one that this version cannot read, opened before the call: the reason says which and what to do, build the index with `kb-mcp index`, or check the file's permissions or rebuild it; exit 1 |
| `search.fallback` | warning | `mode`, `reason` | The ask, by meaning, is ranked by words alone, as `serve`'s would be: the answer's note says why on stdout, and this, on stderr: no vectors, an endpoint that does not answer, a model of other weights |
| `rerank.request` | debug | `model`, `texts`, `characters`, `tokens` | A search's or an ask's first documents reranked: how many texts, how long in all, the tokens that the server counted; never their text |
| `rerank.fallback` | warning | `kind`, `reason` | A reranking fails, of kind `unanswered`, `refused` or `bad_answer`: the search keeps its order and says why; after a failure but a refusal, those of the next 30 seconds ask nothing and say nothing here |
| `http.get` | debug | `url`, `status`, `error`, `seconds` | Each request for the endpoint's list of models |
| `http.post` | debug | `url`, `status`, `error`, `seconds` | Each request for an embedding or a reranking |

## Spans

| Span | Kind | Attributes | What |
|---|---|---|---|
| `ask` | internal | `kb_mcp.command`, `kb_mcp.dry_run`, `kb_mcp.exit_status`, `kb_mcp.mode`, `kb_mcp.hits`, `kb_mcp.fallback`, `kb_mcp.reranked`, `kb_mcp.passages` | The run's root, as every command's, with what the ask adds to it: its mode, how many documents it found, whether it fell back, to words or by keeping its order not reranked, whether its first documents were reranked, and how many passages it quoted |
| `search.lexical` | internal | | A search by words, the documents named first |
| `search.semantic` | internal | | A search by meaning: the model connected once an index, the query embedded, the nearest chunks |
| `embeddings <model>` | client | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `server.address`, `server.port`, `error.type`, `gen_ai.usage.input_tokens` | An embedding by the GenAI conventions, its attempts included, and the tokens that the endpoint counted, if it did |
| `rerank <model>` | client | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `server.address`, `server.port`, `error.type`, `gen_ai.usage.input_tokens`, `kb_mcp.rerank.texts`, `kb_mcp.rerank.characters` | A reranking, its operation `rerank`, a name of this project's, as the GenAI conventions name none for reranking; how many texts, how long in all, and the tokens that the server counted, if it did |
| `GET` | client | `http.request.method`, `server.address`, `server.port`, `url.full`, `http.response.status_code`, `error.type` | The endpoint's list of models, by the HTTP conventions |
| `POST` | client | `http.request.method`, `server.address`, `server.port`, `url.full`, `http.response.status_code`, `error.type` | Each attempt at an embedding or a reranking, by the HTTP conventions |

## Instruments

| Instrument | Kind | Unit | Attributes | What |
|---|---|---|---|---|
| `kb_mcp.serve.fallbacks` | counter | `{fallback}` | `kb_mcp.mode` | The run's ask by meaning ranked by words alone, under the name that `serve`'s count has, as the tool keeps it; nothing when it is not |
| `kb_mcp.rerank.fallbacks` | counter | `{fallback}` | `kb_mcp.rerank.fallback` | The searches and asks not reranked, by why: a failure's kind, or `quiet` within 30 seconds of one |
| `gen_ai.client.operation.duration` | histogram | `s` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `server.address`, `server.port`, `error.type` | Each embedding and each reranking, its attempts and waits included, by the GenAI conventions |
| `gen_ai.client.token.usage` | histogram | `{token}` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `server.address`, `server.port`, `gen_ai.token.type` | The tokens that each answer of an embedding or a reranking counted, `input` by type, when the server counts them, by the GenAI conventions |
| `http.client.request.duration` | histogram | `s` | `http.request.method`, `server.address`, `server.port`, `http.response.status_code`, `error.type` | Each request, by the HTTP conventions |
