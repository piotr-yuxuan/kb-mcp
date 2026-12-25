# Copy

## Purpose

Bring what I can read in different sources together on my own machine, and say how old each part of it is, so
that nobody who relies on it has to go to each source again, or to guess whether it was looked at.

## Operational principle

After I follow a scope of a source, and the scope has been read whole, each document that the scope showed can be
read here as it stood then, even when the source cannot be reached, and the copy says as of when that is. A scope
that cannot be read to its end fails alone: it keeps the documents that came, and stays as old as it was, while the
others go on. A refresh that stopped is finished by another refresh, which reads every scope that is followed. A
document that a whole reading no longer shows stays in the copy, and is said to be gone from that reading on, until
its scope shows it again.

## State

- For each source that I follow: the name that I gave it, and its scopes.
- For each scope: its documents, as of when it is known whole and, when its last reading broke off, why.
- For each document: its ref, its title, its text, the document above it, who wrote or said each part of the text and
  when, as far as the source tells, and, once it is gone, since when.

## Actions

- follow (source, scope): from now on, this scope is read whenever the copy is refreshed.
- read whole (scope, documents): the scope showed these documents and no other.
- break off (scope, documents, reason): the reading of the scope brought these documents, then failed for this reason.
- unfollow (scope): the scope is read no more; its documents stay, and grow old.
- forget (scope): I have its documents removed.

## Words to use

- source: a place outside the program that holds documents, which I follow under a name of my choice, and which the
  program never writes to
- scope: a part of one source that I choose, and that is read, and grows old, as one
- document: a unit of text that a scope shows, known by its ref
- ref: the short name by which people and agents cite a document and open it again
- as of: the last moment at which a scope is known whole; of a source that is itself a copy, the moment that it states
- gone: said of a document that its scope no longer shows, whether it was deleted or closed to me
- refresh: one reading, that I ask for, of every scope that is followed

## Words to avoid

- mirror: say copy, since it also holds what its source no longer shows
- stale: say as of when
- sync: say refresh
- origin: say source

## What it is not

A backup of a source, since it keeps one state of each document and not those before. Nor a way to change a source.

## Done here and nowhere else

Saying which documents there are, how old a scope is, and that a document is gone.
