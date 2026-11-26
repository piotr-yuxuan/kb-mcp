"""Evaluating the search strategies on golden questions, for each model and chunking.

Each evaluated index, a model connected and a chunking, gets its own file, built from the
mirror like any other with the vector cache, so a second evaluation embeds nothing new.
Every question is ranked by ``Library.ranked``, as ``search`` ranks, and answered by
``Library.quoted``, as ``ask`` answers, in each mode, whose answers ``Library.in_mode``
gives as served, for their tokens; the measures of
``evaluation.domain.evaluation`` say how the modes compare, and its default rules which
search mode, chunking and embedding model to keep. Each evaluated index is a span; each
question is timed and logged, and each mode's scores measured, as
``docs/reference/telemetry/eval.md`` lists it.
"""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
from collections import Counter
from dataclasses import dataclass
from statistics import median
from typing import TYPE_CHECKING

import structlog
import yaml
from opentelemetry import metrics, trace
from pydantic import ConfigDict, Field, ValidationError, computed_field

from kb_mcp.evaluation.domain.evaluation import (
    CUTOFF,
    MODES,
    RULES,
    SAMPLES,
    SEED,
    Measures,
    Question,
    Quoted,
    averages,
    measure,
    percentile,
    quoting,
    verdict,
)
from kb_mcp.evaluation.domain.golden import Golden
from kb_mcp.kernel.names import CHARACTERS_PER_TOKEN
from kb_mcp.kernel.records import Record
from kb_mcp.mcp.app.tools import SEARCH_LIMIT, Library, UnanswerableError
from kb_mcp.observability.progress import task
from kb_mcp.search.adapters.sqlite_index import SqliteIndex
from kb_mcp.search.app.indexing import Embedding, build_index
from kb_mcp.search.app.meaning import Meaning

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime
    from pathlib import Path

    from kb_mcp.config.settings import Settings
    from kb_mcp.evaluation.domain.evaluation import Verdict
    from kb_mcp.kernel.names import Chunking
    from kb_mcp.search.adapters.embedding import Embedder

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
# The share of queries faster than the slow time reported: its 95th percentile.
TAIL = 0.95
# The documents of each ranking that the results keep, by ref, to replay its fusion.
RANKED = 30
HEADER = (
    "| Mode | Group | Recall@10 | MRR@10 | nDCG@10 | Success@1 | Section@10 | Tokens |"
    " Query, median | Query, 95th |"
)
# The line under the header, one cell per column.
DIVIDER = "|---|---|---|---|---|---|---|---|---|---|"
TRACER = trace.get_tracer(__name__)
METER = metrics.get_meter(__name__)
# How long each question took to rank, by chunking and mode; each mode's measures on
# all the questions, as the tables' first rows of the mode have them, by model, chunking,
# mode and measure.
QUESTION_DURATION = METER.create_histogram(
    "kb_mcp.eval.question.duration", unit="s", description="How long a question took to rank"
)
SCORE = METER.create_gauge(
    "kb_mcp.eval.score", unit="1", description="A mode's measure on all the golden questions"
)
ASK_HEADER = "| Mode | Group | Found@ask | Evidence@ask | Tokens | E/kT | Ask, median | Ask, 95th |"
ASK_DIVIDER = "|---|---|---|---|---|---|---|---|"


class GoldenError(ValueError):
    """A golden file that cannot be used; the message names the field at fault."""


class EvaluationError(Exception):
    """An evaluation that would not measure what it says; the message says why."""


def read_golden_file(
    path: Path, resolve: Callable[[str], str | None]
) -> tuple[str, list[Question], list[dict[str, str]]]:
    """Read the golden file at ``path``: its text, then its questions as ``read_golden`` does.

    Raises GoldenError naming the file when it is not UTF-8, saying to save it so, or when
    a ref is not resolved, such as one that names several documents, then the refs to
    choose from; and OSError.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        message = f"{path}: not UTF-8, at byte {error.start}; save it as UTF-8"
        raise GoldenError(message) from None
    try:
        questions, skipped = read_golden(text, resolve)
    except UnanswerableError as error:
        message = f"{path}: a ref not resolved: {error}"
        raise GoldenError(message) from None
    return text, questions, skipped


def read_golden(
    text: str, resolve: Callable[[str], str | None]
) -> tuple[list[Question], list[dict[str, str]]]:
    """Read golden questions from YAML, each ref resolved to the path that it names.

    ``Golden`` reads the file, strictly. Its refusals are given by where each is, as
    ``golden[i]`` and the field, never by what was found there: an unknown or missing
    field, one of another type, or a rule broken. A question with an expected ref that
    names no document is skipped, and given with its ref and why; a partial ref that names
    none is dropped; refs of one document count once. Refused when no question is left.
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
    if not questions:
        message = " ".join(["No question left to measure.", *skipping(skipped)])
        raise GoldenError(message)
    return questions, skipped


def skipping(skipped: Sequence[Mapping[str, str]]) -> list[str]:
    """Say each golden question skipped, by its ref and why, then how to bring the index up."""
    said = [f"Skipped {each['id']}, for {each['ref']!r}: {each['why']}." for each in skipped]
    return [*said, UPDATE] if said else []


def running(
    question: Question,
    arm: str,
    per: Mapping[str, Measures],
    asked: Mapping[str, Quoted] | None = None,
) -> str:
    """Name a question as progress shows it: its arm and id, then the results of those done.

    The running MRR@10 of the arm's questions done, and their Evidence@ask, when ``asked``
    has any with evidence.
    """
    if not per:
        return f"{arm} {question.id}"
    held = Quoted.mean(list(asked.values())).evidence if asked else None
    evidence = "" if held is None else f", Evidence@ask {held:.3f}"
    rank = Measures.mean(list(per.values())).reciprocal_rank
    return f"{arm} {question.id}: MRR@10 {rank:.3f}{evidence}"


@dataclass(frozen=True)
class EvaluatedIndex:
    """What one index under evaluation is built with: a model connected, and a chunking."""

    embedder: Embedder
    chunking: Chunking


class Costs(Record):
    """What an evaluated index holds and cost, whatever the vector cache held before."""

    chunks: int
    characters: int  # of the texts that the chunks embed
    tokens: int | None  # that the endpoint reported for the texts embedded for this index
    bytes: int  # of the index file

    @computed_field
    @property
    def estimated(self) -> int:
        """The tokens of the texts that the chunks embed, at the characters of a token."""
        return self.characters // CHARACTERS_PER_TOKEN


class IndexMeasures(Record):
    """How one evaluated index ranked the golden questions, and ask answered, mode by mode."""

    model_config = ConfigDict(frozen=False)

    model: str
    fingerprint: str
    embedded: int  # texts that the model embedded for this index
    seconds: float  # how long the index took to build, embedding included
    chunking: str
    costs: Costs
    documents: dict[str, dict[str, int]]  # indexed, by source and type
    documents_sha256: str  # of each document indexed, its path with its digest, sorted
    per: dict[str, dict[str, Measures]] = Field(default_factory=dict)  # mode, then question
    # By mode, then group; Section@10 of the questions whose expected document every arm,
    # each index and mode, found: ``aligned`` of them, so that the arms average alike.
    groups: dict[str, dict[str, Measures]] = Field(default_factory=dict)
    aligned: int = 0
    ranks: dict[str, dict[str, list[int | None]]] = Field(default_factory=dict)  # mode, question
    times: dict[str, tuple[float, float]] = Field(default_factory=dict)  # median, 95th, in s
    asked: dict[str, dict[str, Quoted]] = Field(default_factory=dict)  # mode, then question
    asked_groups: dict[str, dict[str, Quoted]] = Field(default_factory=dict)  # mode, group
    ask_times: dict[str, tuple[float, float]] = Field(default_factory=dict)  # median, 95th
    # By mode, then question, for the results alone: search's hits, with the tokens that
    # reading each costs and whether it holds evidence; ask's passages; the ranking's refs.
    raw: dict[str, dict[str, dict[str, list]]] = Field(default_factory=dict, exclude=True)


def evaluate(
    settings: Settings,
    questions: Sequence[Question],
    indexes: Sequence[EvaluatedIndex],
    clock: Callable[[], float],
    built_at: datetime,
) -> list[IndexMeasures]:
    """Rank and answer every question in every mode on each evaluated index.

    Each evaluated index is ``prepared``. Raises EvaluationError when a mode by meaning
    falls back to words, which would measure words twice, and ModelError for a model
    that fails. For each, its index's build reports its own tasks, then the task
    ``questions`` every question in every mode, each named by ``running``.

    Each is the span ``eval.model``; each question, timed in
    ``kb_mcp.eval.question.duration`` and said at DEBUG by ``eval.question``; each mode's
    measures on all the questions, ask's among them, are set in ``kb_mcp.eval.score``, but
    Section@10, and Evidence@ask when no question has evidence; ``eval.evaluated`` says
    at INFO each index evaluated. Each names its chunking.
    """
    log = structlog.get_logger()
    measured: list[IndexMeasures] = []
    for evaluated in indexes:
        name = evaluated.embedder.name
        named = {"gen_ai.request.model": name, "kb_mcp.chunking": evaluated.chunking}
        with TRACER.start_as_current_span("eval.model", attributes=named) as span:
            # The served answers' attributes stay off this span, and their spans in its trace.
            hidden = trace.NonRecordingSpan(span.get_span_context())
            of_index, library = prepared(evaluated, settings, questions, clock, built_at)
            with task("questions", len(MODES) * len(questions)) as asked:
                for mode in MODES:
                    of_index.per[mode], of_index.ranks[mode] = {}, {}
                    of_index.asked[mode], of_index.raw[mode] = {}, {}
                    spent, asking, served = [], [], library.in_mode(mode)
                    for question in asked.each(
                        questions,
                        functools.partial(
                            running, arm=mode, per=of_index.per[mode], asked=of_index.asked[mode]
                        ),
                    ):
                        shown, note = library.ranked(question.text, mode, limit=RANKED)
                        if note:
                            message = f"{name}, {mode}:{note}"
                            raise EvaluationError(message)
                        paths = [each.path for each in shown[:CUTOFF]]
                        started = clock()
                        quoted = library.quoted(question.text, mode)
                        asking.append(clock() - started)
                        # As the server answers, the search timed.
                        with trace.use_span(hidden):
                            started = clock()
                            search = served.search(question.text)
                            spent.append(clock() - started)
                            answer = served.ask(question.text)
                        QUESTION_DURATION.record(
                            spent[-1], {"kb_mcp.chunking": evaluated.chunking, "kb_mcp.mode": mode}
                        )
                        of_index.per[mode][question.id] = measure(
                            paths,
                            question,
                            {each.path: each.text for each in shown},
                            len(search) // CHARACTERS_PER_TOKEN,
                        )
                        of_index.ranks[mode][question.id] = [
                            paths.index(path) + 1 if path in paths else None
                            for path in question.expected
                        ]
                        of_index.asked[mode][question.id] = quoting(
                            [(each.path, each.text) for each in quoted],
                            question,
                            len(answer) // CHARACTERS_PER_TOKEN,
                        )
                        of_index.raw[mode][question.id] = {
                            "hits": [
                                {
                                    "ref": each.ref,
                                    "section": each.section,
                                    "read_tokens": len(library.read(each.ref, each.section))
                                    // CHARACTERS_PER_TOKEN,
                                    "snippet_evidence": question.evidenced(each.path, each.snippet),
                                    "section_evidence": question.evidenced(each.path, each.text),
                                }
                                for each in shown[:SEARCH_LIMIT]
                            ],
                            "passages": [
                                {
                                    "ref": each.ref,
                                    "characters": len(each.text),
                                    "evidence": question.evidenced(each.path, each.text),
                                }
                                for each in quoted
                            ],
                            "ranking": [each.ref for each in shown],
                        }
                        log.debug(
                            "eval.question",
                            id=question.id,
                            chunking=evaluated.chunking,
                            mode=mode,
                            seconds=round(spent[-1], 3),
                            reciprocal_rank=of_index.per[mode][question.id].reciprocal_rank,
                        )
                    of_index.asked_groups[mode] = averages(
                        of_index.asked[mode], questions, Quoted.mean
                    )
                    of_index.times[mode] = (median(spent), percentile(spent, TAIL))
                    of_index.ask_times[mode] = (median(asking), percentile(asking, TAIL))
                    every = Measures.mean(list(of_index.per[mode].values()))
                    scored = {**named, "kb_mcp.mode": mode}
                    SCORE.set(every.recall, {**scored, "kb_mcp.measure": f"recall@{CUTOFF}"})
                    SCORE.set(every.reciprocal_rank, {**scored, "kb_mcp.measure": f"mrr@{CUTOFF}"})
                    SCORE.set(every.ndcg, {**scored, "kb_mcp.measure": f"ndcg@{CUTOFF}"})
                    SCORE.set(every.success, {**scored, "kb_mcp.measure": "success@1"})
                    answered = of_index.asked_groups[mode]["all"]
                    SCORE.set(answered.found, {**scored, "kb_mcp.measure": "found@ask"})
                    if answered.evidence is not None:
                        SCORE.set(answered.evidence, {**scored, "kb_mcp.measure": "evidence@ask"})
            log.info(
                "eval.evaluated",
                model=name,
                chunking=evaluated.chunking,
                questions=len(questions),
                embedded=of_index.embedded,
                index_seconds=round(of_index.seconds, 3),
            )
        measured.append(of_index)
    found = {
        question.id
        for question in questions
        if all(of.per[mode][question.id].section is not None for of in measured for mode in MODES)
    }
    for of_index, mode in itertools.product(measured, MODES):
        aligned = {
            key: each if key in found else each.model_copy(update={"section": None})
            for key, each in of_index.per[mode].items()
        }
        of_index.groups[mode] = averages(aligned, questions, Measures.mean)
        of_index.aligned = len(found)
    return measured


def prepared(
    evaluated: EvaluatedIndex,
    settings: Settings,
    questions: Sequence[Question],
    clock: Callable[[], float],
    built_at: datetime,
) -> tuple[IndexMeasures, Library]:
    """Build an evaluated index, and give its measures, costs counted, and a library over it.

    The index is ``<evaluation_indexes>/<chunking>/<model>.sqlite``, its model's ``/``
    and ``:`` written ``_``. Raises EvaluationError when a document that a question names
    is not in it, and ModelError for a model that fails. The library has read the
    index's vectors already, so that no question's time holds the reading.
    """
    embedder, name = evaluated.embedder, evaluated.embedder.name
    safe = name.replace("/", "_").replace(":", "_")
    index = settings.evaluation_indexes / evaluated.chunking / f"{safe}.sqlite"
    index.parent.mkdir(parents=True, exist_ok=True)
    started = clock()
    embedding = Embedding(embedder, settings.vectors, chunking=evaluated.chunking)
    report = build_index(settings.docs, index, built_at, embedding).counts
    seconds = clock() - started
    costs = Costs(
        chunks=report.chunks,
        characters=report.characters,
        tokens=embedder.tokens,
        bytes=index.stat().st_size,
    )
    with SqliteIndex(index).reading() as reader:
        held = reader.held()
    documents: dict[str, Counter[str]] = {}
    for source, kind in held.typed.values():
        documents.setdefault(source, Counter())[kind] += 1
    of_index = IndexMeasures(
        model=name,
        fingerprint=embedder.fingerprint,
        embedded=report.embedded,
        seconds=seconds,
        chunking=evaluated.chunking,
        costs=costs,
        documents=documents,
        documents_sha256=hashlib.sha256(
            json.dumps(sorted(held.documents.items())).encode()
        ).hexdigest(),
    )
    # The model that the index names is this embedder's.
    meaning = Meaning({name: embedder}.__getitem__)
    library = Library(SqliteIndex(index), settings.docs, meaning, "lexical")
    refs = (
        (question.id, path)
        for question in questions
        for path in (*question.expected, *question.partial)
    )
    missing = next(((id_, path) for id_, path in refs if not library.resolve(path)), None)
    if missing:
        message = f"{name}: {missing[0]}: {missing[1]} is not in its index; run embed again"
        raise EvaluationError(message)
    # Untimed: the first search by meaning reads the index's vectors.
    library.ranked(questions[0].text, "hybrid")
    return of_index, library


def arm(
    of_index: IndexMeasures, mode: str, questions: Sequence[Question]
) -> tuple[list[float], dict[str, float], int]:
    """Give an index's arm in a mode as a rule on MRR@10 reads it: ranks, groups, tail in ms."""
    return (
        [of_index.per[mode][question.id].reciprocal_rank for question in questions],
        {group: each.reciprocal_rank for group, each in of_index.groups[mode].items()},
        round(of_index.times[mode][1] * 1000),
    )


def verdicts(
    measured: Sequence[IndexMeasures], questions: Sequence[Question], settings: Settings
) -> list[Verdict]:
    """Apply the default rules against the settings, each by the indexes measured.

    The search mode's to each index, then the chunking's to each model's, in hybrid mode,
    then the embedding model's to each chunking of two models or more, each arm a model in
    a mode, named "<model>, <mode>": the control, the setting's model in the setting's mode
    if it reads a model, else in its best mode by meaning; every other model, in each mode
    by meaning.
    """
    found = [
        verdict(
            RULES["search mode"],
            settings.search_mode,
            {mode: arm(of_index, mode, questions) for mode in MODES},
            {"model": of_index.model, "chunking": of_index.chunking},
        )
        for of_index in measured
    ]
    arms: dict[str, dict[str, tuple[list[float], dict[str, float], int]]] = {}
    models: dict[str, dict[str, IndexMeasures]] = {}
    for of_index in measured:
        asked = (of_index.asked["hybrid"][question.id].evidence for question in questions)
        arms.setdefault(of_index.model, {})[of_index.chunking] = (
            [each for each in asked if each is not None],
            {group: each.reciprocal_rank for group, each in of_index.groups["hybrid"].items()},
            of_index.costs.estimated,
        )
        models.setdefault(of_index.chunking, {})[of_index.model] = of_index
    found += [
        verdict(RULES["chunking"], settings.chunking, chunkings, {"model": model})
        for model, chunkings in arms.items()
    ]
    meaning = [mode for mode in MODES if mode != "lexical"]  # lexical search reads no model
    for chunking, indexes in models.items():
        if len(indexes) == 1:  # its family is the other models run: none
            continue
        control, weighed = settings.model, {}  # unmeasured, the control is named by its model
        for model, of_index in indexes.items():
            modes = meaning
            if model == settings.model:
                mrr = {
                    mode: round(of_index.groups[mode]["all"].reciprocal_rank, 3) for mode in modes
                }
                best = max(mrr, key=mrr.__getitem__)  # of a tie, the cheaper mode, the first
                if settings.search_mode in mrr:
                    best = settings.search_mode
                control, modes = f"{model}, {best}", [best]
            weighed |= {f"{model}, {mode}": arm(of_index, mode, questions) for mode in modes}
        found.append(verdict(RULES["embedding model"], control, weighed, {"chunking": chunking}))
    return found


def record(
    measured: Sequence[IndexMeasures],
    golden: str,
    built_at: datetime,
    ruled: Sequence[Verdict],
    skipped: Sequence[Mapping[str, str]],
) -> dict[str, object]:
    """Give what a results file keeps: ids, models and numbers, never a question's text."""
    return {
        "golden_sha256": hashlib.sha256(golden.encode()).hexdigest(),
        "built_at": built_at.isoformat(),
        "skipped": skipped,
        "test": {"kind": "paired randomisation, two-sided", "samples": SAMPLES, "seed": SEED},
        "indexes": [
            {
                "model": of_index.model,
                "chunking": of_index.chunking,
                "fingerprint": of_index.fingerprint,
                "embedded": of_index.embedded,
                "seconds": of_index.seconds,
                "times": of_index.times,
                "ask_times": of_index.ask_times,
                "groups": {
                    mode: {group: each.model_dump() for group, each in groups.items()}
                    for mode, groups in of_index.groups.items()
                },
                "asked": {
                    mode: {group: each.model_dump() for group, each in groups.items()}
                    for mode, groups in of_index.asked_groups.items()
                },
                "ranks": of_index.ranks,
                **of_index.model_dump(
                    include={"costs", "documents", "documents_sha256", "per", "aligned"}
                ),
                "asked_per": of_index.model_dump(include={"asked"})["asked"],
                "raw": of_index.raw,
            }
            for of_index in measured
        ],
        "verdicts": [each.model_dump() for each in ruled],
    }


def row(mode: str, group: str, each: Measures, times: tuple[float, float]) -> str:
    """Write a mode's measures of a group as a row under ``HEADER``, with its query times."""
    median_s, tail_s = times
    section = "n/a" if each.section is None else f"{each.section:.3f}"
    return (
        f"| {mode} | {group} | {each.recall:.3f} | {each.reciprocal_rank:.3f} |"
        f" {each.ndcg:.3f} | {each.success:.3f} | {section} | {each.tokens:,.0f} |"
        f" {median_s * 1000:.0f} ms | {tail_s * 1000:.0f} ms |"
    )


def ask_row(mode: str, group: str, each: Quoted, times: tuple[float, float]) -> str:
    """Write a mode's ask measures of a group as a row under ``ASK_HEADER``, with its times."""
    median_s, tail_s = times
    evidence = "n/a" if each.evidence is None else f"{each.evidence:.3f}"
    per_kilotoken = "n/a" if each.per_kilotoken is None else f"{each.per_kilotoken:.3f}"
    return (
        f"| {mode} | {group} | {each.found:.3f} | {evidence} | {each.tokens:,.0f} |"
        f" {per_kilotoken} | {median_s * 1000:.0f} ms | {tail_s * 1000:.0f} ms |"
    )


def heading(of_index: IndexMeasures) -> str:
    """Name an evaluated index: its model, and its chunking."""
    return f"## {of_index.model}, {of_index.chunking}"


def built(of_index: IndexMeasures) -> str:
    """Say how an evaluated index was built and what it costs."""
    costs = of_index.costs
    reported = "none" if costs.tokens is None else f"{costs.tokens:,}"
    return (
        f"Index built in {of_index.seconds:.1f} s, {of_index.embedded} texts embedded for it;"
        f" {costs.chunks:,} chunks of {costs.characters:,} characters, about"
        f" {costs.estimated:,} tokens; tokens reported: {reported}; {costs.bytes:,} bytes."
    )


def table(measured: Sequence[IndexMeasures]) -> str:
    """Write the measures of each evaluated index as Markdown: search's, then ask's.

    Lexical search ignores the model and the chunking: its rows come with the first index
    alone.
    """
    lines: list[str] = []
    for of_index in measured:
        modes = [mode for mode in of_index.groups if mode != "lexical" or of_index is measured[0]]
        lines += [heading(of_index), "", built(of_index), "", HEADER, DIVIDER]
        for mode in modes:
            lines += [
                row(mode, group, of_index.groups[mode][group], of_index.times[mode])
                for group in sorted(of_index.groups[mode], key=lambda name: (name != "all", name))
            ]
        lines += ["", ASK_HEADER, ASK_DIVIDER]
        lines += [
            ask_row(mode, group, of_index.asked_groups[mode][group], of_index.ask_times[mode])
            for mode in modes
            for group in sorted(of_index.asked_groups[mode], key=lambda name: (name != "all", name))
        ]
        lines.append("")
    return "\n".join(lines)
