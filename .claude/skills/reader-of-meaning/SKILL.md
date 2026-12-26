---
name: reader-of-meaning
description: Finds where the code of a project has drifted from its concepts in a way that no name shows, by one agent that reads the entries and every top-level name and a second that argues against what it found, then mends what an entry already decides and asks the owner the rest, at most five questions. Use on an occasion, after a migration, when a second kind of thing arrives beside the first, or when the owner asks whether the ideas of the code are still those of the entries. Not a routine, and not for one name.
---

# Reader of meaning

Find one idea under two names, two ideas under one name, and an idea that no entry states. Words alone do not show
them: `Client` and `Customer` pass every list of words to avoid. Somebody has to read what they mean.

**Use it on an occasion**: a migration has ended, a second kind of thing has arrived beside the first, or the owner
asks. As a routine it finds little but helpers and repeated lines. For one name, `four-loops ask <word>` is enough.
Where no `CONCEPT.md` is there yet, use [concept-design](../concept-design/SKILL.md) instead.

You start two agents, one after the other, with the `Agent` tool, as `general-purpose`. One looks; the other argues
against what it found. Do not look yourself first, and tell neither what you expect: they would find that.

## 1. The first agent looks

Give it this text whole, with the project's root for `<root>`, and nothing more:

> The project in `<root>` states its ideas in entries, one `CONCEPT.md` for each concept. Find where its code has
> drifted from them in a way that names do not show. Change nothing.
>
> 1. Read every entry. They are below the folder that `concepts` names in `four-loops.toml`.
> 2. In `<root>`, run `four-loops ask` without a word. It prints every top-level name of the code, one on a line: file,
>    line, kind, name, and the concept in whose folder it lies, or `-` for none. Read the whole list, in parts if it is cut.
> 3. Look in that list for three faults:
>    - **one idea under two names**: two names that may stand for the same thing;
>    - **two ideas under one name**: a word that may mean one thing here and another there;
>    - **an idea that no entry states**: something that the program does for somebody, with things that it keeps and
>      things that one can do, of which no entry speaks.
> 4. The list leaves out methods and constants, where rules often stand. For each type in it that decides something, read
>    the methods and the constants of its file too. Open other code only where a name makes you doubt: its definition, then
>    who uses it.
> 5. Put one question to each doubt: *which change would alter one and not the other?* Think of a change that somebody
>    could ask of this project, not of a difference in form, such as a field's name or a file's place.
>    - Two names: if you find such a change, they are two ideas, and there is no fault.
>    - One name: if you find none, it is one idea, and there is no fault. If you find one, there is a fault only when
>      somebody who knows the one meaning would be wrong about the other. Two concepts may give one name, each in its
>      own folder, to their own part of the same thing.
>    - No entry: look for a change that would alter both places where the code rests on the idea, and make no sentence
>      of any entry false. If every change makes one false, that entry states the idea, and there is no fault.
>
> Leave out helpers, repeated lines, and names that you would only word better. Give ten findings at most, the heaviest
> first, each in this form, or the one word `nothing`:
>
> - **fault**: one of the three
> - **places**: two, each as `file:line name`; for an idea without an entry, where it is kept and where it is used
> - **idea**: the idea in one sentence; for two ideas under one name, what each is, and what somebody would get wrong
> - **change**: the change that would alter one and not the other, or `none found`; for an idea without an entry, the change
>   that no entry would notice

If it answers `nothing`, tell the owner so, and stop.

## 2. The second agent argues against it

Give it this text whole, with the project's root for `<root>` and the first agent's findings, as they are, for
`<findings>`. Add no word of yours on them:

> The project in `<root>` states its ideas in entries, one `CONCEPT.md` for each concept, below the folder that `concepts`
> names in `four-loops.toml`. Somebody has read them, and believes that the code has drifted from them in the places
> below. Argue against each finding, from the code. Change nothing, and look for no other fault.
>
> <findings>
>
> Read the entries. Then, for each finding, read the code in both places and whoever uses it, and look for what makes the
> finding fall:
>
> - **one idea under two names**: a change that somebody could ask of this project, and that would alter one and not
>   the other. A difference in form, such as a field's name or a file's place, is none.
> - **two ideas under one name**: that they are one idea, or that nobody who knows the one would be wrong about the
>   other, since each is its own concept's part of the same thing.
> - **an idea that no entry states**: a sentence of an entry that states it, or that it is only a step of what a concept
>   does, and serves no purpose of its own.
>
> Rest each argument on a line of code or on a sentence of an entry. "It may be on purpose" is no argument. Do not spare a
> finding because it is well told, nor drop one because it is small. Answer for each, in the same order:
>
> - `stands` or `falls`
> - the line that decides, quoted, with its place
> - why, in two sentences at most
> - if it stands: the sentence of an entry that already says which is right, quoted, or `no entry decides`

## 3. What then

1. **Drop what fell.** Do not plead for it. Drop also what a question of `.four-loops/questions/` asks or answers already.
2. **Mend, and do not ask, where an entry decides**: the code uses a word that the entry gives to something else, or does
   again what the entry says is done in one place. The owner has spoken there. Bring the code to the entry, run
   `four-loops check`, and tell them. If that takes more than a few lines, only say what is to be done.
3. **Ask the rest, five at most**, the heaviest first: a purpose, then the edge between two concepts, then a word. File
   each with `four-loops question ask <id>`, in the form that step 6 of [concept-design](../concept-design/SKILL.md) gives,
   read there first by a `question-reader`: one small case with two endings. `about` is the concept that the finding touches most, and `from` is
   `reader of meaning`, then the two places. The case comes from the finding:
   - one idea or two: one person makes the change that was looked for. Do both things follow it, or one alone?
   - no entry: one person meets the idea at its edge. What do they see?

   Tell it by what that person sees or types. Name no type and no file in the case. Hold the recommendation back: put
   it under `[recommendation]`, and say nowhere else that you have one. Never answer a question yourself.
4. **Tell the owner**, in a few lines: the ids of the questions, and that `/open-questions` puts them one after another, or
   `four-loops question answer <id>` one at a terminal; what you mended; how many findings fell; and what stood beyond the five, one line each.

## Where no agent can be started

You may be an agent that cannot start others. Do not play both parts: whoever found a thing defends it. Give the first
text, filled in, to whoever started you, or to the owner for a fresh session; then the second, with what came back. With
nobody there to do it, look as the first agent would, hand over the findings, and say that nobody argued against
them. Then ask no question and mend nothing.
