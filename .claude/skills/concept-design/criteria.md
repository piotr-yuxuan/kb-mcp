# The entry, the criteria and the moves

How to write an entry, how to judge it, how to judge the set, and what to do when one fails.

## The form of an entry

Plain Markdown, no front matter. These headings and no other, each once, none empty; only *Words to use*,
*Words to avoid* and *Generic over* may be left out. A whole entry:

```markdown
# Run

## Purpose

Carry out a piece of work and say how it ended, so that nobody has to guess whether it was done.

## Operational principle

After a piece of work is started as a run, and the run ends, whoever asks later is told how it ended: done,
failed with its reasons, or interrupted. A run ends once.

## State

- For each run: its work, when it started and, once it has ended, its outcome.

## Actions

- start (work): a new run of this work begins.
- finish (run, outcome): the run ends with this outcome.

## Words to use

- run
- outcome

## Words to avoid

- result: say outcome
- job: say run
- status: say outcome, once the run has ended

## What it is not

A schedule of the work to come, nor a record of what the work printed.

## Done here and nowhere else

Deciding how a piece of work ended.
```

- A word to use is one bullet: `- word`; or `- word: what it means here`, where it names a part of the concept. Indent
  its further lines.
- A word to avoid is one bullet too: `- word: say replacement`, with a note after a comma if one is needed;
  `- word: why`, when nothing replaces it; or the word alone.
- Leave out of *Words to avoid* a word that the project also uses rightly in another sense, and tell the owner which. Where
  *film* is wrong for a picture but right for a roll of them, each right use would get a remark.
- *Generic over* names what the concept acts on and knows only by its identity, another concept's things
  above all: "Jobs: a loan needs to know which one, and no more of it."
- Write plain sentences, each of which could be false. A claim quotes such a sentence word for word.

## Each concept

- **One need.** The purpose says what people gain and the bad situation that it ends, so that one can tell
  whether it is met. It fails when it tells the mechanism ("let people register and log in"), names a thing
  ("manage users"), or would suit any program ("improve quality").
- **One purpose.** It fails when somebody wants one half without the other: to follow a person's posts
  without showing them theirs. Look for what was put on a concept because there was room. Split it.
- **From beginning to end.** Its own actions lead from nothing to the purpose served: what sets it up, what
  uses it, what undoes it where people expect to undo. It fails when its story ends at "the record is
  updated", or when it is a thing with create, read, update and delete. Take in the action that is missing,
  or merge it into the concept that it is a part of.
- **By itself.** It is understood without another concept. It fails when its story needs another concept's
  action, or its state holds another's details, such as the author's name where the author would do. Keep
  the bare identity; what ties the two is a synchronization, outside both.
- **Over any item.** Put another kind of item in its sentences: they still read. It fails when it says
  *picture* where nothing depends on its being one. Say *item*, and name it under *Generic over*.
- **A story.** The operational principle tells the shortest scenario that shows the purpose served, and that
  no simpler concept could tell: for a trash, an item deleted and then restored, not an item deleted. It
  fails when it repeats the purpose, begins in the middle, or tells an exception.
- **The state that its actions need**, and no more, said for each item: "for each run, its outcome", never
  "name, date, status", which are the fields of one object. It fails when no action needs a part of it, or
  when a part follows from the rest: that part is worked out, not kept.
- **Actions that happen.** Somebody could say "it happened", and who did it where that matters. Together
  they reach every state. It fails with a getter, or with an action that others make up.
- **A familiar word.** The word that the project's people already say, or that such a concept has
  elsewhere, and named for what one does with it: *trash*, *reservation*, not *user* or *data*. Where it
  behaves otherwise than the word promises, *What it is not* says so.
- **Somebody meets it.** A person who uses the program, or its API, would notice if it went. A cache, a
  helper, a screen or a file format is no concept.

## The set

- **One concept for each purpose.** Two for one purpose are merged, unified, or one name is retired; both
  stay only when people gain by the choice.
- **Everything that a person can do** is an action of one concept, or a synchronization of several. List what
  is neither: a concept is missing, or the program does something for nobody.
- **Few.** As few as serve, seldom more than nine: those that the owner will answer for. A small program may have
  one or two. The others are a word in an entry, an identity in the shared folder, or a detail of the code.
- **None to spare.** Take each away in thought: what can nobody do any more? If nothing, it goes.
- **Each fact once.** No fact stands in the state of two concepts. For any two that look alike, ask which
  change would alter one and not the other: with no answer, they are one.
- **Tied from outside.** Say each synchronization in a line under the table, "when a run finishes, the notice is
  sent". It stands in no entry, and its code will lie in the synchronizations' folder. Check that each concept
  still behaves as its own entry says.

A thing that several concepts mention, such as a user or a file, is an identity and not a concept: each
concept says what it needs of it in its own state.

## The moves

Each move gives one quality and costs another; none is right in itself. Name the move, what it gives here
and what it costs here.

| Move | A sign that suggests it | Gives | Costs |
|---|---|---|---|
| Split one concept | it serves two purposes, which change for different reasons | each part is usable alone | a common use now takes two |
| Merge several | none is ever used without the others | simplicity, one thing to learn | no part is usable alone |
| Unify variants | they serve one purpose and differ in a few cases | one name, one place in the code | it fits each case less well |
| Specialize one | whoever uses it keeps asking which case it is | each fits its case | more concepts to learn and keep |
| Tighten a synchronization | two actions are always done together, or kept in step by hand | one action does both | they no longer act apart |
| Loosen a synchronization | people work round one action to do the other | each acts alone | somebody must do both |

Two names for one concept, with the same state and actions, need none of these: retire one, and list it under
*Words to avoid*.

Make a move for what the project needs now, never for a use still to come. When it is close, lean towards
fewer concepts. A move on something that the owner said, or accepted, is theirs to make: ask.

After Daniel Jackson's concept design. The signs are a reading of it for code, not his.
