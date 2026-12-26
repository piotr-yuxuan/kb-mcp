-- Sign-in: the sentences of its entry, each stated so that it can break.

sig Site {}
sig Credential {}

-- What a sign-in left on this machine, what was lent for the run under way, and which of them its site takes no more.
sig State { kept: Site -> lone Credential, lent: Site -> lone Credential, refused: set Credential }

-- One request to a site, with what was shown to it.
sig Request { to: one Site, shown: lone Credential }

-- What a request to a site would show: what was lent, else what was kept.
fun proof[s: State]: Site -> Credential { s.kept ++ s.lent }

pred sign_in[pre, post: State, s: Site, c: Credential] {
  c not in Site.(pre.kept + pre.lent)
  post.kept = pre.kept ++ s -> c
  post.lent = pre.lent
  post.refused = pre.refused - pre.kept[s]
}
pred lend[pre, post: State, s: Site, c: Credential] {
  c not in Site.(pre.kept + pre.lent)
  post.lent = pre.lent ++ s -> c
  post.kept = pre.kept
  post.refused = pre.refused - pre.lent[s]
}
pred end_run[pre, post: State] {
  no post.lent
  post.kept = pre.kept
  post.refused = pre.refused - Site.(pre.lent)
}
pred renew[pre, post: State, s: Site, c: Credential] {
  some proof[pre][s] and proof[pre][s] not in pre.refused and c not in Site.(pre.kept + pre.lent)
  some pre.lent[s] implies (post.lent = pre.lent ++ s -> c and post.kept = pre.kept)
    else (post.kept = pre.kept ++ s -> c and post.lent = pre.lent)
  post.refused = pre.refused
}
pred expire[pre, post: State, s: Site] {
  some proof[pre][s] and proof[pre][s] not in pre.refused
  post.kept = pre.kept
  post.lent = pre.lent
  post.refused = pre.refused + proof[pre][s]
}
pred sign_out[pre, post: State, s: Site] {
  some pre.kept[s]
  post.kept = pre.kept - s -> Credential
  post.lent = pre.lent
  post.refused = pre.refused - pre.kept[s]
}
pred step[pre, post: State] {
  (some s: Site, c: Credential | sign_in[pre, post, s, c]) or
  (some s: Site, c: Credential | lend[pre, post, s, c]) or
  end_run[pre, post] or
  (some s: Site, c: Credential | renew[pre, post, s, c]) or
  (some s: Site | expire[pre, post, s]) or
  (some s: Site | sign_out[pre, post, s])
}
pred read[s: State, r: Request] {
  some proof[s][r.to] and proof[s][r.to] not in s.refused
  r.shown = proof[s][r.to]
}

-- What is true at every moment: a credential is for one site, and only one that the program has is refused.
pred sound[s: State] {
  all c: Credential | lone (s.kept + s.lent).c
  s.refused in Site.(s.kept + s.lent)
}

-- "its credential, if I have signed in or lent one, and whether the site still takes it"
assert OneSiteForEachCredential {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check OneSiteForEachCredential for 4

-- "is shown to the site that it is for and to nobody else"
assert ShownToItsSiteAlone {
  all a, b, c: State, disj s, t: Site, k: Credential, r: Request |
    sound[a] and (sign_in[a, b, s, k] or lend[a, b, s, k]) and step[b, c] and read[c, r] and r.to = t
      implies r.shown != k
}
check ShownToItsSiteAlone for 4

-- "as me, with its own credential"
assert NeverReadAsNobody {
  all s: State, r: Request | read[s, r] implies some r.shown and r.shown in r.to.(s.kept + s.lent)
}
check NeverReadAsNobody for 4

-- "From then on that site is not read, the others are"
assert OneSiteStopsAlone {
  all a, b: State, disj s, t: Site, r, q: Request |
    sound[a] and expire[a, b, s] and r.to = s and q.to = t and read[a, q] implies not read[b, r] and read[b, q]
}
check OneSiteStopsAlone for 4

-- "I lend the program a credential for one run, and it is kept nowhere"
assert LentIsKeptNowhere {
  all a, b, c: State, s: Site, k: Credential |
    lend[a, b, s, k] and end_run[b, c] implies c.kept = a.kept and k not in Site.(proof[c])
}
check LentIsKeptNowhere for 4

-- "One
-- that I have from a sign-in is set aside meanwhile, and serves again after"
assert ServesAgainAsBefore {
  all a, b, c, d: State, s: Site, k: Credential, r: Request |
    sound[a] and no a.lent[s] and lend[a, b, s, k] and (c = b or expire[b, c, s]) and end_run[c, d] and r.to = s
      implies (read[d, r] iff read[a, r])
}
check ServesAgainAsBefore for 4

-- "in
-- the place of a lent one, it is lent too"
assert RenewedLentIsLent {
  all a, b, c, d: State, s: Site, k, l: Credential |
    lend[a, b, s, k] and renew[b, c, s, l] and end_run[c, d] implies d.kept = a.kept
}
check RenewedLentIsLent for 4

-- "After I sign in to a site in my own browser, each later reading of that site is made as me"
run Story {
  some disj a, b, c, d: State, s: Site, disj k, l: Credential, r, q: Request |
    no a.kept and no a.lent and no a.refused and sign_in[a, b, s, k] and read[b, r] and r.shown = k and
    expire[b, c, s] and not read[c, r] and sign_in[c, d, s, l] and read[d, q] and q.shown = l
} for 4
