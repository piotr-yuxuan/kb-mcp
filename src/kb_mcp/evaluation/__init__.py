"""Evaluation: whether one way of searching gives more of what answers my own questions.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from datetime import datetime

__all__ = ["Comparison", "Evaluation", "Question", "Trial", "holds"]

TABLES = """
CREATE TABLE IF NOT EXISTS evaluation_question (
    number INTEGER PRIMARY KEY, words TEXT NOT NULL UNIQUE, judged INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE IF NOT EXISTS evaluation_expected (
    question INTEGER NOT NULL REFERENCES evaluation_question, document TEXT NOT NULL,
    words TEXT NOT NULL, PRIMARY KEY (question, document, words)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS evaluation_trial (
    number INTEGER PRIMARY KEY, way TEXT NOT NULL, tuned TEXT NOT NULL, at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS evaluation_asked (
    trial INTEGER NOT NULL REFERENCES evaluation_trial,
    question INTEGER NOT NULL REFERENCES evaluation_question, PRIMARY KEY (trial, question)
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS evaluation_words (
    digest TEXT PRIMARY KEY, document TEXT NOT NULL, words TEXT NOT NULL
) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS evaluation_came (
    trial INTEGER NOT NULL, question INTEGER NOT NULL, place INTEGER NOT NULL,
    digest TEXT NOT NULL REFERENCES evaluation_words ON DELETE CASCADE,
    PRIMARY KEY (trial, question, place, digest),
    FOREIGN KEY (trial, question) REFERENCES evaluation_asked
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS evaluation_came_digest ON evaluation_came (digest);
"""

ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
MARKS = re.compile(r"[*_`|]")

# How often the signs of the differences are drawn again, from the same beginning each time.
DRAWN = 10_000
SEED = 11
# Below this share of such draws, a difference is too large for chance to make it often.
RARE = 0.05
# Shares such as a third do not add up to nothing exactly.
NOTHING = 1e-9


def holds(text: str, words: str) -> bool:
    """Say whether a text holds these words, whole, however either of them is set out."""
    looked_for = _plain(words)
    return bool(looked_for) and (
        re.search(rf"(?<!\w){re.escape(looked_for)}(?!\w)", _plain(text)) is not None
    )


def _plain(said: str) -> str:
    bare = MARKS.sub("", LINK.sub(r"\1", ESCAPED.sub(r"\1", said)))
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


@dataclass(frozen=True, slots=True)
class Trial:
    """What one way of searching gave: of each question, the share of the words that I expected.

    `way` is what I chose to try, and `tuned` all else that decides what comes.
    """

    number: int
    way: str
    tuned: str
    at: datetime
    given: Mapping[int, float]
    first: Mapping[int, int]

    def __str__(self) -> str:
        """Say how much came, and how early."""
        if not self.given:
            return f"Trial {self.number}, {self.way}: none of its questions is judged any more."
        early = sum(1 for place in self.first.values() if place == 1)
        return (
            f"Trial {self.number}, {self.way}: {np.mean(list(self.given.values())):.3f} of the"
            f" words that you expected came, over {len(self.given)} questions; for {early} of"
            " them, in the first place."
        )


@dataclass(frozen=True, slots=True)
class Comparison:
    """Which of two trials gave more, over the questions that both asked."""

    one: Trial
    other: Trial

    def _both(self) -> np.ndarray:
        both = sorted(self.one.given.keys() & self.other.given.keys())
        return np.array([self.other.given[at] - self.one.given[at] for at in both])

    def chance(self) -> float:
        """Give how often chance alone would part the two as far as they are parted.

        Were they alike, each question could as well have gone the other way: so the signs of the
        differences are drawn again and again, and those draws are counted that part them as far.
        """
        apart = self._both()
        signs = np.random.default_rng(SEED).choice((-1, 1), (DRAWN, apart.size))
        as_far = np.abs(signs @ apart) >= abs(apart.sum()) * (1 - 1e-12)
        return float((as_far.sum() + 1) / (DRAWN + 1))

    def __str__(self) -> str:
        """Say which one gave more, on how many questions, and whether that can be chance."""
        apart = self._both()
        names = f"trial {self.other.number} and trial {self.one.number}"
        if not apart.size:
            return f"Between {names}: no question that both asked."
        more, less = int((apart > 0).sum()), int((apart < 0).sum())
        if abs(apart.sum()) < NOTHING:
            return f"Between {names}: neither gave more, over {apart.size} questions."
        winner = self.other if apart.sum() > 0 else self.one
        chance = self.chance()
        told = "too much to be chance" if chance <= RARE else "which can be chance"
        return (
            f"Between {names}: trial {winner.number} gave {abs(apart.mean()):.3f} more, {told}"
            f" (p = {chance:.3f}). Of {apart.size} questions, trial {self.other.number} gave more"
            f" to {more}, less to {less}, and as much to {apart.size - more - less}."
            + "".join(
                f" Trial {trial.number} had {trial.tuned}."
                for trial in (self.one, self.other)
                if self.one.tuned != self.other.tuned
            )
        )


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

    def judge(self, question: int, expected: Sequence[tuple[str, str]]) -> None:
        """Keep which words of which documents answer a question; none, where nothing does."""
        self._kept.execute(
            "UPDATE evaluation_question SET judged = 1 WHERE number = ?", (question,)
        )
        self._kept.execute("DELETE FROM evaluation_expected WHERE question = ?", (question,))
        self._kept.executemany(
            "INSERT OR IGNORE INTO evaluation_expected VALUES (?, ?, ?)",
            [(question, document, words) for document, words in expected],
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

    def tried(
        self,
        way: str,
        tuned: str,
        at: datetime,
        came: Mapping[int, Sequence[tuple[Sequence[str], str]]],
    ) -> Trial:
        """Keep what came to each question that was asked in this way, the best first.

        Each time it is some words, with the documents that hold them.
        """
        trial = self._kept.execute(
            "INSERT INTO evaluation_trial (way, tuned, at) VALUES (?, ?, ?)",
            (way, tuned, moments.written(at)),
        ).lastrowid
        for question, quoted in came.items():
            self._kept.execute("INSERT INTO evaluation_asked VALUES (?, ?)", (trial, question))
            held = (
                (place, document, words)
                for place, (documents, words) in enumerate(quoted, 1)
                for document in documents
            )
            for place, document, words in held:
                digest = hashlib.sha256(f"{document}\n{words}".encode()).hexdigest()
                self._kept.execute(
                    "INSERT OR IGNORE INTO evaluation_words VALUES (?, ?, ?)",
                    (digest, document, words),
                )
                self._kept.execute(
                    "INSERT INTO evaluation_came VALUES (?, ?, ?, ?)",
                    (trial, question, place, digest),
                )
        return self.trial(trial)

    def trial(self, number: int) -> Trial:
        """Measure a trial by what I said last of each of its questions that is golden still."""
        row = self._kept.execute(
            "SELECT way, tuned, at FROM evaluation_trial WHERE number = ?", (number,)
        ).fetchone()
        if row is None:
            rows = self._kept.execute("SELECT number, way, at FROM evaluation_trial")
            known = "; ".join(f"{one}, {way}, on {at[:10]}" for one, way, at in rows)
            message = f"There is no trial {number}; there is {known or 'none yet'}."
            raise RefusedError(message)
        came: dict[int, list[tuple[int, str, str]]] = {
            question: []
            for (question,) in self._kept.execute(
                "SELECT question FROM evaluation_asked WHERE trial = ?", (number,)
            )
        }
        for question, *quoted in self._kept.execute(
            "SELECT question, place, document, words FROM evaluation_came"
            " JOIN evaluation_words USING (digest) WHERE trial = ? ORDER BY question, place",
            (number,),
        ):
            came[question].append(tuple(quoted))
        given = {}
        first = {}
        for question in self.questions():
            if question.golden and question.number in came:
                places = [
                    next(
                        (
                            place
                            for place, document, words in came[question.number]
                            if document == wanted and holds(words, looked_for)
                        ),
                        0,
                    )
                    for wanted, looked_for in question.expected
                ]
                given[question.number] = sum(map(bool, places)) / len(places)
                first[question.number] = min(filter(None, places), default=0)
        return Trial(number, row[0], row[1], moments.read(row[2]), given, first)

    def take_out(self, document: str) -> None:
        """Keep no word of this document: neither what came of it, nor what I judged by it."""
        self._kept.execute("DELETE FROM evaluation_words WHERE document = ?", (document,))
        self._kept.execute(
            "UPDATE evaluation_question SET judged = 0 WHERE number IN"
            " (SELECT question FROM evaluation_expected WHERE document = ?)",
            (document,),
        )
        self._kept.execute(
            "DELETE FROM evaluation_expected WHERE question IN"
            " (SELECT question FROM evaluation_expected WHERE document = ?)",
            (document,),
        )
