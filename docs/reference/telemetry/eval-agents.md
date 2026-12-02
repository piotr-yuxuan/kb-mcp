# eval-agents

What `eval-agents` records, besides what every command does ([README](README.md)). Each
step is a run of its own, named `eval-agents` in its log file, its root span and
`kb_mcp.command`; its `run.start` names the step among the arguments given, but a call's
JSON and an answer's, which carry the question and quote the mirror: each reads
`[not logged]` in its place, the runs' directory keeping it. The agents run `call` and
`answer`, once a call each, so each call is a trace of its own. The server that `call`
starts, as `prepare` starts each surface's to list its tools, is a `serve` of its own,
which records what [serve.md](serve.md) lists; the client passes the trace's context in
each request, so the server's spans join the call's trace when both send telemetry. The
step's own events hold ids, counts and seconds: the runs' directory keeps the questions,
the calls and the answers.

On a terminal, `grade` shows its task `runs`, each run judged by its id.

## Events

| Event | Level | Fields | When |
|---|---|---|---|
| `eval.agent.prepared` | info | `runs`, `model` | `prepare` wrote its runs: how many, and the agents' model, by its alias |
| `eval.agent.call` | info | `agent_run`, `tool`, `status`, `tokens`, `seconds` | A call through the bridge: the run's id, the tool, `answered`, `refused` by the tool, `timeout` or `failed`, the estimated tokens handed over, and the seconds, the server's start included |
| `eval.agent.answered` | info | `agent_run` | An answer is kept |
| `eval.agent.run` | debug | `agent_run`, `question_id`, `surface`, `model`, `outcome`, `reason`, `calls`, `tokens`, `model_tokens`, `seconds` | `grade` judged a run: its question's id, `A` or `B`, the model that the harness reported, `success`, `failure`, `no result` or `pending` and why, the calls by tool, the tokens handed over and the model's, the calls' seconds |
| `eval.agent.graded` | info | `counted`, `pairs`, `left_out`, `keeps_ask` | `grade` is done: the runs by outcome; the questions in the tests, those held, whose runs attempted without a result count as failures; those left out, a run of theirs never attempted, its calls refused before any server started; whether `ask` stays among the default tools, or null, no verdict, when no question is in the tests. A question with a run pending is in neither count |
| `eval.agent.refused` | error | `reason` | A step refused what it was given, by the field at fault: a golden file, one not UTF-8, named with how to save it, one with a ref that names several documents, named before the refs to choose from, or one of which no question with an expected document is left once those whose expected ref names no document of the index are skipped, a sample, a directory, a call, an answer, or a file of the runs' directory; exit 2. The agent reads it on stderr |
| `eval.agent.not_prepared` | error | `reason` | A surface's server listed nothing: why, the seconds that passed or how the server failed, such as its connection closed, and to check it with `kb-mcp doctor`, then that `kb-mcp serve` starts; exit 1 |
| `eval.agent.past_estimates` | error | `times`, `handed`, `model_tokens`, `hint` | The runs graded spent past twice the estimates, in tokens handed over or the model's: stop them and set the estimates from these; exit 1 |

## Spans

| Span | Kind | Attributes | What |
|---|---|---|---|
| `eval.agent.call` | internal | `kb_mcp.surface`, `gen_ai.tool.name`, `kb_mcp.status` | A call through the bridge: the run's surface, the tool, the call's status as `eval.agent.call` says it; the server started, called and stopped within |
| `MCP send <method>` | client | `mcp.method.name`, `jsonrpc.request.id`, `error.type`, `rpc.response.status_code` | The MCP SDK's: a request to the server, such as `server/discover` and `tools/list`; `error.type` the code of an error answered |
| `MCP send tools/call <tool>` | client | `mcp.method.name`, `jsonrpc.request.id`, `error.type`, `rpc.response.status_code` | The MCP SDK's: the call of a tool |

## Instruments

| Instrument | Kind | Unit | Attributes | What |
|---|---|---|---|---|
| `kb_mcp.eval.agent.calls` | counter | `{call}` | `kb_mcp.surface`, `gen_ai.tool.name`, `kb_mcp.status` | Each call through the bridge, by surface, tool and status |
| `kb_mcp.eval.agent.call.duration` | histogram | `s` | `kb_mcp.surface`, `gen_ai.tool.name` | How long each call took, its server's start included |
| `kb_mcp.eval.agent.tokens` | histogram | `{token}` | `kb_mcp.surface`, `gen_ai.tool.name` | The estimated tokens that each call handed over |
| `kb_mcp.eval.agent.runs` | counter | `{run}` | `kb_mcp.surface`, `kb_mcp.outcome` | The runs that `grade` judged, by surface and outcome; each `grade` counts every run again |
