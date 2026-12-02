# Evaluate `ask` with agents

Whether `ask` helps agents, or confuses them, is measured by putting golden questions to
Claude Code subagents on two surfaces: A, the four tools of plan 006, and B, the five
with `ask`. [The MCP surface](../explanation/mcp-surface.md) says what this measures and
its limits. This guide is the procedure, for the session that orchestrates the
subagents; it spends that session's subscription, so the user says when it runs.

## What it needs

The index the server answers from, and a golden file, as for `eval`
([golden questions](golden-questions.md)): a question whose expected ref names no
document of the index is skipped, and `prepare` names it, then says how to bring the
index up to date. The server that the bridge starts
reads the same settings as the commands below: run them all from one shell. By default
it searches in hybrid mode, so the endpoint must serve the model, Ollama or any other
OpenAI-compatible API, and the index built by meaning ([embeddings](embeddings.md));
else `ask` answers by words and says so in its answer. Neither `calls/` nor
`results.json` keeps that, but
the server's own log file does, `serve-<start>-<pid>.jsonl` in `logs.dir`, by the
warning `search.fallback`, and with telemetry on the counter `kb_mcp.serve.fallbacks`
counts it ([serve](../reference/telemetry/serve.md)). Run `model check` before the runs,
and look for `search.fallback` in those files after them. `search_mode = "lexical"`
measures words alone. Reranking is off by default; with `enabled = true` under
`[rerank]`, the reranking server must be running ([reranking](reranking.md)), else
answers keep their order and say "Not reranked", which the warning `rerank.fallback`
and the counter `kb_mcp.rerank.fallbacks` record: run `reranker check` before the runs
too.

An embedding endpoint off this machine takes the consent of each invocation that sends
it the mirror's text, never of a step before ([services](../reference/concepts.md#service)).
`prepare` refuses one without `--allow-remote-embeddings`, which reaches only the servers
that it starts itself to list the tools; it writes the consent into no file, and
`runs.json` says, by `remote_embeddings`, that the calls need it. Each call is then
refused, exit 2, unless given `--allow-remote-embeddings` on its own command line, which
the prompts' bridge command does not hold. The person running the evaluation, and only
they, gives it, in the instructions to each subagent, batch by batch, as the next step
says; else keep the endpoint on this machine. A call refused for want of it names no
flag: it tells the agent to stop and answer with `"found": false`, and leaves its run
without a result. A directory prepared with `--allow-remote-embeddings` before the
consent was given per call holds it in its server's command: prepare it again, since
each of its calls is refused, logged `outdated`, and gives no result.

## Prepare the runs

The pilot first, of six questions, twelve runs:

```bash
kb-mcp eval-agents prepare golden.yaml --out pilot --model haiku --sample 6
```

`prepare` says the runs, their bound (12 calls of 60 seconds each, at most) and what
they are estimated to cost, then asks; `--dry-run` says it and writes nothing. It
refuses a directory that is not new or empty, or that is synchronised or inside a git
working tree. It writes `runs.json`, the runs in the order to run them, each question on
both surfaces, each surface first for every other question; and `prompts/<run>.md`,
each run's prompt: the rules, the question, the server's instructions and tools as
`serve --tools` lists them for the run's surface, the bridge's command and the answer's
schema. The same golden file and seed give the same runs. Questions not held come last;
`--sample` draws from the others alone, and `prepare` says how many it left out.

## Run each one with a subagent

For each run of `runs.json`, in order, in batches of at most ten, start one subagent of
the model that `runs.json` names (`haiku` or `sonnet`), by the Agent tool or a
workflow's agent, allowed no tool but Bash, and told only:

> Read `<the run's prompt file>` and do exactly what it says.

For runs whose `runs.json` says `"remote_embeddings": true`, and only once the person
running the evaluation has chosen to send the mirror's text off this machine, each
subagent is told instead, these two sentences replacing the one above:

> Read `<the run's prompt file>` and do exactly what it says. Add
> `--allow-remote-embeddings` right after `call` in every bridge command.

The prompt tells the subagent to answer from the tools alone, through the bridge, at
most twelve calls, and to end with the answer command. The bridge,
`eval-agents call DIR RUN TOOL JSON`, starts the server that the run names, makes one
call, logs it in `calls/<run>.jsonl` and prints the answer alone; it refuses a call of a
tool that the run's surface lacks, arguments that are not one JSON object, a call past
the twelfth, saying to answer now, and a call without the consent that `runs.json` says
its server needs, which it logs as `unconsented`. `eval-agents answer DIR RUN JSON`
keeps the answer, read strictly; a refused answer names the field at fault and may be
sent once more, and a second refusal is kept as the agent's failure. Neither asks
anything.

When the subagent ends, write `harness/<run>.json`, and nothing else:

```json
{"status": "returned", "model": "<the model id the harness reports>", "tokens": 70000}
```

`status` is `returned` when the subagent ended on its own, `failed` when the harness
failed it, and `invalid` when its transcript shows anything but reading its prompt file
and running the bridge and the answer command. `model` and `tokens` are the harness's,
when it reports them; leave them out otherwise. Three failures in a row stop the runs.

## Grade after each batch

```bash
kb-mcp eval-agents grade pilot --yes
```

`grade` reads the call logs, the answers and the harness files, refuses one not as its
steps or the above write it, naming the file and the field (repair or remove that file,
and mark its run `invalid`, before grading again), and grades each answer: citation
recall and precision, quotes grounded in the documents that their refs name, and
evidence quoted. A quote is grounded when the document that its ref names holds it,
read as evidence is read: Markdown's escapes and marks aside, links and images as their
words, one case, whole words. A ref that names no document, or several, such as an id
that a page and an issue share, is an unresolved citation: it cites no document and
grounds no quote, and the grading goes on. A run succeeds when its answer says the base
holds it, every quote is grounded, and each expected document's evidence is within a
quote. On a question not held, `expected: []`, it succeeds when the agent declines: its
answer says `"found": false`, and at least one of its calls was answered, so that declining
without looking fails. These runs are in no test, so they cannot move the verdict on `ask`;
`grade` says how many declined, of those attempted, on each surface:

```
declined: A 6 of 8, B 7 of 8
```

A run returned without an answer kept is a failure. One `failed` or `invalid`,
or whose call timed out or failed, was attempted and gave no result: it counts as a
failure of its surface. One whose call lacked the consent, or was of runs prepared
before it was given per call, was never attempted: its question leaves the tests, on
both surfaces, counted as left out. A question with a run still pending waits for it.
It writes `results.json`, of ids and numbers, the prompts' SHA-256 and the models
reported, never a question's text, and says the runs by outcome, the questions in the
tests and those left out, B against A on success, calls and tokens handed over, each
with its interval, and whether `ask` stays among the default tools, with the runs
without a result that it counted as failures on each surface:

```
ask stays among the default tools; runs without a result, counted as failures: A 1, B 0
```

With no question in the tests, it says `no verdict on ask`. `--detail detailed` adds
each run. It exits 1 when the runs spent past twice their estimates: stop; the
estimates change through a plan, from what was spent.

```bash
kb-mcp eval-agents --format json grade pilot --yes
```

## After the pilot

The estimates of `evaluation/__init__.py` change through a plan, from the pilot's
calls, tokens handed over and model tokens. Then prepare the runs that decide, each
model in its own directory:

```bash
kb-mcp eval-agents prepare golden.yaml --out haiku-runs --model haiku --sample 25
```

```bash
kb-mcp eval-agents prepare golden.yaml --out sonnet-runs --model sonnet --sample 5
```

Haiku's 50 runs decide by the rule; Sonnet's 10 show the direction for a stronger agent,
and are reported only.

## The runs' directory

| Path | Written by | Holds |
|---|---|---|
| `runs.json` | `prepare` | the runs, their bound, the server's command, whether its calls need the consent to remote embeddings, what grades each question |
| `prompts/<run>.md` | `prepare` | the run's prompt, with its question |
| `calls/<run>.jsonl` | `call` | each call: tool, arguments, estimated tokens answered, seconds, status (`answered`, `refused` by the tool, `timeout`, `failed`, or, refused before any server started, `unconsented` or `outdated`) |
| `answers/<run>.json` | `answer` | the answer kept |
| `harness/<run>.json` | the orchestrator | status, model and tokens as the harness reports them |
| `results.json` | `grade` | ids and numbers, never a question's text |

## What the steps record

Each step is a run of `eval-agents`, with its log file and, once telemetry is on, its
trace, as [its page](../reference/telemetry/eval-agents.md) lists: each call says its
run, tool, status, the tokens handed over and its seconds, and `grade` each run's
outcome. `call` and `answer` read the settings of the shell that runs the agents for
this alone: where their logs and telemetry go. With telemetry on, each first says so on
stderr, `telemetry: on, to <endpoint> (<layer>)`, as every command does, which the agent
reads with the answer, and waits half a second at most for the endpoint. Neither a
call's JSON nor an answer's is logged: the runs' directory keeps them. With
[Grafana](observe-with-grafana.md), the dashboard `eval-agents` shows the calls, their
tokens and time by surface, and the runs judged by outcome.
