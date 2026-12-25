---
name: concept-design
description: Leads the owner of this project to a small set of concepts that they understand and answer for, by reading what the project says and does, proposing entries (CONCEPT.md) whose claims Alloy tries to break, and putting one small case at a time to them. Use when the owner wants the concepts of a project found, named, reviewed or changed, in a new project or in one that has code already, and when a concept is to be added, split, merged, unified, specialized or retired.
---

# Concept design

Lead the owner, who answers for this project, to a few concepts that they understand, whose claims hold, and whose
entries wait for their acceptance. The meaning is theirs. Asked about one concept, do this for it and what it touches.

A concept is a purpose served by some state and some actions: what the program does for somebody, not a thing that
it stores. Its entry, `CONCEPT.md`, says so in plain words; its claims, `CONCEPT.als`, are there for Alloy to break.

Throughout the sitting:

- **Write proposals and nothing else**, but for the index and the three paths of step 2 and the page of step 3: `CONCEPT.proposed.md`, the whole text, and
  `CONCEPT.proposed.als`, in the concept's folder, which you create. Never a `CONCEPT.md` or a `CONCEPT.als`, nor a
  file of `.four-loops/`; never run `four-loops accept` or `four-loops decline`. A proposal of yours that is dropped,
  delete. Work where the project's instructions let you write.
- **Keep what is settled in the proposals, not in the conversation**: a later sitting has nothing else.
- **Speak to the owner in their own words**, in short sentences: no Alloy, no term of this skill unexplained, no type's
  name but in step 3's table and where you depart from that name. Say which sentences are theirs and which are yours.
- **With nobody there to answer**, skip the opening question, file those of step 6, say what waits, and stop.

## 1. Begin with what the owner already says

Look, quickly, whether the project states its concepts: a `CONCEPT.md` in a folder, but for the example *Run* that a
new project came with; `CONCEPTS.md`, `docs/concepts.md`, a kernel or a glossary in `AGENTS.md`.

- **A sitting was left unfinished**: a `CONCEPT.proposed.md` is there, `four-loops question show` prints an open
  question, or `four-loops check` notes an answer that no entry holds yet. Ask for no list; go on where these show it stopped.
- **It does**: ask for no list. That page counts until the owner's yes, and the entry after it. Carry each definition
  that no `CONCEPT.md` holds yet, in its own words, into the proposal of its entry, and ask only about what these leave
  open, contradict or lack. A term that the others define belongs in their entries, not in one of its own.
  - Put what a thing is on the line of its word, under *Words to use*.
  - Where the project never says what the concept is for, the purpose is your own sentence: tell the owner so.
  - Leave lists of types or functions, and scenarios, where they are: an entry has no place for them.
  - Where you shorten a definition, or leave a sentence of it out, note that sentence for your last message.
- **It does not**: read no further and show no name of yours. Ask, then wait:

  > Before I look any further: which five to ten words name what this project does for somebody? One line for
  > each, the word and what it is for. If you would rather see mine first, say so.

  Where there is no code, ask also for the story of one person who uses it, from the first thing that they do.

## 2. Read the project

`AGENTS.md`, the documentation, then the code by its names rather than file by file:

- `codegraph`, where it is installed: `codegraph sync` where there is an index already, `.codegraph/`, else `codegraph
  init` once, which leaves one that you tell the owner of; then `codegraph query <word>` for the names that hold a word, and `codegraph explore "<question>"`;
- `ast-grep outline <folder>` for each file's top-level names, if `command -v ast-grep` finds it; never call `sg`;
- the LSP tool for who uses a name; `git log --diff-filter=R --summary --oneline` for what was renamed.

Note, each with its place: what a person can do with the program, from beginning to end; words with two meanings;
ideas with two names (two types with the same fields, one made from the other); decisions made twice, or at odds.

**Read where the project's own rules say that code goes, before you write any proposal**: `AGENTS.md`, the rules of its
linter, a test of its layers. Where they give the domain a layer, and no entry is there yet, set the three paths of
`four-loops.toml` by them, then run `four-loops init <rust or python>` again:

- `concepts`: the layer of the domain;
- `syncs`: the layer of the use cases;
- `shared`: the domain's folder of plain values, or one to come inside the domain.

Where the rules leave a choice, ask the owner; with nobody there, take what breaks no rule, and say so. Move no layer, and give
no concept one folder across them: that is the owner's to decide.

## 3. Propose a small kernel

Read [criteria.md](criteria.md): the form of an entry, the criteria, the moves; and [example.md](example.md). Group
what people can do by the purpose that it serves: as few concepts as serve, seldom more than nine, which the owner can
answer for; a small program may have one or two. A thing that serves no purpose of its own is a part of a concept that
does. Put them in one table: concept, purpose, folder, what of today's code it gathers, by name and file. The folder is
`<concepts>/<name>/`, with the `concepts` of `four-loops.toml`. Keep the owner's words where they serve. Write the
proposals, then run `four-loops page`: whoever starts a session before the owner accepts finds their names there.
Run it again when a proposal comes, goes or changes its name. Whoever commits the page commits the proposals that it
names with it, or the check fails in every other clone. The walls hold between proposed concepts too: the check
notes each import from one to another that the owner's yes would turn into an error, and what to do with it.

Then run the project's own checks: a test that lists or measures its sources may refuse files that are no code. Have it
pass over `CONCEPT.*` and `CLAUDE.md` by name, and over nothing else, and tell the owner, whose test it is.

## 4. Check it against the criteria

Judge each entry, then the set. Mend your own slips. Of the rest, note in a line what fails, and which move mends it
at what cost. A move on what the owner said or accepted is a question: until they answer, its entry stays as it was.

## 5. Try to break it

Read [claims.md](claims.md). State as claims the sentences that could be false, in `CONCEPT.proposed.als`, run
`four-loops check`, and mend what is your own mistake. A claim that breaks by the entry as it is written is not yours
to mend: file it as a question, and withdraw that question should you find that the slip was yours. If the check is
undecided, the claims were not tried: say so.

## 6. Question the owner, one case at a time

Ask only what changes an entry or the table, what neither the code, the documents nor an earlier answer settles, and
what would spread if you guessed wrong. The heaviest first: a purpose, then the edge between two concepts, then a
sentence. Seven at most in a sitting. With the first, show the table and, in a line each, where you depart from the
owner's words or from today's names. What else you found waits for its own case, or for the end.

A question is a case: two to four short sentences about one person and one thing, named from the project's domain,
told by what one sees or types, and holding nothing on which the endings do not turn; then two endings that differ in
one thing. No type of the code, no sign of the ending that you prefer. In a move, the person may be an agent (example.md).

The owner has read neither this page nor the code today, and answers in a minute or asks back. So:

- **Say what is at stake.** The case says, in a sentence more, what is being chosen and, where that is so, that nobody who
  uses the program sees a difference. Each ending says what happens in its first sentence, which is the line that they pick; then, in one
  or two more, what it brings and what it costs, and whom, in like words for both.
- **Explain, or leave out, every word that is not theirs**: concept, entry, page, claim, wall, proposal, and each name
  that an agent gave. Asked whether the order in which views are moved "needs a page of its own", an owner could only
  ask back what a page was, and what was at stake. They answered within minutes when it read: "Each main idea of the program gets one
  short text that you accept, and one folder for its code. Today the order in which to move things is not one of them."

1. **Have it read** by one agent `question-reader`, whose prompt is a sentence on what the program does, the case, and what
   happens in each ending, and nothing else. Mend what it took otherwise than you meant, what it was not told, each word that
   it had to guess, and whatever shows which ending you prefer. Once is enough; where you can start no agent, go on.
2. **File it.** `says`, which may be left out, is the sentence that the entry would hold. For a claim that broke, add
   `--claim run.EndsOnce` and leave out `about` and `from`. Unless `.claude/settings.json` allows this
   command, the owner may be shown it whole, to approve: then leave out `[recommendation]`, and say yours after they answer.

   ```sh
   four-loops question ask run-ends-once <<'EOF'
   about = "Run"
   from = "session.py:41 and report.py:17 disagree"
   case = """The import of Monday's pictures is interrupted at noon, when the laptop sleeps. At one the laptop
   wakes, and the import, still alive, writes that it is done. You choose what the list of imports says from then on."""
   [[ending]]
   happens = """Interrupted: what was written at one is refused. Whoever read it at half past twelve can rely on it, but
   an import that brought every picture has to be run again."""
   says = "A run ends once, and what it says after is refused."
   [[ending]]
   happens = """Done: the last word counts. Nothing has to be run again, but whoever read 'interrupted' at half past
   twelve, and started it anew, now has each picture twice."""
   says = "A run that was interrupted may still say that it is done."
   [recommendation]
   ending = 1
   because = "Whoever read 'interrupted' at half past twelve may already have started the work again."
   EOF
   ```

3. **Put it to them** in Claude's dialog of choices: call `AskUserQuestion` with the id alone, as step 2 of
   [open-questions](../open-questions/SKILL.md) shows. One case, of which you say nothing beforehand. Where there is no such
   dialog, or the hook of four-loops did not put the question, write in your message the case and its two numbered endings, as
   `four-loops question show run-ends-once` prints them; leave out what it says above the case, what the entry "would then
   say", and the command at its end. Ask for 1, 2, neither, or "it does not matter yet", and why in a few words; end your turn.
4. **See that it is kept.** Of an ending picked in the dialog, four-loops says so beside the reply: record nothing. Where
   nothing is said beside an ending that they picked, nothing was kept: put the question again. What they said in their own
   words, you record: `four-loops question answer run-ends-once --choice 1 --words "<their own words>"`, where the choice is
   `1`, `2`, `neither` or `"not yet"`. Either way tell them what four-loops then gives: their answer, the recommendation
   and its reason. Do not ask whether they keep their answer, nor wait. If they come back to it, put the question again.
5. **Write it down** in the proposals, the entry and its claim together, and run `four-loops check`. Say in a line
   what changed, then put the next case.

After "neither", their own words are the ending: ask again only if these can be taken in two ways. "I do not
understand" is never a yes: record nothing, `four-loops question withdraw` it, and ask again with a smaller case.

## 7. End

When no case left is worth their time, file the others for another sitting. Once `four-loops check` prints no error,
have the skill `cold-reader` read each entry that is new or changed; put or file what it asks, and check again. Then
tell the owner, in a page at most: the table as it stands, with its synchronizations; what each answer changed; your
own sentences, which they were not asked about; for each entry carried over from an old page, the sentences that you
shortened or left out; the words that you did not list as ones to avoid, since the project also uses them rightly; each line of
`AGENTS.md` that still leads to the old page; what is still open. Then what only they can do, at a terminal:

- answer the open questions before they read the commit that holds them: each question's file shows in clear which
  ending you recommend;
- remove an accepted entry that is to go;
- answer again, with `four-loops question answer <id>` in the project's folder, each question that the check says was
  answered through an agent: `accept` does not confirm it;
- run the commands that the last line of the check gives, in their order: while a question about what waits is open,
  `four-loops question answer <id>`, then `four-loops accept`.

Say what comes next, and begin none of it unasked: a few lines in `AGENTS.md`, above the page, say in which files the
code of each concept lies until it moves; the code moves into its folders one concept at a time, `four-loops check`
naming what crosses a wall; the old page gives up what the accepted entries hold, and those lines of `AGENTS.md` lead
to it no more; the example *Run* goes once they have accepted a concept of their own.
