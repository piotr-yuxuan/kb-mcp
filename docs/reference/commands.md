# Commands

What the command says with `--help`, then each of its subcommands, and each step of one,
as the parser declares them; then the exit statuses. This page is generated from the
code by `uv run python -m tests.reference_pages`, and `tests/test_reference.py` fails
while it differs: change a subcommand's declaration in
[`cli/options/`](../../src/kb_mcp/cli/options/), then run that command;
never edit the page.

With no arguments, the command serves MCP on stdio, as `serve` does: that is how agents
start it ([`main`](../../src/kb_mcp/cli/main.py)). A flag that overrides
a setting does so for its run alone, the strongest of the layers that
[the settings](settings.md) describe. Help is shown here 88 columns wide and without
colour; `~` stands for the home directory, and `<log directory>` for the platform's
folder of logs.

## `kb-mcp`

```text
usage: kb-mcp [-h] [--version] command ...

An offline mirror of Confluence, Jira Cloud and a work log, served to coding agents
over MCP.

positional arguments:
  command
    check        validate the settings and where the data directory is
    completion   print the code that completes the command in bash and zsh
    doctor       check the machine and each sign-in
    embed        give the index's chunks their vectors, then prune the vector cache
    eval         measure search and ask on golden questions, by mode, model and
                 chunking, or depth
    eval-agents  evaluate ask through agents: prepare their runs, bridge their calls,
                 grade
    fetch        bring what changed in each source into its store
    index        update the search index of the mirror's words to what changed
    login        sign in once, in a Chrome window, for a source or each one configured
    model        check the embedding model and its endpoint
    prepare      turn what each source holds into the Markdown mirror
    refresh      bring each source, the mirror, the index and its vectors up to date:
                 one run
    reranker     check the reranking server and its model
    serve        serve the mirror over MCP on stdio
    search       print what the tool search answers
    ask          print what the tool ask answers
    read         print what the tool read answers

options:
  -h, --help     show this help message and exit
  --version      show the version

The commands that write under the data directory (embed, eval, eval-agents, fetch,
index, login, prepare, refresh) first say what they will do, with the command to copy,
then ask; --yes, or --dry-run where taken, runs them without asking, and with no
terminal to ask on, they are refused. Exit statuses: 0 done; 1 something failed (a
document, a file, a check, the endpoint), or the question was declined; 2 refused
before acting: settings, options or input, or no terminal to ask on; 3 sign in again:
no session saved, it no longer holds, or the site refused the API token; 130 stopped
by Ctrl-C.
```

## `check`

```text
usage: kb-mcp check [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}] [--format {text,json}]
                    [--detail {short,detailed}]

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it

With --format json: settings, secrets masked; layers, the layer of each setting that
one gave; ignored, each value ignored, with its setting, layer and why.
```

## `completion`

```text
usage: kb-mcp completion [-h] [-q | -v | --log-level {debug,info,warning,error}]

Print the code that completes the command in bash and zsh. Add eval "$(kb-mcp
completion)" to ~/.bashrc, or to ~/.zshrc after compinit.

options:
  -h, --help            show this help message and exit
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
```

## `doctor`

```text
usage: kb-mcp doctor [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                     --log-level {debug,info,warning,error}] [--format {text,json}]
                     [--detail {short,detailed}]

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it

With --format json: a list of checks, each with its name, what it found, and its
state: well, failed, or sign in again.
```

## `embed`

```text
usage: kb-mcp embed [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}] [--format {text,json}]
                    [--detail {short,detailed}] [-y] [--allow-remote-embeddings]

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine

With --format json: `run`, the run's id, which refresh --resume takes, but for a run
whose data directory does not exist, which records nothing, as its text says after the
id; `ending` (done, failed, interrupted); `counts`, null when nothing was filled:
`index`, its path; `model`, the one that embedded; `chunks`, those that the index
holds; `documents`, its documents; `skipped`, how many files it lacks; `added` and
`removed`, the chunks; `embedded`, the texts embedded now; `found`, those that the
vector cache held; `unchanged`, whether nothing was written; `pruned`, what the prune
of the vector cache kept and deleted, or why it did not prune; `problems`, each
document with a chunk refused and each file that the index lacks, or why nothing was
filled, and `warnings`, a mirror changed since the index, each with its `where` and
`reason`.
```

## `eval`

```text
usage: kb-mcp eval [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                   --log-level {debug,info,warning,error}] [--format {text,json}]
                   [--detail {short,detailed}] [-y] [--allow-remote-embeddings]
                   [--model MODEL]
                   [--chunking {sections,windows,section-paths,small-to-big}]
                   [--depth DEPTH] [--sample SAMPLE] [--seed SEED]
                   golden

positional arguments:
  golden                a YAML file of golden questions

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine
  --model MODEL         a model to evaluate, as the endpoint names it; by default, the
                        setting
  --chunking {sections,windows,section-paths,small-to-big}
                        a chunking to evaluate; by default, every one
  --depth DEPTH         documents reranked, as one arm, on the setting's model and
                        chunking, in place of the indexes; the default rule weighs 10,
                        20, 30, 50
  --sample SAMPLE       this many questions, chosen by the seed; else all
  --seed SEED           the sample's seed

With --format json: indexes, each model's and chunking's measures of search and ask by
mode and group, with its ranks, times, costs and warnings, and the documents that it
indexed, by source and type, and their digest; not_held, the ids of the questions
without an answer; verdicts, the default rules' verdicts, the search mode's for each
model and chunking, then the chunking's for each model, then the embedding model's for
each chunking of two models or more, each arm a model in a mode; with --depth, arms in
place of indexes, each depth's measures of search and ask by group, with its ranks,
times, tokens and Recall@N, and the questions whose reranking failed, measured in
their order not reranked, depth 0 that order, and verdicts, the default rule's on the
reranking depth; skipped, the golden questions left out, each with its ref and why;
results, the file that keeps them.
```

## `eval-agents`

```text
usage: kb-mcp eval-agents [-h] [-q | -v | --log-level {debug,info,warning,error}]
                          [--format {text,json}] [--detail {short,detailed}]
                          step ...

positional arguments:
  step
    prepare             write each run's prompt, and runs.json
    call                call a tool for a run, and print its answer
    answer              keep a run's answer, once
    grade               grade the runs, and judge ask; keep the results

options:
  -h, --help            show this help message and exit
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it

Its options of output come before the step. With --format json: prepare, the runs
written and the golden questions skipped; call, the answer; answer, the answer kept;
grade, each run's outcome, the verdict on ask and the runs counted.
```

## `eval-agents prepare`

```text
usage: kb-mcp eval-agents prepare [-h] [--config CONFIG] [--data-dir DATA_DIR] [-y]
                                  [--allow-remote-embeddings] --out OUT
                                  --model {haiku,sonnet} [--sample SAMPLE]
                                  [--seed SEED] [--dry-run]
                                  golden

positional arguments:
  golden                a YAML file of golden questions

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -y, --yes             run without asking first, as a script does
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine
  --out OUT             the runs' directory, new or empty
  --model {haiku,sonnet}
                        the agents' model, by its alias
  --sample SAMPLE       this many questions, chosen by the seed; else all
  --seed SEED           the sample's seed
  --dry-run             say what would be prepared, and write nothing
```

## `eval-agents call`

```text
usage: kb-mcp eval-agents call [-h] [--config CONFIG] [--data-dir DATA_DIR]
                               [--allow-remote-embeddings]
                               directory run tool arguments

positional arguments:
  directory             the runs' directory
  run                   the run's id
  tool                  the tool's name
  arguments             the tool's arguments, as one JSON object

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine
```

## `eval-agents answer`

```text
usage: kb-mcp eval-agents answer [-h] [--config CONFIG] [--data-dir DATA_DIR]
                                 directory run answer

positional arguments:
  directory            the runs' directory
  run                  the run's id
  answer               the answer, as one JSON object

options:
  -h, --help           show this help message and exit
  --config CONFIG      the settings file
  --data-dir DATA_DIR  the data directory, overriding the settings
```

## `eval-agents grade`

```text
usage: kb-mcp eval-agents grade [-h] [--config CONFIG] [--data-dir DATA_DIR] [-y]
                                directory

positional arguments:
  directory            the runs' directory

options:
  -h, --help           show this help message and exit
  --config CONFIG      the settings file
  --data-dir DATA_DIR  the data directory, overriding the settings
  -y, --yes            run without asking first, as a script does
```

## `fetch`

```text
usage: kb-mcp fetch [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}] [--format {text,json}]
                    [--detail {short,detailed}] [-y] [--dry-run] [--space SPACE]
                    [--since SINCE] [--until UNTIL] [--max-file-mb MAX_FILE_MB]
                    [--project PROJECT]
                    [{confluence,jira,worklog} ...]

positional arguments:
  {confluence,jira,worklog}
                        the sources to fetch, given together; by default each one
                        configured

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --dry-run             say what a run would fetch, and fetch nothing

confluence:
  Confluence, on the Atlassian site: the pages and blog posts of its spaces, with
  their files: each space listed whole.

  --space SPACE         a space key, in place of the setting's; repeat for more

jira:
  Jira, on the Atlassian site: the issues of its projects, with their comments and
  files: each project searched by update time, read whole every 7 days for what it
  no longer holds.

  --project PROJECT     a project key, in place of the setting's; repeat for more

worklog:
  The user's work log: org files read in place, never written: its folder, read
  whole, in place.

several sources:
  The options of confluence, jira.

  --since SINCE         12h, 7d, 6mo, an ISO date or time, or all; by default, each
                        scope's last fetch
  --until UNTIL         12h, 7d, or an ISO date or time, excluded; by default, now
  --max-file-mb MAX_FILE_MB
                        the largest file kept, in MiB; 50 by default

With --format json: `run`, the run's id, which refresh --resume takes, but for a dry
run, which records nothing, as its text says after the id; `exit_status`, the run's;
`sources`, a row per source taken, in the registry's order, each with its `source`,
its `ending` (done, failed, sign in again, interrupted, not run), its `counts`, null
when it gave none, and its `problems` and `warnings`, each with its `where` and
`reason`, a scope, a document or a file and why it failed. Confluence's and Jira's
counts: each count by its name, of what the fetch did, or with --dry-run would do;
`windows`, each scope's: its `scope`, by its source, type and key, its `start`, `end`
and `reason`, and its `coverage`, extended, capped at a failure, held, or null when
not written; `dry_run`, whether the fetch only planned. The work log's: `documents`,
those read; `new` and `changed`, of another revision; `gone`, those that a read
without a problem no longer found; `html`, the HTML transcripts left out; `held_back`,
by each problem's place, what keeps its last copy.
```

## `index`

```text
usage: kb-mcp index [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}] [--format {text,json}]
                    [--detail {short,detailed}] [-y] [--rebuild]

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --rebuild             build the index whole, keeping nothing of it

With --format json: `run`, the run's id, which refresh --resume takes, but for a run
whose data directory does not exist, which records nothing, as its text says after the
id; `ending` (done, failed, interrupted); `counts`, null when nothing was built:
`types`, the documents held by type, `sections`, `persons`, the join's `count`, the
names `ambiguous`, the aliases `unused` and those `proposed`, the documents `copied`,
`added`, `replaced` and `removed`, `awaiting`, those awaiting vectors, null when the
index names no model, `unchanged`, whether nothing was written, `rebuilt`, why the
index was rebuilt whole, if it was, and `index`, its path; `problems`, each file
skipped, or why nothing was built, and `warnings`, each alias that may join two
identities, each name that could be several persons and each alias that changed
nothing, each with its `where` and `reason`.
```

## `login`

```text
usage: kb-mcp login [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}] [--format {text,json}]
                    [--detail {short,detailed}] [-y] [--chrome CHROME]
                    [--keep-extensions]
                    [{confluence,jira}]

positional arguments:
  {confluence,jira}     the source whose site to sign in to; by default each one in
                        use

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --chrome CHROME       Chrome's executable, where the chrome channel fails
  --keep-extensions     let Chrome load extensions, for SSO

With --format json: a list, a row per site signed in to: site, the site; session, the
folder that keeps its session.
```

## `model`

```text
usage: kb-mcp model [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}] [--format {text,json}]
                    [--detail {short,detailed}] [--allow-remote-embeddings]
                    {check} [name]

positional arguments:
  {check}
  name                  the model to check; by default, the setting

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine

With --format json: name and dimensions, the model's; url, the endpoint; digest, the
model's, empty when the endpoint reports none.
```

## `prepare`

```text
usage: kb-mcp prepare [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                      --log-level {debug,info,warning,error}] [--format {text,json}]
                      [--detail {short,detailed}] [-y] [--dry-run]
                      [{confluence,jira,chat,worklog} ...]

positional arguments:
  {confluence,jira,chat,worklog}
                        the sources to prepare, given together; by default those that
                        keep a store, and each one read in place that is configured

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --dry-run             count what a run would write and remove, where a source can
                        tell; write nothing

confluence:
  Confluence, on the Atlassian site: the pages and blog posts of its spaces, with
  their files: each space listed whole.

jira:
  Jira, on the Atlassian site: the issues of its projects, with their comments and
  files: each project searched by update time, read whole every 7 days for what it
  no longer holds.

chat:
  Conversations: an archive that another program writes, read in place, never
  written: each conversation read whole, in place.

worklog:
  The user's work log: org files read in place, never written: its folder, read
  whole, in place.

With --format json: `run`, the run's id, which refresh --resume takes, but for a dry
run, which records nothing, as its text says after the id; `exit_status`, the run's;
`sources`, a row per source taken, in the registry's order, each with its `source`,
its `ending` (done, failed, interrupted, not run), its `counts`, null when it gave
none, as a dry run of Confluence or Jira, which counts nothing, and its `problems` and
`warnings`, each with its `where` and `reason`; a warning of Confluence or Jira may be
what it could not read of the other source's, which fails nothing of its own.
Confluence's and Jira's counts: `documents`, how many it prepared; `converted`, the
conversions pandoc ran, and `reused`, those the cache gave, a document's file and a
space's tree being one each; `changes`, the files `written`, `unchanged` and
`removed`; `unsupported`, what the mirror does not show, by name. The conversations':
the files `written`, `unchanged` and `removed`, always 0, then the `conversations`
that it took and their `documents`. The work log's: `documents`, `converted`, `reused`
and `changes`, as theirs; `held_back`, by each problem's place, what keeps its last
copy; in a dry run, `documents` and `to_remove`, the files that a run would remove,
what pandoc would convert not counted.
```

## `refresh`

```text
usage: kb-mcp refresh [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                      --log-level {debug,info,warning,error}] [--format {text,json}]
                      [--detail {short,detailed}] [-y] [--allow-remote-embeddings]
                      [--resume RUN_ID] [--space SPACE] [--since SINCE]
                      [--until UNTIL] [--max-file-mb MAX_FILE_MB] [--project PROJECT]
                      [{confluence,jira,worklog} ...]

positional arguments:
  {confluence,jira,worklog}
                        the sources to refresh, given together; by default each one
                        configured

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it
  -y, --yes             run without asking first, as a script does
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine
  --resume RUN_ID       run again the units of this run that did not end done, by its
                        configuration

confluence:
  Confluence, on the Atlassian site: the pages and blog posts of its spaces, with
  their files: each space listed whole.

  --space SPACE         a space key, in place of the setting's; repeat for more

jira:
  Jira, on the Atlassian site: the issues of its projects, with their comments and
  files: each project searched by update time, read whole every 7 days for what it
  no longer holds.

  --project PROJECT     a project key, in place of the setting's; repeat for more

worklog:
  The user's work log: org files read in place, never written: its folder, read
  whole, in place.

several sources:
  The options of confluence, jira.

  --since SINCE         12h, 7d, 6mo, an ISO date or time, or all; by default, each
                        scope's last fetch
  --until UNTIL         12h, 7d, or an ISO date or time, excluded; by default, now
  --max-file-mb MAX_FILE_MB
                        the largest file kept, in MiB; 50 by default

One run of fetch, prepare, index and embed, recorded under <data>/runs/<run id>/:
fetch and prepare a unit per source, a source's prepare only once its fetch is done;
index and embed over the whole. --resume runs again the units of a run, any command's,
that did not end done, by the configuration that it recorded. With --format json:
`run`, the run's id; `exit_status`, the run's; `units`, each unit's last entry, in the
order in which they run: its `stage`, its `source`, null for index and embed, its
`ending` (done, failed, sign in again, interrupted, not run), its `counts`, as its
stage's command writes them, its `problems` and `warnings`, and `invocation`, when the
invocation that gave it started.
```

## `reranker`

```text
usage: kb-mcp reranker [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                       --log-level {debug,info,warning,error}] [--format {text,json}]
                       [--detail {short,detailed}]
                       {check} [name]

positional arguments:
  {check}
  name                  the model to check; by default, the setting

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the result as text, or as one JSON document
  --detail {short,detailed}
                        write what matters of the result, or all of it

With --format json: model, the one checked; url, the server; served, the models that
it lists; answering and unrelated, the probe's scores; depth and seconds, a request of
rerank.depth texts as long as a search sends, timed.
```

## `serve`

```text
usage: kb-mcp serve [-h] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                    --log-level {debug,info,warning,error}]
                    [--allow-remote-embeddings]
                    [--tools ask,search,read,browse,status] [--rerank | --no-rerank]

options:
  -h, --help            show this help message and exit
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine
  --tools ask,search,read,browse,status
                        the tools to serve, comma-separated; by default, every one
  --rerank              rerank through the reranking server, whatever the settings say
  --no-rerank           search without the reranking server, whatever the settings say
```

## `search`

```text
usage: kb-mcp search [-h] [--sort {relevance,updated,created}] [--limit LIMIT]
                     [--filter KEY=VALUE] [--cursor CURSOR] [--config CONFIG]
                     [--data-dir DATA_DIR] [-q | -v |
                     --log-level {debug,info,warning,error}] [--format {text,json}]
                     [--allow-remote-embeddings]
                     [query]

positional arguments:
  query                 the words; none lists by --sort updated or created

options:
  -h, --help            show this help message and exit
  --sort {relevance,updated,created}
                        the order; by default, the tool's
  --limit LIMIT         at most this many hits; by default, the tool's
  --filter KEY=VALUE    narrow as the tool's filters do, each key once, such as
                        scope=space:ENG
  --cursor CURSOR       the cursor that the previous answer ended with
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the answer as text, or as one JSON document
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine

With --format json: tool, the tool's name; text, its answer, as printed without it.
```

## `ask`

```text
usage: kb-mcp ask [-h] [--max-passages MAX_PASSAGES] [--filter KEY=VALUE]
                  [--cursor CURSOR] [--config CONFIG] [--data-dir DATA_DIR] [-q | -v |
                  --log-level {debug,info,warning,error}] [--format {text,json}]
                  [--allow-remote-embeddings]
                  question

positional arguments:
  question              the question, in words

options:
  -h, --help            show this help message and exit
  --max-passages MAX_PASSAGES
                        at most this many passages; by default, the tool's
  --filter KEY=VALUE    narrow as the tool's filters do, each key once, such as
                        scope=space:ENG
  --cursor CURSOR       the cursor that the previous answer ended with
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the answer as text, or as one JSON document
  --allow-remote-embeddings
                        let this run send the mirror's text to an embedding endpoint
                        off this machine

With --format json: tool, the tool's name; text, its answer, as printed without it.
```

## `read`

```text
usage: kb-mcp read [-h] [--section SECTION] [--offset OFFSET] [--find FIND]
                   [--max-chars MAX_CHARS] [--config CONFIG] [--data-dir DATA_DIR]
                   [-q | -v | --log-level {debug,info,warning,error}]
                   [--format {text,json}]
                   ref

positional arguments:
  ref                   the document, as answers cite it, such as jira:PRB-12

options:
  -h, --help            show this help message and exit
  --section SECTION     this section alone
  --offset OFFSET       from this character on
  --find FIND           words: from where they are best held, not with --offset
  --max-chars MAX_CHARS
                        at most this many characters; by default, the tool's
  --config CONFIG       the settings file
  --data-dir DATA_DIR   the data directory, overriding the settings
  -q                    say errors alone, and write no result as text
  -v                    the level info, or debug with -vv
  --log-level {debug,info,warning,error}
                        say what is of this level or above; warning by default
  --format {text,json}  write the answer as text, or as one JSON document

With --format json: tool, the tool's name; text, its answer, as printed without it.
```

## Exit statuses

Every command ends with one of these statuses, which
[`MEANINGS`](../../src/kb_mcp/kernel/names.py) defines once, for
`--help` and for this page.

| Status | Meaning |
|---|---|
| 0 | done |
| 1 | something failed (a document, a file, a check, the endpoint), or the question was declined |
| 2 | refused before acting: settings, options or input, or no terminal to ask on |
| 3 | sign in again: no session saved, it no longer holds, or the site refused the API token |
| 130 | stopped by Ctrl-C |
