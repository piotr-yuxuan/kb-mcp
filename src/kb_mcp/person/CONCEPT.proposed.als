-- Person: the sentences of its entry, each stated so that it can break.

-- Names that differ only in case, accents or spaces are one atom already.
sig Name {}
sig Identity {}
-- Those that a source says are of a program that writes by itself.
sig OfProgram in Identity {}

sig State {
  -- The names met with an identity, and those met without one.
  bears: Identity -> Name,
  bare: set Name,
  -- What I have said: which identities are one person, and whom a name without an identity means.
  joined: Identity -> Identity,
  means: Name -> lone Identity
}

-- The identities of one person, from one of them.
fun same[s: State, i: Identity]: set Identity { i.*(s.joined + ~(s.joined)) }

pred meet[pre, post: State, n: Name, i: Identity] {
  i not in OfProgram
  post.bears = pre.bears + i -> n
  post.bare = pre.bare
  post.joined = pre.joined
  post.means = pre.means
}
pred meet_bare[pre, post: State, n: Name] {
  post.bears = pre.bears
  post.bare = pre.bare + n
  post.joined = pre.joined
  post.means = pre.means
}
pred join[pre, post: State, i, j: Identity] {
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined + i -> j
  post.means = pre.means
}
pred mean[pre, post: State, n: Name, i: Identity] {
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined
  post.means = pre.means ++ n -> i
}
pred take_back_join[pre, post: State, i, j: Identity] {
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined - i -> j
  post.means = pre.means
}
pred take_back_mean[pre, post: State, n: Name] {
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined
  post.means = pre.means - n -> Identity
}
-- What a file of mine says.
sig File { joins: Identity -> Identity, meanings: Name -> lone Identity }
pred write_down[s: State, f: File] {
  f.joins = s.joined
  f.meanings = s.means
}
pred take_in[pre, post: State, f: File] {
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined + f.joins
  post.means = pre.means ++ f.meanings
}
pred step[pre, post: State] {
  (some n: Name, i: Identity | meet[pre, post, n, i] or mean[pre, post, n, i]) or
  (some n: Name | meet_bare[pre, post, n] or take_back_mean[pre, post, n]) or
  (some i, j: Identity | join[pre, post, i, j] or take_back_join[pre, post, i, j]) or
  (some f: File | take_in[pre, post, f])
}

-- What somebody who asks is told: one person, by their identities, or those of several; or a name that is known alone.
-- Then, the names whose mentions without an identity count for them, and those that could be theirs or another's.
sig Told {
  one_person: set Identity,
  could_be: set Identity,
  by_name: lone Name,
  counted: set Name,
  undecided: set Name
}
pred mentions[s: State, t: Told] {
  t.counted = { n: s.bare |
    s.means[n] in t.one_person and (some s.means[n] or (some s.bears.n and s.bears.n in t.one_person)) }
  t.undecided = { n: s.bare & (t.one_person).(s.bears) | no s.means[n] and some s.bears.n - t.one_person }
}
pred ask_identity[s: State, i: Identity, t: Told] {
  t.one_person = same[s, i]
  no t.could_be
  no t.by_name
  mentions[s, t]
}
pred ask[s: State, n: Name, t: Told] {
  let who = (some s.means[n] implies s.means[n] else s.bears.n) |
    (some i: who | who in same[s, i])
      implies (t.one_person = { i: Identity | some j: who | i in same[s, j] } and no t.could_be)
      else (no t.one_person and t.could_be = who)
  t.by_name = { m: n & s.bare | no s.bears.m and no s.means[m] }
  mentions[s, t]
}

-- "Two identities are one person only when I have said so"
assert NeverJoinedUnasked {
  all pre, post: State, i, j: Identity |
    step[pre, post] and j in same[post, i] and j not in same[pre, i] implies
      (some x, y: Identity | join[pre, post, x, y]) or (some f: File | some f.joins and take_in[pre, post, f])
}
check NeverJoinedUnasked for 4

-- "whoever the source says is a program that writes by itself is none"
assert AProgramIsNobody {
  all pre, post: State |
    no pre.bears.Name & OfProgram and step[pre, post] implies no post.bears.Name & OfProgram
}
check AProgramIsNobody for 4

-- "One identity is one person, whatever
-- names it bears."
assert AnIdentityIsNeverOpen {
  all s: State, i: Identity, t: Told |
    ask_identity[s, i, t] implies i in t.one_person and no t.could_be and no t.by_name
}
check AnIdentityIsNeverOpen for 4

-- "where I have joined one to a second and
-- the second to a third, the three are one"
assert ThreeAreOne {
  all s: State, t: Told, i, j, k: Identity |
    i -> j in s.joined and j -> k in s.joined and ask_identity[s, i, t] implies i + j + k in t.one_person
}
check ThreeAreOne for 4

-- "A mention without an identity is of the person that I have said its name
-- means"
assert WhatISaidOfANameCounts {
  all a, b: State, n: Name, disj i, j: Identity, t, u, v: Told |
    n in a.bare and mean[a, b, n, i] and j not in same[b, i] and
    ask_identity[b, i, t] and ask_identity[b, j, u] and ask[b, n, v]
      implies n in t.counted and n not in u.counted + u.undecided and i in v.one_person and j not in v.one_person
}
check WhatISaidOfANameCounts for 4

-- "Where I have not said it, and the identities that bear the name
-- are of several persons, nobody is chosen"
assert NobodyIsChosen {
  all s: State, n: Name, t: Told, disj i, j: Identity |
    ask[s, n, t] and no s.means[n] and i -> n in s.bears and j -> n in s.bears and no s.joined
      implies no t.one_person and i + j in t.could_be
}
check NobodyIsChosen for 4

-- "Such a
-- mention counts for none of them, and whoever asks about one of them is told of it."
assert AnOpenMentionIsTold {
  all s: State, n: Name, disj i, j: Identity, t: Told |
    n in s.bare and no s.means[n] and i -> n in s.bears and j -> n in s.bears and no s.joined and
    ask_identity[s, i, t] implies n in t.undecided and n not in t.counted
}
check AnOpenMentionIsTold for 4

-- "with every name and identity that is theirs"
assert EveryIdentityOfTheirs {
  all s: State, n: Name, t: Told, i, j: Identity |
    ask[s, n, t] and i in t.one_person and i -> j in s.joined implies j in t.one_person
}
check EveryIdentityOfTheirs for 4

-- "Where I have not said it, and no
-- identity bears the name, it is of somebody who is known by that name alone"
assert ABareNameWaitsForItsIdentity {
  all a, b, c: State, n: Name, i: Identity, t, u: Told |
    no a.bears.n and no a.means[n] and meet_bare[a, b, n] and ask[b, n, t] and meet[b, c, n, i] and ask[c, n, u]
      implies t.by_name = n and no t.one_person and no u.by_name and i in u.one_person and n in u.counted
}
check ABareNameWaitsForItsIdentity for 4

-- "one thing that I said holds no more, and all else that I said stands"
assert TakenBackIsAsBefore {
  all a, b, c: State, n: Name, i, j: Identity |
    ((join[a, b, i, j] and i -> j not in a.joined and take_back_join[b, c, i, j]) or
    (mean[a, b, n, i] and no a.means[n] and take_back_mean[b, c, n]))
      implies c.joined = a.joined and c.means = a.means and c.bears = a.bears and c.bare = a.bare
}
check TakenBackIsAsBefore for 4

-- "all that I said, and that holds still, is given as a file of mine"
assert MyFileSaysAllISaid {
  all a, b, c: State, f: File |
    write_down[a, f] and no b.joined and no b.means and take_in[b, c, f]
      implies c.joined = a.joined and c.means = a.means
}
check MyFileSaysAllISaid for 4

-- "After the sources have mentioned people"
run Story {
  some disj a, b, c, d: State, disj i, j: Identity, n: Name, disj t, u: Told |
    no a.bears and no a.bare and no a.joined and no a.means and meet[a, b, n, i] and meet[b, c, n, j] and
    ask[c, n, t] and t.could_be = i + j and join[c, d, i, j] and ask[d, n, u] and u.one_person = i + j
} for 4
