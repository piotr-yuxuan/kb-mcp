"""Evaluation: whether one way of searching gives more of what answers my own questions.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
    from datetime import datetime

__all__ = ["Comparison", "Evaluation", "Question", "Trial", "UnheldError", "holds", "see_held"]

QUESTIONS = """
CREATE TABLE IF NOT EXISTS evaluation_question (
    number INTEGER PRIMARY KEY, words TEXT NOT NULL, judged INTEGER NOT NULL DEFAULT 0,
    narrowed TEXT NOT NULL DEFAULT '', UNIQUE (words, narrowed)
) STRICT;
"""
NARROWS = "SELECT 1 FROM pragma_table_info('evaluation_question') WHERE name = 'narrowed'"
TABLES = """
CREATE TABLE IF NOT EXISTS evaluation_expected (
    question INTEGER NOT NULL REFERENCES evaluation_question, ref TEXT NOT NULL,
    words TEXT NOT NULL, PRIMARY KEY (question, ref, words)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS evaluation_trial (
    number INTEGER PRIMARY KEY, chosen TEXT NOT NULL, tuned TEXT NOT NULL, at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS evaluation_asked (
    trial INTEGER NOT NULL REFERENCES evaluation_trial,
    question INTEGER NOT NULL REFERENCES evaluation_question, PRIMARY KEY (trial, question)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS evaluation_words (
    digest TEXT PRIMARY KEY, ref TEXT NOT NULL, words TEXT NOT NULL
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS evaluation_came (
    trial INTEGER NOT NULL, question INTEGER NOT NULL, rank INTEGER NOT NULL,
    digest TEXT NOT NULL REFERENCES evaluation_words ON DELETE CASCADE,
    PRIMARY KEY (trial, question, rank, digest),
    FOREIGN KEY (trial, question) REFERENCES evaluation_asked ON DELETE CASCADE
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS evaluation_came_digest ON evaluation_came (digest);
CREATE TABLE IF NOT EXISTS evaluation_known (
    question INTEGER PRIMARY KEY REFERENCES evaluation_question, name TEXT UNIQUE,
    in_groups TEXT NOT NULL, unkept TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE TABLE IF NOT EXISTS evaluation_helps (
    question INTEGER NOT NULL REFERENCES evaluation_question, ref TEXT NOT NULL,
    PRIMARY KEY (question, ref)
) STRICT, WITHOUT ROWID;
"""

ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# How a text sets words out: whoever copies them from a page has none of these.
MARKS = re.compile(r"~~|[*_`|^]")

# How often the signs of the differences are drawn again, from the same beginning each time.
DRAWN = 10_000
SEED = 11
# Below this share of such draws, a difference is too large for chance to make it often.
RARE = 0.05
# Shares such as a third do not add up to nothing exactly.
NOTHING = 1e-9

# What came to a question, the best first: each time some words, and the refs of their documents.
type Came = Sequence[tuple[Sequence[str], str]]


def holds(text: str, words: str) -> bool:
    """Say whether a text holds these words, whole, however either of them is set out."""
    return _end(text, words) > 0


def _end(text: str, words: str) -> int:
    """Give about how many characters into a text these words end, or 0 where it lacks them."""
    looked_for, plain = _plain(words), _plain(text)
    place = re.search(rf"(?<!\w){re.escape(looked_for)}(?!\w)", plain) if looked_for else None
    return math.ceil(place.end() / len(plain) * len(text)) if place else 0


class UnheldError(RefusedError):
    """A document does not hold the words that I gave for it."""


def see_held(
    ref: str, words: str, text: str, passages: Iterable[str], fitting: Iterable[str]
) -> str:
    """Refuse words that their document does not hold, and say so where no passage gives them.

    How a text is cut belongs to the way of searching: words that it parts count as missed. So do
    those that none of the passages gives that are `fitting` what the question is narrowed to.
    """
    if not holds(text, words):
        message = f"{ref} does not hold the words that you gave for it."
        raise UnheldError(message)
    if any(holds(one, words) for one in fitting):
        return ""
    if any(holds(one, words) for one in passages):
        return (
            f"What the question is narrowed to leaves out the words that you gave for {ref}, so"
            " they count as missed."
        )
    return (
        f"No passage of {ref} holds all the words that you gave for it, so they count as missed"
        " as long as its text is cut so: fewer of them may do."
    )


def _plain(said: str) -> str:
    bare = MARKS.sub("", LINK.sub(r"\1", ESCAPED.sub(r"\1", said.replace("<br>", " "))))
    return " ".join(bare.casefold().split())


@dataclass(frozen=True, slots=True)
class Question:
    """A question that somebody asked, and what I said answers it: words, each of a document.

    `narrowed` is what they narrowed it to, as whoever asks writes it, and empty where to nothing.
    `expected` is empty where nothing answers it, and None while I have not judged it. The rest is
    what a file of mine says: its `name` in every copy, the `groups` that I sort it into, and what
    `helps` without answering. `unkept` says why nothing could be judged by the file.
    """

    number: int
    words: str
    expected: tuple[tuple[str, str], ...] | None
    name: str | None = None
    groups: tuple[str, ...] = ()
    helps: tuple[str, ...] = ()
    unkept: str = ""
    narrowed: str = ""

    def __str__(self) -> str:
        """Give what it is called by: its number here, and its name."""
        return f"{self.number} ({self.name})" if self.name else str(self.number)

    @property
    def golden(self) -> bool:
        """Say whether something is known to answer it."""
        return bool(self.expected)

    def placed(self, found: Came, quoted: Came) -> dict[str, object]:
        """Say where each document and its words stood among all that was found, and was quoted.

        A place is 0 where it was not found. No word of the question nor of a document is given, and
        so no ref either: it may hold words of a title.
        """
        expected = self.expected or ()
        refs = dict.fromkeys(ref for some, _ in found for ref in some)
        place = {ref: at for at, ref in enumerate(refs, 1)}
        return {
            "number": self.number,
            "name": self.name,
            "groups": self.groups,
            "narrowed": bool(self.narrowed),
            "expected": [
                {
                    "ref_sha256": _unread(wanted),
                    "document": place.get(wanted, 0),
                    "words": next(
                        (at for at, one in enumerate(found, 1) if _gives(one, wanted, words)), 0
                    ),
                }
                for wanted, words in expected
            ],
            "partial": [
                {"ref_sha256": _unread(ref), "document": place.get(ref, 0)} for ref in self.helps
            ],
            "found": len(found),
            "quoted": [
                {
                    "refs_sha256": [_unread(ref) for ref in one[0]],
                    "characters": len(one[1]),
                    "holds": [
                        {"expected": at, "ends": ends}
                        for at, (ref, words) in enumerate(expected)
                        if (ends := _gives(one, ref, words))
                    ],
                }
                for one in quoted
            ],
        }

    def measured(self, came: Iterable[tuple[int, str, str]]) -> tuple[float, int, int]:
        """Measure what came to it, each time a rank, the ref of a document and its words.

        Give the share of what was expected that came, the rank of the first or else 0, and how
        many characters there were.
        """
        came = list(came)
        ranks = [
            next(
                (rank for rank, ref, words in came if ref == wanted and holds(words, looked_for)),
                0,
            )
            for wanted, looked_for in self.expected or ()
        ]
        # What several documents say in the same words is quoted once.
        quoted = {rank: len(words) for rank, _, words in came}
        return (
            sum(map(bool, ranks)) / len(ranks),
            min(filter(None, ranks), default=0),
            sum(quoted.values()),
        )


def _unread(ref: str) -> str:
    """Give what stands for a ref in every copy, and from which it cannot be read."""
    return hashlib.sha256(ref.encode()).hexdigest()[:16]


def _gives(came: tuple[Sequence[str], str], wanted: str, words: str) -> int:
    """Give where the words of a document end in what came, or 0 where it does not give them."""
    refs, said = came
    return _end(said, words) if wanted in refs else 0


@dataclass(frozen=True, slots=True)
class Trial:
    """What one way of searching gave: of each question, the share of what I expected.

    With it go the place of the first such words, and how many characters were quoted. Its way of
    searching is `chosen`, what I asked for, and `tuned`, each other thing that decides what comes.
    """

    number: int
    chosen: str
    tuned: tuple[str, ...]
    at: datetime
    shares: Mapping[int, float]
    first: Mapping[int, int]
    quoted: Mapping[int, int]

    def __str__(self) -> str:
        """Say how much came, and how early."""
        if not self.shares:
            return f"Trial {self.number}, {self.chosen}: none of its questions can be measured now."
        early = sum(1 for rank in self.first.values() if rank == 1)
        return (
            f"Trial {self.number}, {self.chosen}: {np.mean(list(self.shares.values())):.3f} of what"
            f" you expected came, over {len(self.shares)} questions; for {early} of them, in the"
            f" first place. An answer quoted {np.mean(list(self.quoted.values())):,.0f} characters"
            " on average."
        )


def for_nothing(trial: Trial, quoted: Sequence[int]) -> list[str]:
    """Say how much was quoted to the questions that nothing answers, if any was asked."""
    said = (
        f"Trial {trial.number}, for {len(quoted)} questions that nothing answers: an answer quoted"
        f" {np.mean(quoted or [0]):,.0f} characters on average."
    )
    return [said] if quoted else []


@dataclass(frozen=True, slots=True)
class Comparison:
    """Which of two trials gave more, over the questions that both asked."""

    one: Trial
    other: Trial

    def _differences(self) -> np.ndarray:
        both = sorted(self.one.shares.keys() & self.other.shares.keys())
        return np.array([self.other.shares[number] - self.one.shares[number] for number in both])

    def chance(self) -> float:
        """Give how often chance alone would part the two as far as they are parted.

        Were they alike, each question could as well have gone the other way: so the signs of the
        differences are drawn again and again, and those draws are counted that part them as far.
        """
        apart = self._differences()
        signs = np.random.default_rng(SEED).choice((-1, 1), (DRAWN, apart.size))
        as_far = np.abs(signs @ apart) >= abs(apart.sum()) * (1 - 1e-12)
        return float((as_far.sum() + 1) / (DRAWN + 1))

    def __str__(self) -> str:
        """Say which one gave more, on how many questions, and whether that can be chance."""
        apart = self._differences()
        names = f"trial {self.other.number} and trial {self.one.number}"
        if not apart.size:
            return f"Between {names}: no question that both asked."
        had = _had_alone(self.one, self.other) + _had_alone(self.other, self.one)
        more, less = int((apart > 0).sum()), int((apart < 0).sum())
        if abs(apart.sum()) < NOTHING:
            return f"Between {names}: neither gave more, over {apart.size} questions." + had
        winner = self.other if apart.sum() > 0 else self.one
        chance = self.chance()
        told = "too much to be chance" if chance <= RARE else "which can be chance"
        return (
            f"Between {names}: trial {winner.number} gave {abs(apart.mean()):.3f} more, {told}"
            f" (p = {chance:.3f}). Of {apart.size} questions, trial {self.other.number} gave more"
            f" to {more}, less to {less}, and as much to {apart.size - more - less}.{had}"
        )


def _had_alone(trial: Trial, other: Trial) -> str:
    """Say what decided one trial and not the other, but for what I chose."""
    had = [one for one in trial.tuned if one not in other.tuned]
    return f" Trial {trial.number} had {', '.join(had)}." if had else ""


def _ranked(came: Came) -> Iterator[tuple[int, str, str]]:
    for rank, (refs, words) in enumerate(came, 1):
        for ref in refs:
            yield rank, ref, words


class Evaluation:
    """My questions, what answers them, and what each way of searching gave to them."""

    def __init__(self, kept: sqlite3.Connection) -> None:
        """Take the database, which the caller opens."""
        self._kept = kept
        kept.executescript(QUESTIONS + TABLES)
        if kept.execute(NARROWS).fetchone():
            return
        # A copy from before two questions could have the same words: its table is made anew, whole
        # or not at all, since whoever opened the file closes it where this fails.
        kept.execute("BEGIN IMMEDIATE")
        # Another run may have done it while this one waited.
        if not kept.execute(NARROWS).fetchone():
            kept.execute("PRAGMA defer_foreign_keys = ON")
            asked = kept.execute("SELECT number, words, judged FROM evaluation_question").fetchall()
            kept.execute("DROP TABLE evaluation_question")
            kept.execute(QUESTIONS)
            kept.executemany(
                "INSERT INTO evaluation_question (number, words, judged) VALUES (?, ?, ?)", asked
            )
        kept.execute("COMMIT")

    def keep(self, question: str, narrowed: str = "") -> int:
        """Keep a question that somebody asked, with what they narrowed it to; give its number."""
        self._kept.execute(
            "INSERT INTO evaluation_question (words, narrowed) SELECT ?1, ?2 WHERE NOT EXISTS"
            " (SELECT 1 FROM evaluation_question WHERE words = ?1 AND narrowed = ?2)",
            (question, narrowed),
        )
        return self._kept.execute(
            "SELECT number FROM evaluation_question WHERE words = ? AND narrowed = ?",
            (question, narrowed),
        ).fetchone()[0]

    def judge(self, number: int, expected: Sequence[tuple[str, str]]) -> None:
        """Keep which words of which documents answer a question; none, where nothing does."""
        self._kept.execute("UPDATE evaluation_question SET judged = 1 WHERE number = ?", (number,))
        self._kept.execute("UPDATE evaluation_known SET unkept = '' WHERE question = ?", (number,))
        self._kept.execute("DELETE FROM evaluation_expected WHERE question = ?", (number,))
        self._kept.executemany(
            "INSERT OR IGNORE INTO evaluation_expected VALUES (?, ?, ?)",
            [(number, ref, words) for ref, words in expected],
        )

    def know(
        self,
        number: int,
        name: str | None,
        groups: Sequence[str] | None,
        helps: Iterable[str] | None,
    ) -> None:
        """Keep what a file of mine says of a question, beside what answers it.

        What it says last counts, also where another question had the name. What it does not say is
        None, and stands as it was.
        """
        self._kept.execute(
            "INSERT OR IGNORE INTO evaluation_known (question, in_groups) VALUES (?, '[]')",
            (number,),
        )
        if name is not None:
            self._kept.execute("UPDATE evaluation_known SET name = NULL WHERE name = ?", (name,))
            self._kept.execute(
                "UPDATE evaluation_known SET name = ? WHERE question = ?", (name or None, number)
            )
        if groups is not None:
            self._kept.execute(
                "UPDATE evaluation_known SET in_groups = ? WHERE question = ?",
                (json.dumps(groups), number),
            )
        if helps is not None:
            self._kept.execute("DELETE FROM evaluation_helps WHERE question = ?", (number,))
            self._kept.executemany(
                "INSERT OR IGNORE INTO evaluation_helps VALUES (?, ?)",
                [(number, ref) for ref in helps],
            )

    def leave_out(self, number: int, why: str) -> None:
        """Keep why nothing could be judged by what a file says of a question."""
        self._kept.execute(
            "UPDATE evaluation_known SET unkept = ? WHERE question = ?", (why, number)
        )

    def questions(self) -> list[Question]:
        """Give every question that was asked, and what I said of it."""
        expected: dict[int, list[tuple[str, str]]] = {}
        for question, *words in self._kept.execute("SELECT * FROM evaluation_expected"):
            expected.setdefault(question, []).append(tuple(words))
        helps: dict[int, list[str]] = {}
        for question, ref in self._kept.execute("SELECT question, ref FROM evaluation_helps"):
            helps.setdefault(question, []).append(ref)
        rows = self._kept.execute(
            "SELECT number, words, judged, name, coalesce(in_groups, '[]'), coalesce(unkept, ''),"
            " narrowed"
            " FROM evaluation_question LEFT JOIN evaluation_known ON question = number"
            " ORDER BY number"
        )
        return [
            Question(
                number,
                words,
                tuple(expected.get(number, ())) if judged else None,
                name,
                tuple(json.loads(groups)),
                tuple(helps.get(number, ())),
                unkept,
                narrowed,
            )
            for number, words, judged, name, groups, unkept, narrowed in rows
        ]

    def called(self, said: str) -> tuple[str, str]:
        """Give the words of a question that I call by its number, and what it is narrowed to.

        What is no number is the words themselves, narrowed to nothing.
        """
        if not said.isdecimal():
            return said, ""
        for one in self.questions():
            if one.number == int(said):
                return one.words, one.narrowed
        message = f"There is no question {said}: `kb-mcp questions` gives each with its number."
        raise RefusedError(message)

    def to_ask(
        self, text_of: Callable[[str], str], can_narrow: Callable[[str], bool]
    ) -> tuple[list[Question], list[tuple[Question, str]]]:
        """Give the questions to ask, and those to leave out, each with why.

        Asked are the golden ones whose documents all hold their words still, and those that
        nothing answers. `text_of` gives what a document says now, by its ref; `can_narrow` says
        whether what a question is narrowed to can be looked for.
        """
        asked, left_out = [], []
        for question in self.questions():
            if question.expected is None:
                if question.unkept:
                    left_out.append((question, question.unkept))
            elif not all(holds(text_of(ref), words) for ref, words in question.expected):
                left_out.append((question, "a document no longer holds the words that you gave"))
            elif not can_narrow(question.narrowed):
                why = "what it was narrowed to cannot be looked for in this copy"
                left_out.append((question, why))
            else:
                asked.append(question)
        if not any(question.golden for question in asked):
            message = (
                "There is no question of which you said what answers it, in words that its"
                " document still holds, and that looks at what this copy knows: see"
                " `kb-mcp questions`, then `kb-mcp judge`."
            )
            raise RefusedError(message)
        return asked, left_out

    def tried(
        self,
        chosen: str,
        tuned: Sequence[str],
        at: datetime,
        came: Mapping[int, Came],
        still_kept: Callable[[str], bool],
    ) -> Trial:
        """Keep what came to each question that was asked in this way.

        `still_kept` says of a document whether it was taken out since: then it is taken out here
        as well.
        """
        golden = {question.number for question in self.questions() if question.golden}
        trial = self._kept.execute(
            "INSERT INTO evaluation_trial (chosen, tuned, at) VALUES (?, ?, ?)",
            (chosen, json.dumps(tuned), moments.written(at)),
        ).lastrowid
        for question, quoted in came.items():
            if question not in golden:
                continue
            self._kept.execute("INSERT INTO evaluation_asked VALUES (?, ?)", (trial, question))
            for rank, ref, words in _ranked(quoted):
                digest = hashlib.sha256(f"{ref}\n{words}".encode()).hexdigest()
                self._kept.execute(
                    "INSERT OR IGNORE INTO evaluation_words VALUES (?, ?, ?)",
                    (digest, ref, words),
                )
                self._kept.execute(
                    "INSERT INTO evaluation_came VALUES (?, ?, ?, ?)",
                    (trial, question, rank, digest),
                )
        for ref in {ref for quoted in came.values() for refs, _ in quoted for ref in refs}:
            if not still_kept(ref):
                self.take_out(ref)
        return self.trial(trial)

    def trial(self, number: int) -> Trial:
        """Measure a trial by what I said last of each of its questions that is golden still."""
        row = self._kept.execute(
            "SELECT chosen, tuned, at FROM evaluation_trial WHERE number = ?", (number,)
        ).fetchone()
        if row is None:
            rows = self._kept.execute("SELECT number, chosen, at FROM evaluation_trial")
            known = "; ".join(f"{one}, {chosen}, on {at[:10]}" for one, chosen, at in rows)
            message = f"There is no trial {number}; there is {known or 'none yet'}."
            raise RefusedError(message)
        came: dict[int, list[tuple[int, str, str]]] = {
            question: []
            for (question,) in self._kept.execute(
                "SELECT question FROM evaluation_asked WHERE trial = ?", (number,)
            )
        }
        for question, *quoted in self._kept.execute(
            "SELECT question, rank, ref, words FROM evaluation_came"
            " JOIN evaluation_words USING (digest) WHERE trial = ? ORDER BY question, rank",
            (number,),
        ):
            came[question].append(tuple(quoted))
        measured = {
            question.number: question.measured(came[question.number])
            for question in self.questions()
            if question.golden and question.number in came
        }
        each = ({one: said[at] for one, said in measured.items()} for at in range(3))
        return Trial(number, row[0], tuple(json.loads(row[1])), moments.read(row[2]), *each)

    def take_out(self, ref: str) -> None:
        """Keep no word of this document: neither what came of it, nor what I judged by it.

        Each trial forgets the questions that it answered or came to: what is left of them would
        say that less was found.
        """
        self._kept.execute(
            "DELETE FROM evaluation_asked WHERE question IN"
            " (SELECT question FROM evaluation_expected WHERE ref = ?1 UNION SELECT question"
            " FROM evaluation_came JOIN evaluation_words USING (digest) WHERE ref = ?1)",
            (ref,),
        )
        self._kept.execute("DELETE FROM evaluation_words WHERE ref = ?", (ref,))
        self._kept.execute("DELETE FROM evaluation_helps WHERE ref = ?", (ref,))
        self._kept.execute(
            "UPDATE evaluation_question SET judged = 0 WHERE number IN"
            " (SELECT question FROM evaluation_expected WHERE ref = ?)",
            (ref,),
        )
        self._kept.execute(
            "DELETE FROM evaluation_expected WHERE question IN"
            " (SELECT question FROM evaluation_expected WHERE ref = ?)",
            (ref,),
        )
