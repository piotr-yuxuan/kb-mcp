# Search

## Purpose

Find, among more text than anybody can read, the few passages that answer a question, even when the question is asked
in other words than theirs.

## Operational principle

After texts are put in, whoever asks a question is given passages of them, the best first: those that share its words,
and those that a model finds the nearest to its meaning. A passage is given word for word, with the text that it comes
from, where it stands there, and who says it and when, where that is known. A passage that more than one text holds in
the same words is given once, with the name of each of these texts; a short one, such as a word of thanks, may be alike
by chance, and is given for each. When the question is narrowed, to a person, to some months, to one scope, or to
several of these, every passage that is given, or whose text is named with it, holds a part that fits it whole. A
question that is narrowed to some time leaves out the passages of which nothing says when they are, and is told how many
there are in all, whatever they speak of. When limits are set, the passages that come up to them in neither way are
given after all the others, so that an answer may end before them. Where the meaning of the question is not known, or
that of some passages, only words can find them, and the search says so.

## State

- For each text: its passages, in the order in which they stand in it.
- For each passage: its words, the heading under which it stands, the tags of each of its parts and, once it was
  learnt, its meaning.

## Actions

- put (text, tags): the text comes in parts, each with its tags, such as one message with its author, and is cut into
  passages, which may each hold several short parts, or a stretch of a long one. They take the place of the passages
  that it had.
- learn (passage, meaning): a model has said what the passage means, and it can be found by that too.
- take out (text): none of its passages is found any more.
- ask (question, meaning, narrowing, limits): the question comes with its meaning, where a model could say it, and
  passages are given, the best first, with how each was found, and how many were left out because nothing says when they
  are.
- fit (narrowing): the texts that hold a part that fits it whole are named, in no order.

## Words to use

- passage: a stretch of one text, short enough to quote whole and long enough to be understood alone
- question
- tag: something short that is known of a part of a text, such as who says it, or when, that a question may be
  narrowed by
- limit: how good a passage must be, as a share of the best one that was found in the same way; there is one for words
  and one for meaning
- meaning: what a model makes of a text, by which two texts that share no word can be found close

## Words to avoid

- chunk: say passage
- hit: say passage
- score: two ways of finding give numbers that cannot be compared, so none is shown
- embedding: say meaning

## Generic over

Texts: a search needs to know which one a passage comes from, and nothing else of it than its words and its tags.

## What it is not

An answer: it gives passages, and says neither whether their texts have changed since, nor which texts never came in.
Nor an order of documents: one text may give several passages, or none.

## Done here and nowhere else

Cutting a text into passages, and saying which passage comes before which.
