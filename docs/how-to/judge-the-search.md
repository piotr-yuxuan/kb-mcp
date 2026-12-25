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
Trial 1, words: 0.519 of what you expected came, over 79 questions; for 13 of them, in the first place.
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
