"""The evaluation's declarations, which ``evaluation.rankings`` and ``evaluation.agents`` run.

``eval-agents``' output options come before its step: ``eval-agents --format json grade DIR``.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

from argcomplete.completers import DirectoriesCompleter, FilesCompleter

from kb_mcp import evaluation
from kb_mcp.cli.domain.command import Command
from kb_mcp.cli.options._common import (
    add_embedding_options,
    add_output_options,
    add_settings_options,
    add_yes_option,
    endpoint_by_meaning,
    endpoint_elsewhere,
    model_name,
)
from kb_mcp.kernel.names import BAR_DEPTHS, CHUNKINGS, DEPTHS

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from kb_mcp.sources.declaration import Source

RANKINGS, AGENTS = "kb_mcp.evaluation.rankings", "kb_mcp.evaluation.agents"
# The settings that eval reads: the reranker's, with --depth alone.
EVALUATED = ("data_dir", "model", "search_mode", "chunking", "embedding_url", "embedding_api_key")
RERANKER = ("rerank.url", "rerank.model")


def positive(value: str) -> int:
    """Read a count of one or more."""
    if not value.isdigit() or int(value) < 1:
        message = "a count of one or more"
        raise argparse.ArgumentTypeError(message)
    return int(value)


def depth(value: str) -> int:
    """Read --depth: documents reranked, within the depths that a reranking may have."""
    if not value.isdecimal() or int(value) not in DEPTHS:
        message = f"a whole number from {DEPTHS.start} to {DEPTHS[-1]}"
        raise argparse.ArgumentTypeError(message)
    return int(value)


def unapplied(arguments: argparse.Namespace, _settings: Mapping[str, object]) -> dict[str, str]:
    """Say what eval leaves: the model that one --model replaces; without --depth, the reranker."""
    named = {"model": "replaced by --model"} if len(set(arguments.model or ())) == 1 else {}
    return named | ({} if arguments.depth else dict.fromkeys(RERANKER, "read only with --depth"))


def unsampled(arguments: argparse.Namespace) -> str | None:
    """Refuse --seed without --sample, which alone reads it."""
    unread = arguments.seed is not None and not arguments.sample
    return "--seed: read only with --sample; add --sample N, or drop --seed" if unread else None


def refused(arguments: argparse.Namespace, settings: Mapping[str, object]) -> str | None:
    """Refuse --depth with --model or --chunking, or an option unread; else the endpoint."""
    if arguments.depth and (arguments.model or arguments.chunking):
        flag = "--model" if arguments.model else "--chunking"
        return (
            f"{flag}: not with --depth, which measures on the setting's model and chunking; drop"
            f" {flag}, or set {flag[2:]} in the settings file, or KB_MCP_{flag[2:].upper()}"
        )
    if not arguments.depth and (arguments.sample or arguments.seed is not None):
        flag = "--sample" if arguments.sample else "--seed"
        return f"{flag}: read only with --depth; add --depth, or drop {flag}"
    return unsampled(arguments) or endpoint_elsewhere(arguments, settings)


def golden_options(
    parser: argparse.ArgumentParser, *, output: bool = True
) -> tuple[tuple[argparse.Action, ...], dict[str, str]]:
    """Add the options of a run that measures golden questions, and their file; give them."""
    actions, flags = add_settings_options(parser)
    if output:
        add_output_options(parser)
    add_yes_option(parser)
    remote = add_embedding_options(parser)
    golden = parser.add_argument("golden", type=Path, help="a YAML file of golden questions")
    golden.completer = FilesCompleter(["yaml", "yml"])
    return (*actions, remote, golden), flags


def sampling(parser: argparse.ArgumentParser) -> tuple[argparse.Action, argparse.Action]:
    """Add --sample and --seed, which choose the golden questions measured."""
    return (
        parser.add_argument(
            "--sample", type=positive, help="this many questions, chosen by the seed; else all"
        ),
        parser.add_argument("--seed", type=int, help="the sample's seed"),
    )


def reranked(arguments: argparse.Namespace, settings: Mapping[str, object]) -> tuple[str, ...]:
    """Say what ``eval --depth`` measures and what it asks of the reranking server."""
    if not arguments.depth:
        return ()
    depths = sorted(set(arguments.depth))
    gated = evaluation.GATED * (evaluation.GATED in depths and settings["search_mode"] == "hybrid")
    measures = (
        f"reranking: depths {', '.join(map(str, depths))}, in the {settings['search_mode']} mode,"
        f" by {settings['rerank.model']} at {settings['rerank.url']}"
    )
    costs = (
        f"each question: a search not reranked, then at most {sum(depths) + gated} texts scored;"
        f" the default rule weighs those of depths {', '.join(map(str, BAR_DEPTHS))} that run"
    )
    return measures, costs


def prepared(arguments: argparse.Namespace, _settings: Mapping[str, object]) -> tuple[str, ...]:
    """Say the runs ``prepare`` writes, their bound and estimated costs; with --sample, totals."""
    calls, handed = evaluation.CALLS, evaluation.HANDED
    given, taken = evaluation.INPUT, evaluation.OUTPUT
    said = (
        (
            "runs: two per question, each on one surface, A without ask and B with, for"
            f" subagents of the model {arguments.model}"
        ),
        f"bound: {calls} calls of {evaluation.CALL_S} s at most per run",
        (
            f"estimated per run: {evaluation.ESTIMATED_CALLS} calls handing over {handed:,}"
            f" tokens at most; model tokens {given:,} in, {taken:,} out"
        ),
    )
    if not arguments.sample:
        return said
    runs = len(evaluation.SURFACES) * arguments.sample
    return (
        *said,
        (
            f"in all: {runs} runs, {calls * runs:,} calls at most; estimated {handed * runs:,}"
            f" tokens handed over, model tokens {given * runs:,} in, {taken * runs:,} out"
        ),
    )


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    _sources: Sequence[Source],
) -> None:
    """Add ``eval`` and ``eval-agents`` with its four steps to the command."""
    parser = subparsers.add_parser(
        "eval",
        help="measure search and ask on golden questions, by mode, model and chunking, or depth",
        epilog=(
            "With --format json: indexes, each model's and chunking's measures of search and ask"
            " by mode and group, with its ranks, times, costs and warnings, and the documents that"
            " it indexed, by source and type, and their digest; not_held, the ids of the questions"
            " without an answer; verdicts, the default rules' verdicts, the search mode's for each"
            " model and chunking, then the chunking's for each model, then the embedding model's"
            " for each chunking of two models or more, each arm a model in a mode; with --depth,"
            " arms in place of indexes, each depth's measures of search and ask by group, with its"
            " ranks, times, tokens and Recall@N, and the questions whose reranking failed,"
            " measured in their order not reranked, depth 0 that order, and verdicts, the default"
            " rule's on the reranking depth; skipped, the golden questions left out, each with its"
            " ref and why; results, the file that keeps them."
        ),
    )
    actions, flags = golden_options(parser)
    models = parser.add_argument(
        "--model",
        action="append",
        type=model_name,
        help="a model to evaluate, as the endpoint names it; by default, the setting",
    )
    chunkings = parser.add_argument(
        "--chunking",
        action="append",
        choices=CHUNKINGS,
        help="a chunking to evaluate; by default, every one",
    )
    depths = parser.add_argument(
        "--depth",
        action="append",
        type=depth,
        help=(
            "documents reranked, as one arm, on the setting's model and chunking, in place of"
            f" the indexes; the default rule weighs {', '.join(map(str, BAR_DEPTHS))}"
        ),
    )
    parser.set_defaults(
        command=Command(
            "eval",
            RANKINGS,
            reads=(*EVALUATED, *RERANKER),
            flags=flags,
            actions=(*actions, models, chunkings, depths, *sampling(parser)),
            writes=True,
            unapplied=unapplied,
            described=reranked,
            refused=refused,
            files=("golden",),
        )
    )

    parser = subparsers.add_parser(
        "eval-agents",
        help="evaluate ask through agents: prepare their runs, bridge their calls, grade",
        epilog=(
            "Its options of output come before the step. With --format json: prepare, the"
            " runs written and the golden questions skipped; call, the answer; answer, the"
            " answer kept; grade, each run's outcome, the verdict on ask and the runs counted."
        ),
    )
    add_output_options(parser)
    # The steps' own declarations replace this one, which says that some write.
    parser.set_defaults(command=Command("eval-agents", AGENTS, writes=True))
    steps = parser.add_subparsers(required=True, metavar="step")

    prepare = steps.add_parser("prepare", help="write each run's prompt, and runs.json")
    actions, flags = golden_options(prepare, output=False)
    out = prepare.add_argument(
        "--out", type=Path, required=True, help="the runs' directory, new or empty"
    )
    out.completer = DirectoriesCompleter()
    model = prepare.add_argument(
        "--model", choices=evaluation.MODELS, required=True, help="the agents' model, by its alias"
    )
    sampled = sampling(prepare)
    prepare.add_argument(
        "--dry-run", action="store_true", help="say what would be prepared, and write nothing"
    )
    prepare.set_defaults(
        step="prepare",
        command=Command(
            "eval-agents prepare",
            AGENTS,
            reads=("data_dir", "search_mode", "embedding_url"),
            flags=flags,
            actions=(*actions, out, model, *sampled),
            writes=True,
            dry_run=True,
            described=prepared,
            refused=lambda given, values: unsampled(given) or endpoint_by_meaning(given, values),
            files=("golden",),
        ),
    )

    # call and answer read no setting but where their own logs and telemetry go; the
    # server that call starts reads the settings that prepare named.
    call = steps.add_parser("call", help="call a tool for a run, and print its answer")
    actions, flags = add_settings_options(call)
    remote = add_embedding_options(call)
    call.add_argument("directory", type=Path, help="the runs' directory")
    call.add_argument("run", help="the run's id")
    call.add_argument("tool", help="the tool's name")
    call.add_argument("arguments", help="the tool's arguments, as one JSON object")
    call.set_defaults(
        step="call",
        command=Command(
            "eval-agents call",
            AGENTS,
            flags=flags,
            actions=(*actions, remote),
            unlogged=("arguments",),
        ),
    )

    answer = steps.add_parser("answer", help="keep a run's answer, once")
    actions, flags = add_settings_options(answer)
    answer.add_argument("directory", type=Path, help="the runs' directory")
    answer.add_argument("run", help="the run's id")
    answer.add_argument("answer", help="the answer, as one JSON object")
    answer.set_defaults(
        step="answer",
        command=Command(
            "eval-agents answer", AGENTS, flags=flags, actions=actions, unlogged=("answer",)
        ),
    )

    grade = steps.add_parser("grade", help="grade the runs, and judge ask; keep the results")
    actions, flags = add_settings_options(grade)
    add_yes_option(grade)
    directory = grade.add_argument("directory", type=Path, help="the runs' directory")
    grade.set_defaults(
        step="grade",
        command=Command(
            "eval-agents grade",
            AGENTS,
            reads=("data_dir",),
            flags=flags,
            actions=(*actions, directory),
            writes=True,
        ),
    )
