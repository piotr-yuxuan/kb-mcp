"""Evaluation: whether one way of searching gives more of what answers my own questions.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import hashlib
import json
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

__all__ = ["Comparison", "Evaluation", "Question", "Trial", "holds", "see_held"]

TABLES = """
CREATE TABLE IF NOT EXISTS evaluation_question (
    number INTEGER PRIMARY KEY, words TEXT NOT NULL UNIQUE, judged INTEGER NOT NULL DEFAULT 0
) STRICT;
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
# How much of what I expected I may be ready to lose for shorter answers.
LOSSES = (0, 0.01, 0.02, 0.05)
# On fewer questions than this, one half says nothing of the other.
ENOUGH = 20

# What came to a question, the best first: each time some words, and the refs of their documents.
type Came = Sequence[tuple[Sequence[str], str]]


def holds(text: str, words: str) -> bool:
    """Say whether a text holds these words, whole, however either of them is set out."""
    looked_for = _plain(words)
    return bool(looked_for) and (
        re.search(rf"(?<!\w){re.escape(looked_for)}(?!\w)", _plain(text)) is not None
    )


def see_held(ref: str, words: str, text: str, passages: Iterable[str]) -> None:
    """Refuse words that their document does not hold, or that no passage of it could give."""
    if not holds(text, words):
        message = f"{ref} does not hold the words that you gave for it."
        raise RefusedError(message)
    if not any(holds(one, words) for one in passages):
        message = (
            f"No passage of {ref} holds all the words that you gave for it, so none could ever"
            " answer: give fewer of them."
        )
        raise RefusedError(message)


def _plain(said: str) -> str:
    bare = MARKS.sub("", LINK.sub(r"\1", ESCAPED.sub(r"\1", said.replace("<br>", " "))))
    return " ".join(bare.casefold().split())


@dataclass(frozen=True, slots=True)
class Question:
    """A question that somebody asked, and what I said answers it: words, each of a document.

    `expected` is empty where nothing answers it, and None while I have not judged it.
    """

    number: int
    words: str
    expected: tuple[tuple[str, str], ...] | None

    @property
    def golden(self) -> bool:
        """Say whether something is known to answer it."""
        return bool(self.expected)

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


@dataclass(frozen=True, slots=True)
class Shorter:
    """Limits that shorten the answers, and what came within them to questions that I set apart."""

    limits: str
    share: float
    quoted: float
    questions: int

    def __str__(self) -> str:
        """Say how much came, and in how many characters."""
        return (
            f"Limits {self.limits}: {self.share:.3f} of what you expected came, over"
            f" {self.questions} questions; an answer quoted {self.quoted:,.0f} characters on"
            " average."
        )


def shorter(came: Mapping[str, Sequence[Came]], asked: Sequence[Question]) -> list[Shorter]:
    """Give, for each loss that I may accept, the limits with the shortest answers.

    `came` holds, for each of the limits that were tried, what came to each question; the first
    leave nothing out. They are chosen on every other question, and measured on those between: the
    best of so many is in part so by chance, and only there.
    """
    if len(asked) < ENOUGH:
        return []
    measured = np.array(
        [
            [question.measured(_ranked(one)) for question, one in zip(asked, quoted, strict=True)]
            for quoted in came.values()
        ]
    )
    share, _, quoted = measured[:, ::2].mean(axis=1).T
    chosen = []
    for loss in LOSSES:
        fitting = np.flatnonzero(share >= share[0] - loss - NOTHING)
        chosen.append(int(fitting[np.argmin(quoted[fitting])]))
    apart = measured[:, 1::2]
    share, _, quoted = apart.mean(axis=1).T
    names = list(came)
    return [
        Shorter(names[at], float(share[at]), float(quoted[at]), apart.shape[1])
        for at in dict.fromkeys((0, *chosen))
    ]


def _ranked(came: Came) -> Iterator[tuple[int, str, str]]:
    for rank, (refs, words) in enumerate(came, 1):
        for ref in refs:
            yield rank, ref, words


class Evaluation:
    """My questions, what answers them, and what each way of searching gave to them."""

    def __init__(self, kept: sqlite3.Connection) -> None:
        """Take the database, which the caller opens."""
        self._kept = kept
        kept.executescript(TABLES)

    def keep(self, question: str) -> int:
        """Keep a question that somebody asked, in their words, and give its number."""
        self._kept.execute(
            "INSERT INTO evaluation_question (words) SELECT ?1 WHERE NOT EXISTS"
            " (SELECT 1 FROM evaluation_question WHERE words = ?1)",
            (question,),
        )
        return self._kept.execute(
            "SELECT number FROM evaluation_question WHERE words = ?", (question,)
        ).fetchone()[0]

    def judge(self, number: int, expected: Sequence[tuple[str, str]]) -> None:
        """Keep which words of which documents answer a question; none, where nothing does."""
        self._kept.execute("UPDATE evaluation_question SET judged = 1 WHERE number = ?", (number,))
        self._kept.execute("DELETE FROM evaluation_expected WHERE question = ?", (number,))
        self._kept.executemany(
            "INSERT OR IGNORE INTO evaluation_expected VALUES (?, ?, ?)",
            [(number, ref, words) for ref, words in expected],
        )

    def questions(self) -> list[Question]:
        """Give every question that was asked, and what I said of it."""
        expected: dict[int, list[tuple[str, str]]] = {}
        for question, *words in self._kept.execute("SELECT * FROM evaluation_expected"):
            expected.setdefault(question, []).append(tuple(words))
        rows = self._kept.execute(
            "SELECT number, words, judged FROM evaluation_question ORDER BY number"
        )
        return [
            Question(number, words, tuple(expected.get(number, ())) if judged else None)
            for number, words, judged in rows
        ]

    def words_of(self, said: str) -> str:
        """Give the words of the question that I call by its number, or else what I said."""
        if not said.isdecimal():
            return said
        for one in self.questions():
            if one.number == int(said):
                return one.words
        message = f"There is no question {said}: `kb-mcp questions` gives each with its number."
        raise RefusedError(message)

    def to_ask(self, text_of: Callable[[str], str]) -> tuple[list[Question], list[Question]]:
        """Give the golden questions whose documents all hold their words still, and the others.

        `text_of` gives what a document says now, by its ref.
        """
        golden = [question for question in self.questions() if question.golden]
        asked = [
            question
            for question in golden
            if all(holds(text_of(ref), words) for ref, words in question.expected)
        ]
        if not asked:
            message = (
                "There is no question of which you said what answers it, in words that its"
                " document still holds: see `kb-mcp questions`, then `kb-mcp judge`."
            )
            raise RefusedError(message)
        return asked, [question for question in golden if question not in asked]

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
