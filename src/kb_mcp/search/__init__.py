"""Search: the few passages that answer a question, found by their words and by their meaning.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, replace
from itertools import compress
from operator import not_
from typing import TYPE_CHECKING

import numpy as np

from kb_mcp.search.passages import CUT_BY, LONGEST_HEADING, Part, cut, with_titles
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterable, Iterator, Sequence
    from datetime import datetime

__all__ = [
    "TUNED",
    "Found",
    "Limits",
    "Meaning",
    "Narrowing",
    "Part",
    "Passage",
    "Search",
    "see_askable",
]

TABLES = """
CREATE TABLE IF NOT EXISTS search_passage (
    id INTEGER PRIMARY KEY, ref TEXT NOT NULL, title TEXT NOT NULL, heading TEXT NOT NULL,
    words TEXT NOT NULL, start INTEGER NOT NULL, digest TEXT NOT NULL, alike TEXT,
    cut_by TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS search_passage_ref ON search_passage (ref);
CREATE INDEX IF NOT EXISTS search_passage_digest ON search_passage (digest);
CREATE INDEX IF NOT EXISTS search_passage_alike ON search_passage (alike);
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
CREATE TABLE IF NOT EXISTS search_part (
    id INTEGER PRIMARY KEY, passage INTEGER NOT NULL REFERENCES search_passage ON DELETE CASCADE,
    at TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS search_part_passage ON search_part (passage);
CREATE TABLE IF NOT EXISTS search_tag (
    name TEXT NOT NULL, value TEXT NOT NULL,
    part INTEGER NOT NULL REFERENCES search_part ON DELETE CASCADE,
    PRIMARY KEY (name, value, part)
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS search_tag_part ON search_tag (part);
CREATE TABLE IF NOT EXISTS search_meaning (
    digest TEXT NOT NULL, made_by TEXT NOT NULL, meaning BLOB NOT NULL,
    PRIMARY KEY (digest, made_by)
) STRICT, WITHOUT ROWID;
"""

# A word of the title or of a heading tells more than one of the text.
WEIGHTS = "4.0, 2.0, 1.0"
# How many passages each way of finding brings, before the two are joined: no question goes deeper.
DEEP = 200
# Of so many passages, each meaning is looked up; of more, all are read at once, as that is faster.
FEW = 5_000
# With 20, the first place of one way wins against the twenty-fifth of both; with 60 it loses.
FLAT = 20
# How many values are told to somebody who asked for one that no text has.
SOME = 20
# No question needs more characters; a text put in the place of one does.
LONGEST = 2_000
# Texts that say so much in the same words are copies of each other, and not alike by chance.
ALIKE = 200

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
# What decides here which passages come first, for whoever compares two ways of searching. How the
# passages were cut stands with each of them.
TUNED = (
    f"weights of {WEIGHTS} for title, heading and words",
    (
        f"{len(EMPTY)} words that are not looked for"
        f" ({hashlib.sha256(' '.join(sorted(EMPTY)).encode()).hexdigest()[:8]})"
    ),
    f"the first {DEEP} by words and by meaning, joined at {FLAT}",
    f"what several texts say in {ALIKE} characters given once",
)


@dataclass(frozen=True, slots=True)
class Meaning:
    """What a text means: a direction, which can be compared with others that one model made."""

    made_by: str
    direction: Sequence[float]

    def __post_init__(self) -> None:
        """Refuse what points nowhere: it would be near to nothing, or to all."""
        length = np.linalg.norm(np.asarray(self.direction, np.float32))
        if not np.isfinite(length) or length == 0:
            message = f"{self.made_by} gave a meaning that nothing can be compared with"
            raise RefusedError(message)

    def written(self) -> np.ndarray:
        """Give the direction alone, of length one, in half the space."""
        vector = np.asarray(self.direction, np.float32)
        return (vector / np.linalg.norm(vector)).astype(np.float16)


@dataclass(frozen=True, slots=True)
class Narrowing:
    """What one part of a passage must fit, whole: each of these tags, and a span of time.

    A tag may be asked for twice, such as two labels. Each comes with the values that will do.
    """

    tags: Sequence[tuple[str, frozenset[str]]] = ()
    since: datetime | None = None
    until: datetime | None = None

    def fitting(self, *, undated: bool = False) -> tuple[str, list[str]]:
        """Write the query of the passages that hold a part that fits, with its values.

        Those that are undated have one that fits as far as is known: nothing says when it is of.
        """
        conditions = []
        values: list[str] = []
        for name, wanted in self.tags:
            fitting = ", ".join("?" * len(wanted))
            conditions.append(
                f"id IN (SELECT part FROM search_tag WHERE name = ? AND value IN ({fitting}))"  # noqa: S608
            )
            values.extend((name, *sorted(wanted)))
        if undated:
            conditions.append("at IS NULL")
        for sign, moment in ((">=", self.since), ("<", self.until)):
            if moment is not None and not undated:
                conditions.append(f"at {sign} ?")
                values.append(moments.written(moment))
        if not conditions:
            return "SELECT id FROM search_passage", values
        return f"SELECT passage FROM search_part WHERE {' AND '.join(conditions)}", values  # noqa: S608


@dataclass(frozen=True, slots=True)
class Passage:
    """Some words of one text, as they stand there, where they stand, and how they were found.

    Each way that found it says how good it is, as a share of the best that this way found. `alike`
    is the same for all those that say the same, in the same words, and `also` are these.
    """

    ref: str
    heading: str
    words: str
    start: int
    alike: str | None = None
    by_words: float | None = None
    by_meaning: float | None = None
    also: tuple[Passage, ...] = ()


@dataclass(frozen=True, slots=True)
class Limits:
    """How good a passage must be, as a share of the best one, by its words or by its meaning.

    One that comes up to either is within them. With 0 and 0, every passage is.
    """

    words: float = 0
    meaning: float = 0

    @classmethod
    def read(cls, said: str) -> Limits:
        """Read two shares, such as 0.4 0.85."""
        try:
            words, meaning = map(float, said.split())
            known = 0 <= words <= 1 and 0 <= meaning <= 1
        except ValueError:
            known = False
        if not known:
            message = (
                f"The limits {said} are not two shares from 0 to 1, for words and for meaning, such"
                " as 0.4 0.85: `kb-mcp evaluate` gives some to choose from."
            )
            raise RefusedError(message)
        return cls(words, meaning)

    def __str__(self) -> str:
        """Give them as I set them."""
        return f"{self.words:g} {self.meaning:g}"

    def hold(self, passage: Passage) -> bool:
        """Say whether a passage is within them."""
        by_words, by_meaning = passage.by_words, passage.by_meaning
        return (by_words is not None and by_words >= self.words) or (
            by_meaning is not None and by_meaning >= self.meaning
        )


@dataclass(frozen=True, slots=True)
class Found:
    """The passages that a question found, the best first, and what its search left out.

    So many of them are `within` the limits that were set, and stand before the others.
    `not_learnt` counts the passages that could not be found by their meaning, and `undated` those
    that a narrowing to some time leaves out because nothing says of when they are. `deeper` says
    that there may be more, deeper than the search goes.
    """

    passages: tuple[Passage, ...]
    within: int
    not_learnt: int
    undated: int
    deeper: bool

    def limited(self, limits: Limits) -> Found:
        """Put those that are within these limits first; each side keeps its order."""
        held = [limits.hold(one) for one in self.passages]
        good = compress(self.passages, held)
        weak = compress(self.passages, map(not_, held))
        return replace(self, passages=(*good, *weak), within=sum(held))


class Search:
    """The passages of the texts that were put in, kept in the tables of a database."""

    def __init__(self, kept: sqlite3.Connection) -> None:
        """Take the database, which the caller opens."""
        self._kept = kept
        kept.executescript(TABLES)
        if not kept.execute(
            "SELECT 1 FROM search_words_config WHERE k = 'secure-delete'"
        ).fetchone():
            # Its index would else hold the words of a passage long after it was taken out.
            kept.execute(
                "INSERT INTO search_words (search_words, rank) VALUES ('secure-delete', 1)"
            )

    def put(self, ref: str, title: str, parts: Sequence[Part], between: str = "") -> None:
        """Cut a text into passages, which take the place of those that it had.

        `between` is what stands in the text between two of its parts.
        """
        self.take_out(ref)
        title = title[:LONGEST_HEADING]
        for passage in cut(parts, between):
            read = with_titles(title, passage.heading, passage.words)
            alike = _digest(passage.words) if len(passage.words) >= ALIKE else None
            row = self._kept.execute(
                "INSERT INTO search_passage"
                " (ref, title, heading, words, start, digest, alike, cut_by)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ref,
                    title,
                    passage.heading,
                    passage.words,
                    passage.start,
                    _digest(read),
                    alike,
                    CUT_BY,
                ),
            ).lastrowid
            for number in passage.parts:
                part = self._kept.execute(
                    "INSERT INTO search_part (passage, at) VALUES (?, ?)",
                    (row, moments.written(parts[number].at)),
                ).lastrowid
                self._kept.executemany(
                    "INSERT OR IGNORE INTO search_tag VALUES (?, ?, ?)",
                    [
                        (name, value, part)
                        for name, values in parts[number].tags.items()
                        for value in values
                    ],
                )

    def cut_otherwise(self) -> list[str]:
        """Give the texts whose passages were cut otherwise than now."""
        rows = self._kept.execute(
            "SELECT DISTINCT ref FROM search_passage WHERE cut_by != ?", (CUT_BY,)
        )
        return [ref for (ref,) in rows]

    def take_out(self, ref: str) -> None:
        """Find none of the passages of this text any more."""
        self._kept.execute("DELETE FROM search_passage WHERE ref = ?", (ref,))

    def to_learn(self, made_by: str) -> list[tuple[str, str]]:
        """Give the passages of which this model has not said the meaning, each by its digest."""
        rows = self._kept.execute(
            "SELECT digest, title, heading, words FROM search_passage p WHERE NOT EXISTS"
            " (SELECT 1 FROM search_meaning m WHERE m.digest = p.digest AND m.made_by = ?)"
            " GROUP BY digest ORDER BY min(id)",
            (made_by,),
        )
        return [(digest, with_titles(*said)) for digest, *said in rows]

    def learn(self, digest: str, meaning: Meaning) -> None:
        """Keep what a model says that a passage means, if a text says these words still."""
        self._kept.execute(
            "INSERT OR REPLACE INTO search_meaning SELECT ?1, ?2, ?3"
            " WHERE EXISTS (SELECT 1 FROM search_passage WHERE digest = ?1)",
            (digest, meaning.made_by, meaning.written().tobytes()),
        )

    def drop_unused(self) -> None:
        """Keep no meaning of words that no text says any more."""
        self._kept.execute(
            "DELETE FROM search_meaning WHERE digest NOT IN (SELECT digest FROM search_passage)"
        )

    def passages(self, ref: str) -> list[str]:
        """Give the words of each passage of a text, in their order."""
        rows = self._kept.execute(
            "SELECT words FROM search_passage WHERE ref = ? ORDER BY start", (ref,)
        )
        return [words for (words,) in rows]

    def texts(self, narrowing: Narrowing) -> set[str]:
        """Give the texts that hold a part that fits."""
        fits, values = narrowing.fitting()
        rows = self._kept.execute(
            f"SELECT DISTINCT ref FROM search_passage WHERE id IN ({fits})",  # noqa: S608
            values,
        )
        return {ref for (ref,) in rows}

    def stock(self) -> tuple[str, ...]:
        """Say how the passages that there are were cut, and how many there are.

        A digest goes with their number, which changes when one of them does.
        """
        cuts = self._kept.execute("SELECT DISTINCT cut_by FROM search_passage ORDER BY cut_by")
        digests = [one for (one,) in self._kept.execute("SELECT digest FROM search_passage")]
        of_all = hashlib.sha256("".join(sorted(digests)).encode()).hexdigest()[:8]
        return (*(cut_by for (cut_by,) in cuts), f"{len(digests)} passages to search ({of_all})")

    def tagged(self, name: str, value: str, apart: Collection[str] = ()) -> frozenset[str]:
        """Give each way in which texts write the value of a tag, or refuse one that none has.

        `apart` names the tags that are asked for in another way, and not here.
        """
        rows = self._kept.execute(
            "SELECT value FROM search_tag WHERE name = ?"
            " GROUP BY value ORDER BY count(*) DESC, value",
            (name,),
        )
        values = [] if name in apart else [value for (value,) in rows]
        if written := frozenset(one for one in values if one.casefold() == value.casefold()):
            return written
        if values:
            message = f"No text has the {name} {value}, but one of {len(values)} others."
            raise RefusedError(message, among=values[:SOME])
        rows = self._kept.execute("SELECT DISTINCT name FROM search_tag ORDER BY name")
        others = ", ".join(one for (one,) in rows if one not in apart)
        message = f"No text has a {name}: ask by {others}."
        raise RefusedError(message)

    def by_words(self, question: str, narrowing: Narrowing) -> dict[int, float]:
        """Find the passages that share the words of a question, the best first.

        Each comes with how good it is, as a share of the best one.
        """
        # An accent typed apart from its letter would cut the word in two.
        said = WORD.findall(unicodedata.normalize("NFC", question))
        words = [word for word in said if word.casefold() not in EMPTY] or said
        if not words:
            return {}
        fits, values = narrowing.fitting()
        asked = " OR ".join(f'"{word}"' for word in dict.fromkeys(words))
        rows = self._kept.execute(
            # The plus has the words looked for once, and not anew for each passage that fits.
            f"SELECT rowid, bm25(search_words, {WEIGHTS}) AS found FROM search_words"  # noqa: S608
            f" WHERE search_words MATCH ? AND +rowid IN ({fits})"
            f" ORDER BY found, rowid LIMIT {DEEP}",
            (asked, *values),
        ).fetchall()
        # The better a passage, the further below nothing its number is.
        return {row: number / rows[0][1] for row, number in rows}

    def by_meaning(self, meaning: Meaning, narrowing: Narrowing) -> tuple[dict[int, float], int]:
        """Find the passages nearest to a meaning, and count those that cannot be compared.

        Each comes with how near it is, as a share of the nearest one.
        """
        asked = meaning.written()
        fits, values = narrowing.fitting()
        rows = self._kept.execute(
            f"SELECT id, digest FROM search_passage WHERE id IN ({fits}) ORDER BY id",  # noqa: S608
            values,
        ).fetchall()
        query = (
            "SELECT digest, meaning FROM search_meaning WHERE made_by = ? AND length(meaning) = ?"
        )
        sought = [meaning.made_by, asked.nbytes]
        if len(rows) <= FEW:
            query += " AND digest IN (SELECT value FROM json_each(?))"
            sought.append(json.dumps([digest for _, digest in rows]))
        meant = dict(self._kept.execute(query, sought))
        learnt = [(row, meant[digest]) for row, digest in rows if digest in meant]
        known = np.frombuffer(b"".join(vector for _, vector in learnt), dtype=np.float16)
        nearness = known.reshape(-1, asked.size).astype(np.float32) @ asked.astype(np.float32)
        nearest = np.argsort(-nearness, kind="stable")[:DEEP]
        # Where even the nearest points elsewhere, nothing tells the others from it.
        best = max(nearness[nearest[0]], 0) if learnt else 0
        # One that points away from the question is as far below as can be, and no further.
        shares = np.maximum(nearness[nearest], 0) / best if best else np.ones(len(nearest))
        found = {learnt[at][0]: float(share) for at, share in zip(nearest, shares, strict=True)}
        return found, len(rows) - len(learnt)

    def ask(
        self, question: str, meaning: Meaning | None = None, narrowing: Narrowing | None = None
    ) -> Found:
        """Find the passages of a question by its words and, where it is known, its meaning.

        What several texts say at some length in the same words is given once, for all of them.
        """
        if question or meaning is None:
            see_askable(question)
        narrowing = narrowing or Narrowing()
        by_words = self.by_words(question, narrowing)
        by_meaning, not_learnt = {}, 0
        if meaning is not None:
            by_meaning, not_learnt = self.by_meaning(meaning, narrowing)
        worth: dict[int, float] = {}
        for way in (by_words, by_meaning):
            for rank, row in enumerate(way, 1):
                worth[row] = worth.get(row, 0) + 1 / (FLAT + rank)
        rows = self._kept.execute(
            "SELECT id, ref, heading, words, start, alike FROM search_passage"  # noqa: S608
            f" WHERE id IN ({', '.join('?' * len(worth))})",
            list(worth),
        )
        found = {
            row: Passage(
                *said,
                by_words=by_words.get(row),
                by_meaning=by_meaning.get(row),
            )
            for row, *said in rows
        }
        best = (found[row] for row in sorted(worth, key=lambda row: (-worth[row], row)))
        passages = tuple(self._once(best, narrowing))
        return Found(
            passages,
            len(passages),
            not_learnt,
            self._undated(narrowing),
            deeper=DEEP in (len(by_words), len(by_meaning)),
        )

    def _once(self, passages: Iterable[Passage], narrowing: Narrowing) -> Iterator[Passage]:
        """Give one of those that are alike, with each other text that fits and says the same.

        Not all of these were found: another title may be what the question shares no word with.
        """
        passages = list(passages)
        alike = {one.alike for one in passages if one.alike}
        fits, values = narrowing.fitting()
        rows = self._kept.execute(
            "SELECT alike, ref, heading, words, min(start) FROM search_passage"  # noqa: S608
            f" WHERE alike IN ({', '.join('?' * len(alike))}) AND id IN ({fits})"
            " GROUP BY alike, ref ORDER BY ref",
            (*alike, *values),
        )
        same: dict[str, list[Passage]] = {}
        for by, *said in rows:
            same.setdefault(by, []).append(Passage(*said))
        for one in passages:
            if one.alike is None:
                yield one
            elif others := same.pop(one.alike, None):
                yield replace(one, also=tuple(other for other in others if other.ref != one.ref))

    def _undated(self, narrowing: Narrowing) -> int:
        """Count the passages that a narrowing to some time leaves out because they have none."""
        if narrowing.since is None and narrowing.until is None:
            return 0
        undated, values = narrowing.fitting(undated=True)
        fits, others = narrowing.fitting()
        return self._kept.execute(
            f"SELECT count(DISTINCT passage) FROM ({undated}) WHERE passage NOT IN ({fits})",  # noqa: S608
            (*values, *others),
        ).fetchone()[0]


def see_askable(question: str) -> None:
    """Refuse a text in the place of a question, and what has no word to look for."""
    if not WORD.search(question):
        message = "A question needs a word to look for."
        raise RefusedError(message)
    if len(question) > LONGEST:
        message = f"A question has {LONGEST} characters at most: ask for what you want to know."
        raise RefusedError(message)


def _digest(said: str) -> str:
    return hashlib.sha256(said.encode()).hexdigest()
