# The figures of an evaluation

`kb-mcp evaluate --figures FILE` writes one JSON object, which says by itself what was tried and what
each question was given. It holds numbers, names of models, and the names and groups of [your own
file](../how-to/judge-the-search.md#keep-your-questions-in-a-file), and no word of a question or a
document. The copy does not keep these figures: a file outlives it, and a later version of the
program.

| Field | What it holds |
|---|---|
| `format` | `1`, the number of this form; it is raised when a field changes its meaning or goes |
| `program` | the version of kb-mcp |
| `trials` | the ways that were tried, in their order |
| `left_out` | the questions that no trial asked: `number`, `name`, `groups`, and `why` |

## A trial

| Field | What it holds |
|---|---|
| `number` | its number in this copy, as `kb-mcp compare` takes it |
| `chosen` | how it searched, and by which model |
| `tuned` | a list of whatever else decides what comes, such as how texts are cut |
| `at` | when it ended |
| `questions` | what each question was given |

## A question

| Field | What it holds |
|---|---|
| `number` | its number in this copy; in another copy it may have another |
| `name` | the `id` of your file, by which two copies are compared, or null |
| `groups` | the groups of your file |
| `narrowed` | whether it looked at a person, a time, a place or a fact alone, and so had less to search through; which one is not said |
| `expected` | for each stretch of words that answers: `ref_sha256`, which stands for its document; `document`, the place of that document among all that were found; `words`, the place of the first passage that holds the words. Empty where nothing answers |
| `partial` | for each document that helps in part: its `ref_sha256`, and its place as `document` |
| `found` | how many passages were found |
| `quoted` | for each passage of the first answer: `refs_sha256`, which stand for the documents that hold it, its `characters`, and what it `holds`: which of `expected`, counted from 0, and about how many characters into the passage the words `ends` |
| `characters` | how long the whole answer was, with all that stands around its quotes |
| `model_s`, `search_s` | the seconds that the model took to say what the question means, and that the rest took |

A ref may hold words of a title, as that of a meeting does, and is not given. In its place stand the
first 16 characters of its SHA-256, the same in every copy. For a ref that you know,
`printf %s wiki:1234 | sha256sum` says which they are; on macOS, `shasum -a 256` does.

A place is counted from 1, the best first, and is 0 where nothing was found. Documents are counted
once each, however many of their passages came. A search goes no deeper than about 200 passages by
each way, so a 0 means "not among these".

The share of what you expected that came is, for one question, how many of `expected` some passage of
`quoted` holds, over how many there are. With `ends`, the same can be reckoned for a shorter
answer. That alone says which way does better: the rest says why.
