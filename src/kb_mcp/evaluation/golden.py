"""Golden questions, pure: a golden file read strictly, its refs resolved, and its sample."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Self

import numpy as np
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from kb_mcp.kernel.records import Record
from kb_mcp.search.domain.search import WORD

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

LONGEST_QUESTION = 500
# The type of every refusal of a golden file by its rules.
RULE = "golden"
# What evidence is compared without: Markdown's backslash escapes, a link's or an image's
# address and an image's mark, emphasis and code marks, and the pipes of a table's cells,
# which plain text renders as spaces.
ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
MARKS = re.compile(r"[*_`|]")
# What the refusal of a golden file says, by the type of Pydantic's error; of another
# type, Pydantic's message, which holds no input, or the rule's.
SAID = {
    "missing": "missing",
    "string_type": "expected a string",
    "list_type": "expected a list",
    "dict_type": "expected an object",
    "model_type": "expected an object",
}
# The types of Pydantic's error for a field that a question does not have.
UNKNOWN = frozenset({"extra_forbidden", "invalid_key"})
# Why a golden question is skipped, and what to do about it.
STALE = "an expected ref that names no document of the index"
UPDATE = "An index older than the mirror misses documents; kb-mcp index brings it up to date."
NONE_HELD = "Those not held, expected: [], measure no ranking: add one with an expected ref."


class GoldenError(ValueError):
    """A golden file, or a sample of it, that cannot be used; the message names the fault."""


def plain(text: str) -> str:
    """Write text as evidence is compared: unescaped, links as their words, no marks, one case."""
    return " ".join(MARKS.sub("", LINK.sub(r"\1", ESCAPE.sub(r"\1", text))).casefold().split())


def holds(text: str, phrase: str) -> bool:
    """Say whether a text holds a phrase: both ``plain``, the phrase as whole words."""
    return re.search(rf"(?<!\w){re.escape(plain(phrase))}(?!\w)", plain(text)) is not None


def placed(text: str, phrase: str) -> tuple[int, int] | None:
    """Give where ``text`` holds a phrase, as ``holds`` finds it first: [start, end), or None.

    ``plain`` is written again, each of its characters with the span of ``text`` that it
    comes from: an escape, a link or an image whole, a run of white space as one. A mark
    is dropped alone, so ``before`` and ``after`` keep each one's span, by its end and by
    its start, and the match's span widens over the marks that touch it.
    """
    if not holds(text, phrase):
        return None
    written, spans = text, [(at, at + 1) for at in range(len(text))]
    before, after = {}, {}
    for pattern in (ESCAPE, LINK, MARKS):
        kept, kept_spans, at = [], [], 0
        for match in pattern.finditer(written):
            span = (spans[match.start()][0], spans[match.end() - 1][1])
            words = "".join(match.groups())
            kept += [written[at : match.start()], words]
            kept_spans += spans[at : match.start()] + [span] * len(words)
            if pattern is MARKS:
                before[span[1]], after[span[0]] = span[0], span[1]
            at = match.end()
        written, spans = "".join([*kept, written[at:]]), kept_spans + spans[at:]
    folded, origins = "", []
    for piece in re.finditer(r"\s+|.", written, re.DOTALL):
        given = " " if piece.group().isspace() else piece.group().casefold()
        folded += given
        origins += [(spans[piece.start()][0], spans[piece.end() - 1][1])] * len(given)
    match = re.search(rf"(?<!\w){re.escape(plain(phrase))}(?!\w)", folded)
    start, end = origins[match.start()][0], origins[match.end() - 1][1]
    while start in before:
        start = before[start]
    while end in after:
        end = after[end]
    return start, end


class Question(Record):
    """A golden question, its refs resolved to the paths of the documents that answer and help."""

    id: str
    text: str
    expected: tuple[str, ...]  # paths, relevance 2; none for a question not held
    partial: tuple[str, ...] = ()  # paths, relevance 1
    groups: tuple[str, ...] = ()  # such as the kind of wording, or the language
    evidence: Mapping[str, str] = Field(default_factory=dict)  # a phrase of an expected path

    def evidenced(self, path: str, text: str) -> bool:
        """Say whether a document's text holds its evidence; False for one without."""
        return path in self.evidence and holds(text, self.evidence[path])

    def evidence_at(self, path: str, text: str) -> tuple[int, int] | None:
        """Give where a document's text holds its evidence, as ``placed``; None for one without."""
        return placed(text, self.evidence[path]) if path in self.evidence else None


class GoldenQuestion(BaseModel):
    """A golden question as its author writes it, its refs as given, by plan 011's rules."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)

    id: str
    question: str
    expected: list[str]
    partial: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)

    @field_validator("evidence", mode="before")
    @classmethod
    def refs_as_text(cls, value: object) -> object:
        """Refuse a ref that YAML read as a number, since it was not quoted."""
        if isinstance(value, dict) and not all(isinstance(ref, str) for ref in value):
            raise PydanticCustomError(RULE, "refs as text, in quotes")
        return value

    @model_validator(mode="after")
    def follows_the_rules(self) -> Self:
        """Refuse the first rule broken, by its field."""
        faults = {
            f"question: at most {LONGEST_QUESTION} characters": (
                len(self.question) > LONGEST_QUESTION
            ),
            "partial: only beside an expected ref": bool(self.partial) and not self.expected,
            "evidence: only for an expected ref": not set(self.evidence) <= set(self.expected),
            "evidence: a phrase of a word or more": not all(
                WORD.search(plain(phrase)) for phrase in self.evidence.values()
            ),
            'groups: each once, and not "all"': (
                len(set(self.groups)) != len(self.groups) or "all" in self.groups
            ),
        }
        if fault := next((name for name, found in faults.items() if found), None):
            raise PydanticCustomError(RULE, fault)
        return self


class Golden(RootModel[list[GoldenQuestion]]):
    """A golden file: a list of questions, at least one, each with an id of its own."""

    model_config = ConfigDict(strict=True, frozen=True, hide_input_in_errors=True)

    @model_validator(mode="after")
    def asks_each_once(self) -> Self:
        """Refuse a file without questions, or that gives an id twice."""
        ids = [question.id for question in self.root]
        if not ids or len(set(ids)) != len(ids):
            raise PydanticCustomError(RULE, "no question, or an id given twice")
        return self


def read_golden(
    text: str, resolve: Callable[[str], str | None]
) -> tuple[list[Question], list[dict[str, str]]]:
    """Read golden questions from YAML, each ref resolved to the path that it names.

    Refused by where each fault is, never what was found there.
    """
    try:
        golden = Golden.model_validate(yaml.safe_load(text))
    except yaml.YAMLError as error:
        message = f"not a golden file: {error}"
        raise GoldenError(message) from None
    except ValidationError as error:
        refusals = []
        for each in error.errors(include_input=False, include_url=False):
            unknown = each["type"] in UNKNOWN
            place = each["loc"][:-1] if unknown else each["loc"]
            where = "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in place)
            said = f"unknown field {each['loc'][-1]}" if unknown else SAID.get(each["type"])
            refusals.append(f"golden{where}: {said or each['msg']}")
        message = "; ".join(refusals)
        raise GoldenError(message) from None
    questions, skipped = [], []
    for given in golden.root:
        paths = {ref: resolve(ref) for ref in (*given.expected, *given.partial)}
        if stale := [ref for ref in given.expected if paths[ref] is None]:
            skipped.append({"id": given.id, "ref": stale[0], "why": STALE})
            continue
        questions.append(
            Question(
                id=given.id,
                text=given.question,
                expected=tuple(dict.fromkeys(paths[ref] for ref in given.expected)),
                partial=tuple(dict.fromkeys(paths[ref] for ref in given.partial if paths[ref])),
                groups=tuple(given.groups),
                evidence={paths[ref]: phrase for ref, phrase in given.evidence.items()},
            )
        )
    if not any(question.expected for question in questions):
        none = [NONE_HELD] if questions else []
        message = " ".join(["No question left to measure.", *none, *skipping(skipped)])
        raise GoldenError(message)
    return questions, skipped


def skipping(skipped: Sequence[Mapping[str, str]]) -> list[str]:
    """Say each golden question skipped, by its ref and why, then how to bring the index up."""
    said = [f"Skipped {each['id']}, for {each['ref']!r}: {each['why']}." for each in skipped]
    return [*said, UPDATE] if said else []


def leaving(not_held: int) -> list[str]:
    """Say how many questions not held a run left out, if any."""
    return [f"Left out, not held, expected: []: {not_held}."] if not_held else []


def chosen(questions: Sequence[Question], sample: int | None, seed: int) -> list[Question]:
    """Choose ``sample`` questions by the seed, in their order, or every one without it."""
    if sample is None:
        return list(questions)
    if not 0 < sample <= len(questions):
        message = f"--sample: 1 to {len(questions)}, the golden file's questions with an answer"
        raise GoldenError(message)
    picked = np.random.default_rng(seed).choice(len(questions), size=sample, replace=False)
    return [questions[index] for index in sorted(int(each) for each in picked)]
