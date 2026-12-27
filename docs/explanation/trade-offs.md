# Trade-offs

Each decision that shapes the program: what was decided, why, what it costs, and what was
rejected. What a word means stands in the entry of its concept, `src/kb_mcp/*/CONCEPT.md`;
[the shape of the code](code-layout.md) says where each decision is held.

## What it does for me

### It only reads

Every request to a site is a GET, and a folder that is a source is opened for reading alone.

- **Why.** A copy needs nothing more, and a program that only reads can do no harm to a
  source, whatever fails in it.
- **Cost.** An agent cannot comment on a page or move an issue through it.

### I refresh by hand

The copy changes only when I type `kb-mcp refresh`. What answers my agents never asks a source.

- **Why.** I choose when a site is read, and I am there when it wants me to sign in again,
  which only a person can do. The command that I type is also the one thing to remember when
  it was interrupted: the same one takes up what is left.
- **Cost.** The copy is as old as its last refresh. So every answer says as of when each thing
  is known, and which place could not be looked at.
- **Rejected.** A schedule, or a refresh by whatever answers the agents. Records of runs with a number to
  resume each by: the copy knows by itself what it lacks.

### A scope is listed whole, each time

A refresh lists all that a scope shows, then reads only the documents whose revision changed.

- **Why.** Only a whole list shows what is there no more. A search by date sees no deletion, nor
  an issue that moved in with an old date, and calls for weekly whole reads, periods and lists
  of what may be gone. One rule takes the place of all these.
- **Cost.** A list for each scope at each refresh: one request for a hundred issues, or for two
  hundred and fifty pages. What a source changes without a new revision, such as the labels of
  a page, is seen when the page changes too.

### What is gone stays

A document that its source shows no more is still found, and said to be gone since a day. Only
`kb-mcp forget` removes it.

- **Why.** What was closed to me overnight, or deleted, may be just what I look for; and a list
  that came incomplete must not empty the copy.
- **Cost.** The copy holds what a source has withdrawn, until I forget it. A page that the site
  still shows comes back at the next refresh after `forget`: to leave it out for good, its
  scope must be left out.

### One scope fails alone

A scope that cannot be read to its end keeps its age, and says why. The others go on. The
command then ends with status 1.

- **Why.** A work log on a disk that is not mounted must not hold up Confluence.
- **Cost.** A script must read which scope failed: the status says only that one did.

### Passages, and not documents

A search orders and quotes passages. Several may come from one document, and none is the best
place "of a document".

- **Why.** An agent needs the sentences that answer, with where they stand. The best document for
  a question often holds the answer in another place than the first one found in it.
- **Cost.** There is no list of the documents about a subject: `ask` gives what answers, and
  `browse` lists documents by what is known of them, such as their date, and not by what they
  say.
- **Rejected.** Listing the documents that a question finds: two lists that answer one question,
  between which an agent must choose.

### One date to a document

What has changed since Monday is asked of the documents, and not of a search: `browse` lists all
of them, the newest first, by the date of their last change.

- **Why.** A search quotes the best passages, stops when an answer is full, and knows of an issue
  only when its words were written: one that was closed on Tuesday, without a word, would be
  missing, and nothing would say so.
- **Cost.** The copy keeps one state of each document. A list of October leaves out what has
  changed again since, and can only say how many these are.
- **Rejected.** Going by the dates of the parts too: a list would then mix what changed in a time
  and what was only spoken of in it.

### Words and meaning together, and no reranker

A question is looked for by its words and by its meaning, and the two orders are joined by
place: each list gives a passage 1 / (20 + its place).

- **Why.** Words find names, numbers and exact terms. Meaning finds a question asked in other
  words than the page's. Joining places needs no common scale for two numbers that have none.
  With 60, the usual constant, the first place in one list loses to the 25th in both; with 20,
  it wins.
- **Cost.** A model, whose own server must be running. Without one, words alone are looked for,
  and the answer says so. `deploy` does not find `deployment` by words: a stemmer knows one
  language, and the texts are in several. Small words, such as "the", are not looked for beside
  others. Each way brings its first 200 passages, and where there may be more, the last answer
  says that a search goes no deeper.
- **Rejected.** A model that reads the question again with each passage, a reranker. Measured on
  the sandbox with the program before this one, it ranked worse (MRR@10 of 0.542 to 0.557,
  against 0.639 without it) and took about half a minute for each question on a laptop.

### One cut, that can be changed

Passages are about 1,200 characters, cut between paragraphs, each with its heading and the last
paragraphs of the one before it, where these fit in 240 characters. A heading is never parted
from what stands below it. A paragraph that is longer than a passage is cut after the last line that
fits, such as a row of a table, else after the last sentence, else between two words.

- **Why.** Of the four cuts that the program before this one compared, windows with an overlap
  ranked best. A single one leaves nothing to set.
- **Cost.** Which size is best for real questions is not known. It is one number of
  `src/kb_mcp/search/passages.py`; to change it changes no concept, the next refresh cuts again
  what was cut otherwise, and `kb-mcp evaluate` says whether it helped. To end with a line or a
  sentence, a passage may be as short as half its size.

### Persons are never guessed

Two identities are one person only when I say so. A name without an identity is of the one
person who bears it, or of nobody where there are several.

- **Why.** An agent that quotes one colleague as another misleads, where one that is told "this
  may be either" can ask. Case, accents and spaces are how a name was typed, so they do not
  count.
- **Cost.** A nickname or a first name stays apart until I say whom it means. The program
  proposes pairs of identities that bear one name, and joins none.
- **Rejected.** Likeness of names, initials, or a first name joined to whoever was at the
  meeting: each joins two persons now and then, without a word.

### A program that writes by itself is no person

Where a source says that a bot or an app wrote something, its name stands there with "a program"
beside it, and it is not among the persons.

- **Why.** An agent should weigh what a colleague decided otherwise than what a program posted.
- **Cost.** Nobody can ask for all that such a program reported by its name alone: its words are
  found by what they say. A bot that posts through somebody's own account is taken for them, as no
  source tells the two apart.
- **Rejected.** To tell a bot by its name: a colleague may be called anything.

### Evaluating the search is part of the program

Questions are kept as agents ask them, with the person, the time or the place that they narrowed
them to; I say which words answer them; `evaluate` asks them again, narrowed as they were.

- **Why.** A change that sounds better is often not. With a hundred questions, most differences
  are chance, so the program says whether one is.
- **Cost.** What decides is whether the words that I expected came, and not what an agent made of
  them. Words that are parted by a cut count as missed, though half of them may have been enough.
  A question that looks at one person has less to search through, so it is easier, and shows less of
  what a change does; the figures say which ones do.
- **Rejected.** To keep the words alone: "What did they decide?", asked of Ada and then of Bo,
  would have one answer, and no trial would repeat what either agent did. Several measures that
  each may choose another winner. Where each document stood, how long an answer was and how long
  it took are written in a file beside it: they say why one way does better, and never which.
  Figures that only the copy keeps: a new form of the copy would end my history.

## What must never happen

### No text leaves this machine without a yes for that run

Ollama on this machine is asked freely, once it says that it runs the model itself. Any other
server of a model needs `--send-text-to`, typed for each run, with its address; one that is
elsewhere needs https too.

- **Why.** What I may read belongs to my employer, and what I ask of it says much too. A setting
  would say yes for ever after one careless line.
- **Cost.** A script that uses such a server must hold the option. A name such as
  `my-machine.local` is not trusted, since a name can lead anywhere; only a number such as
  `127.0.0.1` is. Ollama itself can hand text on to its own cloud, so it is asked first.

### The copy stays out of folders that are sent away

A folder that is synchronised, or that git follows, never gets text, whatever I say.

- **Why.** The copy would leave this machine by accident, and without a word.
- **Cost.** The rule judges by names. A folder that is named like a synchronised one is refused,
  and a program that synchronises under another name is not seen.

### My own browser, or a token for one run

I sign in to a site in a window of my browser, and the program keeps the cookies of that site.
Or I lend it a token by the environment, for one run.

- **Why.** Where an employer has single sign-on, a person in a browser is the only way in. A
  token serves a machine without a browser, and needs to be written nowhere.
- **Cost.** The cookies stand in a file of their own that only I can read, as they do in the
  browser itself: whoever reads my files is me to the site. When the site no longer takes them,
  I must sign in again.
- **Rejected.** A token in the settings file. The usual names of variables, such as
  `ATLASSIAN_API_TOKEN`: one that was set for another tool would be used without my knowing.
  Reading the pages in the browser, which is slow and gives no more.

### The words of others are marked

Each thing that comes from a source stands between two marks of its own, whose name is drawn from
the content itself, and an agent is told to obey none of it.

- **Why.** Anybody who can write a page can write an order to my agent in it, or words that look
  like the next item of the answer, with a source that never said them.
- **Cost.** A mark is advice: a model may still obey what it reads. In a text by several, a line
  that looks like the ones that say who speaks, such as `[Ada Example, 2026-10-19 08:30]`, is
  given a backslash, also where it is a line of code.
- **Rejected.** Rewriting what looks like an order, after which a page no longer reads as it was
  written.

### A reader is strict

Each source is read by one module, which knows its form, and stops at a field that is not what
it expects, naming the field and never what stood there.

- **Why.** A wrong or empty value would be quoted by an agent as true. When a site changes, the
  message says where, and the mending is in one file.
- **Cost.** A document may be refused for a field that hardly matters. How many were is said,
  with one of them, the others are read, and what the site sent is kept for the documents that were read before: when a
  reader is mended, they are made again without asking the site.

## How it is built

### Two files of SQLite

All that is kept is in `kb.sqlite`; the sign-ins alone are in `sign-in.sqlite`.

- **Why.** SQLite comes with Python, searches words, and settles by itself who writes, what
  happens when the machine stops half-way, and how several readers go on meanwhile. The sign-ins
  stand apart so that what answers the agents never opens them.
- **Cost.** The documents are no longer files that another tool can search. What I said of names and
  of questions stands there too, and a copy in a new form would leave it behind: so it can be
  printed as a file, and taken in from one.
- **Rejected.** Markdown files beside an index, with rules that keep the two in step. A file of mine
  that each start reads: it and the copy could say two things of one name.

### Meanings are compared one by one

The meaning of a question is compared with that of every passage, in memory.

- **Why.** It is exact, needs no other library than numpy, and takes about a third of a second for
  50,000 passages, of which the comparison itself takes 7 ms, and the reading most of the rest. A
  question narrowed to a person or a month takes less than a tenth of a second.
- **Cost.** It grows with the copy: at some hundreds of thousands of passages, an index made for
  this would be needed.

### No model runs inside the program

A server of models is asked, over the interface that OpenAI made common: Ollama by default.

- **Why.** Such a server uses the graphics processor, and the choice of the model is mine.
- **Cost.** One more program to install and keep running. When a model is pulled again under the
  same name, Ollama says so and every meaning is learnt anew; another server says nothing, and
  meanings learnt before are kept.

### Sources are a table in the code

A kind of source is a module and a line of a table, and not a plug-in.

- **Why.** The table is read at a glance, and the program starts sooner.
- **Cost.** Another package cannot add a source by itself.

### argparse, with argcomplete

The command line is made with what comes with Python, and completed by argcomplete.

- **Why.** One table says each command and its options. A shell runs the program at every Tab, so
  what is slow to load, the server and the browser, is loaded only by the commands that need it.
- **Cost.** argcomplete reaches into argparse, so a new Python may break completion.

### Answers are text

`kb-mcp serve` gives text and no structured data, and an answer holds about 14,000 characters at
most.

- **Why.** An agent reads text, would pay for the same answer twice, and shares its attention
  with its task. What does not fit is said, with the call that goes on.
- **Cost.** A program that wants fields must read them out of the text.
- **Rejected.** Ending an answer sooner, before the passages that are too far below the best one.
  It was built, and tried on real questions: for the same loss it made an answer hardly shorter
  than a smaller room would, with two numbers that must be chosen anew for each model.

### A document is introduced once

Where an answer quotes a document again, that quote points to the one that introduced it, and
says only what is its own: its heading, where it stands, and who speaks there.

- **Why.** An agent has just read who wrote the document, when, and its link. Said again with
  each passage, they would take the room of other passages.
- **Cost.** A later quote that is passed on alone still says by its ref where it comes from, and
  no longer who wrote it nor when. An answer that goes on from another introduces its documents
  anew, since the agent may no longer have the one before.
- **Rejected.** Leaving out the link too, which would leave more room yet: an agent could then
  give nobody anything to click. A pointer after the ref: a title stands there, which is somebody
  else's words, and a page can be called as a pointer is written. Joining passages that follow
  each other: once their document is introduced, that saves only the few words that both hold.
