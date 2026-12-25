# Sign-in

## Purpose

Let the program read as me at a place that asks who I am, without my password, and without letting anybody else use
what proves that it is me.

## Operational principle

After I sign in to a site in my own browser, each later reading of that site is made as me, until the site no longer
takes my sign-in. From then on that site is not read, the others are, and I am told which one to sign in to again.
What proves that it is me is shown to the site that gave it and to nobody else: no message, log, error or command
line holds it, and no other user of this machine can read it.

## State

- For each site: its credential, if I have signed in, and whether the site still takes it.

## Actions

- sign in (site): I sign in myself, in my own browser, and the site gives a credential.
- lend (site, credential): for one run, my environment gives a credential, which is kept nowhere.
- renew (site, credential): while it is read, the site gives a new credential in place of the last.
- expire (site): the site no longer takes the credential.
- sign out (site): the credential is removed from this machine.

## Words to use

- site: a place that asks who reads it, at one address; several sources may lie at one site
- sign in
- credential: what proves to a site that it is me, such as a cookie or a token

## Words to avoid

- log in: say sign in
- session: say sign-in
- authenticate: say sign in
- secret: say credential

## What it is not

A keeper of passwords: it never sees one. Nor a right to read more than I may: a site shows the program what it shows
me.

## Done here and nowhere else

Keeping what proves that it is me, and saying whether a site still takes it.
