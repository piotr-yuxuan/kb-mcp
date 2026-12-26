# Say who is who

How to ask about a colleague whom each source knows by another name or identity. The program
joins nobody by itself: two colleagues may bear one name, and a quote given to the wrong one
misleads.

## See whom a name is

```bash
kb-mcp person "Ada Example"
```

```text
Ada Example (atlassian:acc-1): Ada Example; perhaps also who is only called Ada Example
Ada Example (entra-1:a77): Ada Example; perhaps also who is only called Ada Example
```

What stands between the brackets are **identities**: the marks by which a source tells persons
apart, whatever they are called. Here Confluence knows one, and the conversations another. A work log gives names alone.

## Join two identities of one colleague

```bash
kb-mcp person
```

Without a name, it lists what you said so far, and the pairs that bear the same full name in two
places, with what to type if they are one person:

```text
Perhaps one person: Ada Example (atlassian:acc-1) and Ada Example (entra-1:a77). If so: kb-mcp join atlassian:acc-1 entra-1:a77
```

```bash
kb-mcp join atlassian:acc-1 entra-1:a77
```

From then on a question about Ada Example finds both what they wrote on the pages and what they
said in the conversations. What your work log says of Ada Example is theirs too, since nobody
else bears the name.

## Say whom a short name means

Your notes may say "Ada" where you mean Ada Example:

```bash
kb-mcp mean "Ada" "Ada Example"
```

This holds wherever a source gives the name without an identity. Case, accents
and spaces do not count: `ada` is the same name.

## Take it back

```bash
kb-mcp take-back "Ada"
```

```bash
kb-mcp take-back atlassian:acc-1 entra-1:a77
```

Nothing is lost by a mistake: what you said is kept beside the documents, and changes none of
them.

## Keep what you said in a file

The copy can be made again from your sources, and what you said of names cannot. Have it written
down, with a line for each thing:

```bash
kb-mcp person --toml > names.toml
```

```toml
"atlassian:acc-1" = "entra-1:a77"
"Ada" = "Ada Example"
```

On the left stands an identity, and on the right another one of the same person; or a name, and whom
it means. Such a file may be written by hand, and is taken in by another copy, once this one has
read its sources:

```bash
kb-mcp join --file names.toml
```

It adds to what you said, and takes nothing back but another meaning of the same name. A line that
cannot be taken, such as an identity that no source has mentioned, or a second meaning for one name,
is named, with the reason.

## Ask about them

```bash
kb-mcp ask "retry limit" --who "Ada Example" --as author
```

`--as` says what they are to the text: `author`, `editor`, `assignee`, `commenter`, `participant` or
`speaker`. Without it, any of these will do.

A bot in a conversation, or an app of the site, is no person. Its words are marked, as in `[Release
Helper (a program), 2026-10-01 08:30]`, and `--who` does not know it: ask with its name in the
question.

Where a name may be of several persons, the program refuses, and lists them: ask again by an
identity. Where some words stand under a name that may be theirs or not, the answer leaves these
out, and says so.
