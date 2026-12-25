-- Sign-in: the sentences of its entry, each stated so that it can break.

sig Site {}
sig Credential {}

sig State { proof: Site -> lone Credential, refused: set Site }

-- One request to a site, with what was shown to it.
sig Request { to: one Site, shown: lone Credential }

pred sign_in[pre, post: State, s: Site, c: Credential] {
  c not in Site.(pre.proof)
  post.proof = pre.proof ++ s -> c
  post.refused = pre.refused - s
}
pred renew[pre, post: State, s: Site, c: Credential] {
  some pre.proof[s] and s not in pre.refused and c not in Site.(pre.proof)
  post.proof = pre.proof ++ s -> c
  post.refused = pre.refused
}
pred expire[pre, post: State, s: Site] {
  some pre.proof[s] and s not in pre.refused
  post.proof = pre.proof
  post.refused = pre.refused + s
}
pred sign_out[pre, post: State, s: Site] {
  some pre.proof[s]
  post.proof = pre.proof - s -> Credential
  post.refused = pre.refused - s
}
pred step[pre, post: State] {
  (some s: Site, c: Credential | sign_in[pre, post, s, c]) or
  (some s: Site, c: Credential | renew[pre, post, s, c]) or
  (some s: Site | expire[pre, post, s]) or
  (some s: Site | sign_out[pre, post, s])
}
-- A reading asks a site with the credential that is kept for it.
pred read[s: State, r: Request] {
  r.to not in s.refused
  some s.proof[r.to]
  r.shown = s.proof[r.to]
}

-- What is true at every moment: a credential is of one site, and only a site signed in to refuses one.
pred sound[s: State] {
  all c: Credential | lone s.proof.c
  s.refused in s.proof.Credential
}

-- "its credential, if I have signed in, and whether the site still takes it"
assert OneSiteForEachCredential {
  all pre, post: State | sound[pre] and step[pre, post] implies sound[post]
}
check OneSiteForEachCredential for 4

-- "is shown to the site that gave it and to nobody else"
assert ShownToItsSiteAlone {
  all a, b, c: State, disj s, t: Site, k: Credential, r: Request |
    sound[a] and sign_in[a, b, s, k] and step[b, c] and read[c, r] and r.to = t implies r.shown != k
}
check ShownToItsSiteAlone for 4

-- "From then on that site is not read, the others are"
assert OneSiteStopsAlone {
  all a, b: State, disj s, t: Site, r, q: Request |
    expire[a, b, s] and r.to = s and q.to = t and read[a, q] implies not read[b, r] and read[b, q]
}
check OneSiteStopsAlone for 4

-- "After I sign in to a site in my own browser, each later reading of that site is made as me"
run Story {
  some disj a, b, c, d: State, s: Site, disj k, l: Credential, r, q: Request |
    no a.proof and no a.refused and sign_in[a, b, s, k] and read[b, r] and r.shown = k and
    expire[b, c, s] and not read[c, r] and sign_in[c, d, s, l] and read[d, q] and q.shown = l
} for 4
