# Consent

## Purpose

Let no text leave this machine unless I have said yes in the same run, so that what I was given to read, and what I ask
about it, stay with me.

## Operational principle

Before text goes from the program to a server, the program finds out where the text would end up. Where it would stay
on this machine, the server gets it. Where it would leave, because the server is elsewhere or hands it on to one that
is, the server gets it only in a run for which I have said yes to that server, and my yes ends with that run: no
setting says yes for me. Where the program cannot find out, the text counts as leaving. A folder that something else
sends away, such as one that is synchronised or one that git follows, never gets text.

## State

- For each run under way: the servers to which I have said yes.

## Actions

- say yes (run, server): during this run, I allow text to go to this server, and to whomever it hands it on.
- send (run, server): text goes to the server.
- hold back (run, server): no text goes to the server, and I am told that it would need my yes.
- keep (folder): text is written there.
- end (run): what I allowed is allowed no more.

## Words to use

- consent
- run: one start of the program, from my command until it ends
- server: a program that computes for this one on the text that it is sent, such as one that holds a model; neither a
  source nor the agent that asked
- elsewhere: anywhere but this machine
- source: a place that the program reads, and where the text comes from

## Words to avoid

- permission: say consent
- remote: say elsewhere

## What it is not

A rule about what a source is asked: a request to a source holds only what it needs to answer. Nor a rule about what
an agent does with what it was told: whoever starts the agent answers for it.

## Done here and nowhere else

Saying whether text may leave this machine.
