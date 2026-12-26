# A worked example: the concepts of four-loops

four-loops, the tool that checks your entries, was given its own concepts this way, in one night. See in it
the size of things: how few concepts, how small a question, and how much one answer can change.

## What there was

The tool keeps the words of a project, so that the agents who write its code mean by them what its owner
means. It already had eight concepts, each named after something that it stored:

| Concept | What it was |
|---|---|
| Store | the folder of the words, with a lock that opened or froze it |
| Concept | one word, with its meaning |
| Specification | all the meanings, in Alloy |
| Decision | a record of what the owner had ruled, or had still to rule |
| Difference | a record of code and meaning that disagree |
| Home | the list of the types that belong to a word |
| Rule | what the names in the code must follow |
| Baseline | the names that broke a rule and were let be |

Ask of each what somebody gains by it, and most cannot answer without naming another. They are files, not
purposes.

## What was proposed

| Concept | Purpose | Folder | What it gathers of what there was |
|---|---|---|---|
| Concept | state, in the owner's words, what each idea of a project is for | `src/concept/` | Concept |
| Acceptance | keep the meaning the owner's | `src/acceptance/` | Store's lock, the rulings of Decision |
| Page | give every agent the project's words before it writes | `src/page/` | one function of Concept |
| Wall | give each concept one place in the code | `src/wall/` | Home |
| Claim | find where a definition is at odds with itself | `src/claim/` | Specification |
| Question | bring the owner a decision in the form in which they decide best | `src/question/` | Difference, the open questions of Decision |
| Advice | tell an agent, as it names something, what a word means here | `src/advice/` | Rule, Baseline |

## What the criteria found

- **One purpose.** Advice told an agent what a word means, and also kept a journal of what came of it. One can
  want the journal without the advice, for claims and questions too. *Split*: Journal became the eighth concept.
- **By itself.** Claim's story ran on: "if it breaks, the owner is shown one small case with two endings". To
  show a case is what Question does. Claim now ends at the counterexample, and a synchronization ties the two:
  when a claim breaks, a question is asked about its counterexample.
- **Over any item.** Acceptance spoke of entries, though nothing in it depends on what is accepted: "an *item*
  counts as the owner last accepted it".
- **From beginning to end.** Concept could be read and listed, and none of its actions made one or changed one.
  It gained *define*, *revise* and *retire*.

## The question that changed it

Wall had been proposed with this story:

> After code in one concept's folder imports another concept's, the check names the import and says where it
> belongs: a reaction between concepts in the synchronizations' folder, a value used by several in the shared
> folder.

The last words hide a choice, which one case shows:

> An agent is asked to show the last import of pictures, with what went wrong. How a piece of work ended, done,
> failed or interrupted, is already told in the folder of the concept Run. Importing now needs it too. Where will
> the agent find it?
>
> 1. In the shared folder: any concept may take it from there, and Run's folder no longer holds it.
> 2. In Run's folder: Importing may not reach in, and a few lines outside both hand over how the run ended.

The owner took neither at once. They asked what concept design itself advises, and settled on a line that
neither ending had drawn: a name, a path or a digest, which means nothing by itself, is shared; a value with a
meaning stays in the concept whose actions produce it. So how a run ended stays with Run.

The recommendation, kept apart until they had chosen, was the first ending. Shown before, it might have been
accepted in one word, and the line never drawn.

## The story, after

The end of the story now answers the case, in the owner's line:

> After code in one concept's folder imports another concept's, verifying names the import and says where it belongs:
> a reaction between concepts in the synchronizations' folder, an identity or a meaning-free value in the shared
> folder; a value with a meaning stays where it is, and a synchronization hands it over.

Put the case to the entry again once it is mended: an entry that does not answer it has lost what the owner said.

Five questions were enough for the eight concepts. The entries then waited for the owner's acceptance.
