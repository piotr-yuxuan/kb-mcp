"""``eval``, an effect: rankings measured on golden questions, by index or by depth."""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import fmean, median
from typing import TYPE_CHECKING

import structlog
from opentelemetry import metrics, trace

from kb_mcp.evaluation import GATED, SAMPLE_SEED
from kb_mcp.evaluation.golden import GoldenError, chosen, leaving, read_golden, skipping
from kb_mcp.evaluation.measures import (
    CUTOFF,
    DEPTH_DIVIDER,
    DEPTH_HEADER,
    MODES,
    NOT_RERANKED,
    RULES,
    SAMPLES,
    SEED,
    Arm,
    Costs,
    DepthsEvaluated,
    IndexesEvaluated,
    IndexMeasures,
    Measures,
    Quoted,
    Verdict,
    averages,
    grouped,
    measure,
    percentile,
    quoting,
    reciprocal_ranks,
    shown,
    table,
    verdict,
)
from kb_mcp.kernel.fields import RepresentationError
from kb_mcp.kernel.names import (
    CHARACTERS_PER_TOKEN,
    CHUNKINGS,
    EMBEDDINGS,
    RERANKING,
    STAMP,
    ExitStatus,
)
from kb_mcp.mcp.app.responses import NO_STRONG
from kb_mcp.mcp.app.tools import SEARCH_LIMIT, UNRERANKED, Library, UnanswerableError
from kb_mcp.observability.progress import task
from kb_mcp.search.adapters.reranking import EVALUATION, RerankError, rerank, served
from kb_mcp.search.app.meaning import Meaning
from kb_mcp.search.app.reranking import Reranking
from kb_mcp.search.embedding import ModelError, connect, endpoint
from kb_mcp.search.indexing import Embedding, build_index
from kb_mcp.search.reader import SqliteIndex

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from kb_mcp.config.settings import Loaded, SearchMode, Settings
    from kb_mcp.evaluation.golden import Question
    from kb_mcp.kernel.names import Chunking, Detail
    from kb_mcp.mcp.app.tools import Shown
    from kb_mcp.search.adapters.reranking import Reranked
    from kb_mcp.search.embedding import Embedder, Endpoint

# The share of queries faster than the slow time reported: its 95th percentile.
TAIL = 0.95
# The documents of each ranking that the results keep, by ref, to replay its fusion.
RANKED = 30
# The most questions, as a share, whose reranking may fail in an arm of a verdict.
FAILING = 0.05
# The test that the results files name.
TEST = {"kind": "paired randomisation, two-sided", "samples": SAMPLES, "seed": SEED}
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


class EvaluationError(Exception):
    """An evaluation that would not measure what it says; the message says why."""


@dataclass(frozen=True)
class EvaluatedIndex:
    """What one index under evaluation is built with: a model connected, and a chunking."""

    embedder: Embedder
    chunking: Chunking


class Counted:
    """A server's scores for one arm, a query's texts asked once, the tokens counted summed.

    ``ask`` sends what the search before it sent: kept, it costs no second request. A
    failure is kept as an answer is, so that a question is not reranked alike throughout.
    """

    def __init__(self, score: Callable[[str, Sequence[str]], Reranked]) -> None:
        """Score through ``score``."""
        self._score = score
        self._kept: dict[tuple[str, tuple[str, ...]], Reranked | RerankError] = {}
        self.tokens: int | None = 0  # None once an answer counts none
        self.queries: set[str] = set()  # those whose texts were scored

    def __call__(self, query: str, texts: Sequence[str]) -> Reranked:
        """Give the texts' scores, asked once; raise their RerankError each time, if any."""
        key = (query, tuple(texts))
        if key not in self._kept:
            try:
                answer = self._kept[key] = self._score(query, texts)
            except RerankError as error:
                self._kept[key] = error
                raise
            self.queries.add(query)
            if answer.tokens is None or self.tokens is None:
                self.tokens = None
            else:
                self.tokens += answer.tokens
        kept = self._kept[key]
        if isinstance(kept, RerankError):
            raise kept
        return kept


@dataclass(frozen=True)
class Arms:
    """What to measure: the mode, the depths, the server's scores, and the build's time."""

    mode: SearchMode
    depths: tuple[int, ...]
    score: Callable[[str, Sequence[str]], Reranked]
    built_at: datetime


def seed_of(arguments: argparse.Namespace) -> int:
    """Give the seed that chooses the sample: --seed, else SAMPLE_SEED."""
    return SAMPLE_SEED if arguments.seed is None else arguments.seed


def golden_of(
    arguments: argparse.Namespace, settings: Settings, refused: str
) -> tuple[str, list[Question], list[Question], list[dict[str, str]]] | None:
    """Read the golden file, its refs resolved as ``read`` does; None if refused.

    Give its text, the questions held, or their sample, those not held, and those skipped.
    """
    path = arguments.golden
    try:
        resolve = Library(SqliteIndex(settings.index), settings.docs).resolve
        text = path.read_text(encoding="utf-8")
        questions, skipped = read_golden(text, resolve)
        held = [question for question in questions if question.expected]
        not_held = [question for question in questions if not question.expected]
        return text, chosen(held, arguments.sample, seed_of(arguments)), not_held, skipped
    except UnicodeDecodeError as error:
        reason = f"{path}: not UTF-8, at byte {error.start}; save it as UTF-8"
    except UnanswerableError as error:
        reason = f"{path}: a ref not resolved: {error}"
    except (GoldenError, OSError) as error:
        reason = str(error)
    structlog.get_logger().error(refused, reason=reason)
    return None


def measuring[T](
    arguments: argparse.Namespace, settings: Settings, by: Callable[[Endpoint], T]
) -> T | None:
    """Measure ``by`` the setting's embedding endpoint; None on a failure, said as such."""
    key = settings.embedding_api_key
    try:
        with endpoint(
            settings.embedding_url,
            key.get_secret_value() if key else None,
            EMBEDDINGS,
            remote_allowed=arguments.allow_remote_embeddings,
        ) as opened:
            return by(opened)
    except TimeoutError as error:
        reason = f"{error}; wait for the kb-mcp embed or the prune that holds it to end, or stop it"
    except (ModelError, EvaluationError, RepresentationError) as error:
        reason = str(error)
    structlog.get_logger().error("eval.not_evaluated", reason=reason)
    return None


def running(
    question: Question,
    arm: str,
    per: Mapping[str, Measures],
    asked: Mapping[str, Quoted] | None = None,
) -> str:
    """Name a question as progress shows it: its arm and id, then MRR@10 and Evidence@ask so far."""
    if not per:
        return f"{arm} {question.id}"
    held = Quoted.mean(list(asked.values())).evidence if asked else None
    evidence = "" if held is None else f", Evidence@ask {held:.3f}"
    rank = Measures.mean(list(per.values())).reciprocal_rank
    return f"{arm} {question.id}: MRR@10 {rank:.3f}{evidence}"


def evaluate(
    settings: Settings,
    questions: Sequence[Question],
    indexes: Sequence[EvaluatedIndex],
    clock: Callable[[], float],
    built_at: datetime,
) -> list[IndexMeasures]:
    """Rank and answer every question in every mode on each evaluated index, ``prepared``."""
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
                    of_index.per[mode], of_index.ranks[mode], of_index.warned[mode] = {}, {}, {}
                    of_index.asked[mode], of_index.raw[mode] = {}, {}
                    spent, asking, served = [], [], library.in_mode(mode)
                    for question in asked.each(
                        questions,
                        functools.partial(
                            running, arm=mode, per=of_index.per[mode], asked=of_index.asked[mode]
                        ),
                    ):
                        shown = ranked_in(library, question, mode, name)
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
                        of_index.warned[mode][question.id] = warns(search, mode)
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
                                    "section_characters": len(each.text),
                                    "section_evidence_at": question.evidence_at(
                                        each.path, each.text
                                    ),
                                }
                                for each in shown[:SEARCH_LIMIT]
                            ],
                            "passages": [
                                {
                                    "ref": each.ref,
                                    "characters": len(each.text),
                                    "evidence": question.evidenced(each.path, each.text),
                                    "evidence_at": question.evidence_at(each.path, each.text),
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


def ranked_in(library: Library, question: Question, mode: SearchMode, model: str) -> list[Shown]:
    """Rank a question in a mode; a ranking that fell back to another stops the evaluation."""
    shown, note = library.ranked(question.text, mode, limit=RANKED)
    if note:
        message = f"{model}, {mode}:{note}"
        raise EvaluationError(message)
    return shown


def warns(answer: str, mode: SearchMode) -> bool | None:
    """Say whether ``search``'s first answer warns of no strong match; None by meaning alone."""
    return None if mode == "semantic" else answer.split("\n")[1:2] == [NO_STRONG]


def library_of(evaluated: EvaluatedIndex, settings: Settings) -> tuple[Path, Library]:
    """Give where an evaluated index is, and a library over it, whose model is its embedder's."""
    name = evaluated.embedder.name
    safe = name.replace("/", "_").replace(":", "_")
    index = settings.evaluation_indexes / evaluated.chunking / f"{safe}.sqlite"
    meaning = Meaning({name: evaluated.embedder}.__getitem__)
    return index, Library(SqliteIndex(index), settings.docs, meaning, "lexical")


def warned(
    evaluated: EvaluatedIndex,
    settings: Settings,
    not_held: Sequence[Question],
    of_index: IndexMeasures,
) -> None:
    """Add whether ``search`` warns on each question not held: neither timed nor measured else.

    A question that the index holds no answer to has no rank; a fallback stops the evaluation.
    """
    library = library_of(evaluated, settings)[1]
    # The served answers' attributes stay off the run's span; their spans stay in its trace.
    hidden = trace.NonRecordingSpan(trace.get_current_span().get_span_context())
    with trace.use_span(hidden):
        for mode, question in itertools.product(MODES, not_held):
            ranked_in(library, question, mode, of_index.model)
            answer = library.in_mode(mode).search(question.text)
            of_index.warned[mode][question.id] = warns(answer, mode)


def prepared(
    evaluated: EvaluatedIndex,
    settings: Settings,
    questions: Sequence[Question],
    clock: Callable[[], float],
    built_at: datetime,
) -> tuple[IndexMeasures, Library]:
    """Build an evaluated index; give its measures, costs counted, and a library over it."""
    embedder, name = evaluated.embedder, evaluated.embedder.name
    index, library = library_of(evaluated, settings)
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


def measured(
    evaluated: EvaluatedIndex,
    settings: Settings,
    questions: Sequence[Question],
    arms: Arms,
    clock: Callable[[], float],
) -> tuple[IndexMeasures, list[Arm]]:
    """Build the evaluated index as ``eval`` does; measure the arm not reranked, then each depth."""
    of_index, plain = prepared(evaluated, settings, questions, clock, arms.built_at)
    deepest = max(arms.depths)
    gated = [(GATED, True)] * (arms.mode == "hybrid" and GATED in arms.depths)
    every = [(0, False), *gated, *((depth, False) for depth in arms.depths)]
    # The search's own attributes stay off the run's span; its spans stay in its trace.
    hidden = trace.NonRecordingSpan(trace.get_current_span().get_span_context())
    found: list[Arm] = []
    with task("questions", len(every) * len(questions)) as asking:
        for depth, gate in every:
            score = Counted(arms.score)
            reranking = Reranking(score, depth, gated=gate) if depth else None
            library = plain.in_mode(arms.mode).rerank_with(reranking)
            per, quoted, ranked, spent, failed = {}, {}, {}, [], 0
            name = f"depth {depth}{' gated' * gate}"
            naming = functools.partial(running, arm=name, per=per)
            for question in asking.each(questions, naming):
                started = clock()
                with trace.use_span(hidden):
                    library.search(question.text)
                spent.append(clock() - started)
                shown, note = library.ranked(question.text, arms.mode, limit=deepest)
                words, unreranked, _ = note.partition(UNRERANKED)
                if words:
                    message = f"{name}, {question.id}:{words}"
                    raise EvaluationError(message)
                failed += bool(unreranked)
                ranked[question.id] = [each.path for each in shown]
                per[question.id] = measure(
                    ranked[question.id], question, {each.path: each.text for each in shown}
                )
                passages = [
                    (each.path, each.text) for each in library.quoted(question.text, arms.mode)
                ]
                quoted[question.id] = quoting(passages, question)
            tops = {question.id: ranked[question.id][:CUTOFF] for question in questions}
            ranks = {
                question.id: [
                    tops[question.id].index(path) + 1 if path in tops[question.id] else None
                    for path in question.expected
                ]
                for question in questions
            }
            recall = {
                size: fmean(
                    len(set(question.expected) & set(ranked[question.id][:size]))
                    / len(question.expected)
                    for question in questions
                )
                for size in arms.depths
            }
            times = (median(spent), percentile(spent, TAIL))
            groups = averages(per, questions, Measures.mean)
            asked = averages(quoted, questions, Quoted.mean)
            found.append(
                Arm(
                    depth=depth,
                    gated=gate,
                    reranked=sum(question.text in score.queries for question in questions),
                    per=per,
                    groups=groups,
                    asked=asked,
                    ranks=ranks,
                    times=times,
                    tokens=score.tokens,
                    recall=recall,
                    failed=failed,
                )
            )
    return of_index, found


def verdicts(
    measured: Sequence[IndexMeasures], questions: Sequence[Question], settings: Settings
) -> list[Verdict]:
    """Apply the default rules against the settings, each by the indexes measured."""
    found = [
        verdict(
            RULES["search mode"],
            settings.search_mode,
            {
                mode: reciprocal_ranks(
                    of_index.per[mode], of_index.groups[mode], of_index.times[mode], questions
                )
                for mode in MODES
            },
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
            weighed |= {
                f"{model}, {mode}": reciprocal_ranks(
                    of_index.per[mode], of_index.groups[mode], of_index.times[mode], questions
                )
                for mode in modes
            }
        found.append(verdict(RULES["embedding model"], control, weighed, {"chunking": chunking}))
    return found


def depth_verdict(found: Sequence[Arm], questions: Sequence[Question]) -> Verdict:
    """Apply the reranking depth's rule; no verdict past FAILING of the questions failing."""
    ruled = verdict(
        RULES["reranking depth"],
        NOT_RERANKED,
        {arm.name: reciprocal_ranks(arm.per, arm.groups, arm.times, questions) for arm in found},
        {},
    )
    failing = ", ".join(
        f"{arm.failed} of {len(questions)} at depth {arm.name}"
        for arm in found
        if not arm.gated and arm.failed > FAILING * len(questions)
    )
    if failing:
        reason = f"the reranking failed on more than {FAILING:.0%} of the questions: {failing}"
        return ruled.model_copy(update={"kept": None, "reason": reason})
    return ruled


def record(
    measured: Sequence[IndexMeasures],
    golden: str,
    built_at: datetime,
    ruled: Sequence[Verdict],
    skipped: Sequence[Mapping[str, str]],
) -> dict[str, object]:
    """Give what ``eval``'s results file keeps: ids, models and numbers, never a question's text."""
    return {
        "golden_sha256": hashlib.sha256(golden.encode()).hexdigest(),
        "built_at": built_at.isoformat(),
        "skipped": skipped,
        "test": TEST,
        "indexes": [
            {
                **of_index.model_dump(exclude={"asked", "asked_groups"}),
                "asked": of_index.model_dump(include={"asked_groups"})["asked_groups"],
                "asked_per": of_index.model_dump(include={"asked"})["asked"],
                "raw": of_index.raw,
            }
            for of_index in measured
        ],
        "verdicts": [each.model_dump() for each in ruled],
    }


def kept(settings: Settings, built_at: datetime, kind: str, results: Mapping[str, object]) -> Path:
    """Write a results file, ``<data>/eval/results/<UTC time><kind>.json``; give its path."""
    path = settings.evaluations / "results" / f"{built_at.strftime(STAMP)}{kind}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, indent=1), encoding="utf-8")
    return path


def of_indexes(
    arguments: argparse.Namespace, loaded: Loaded
) -> tuple[ExitStatus, IndexesEvaluated | None]:
    """Evaluate each model and chunking, each connected anew so that its tokens are its own."""
    settings = loaded.settings
    read = golden_of(arguments, settings, "eval.refused")
    if read is None:
        return ExitStatus.REFUSED, None
    golden, questions, not_held, skipped = read
    built_at = datetime.now(UTC)

    def measured_by(opened: Endpoint) -> list[IndexMeasures]:
        indexes = [
            EvaluatedIndex(connect(opened, name), chunking)
            for name in arguments.model or [settings.model]
            for chunking in arguments.chunking or CHUNKINGS
        ]
        found = evaluate(settings, questions, indexes, time.perf_counter, built_at)
        for evaluated, of_index in zip(indexes, found, strict=True):
            warned(evaluated, settings, not_held, of_index)
        return found

    measured = measuring(arguments, settings, measured_by)
    if measured is None:
        return ExitStatus.FAILED, None
    ruled = verdicts(measured, questions, settings)
    ids = [question.id for question in not_held]
    written = record(measured, golden, built_at, ruled, skipped) | {"not_held": ids}
    return ExitStatus.OK, IndexesEvaluated(
        indexes=measured,
        verdicts=ruled,
        not_held=ids,
        skipped=skipped,
        results=kept(settings, built_at, "", written),
    )


def of_depths(
    arguments: argparse.Namespace, loaded: Loaded
) -> tuple[ExitStatus, DepthsEvaluated | None]:
    """Measure each depth of the setting's reranker, on the setting's model, chunking and mode."""
    settings, reranker = loaded.settings, loaded.settings.rerank
    seed = seed_of(arguments)
    read = golden_of(arguments, settings, "eval.refused")
    if read is None:
        return ExitStatus.REFUSED, None
    golden, questions, not_held, skipped = read
    built_at = datetime.now(UTC)
    depths = tuple(sorted(set(arguments.depth)))

    def measured_at(opened: Endpoint) -> tuple[tuple[str, ...], IndexMeasures, list[Arm]]:
        with endpoint(reranker.url, None, RERANKING, remote_allowed=False) as server:
            score = functools.partial(rerank, server, reranker.model, bounds=EVALUATION)
            evaluated = EvaluatedIndex(connect(opened, settings.model), settings.chunking)
            arms = Arms(settings.search_mode, depths, score, built_at)
            return served(server), *measured(
                evaluated, settings, questions, arms, time.perf_counter
            )

    done = measuring(arguments, settings, measured_at)
    if done is None:
        return ExitStatus.FAILED, None
    listed, of_index, found = done
    ruled = [depth_verdict(found, questions)]
    results = {
        "golden_sha256": hashlib.sha256(golden.encode()).hexdigest(),
        "test": TEST,
        "built_at": built_at.isoformat(),
        "mode": settings.search_mode,
        "model": settings.model,
        "chunking": settings.chunking,
        **of_index.model_dump(include={"fingerprint", "costs", "documents", "documents_sha256"}),
        "skipped": skipped,
        "reranker": reranker.model,
        "served": listed,
        "sample": None
        if arguments.sample is None
        else {"questions": arguments.sample, "seed": seed},
        "arms": [arm.model_dump(exclude={"per"}) for arm in found],
        "verdicts": [each.model_dump() for each in ruled],
    }
    return ExitStatus.OK, DepthsEvaluated(
        arms=found,
        verdicts=ruled,
        mode=settings.search_mode,
        left_out=len(not_held),
        skipped=skipped,
        results=kept(settings, built_at, "-rerank", results),
    )


def run(
    arguments: argparse.Namespace, loaded: Loaded
) -> tuple[ExitStatus, IndexesEvaluated | DepthsEvaluated | None]:
    """Run ``eval``, by depth with --depth; exit 1 on a failure, 2 for a refused golden file."""
    return (of_depths if arguments.depth else of_indexes)(arguments, loaded)


def text(result: IndexesEvaluated | DepthsEvaluated, detail: Detail) -> str:
    """Write the tables measured, the default rules' verdicts, the questions skipped, the file."""
    closing = [line for each in result.verdicts for line in each.lines()]
    closing += [*skipping(result.skipped), f"Results: {result.results}", ""]
    if isinstance(result, IndexesEvaluated):
        aligned = result.indexes[0].aligned
        said = f"Section@10 reads the questions whose expected document every arm found: {aligned}."
        tables = table(result.indexes, detail) + ("\n" if detail == "detailed" else "")
        return tables + "\n".join([said, *closing])
    plain = result.arms[0]
    lines = [f"## Reranking, {result.mode} mode", "", DEPTH_HEADER, DEPTH_DIVIDER]
    for arm, group in itertools.product(result.arms, grouped(plain.groups, detail)):
        each, asked = arm.groups[group], arm.asked[group]
        section, evidence = shown(each.section), shown(asked.evidence)
        tokens = "n/a" if arm.tokens is None else f"{arm.tokens:,}"
        median_s, tail_s = arm.times
        lines.append(
            f"| {arm.name} | {group} | {each.recall:.3f} | {each.reciprocal_rank:.3f} |"
            f" {each.ndcg:.3f} | {each.success:.3f} | {section} | {asked.found:.3f} | {evidence} |"
            f" {tokens} | {median_s * 1000:.0f} ms | {tail_s * 1000:.0f} ms |"
        )
    recall = ", ".join(f"@{size} {share:.3f}" for size, share in plain.recall.items())
    lines += ["", f"Recall of the order not reranked: {recall}", ""]
    if failed := ", ".join(
        f"{arm.failed} at depth {arm.name}" for arm in result.arms if arm.failed
    ):
        lines.append(f"Questions not reranked, their reranking having failed: {failed}.")
    return "\n".join([*lines, *leaving(result.left_out), *closing])
