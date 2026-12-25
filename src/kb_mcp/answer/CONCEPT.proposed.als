-- Answer: the sentences of its entry, each stated so that it can break.

sig Item {}
sig Place {}
sig Answer {}
abstract sig Verdict {}
one sig Found, Nothing, NotAllLookedAt extends Verdict {}

sig State {
  quoted: Answer -> Item,
  over: Answer -> Item,
  missed: Answer -> Place,
  says: Answer -> lone Verdict
}

pred quote[pre, post: State, a: Answer, i: Item] {
  no pre.says[a]
  -- Whether there is room is not said here: both can happen. An item is as small as it need be to fit or not.
  (post.quoted = pre.quoted + a -> i and post.over = pre.over) or
  (post.quoted = pre.quoted and post.over = pre.over + a -> i)
  post.missed = pre.missed
  post.says = pre.says
}
pred miss[pre, post: State, a: Answer, p: Place] {
  no pre.says[a]
  post.quoted = pre.quoted
  post.over = pre.over
  post.missed = pre.missed + a -> p
  post.says = pre.says
}
pred give[pre, post: State, a: Answer] {
  no pre.says[a]
  post.quoted = pre.quoted
  post.over = pre.over
  post.missed = pre.missed
  (some pre.missed[a]) implies post.says = pre.says + a -> NotAllLookedAt else
    ((some pre.quoted[a] + pre.over[a]) implies post.says = pre.says + a -> Found
      else post.says = pre.says + a -> Nothing)
}
pred go_on[pre, post: State, a, b: Answer] {
  a != b and some pre.says[a] and some pre.over[a]
  no pre.says[b] and no pre.quoted[b] and no pre.over[b] and no pre.missed[b]
  -- What the first left over is offered to the second, which quotes some of it.
  some post.quoted[b]
  pre.over[a] in post.quoted[b] + post.over[b]
  -- More may come only of a place that the first missed, and that can be looked at now.
  no pre.missed[a] - post.missed[b] implies post.quoted[b] + post.over[b] = pre.over[a]
  no post.quoted[b] & post.over[b]
  post.quoted - b -> Item = pre.quoted
  post.over - b -> Item = pre.over
  -- What cannot be looked at now may be more than the first missed, or less.
  post.missed - b -> Place = pre.missed
  post.says = pre.says
}
pred step[pre, post: State] {
  (some a: Answer, i: Item | quote[pre, post, a, i]) or
  (some a: Answer, p: Place | miss[pre, post, a, p]) or
  (some a: Answer | give[pre, post, a]) or
  (some a, b: Answer | go_on[pre, post, a, b])
}

-- "says that nothing was found only when there is no such place"
assert NoSilenceForProof {
  all a, b, c, d: State, x: Answer, p: Place |
    miss[a, b, x, p] and step[b, c] and give[c, d, x] implies d.says[x] != Nothing
}
check NoSilenceForProof for 4

-- "What does not fit is not dropped in silence"
assert NothingIsDropped {
  all a, b, c, d: State, x: Answer, i: Item |
    quote[a, b, x, i] and step[b, c] and give[c, d, x] implies
      i in d.quoted[x] + d.over[x] and d.says[x] != Nothing
}
check NothingIsDropped for 4

-- "the answer is written, and changes no more"
assert GivenIsFinal {
  all pre, post: State, x: Answer |
    step[pre, post] and some pre.says[x] implies
      post.quoted[x] = pre.quoted[x] and post.over[x] = pre.over[x] and
      post.missed[x] = pre.missed[x] and post.says[x] = pre.says[x]
}
check GivenIsFinal for 4

-- "a new answer takes up what this one left over"
assert GoingOnLosesNothingAndEnds {
  all a, b: State, x, y: Answer | go_on[a, b, x, y] implies {
    a.over[x] in b.quoted[y] + b.over[y]
    a.missed[x] in b.missed[y] implies b.over[y] in a.over[x] and b.over[y] != a.over[x]
  }
}
check GoingOnLosesNothingAndEnds for 4

-- "looks at each place that this one missed and that can be looked at now, and names each that cannot"
assert WhatIsMissedNowIsTold {
  all a, b, c: State, disj x, y: Answer |
    go_on[a, b, x, y] and some b.missed[y] and give[b, c, y] implies c.says[y] = NotAllLookedAt
}
check WhatIsMissedNowIsTold for 4

-- "After something is quoted in an answer"
run Story {
  some disj a, b, c, d, e: State, disj x, y: Answer, disj i, j: Item |
    no a.quoted and no a.over and no a.missed and no a.says and
    quote[a, b, x, i] and quote[b, c, x, j] and i in c.quoted[x] and j in c.over[x] and
    give[c, d, x] and d.says[x] = Found and go_on[d, e, x, y] and e.quoted[y] = j
} for 4 but 5 State
