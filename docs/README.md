# Documentation

The pages of kb-mcp, sorted as [Diataxis](https://diataxis.fr/) sorts
documentation: by what you need from a page at the moment you open it. A tutorial is a
lesson, followed step by step to learn by doing; a how-to guide leads you to a goal you
already have; reference gives the facts to look up as you work; explanation says why
things are as they are. Each kind has its folder here. A page serves both those who use
the command and those who change its code, unless it is marked for contributors.

## Tutorials

- [Your first mirror](tutorials/first-mirror.md): install the command, mirror one
  Confluence space, build its index, and ask Claude Code a question that it answers from
  the mirror.
- [Your first change](tutorials/first-change.md), for contributors: the checks, then a
  subcommand written test first, its rule kept apart from its effects, two checks that
  refuse a mistake, and the reference generated again.

## How-to guides

- [Fetch through SSO on a managed machine](how-to/sso-machine.md): the settings, the
  sign-in in your browser and a first fetch, where the data must stay on the machine.
- [Bring every source up to date](how-to/refresh.md): `refresh`, one run of `fetch`,
  `prepare`, `index` and `embed`, recorded and resumed by its id, or each stage alone.
- [Upgrade from atlassian-offline-mcp](how-to/upgrade-from-atlassian-offline-mcp.md): a
  machine that runs the former name's 0.1.0 moved to kb-mcp on a clone of its data, which
  keeps every document and vector, and the old program kept as the way back until the end.
- [Add the work log](how-to/work-log.md): a folder of org files written as Markdown into the mirror
  beside Confluence and Jira, read in place, indexed and served to agents.
- [Add conversations](how-to/conversations.md): an archive of conversations, which another
  program writes, read in place, indexed and served to agents; the first use, the persons
  to join, and how to stop serving one.
- [Sign in with an API token kept by sops](how-to/api-token-with-sops.md): a token in
  place of the browser's session, encrypted at rest and given to the command in its
  environment alone.
- [Add a source](how-to/add-a-source.md), for contributors: a new source of documents, its
  package, its declaration, its table, its preparer and one line of the registry.
- [Shell completions](how-to/shell-completions.md): subcommands, options and their
  values completed by bash or zsh.
- [Coding agents](how-to/agents.md): the MCP server and the mirror's files, for Claude
  Code and VS Code Copilot.
- [Search, ask and read from the shell](how-to/search-from-the-shell.md): the tools'
  answers printed by `kb-mcp search`, `ask` and `read`, for a subagent with Bash alone, a
  script or a pipeline; paging by an answer's footer, and JSON for `jq`.
- [Serve the mirror to a local model](how-to/local-model.md): a model on this machine,
  offline, in Ollama or another OpenAI-compatible server, and a host that starts the
  MCP server for it: LM Studio, llama.cpp's web UI, Codex or Claude Code.
- [Embeddings](how-to/embeddings.md): search by meaning, with Ollama on this machine as
  the example of any OpenAI-compatible API; the model, the endpoint and the chunking; or
  words alone.
- [Rerank search with a local server](how-to/reranking.md): llama.cpp's `llama-server`
  on this machine reorders the first documents that `search` and `ask` find, once
  turned on; install it, check it, turn it on, and measure whether it helps.
- [Search the mirror with another engine](how-to/other-search-engines.md): the
  mirror's Markdown indexed by qmd, as the worked example, one collection per source,
  searched from the shell and by agents; its traps, and what an engine does not get.
- [Golden questions](how-to/golden-questions.md): questions about your own content, to
  measure with `eval` which search mode, model and chunking suit it.
- [Evaluate search on a Mac in one click](how-to/evaluate-on-macos.md): one script,
  opened from Finder, readies Ollama, the models and a reranking server, runs every
  evaluation with its progress and an analysis, and packs the results to share.
- [Observe runs with Grafana](how-to/observe-with-grafana.md): traces, metrics and logs
  in Grafana's LGTM container on this machine, with Podman or Docker.
- [Evaluate `ask` with agents](how-to/evaluate-with-agents.md), for contributors: golden
  questions put to Claude Code subagents, with `ask` and without it.

## Reference

- [Concepts](reference/concepts.md): the program's concepts, each defined once, and the
  code and the names that carry each.
- [Differences](reference/differences.md): where the code differs from a concept's
  definition, and whether that is a defect of the code or of the definition, an
  aspiration or an intended gap.
- [Entity-relationship views](reference/concepts-er.html): the concepts drawn with their
  relationships and cardinalities, in two views.
- [The edit gate](reference/edit-gate.md), for contributors: the project hook that checks
  each edit by Claude Code under `src/kb_mcp/` against the concepts and the names to
  avoid, its three rules, its messages and exit codes, and its tree mode for CI.
- [Commands](reference/commands.md): what the command and each subcommand say with
  `--help`, and the exit statuses; generated from the parser.
- [Settings](reference/settings.md): each setting's key, variable, type, default and
  meaning, which layer wins, and the variables read besides; generated from the
  settings' model.
- [Data layout](reference/data-layout.md): what each part of the program writes and
  reads under the data directory and in the log folder.
- [The conversation archive](reference/conversation-archive.md): the format of the files
  that another program writes from a messaging system, and that a source of the `chat`
  connector reads.
- [The MCP server's tools and prompts](reference/mcp-tools.md): what `serve` offers
  agents, with each tool's and each prompt's parameters.
- [Telemetry](reference/telemetry/README.md): the log file, its fields and levels, the
  settings and variables, and what every command records. Then a page per command for
  what it records besides: [`ask`](reference/telemetry/ask.md),
  [`check`](reference/telemetry/check.md),
  [`completion`](reference/telemetry/completion.md),
  [`doctor`](reference/telemetry/doctor.md), [`embed`](reference/telemetry/embed.md),
  [`eval`](reference/telemetry/eval.md),
  [`eval-agents`](reference/telemetry/eval-agents.md),
  [`eval --depth`](reference/telemetry/eval-rerank.md),
  [`fetch`](reference/telemetry/fetch.md),
  [`index`](reference/telemetry/index.md), [`login`](reference/telemetry/login.md),
  [`model`](reference/telemetry/model.md), [`prepare`](reference/telemetry/prepare.md),
  [`read`](reference/telemetry/read.md), [`refresh`](reference/telemetry/refresh.md),
  [`reranker`](reference/telemetry/reranker.md),
  [`search`](reference/telemetry/search.md) and [`serve`](reference/telemetry/serve.md).

## Explanation

- [Internals](explanation/internals.md): how the site becomes answers, stage by stage,
  and how a page edited on the site reaches the index, its vectors and the server.
- [Trade-offs](explanation/trade-offs.md): each decision of the design, why it was
  taken, what it costs, the alternative rejected and the plan that settled it.
- [The code's layout](explanation/code-layout.md), for contributors: the contexts, the
  layers within each, the contracts that keep them, the records and the classes that
  stay dataclasses, and where a new module goes.
- [A walkthrough of the code](explanation/code-walkthrough.md), for contributors: one
  `fetch`, `prepare`, `index` and `embed` of a Confluence space, then one `search` by an
  agent, followed through the functions and classes of `src/` that take each step.
- [Sources](explanation/sources.md): why a source is a declaration of its stages rather
  than a bundle, how the registry composes the settings and commands, what every source's
  documents share, and why the work log is read in place.
- [Credentials](explanation/credentials.md): the browser session, the API token and the
  embedding endpoint's key: where each is kept and sent, what agents get, what is never
  logged, and what none of it guards against.
- [Observability](explanation/observability.md): why the logs may hold titles, why
  telemetry is off by default and stays on this machine, and how secrets stay out of
  every sink.
- [The MCP surface](explanation/mcp-surface.md): what the server says to agents, which
  practice each choice follows, and whether `ask` helps them.
- [Local models](explanation/local-models.md): which model a laptop can run as an agent
  over the mirror, and why: what it must do, what fits in memory, what makes it fast or
  slow, and what the published measures say.
- [Chunking](explanation/chunking.md): how documents are cut into chunks for search by
  meaning, and how the four chunkings were compared.
- [Evaluating search](explanation/search-evaluation.md): how the embedding model was
  chosen, how ranking by words, by meaning or by both is measured and read, what an
  answer costs, and the default rules that keep a setting unless a challenger qualifies.
- [Reranking](explanation/reranking.md): how a server on this machine reorders the first
  documents found, why only those, what a search does when it fails, why it is off by
  default, and the default rule that says whether to turn it on.

## Elsewhere in the repository

- [The README](../README.md): what the command does and needs, and its first command.
- [Instructions for coding agents](../AGENTS.md), for contributors: the workflow, the
  checks, the rules that keep the concepts, the core concepts in brief, the layout and
  the sandbox's credentials.
- [The sandbox corpus](../sandbox/README.md), for contributors: the fictional company
  seeded into the sandbox site to evaluate search, and the facts its pages share.
- [The proof test](../spikes/README.md), for contributors: plan 001's probe of reading
  Atlassian Cloud through a browser session.
