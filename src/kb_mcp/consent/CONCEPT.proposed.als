-- Consent: the sentences of its entry, each stated so that it can break.

sig Run {}
abstract sig Where {}
one sig Here, Elsewhere extends Where {}
-- A server, and where the text that it gets ends up, wherever the server itself is; elsewhere, where nobody can tell.
sig Server { ends_up: one Where }
-- A folder, and where what it holds ends up: here alone, or elsewhere too.
sig Folder { ends_up: one Where }

sig State { yes: Run -> Server, sent: Run -> Server, written: set Folder }

pred say_yes[pre, post: State, r: Run, v: Server] {
  post.yes = pre.yes + r -> v
  post.sent = pre.sent
  post.written = pre.written
}
pred send[pre, post: State, r: Run, v: Server] {
  v.ends_up = Here or v in pre.yes[r]
  post.sent = pre.sent + r -> v
  post.yes = pre.yes
  post.written = pre.written
}
pred keep[pre, post: State, f: Folder] {
  f.ends_up = Here
  post.written = pre.written + f
  post.sent = pre.sent
  post.yes = pre.yes
}
pred end[pre, post: State, r: Run] {
  post.yes = pre.yes - r -> Server
  post.sent = pre.sent
  post.written = pre.written
}
pred step[pre, post: State] {
  (some r: Run, v: Server | say_yes[pre, post, r, v]) or
  (some r: Run, v: Server | send[pre, post, r, v]) or
  (some f: Folder | keep[pre, post, f]) or
  (some r: Run | end[pre, post, r])
}

-- "the server gets it only in a run for which I have said yes"
assert NothingLeavesUnasked {
  all pre, post: State, r: Run, v: Server |
    step[pre, post] and r -> v in post.sent - pre.sent and v.ends_up = Elsewhere implies r -> v in pre.yes
}
check NothingLeavesUnasked for 4

-- "no
-- setting says yes for me"
assert OnlySayingYesIsAYes {
  all pre, post: State, r: Run, v: Server |
    step[pre, post] and r -> v in post.yes - pre.yes implies say_yes[pre, post, r, v]
}
check OnlySayingYesIsAYes for 4

-- "in a run for which I have said yes to that server"
assert YesIsForOneRunAndOneServer {
  all a, b, c: State, r, q: Run, v, w: Server |
    no a.yes and say_yes[a, b, r, v] and w.ends_up = Elsewhere and send[b, c, q, w] implies q = r and w = v
}
check YesIsForOneRunAndOneServer for 4

-- "my yes ends with that run"
assert YesEndsWithTheRun {
  all a, b, c: State, r: Run, v: Server |
    v.ends_up = Elsewhere and end[a, b, r] implies not send[b, c, r, v]
}
check YesEndsWithTheRun for 4

-- "A folder that something else
-- may send away, such as one that is synchronised or one that git follows, never gets text, whatever I say."
assert NoFolderCarriesItAway {
  all pre, post: State, f: Folder |
    step[pre, post] and f in post.written - pre.written implies f.ends_up != Elsewhere
}
check NoFolderCarriesItAway for 4

-- "Where it would stay
-- on this machine, the server gets it."
run HereNeedsNoYes {
  some disj a, b: State, r: Run, v: Server | no a.yes and v.ends_up = Here and send[a, b, r, v]
} for 4

-- "Before text goes from the program to a server"
run Story {
  some disj a, b, c, d: State, r: Run, v: Server |
    v.ends_up = Elsewhere and no a.yes and no a.sent and no a.written and
    say_yes[a, b, r, v] and send[b, c, r, v] and end[c, d, r] and v in d.sent[r] and no d.yes
} for 4
