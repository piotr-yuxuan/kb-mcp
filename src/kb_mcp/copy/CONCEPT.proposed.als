-- Copy: the sentences of its entry, each stated so that it can break.

sig Scope {}
sig Document {}
-- What a document says. Its form does not matter here.
sig Text {}
-- The moment of a reading. Moments are ordered by the readings alone, so identities are enough.
sig Moment {}

sig State {
  followed: set Scope,
  -- The documents of each scope, each in one scope at most.
  holds: Scope -> Document,
  text: Document -> lone Text,
  as_of: Scope -> lone Moment,
  gone: Document -> lone Moment,
  broken: set Scope
}

-- What one reading of a scope showed.
sig Reading { shown: Document -> lone Text, at: one Moment }

pred follow[pre, post: State, s: Scope] {
  s not in pre.followed
  post.followed = pre.followed + s
  post.holds = pre.holds
  post.text = pre.text
  post.as_of = pre.as_of
  post.gone = pre.gone
  post.broken = pre.broken
}
pred unfollow[pre, post: State, s: Scope] {
  s in pre.followed
  post.followed = pre.followed - s
  post.holds = pre.holds
  post.text = pre.text
  post.as_of = pre.as_of
  post.gone = pre.gone
  post.broken = pre.broken
}
pred read_whole[pre, post: State, s: Scope, r: Reading] {
  s in pre.followed
  let found = r.shown.Text, missing = pre.holds[s] - r.shown.Text {
    post.holds = (pre.holds - Scope -> found) + s -> found
    post.text = pre.text ++ r.shown
    post.gone = (pre.gone - found -> Moment) + (missing - pre.gone.Moment) -> r.at
  }
  post.followed = pre.followed
  post.as_of = pre.as_of ++ s -> r.at
  post.broken = pre.broken - s
}
pred break_off[pre, post: State, s: Scope, r: Reading] {
  s in pre.followed
  let found = r.shown.Text {
    post.holds = (pre.holds - Scope -> found) + s -> found
    post.text = pre.text ++ r.shown
    post.gone = pre.gone - found -> Moment
  }
  post.followed = pre.followed
  post.as_of = pre.as_of
  post.broken = pre.broken + s
}
pred forget[pre, post: State, s: Scope] {
  let dropped = pre.holds[s] {
    post.holds = pre.holds - s -> Document
    post.text = pre.text - dropped -> Text
    post.gone = pre.gone - dropped -> Moment
  }
  post.followed = pre.followed
  post.as_of = pre.as_of - s -> Moment
  post.broken = pre.broken - s
}
pred step[pre, post: State] {
  (some s: Scope | follow[pre, post, s]) or
  (some s: Scope | unfollow[pre, post, s]) or
  (some s: Scope, r: Reading | read_whole[pre, post, s, r]) or
  (some s: Scope, r: Reading | break_off[pre, post, s, r]) or
  (some s: Scope | forget[pre, post, s])
}

-- What is true at every moment: a document is in one scope, and what is held has a text.
pred sound[s: State] {
  all d: Document | lone s.holds.d
  Scope.(s.holds) = s.text.Text
  s.gone.Moment in Scope.(s.holds)
}

-- "For each scope: its documents"
assert EachInOneScope {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check EachInOneScope for 4

-- "each document that the scope showed can be read here as it stood then"
assert ReadAsItStood {
  all pre, post: State, s: Scope, r: Reading |
    read_whole[pre, post, s, r] implies
      (all d: r.shown.Text | d in post.holds[s] and post.text[d] = r.shown[d] and no post.gone[d])
}
check ReadAsItStood for 4

-- "A scope that cannot be read to its end fails alone"
assert OthersGoOn {
  all pre, post: State, disj s, o: Scope, r: Reading |
    sound[pre] and break_off[pre, post, s, r] and no r.shown.Text & pre.holds[o] implies
      post.holds[o] = pre.holds[o] and post.as_of[o] = pre.as_of[o] and (o in post.broken iff o in pre.broken)
}
check OthersGoOn for 4

-- "A refresh that stopped is finished by another refresh"
assert AnotherRefreshFinishes {
  all a, b, c: State, s: Scope, r, q: Reading |
    break_off[a, b, s, r] and read_whole[b, c, s, q] implies
      s not in c.broken and c.as_of[s] = q.at and q.shown.Text in c.holds[s]
}
check AnotherRefreshFinishes for 4

-- "which reads every scope that is followed"
assert AStoppedScopeIsStillFollowed {
  all pre, post: State, s: Scope, r: Reading | break_off[pre, post, s, r] implies s in post.followed
}
check AStoppedScopeIsStillFollowed for 4

-- "it keeps the documents that came, and stays as old as it was"
assert BrokenReadingAgesNothing {
  all pre, post: State, s: Scope, r: Reading |
    sound[pre] and break_off[pre, post, s, r] implies
      post.as_of = pre.as_of and (all d: Document | some post.gone[d] implies post.gone[d] = pre.gone[d])
}
check BrokenReadingAgesNothing for 4

-- "A document that a whole reading no longer shows stays in the copy"
assert NothingLeavesUnasked {
  all pre, post: State, d: Document |
    step[pre, post] and d in Scope.(pre.holds) and d not in Scope.(post.holds) implies
      (some s: Scope | d in pre.holds[s] and no post.holds[s] and no post.as_of[s] and post.followed = pre.followed)
}
check NothingLeavesUnasked for 4

-- "is said to be gone from that reading on, until its scope shows it again"
assert GoneFromTheFirstReadingWithoutIt {
  all a, b, c: State, s: Scope, r1, r2: Reading, d: Document |
    sound[a] and d in a.holds[s] and no a.gone[d] and no r1.shown[d] and no r2.shown[d] and
    read_whole[a, b, s, r1] and read_whole[b, c, s, r2] implies c.gone[d] = r1.at
}
check GoneFromTheFirstReadingWithoutIt for 4

-- "After I follow a scope of a source, and the scope has been read whole, each document that the scope showed can be"
run Story {
  some disj a, b, c, d: State, s: Scope, r1, r2: Reading, x: Document |
    no a.followed and no a.holds and no a.text and no a.as_of and no a.gone and no a.broken and
    follow[a, b, s] and some r1.shown[x] and read_whole[b, c, s, r1] and no r2.shown[x] and
    r1.at != r2.at and read_whole[c, d, s, r2] and d.text[x] = r1.shown[x] and d.gone[x] = r2.at
} for 4
