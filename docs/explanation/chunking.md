# Chunking

An index by meaning holds a vector per chunk of each document, and a search by meaning
finds the chunks nearest the question. How documents are cut into chunks, and what text
each vector stands for, is the chunking: the setting `chunking`, which `embed` cuts by
and records in the index, so that `search`, `ask` and `status` follow the index, not the
setting. Plan 019 compared four, on plan 002's sandbox questions, by a rule set before
the run, which kept `sections`. `windows` ranked best of the four, and is the default
since plan 025, by the user's choice:
[the defaults](#the-defaults-the-users-choice) say why. Plan 089 changed how `windows`
cuts, at headings; the comparisons and counts recorded on this page were of the rule
before it, which ignored the headings.

## The four chunkings

| Chunking | The chunks | The text embedded | What `ask` quotes of a chunk found |
|---|---|---|---|
| `sections` | each section's body, its paragraphs packed up to 1,200 characters | the title, the section's heading, the chunk | the chunk |
| `windows` | the whole body, 300 tokens a window, each starting 240 after the last one's start, cut back to a white space in its last tenth, or to the last heading that it holds 60 tokens or more past its start, where the next one starts | the title, the window | the window |
| `section-paths` | as `sections` | the title, the breadcrumb, the heading path (`A > B`), each cut to 200 characters, the chunk | the chunk |
| `small-to-big` | as `sections`, up to 128 tokens | as `section-paths` | its section, whole up to 2,400 characters, else 2,400 of it centred on the chunk |

- **`sections`** is plan 011's, and was the control of the first comparison; the
  control is now the setting's chunking, `windows` by default.
- **`windows`** cuts at a heading only where one lies well inside a window: 300 tokens
  is the user's figure and a fifth of overlap the usual one; Chroma found 200 to 400
  tokens strong even without overlap ([chroma]). A window that holds the start of a section
  240 characters or more past its own start ends at the last such start, unless white
  space alone comes before it, and the next window starts there, with no overlap, so
  that a window begins with the heading of what it holds, such as a transcript's turn
  group, which names its speakers. A heading in a window's first 240 characters, such
  as the title's before a long first section, cuts nothing, so that no window holds a
  title alone; a window may still hold several whole short sections. Otherwise two
  windows in a row share 200 to 240 characters when no word passes 40, since a window
  ends at its last white space in its last tenth; a window starts exactly 240 tokens
  after the last one's start, inside a word if one is there, the window before holding
  that word whole. Across 1,080 characters of white space alone the next window starts
  at the next word instead, so that none is blank.
- **`section-paths`** keeps 011's chunks, and says where each sits: the page's place in
  its space and the headings above it, the sense of "hierarchical" that tells the model
  the context. The heading of level 1 at the body's start is the title, as the mirror
  writes it, and is not said twice.
- **`small-to-big`** finds by small chunks, 128 tokens as LlamaIndex's hierarchical
  leaves are ([automerge]), and returns a larger unit, the other sense of
  "hierarchical": the passage that `ask` quotes is the chunk's section, or 2,400
  characters of it.

A chunk belongs to the section that holds its middle, and its range is in the document's
body, so that a window may cross sections; an index built before plan 019 has no chunking recorded, and was cut by `sections`.

## Tokens without a tokeniser

Cuts are made in characters, at four a token, the same for every model: plan 018 dropped
`tokenizers`, `tiktoken` holds another model's vocabulary ([tiktoken]), and neither the
OpenAI API nor Ollama's tokenises on request. Ollama, the default of the
OpenAI-compatible endpoints that the adapter asks, reports the tokens of each answer
(`usage.prompt_tokens`, [ollama-usage]), which the adapter reads and sums, refusing an
answer whose count is no count. If a run's characters per reported token fell outside
3.2 to 4.8, the constant would be set once from that ratio, before the run that decides.

## How they are compared

`eval` builds an index per chunking and measures each, in every mode, as an agent's
first call meets it ([golden questions](../how-to/golden-questions.md)): `search` by
011's measures, and `ask` by Found@ask and Evidence@ask, the share of expected
documents among its passages and the share whose evidence their passage holds, within
its fixed budget, with the tokens of each answer and E/kT, the evidence held per
thousand of them. The costs are the characters of the texts that each index embeds,
whatever the vector cache held, and their tokens; the texts embedded in the run, its
seconds and the tokens reported; the index's bytes; and the times of `search` and `ask`.
Vectors are kept by model and text, so a text that two chunkings share is embedded once.

`eval` applies the chunking's default rule to each model's indexes, in hybrid mode
([the default rules](search-evaluation.md#the-default-rules)). Its control is the
setting `chunking`, whichever it is; its family, the three other chunkings. A challenger
qualifies when it beats the control on Evidence@ask with a p-value below 0.05 once
multiplied by three, the family's size; loses at most 0.02 of MRR@10 over all the
questions, and at most 0.05 on the groups `identifier`, `keyword` and `paraphrase`; and
embeds at most three times the control's tokens. Of those that qualify, the ones within
0.01 of the best Evidence@ask are as good as the best, and the one that embeds the
fewest tokens is kept; else the control stays. A run of some chunkings, by `--chunking`,
gives a verdict among those, and names the others as not run; without the setting's
chunking among them there is no verdict, and the output says why. Three times, because
`small-to-big` repeats each chunk's context, about 2.1 times `sections`' tokens; only a
cold build three times as long is refused. The work set should decide again.

Plan 019's rule, which the runs below applied, differed in three ways: its control was
`sections`, whatever the setting; it tested each challenger on MRR@10 too, and adjusted
the six tests by Holm, so that a challenger's adjusted p-value depended on the other
chunkings run; and it guarded MRR@10 over all the questions alone. The chunking's
default rule corrects by Bonferroni over its fixed family, so that a verdict does not
depend on which chunkings ran, and guards the groups `identifier`, `keyword` and
`paraphrase` as well.

## On the sandbox

Plan 002's mirror (1,474 documents, 7,344 sections) and its 105 questions, with
`qwen3-embedding:0.6b` through Ollama on this laptop's CPU, on 2026-10-22 and 23
(results `20261023T001258Z.json`). The cold build of `sections` reported 663,854 tokens
for 2,628,524 characters, 3.96 a token: within 3.2 to 4.8, so the constant stays at 4.
Lexical search, which ignores the chunking, is the same for every one: MRR@10 0.539,
Found@ask 0.795, Evidence@ask 0.276.

| Chunking | Mode | Recall@10 | MRR@10 | nDCG@10 | Success@1 | Found@ask | Evidence@ask |
|---|---|---|---|---|---|---|---|
| `sections` | semantic | 0.871 | 0.592 | 0.647 | 0.438 | 0.933 | 0.329 |
| `sections` | hybrid | 0.862 | 0.578 | 0.648 | 0.429 | 0.914 | 0.333 |
| `windows` | semantic | 0.905 | 0.674 | 0.712 | 0.533 | 0.910 | 0.500 |
| `windows` | hybrid | 0.857 | 0.639 | 0.684 | 0.505 | 0.852 | 0.357 |
| `section-paths` | semantic | 0.867 | 0.619 | 0.653 | 0.467 | 0.943 | 0.352 |
| `section-paths` | hybrid | 0.871 | 0.599 | 0.654 | 0.457 | 0.914 | 0.338 |
| `small-to-big` | semantic | 0.905 | 0.594 | 0.658 | 0.410 | 0.933 | 0.362 |
| `small-to-big` | hybrid | 0.852 | 0.579 | 0.650 | 0.419 | 0.890 | 0.324 |

| Chunking | Chunks | Characters embedded | Tokens, at 4 | Index | `search`, median by meaning |
|---|---|---|---|---|---|
| `sections` | 6,729 | 2,628,524 | 657,131 | 38 MB | 178 ms |
| `windows` | 2,974 | 2,920,227 | 730,056 | 21 MB | 201 ms |
| `section-paths` | 6,729 | 2,815,916 | 703,979 | 38 MB | 206 ms |
| `small-to-big` | 9,149 | 3,039,022 | 759,755 | 50 MB | 219 ms |

The tests of plan 019's rule, in hybrid mode, each challenger against `sections`,
adjusted by Holm over the six, as that rule did:

| Challenger | MRR@10, p (adjusted) | Evidence@ask, p (adjusted) |
|---|---|---|
| `windows` | 0.0019 (0.0114) | 0.5846 (1.0000) |
| `section-paths` | 0.3044 (1.0000) | 1.0000 (1.0000) |
| `small-to-big` | 0.9571 (1.0000) | 0.8629 (1.0000) |

**The rule kept `sections`**: no challenger beat it on Evidence@ask in hybrid mode.
`windows` ranked better, significantly once adjusted (MRR@10 0.639 against 0.578),
with half the chunks, a smaller index and 1.11 times the tokens, and by meaning alone
its passages held the evidence more often (0.500 against 0.329); in hybrid mode the
evidence quoted barely moved (0.357 against 0.333), perhaps because a document that
words rank higher there gets its section, not its window. With `windows`, hybrid search
also beat words significantly (MRR@10 0.639 against 0.539, adjusted p 0.0008), and
held identifiers (0.674 against 0.616) and keywords (0.855 against 0.812): two of the
three counts of plan 018's bar for hybrid as the default, its 95th percentile (266 ms
here) being the third. The rule set before this run decides the chunking alone, so by
the rules the defaults stayed `sections` and `lexical`. The cold builds took 31 minutes
for `sections` and 52 for `section-paths`, and 27 for the part of `small-to-big` that
the others had not embedded; `windows` were embedded across two runs, the machine being
busy.

## The defaults: the user's choice

Two rules, each written before its run, decided against `windows` and hybrid search.
Plan 019's asked a chunking to quote the evidence significantly more often than
`sections` (an adjusted p-value below 0.05 on Evidence@ask), which none did. Plan 018's
bar asked hybrid search for three things: a significant gain over words, no loss of more
than 0.02 on identifier and keyword questions, and a 95th percentile within 200 ms. With
`windows`, hybrid search met two of the three, as plan 019 recorded: it beat words
significantly (MRR@10 0.639 against 0.539, adjusted p 0.0008) and did better on
identifiers (0.674 against 0.616) and keywords (0.855 against 0.812); its 95th
percentile, 266 ms, missed the third. Knowing these, the user chose `windows`
and hybrid search as the defaults (plan 025): ranking matters more to them than speed,
and 266 ms is good enough to them. Semantic search over `windows` scored higher still,
on every measure of the table (MRR@10 0.674, Evidence@ask 0.500), in 256 ms at the 95th
percentile. Only its MRR@10 was tested against hybrid search, afterwards, by `eval`'s
own paired randomisation test (10,000 samples, seed 11) on the ranks that the results
file keeps: the difference, 0.035, was not significant (p 0.27); meaning alone did
better on 25 questions, hybrid on 22, and 58 tied. Its leads in Evidence@ask (0.500
against 0.357) and Found@ask (0.910 against 0.852) were not tested, since the results
file keeps `ask`'s measures by group, not by question. [Comparing chunkings and
modes](search-evaluation.md#comparing-chunkings-and-modes) gives the lines of that test.
The rules and their verdicts stay as recorded; `eval` now prints the chunking's default
rule's verdict on any set of questions, its control the setting, `windows` by default.

What the choice gains, on the sandbox: the first expected document comes sooner
(MRR@10 0.639, against 0.578 for hybrid search over `sections` and 0.539 for words
alone), both gains significant once adjusted, with half the chunks and an index of 21
MB against 38 MB. What it costs:

- **Speed.** A hybrid query asks the model to embed the question first: its 95th
  percentile was 266 ms on this laptop's CPU, where words alone took 14 ms in plan
  018's run. A GPU's time is not measured yet; [reproducing
  it](search-evaluation.md#reproducing-it) says how.
- **A model by default.** `embed` needs the embedding endpoint, Ollama by default, and so
  does the MCP server unless `search_mode = "lexical"`: without it, `embed` stops, the
  index that `kb-mcp index` wrote staying as it is, and the server answers by words,
  saying why.
- **Evidence.** In hybrid mode, `ask`'s passages held the evidence barely more often
  than by `sections` (0.357 against 0.333, not significant).
- **Documents found.** `ask`'s passages held fewer of the expected documents: Found@ask
  0.852, against 0.914 for hybrid search over `sections` and 0.795 for words alone, the
  lowest of the eight runs by meaning; Recall@10 was a little lower too (0.857 against
  0.862). Neither difference was tested.
- **Edits.** A change to a page re-embeds more windows than sections, as the next
  section shows.
- **The first `embed` after upgrading** embeds every window of the mirror: no window's
  text is a section's, and vectors are kept by text, so none is found in the vector
  cache (unless an `eval` of `windows` with the same model embedded them already). On the
  sandbox that is 1.11 times the tokens of `sections`. The prune after it deletes the
  sections' vectors from `<data>/vectors.sqlite`, unless an evaluation's index cut by
  `sections` keeps them (plan 023).

To go back to either rule's choice: `chunking = "sections"`, then `embed`; or
`search_mode = "lexical"`, then `index`, which needs no model and embeds nothing.

## When pages change

`index` reads into the index only the files whose bytes changed, their documents without
chunks; `embed` then cuts the index's documents again, adds the chunks that the index
lacks and removes those that no section wants. It embeds only the texts that
`<data>/vectors.sqlite` lacks: vectors are kept by model and text, never by page. So
what a change costs is the number of texts it makes new, and that depends on the
chunking:

- **A cut that shifts re-embeds more than what changed.** `sections`, `section-paths`
  and `small-to-big` cut each section on its own, so an edit re-embeds the chunks of
  the section it touches. `windows` cut the whole body at fixed steps, starting again
  at each heading that ends a window: an edit shifts the windows after it, which are
  all new texts, up to the first that starts at a heading where one started before.
- **A name in the embedded text re-embeds everything under it.** A title that changes
  re-embeds every chunk of the page, by any chunking; a heading renamed re-embeds the
  chunks under it by `section-paths` and `small-to-big`, whose texts carry the heading
  path, its section's alone by `sections`, and the windows after it by `windows`.
- **`small-to-big`'s unit costs nothing to embed**: the section that `ask` returns is
  read from the index when asked, never embedded.
- **A text that two chunkings share is embedded once**, and what an evaluation embeds
  for the chunkings not in use stays in `vectors.sqlite` while its index under
  `<data>/eval/indexes/` exists, which each prune keeps (plan 023): deleting the store
  costs nothing at the next `embed`, whose index holds each chunk's vector, but a full
  embedding of the chunking in use by the model once a whole rebuild of the index has
  dropped its chunks, and of each evaluation's at its next `eval`; it downloads nothing.

Counted on the sandbox's mirror, offline, with the tests' scripted model (the counts
depend on the cuts alone, not on the model), after editing one page of 17 sections,
`code-review-guidelines`:

| Chunking | Chunks of the mirror | A sentence added mid-section | A heading renamed, its body empty, two sections under it |
|---|---|---|---|
| `sections` | 6,729 | 1 | 0 |
| `windows` | 2,974 | 7 | 13 |
| `section-paths` | 6,729 | 1 | 2 |
| `small-to-big` | 9,149 | 2 | 4 |

A vector stays in the vector cache when its text leaves the mirror, read by nothing until the
prune after the next `embed` deletes it. Once `index` has run, the index holds no vector
whose text the mirror no longer has, as a document changed or gone loses its chunks;
until then, an edited page keeps its old text in the index, chunks included.

## Not compared

Contextual retrieval, a summary of the document written before each chunk by a chat model
(35% fewer retrieval failures in Anthropic's measure, [contextual]), and a reranker
both need a model that the embedding endpoint does not reach: later plans, measured by
this `eval`.

[chroma]: https://www.trychroma.com/research/evaluating-chunking
[automerge]: https://developers.llamaindex.ai/python/framework/integrations/retrievers/auto_merging_retriever/
[tiktoken]: https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py
[ollama-usage]: https://github.com/ollama/ollama/blob/main/openai/openai.go
[contextual]: https://www.anthropic.com/engineering/contextual-retrieval
