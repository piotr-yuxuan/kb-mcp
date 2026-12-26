-- Search: the sentences of its entry, each stated so that it can break.

sig Text {}
sig Tag {}
sig Word {}
sig Meaning {}
sig Moment {}
-- A part of a text, such as one message, with what is known of it.
sig Part { tags: set Tag, at: lone Moment }
sig Passage { from: one Text, says: set Word, parts: some Part }
-- Those that are too long to be alike by chance.
sig Long in Passage {}
pred alike[p, x: Passage] { p = x or (p + x in Long and p.says = x.says) }

-- One way to cut a text into passages of it.
sig Cut { of: one Text, into: set Passage }
fact { all k: Cut | k.into.from in k.of }

-- Left out here, and told in the trade-offs: a search goes so deep and no deeper, and small words are not looked for
-- beside others.
-- A question: its words, what it means, where a model could say so, and what it is narrowed to. One that is narrowed
-- to some time takes the moments of it.
sig Question { asks: set Word, means: lone Meaning, narrowed: set Tag, within: set Moment }

-- The passages that a question was given, and those that it is told were left out. Their order needs no claim.
sig Reply { given: set Passage, undated: set Passage }

sig State { cut: Text -> Passage, learnt: Passage -> lone Meaning }

pred put[pre, post: State, k: Cut] {
  post.cut = (pre.cut - k.of -> Passage) + k.of -> k.into
  post.learnt = pre.learnt - (pre.cut[k.of] - k.into) -> Meaning
}
pred learn[pre, post: State, p: Passage, m: Meaning] {
  p in Text.(pre.cut)
  post.cut = pre.cut
  post.learnt = pre.learnt ++ p -> m
}
pred take_out[pre, post: State, t: Text] {
  some pre.cut[t]
  post.cut = pre.cut - t -> Passage
  post.learnt = pre.learnt - pre.cut[t] -> Meaning
}
-- Two meanings are close when they are one: how close is close enough does not matter here.
-- A passage fits a narrowing when one of its parts does, whole.
pred fits[p: Passage, q: Question] {
  some x: p.parts | q.narrowed in x.tags and (some q.within implies some x.at & q.within)
}
pred ask[pre, post: State, q: Question, r: Reply] {
  let found = { p: Text.(pre.cut) |
    fits[p, q] and (some p.says & q.asks or some pre.learnt[p] & q.means) } {
      r.given in found
      all p: found | one g: r.given | alike[g, p]
    }
  r.undated = { p: Text.(pre.cut) |
    some q.within and not fits[p, q] and some x: p.parts | q.narrowed in x.tags and no x.at }
  post.cut = pre.cut
  post.learnt = pre.learnt
}
pred step[pre, post: State] {
  (some k: Cut | put[pre, post, k]) or
  (some p: Passage, m: Meaning | learn[pre, post, p, m]) or
  (some t: Text | take_out[pre, post, t]) or
  (some q: Question, r: Reply | ask[pre, post, q, r])
}

-- What is true at every moment: a passage is of the text that it stands under, and only one in force is learnt.
pred sound[s: State] {
  all t: Text | s.cut[t].from in t
  s.learnt.Meaning in Text.(s.cut)
}

-- "For each text: its passages"
assert PassagesAreOfTheirText {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check PassagesAreOfTheirText for 4

-- "They take the place of the passages that
-- it had."
assert NothingOldIsGiven {
  all a, b, c: State, k: Cut, q: Question, r: Reply |
    sound[a] and put[a, b, k] and ask[b, c, q, r] implies (r.given & from.(k.of)) in k.into
}
check NothingOldIsGiven for 4

-- "none of its passages is found any more"
assert TakenOutIsNotFound {
  all a, b, c: State, t: Text, q: Question, r: Reply |
    sound[a] and take_out[a, b, t] and ask[b, c, q, r] implies no r.given & from.t
}
check TakenOutIsNotFound for 4

-- "holds a part that fits it whole"
assert EveryPassageFits {
  all a, b: State, q: Question, r: Reply, p: Passage |
    ask[a, b, q, r] and p in r.given implies
      (some x: p.parts | no q.narrowed - x.tags and (no q.within or x.at in q.within and some x.at))
}
check EveryPassageFits for 4

-- "leaves out the passages of which nothing
-- says when they are, and is told how many there are in all"
assert TheUndatedAreCounted {
  all a, b: State, q: Question, r: Reply, p: Passage |
    ask[a, b, q, r] and some q.within and p in Text.(a.cut) and q.narrowed in p.parts.tags and
    no p.parts.at and one p.parts implies p in r.undated - r.given
}
check TheUndatedAreCounted for 4

-- "Where the meaning of the question is not known, or that
-- of some passages, only words can find them"
assert WordsAloneStillFind {
  all a, b: State, q: Question, r: Reply, p: Passage |
    ask[a, b, q, r] and (no q.means or no a.learnt[p]) and p in Text.(a.cut) and fits[p, q] and
    some p.says & q.asks
      implies some g: r.given | alike[g, p]
}
check WordsAloneStillFind for 4

-- "A passage that more than one text holds in the same words is given once"
assert TheSameWordsAreGivenOnce {
  all a, b: State, q: Question, r: Reply, disj x, y: Passage |
    ask[a, b, q, r] and x + y in r.given & Long implies x.says != y.says
}
check TheSameWordsAreGivenOnce for 4

-- "those that share its words, and those that a model finds the nearest to its meaning"
run Story {
  some disj a, b, c: State, k: Cut, q: Question, r: Reply, disj p1, p2: Passage, m: Meaning |
    no a.cut and no a.learnt and put[a, b, k] and k.into = p1 + p2 and learn[b, c, p2, m] and
    no p2.says & q.asks and q.means = m and some p1.says & q.asks and ask[c, c, q, r] and r.given = p1 + p2
} for 4
