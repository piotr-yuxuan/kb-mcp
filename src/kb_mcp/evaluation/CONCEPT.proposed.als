-- Evaluation: the sentences of its entry, each stated so that it can break.

sig Question {}
sig Document {}
-- What answers a question: words of a document.
sig Words { of: one Document }
sig Way {}
sig Trial { way: one Way, gave: Question -> Words }

sig State { kept: set Question, expected: Question -> Words, judged: set Question,
  done: Trial -> Question, came: Trial -> Question -> Words }

pred keep[pre, post: State, q: Question] {
  post.kept = pre.kept + q
  post.expected = pre.expected
  post.judged = pre.judged
  post.done = pre.done
  post.came = pre.came
}
pred judge[pre, post: State, q: Question, w: set Words] {
  q in pre.kept
  post.kept = pre.kept
  post.judged = pre.judged + q
  post.expected = (pre.expected - q -> Words) + q -> w
  post.done = pre.done
  post.came = pre.came
}
pred try[pre, post: State, t: Trial] {
  no pre.done[t] and some pre.expected
  post.kept = pre.kept
  post.expected = pre.expected
  post.judged = pre.judged
  -- A question that nothing answers is not golden, and is not asked.
  post.done = pre.done + t -> pre.expected.Words
  post.came = pre.came + t -> (pre.expected.Words <: t.gave)
}
pred takeOut[pre, post: State, d: Document] {
  post.kept = pre.kept
  post.expected = pre.expected
  post.judged = pre.judged
  post.done = pre.done
  post.came = pre.came - Trial -> Question -> of.d
}
pred step[pre, post: State] {
  (some q: Question | keep[pre, post, q]) or
  (some q: Question | judge[pre, post, q, none]) or
  (some q: Question, w: Words | judge[pre, post, q, w]) or
  (some t: Trial | try[pre, post, t]) or
  (some d: Document | takeOut[pre, post, d])
}

-- What is true at every moment: only a question that was judged has words expected, and it was kept before.
pred sound[s: State] {
  s.judged in s.kept
  s.expected.Words in s.judged
  Trial.(s.done) in s.judged
}

-- "For each question that I have judged: the words that answer it"
assert OnlyJudgedQuestionsAreTried {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check OnlyJudgedQuestionsAreTried for 4

-- "one that nothing answers is not golden"
assert NothingToExpectIsNotTried {
  all a, b, c: State, q: Question, t: Trial |
    judge[a, b, q, none] and try[b, c, t] implies q not in c.done[t]
}
check NothingToExpectIsNotTried for 4

-- "which are kept for good"
assert QuestionsAreKeptForGood {
  all pre, post: State | step[pre, post] implies no pre.kept - post.kept
}
check QuestionsAreKeptForGood for 4

-- "When two ways of searching are tried on the same questions"
assert TwoTrialsInARowAskTheSame {
  all a, b, c: State, disj t, u: Trial |
    no a.done and try[a, b, t] and try[b, c, u] implies c.done[t] = c.done[u]
}
check TwoTrialsInARowAskTheSame for 4

-- "what came of it leaves every trial"
assert TakenOutLeavesEveryTrial {
  all pre, post: State, d: Document |
    takeOut[pre, post, d] implies no (Trial -> Question -> of.d) & post.came
}
check TakenOutLeavesEveryTrial for 4

-- "is measured by what I said last of each"
assert JudgingAgainChangesNoTrial {
  all pre, post: State, q: Question, w: set Words | judge[pre, post, q, w] implies post.came = pre.came
}
check JudgingAgainChangesNoTrial for 4

-- "After I say which words of which documents answer a question"
run Story {
  some disj a, b, c, d: State, q: Question, w: Words, t: Trial |
    no a.kept and no a.expected and no a.judged and no a.done and
    keep[a, b, q] and judge[b, c, q, w] and try[c, d, t] and q in d.done[t] and d.came[t][q] = w
} for 4
