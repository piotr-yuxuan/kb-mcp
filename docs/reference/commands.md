# Commands

What each command says with `--help`. The program writes this page of itself: after a change to a
command, run `uv run python -m tests.reference_pages`.

A command ends with status 0 when all was done, also when a question found nothing; with 1 when
something was refused or could not be read, which it says on the standard error; with 2 when it was
mistyped; with 130 when you stopped it. What you asked for goes to the standard output, and all
else to the standard error.

## kb-mcp

```text
usage: kb-mcp [-h] [--version] COMMAND ...

What I can read at work, copied to my own machine, searched there and quoted to my agents.

positional arguments:
  COMMAND
    follow      Follow the scopes of a source; the first refresh reads them.
    refresh     Read every scope that is followed, and say which could not be read whole.
    ask         Print the passages that answer a question.
    read        Print one document.
    browse      List documents, the newest first: what fits or, of a place alone, what is
                right there.
    status      Say how old each scope is, and why one could not be read to its end.
    unfollow    Read a scope no more; its documents stay, and grow old.
    forget      Remove a scope with all its documents, or one, and what you judged by
                them.
    person      Say who a name is; without one, what you said of names, and whom you may
                join.
    join        Say that two identities are one person, or take in what a file says of
                names.
    mean        Say whom a name means where a source gives nothing but the name.
    take-back   Take back what you said of a name, or of two identities.
    questions   List the questions that were asked, and what you said answers each.
    judge       Say which words of which documents answer a question, or that nothing
                does.
    evaluate    Try ways of searching on the questions that you judged, and say which
                gives more.
    compare     Compare two trials made before, by what you said last of their questions.
    sign-in     Sign in to a site yourself, in a window of your browser that opens there.
    sign-out    Remove the sign-in that is kept for a site; your browser stays as it is.
    serve       Answer the questions of an agent, over MCP, until it leaves.
    completion  Print what makes your shell, bash or zsh, complete what you type of kb-
                mcp.

options:
  -h, --help    show this help message and exit
  --version     show program's version number and exit
```

## kb-mcp follow

```text
usage: kb-mcp follow [-h] [--data-dir FOLDER] [--name NAME] [-y]
                     {confluence,jira,worklog,chat} location [scope ...]

Follow the scopes of a source; the first refresh reads them.

positional arguments:
  {confluence,jira,worklog,chat}
                        what kind of source it is
  location              its site, such as example.atlassian.net, or its folder
  scope                 what to follow: spaces, projects; in a folder, all of it

options:
  -h, --help            show this help message and exit
  --data-dir FOLDER     where the copy is kept
  --name NAME           what to call this source; its kind, unless you say
  -y, --yes             write without asking you first
```

## kb-mcp refresh

```text
usage: kb-mcp refresh [-h] [--data-dir FOLDER] [-y] [--send-text-to SERVER]

Read every scope that is followed, and say which could not be read whole.

options:
  -h, --help            show this help message and exit
  --data-dir FOLDER     where the copy is kept
  -y, --yes             write without asking you first
  --send-text-to SERVER
                        let text go to this model's server, which is elsewhere, during
                        this run alone
```

## kb-mcp ask

```text
usage: kb-mcp ask [-h] [--data-dir FOLDER] [--in WITHIN] [--who WHO]
                  [--as {author,editor,assignee,commenter,participant,speaker}]
                  [--since WHEN] [--until WHEN] [--having FACT] [--skip SKIP]
                  [--send-text-to SERVER]
                  question

Print the passages that answer a question.

positional arguments:
  question

options:
  -h, --help            show this help message and exit
  --data-dir FOLDER     where the copy is kept
  --in WITHIN           look in this source or scope alone
  --who WHO             what this person wrote, said or took part in
  --as {author,editor,assignee,commenter,participant,speaker}
                        what WHO is to the text
  --since WHEN          from the beginning of a day, a month or a year in UTC, taken
                        whole: 2026-10-19, 2026-10 or 2026
  --until WHEN          to the end of such a day, month or year
  --having FACT         a fact that a document has, such as status=Done or label=api
  --skip SKIP           what an answer said, such as 16-ab12cd34
  --send-text-to SERVER
                        let text go to this model's server, which is elsewhere, during
                        this run alone
```

## kb-mcp read

```text
usage: kb-mcp read [-h] [--data-dir FOLDER] [--start START] ref

Print one document.

positional arguments:
  ref                the ref of a document, its address, or its number or key, such as
                     ENG-12

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  --start START      what an answer said, such as 9000-ab12cd34
```

## kb-mcp browse

```text
usage: kb-mcp browse [-h] [--data-dir FOLDER] [--who WHO]
                     [--as {author,editor,assignee,commenter,participant,speaker}]
                     [--since WHEN] [--until WHEN] [--having FACT] [--skip SKIP]
                     [place]

List documents, the newest first: what fits or, of a place alone, what is right there.

positional arguments:
  place                 a source or a scope, such as wiki or wiki/ENG, or the ref of a
                        document; all, unless you say

options:
  -h, --help            show this help message and exit
  --data-dir FOLDER     where the copy is kept
  --who WHO             what this person wrote, said or took part in
  --as {author,editor,assignee,commenter,participant,speaker}
                        what WHO is to the text
  --since WHEN          from the beginning of a day, a month or a year in UTC, taken
                        whole: 2026-10-19, 2026-10 or 2026
  --until WHEN          to the end of such a day, month or year
  --having FACT         a fact that a document has, such as status=Done or label=api
  --skip SKIP           what an answer said, such as 16-ab12cd34
```

## kb-mcp status

```text
usage: kb-mcp status [-h] [--data-dir FOLDER]

Say how old each scope is, and why one could not be read to its end.

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
```

## kb-mcp unfollow

```text
usage: kb-mcp unfollow [-h] [--data-dir FOLDER] [-y] scope

Read a scope no more; its documents stay, and grow old.

positional arguments:
  scope              such as wiki/ENG

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  -y, --yes          write without asking you first
```

## kb-mcp forget

```text
usage: kb-mcp forget [-h] [--data-dir FOLDER] [-y] place

Remove a scope with all its documents, or one, and what you judged by them.

positional arguments:
  place              a scope, such as wiki/ENG, or the ref of a document

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  -y, --yes          write without asking you first
```

## kb-mcp person

```text
usage: kb-mcp person [-h] [--data-dir FOLDER] [--toml] [name]

Say who a name is; without one, what you said of names, and whom you may join.

positional arguments:
  name               a name or an identity

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  --toml             print all that you said of names, as a file that `kb-mcp join` takes
                     in
```

## kb-mcp join

```text
usage: kb-mcp join [-h] [--data-dir FOLDER] [--file FILE] [-y] [one] [other]

Say that two identities are one person, or take in what a file says of names.

positional arguments:
  one                an identity, as `kb-mcp person NAME` gives it
  other              another one of the same person

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  --file FILE        take in what this TOML file says of names instead
  -y, --yes          write without asking you first
```

## kb-mcp mean

```text
usage: kb-mcp mean [-h] [--data-dir FOLDER] [-y] name whom

Say whom a name means where a source gives nothing but the name.

positional arguments:
  name               a name as a source writes it
  whom               the identity, or the full name, of who it is

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  -y, --yes          write without asking you first
```

## kb-mcp take-back

```text
usage: kb-mcp take-back [-h] [--data-dir FOLDER] [-y] name [other]

Take back what you said of a name, or of two identities.

positional arguments:
  name               the name, or one of the two identities
  other              the other identity

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  -y, --yes          write without asking you first
```

## kb-mcp questions

```text
usage: kb-mcp questions [-h] [--data-dir FOLDER] [--yaml]

List the questions that were asked, and what you said answers each.

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  --yaml             print them as a file that `kb-mcp judge` takes in
```

## kb-mcp judge

```text
usage: kb-mcp judge [-h] [--data-dir FOLDER] [--nothing] [--file FILE] [-y]
                    [QUESTION REF WORDS ...]

Say which words of which documents answer a question, or that nothing does.

positional arguments:
  QUESTION REF WORDS  the number of a question, or its words, which mean the one that is
                      narrowed to nothing; then each document with the words that answer

options:
  -h, --help          show this help message and exit
  --data-dir FOLDER   where the copy is kept
  --nothing           say that nothing answers it
  --file FILE         take the questions of this YAML file instead
  -y, --yes           write without asking you first
```

## kb-mcp evaluate

```text
usage: kb-mcp evaluate [-h] [--data-dir FOLDER] [--way {words,meaning,both}]
                       [--against TRIAL] [--figures FILE] [-y] [--send-text-to SERVER]

Try ways of searching on the questions that you judged, and say which gives more.

options:
  -h, --help            show this help message and exit
  --data-dir FOLDER     where the copy is kept
  --way {words,meaning,both}
                        how to search; words and then both, unless you say
  --against TRIAL       compare with this earlier trial
  --figures FILE        write a new file, in JSON, of what each question was given; it
                        holds no word of them
  -y, --yes             write without asking you first
  --send-text-to SERVER
                        let text go to this model's server, which is elsewhere, during
                        this run alone
```

## kb-mcp compare

```text
usage: kb-mcp compare [-h] [--data-dir FOLDER] TRIAL OTHER

Compare two trials made before, by what you said last of their questions.

positional arguments:
  TRIAL              the number of a trial
  OTHER              the number of another

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
```

## kb-mcp sign-in

```text
usage: kb-mcp sign-in [-h] [--data-dir FOLDER] [-y] site

Sign in to a site yourself, in a window of your browser that opens there.

positional arguments:
  site               its address, such as example.atlassian.net

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  -y, --yes          write without asking you first
```

## kb-mcp sign-out

```text
usage: kb-mcp sign-out [-h] [--data-dir FOLDER] [-y] site

Remove the sign-in that is kept for a site; your browser stays as it is.

positional arguments:
  site               its address, such as example.atlassian.net

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
  -y, --yes          write without asking you first
```

## kb-mcp serve

```text
usage: kb-mcp serve [-h] [--data-dir FOLDER]

Answer the questions of an agent, over MCP, until it leaves.

options:
  -h, --help         show this help message and exit
  --data-dir FOLDER  where the copy is kept
```

## kb-mcp completion

```text
usage: kb-mcp completion [-h]

Print what makes your shell, bash or zsh, complete what you type of kb-mcp.

options:
  -h, --help  show this help message and exit
```
