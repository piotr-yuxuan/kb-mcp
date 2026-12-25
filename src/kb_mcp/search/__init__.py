"""Search: the few passages that answer a question, found by their words and by their meaning.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from kb_mcp.search.passages import Piece, cut
from kb_mcp.shared import moments

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Mapping, Sequence
    from datetime import datetime

__all__ = ["Found", "Narrowing", "Passage", "Piece", "Search"]

TABLES = """
CREATE TABLE IF NOT EXISTS search_passage (
    id INTEGER PRIMARY KEY, text TEXT NOT NULL, title TEXT NOT NULL, heading TEXT NOT NULL,
    words TEXT NOT NULL, start INTEGER NOT NULL, digest TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS search_passage_text ON search_passage (text);
CREATE INDEX IF NOT EXISTS search_passage_digest ON search_passage (digest);
CREATE VIRTUAL TABLE IF NOT EXISTS search_words USING fts5 (
    title, heading, words, content = 'search_passage', content_rowid = 'id',
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TRIGGER IF NOT EXISTS search_words_in AFTER INSERT ON search_passage BEGIN
    INSERT INTO search_words (rowid, title, heading, words)
    VALUES (new.id, new.title, new.heading, new.words);
END;
CREATE TRIGGER IF NOT EXISTS search_words_out AFTER DELETE ON search_passage BEGIN
    INSERT INTO search_words (search_words, rowid, title, heading, words)
    VALUES ('delete', old.id, old.title, old.heading, old.words);
END;
CREATE TABLE IF NOT EXISTS search_piece (
    id INTEGER PRIMARY KEY, passage INTEGER NOT NULL REFERENCES search_passage ON DELETE CASCADE,
    at TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS search_piece_passage ON search_piece (passage);
CREATE TABLE IF NOT EXISTS search_tag (
    key TEXT NOT NULL, value TEXT NOT NULL COLLATE NOCASE,
    piece INTEGER NOT NULL REFERENCES search_piece ON DELETE CASCADE,
    PRIMARY KEY (key, value, piece)
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS search_tag_piece ON search_tag (piece);
CREATE TABLE IF NOT EXISTS search_meaning (
    digest TEXT NOT NULL, model TEXT NOT NULL, meaning BLOB NOT NULL,
    PRIMARY KEY (digest, model)
) STRICT, WITHOUT ROWID;
"""

# A word of the title or of a heading tells more than one of the text.
WEIGHTS = "4.0, 2.0, 1.0"
# How many passages each way of finding brings, before the two are joined.
DEEP = 200
# With 20, the first place of one way wins against the twenty-fifth of both; with 60 it loses.
FLAT = 20
# A question longer than this is searched by its first words.
MOST_WORDS = 16

WORD = re.compile(r"\w+(?:[-_./:]\w+)*")
# The words of English and French that any text holds.
EMPTY = frozenset(
    """a about an and any are as at be been but by can did do does for from get had has have how i
    if in into is it its me my no not of on or our out should so than that the their them then there
    these they this to up us was we were what when where which who whom whose why will with would
    you your au aux avec ce ces cette comment dans de des du elle en est et il ils je la le les leur
    mais mon ne nos notre nous on ou par pas pour quand que quel quelle quelles quels qui sa se ses
    son sont sur un une vos votre vous y c d j l m n qu s t""".split()  # noqa: SIM905
)


@dataclass(frozen=True, slots=True)
class Narrowing:
    """What one part of a passage must fit, whole: a value of each tag, and a span of time."""

    tags: Mapping[str, frozenset[str]] = field(default_factory=dict)
    since: datetime | None = None
    until: datetime | None = None

    def fitting(self) -> tuple[str, list[str]]:
        """Write the query of the passages that hold a part that fits, with its values."""
        conditions = []
        values: list[str] = []
        for key, wanted in self.tags.items():
            marks = ", ".join("?" * len(wanted))
            conditions.append(
                f"id IN (SELECT piece FROM search_tag WHERE key = ? AND value IN ({marks}))"  # noqa: S608
            )
            values.extend((key, *sorted(wanted)))
        for sign, moment in ((">=", self.since), ("<", self.until)):
            if moment is not None:
                conditions.append(f"at {sign} ?")
                values.append(moments.written(moment))
        if not conditions:
            return "SELECT id FROM search_passage", values
        return f"SELECT passage FROM search_piece WHERE {' AND '.join(conditions)}", values  # noqa: S608


@dataclass(frozen=True, slots=True)
class Passage:
    """A piece of one text, word for word, where it stands there, and how it was found."""

    text: str
    title: str
    heading: str
    words: str
    start: int
    by_words: int | None
    by_meaning: int | None


@dataclass(frozen=True, slots=True)
class Found:
    """The passages that a question found, the best first, and what could not be used."""

    passages: tuple[Passage, ...]
    not_learnt: int


class Search:
    """The passages of the texts that were put in, kept in the tables of a database."""

    def __init__(self, kept: sqlite3.Connection, model: str) -> None:
        """Take the database, which the caller opens, and the name of what makes a meaning."""
        self._kept = kept
        self._model = model
        kept.executescript(TABLES)

    def put(self, text: str, title: str, pieces: Sequence[Piece]) -> None:
        """Cut a text into passages, which take the place of those that it had."""
        self.take_out(text)
        for passage in cut(pieces):
            read = f"{title}\n{passage.heading}\n{passage.words}"
            digest = hashlib.sha256(read.encode()).hexdigest()
            row = self._kept.execute(
                "INSERT INTO search_passage (text, title, heading, words, start, digest)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (text, title, passage.heading, passage.words, passage.start, digest),
            ).lastrowid
            for number in passage.pieces:
                piece = self._kept.execute(
                    "INSERT INTO search_piece (passage, at) VALUES (?, ?)",
                    (row, moments.written(pieces[number].at)),
                ).lastrowid
                self._kept.executemany(
                    "INSERT OR IGNORE INTO search_tag VALUES (?, ?, ?)",
                    [
                        (key, value, piece)
                        for key, values in pieces[number].tags.items()
                        for value in values
                    ],
                )

    def take_out(self, text: str) -> None:
        """Find none of the passages of this text any more."""
        self._kept.execute("DELETE FROM search_passage WHERE text = ?", (text,))

    def to_learn(self) -> list[tuple[str, str]]:
        """Give passages whose meaning is not known, each by its digest, with what to read."""
        rows = self._kept.execute(
            "SELECT digest, title, heading, words FROM search_passage p WHERE NOT EXISTS"
            " (SELECT 1 FROM search_meaning m WHERE m.digest = p.digest AND m.model = ?)"
            " GROUP BY digest ORDER BY min(id)",
            (self._model,),
        )
        return [(digest, "\n".join(filter(None, said))) for digest, *said in rows]

    def learn(self, digest: str, meaning: Sequence[float]) -> None:
        """Keep what a model says that a passage means."""
        vector = np.asarray(meaning, dtype=np.float32)
        length = np.linalg.norm(vector)
        if not np.isfinite(length) or length == 0:
            message = "The model gave a meaning without a direction, which nothing can be near to."
            raise ValueError(message)
        self._kept.execute(
            "INSERT OR REPLACE INTO search_meaning VALUES (?, ?, ?)",
            (digest, self._model, (vector / length).astype(np.float16).tobytes()),
        )

    def drop_unused(self) -> None:
        """Keep no meaning of words that no text says any more."""
        self._kept.execute(
            "DELETE FROM search_meaning WHERE digest NOT IN (SELECT digest FROM search_passage)"
        )

    def count(self) -> tuple[int, int]:
        """Say how many passages there are, and of how many the meaning is not known."""
        return self._kept.execute(
            "SELECT count(*), count(*) - count(m.digest) FROM search_passage p"
            " LEFT JOIN search_meaning m ON m.digest = p.digest AND m.model = ?",
            (self._model,),
        ).fetchone()

    def values(self, key: str) -> list[str]:
        """Give the values that a tag has, the most used first."""
        rows = self._kept.execute(
            "SELECT value FROM search_tag WHERE key = ?"
            " GROUP BY value ORDER BY count(*) DESC, value",
            (key,),
        )
        return [value for (value,) in rows]

    def by_words(self, question: str, narrowing: Narrowing) -> list[int]:
        """Find the passages that share the words of a question, the best first."""
        words = [word for word in WORD.findall(question) if word.casefold() not in EMPTY]
        if not words:
            return []
        fits, values = narrowing.fitting()
        asked = " OR ".join(f'"{word}"' for word in dict.fromkeys(words[:MOST_WORDS]))
        rows = self._kept.execute(
            # The plus has the words looked for once, and not anew for each passage that fits.
            f"SELECT rowid FROM search_words WHERE search_words MATCH ? AND +rowid IN ({fits})"  # noqa: S608
            f" ORDER BY bm25(search_words, {WEIGHTS}), rowid LIMIT {DEEP}",
            (asked, *values),
        )
        return [row for (row,) in rows]

    def by_meaning(self, meaning: Sequence[float], narrowing: Narrowing) -> list[int]:
        """Find the passages whose meaning is the nearest to that of a question."""
        fits, values = narrowing.fitting()
        rows = self._kept.execute(
            "SELECT p.id, m.meaning FROM search_passage p JOIN search_meaning m"  # noqa: S608
            f" ON m.digest = p.digest AND m.model = ? WHERE p.id IN ({fits}) ORDER BY p.id",
            (self._model, *values),
        ).fetchall()
        if not rows:
            return []
        known = np.frombuffer(b"".join(vector for _, vector in rows), dtype=np.float16)
        nearness = known.reshape(len(rows), -1).astype(np.float32) @ np.asarray(meaning, np.float32)
        nearest = np.argsort(-nearness, kind="stable")[:DEEP]
        return [rows[at][0] for at in nearest]

    def ask(
        self,
        question: str,
        meaning: Sequence[float] | None = None,
        narrowing: Narrowing | None = None,
        most: int = 50,
    ) -> Found:
        """Find the passages of a question by its words and, where it is known, its meaning."""
        narrowing = narrowing or Narrowing()
        by_words = self.by_words(question, narrowing)
        by_meaning = [] if meaning is None else self.by_meaning(meaning, narrowing)
        worth: dict[int, float] = {}
        for way in (by_words, by_meaning):
            for place, row in enumerate(way, 1):
                worth[row] = worth.get(row, 0) + 1 / (FLAT + place)
        passages = []
        for row in sorted(worth, key=lambda row: (-worth[row], row))[:most]:
            said = self._kept.execute(
                "SELECT text, title, heading, words, start FROM search_passage WHERE id = ?", (row,)
            ).fetchone()
            passages.append(
                Passage(
                    *said,
                    by_words=by_words.index(row) + 1 if row in by_words else None,
                    by_meaning=by_meaning.index(row) + 1 if row in by_meaning else None,
                )
            )
        return Found(tuple(passages), not_learnt=self.count()[1])
