# The claims of a concept

`CONCEPT.als` states sentences of the entry so that Alloy 6.2 can try to break them. A claim that breaks
shows a case that the entry allows and that nobody had thought of: that case is what you are after. Write
`CONCEPT.proposed.als`; `four-loops check` runs it and says what breaks.

Claim what could be false: of the operational principle, of what is true at every moment, of what an action
may do. Two to five claims serve a concept. Its purpose and its words need none, and a concept without such a
sentence has no claims.

## The pattern

One file for each concept, which opens no other concept's file. These are the claims of the entry *Run*, of
[criteria.md](criteria.md):

```alloy
-- Run: the sentences of its entry, each stated so that it can break.

-- What the entry speaks of. Work is an identity: nothing depends on what it is.
sig Work {}
abstract sig Outcome {}
one sig Done, Failed, Interrupted extends Outcome {}
sig Run { work: one Work }

-- What is known at one moment: the entry's State, as far as a claim needs it.
sig State { started: set Run, outcome: Run -> lone Outcome }

-- One predicate for each action: when it can happen, then every field of State after it.
pred start[pre, post: State, r: Run] {
  r not in pre.started
  post.started = pre.started + r
  post.outcome = pre.outcome
}
pred finish[pre, post: State, r: Run, o: Outcome] {
  r in pre.started and no pre.outcome[r]
  post.started = pre.started
  post.outcome = pre.outcome ++ r -> o
}
-- Any action of the concept, each in parentheses of its own.
pred step[pre, post: State] {
  (some r: Run | start[pre, post, r]) or
  (some r: Run, o: Outcome | finish[pre, post, r, o])
}

-- "A run ends once."
assert EndsOnce {
  all pre, post: State, r: Run |
    step[pre, post] and some pre.outcome[r] implies post.outcome[r] = pre.outcome[r]
}
check EndsOnce for 4

-- "After a piece of work is started as a run, and the run ends, whoever asks later is told how it ended"
assert ToldLater {
  all a, b, c: State, r: Run, o: Outcome |
    finish[a, b, r, o] and step[b, c] implies c.outcome[r] = o
}
check ToldLater for 4

-- "After a piece of work is started as a run, and the run ends, whoever asks later is told how it ended"
run Story {
  some disj a, b, c: State, r: Run |
    no a.started and no a.outcome and start[a, b, r] and finish[b, c, r, Failed] and c.outcome[r] = Failed
} for 4
```

- **The sentence** stands in double quotes in the comment right above its assertion or its `run`: one sentence
  for one claim, word for word as in the entry. Quote no more than the claim asks: a part of the sentence will do.
  No other double quotes in that comment.
  A claim that every `step` keeps `sound` quotes one too: the sentence of the entry's *State* that `sound` restates.
- **Every assertion has its `check`**: without one it was never asked.
- **There is no time**: a moment is an atom of `State`, and an action relates two of them.
- **The operational principle takes two commands**: a `run`, which shows that the story can happen from nothing
  and what is true at its end, and a `check`, which says that it always ends so.

## How to state a sentence

| The sentence says | State it as |
|---|---|
| what stays so: "a run ends once" | over `step`: what was so before any action is so after it |
| what is true at every moment: "a cover is one of the album's own" | a predicate `sound` of one moment, which every `step` keeps |
| what two actions come to: "what is restored is as it was" | over three moments: `delete[a, b, x] and restore[b, c, x] implies c.place[x] = a.place[x]` |
| who alone may do it: "only the owner accepts" | `step` with the person as a parameter: whoever else acts leaves it as it was |
| who else may do it: "an agent may propose" | a `run` in which they do it: a claim that all are treated alike holds where all are refused |
| which of several it is: "the first of `copy`, `derive`, `rows` is kept" | the very value, worked out from the fields: a claim that their order does not matter holds where the last is kept |

## Try each claim

A claim that holds has said something only if it can break. Spoil one line of an action, and see whether the check
breaks. Do it in a copy outside git, never in the project: the journal of the project records each claim that breaks, as
if it had found something, and the owner reads there whether claims help them.

```sh
copy="$(mktemp -d)"
tar -cf - four-loops.toml src/run | tar -xf - -C "$copy"   # the settings, and the concept's folder
echo "$copy"
```

Edit `CONCEPT.proposed.als` there, and run `(cd <the copy> && four-loops check)`. Read its lines `claim:` alone: the page is not
in the copy. Spoil one line at a time, from the text as it was. In *Run*:

| Spoil | What breaks |
|---|---|
| `finish` without `no pre.outcome[r]` | EndsOnce and ToldLater |
| `finish` with `post.outcome = pre.outcome` | ToldLater, and Story finds nothing; EndsOnce still holds |
| `start` without its line on `outcome` | EndsOnce and ToldLater |
| `finish` without `r in pre.started` | nothing |

The last line says that no claim needs that condition: claim the sentence that it serves, or drop it.

A claim that breaks somewhere may still hold while its sentence is false. So go through the sentences too: for each one
quoted, spoil the actions as somebody might build them by mistake, so that the sentence is false. Where every check still
passes, state a stronger claim, or quote only what the claim asks. A stronger claim that breaks on the text as it stands is
what you are after. Once is enough: whoever goes on looking nearly always finds another mistake that passes.

## When a claim breaks

Tell the counterexample as a story in the entry's words, then judge the story, not the Alloy.

- **The story needs something that the entry forbids, or an action does what nobody meant**: the mistake is
  yours. Mend the claims.
- **It begins at a moment that no story could reach**: say what is true at every moment in `sound`, claim that
  each `step` keeps it, and take `sound[pre]` as given.
- **By the entry as it is written, it can happen**: the entry is at odds with itself, or silent. It is a
  question to the owner, and the counterexample is its case. Give that half of the sentence a claim of its own:
  while a claim breaks, it notices nothing else.

Never make a claim pass by a fact, a smaller scope, a weaker sentence or one more condition on an action,
unless the entry says that condition. This one breaks, and is the owner's:

```alloy
-- Album: the sentences of its entry, each stated so that it can break.
sig Picture {}
sig Album {}

sig State { album: Picture -> lone Album, cover: Album -> lone Picture }

pred add[pre, post: State, p: Picture, a: Album] {
  no pre.album[p]
  post.album = pre.album ++ p -> a
  post.cover = pre.cover
}
pred move[pre, post: State, p: Picture, a: Album] {
  some pre.album[p] and pre.album[p] != a
  post.album = pre.album ++ p -> a
  post.cover = pre.cover
}
pred choose[pre, post: State, a: Album, p: Picture] {
  pre.album[p] = a
  post.album = pre.album
  post.cover = pre.cover ++ a -> p
}
pred step[pre, post: State] {
  (some p: Picture, a: Album | add[pre, post, p, a]) or
  (some p: Picture, a: Album | move[pre, post, p, a]) or
  (some a: Album, p: Picture | choose[pre, post, a, p])
}

-- What is true at every moment.
pred sound[s: State] { all a: Album, p: s.cover[a] | s.album[p] = a }

-- "The cover of an album is one of its own pictures."
assert CoverIsItsOwn {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check CoverIsItsOwn for 4
```

- *What the counterexample says*: a picture is its album's cover; `move` takes it to another album; the first
  album still has it as its cover.
- *The case*: Ada puts two pictures in the album Holidays and chooses the one of the beach as its cover. In May
  she moves the beach to the album Family. What does Holidays show as its cover? One ending: nothing, until she
  chooses another. The other: the beach, though it is no longer in Holidays.
- *If the owner chooses the first*: the entry gains "When the cover of an album moves to another, the album
  has none", and the last line of `move` becomes `post.cover = pre.cover - Album -> p`. The claim then holds.

To find the case that parts two readings of one sentence, write each as a predicate of a moment and claim that
they agree: the counterexample is the case. Take that claim out once the owner has answered.

## What the check asks of the file itself

Beside your claims, `four-loops check` asks four questions of the file. An error among them is yours to mend.

- *Consistent*: some world satisfies it.
- *Not vacuous*: each thing, each field and each action can be there. An action that never happens makes every
  claim about it hold.
- *Distinct*: no two fields are always equal; else one idea has two names.
- *Independent*: no field follows from the others. One that does is a function, `fun`, and not a field.

## What Alloy punishes

| You write | What happens | Write |
|---|---|---|
| one of Alloy's own words as a name, such as a field `since` or an action `open`: `Int`, `String`, `abstract`, `after`, `all`, `always`, `and`, `as`, `assert`, `before`, `but`, `check`, `disj`, `else`, `enum`, `eventually`, `exactly`, `expect`, `extends`, `fact`, `for`, `fun`, `historically`, `iden`, `iff`, `implies`, `in`, `int`, `let`, `lone`, `module`, `no`, `none`, `not`, `once`, `one`, `open`, `or`, `pred`, `private`, `releases`, `run`, `seq`, `set`, `sig`, `since`, `some`, `steps`, `sum`, `this`, `triggered`, `univ`, `until`, `var` | "`since` is a word that Alloy keeps for itself" | `pre`, `post`; a longer name, such as `open_shop` |
| `s'` as a name | "possible tokens that can appear here": the prime is Alloy's too | `post` |
| `var`, a prime, `always`, `after`, `;` | an error of `four-loops check`: claims have no time | an action over two moments |
| an action that says nothing of one field | that field may become anything, and claims break for no reason | a line for each field of `State`, such as `post.outcome = pre.outcome` |
| `pre.outcome + r -> o`, when the field is `lone` | a second outcome becomes impossible instead of wrong, so the claim holds for nothing | `++`, which replaces |
| a claim that repeats a condition of its own action | it holds whatever the entry means | what follows, over `step` |
| a claim that calls the `fun` or the `pred` with which its action decides | where that one is wrong, both are, and the claim holds | what the sentence says, from the fields alone |
| a `fact` for what the actions should keep | nothing can break it any more | `sound`; keep a `fact` for what no action can change, such as "two pictures with the same pixels are one" |
| `pre.outcome[r] in Done` | true also when `r` has no outcome | `pre.outcome[r] = Done` |
| `some r: Run \| ... or some w: Work \| ...` | where there is no run, the second half is never tried | parentheses round each part |
| a parameter with the name of a field | "This cannot be a legal relational join" | another name |
| `some failed: set Failure \| ...`, for an action that takes a set of things | "higher-order quantification that could not be skolemized", and no claim is checked | a signature that holds the set, `sig Build { failed: set Failure }`, and `some b: Build \| ...` |
| a story of five moments `for 4` | it finds nothing: moments count too | `for 4 but 5 State` |
| `#s.on > 7` | never true: numbers go from -8 to 7 | `some`, `lone`, or sets compared |
| `a or b implies c` | it is read as `a or (b implies c)`, so that the claim holds for nothing wherever `a` does | `(a or b) implies c` |
| a parameter with a narrower bound, such as `who: Owner` in `pred accept[...]` | the bound is not enforced: whoever calls `accept` with another person is not stopped | the condition in the body, `who = Owner` |
| a claim that takes an action's name for what was done, such as `step[a, b] implies accept[a, b, who, i]` | it cannot tell an action from another with the same effect | what differs between the two moments |
