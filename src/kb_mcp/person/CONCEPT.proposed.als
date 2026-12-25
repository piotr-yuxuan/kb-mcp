-- Person: the sentences of its entry, each stated so that it can break.

-- Names that differ only in case, accents or spaces are one atom already.
sig Name {}
sig Identity {}

sig State {
  -- The names met with an identity, and those met without one.
  bears: Identity -> Name,
  bare: set Name,
  -- The identities that I have said are one person.
  joined: Identity -> Identity
}

-- The identities of one person, from one of them.
fun same[s: State, i: Identity]: set Identity { i.*(s.joined + ~(s.joined)) }

pred meet[pre, post: State, n: Name, i: Identity] {
  post.bears = pre.bears + i -> n
  post.bare = pre.bare
  post.joined = pre.joined
}
pred meet_bare[pre, post: State, n: Name] {
  post.bears = pre.bears
  post.bare = pre.bare + n
  post.joined = pre.joined
}
pred join[pre, post: State, i, j: Identity] {
  i != j
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined + i -> j
}
pred part[pre, post: State, i, j: Identity] {
  i -> j in pre.joined
  post.bears = pre.bears
  post.bare = pre.bare
  post.joined = pre.joined - i -> j
}

-- What somebody who asks about a name is told: the identities of one person, or those of several.
sig Told { one_person: set Identity, could_be: set Identity, by_name: lone Name, undecided: set Name }
-- The names without an identity that could be theirs, and could be somebody else's.
fun open_names[s: State, who: set Identity]: set Name {
  { n: s.bare & who.(s.bears) | some s.bears.n - who }
}
pred ask_identity[s: State, i: Identity, t: Told] {
  t.one_person = same[s, i]
  no t.could_be
  no t.by_name
  t.undecided = open_names[s, same[s, i]]
}
pred ask[s: State, n: Name, t: Told] {
  let who = s.bears.n |
    (some i: who | who in same[s, i])
      implies (t.one_person = { i: Identity | some j: who | i in same[s, j] } and no t.could_be)
      else (no t.one_person and t.could_be = who)
  t.by_name = { m: n & s.bare | no s.bears.m }
  t.undecided = open_names[s, t.one_person]
}

pred step[pre, post: State] {
  (some n: Name, i: Identity | meet[pre, post, n, i]) or
  (some n: Name | meet_bare[pre, post, n]) or
  (some i, j: Identity | join[pre, post, i, j]) or
  (some i, j: Identity | part[pre, post, i, j])
}

-- "Two identities are one person only when I have said so"
assert NeverJoinedUnasked {
  all pre, post: State, i, j: Identity |
    step[pre, post] and j in same[post, i] and j not in same[pre, i] implies
      (some disj x, y: Identity | x -> y in post.joined - pre.joined)
}
check NeverJoinedUnasked for 4

-- "where the identities that bear it are of several persons, nobody is chosen"
assert NobodyIsChosen {
  all s: State, n: Name, t: Told, disj i, j: Identity |
    ask[s, n, t] and i -> n in s.bears and j -> n in s.bears and no s.joined
      implies no t.one_person and i + j in t.could_be
}
check NobodyIsChosen for 4

-- "whoever asks about one of these names is given one person, with every name and identity that is theirs"
assert EveryIdentityOfTheirs {
  all s: State, n: Name, t: Told, i, j: Identity |
    ask[s, n, t] and i in t.one_person and i -> j in s.joined implies j in t.one_person
}
check EveryIdentityOfTheirs for 4

-- "A name that no identity bears is one person by itself."
assert ABareNameWaitsForItsIdentity {
  all a, b, c: State, n: Name, i: Identity, t, u: Told |
    no a.bears.n and meet_bare[a, b, n] and ask[b, n, t] and meet[b, c, n, i] and ask[c, n, u]
      implies t.by_name = n and no t.one_person and no u.by_name and i in u.one_person
}
check ABareNameWaitsForItsIdentity for 4

-- "where I have joined one to a
-- second and the second to a third, the three are one"
assert ThreeAreOne {
  all s: State, t: Told, i, j, k: Identity |
    i -> j in s.joined and j -> k in s.joined and ask_identity[s, i, t] implies i + j + k in t.one_person
}
check ThreeAreOne for 4

-- "Such a name counts for none of them, and whoever asks about one of them is
-- told of it."
assert AnOpenNameIsTold {
  all s: State, n: Name, disj i, j: Identity, t: Told |
    n in s.bare and i -> n in s.bears and j -> n in s.bears and no s.joined and ask_identity[s, i, t]
      implies n in t.undecided and j not in t.one_person
}
check AnOpenNameIsTold for 4

-- "I take back a join that I made of these two; my other joins stand."
assert PartedIsAsBefore {
  all a, b, c: State, i, j: Identity |
    join[a, b, i, j] and i -> j not in a.joined and part[b, c, i, j] implies c.joined = a.joined
}
check PartedIsAsBefore for 4

-- "After the sources have named people, each by a name and, where the source gives one, an identity"
run Story {
  some disj a, b, c, d: State, disj i, j: Identity, n: Name, disj t, u: Told |
    no a.bears and no a.bare and no a.joined and meet[a, b, n, i] and meet[b, c, n, j] and
    ask[c, n, t] and t.could_be = i + j and join[c, d, i, j] and ask[d, n, u] and u.one_person = i + j
} for 4
