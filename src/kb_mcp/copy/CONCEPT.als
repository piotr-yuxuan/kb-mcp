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
  -- As of when a document stood so, and as of when a scope is known whole.
  stood: Document -> lone Moment,
  as_of: Scope -> lone Moment,
  gone: Document -> lone Moment,
  broken: set Scope
}

-- What one reading of a scope showed: documents that came with what they say, and others that it listed, whose text
-- could not be read.
sig Reading { shown: Document -> lone Text, listed: set Document, at: one Moment }
fact { all r: Reading | no r.shown.Text & r.listed }

pred follow[pre, post: State, s: Scope] {
  post.followed = pre.followed + s
  post.holds = pre.holds
  post.text = pre.text
  post.stood = pre.stood
  post.as_of = pre.as_of
  post.gone = pre.gone
  post.broken = pre.broken
}
pred unfollow[pre, post: State, s: Scope] {
  post.followed = pre.followed - s
  post.holds = pre.holds
  post.text = pre.text
  post.stood = pre.stood
  post.as_of = pre.as_of
  post.gone = pre.gone
  post.broken = pre.broken
}
pred read_whole[pre, post: State, s: Scope, r: Reading] {
  s in pre.followed and no r.listed
  let found = r.shown.Text, missing = pre.holds[s] - r.shown.Text {
    post.holds = (pre.holds - Scope -> found) + s -> found
    post.text = pre.text ++ r.shown
    post.stood = pre.stood ++ found -> r.at
    post.gone = (pre.gone - found -> Moment) + (missing - pre.gone.Moment) -> r.at
  }
  post.followed = pre.followed
  post.as_of = pre.as_of ++ s -> r.at
  post.broken = pre.broken - s
}
pred break_off[pre, post: State, s: Scope, r: Reading] {
  s in pre.followed
  -- One that is only listed is here already, or not at all: it stands in this scope, and is as old as it was.
  let found = r.shown.Text, seen = found + (r.listed & Scope.(pre.holds)) {
    post.holds = (pre.holds - Scope -> seen) + s -> seen
    post.text = pre.text ++ r.shown
    post.stood = pre.stood ++ found -> r.at
    post.gone = pre.gone - seen -> Moment
  }
  post.followed = pre.followed
  post.as_of = pre.as_of
  post.broken = pre.broken + s
}
pred forget[pre, post: State, s: Scope] {
  let dropped = pre.holds[s] {
    post.holds = pre.holds - s -> Document
    post.text = pre.text - dropped -> Text
    post.stood = pre.stood - dropped -> Moment
    post.gone = pre.gone - dropped -> Moment
  }
  post.followed = pre.followed - s
  post.as_of = pre.as_of - s -> Moment
  post.broken = pre.broken - s
}
pred forget_document[pre, post: State, d: Document] {
  post.holds = pre.holds - Scope -> d
  post.text = pre.text - d -> Text
  post.stood = pre.stood - d -> Moment
  post.gone = pre.gone - d -> Moment
  post.followed = pre.followed
  post.as_of = pre.as_of
  post.broken = pre.broken
}
pred step[pre, post: State] {
  (some s: Scope | follow[pre, post, s]) or
  (some s: Scope | unfollow[pre, post, s]) or
  (some s: Scope, r: Reading | read_whole[pre, post, s, r]) or
  (some s: Scope, r: Reading | break_off[pre, post, s, r]) or
  (some s: Scope | forget[pre, post, s]) or
  (some d: Document | forget_document[pre, post, d])
}

-- What is true at every moment: a document is in one scope, and what is held has a text and a date.
pred sound[s: State] {
  all d: Document | lone s.holds.d
  Scope.(s.holds) = s.text.Text
  Scope.(s.holds) = s.stood.Moment
  s.gone.Moment in Scope.(s.holds)
}

-- "in one scope of its source at a time"
assert EachInOneScope {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check EachInOneScope for 4

-- "as it
-- stood at the last reading that showed it"
assert ReadAsItStood {
  all pre, post: State, s: Scope, r: Reading |
    (read_whole[pre, post, s, r] or break_off[pre, post, s, r]) implies
      (all d: r.shown.Text |
        d in post.holds[s] and post.text[d] = r.shown[d] and post.stood[d] = r.at and no post.gone[d])
}
check ReadAsItStood for 4

-- "the copy says as of when that"
assert NoOtherDateMoves {
  all pre, post: State, s: Scope, r: Reading, d: Document |
    (read_whole[pre, post, s, r] or break_off[pre, post, s, r]) and no r.shown[d] implies
      post.stood[d] = pre.stood[d] and post.text[d] = pre.text[d]
}
check NoOtherDateMoves for 4

-- "A scope that cannot be read to its end fails alone"
assert OthersGoOn {
  all pre, post: State, disj s, o: Scope, r: Reading |
    sound[pre] and break_off[pre, post, s, r] and no (r.shown.Text + r.listed) & pre.holds[o] implies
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
assert OnlyWhatIFollowIsRead {
  all pre, post: State, s: Scope, r: Reading |
    (read_whole[pre, post, s, r] or break_off[pre, post, s, r]) implies s in pre.followed and s in post.followed
}
check OnlyWhatIFollowIsRead for 4

-- "from now on, this scope is one of those that a refresh reads"
assert IChooseWhatIsFollowed {
  all pre, post: State, s: Scope | step[pre, post] implies
    ((follow[pre, post, s] implies s in post.followed) and
     (s in post.followed - pre.followed implies follow[pre, post, s]) and
     (s in pre.followed - post.followed implies (unfollow[pre, post, s] or forget[pre, post, s])))
}
check IChooseWhatIsFollowed for 4

-- "its documents stay, and grow old"
assert OnlyItsOwnReadingMakesAScopeNew {
  all pre, post: State, s: Scope | step[pre, post] and post.as_of[s] != pre.as_of[s] implies
    (forget[pre, post, s] or some r: Reading | read_whole[pre, post, s, r])
}
check OnlyItsOwnReadingMakesAScopeNew for 4

-- "when its last reading broke
-- off, why"
assert OnlyItsOwnReadingBreaksAScope {
  all pre, post: State, s: Scope | step[pre, post] and not (s in post.broken iff s in pre.broken) implies
    (forget[pre, post, s] or some r: Reading | read_whole[pre, post, s, r] or break_off[pre, post, s, r])
}
check OnlyItsOwnReadingBreaksAScope for 4

-- "the scope is followed no more, and all its documents are removed"
assert NothingOfAForgottenScopeStays {
  all pre, post: State, s: Scope | forget[pre, post, s] implies
    (s not in post.followed + post.broken and no post.as_of[s] and no post.holds[s])
}
check NothingOfAForgottenScopeStays for 4

-- "the scope stays as old as it was"
assert BrokenReadingAgesNothing {
  all pre, post: State, s: Scope, r: Reading |
    sound[pre] and break_off[pre, post, s, r] implies
      post.as_of = pre.as_of and (all d: Document | some post.gone[d] implies post.gone[d] = pre.gone[d])
}
check BrokenReadingAgesNothing for 4

-- "One that another scope shows has moved there, and is not gone."
assert MovedIsNotGone {
  all a, b, c: State, disj s, o: Scope, d: Document, r, q: Reading |
    sound[a] and d in a.holds[s] and
    ((some r.shown[d] and no q.shown[d] and read_whole[a, b, o, r] and read_whole[b, c, s, q]) or
     (no q.shown[d] and some r.shown[d] and read_whole[a, b, s, q] and read_whole[b, c, o, r]) or
     (d in r.listed and break_off[a, b, o, r] and c = b))
      implies d in c.holds[o] and no c.gone[d]
}
check MovedIsNotGone for 4

-- "Nothing takes a
-- document out of the copy but my asking for it to be forgotten."
assert OnlyForgettingRemoves {
  all pre, post: State, d: Document |
    step[pre, post] and d in Scope.(pre.holds) and d not in Scope.(post.holds) implies
      forget_document[pre, post, d] or (some s: Scope | d in pre.holds[s] and forget[pre, post, s])
}
check OnlyForgettingRemoves for 4

-- "a scope that still shows it brings it back"
assert ShownAgainComesBack {
  all a, b, c: State, s: Scope, d: Document, r: Reading |
    forget_document[a, b, d] and read_whole[b, c, s, r] and some r.shown[d] implies d in c.holds[s] and no c.gone[d]
}
check ShownAgainComesBack for 4

-- "is said to be gone from that reading on, until its scope shows it again"
assert GoneFromTheFirstReadingWithoutIt {
  all a, b, c: State, s: Scope, r1, r2: Reading, d: Document |
    sound[a] and d in a.holds[s] and no a.gone[d] and no r1.shown[d] and no r2.shown[d] and
    read_whole[a, b, s, r1] and read_whole[b, c, s, r2] implies c.gone[d] = r1.at
}
check GoneFromTheFirstReadingWithoutIt for 4

-- "After I follow a scope of a source and refresh my copy"
run Story {
  some disj a, b, c, d: State, s: Scope, r1, r2: Reading, x: Document |
    no a.followed and no a.holds and no a.text and no a.stood and no a.as_of and no a.gone and no a.broken and
    follow[a, b, s] and some r1.shown[x] and read_whole[b, c, s, r1] and no r2.shown[x] and
    r1.at != r2.at and read_whole[c, d, s, r2] and d.text[x] = r1.shown[x] and d.gone[x] = r2.at
} for 4
