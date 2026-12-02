# Golden questions

To check which search mode, model and chunking fit your own content, write golden
questions and measure them with `eval`. Keep them in `<data>/eval/`, which stays on this
machine: a YAML list where each question has an `id`, the `question`, the `expected`
refs that answer it (page ids, issue keys, or mirror paths, as `read` takes them), and
optionally `partial` refs that help, `groups` to break the measures down, and
`evidence`, a phrase of each expected document's text. Quote page ids, which YAML would
read as numbers:

```yaml
- id: q1
  question: How do I roll back a release of the payments service?
  expected: ["196845", PAY-142]
  partial: ["197012"]
  groups: [paraphrase, en]
  evidence: {"196845": "Pause, drain, then roll back."}
```

A question that the mirror holds no answer to says so by an empty list, written out; it has
neither `evidence` nor `partial`:

```yaml
- id: none-01
  question: What is the on-call rota of the mobile team?
  expected: []
```

Such questions show what the others cannot: whether the server warns that nothing matches
strongly when there is nothing to find, and whether agents say so instead of inventing an
answer ([where the server warns](#where-the-server-warns), [evaluating with
agents](evaluate-with-agents.md)). Write 15 to 20 of them, as agents would ask them: near
what the mirror covers, such as a team, a product or a year that it lacks, since a question
about nothing like it is too easy. Look in the live site and in the mirror before writing
one, and again after a refresh: a page added later makes it wrong, and nothing here can find
that. They change no measure, verdict or sample of the other questions.

Then run:

```bash
kb-mcp eval ~/kb-mcp/eval/golden.yaml
```

It builds an index per model and chunking under `<data>/eval/indexes/`, embedding only
what `<data>/vectors.sqlite` lacks, and measures every mode on each:

- `search` as an agent's first call gets it: Recall@10, MRR@10, nDCG@10, Success@1,
  Section@10 (the share of expected documents found whose shown section holds the
  evidence, over the questions whose expected document every index and mode found), and
  the tokens of its first answer as the server writes it;
- `ask`'s first answer: Found@ask, the share of the expected documents among its
  passages; Evidence@ask, the share whose evidence their passage holds; the tokens of
  the answer; and E/kT, the evidence held per thousand of them;
- each index's costs: its chunks, the characters of the texts that it embeds and their
  tokens at four characters each, the texts embedded in this run, the seconds it took,
  the tokens that the endpoint reported, its bytes, and the times of `search` and
  `ask`.

In the table of `search`, `Query, median` and `Query, 95th` give each mode's time to
answer one question's `search` as the server does, in milliseconds. [Evaluating
search](../explanation/search-evaluation.md#reading-mrr10-with-success1-and-recall10)
says how to read MRR@10 beside Success@1 and Recall@10, and [comparing chunkings and
modes](../explanation/search-evaluation.md#comparing-chunkings-and-modes) how to compare
runs.

Lexical search ignores the model and the chunking, so its rows come once. The output
then says how many questions Section@10 reads, and gives the default rules' verdicts,
each in a line with its challengers' clauses below it
([the default rules](../explanation/search-evaluation.md#the-default-rules)):

- the search mode's, for each model and chunking: another mode replaces the setting
  `search_mode` when it beats it on MRR@10 with a p-value below 0.05 once multiplied by
  two, the other modes, loses at most 0.05 of MRR@10 on `identifier` and on `keyword`,
  and answers within 500 ms at the 95th percentile;
- the chunking's, for each model, in hybrid mode: another chunking replaces the setting
  `chunking` when it beats it on Evidence@ask with a p-value below 0.05 once multiplied
  by three, the other chunkings, loses at most 0.02 of MRR@10 over all the questions and
  0.05 on `identifier`, `keyword` and `paraphrase`, and embeds at most three times its
  tokens;
- the embedding model's, for each chunking over which `--model` names two models or
  more, each arm a model in one mode, named `<model>, <mode>`: the setting `model`, in
  the setting's mode when that mode reads a model, else in its best mode by meaning; and
  every other model in each mode by meaning. Another model replaces the setting's when,
  in one of its modes, it loses at most 0.03 of MRR@10 over all the questions and 0.05
  on `identifier`, `keyword` and `paraphrase`, and searches faster at the 95th
  percentile, all measured in that mode; it need not rank better.

Of the challengers that qualify, those within 0.01 of the best are as good, and the
cheapest is kept: words, then meaning, then hybrid search for the mode, the chunking
that embeds the fewest tokens, and the model that searches fastest. A verdict is the
rule's on your questions, and changes no setting. It says `no verdict, since` and why
when the run did not measure the setting's value, as `--chunking` without the setting's
chunking does, or any challenger, or when no question has the evidence that Evidence@ask
reads.

A question whose expected ref names no document of the index is skipped, and the output
names each, then what to do:

```
Skipped q7, for 'PAY-999': an expected ref that names no document of the index.
An index older than the mirror misses documents; kb-mcp index brings it up to date.
```

A helping ref that names no document is dropped, and two refs of one document count
once. Only a golden file of which no question with an expected document is left is refused,
exit 2. The numbers go to `<data>/eval/results/`: each question's measures and the refs of
the documents that its answers showed, by its id, never its text ([evaluation
results](../reference/data-layout.md#evaluation-results)); look them over before sharing
them.

`--model` names models to measure, the setting's by default, all served by the
endpoint; `--chunking` names chunkings, every one by default:

```bash
kb-mcp eval ~/kb-mcp/eval/golden.yaml --chunking sections --chunking windows
```

`--detail detailed` gives every group. [Evaluating
search](../explanation/search-evaluation.md) explains each measure, the tests, the
default rules and how the defaults were chosen; [chunking](../explanation/chunking.md),
the chunkings and how they compared. To measure whether `ask` helps agents, see
[evaluating with agents](evaluate-with-agents.md).

## Where the server warns

With questions not held in the file, each index's table of `search` is followed by a line by
words, with the first index alone as in the table, and a line by both searches; by meaning
alone the server judges no match strong:

```
Warned, windows, hybrid: 2 of 78 with an expected document first, 31 of 78 without, 12 of 17 not held
```

It counts the questions whose first answer says "No strong match". The first count is of
false alarms, so lower is better; the second and the third are of warnings earned, so higher
is better. No rule reads them: a first run says where a bar could stand. `eval --depth`
measures no question not held, and says how many it left out.

## Draw questions from what agents asked

The best golden questions are in the words of those who ask. Each call that an agent makes
leaves an event `serve.call` in its server's log file, and no run removes these files: the
[log folder](../reference/data-layout.md#the-log-folder) holds one for each server,
`serve-<start>-<pid>.jsonl`. The event holds the `tool`, its `arguments`, the question among
them, and `shown`, the ref and the section of each document that the answer showed
([its fields](../reference/telemetry/serve.md#events)). In one file, read in order:

- an `ask` or a `search` followed by a `read` of a ref that it showed: the question, and a
  first guess at its expected document, to check by reading it;
- the same question asked again in other words, and no `read`: a question that found nothing,
  worth its own golden question once you know which document answers it.

`eval-agents` asks through servers of its own, whose files lie among the others. It starts
them with `--tools`, which the file's `run.start` names in its `arguments`: leave those files
out, unless your own client gives `--tools` too.

The files hold names and titles: draw the questions on this machine, and look a golden file
over before it leaves it.
