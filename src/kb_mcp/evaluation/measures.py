"""Measures, pure: how a ranking, ask's answer or an agent's answer serves golden questions."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from statistics import fmean
from typing import TYPE_CHECKING, Literal, get_args

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, computed_field

from kb_mcp.config.settings import SearchMode
from kb_mcp.evaluation.golden import holds
from kb_mcp.kernel.names import BAR_DEPTHS, BOUND_S, CHARACTERS_PER_TOKEN, CHUNKINGS
from kb_mcp.kernel.records import Record

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from kb_mcp.evaluation.golden import Question
    from kb_mcp.kernel.names import Detail

# Measures look at the first CUTOFF documents of a ranking.
CUTOFF = 10
# Relevance of a document that answers a question, and of one that helps.
EXPECTED, PARTIAL = 2, 1
SAMPLES = 10_000
SEED = 11
# The level of an adjusted p-value; within how much of the best mean a default rule keeps
# the cheapest challenger that qualifies.
ALPHA = 0.05
MARGIN = 0.01
# The arm not reranked, the control of the reranking depth, as a verdict names it.
NOT_RERANKED = "none"
# The search modes, the cheapest first.
MODES: tuple[SearchMode, ...] = get_args(SearchMode.__value__)
# An agent's answer: its longest text and ref, and its most sources and quotes.
LONGEST_ANSWER = 4_000
LONGEST_REF = 300
MOST = 10
# Resamples of the bootstrap interval of a difference, and its coverage.
RESAMPLES = 10_000
COVERAGE = 0.95
STRICT = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)
HEADER = (
    "| Mode | Group | Recall@10 | MRR@10 | nDCG@10 | Success@1 | Section@10 | Tokens |"
    " Query, median | Query, 95th |"
)
# The line under the header, one cell per column.
DIVIDER = "|---|---|---|---|---|---|---|---|---|---|"
ASK_HEADER = "| Mode | Group | Found@ask | Evidence@ask | Tokens | E/kT | Ask, median | Ask, 95th |"
ASK_DIVIDER = "|---|---|---|---|---|---|---|---|"
DEPTH_HEADER = (
    "| Depth | Group | Recall@10 | MRR@10 | nDCG@10 | Success@1 | Section@10 | Found@ask"
    " | Evidence@ask | Tokens | Search, median | Search, 95th |"
)
DEPTH_DIVIDER = "|---|---|---|---|---|---|---|---|---|---|---|---|"


class Measures(Record):
    """How one ranking answers one question, or many on average."""

    recall: float  # share of the expected documents in the first CUTOFF
    reciprocal_rank: float  # of the first expected document within CUTOFF, else 0
    ndcg: float  # expected and partial documents, by their relevance, within CUTOFF
    success: float  # 1 when the first document is expected
    # Of the expected documents with evidence found within CUTOFF, the share whose shown
    # section holds the evidence; None when there is none such.
    section: float | None = None
    tokens: float = 0  # of search's first answer, as served

    @classmethod
    def mean(cls, many: Sequence[Measures]) -> Measures:
        """Average measures over questions; Section@10 over those that have one."""
        sections = [each.section for each in many if each.section is not None]
        return cls(
            recall=fmean(each.recall for each in many),
            reciprocal_rank=fmean(each.reciprocal_rank for each in many),
            ndcg=fmean(each.ndcg for each in many),
            success=fmean(each.success for each in many),
            section=fmean(sections) if sections else None,
            tokens=fmean(each.tokens for each in many),
        )


class Quoted(Record):
    """How ask's first answer serves one question, or many on average."""

    found: float  # Found@ask: the share of the expected documents among its passages
    # Evidence@ask: of the expected documents with evidence, the share whose evidence
    # their passage holds; None when none has evidence.
    evidence: float | None
    tokens: float = 0  # of ask's first answer, as served
    per_kilotoken: float | None = None  # E/kT: evidence held per thousand tokens

    @classmethod
    def mean(cls, many: Sequence[Quoted]) -> Quoted:
        """Average over questions; Evidence@ask, and E/kT as a ratio of sums, over those it has."""
        held = [each for each in many if each.evidence is not None]
        spent = sum(each.tokens for each in held) / 1000
        return cls(
            found=fmean(each.found for each in many),
            evidence=fmean(each.evidence for each in held) if held else None,
            tokens=fmean(each.tokens for each in many),
            per_kilotoken=sum(each.evidence for each in held) / spent if spent else None,
        )


class DefaultRule(Record):
    """The rule that keeps a setting's value unless a challenger qualifies on the same questions."""

    name: str  # the decision, as a verdict says it
    values: tuple[str, ...]  # cheapest first, when what it spends is time
    decides: Literal["MRR@10", "Evidence@ask"]
    guards: Mapping[str, float]  # the most MRR@10 that each group may lose, "all" of them
    spends: Literal["tokens", "ms"]
    bound: float | None  # None exactly without values

    @property
    def gains(self) -> bool:
        """Whether a challenger must gain on ``decides``: exactly when the rule names values."""
        return bool(self.values)


class Verdict(Record):
    """What a default rule gave on the arms run: the value kept, or why there is none."""

    rule: str  # its name
    fixed: Mapping[str, str]  # the settings that the arms share, such as the model
    control: str
    kept: str | None  # None: no verdict
    reason: str | None = None  # why there is no verdict
    untested: tuple[str, ...] = ()  # the family's values not run, which cannot qualify
    means: Mapping[str, float] = Field(default_factory=dict)  # on decides, to three decimals
    adjusted: Mapping[str, float] = Field(default_factory=dict)  # times the family's size
    losses: Mapping[str, Mapping[str, float]] = Field(default_factory=dict)  # by group
    spent: Mapping[str, int] = Field(default_factory=dict)  # as the bound reads it
    failed: Mapping[str, tuple[str, ...]] = Field(default_factory=dict)

    def lines(self) -> list[str]:
        """Say the verdict, then each challenger's clauses, then the values not run."""
        rule = RULES[self.rule]
        if self.kept is None:
            said = f"no verdict, since {self.reason}"
        elif self.kept == self.control:
            said = f"{self.kept} stays"
        else:
            said = f"{self.kept}, in place of {self.control}"
        held = f" for {', '.join(self.fixed.values())}" if self.fixed else ""
        lines = [f"{rule.name.capitalize()}{held}, by the default rule: {said}."]
        for name, failed in self.failed.items():
            losses = ", ".join(
                f"{group} {self.losses[name][group]:.3f}"
                if group in self.losses[name]
                else f"{group} n/a"
                for group in rule.guards
            )
            gains, holds, within = (
                "no" if clause in failed else "yes" for clause in ("gain", "guards", "bound")
            )
            tested = ""
            if rule.gains:
                tested = f", adjusted p = {self.adjusted[name]:.4f}, gains {gains}"
            if rule.bound is None:
                spent = (
                    f"95th percentile {self.spent[name]:,} ms against"
                    f" {self.spent[self.control]:,} ms, cheaper {within}"
                )
            elif rule.spends == "tokens":
                most = rule.bound * self.spent[self.control]
                spent = (
                    f"{self.spent[name]:,} tokens embedded, at most {most:,.0f}, within {within}"
                )
            else:
                spent = (
                    f"95th percentile {self.spent[name]:,} ms, at most {rule.bound:,.0f} ms,"
                    f" within {within}"
                )
            lines.append(
                f"  {name}: {rule.decides} {self.means[name]:.3f} against"
                f" {self.means[self.control]:.3f}{tested};"
                f" MRR@10 lost: {losses}, holds {holds}; {spent}"
            )
        if self.untested:
            lines.append(f"  {', '.join(self.untested)}: not run, so cannot qualify")
        return lines


# The default rules, by name. A guard of 0.05 is about one standard error of a group's
# mean difference at some 32 questions: one of 0.02 would refuse a harmless challenger
# about one time in three. The embedding model's asks no gain: a leaderboard chooses the
# candidates, and the golden questions check that one loses little and searches faster.
RULES = {
    rule.name: rule
    for rule in (
        DefaultRule(
            name="search mode",
            values=MODES,
            decides="MRR@10",
            guards={"identifier": 0.05, "keyword": 0.05},
            spends="ms",
            bound=500,
        ),
        DefaultRule(
            name="chunking",
            values=CHUNKINGS,
            decides="Evidence@ask",
            guards={"all": 0.02, "identifier": 0.05, "keyword": 0.05, "paraphrase": 0.05},
            spends="tokens",
            bound=3,
        ),
        DefaultRule(
            name="reranking depth",
            values=(NOT_RERANKED, *(str(depth) for depth in BAR_DEPTHS)),
            decides="MRR@10",
            guards={"identifier": 0.05, "keyword": 0.05},
            spends="ms",
            bound=BOUND_S * 1000,
        ),
        DefaultRule(
            name="embedding model",
            values=(),
            decides="MRR@10",
            guards={"all": 0.03, "identifier": 0.05, "keyword": 0.05, "paraphrase": 0.05},
            spends="ms",
            bound=None,
        ),
    )
}


def measure(
    ranked: Sequence[str],
    question: Question,
    shown: Mapping[str, str] | None = None,
    tokens: int = 0,
) -> Measures:
    """Measure one ranking against one question: ``shown``, each document's section shown."""
    top = list(ranked[:CUTOFF])
    expected = set(question.expected)
    gains = dict.fromkeys(question.partial, PARTIAL) | dict.fromkeys(expected, EXPECTED)
    first = next((rank for rank, path in enumerate(top, 1) if path in expected), None)
    found = sum(gains.get(path, 0) / math.log2(rank + 1) for rank, path in enumerate(top, 1))
    ideal = sorted(gains.values(), reverse=True)[:CUTOFF]
    best = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(ideal, 1))
    texts = shown or {}
    held = [
        holds(texts.get(path, ""), question.evidence[path])
        for path in top
        if path in expected and path in question.evidence
    ]
    return Measures(
        recall=len(expected.intersection(top)) / len(expected),
        reciprocal_rank=0.0 if first is None else 1 / first,
        ndcg=found / best,
        success=1.0 if top[:1] and top[0] in expected else 0.0,
        section=fmean(held) if held else None,
        tokens=tokens,
    )


def quoting(passages: Sequence[tuple[str, str]], question: Question, tokens: int = 0) -> Quoted:
    """Measure the passages of ask's first answer, each a path and its text, for a question."""
    texts = dict(passages)
    held = [
        holds(texts.get(path, ""), phrase)
        for path, phrase in question.evidence.items()
        if path in question.expected
    ]
    found = sum(path in texts for path in question.expected) / len(question.expected)
    return Quoted.mean([Quoted(found=found, evidence=fmean(held) if held else None, tokens=tokens)])


def verdict(
    rule: DefaultRule,
    control: str,
    arms: Mapping[str, tuple[Sequence[float], Mapping[str, float], int]],
    fixed: Mapping[str, str],
) -> Verdict:
    """Apply a default rule to the arms run, each named by its value, against the control.

    Each arm gives its measure on ``decides`` by question, its MRR@10 by group, and what it
    spends; values compare as reported, and a group that the golden file lacks holds.
    """
    family = [value for value in rule.values or arms if value != control]
    run = [value for value in family if value in arms]
    untested = tuple(value for value in family if value not in arms)
    if control not in arms:
        reason = f"its control, {control}, was not run"
    elif not run:
        reason = "no challenger of its family was run"
    elif not arms[control][0]:
        reason = f"no golden question has a measure of {rule.decides}"
    else:
        reason = None
    if reason:
        return Verdict(
            rule=rule.name,
            fixed=fixed,
            control=control,
            kept=None,
            reason=reason,
            untested=untested,
        )
    scores = {name: arms[name][0] for name in (control, *run)}
    groups = {name: arms[name][1] for name in (control, *run)}
    spent = {name: arms[name][2] for name in (control, *run)}
    means = {name: round(fmean(each), 3) for name, each in scores.items()}
    adjusted: dict[str, float] = {}
    if rule.gains:
        adjusted = {
            name: min(1.0, len(family) * paired_test(scores[control], scores[name])) for name in run
        }
    losses = {
        name: {
            group: round(round(groups[control][group], 3) - round(groups[name][group], 3), 3)
            for group in rule.guards
            if group in groups[control]
        }
        for name in run
    }
    most = spent[control] - 1  # without a bound: less than the control, in whole units
    if rule.bound is not None:
        most = rule.bound * (spent[control] if rule.spends == "tokens" else 1)
    failed = {
        name: tuple(
            clause
            for clause, holds in (
                (
                    "gain",
                    not rule.gains
                    or (means[name] > means[control] and round(adjusted[name], 4) < ALPHA),
                ),
                ("guards", all(loss <= rule.guards[group] for group, loss in losses[name].items())),
                ("bound", spent[name] <= most),
            )
            if not holds
        )
        for name in run
    }
    qualified = [name for name in run if not failed[name]]
    best = max((means[name] for name in qualified), default=0.0)
    close = [name for name in qualified if round(best - means[name], 3) <= MARGIN]
    if rule.values:  # the fewest tokens, or the first of the values
        cheaper = spent.__getitem__ if rule.spends == "tokens" else rule.values.index
        kept = min(close, key=cheaper, default=control)
    else:  # the least spent, of equal times the higher mean, then the name
        kept = min(close, key=lambda name: (spent[name], -means[name], name), default=control)
    return Verdict(
        rule=rule.name,
        fixed=fixed,
        control=control,
        kept=kept,
        untested=untested,
        means=means,
        adjusted=adjusted,
        losses=losses,
        spent=spent,
        failed=failed,
    )


def reciprocal_ranks(
    per: Mapping[str, Measures],
    groups: Mapping[str, Measures],
    times: tuple[float, float],
    questions: Sequence[Question],
) -> tuple[list[float], dict[str, float], int]:
    """Give an arm as a rule on MRR@10 reads it: ranks by question, groups, tail in ms."""
    return (
        [per[question.id].reciprocal_rank for question in questions],
        {group: each.reciprocal_rank for group, each in groups.items()},
        round(times[1] * 1000),
    )


def paired_test(before: Sequence[float], after: Sequence[float], seed: int = SEED) -> float:
    """Give the two-sided p-value of a paired randomisation test of SAMPLES seeded sign flips."""
    differences = [b - a for a, b in zip(before, after, strict=True)]
    observed = abs(fmean(differences)) if differences else 0.0
    if observed == 0.0:
        return 1.0
    signs = np.random.default_rng(seed).choice((-1.0, 1.0), size=(SAMPLES, len(differences)))
    flipped = np.abs((signs * np.array(differences)).mean(axis=1))
    beyond = int((flipped >= observed * (1 - 1e-12)).sum())
    return (beyond + 1) / (SAMPLES + 1)


def percentile(values: Sequence[float], share: float) -> float:
    """Give the nearest-rank percentile: the smallest value that ``share`` of them reach."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def holm(pvalues: Sequence[float]) -> list[float]:
    """Adjust p-values for testing several hypotheses at once, by Holm's step-down method."""
    order = sorted(range(len(pvalues)), key=lambda index: pvalues[index])
    adjusted = [0.0] * len(pvalues)
    floor = 0.0
    for step, index in enumerate(order):
        floor = max(floor, min(1.0, (len(pvalues) - step) * pvalues[index]))
        adjusted[index] = floor
    return adjusted


def averages[M](
    per: Mapping[str, M], questions: Sequence[Question], mean: Callable[[Sequence[M]], M]
) -> dict[str, M]:
    """Average each question's measures over all of them (under "all") and per group."""
    groups: dict[str, list[M]] = {"all": [per[question.id] for question in questions]}
    for question in questions:
        for group in question.groups:
            groups.setdefault(group, []).append(per[question.id])
    return {group: mean(each) for group, each in groups.items()}


class Quote(BaseModel):
    """A passage that the agent quotes, with the ref of the document it quotes."""

    model_config = STRICT

    ref: str = Field(min_length=1, max_length=LONGEST_REF)
    text: str = Field(min_length=1, max_length=LONGEST_ANSWER)


class AgentAnswer(BaseModel):
    """An agent's answer: whether the base holds it, the answer, its sources and quotes."""

    # Its schema's title, which the prompt gives agents, as before plan 052.
    model_config = STRICT | ConfigDict(title="Answer")

    found: bool
    answer: str = Field(max_length=LONGEST_ANSWER)
    sources: tuple[str, ...] = Field(default=(), max_length=MOST)
    quotes: tuple[Quote, ...] = Field(default=(), max_length=MOST)


class Harness(BaseModel):
    """What the orchestrator says of an agent run, ``invalid`` if it did more than bridge."""

    model_config = STRICT

    status: Literal["returned", "failed", "invalid"]
    model: str | None = Field(default=None, max_length=LONGEST_REF)
    tokens: int | None = Field(default=None, ge=0)


class Graded(Record):
    """How an answer serves its question."""

    found: bool  # the agent said that the base holds the answer
    recall: float | None  # share of the expected documents cited, or quoted; None: not held
    precision: float | None  # of the documents cited, the share expected or helping
    grounded: bool  # every quote is held by the document its ref names, as evidence is
    evidence: bool  # each expected document's evidence is within a quote of it
    declined: bool | None  # of a question not held: not found, after a call answered

    @property
    def success(self) -> bool:
        """Found, every quote grounded, every evidence quoted; not held, declined."""
        if self.declined is not None:
            return self.declined
        return self.found and self.grounded and self.evidence


def grade(
    answer: AgentAnswer,
    question: Question,
    resolve: Callable[[str], str | None],
    body: Callable[[str], str],
    *,
    answered: int,
) -> Graded:
    """Grade an answer, a quote grounded when the ``body`` of the path its ref names holds it.

    ``answered`` counts the run's calls that the server answered: declining takes one.
    """
    held = bool(question.expected)
    quoted = [(resolve(quote.ref), quote.text) for quote in answer.quotes]
    cited = {resolve(ref) for ref in answer.sources} | {path for path, _ in quoted}
    cited.discard(None)
    known = {*question.expected, *question.partial}
    grounded = all(path is not None and holds(body(path), text) for path, text in quoted)
    evidence = all(
        any(path == expected and holds(text, phrase) for path, text in quoted)
        for expected, phrase in question.evidence.items()
    )
    return Graded(
        found=answer.found,
        recall=len(cited & set(question.expected)) / len(question.expected) if held else None,
        precision=len(cited & known) / len(cited) if cited and held else None,
        grounded=grounded,
        evidence=evidence,
        declined=None if held else not answer.found and answered > 0,
    )


class Difference(Record):
    """B's mean less A's on one measure, its seeded bootstrap interval, and its tests."""

    difference: float
    interval: tuple[float, float]
    pvalue: float
    adjusted: float  # by Holm, over the measures compared


class GradeVerdict(Record):
    """Whether ``ask`` stays among the default tools, and each measure's difference."""

    keeps_ask: bool | None  # None: no verdict, no pair of runs to test
    differences: dict[str, Difference]


def interval(differences: Sequence[float]) -> tuple[float, float]:
    """Give the seeded bootstrap interval of a mean difference, at COVERAGE."""
    if not differences:
        return 0.0, 0.0
    values = np.array(differences, dtype=float)
    chosen = np.random.default_rng(SEED).integers(0, len(values), (RESAMPLES, len(values)))
    means = values[chosen].mean(axis=1)
    tail = (1 - COVERAGE) / 2
    return float(np.quantile(means, tail)), float(np.quantile(means, 1 - tail))


def ask_verdict(pairs: Mapping[str, Sequence[tuple[float, float]]]) -> GradeVerdict:
    """Judge surface B, with ``ask``, against A, without, from A's and B's values by measure."""
    if not pairs["success"]:
        return GradeVerdict(keeps_ask=None, differences={})
    pvalues = {
        name: paired_test([a for a, _ in each], [b for _, b in each])
        for name, each in pairs.items()
    }
    adjusted = dict(zip(pvalues, holm(list(pvalues.values())), strict=True))
    differences = {
        name: Difference(
            difference=fmean(b - a for a, b in each) if each else 0.0,
            interval=interval([b - a for a, b in each]),
            pvalue=pvalues[name],
            adjusted=adjusted[name],
        )
        for name, each in pairs.items()
    }
    success = differences["success"]
    return GradeVerdict(
        keeps_ask=not (success.difference < 0 and success.adjusted < ALPHA), differences=differences
    )


# The records of what the commands measure, and their tables.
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
    warned: dict[str, dict[str, bool | None]] = Field(default_factory=dict)  # mode, question

    def warnings(self, modes: Sequence[str]) -> list[str]:
        """Say how often the server warns in each mode that judges, given questions not held."""
        lines = []
        for mode in modes:
            warned, per = self.warned.get(mode, {}), self.per.get(mode, {})
            not_held = [each for name, each in warned.items() if name not in per]
            if not not_held or None in not_held:
                continue
            first = [warned[name] for name, each in per.items() if each.success]
            without = [warned[name] for name, each in per.items() if not each.success]
            lines.append(
                f"Warned, {self.chunking}, {mode}: {sum(first)} of {len(first)} with an expected"
                f" document first, {sum(without)} of {len(without)} without, {sum(not_held)} of"
                f" {len(not_held)} not held"
            )
        return [*lines, ""] if lines else []


class Arm(Record):
    """How one depth served the golden questions; depth 0, the order not reranked."""

    depth: int
    gated: bool  # reranking only the questions whose searches disagree
    reranked: int  # the questions whose texts the arm's scorer scored
    per: dict[str, Measures]  # by question
    groups: dict[str, Measures]
    asked: dict[str, Quoted]  # by group
    ranks: dict[str, list[int | None]]  # each expected document's rank to the tenth
    times: tuple[float, float]  # a search's median and 95th percentile, in seconds
    tokens: int | None  # that the server counted for this arm's requests
    recall: dict[int, float]  # the share of expected documents in the first N, for each depth
    failed: int  # questions whose reranking failed, measured in their order not reranked

    @property
    def name(self) -> str:
        """Name the arm as the table and the verdict do: ``none``, its depth, ``10 gated``."""
        return f"{self.depth}{' gated' * self.gated}" if self.depth else NOT_RERANKED


class IndexesEvaluated(Record):
    """What each evaluated index measured, the default rules' verdicts, and the results file."""

    indexes: list[IndexMeasures]
    verdicts: list[Verdict]
    not_held: list[str]  # the ids of the golden questions that no document answers
    skipped: list[dict[str, str]]  # the golden questions left out, each with its ref and why
    results: Path


class DepthsEvaluated(Record):
    """Each arm measured, the default rule's verdict, the mode, and the results file."""

    arms: list[Arm]
    verdicts: list[Verdict]
    mode: str
    left_out: int = Field(exclude=True)  # the questions not held, which no arm measures
    skipped: list[dict[str, str]]  # the golden questions left out, each with its ref and why
    results: Path


class AgentRunOutcome(Record):
    """An agent run judged: success or failure, no result and why, or pending; its costs."""

    run: str
    question: str
    surface: str
    result: str  # success, failure, no result, pending
    reason: str  # why it failed, or gave no result
    calls: dict[str, int]  # by tool
    handed: int  # estimated tokens handed over
    seconds: int | float  # the int 0 when no call was logged, as the sum of none is
    model: str | None  # as the harness reports it
    model_tokens: int | None
    graded: Graded | None
    prompt_sha256: str


class Results(Record):
    """The agent runs judged, B judged against A, and each outcome counted."""

    model: str
    outcomes: list[AgentRunOutcome]
    verdict: GradeVerdict
    counted: dict[str, int]  # runs by result
    left_out: int  # questions out of the tests, a run of theirs never attempted
    pairs: int  # questions in the tests, both their runs judged
    no_result: dict[str, int]  # by surface, the runs attempted without a result: failures
    declined: dict[str, tuple[int, int]]  # by surface, on questions not held: of how many runs


class RunsPrepared(Record):
    """The runs that ``prepare`` wrote, or would write with --dry-run, and where."""

    runs: int
    directory: Path
    written: bool
    left_out: int = Field(exclude=True)  # the questions not held, by a sample
    skipped: list[dict[str, str]]  # the golden questions left out, each with its ref and why


def table(measured: Sequence[IndexMeasures], detail: Detail = "detailed") -> str:
    """Write each evaluated index's measures as Markdown, lexical search's with the first alone."""
    lines: list[str] = []
    for of_index in measured:
        costs = of_index.costs
        reported = "none" if costs.tokens is None else f"{costs.tokens:,}"
        modes = [mode for mode in of_index.groups if mode != "lexical" or of_index is measured[0]]
        lines += [
            f"## {of_index.model}, {of_index.chunking}",
            "",
            (
                f"Index built in {of_index.seconds:.1f} s, {of_index.embedded} texts embedded for"
                f" it; {costs.chunks:,} chunks of {costs.characters:,} characters, about"
                f" {costs.estimated:,} tokens; tokens reported: {reported}; {costs.bytes:,} bytes."
            ),
            "",
            HEADER,
            DIVIDER,
        ]
        for mode in modes:
            median_s, tail_s = of_index.times[mode]
            for group in grouped(of_index.groups[mode], detail):
                each = of_index.groups[mode][group]
                section = shown(each.section)
                lines.append(
                    f"| {mode} | {group} | {each.recall:.3f} | {each.reciprocal_rank:.3f} |"
                    f" {each.ndcg:.3f} | {each.success:.3f} | {section} | {each.tokens:,.0f} |"
                    f" {median_s * 1000:.0f} ms | {tail_s * 1000:.0f} ms |"
                )
        lines += ["", *of_index.warnings(modes), ASK_HEADER, ASK_DIVIDER]
        for mode in modes:
            median_s, tail_s = of_index.ask_times[mode]
            for group in grouped(of_index.asked_groups[mode], detail):
                each = of_index.asked_groups[mode][group]
                evidence, per_kilotoken = shown(each.evidence), shown(each.per_kilotoken)
                lines.append(
                    f"| {mode} | {group} | {each.found:.3f} | {evidence} | {each.tokens:,.0f} |"
                    f" {per_kilotoken} | {median_s * 1000:.0f} ms | {tail_s * 1000:.0f} ms |"
                )
        lines.append("")
    return "\n".join(lines)


def shown(value: float | None) -> str:
    """Write a measure to three places, or n/a where no question has one."""
    return "n/a" if value is None else f"{value:.3f}"


def grouped(groups: Mapping[str, object], detail: Detail) -> list[str]:
    """Give the groups that a table shows: in detail every one, "all" first, else "all"."""
    return (
        sorted(groups, key=lambda name: (name != "all", name)) if detail == "detailed" else ["all"]
    )
