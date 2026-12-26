-- Evaluation: the sentences of its entry, each stated so that it can break.

-- What somebody asked: some words, and what they narrowed them to, if to anything.
sig Said {}
sig Limit {}
sig Question { said: one Said, narrowed: lone Limit }
fact { all p, q: Question | p.said = q.said and p.narrowed = q.narrowed implies p = q }
sig Document {}
-- What answers a question: words of a document.
sig Words { of: one Document }
sig Way {}
-- `held` are the words that their documents held still when it was tried, and `known` what could be looked for.
sig Trial { way: one Way, held: set Words, known: set Limit, gave: Question -> Words }

sig State { kept: set Question, expected: Question -> Words, judged: set Question, helps: Question -> Document,
  done: Trial -> Question, came: Trial -> Question -> Words }

pred keep[pre, post: State, s: Said, l: set Limit] {
  some q: Question | q.said = s and q.narrowed = l and post.kept = pre.kept + q
  post.expected = pre.expected
  post.judged = pre.judged
  post.helps = pre.helps
  post.done = pre.done
  post.came = pre.came
}
-- What a file says of a question beside what answers it.
pred know[pre, post: State, q: Question, d: set Document] {
  q in pre.kept
  post.kept = pre.kept
  post.expected = pre.expected
  post.judged = pre.judged
  post.helps = (pre.helps - q -> Document) + q -> d
  post.done = pre.done
  post.came = pre.came
}
pred judge[pre, post: State, q: Question, w: set Words] {
  q in pre.kept
  post.kept = pre.kept
  post.judged = pre.judged + q
  post.expected = (pre.expected - q -> Words) + q -> w
  post.helps = pre.helps
  post.done = pre.done
  post.came = pre.came
}
-- What a file of mine says: of some of its questions what answers them, or that nothing does; and of some, not always
-- the same, what helps, or that nothing does.
sig File {
  asks, judges, aids: set Question,
  answers: Question -> Words,
  helping: Question -> Document
}
fact {
  all f: File | f.judges + f.aids in f.asks and f.answers.Words in f.judges and f.helping.Document in f.aids
}
pred writeDown[s: State, f: File] {
  f.asks = s.kept
  f.judges = s.judged
  f.answers = s.expected
  f.aids = s.helps.Document
  f.helping = s.helps
}
pred takeIn[pre, post: State, f: File] {
  post.kept = pre.kept + f.asks
  post.judged = pre.judged + f.judges
  post.expected = (pre.expected - f.judges -> Words) + f.answers
  post.helps = (pre.helps - f.aids -> Document) + f.helping
  post.done = pre.done
  post.came = pre.came
}
pred try[pre, post: State, t: Trial] {
  no pre.done[t] and some pre.expected
  post.kept = pre.kept
  post.expected = pre.expected
  post.judged = pre.judged
  post.helps = pre.helps
  -- A question that nothing answers is not golden: no trial counts it. Nor one of which a document changed, nor one
  -- that was narrowed to what cannot be looked for.
  let asked = { q: pre.expected.Words | pre.expected[q] in t.held and q.narrowed in t.known } {
    post.done = pre.done + t -> asked
    post.came = pre.came + t -> (asked <: t.gave)
  }
}
pred takeOut[pre, post: State, d: Document] {
  let answered = pre.expected.(of.d) {
    post.kept = pre.kept
    post.expected = pre.expected - answered -> Words
    post.judged = pre.judged - answered
  }
  post.helps = pre.helps - Question -> d
  -- Each trial forgets the questions that the document answered or came to, with all that came to them.
  let lost = (pre.expected + Trial.(pre.came)).(of.d) {
    post.done = pre.done - Trial -> lost
    post.came = pre.came - Trial -> lost -> Words
  }
}
pred step[pre, post: State] {
  (some s: Said | keep[pre, post, s, none]) or
  (some s: Said, l: Limit | keep[pre, post, s, l]) or
  (some q: Question, d: Document | know[pre, post, q, d]) or
  (some q: Question | judge[pre, post, q, none]) or
  (some q: Question, w: Words | judge[pre, post, q, w]) or
  (some f: File | takeIn[pre, post, f]) or
  (some t: Trial | try[pre, post, t]) or
  (some d: Document | takeOut[pre, post, d])
}

-- What is true at every moment: only a question that was judged has words expected, and it was kept before.
pred sound[s: State] {
  s.judged in s.kept
  s.expected.Words in s.judged
  Trial.(s.done) in s.kept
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

-- "in the words of whoever asked them and with what they narrowed them to"
assert KeptWithWhatItWasNarrowedTo {
  all a, b: State, s: Said, l: set Limit |
    keep[a, b, s, l] implies some q: b.kept | q.said = s and q.narrowed = l
}
check KeptWithWhatItWasNarrowedTo for 4

-- "the same words, narrowed otherwise, are another question"
assert NarrowedOtherwiseIsAnother {
  all a, b, c, d: State, s: Said, l, m: set Limit, w: set Words, p: Question |
    l != m and keep[a, b, s, l] and keep[b, c, s, m] and p.said = s and p.narrowed = l and judge[c, d, p, w]
      implies some q: d.kept - p | q.said = s and d.expected[q] = a.expected[q]
}
check NarrowedOtherwiseIsAnother for 4

-- "each that was narrowed to something that cannot be looked for"
assert WhatCannotBeLookedForIsLeftOut {
  all a, b: State, t: Trial, q: Question |
    try[a, b, t] and some q.narrowed - t.known implies q not in b.done[t]
}
check WhatCannotBeLookedForIsLeftOut for 4

-- "When two ways of searching are tried on the same questions"
assert TwoTrialsInARowAskTheSame {
  all a, b, c: State, disj t, u: Trial |
    no a.done and t.held = u.held and t.known = u.known and try[a, b, t] and try[b, c, u] implies c.done[t] = c.done[u]
}
check TwoTrialsInARowAskTheSame for 4

-- "I want this document kept nowhere"
assert TakenOutIsKeptNowhere {
  all pre, post: State, d: Document | takeOut[pre, post, d] implies
    no (Trial -> Question -> of.d) & post.came and no (Question -> of.d) & post.expected and no post.helps.d
}
check TakenOutIsKeptNowhere for 4

-- "no trial counts as having asked a question that it answered or came to"
assert EachTrialForgetsAlike {
  all pre, post: State, d: Document, t, u: Trial, q: Question |
    takeOut[pre, post, d] and q in pre.done[t] & pre.done[u] implies (q in post.done[t] iff q in post.done[u])
}
check EachTrialForgetsAlike for 4

-- "What came of it leaves every trial"
assert NoTrialCountsWhatItLost {
  all pre, post: State, d: Document, t: Trial, q: Question |
    takeOut[pre, post, d] and q in post.done[t] implies post.came[t][q] = pre.came[t][q]
}
check NoTrialCountsWhatItLost for 4

-- "A question that it answered is judged no more"
assert WhatItAnsweredIsNotTriedAgain {
  all a, b, c: State, d: Document, q: Question, t: Trial |
    takeOut[a, b, d] and some a.expected[q] & of.d and try[b, c, t] implies q not in c.done[t]
}
check WhatItAnsweredIsNotTriedAgain for 4

-- "Each question that nothing answers, and that is not left out, is asked too, but how much came
-- to it is only told, and kept in no trial."
assert WhatHelpsAnswersNothing {
  all a, b, c: State, q: Question, d: Document, t: Trial |
    no a.expected[q] and know[a, b, q, d] and try[b, c, t] implies q not in c.done[t]
}
check WhatHelpsAnswersNothing for 4

-- "is measured by what I said last of each"
assert JudgingAgainChangesNoTrial {
  all pre, post: State, q: Question, w: set Words | judge[pre, post, q, w] implies post.came = pre.came
}
check JudgingAgainChangesNoTrial for 4

-- "every question that was asked, with all that I said of it, is given as such a file"
assert MyFileSaysAllIJudged {
  all a, b, c: State, f: File |
    writeDown[a, f] and no b.kept + b.judged and no b.expected and no b.helps and takeIn[b, c, f]
      implies c.kept = a.kept and c.judged = a.judged and c.expected = a.expected and c.helps = a.helps
}
check MyFileSaysAllIJudged for 4

-- "One of which it does not say what answers it is kept too, and whatever it does not say of a
-- question stands as I said it before"
assert AFileThatSaysNothingTakesNothingBack {
  all a, b: State, f: File, q: Question |
    takeIn[a, b, f] and q in f.asks implies
      q in b.kept and
      (q not in f.judges implies b.expected[q] = a.expected[q] and (q in b.judged iff q in a.judged)) and
      (q not in f.aids implies b.helps[q] = a.helps[q])
}
check AFileThatSaysNothingTakesNothingBack for 4

-- "After I say which words of which documents answer a question"
run Story {
  some disj a, b, c, d: State, q: Question, w: Words, t: Trial |
    no a.kept and no a.expected and no a.judged and no a.done and
    keep[a, b, q.said, q.narrowed] and judge[b, c, q, w] and try[c, d, t] and q in d.done[t] and d.came[t][q] = w
} for 4
