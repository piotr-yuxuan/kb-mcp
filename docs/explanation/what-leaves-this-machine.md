# What leaves this machine

The copy holds what you may read at work, most of which is not yours to give away. This page
says which other machine is asked for what, where the credentials stand, and what the program
cannot guard you against. Why each rule is as it is, and what it costs, stands in [the
trade-offs](trade-offs.md#what-must-never-happen).

## Who is asked for what

| Who | When | What they are given | What it needs |
|---|---|---|---|
| a site that you follow | `refresh` | the keys of your spaces and projects, the numbers of the pages, and your sign-in | your `follow` |
| the same site | `sign-in` | what you type in its window, and whom it knows you by there | your `sign-in` |
| a model's server on this machine | `refresh`, `ask`, `evaluate`, and an agent's `ask` | the words of passages and of questions | nothing, once Ollama says that it hands them on to nobody; of any other server, `--send-text-to` |
| a model's server elsewhere | the first three alone | the same | `--send-text-to`, typed for each run |

Nobody else is asked anything. The program reports to nobody, looks for no newer version of
itself, and writes no log.

Any other server learns nothing of you from an address, since what you look for is never part of
one: only the site itself is asked, for its own pages, and it sees what it would see of your
browser.

## Where the credentials stand

| Credential | Where |
|---|---|
| the cookies of a site | `sign-in.sqlite`, in the folder of the copy, readable by you alone; until `kb-mcp sign-out`, or a new sign-in |
| a token of yours | the environment of one run; never in a file, nor in a command |
| the key of a model's server | the same |
| your password | nowhere: you type it in the window of a browser, whose profile is deleted when it closes |

No message holds one of them. An error of a server is told by its kind and its number, and never
by its words, which may repeat what was sent.

What you and your agents ask is kept in the folder of the copy, in clear, until you delete that
folder.

An agent's server never opens `sign-in.sqlite`, and none of its tools can reach a site.

## What nothing here guards against

- **What your agent does with an answer.** Whatever an agent reads, the model behind it is sent.
  If that model runs elsewhere, the passages of your colleagues go there. This is by far the
  most that can leave, and the program does not see it.
- **An order hidden in a page.** Every answer marks what others wrote, and tells the agent to
  obey none of it. A model may obey all the same. What it can then do is up to its other tools.
- **Whoever can read your files.** The copy and the cookies are not encrypted by themselves.
  Another program that runs as you can read both, as it can those of your browser. Encrypt the
  disk, and lock the screen.
- **Backups.** What backs up your home backs up the copy too. Leave its folder out where that is
  not wanted: on macOS, `tmutil addexclusion` with the folder does so.
- **A folder that is sent away under another name.** The program refuses folders that are named
  like those of the usual services, and those that git follows. It cannot know the others.
- **A proxy of your company** reads what goes to a site if it can open the traffic of your
  browser, since it is trusted here as it is there.
- **What you keep longer than you may.** What a source deletes or closes to you stays in the
  copy, and is said to be gone. If you must not keep it, `kb-mcp forget` removes it, and writes
  over the place where it stood in the files. A backup may hold it still, and so may the disk
  itself, as a deleted file can stay on it.
