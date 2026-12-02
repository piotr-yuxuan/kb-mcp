# Rerank search with a local server

Reranking reorders the first documents that `search` and `ask` find: a cross-encoder
reads the question with each document and scores how well it answers, which ranks the
best answer first more often than words or meaning alone (the
[explanation](../explanation/reranking.md) says why and at what cost). The model never
runs in this program: it runs in llama.cpp's `llama-server`, a dependency of its own,
which you install and start, as you do Ollama or whichever OpenAI-compatible API serves
the embeddings, and which this program reaches on this machine alone, never elsewhere.

Reranking is off by default: on the sandbox's questions it ranked worse than search
alone, and the user chose the more accurate results. It can be turned on, and measured
on your own machine and questions to decide whether to (below).

## Install llama.cpp

On macOS, Homebrew's build uses the GPU through Metal:

```bash
brew install llama.cpp
```

With nix-darwin and Home Manager, install it and keep the server running at login, the
model pinned by its SHA-256 (see below). In a module of Home Manager:

```nix
{ config, pkgs, ... }: let
  llama-cpp = pkgs.llama-cpp;
  reranker = pkgs.fetchurl {
    url = "https://huggingface.co/ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF/resolve/a02f48bb4f057028298c21fa033da2b30d7742d5/qwen3-reranker-0.6b-q8_0.gguf";
    sha256 = "22c9979ce4fbcdc5acdc310c6641c32797eff1aa980b8f7a2db8a8ea23429a48";
  };
  log = "${config.home.homeDirectory}/Library/Logs/llama-reranker.log";
in {
  home.packages = [ llama-cpp ];
  launchd.agents.llama-reranker = {
    enable = true;
    config = {
      ProgramArguments = [
        "${llama-cpp}/bin/llama-server" "-m" "${reranker}" "--reranking"
        "--host" "127.0.0.1" "--port" "9931"
        "--alias" "qwen3-reranker-0.6b" "-c" "8192"
      ];
      RunAtLoad = true;
      KeepAlive = true;
      StandardOutPath = log;
      StandardErrorPath = log;
    };
  };
}
```

nixpkgs' `llama-cpp` was at 0.6.0 on 2026-10-25; it reranks, but more slowly
than 0.7.0, which skips the model's output layer when it only scores. For 0.7.0, add
llama.cpp's own flake at its tag, `github:ggml-org/llama.cpp/v0.7.0`, to your flake's
inputs and take its package `default` (Metal on Apple Silicon), or `vulkan` for an
integrated GPU on Linux.

## Fetch the model, pinned

Qwen3-Reranker-0.6B, 639 MB, at one revision, its SHA-256 checked:

```bash
curl -L --fail --create-dirs -o ~/.local/share/llama.cpp/qwen3-reranker-0.6b-q8_0.gguf https://huggingface.co/ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF/resolve/a02f48bb4f057028298c21fa033da2b30d7742d5/qwen3-reranker-0.6b-q8_0.gguf
```

```bash
echo "22c9979ce4fbcdc5acdc310c6641c32797eff1aa980b8f7a2db8a8ea23429a48  $HOME/.local/share/llama.cpp/qwen3-reranker-0.6b-q8_0.gguf" | shasum -a 256 -c
```

## Start the server

In a terminal of its own, unless an agent of launchd or systemd runs it:

```bash
llama-server -m ~/.local/share/llama.cpp/qwen3-reranker-0.6b-q8_0.gguf --reranking --host 127.0.0.1 --port 9931 --alias qwen3-reranker-0.6b -c 8192
```

- `--reranking` serves `/v1/rerank`; without it, the server answers 501.
- `--host 127.0.0.1 --port 9931` is the address that the setting `rerank.url` takes by
  default; another address of this machine works, set there.
- `--alias` names the model as the setting `rerank.model` does by default; without it,
  the server lists the file's name, and the check below says so.
- `-c 8192` keeps the server's cache near 0.9 GiB, beside Ollama on a Mac that may have
  8 GB; at the model's own 40,960 tokens it would take 4.4 GiB.

## Check it

```bash
kb-mcp reranker check
```

It scores a question against a passage that answers it and one that does not, then
times one request of `rerank.depth` texts as long as any that a search sends. With
nixpkgs' 0.6.0 on a laptop's CPU, it wrote:

```
qwen3-reranker-0.6b, at http://127.0.0.1:9931/v1: the answer scores 0.9997, an unrelated passage 0.0001
30 texts of 1502 characters: 148.6 s
slower than 5 s, the bound on a search: lower rerank.depth
```

The last line comes when the request takes over 5 seconds, the bound on a search; a
line also comes when the server lists another name than `rerank.model`. It exits 1,
saying what to run, when nothing answers, when the server is not a reranker, or when
the unrelated passage scores as high as the answer.

## Off by default, and how to turn it on

Reranking is off by default (`rerank.enabled`, false). On the sandbox's 105 golden
questions, on the development laptop's CPU, reranking 10, 20 or 30 documents ranked
worse than the order not reranked: MRR@10 of 0.542 to 0.557, against 0.639, keyword
questions losing about 0.2, and a search took 29 to 37 seconds at the median
([evaluating search](../explanation/search-evaluation.md#plan-022-reranking-on-a-laptop)).
The user chose the more accurate results, so it stays off until a measure on the
machine that serves agents, with its own questions, says that it helps there
([on that machine](#on-the-machine-that-serves-agents-with-your-own-mirror)).

To turn it on, in the settings file:

```toml
[rerank]
enabled = true
```

Or `KB_MCP_RERANK__ENABLED=true` in the server's environment, or
`--rerank` on the command that starts the server, which wins over both, as `--no-rerank`
does to turn it off:

```bash
kb-mcp serve --rerank
```

The MCP server reads the setting when it starts: restart your agent's server after a
change. Searches and asks then rerank the `rerank.depth` documents, 30 by default, that
follow those that a query names by key or id, which stay first. Off, the server never
connects to the reranking server, and says when it starts that `rerank.url`,
`rerank.model` or `rerank.depth`, if set, are not applied.

On, without the server, nothing fails, as without Ollama a search by meaning answers by
words and says why. When llama-server is not running, the connection is refused at
once: a search or an ask answers in its own order, and its header ends with why:

```
Not reranked: no answer from the reranking server (ConnectError); is it running? With llama.cpp: llama-server -m <model> --reranking --port 9931.
```

For the next 30 seconds, searches do not ask the server again, and answer at once with
the same note. A server that is running but slow costs one search up to 30 seconds,
then the same 30 seconds without asking. A refusal of one request (400, 413, 422 or
500) is that request's: the next search asks again.

`rerank.url` takes an address of this machine alone: any other is refused, and no flag
allows one, so that the mirror's text stays here.

To rerank only the searches where words and meaning disagree, those whose searches share
at most one document within their first ten, add `gated`, false by default:

```toml
[rerank]
enabled = true
gated = true
```

Or `KB_MCP_RERANK__GATED=true`. It acts in the hybrid mode alone: a search by words or
by meaning alone has nothing to disagree with, and is reranked as any. A search that the
gate leaves alone answers at once, in its order not reranked, with no note. It was
measured only at depth 10, on the questions that chose its threshold
([the gate](../explanation/reranking.md#a-gate-reranking-where-words-and-meaning-disagree)):
leave it off until the arm `10 gated` of a measure on your machine says otherwise. With
reranking off, `serve` says when it starts that `rerank.gated`, if set, is not applied,
as it says of `rerank.url`, `rerank.model` and `rerank.depth`.

## Measure it

The reranking depth's default rule, written before any run, says that reranking at a
depth is worth it if it significantly improves the first answer (MRR@10), loses little
on questions that name things, and keeps a search within 5 seconds at the 95th
percentile on the machine that serves agents. The
[explanation](../explanation/reranking.md#the-default-rule-fixed-before-the-run) gives
the rule in full, and
[evaluating search](../explanation/search-evaluation.md#the-measures-on-one-worked-example)
what each measure means. Two measures, of different cost, tell how reranking does on
your machine and your questions.

Both need [golden questions](golden-questions.md), the index built, Ollama serving the
embedding model and the reranking server running. Check both servers first; each check
says what to run when one does not answer:

```bash
kb-mcp model check
```

```bash
kb-mcp reranker check
```

Each measure is then one command, which asks before it runs (`--yes` runs it at once,
as a script does). It measures the settings' model, chunking and search mode, first
not reranked, then reranked. It stops with exit 1, saying why, when a server does not
answer as it begins, or a search falls back to words, which would measure something
else; a golden file of which no question with an expected document is left, or a sample
refused, exits 2. Questions not held, `expected: []`, are left out, and counted under the
table. A question whose expected ref names no document of the index is skipped and named, as
[golden questions](golden-questions.md) says. A question whose reranking fails during
the run, the server not answering, refusing the request or answering what does not
parse, is measured at that depth in its order not reranked, as a search answers then,
and counted under the table:

```
Questions not reranked, their reranking having failed: 3 at depth 50.
```

Past 5% of the questions at a depth, there is no verdict: look at the server's log
before measuring again. Each measure writes a table to stdout and its results, ids,
numbers and the refs of the questions skipped, never a question's text, to
`<data>/eval/results/<UTC time>-rerank.json`: keep them to compare later runs. With
`--format json`, the same comes as one JSON document, whose `verdicts[0].kept` is the
depth kept, `none` to leave reranking off, or null when there is no verdict,
`verdicts[0].reason` saying why.

### Short: one depth, on a sample

After changing the model, the server, its version or `rerank.depth`, to see whether
reranking still helps and how long it takes here:

```bash
kb-mcp eval ~/kb-mcp/eval/golden.yaml --depth 30 --sample 20
```

It asks 20 questions, chosen by a fixed seed (`--seed` chooses another sample): each
once in the order not reranked, then reranked at depth 30, 600 texts scored in all.
One to two minutes on a laptop's GPU by the estimate in the
[explanation](../explanation/reranking.md#why-only-the-first-documents); on a laptop's
CPU with llama.cpp 0.6.0, about 12 minutes, at 36 seconds a search.

In its table, compare the row of depth 30 with the row `none`, group `all`, and with
`--detail detailed` each group:

- `Search, 95th`: within 5,000 ms, the rule's bound, on the machine that serves agents.
  Past 30,000 ms, searches would give up on the server and answer in their own order:
  lower `rerank.depth`, or leave reranking off.
- `MRR@10` and `Success@1`: reranking should raise them. On 20 questions, a difference
  smaller than about 0.12 may be chance either way; a larger fall is the sign to run
  the long measure.
- The rows of the groups `identifier` and `keyword`: a loss past 0.05 of MRR@10 is what
  the rule refuses.
- The line `Recall of the order not reranked`: at `@30`, the share of the expected
  documents within the first 30 found, the most that reranking 30 can bring into the
  first ten.

It ends with the rule's verdict on depth 30 alone, its clauses, and
`10, 20, 50: not run, so cannot qualify`. Depth 30's p-value is multiplied by four, the
rule's family, as in the long measure: on 20 questions only a large gain passes, and the
long measure is the one to decide by.

### Long: four depths, and the rule's verdict

To decide, on this machine, whether to turn reranking on, and at which depth:

```bash
kb-mcp eval ~/kb-mcp/eval/golden.yaml --depth 10 --depth 20 --depth 30 --depth 50
```

Every question, not reranked, then reranked at depths 10, 20, 30 and 50, and in the
hybrid mode at depth 10 gated too: up to 120 texts scored for each question, the gated
arm's ten only where the searches disagree; 20 to 38 minutes for 105 questions on a
laptop's GPU by the estimate. On a laptop's CPU with llama.cpp 0.6.0, each depth took
about an hour, and depth 50 could not end, one request passing the run's deadline of 300
seconds: the long measure is for the machine that serves agents.

Under the table come the verdict, which says what to do, then a line for each depth
with each clause of the rule:

```
Reranking depth, by the default rule: <the depth kept, in place of none; or none stays; or no verdict, since why>.
  <N>: MRR@10 <mean> against <mean of none>, adjusted p = <p>, gains <yes or no>; MRR@10 lost: identifier <loss>, keyword <loss>, holds <yes or no>; 95th percentile <ms> ms, at most 5,000 ms, within <yes or no>
```

`gains` is clause 1, the MRR@10 higher with a p-value below 0.05 once multiplied by
four; `holds`, clause 2, each group losing 0.05 at most; `within`, clause 3, by this
machine's times. Of the depths that qualify, those within 0.01 of the best MRR@10 are as
good, and the smallest is kept:

- `Reranking depth, by the default rule: N, in place of none.`: set `enabled = true`
  and `depth = N` under `[rerank]`.
- `Reranking depth, by the default rule: none stays.`: no depth qualifies; leave
  reranking off.
- `Reranking depth, by the default rule: no verdict, since ...`: what follows says why,
  such as rerankings that failed on more than 5% of the questions.

The verdict holds for the model, the server's version, the golden questions and the
machine it was measured with: measure again when one of them changes.

In the hybrid mode, with depth 10 among the depths, the measure adds the arm `10 gated`
after the order not reranked: depth 10, reranking only the questions whose searches by
words and by meaning disagree, at most ten texts more a question. Its row stands beside
the verdict, not in it: compare its `MRR@10`, `Success@1` and `Search, 95th` with those
of `none` and `10`, and, in the results file, its `reranked`, the questions it
reranked, of which its cost follows. A gain there is a reason to try `gated = true`,
not a verdict: the gate's threshold was chosen on such questions.

## On the machine that serves agents, with your own mirror

The sandbox's verdict is not your corpus's, and a laptop's CPU is not a Mac's GPU:
whether reranking helps your agents is for a measure on the machine where kb-mcp
serves them, here a Mac, with your mirror and your questions, to say. Everything below
runs there, on the mirror that `prepare` keeps, and nothing of the corpus leaves that
machine. [Evaluate on a Mac](evaluate-on-macos.md) runs the steps below in one script,
the servers readied, and packs their results.

1. **The two servers.** llama.cpp 0.7.0 or later, with Metal: Homebrew's
   (`brew install llama.cpp`), or llama.cpp's flake at its tag, as
   [installing llama.cpp](#install-llamacpp) says; nixpkgs' 0.6.0 also works, more
   slowly. The model fetched and checked by its SHA-256
   ([fetch the model](#fetch-the-model-pinned)), and the server started on
   127.0.0.1:9931 with `--reranking`, as [start the server](#start-the-server) does.
   Ollama serving `qwen3-embedding:0.6b`, as [embeddings](embeddings.md) says. Check
   both; each check says what to run when its server does not answer:

   ```bash
   kb-mcp model check
   ```

   ```bash
   kb-mcp reranker check
   ```

   The second line of `reranker check` times one search's request: past 5 seconds,
   the rule's third clause is likely to fail at that depth.

2. **Golden questions on your own content.** About 30 to begin with, written as
   [golden questions](golden-questions.md) says: questions as agents ask them, keywords
   and names as often as sentences, each with the documents that answer it. Put the
   group `identifier` on the questions that name a thing, such as an issue key, and
   `keyword` on those of a few words: the rule's second clause reads those two groups.
   Keep the file in `<data>/eval/`, here `~/kb-mcp/eval/golden.yaml`,
   never in a repository: it holds your company's content. Thirty questions show only
   large differences; a hundred or more are needed to see 0.05 of MRR@10.

3. **The short run**, a few minutes: one depth, on a sample of 20 questions.

   ```bash
   kb-mcp eval ~/kb-mcp/eval/golden.yaml --depth 30 --sample 20 --detail detailed
   ```

   It asks before it runs. The first run builds its own index of the mirror under
   `<data>/eval/indexes/`, reusing the vectors that `embed` made with the same model
   and chunking; then 600 texts are scored, one to two minutes by the estimate. In
   the table, compare the row of depth 30 with the row `none`: `MRR@10` and
   `Success@1`, group `all` and each group, and `Search, 95th` against 5,000 ms. On 20
   questions, a difference smaller than about 0.12 may be chance;
   [short](#short-one-depth-on-a-sample) says more. Its verdict weighs depth 30 alone.

4. **The long run**, the rule's verdict: every question, at depths 10, 20, 30 and 50.

   ```bash
   kb-mcp eval ~/kb-mcp/eval/golden.yaml --depth 10 --depth 20 --depth 30 --depth 50 \
     --detail detailed
   ```

   Up to 120 texts a question in the hybrid mode, the gated arm's ten only where the
   searches disagree: about 6 to 11 minutes for 30 questions by the estimate, 20 to 38
   for a hundred. Read, as [long](#long-four-depths-and-the-rules-verdict) details:

   - the table: each depth's `MRR@10` against the row `none`, for `all` and for each
     group, and `Search, 95th`;
   - the verdict, which decides: `N, in place of none` to turn reranking on at depth
     N, or `none stays` to leave it off;
   - a line per depth: its MRR@10 against the order not reranked's, the p-value of
     their paired test multiplied by four, then the three clauses, `gains`, `holds`
     (the losses of `identifier` and `keyword`, 0.05 at most) and `within`.

   What justifies turning it on is the verdict naming a depth: MRR@10 higher with an
   adjusted p below 0.05, the two groups losing 0.05 at most, and a search within 5
   seconds at the 95th percentile on the Mac. With 30 questions, only a large gain
   passes the test: a gain short of it calls for more questions, not for turning it on.

5. **The search modes**, on the same golden file: `eval` measures words, meaning and
   hybrid, and the search mode's default rule says whether another mode than the
   setting's, hybrid by default, suits your corpus better.
   [Comparing chunkings and modes](../explanation/search-evaluation.md#comparing-chunkings-and-modes)
   says how to read it; for the default chunking alone, on the Mac:

   ```bash
   kb-mcp eval ~/kb-mcp/eval/golden.yaml --chunking windows --detail detailed
   ```

6. **What to send back.** The results files under `<data>/eval/results/`, the
   `<UTC time>-rerank.json` of each `eval --depth` run and the `<UTC time>.json` of
   `eval`'s, or the tables that the runs print. They hold the golden file's SHA-256,
   the models, measures, ranks and times, by question id and by group; the documents
   indexed, counted by source and type; the refs of the questions skipped; and, in
   `eval`'s, the refs of the documents that each answer showed, page ids and issue keys
   ([evaluation results](../reference/data-layout.md#evaluation-results)). They hold
   never a question's text nor a document's content. Look over the ids, the group names
   and the refs first: the ids and the groups are your file's, the refs name your
   documents.

## Change the model

Nothing that this program stores depends on the reranker, so no index is rebuilt: start
`llama-server` with another file and its alias, set `rerank.model`, and measure again,
short then long, since the rule's verdict belongs to a model.

Any server that answers llama.cpp's rerank request at `/v1/rerank`, on this machine,
should work; only `llama-server` is tested. Text Embeddings Inference answers another
shape, and is not supported.
