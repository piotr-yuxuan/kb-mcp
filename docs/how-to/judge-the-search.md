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

What was asked of one person, some months, one place or one fact alone is kept with that, and is a
question of its own: "What did they decide?" of Ada and the same of Bo have each their answer.

```text
2. What did they decide?
   narrowed to who Ada Example, since 2026-10
   not judged
```

Give the number, the document that answers, and the words that do, as they stand there:

```bash
kb-mcp judge 1 wiki:1234 "for ten years"
```

- Several documents may each hold a part: give a ref and its words for each, one after the
  other.
- Choose the few words that answer, and not the sentence around them. They count as found where
  one passage that comes holds them all: where no passage does, the program says so, and they
  count as missed.
- Where nothing answers, say `kb-mcp judge 1 --nothing`. Such a question changes no result: a trial
  tells apart how much was quoted for it, since nothing should be.
- What a question was narrowed to may leave out the words that you give. The program says so, and
  they count as missed.
- The words of a question, in the place of its number, mean the one that is narrowed to nothing.
- Judge before you look at which way does better, else you will favour what you were shown.

## Keep your questions in a file

With more than a few, write them in a file, in YAML. It can be judged again in another copy, or by
a later version of the program:

```yaml
- id: invoices-1
  question: How long do we keep an invoice?
  groups: [finance]
  expected: [wiki:1234]
  evidence:
    wiki:1234: for ten years
  partial: [wiki:1300]
- id: none-1
  question: Who maintains the fax machine?
  expected: []
- question: What did they decide?
  narrowed: {who: Ada Example, since: 2026-10}
  expected: [wiki:1300]
  evidence:
    wiki:1300: to pay by cheque
```

```bash
kb-mcp judge --file questions.yaml
```

- `id` is the name of the question, the same in every copy, where its number is not. Without it, no
  result can be compared with that of another copy. Give each question its own.
- `groups` are yours to choose, such as by subject: results can be told apart by them.
- `partial` names documents that help, and do not answer.
- `narrowed` says what the question looks at alone, by the words of [an agent's
  `ask`](../reference/tools.md): `within`, `who`, `role`, `since`, `until` and `having`. Without
  it, a question looks at everything. The same words, narrowed otherwise, are another question.

These may be left out. What the file does not say of a question stands as you said it before; to
take it back, write it empty, such as `groups: []`.

Where several stretches of one document answer, give them as a list:
`wiki:1234: [for ten years, then destroyed]`. A question without `expected` is kept, and waits to be
judged. One that cannot be judged as the file says is named, with the reason, and the others are
taken. Each trial then says that it was left out, unless its own lines were wrong, such
as an `id` that stands twice. If you had judged it before, that judgement still counts.

The program writes such a file too, of every question that was asked, with all that you said of it:

```bash
kb-mcp questions --yaml > questions.yaml
```

- This is a quick way to judge many: write what answers beside each question that has no `expected`,
  then have the file judged again.
- Keep one after you judged some. The copy can be made again from your sources; what you typed
  cannot, and a later version may ask for a new copy.
- It holds words of your documents, so keep it where they may be. What an earlier file said of a
  question that could not be judged is not in it.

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

A question that was narrowed is asked again in the same place, where there is less to search
through. It is easier, and shows less of what a change does: judge many that look at everything
too. One that is narrowed to what cannot be looked for, such as a person or a label that the copy
does not know, is left out, and the trial says so.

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

## Keep the results

The copy keeps what decides, and only as long as you keep the copy. To compare a result with one of
next year, or to see why one way does better, have all that was measured written to a new file:

```bash
kb-mcp evaluate --way both --figures 2026-12-26.json
```

It says where each document stood among all that was found, what was quoted, how long each answer
was and how long it took, and which version of the program tried it, with no word of a question or a
document. [The figures of an evaluation](../reference/evaluation-figures.md) lists each field.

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

The archive in `~/Downloads` holds [these figures](../reference/evaluation-figures.md): numbers,
names of models, and the names and groups of your questions, and no word of a question or a
document. On macOS, `scripts/evaluate.command` runs it with a double click, on the questions that
you judged already.
