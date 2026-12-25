# Evaluate the search

How to know whether another model, or a new version of the program, finds more of what you look
for. You say which words answer some of your questions; the program asks them in several ways,
and says which gives more.

## Say what answers a question

Every question that you or an agent asked is kept on this machine, with a number:

```bash
kb-mcp questions
```

```text
1. How long do we keep an invoice?
   not judged
```

Give the number, the document that answers, and the words that do, as they stand there:

```bash
kb-mcp judge 1 wiki:1234 "for ten years"
```

- Several documents may each hold a part: give a ref and its words for each, one after the
  other.
- Choose the few words that answer, and not the sentence around them: they must stand in one
  passage, and the program refuses words that none holds. They count as found where one passage
  that comes holds them all.
- Where nothing answers, say `kb-mcp judge 1 --nothing`. Such a question is not asked again: no
  words are expected.
- Judge before you look at which way does better, else you will favour what you were shown.

Many at once are read from a file, in YAML:

```yaml
- question: How long do we keep an invoice?
  expected: [wiki:1234]
  evidence:
    wiki:1234: for ten years
- question: Who maintains the fax machine?
  expected: []
```

```bash
kb-mcp judge --file questions.yaml
```

A question that cannot be judged so is named, with the reason, and the others are taken.

## Ask them in several ways

```bash
kb-mcp evaluate
```

Without [a model](search-by-meaning.md), type `kb-mcp evaluate --way words`.

It asks each question by words, then by words and meaning together, and looks at what the first
answer quotes:

```text
Trial 1, words: 0.519 of what you expected came, over 79 questions; for 13 of them, in the first place. An answer quoted 11,402 characters on average.
Trial 2, both, by qwen3-embedding:0.6b@ac6da0dfba84+f8d5: …
Between trial 2 and trial 1: trial 2 gave … more, … (p = …). Of 79 questions, trial 2 gave more to …, less to …, and as much to ….
```

**Read the last line first.** Two ways nearly always differ a little. `p` says how often chance
alone would part them as far, were they equally good: up to 0.05, the line says `too much to be
chance`; above, `which can be chance`. With fewer than a hundred questions, only a large gain
can be told from chance. That is no proof that there is none.

A trial is kept. Compare a later one with it, such as after a new version, by its
number. Where the new version searches otherwise, such as by shorter passages, or the copy has
changed since, the comparison says what differed:

```bash
kb-mcp evaluate --way both --against 2
```

Once you have judged one of its questions otherwise, compare a trial with another again, without
asking anything anew. Only the questions that both asked count:

```bash
kb-mcp compare 1 2
```

## Shorten the answers

An answer goes on until it is full, however little its last passages have to do with the question.
A limit ends it sooner: a passage is left out when it is too far below the best one, both by its
words and by its meaning. The answer then says how many were left out, and how to ask for them.

With 20 questions judged or more, each trial also gives the limits that would have shortened its
answers. Such lines, on an invented work log, by words alone:

```text
Limits 0 0: 0.895 of what you expected came, over 19 questions; an answer quoted 11,266 characters on average.
Limits 0.4 0: 0.895 of what you expected came, over 19 questions; an answer quoted 8,554 characters on average.
```

The first number is the least share of the best passage by words, the second by meaning; `0 0`
leaves nothing out. Each line after the first is the shortest that half of your questions allowed
for a loss of nothing, 0.01, 0.02 or 0.05. What it says was measured on the other half, so it may
have lost more there.

Choose one, and write it in [the settings](../reference/settings.md):

```toml
limits = "0.4 0.85"
```

Then see on all the questions whether anything was lost that is too much to be chance:

```bash
kb-mcp evaluate --way both --against 2
```

Take the limits from the way that you search by: `both` with a model, `words` without. They go
with one model: after another, choose anew.

## Compare two models

```bash
KB_MCP_MODEL=embeddinggemma kb-mcp refresh
```

```bash
KB_MCP_MODEL=embeddinggemma kb-mcp evaluate --way both --against 2
```

If it is worth it, name the model in [the settings](../reference/settings.md).

## On another machine

`scripts/evaluate.py` does all of this in one go, and packs the figures so that you can hand
them to somebody who must not see your questions:

```bash
python3 scripts/evaluate.py --questions questions.yaml --compare embeddinggemma
```

It needs Python 3.12 or later, and has Ollama download each model that `--compare` names.

The archive in `~/Downloads` holds numbers, names of models and refs, and no word of a question
or a document. On macOS, `scripts/evaluate.command` runs it with a double click, on the
questions that you judged already.
