"""``eval-agents``: prepare runs for agents, bridge their calls, keep their answers, grade.

Each step's run is the one that ``run`` dispatches to by the step parsed. ``call`` and
``answer``, which the agents run, read no settings but where their logs and telemetry
go, and ask nothing; ``call`` writes the tool's answer alone on stdout.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import structlog

from kb_mcp.cli.domain.evaluate_agents import (
    CALL_S,
    CALLS,
    HANDED,
    INPUT,
    OUTPUT,
    PAST,
)
from kb_mcp.evaluation.adapters.mcp_client import ServerError
from kb_mcp.evaluation.app.agents import (
    AgentsError,
    Asking,
    Called,
    Results,
    answer,
    call,
    check_out,
    chosen,
    concluded,
    judged,
    prepare,
    readied,
)
from kb_mcp.evaluation.app.evaluation import GoldenError, read_golden_file, skipping
from kb_mcp.kernel.names import TOOLS, ExitStatus, loopback
from kb_mcp.kernel.records import Record
from kb_mcp.mcp.app.tools import Library, UnanswerableError
from kb_mcp.mirror import markdown
from kb_mcp.observability.progress import task
from kb_mcp.search.adapters.sqlite_index import SqliteIndex

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

    from kb_mcp.config.settings import Loaded
    from kb_mcp.evaluation.domain.grading import AgentAnswer
    from kb_mcp.kernel.names import Detail

# The command line that reaches this program, from the agents and for the server.
MODULE_COMMAND = (sys.executable, "-m", "kb_mcp")


class RunsPrepared(Record):
    """The runs that ``prepare`` wrote, or would write with --dry-run, and where."""

    runs: int
    directory: Path
    written: bool
    skipped: list[dict[str, str]]  # the golden questions left out, each with its ref and why


def prepared(
    arguments: argparse.Namespace, loaded: Loaded
) -> tuple[ExitStatus, RunsPrepared | None]:
    """Write the runs' directory; exit 2 for a refused golden file, sample or directory.

    Exit 1 when a surface's server lists nothing.
    """
    settings, home = loaded.settings, Path.home().resolve()
    try:
        index = Library(SqliteIndex(settings.index), settings.docs)
        golden, questions, skipped = read_golden_file(arguments.golden, index.resolve)
        asked = chosen(questions, arguments.sample, arguments.seed)
        check_out(arguments.out, home)
    except (GoldenError, OSError, AgentsError) as error:
        structlog.get_logger().error("eval.agent.refused", reason=str(error))
        return ExitStatus.REFUSED, None
    if arguments.dry_run:
        return ExitStatus.OK, RunsPrepared(
            runs=2 * len(asked), directory=arguments.out, written=False, skipped=skipped
        )
    # The server reads the settings as this run did: the same file, the same variables,
    # and the data directory given here, if one was.
    given = ("--data-dir", str(settings.data_dir)) if arguments.data_dir else ()
    config = arguments.config.expanduser().absolute()
    asking = Asking(
        model=arguments.model,
        golden_sha256=hashlib.sha256(golden.encode()).hexdigest(),
        program=(*MODULE_COMMAND, "eval-agents"),
        server=(
            *MODULE_COMMAND,
            "serve",
            "--config",
            str(config),
            *given,
        ),
        remote_embeddings=settings.search_mode != "lexical"
        and not loopback(settings.embedding_url),
        calls=CALLS,
        call_s=CALL_S,
        home=home,
    )
    try:
        runs = prepare(asked, arguments.out, asking, TOOLS)
    except AgentsError as error:
        structlog.get_logger().error("eval.agent.refused", reason=str(error))
        return ExitStatus.REFUSED, None
    except (TimeoutError, ServerError) as error:
        reason = (
            f"a surface's server listed nothing: {error}; check the server with kb-mcp doctor,"
            " then that kb-mcp serve starts"
        )
        structlog.get_logger().error("eval.agent.not_prepared", reason=reason)
        return ExitStatus.FAILED, None
    return ExitStatus.OK, RunsPrepared(
        runs=len(runs.runs), directory=arguments.out, written=True, skipped=skipped
    )


def bridged(arguments: argparse.Namespace, _loaded: Loaded) -> tuple[ExitStatus, Called | None]:
    """Make one call of a run; exit 2 for a refused call, 1 when the server did not answer."""
    try:
        done = call(
            arguments.directory,
            arguments.run,
            arguments.tool,
            arguments.arguments,
            consented=arguments.allow_remote_embeddings,
        )
    except AgentsError as error:
        structlog.get_logger().error("eval.agent.refused", reason=str(error))
        return ExitStatus.REFUSED, None
    failed = done.status in {"timeout", "failed"}
    return ExitStatus.FAILED if failed else ExitStatus.OK, done


def answered(
    arguments: argparse.Namespace, _loaded: Loaded
) -> tuple[ExitStatus, AgentAnswer | None]:
    """Keep a run's answer; exit 2 when it is refused, or one is kept already."""
    try:
        kept = answer(arguments.directory, arguments.run, arguments.answer)
    except AgentsError as error:
        structlog.get_logger().error("eval.agent.refused", reason=str(error))
        return ExitStatus.REFUSED, None
    return ExitStatus.OK, kept


def graded(arguments: argparse.Namespace, loaded: Loaded) -> tuple[ExitStatus, Results | None]:
    """Grade the runs and judge ask; exit 2 for a refused file, 1 past twice the estimates.

    Refs resolve as read resolves them, one that names none or several unresolved, and
    quotes are sought in the mirror's bodies. The task ``runs`` reports the runs judged,
    each by its id.
    """
    settings = loaded.settings
    library = Library(SqliteIndex(settings.index), settings.docs)

    def body(path: str) -> str:
        text = (settings.docs / path).read_text(encoding="utf-8", newline="")
        return markdown.load(text, path)[1]

    try:
        runs = readied(arguments.directory)
        with task("runs", len(runs.runs)) as judging:
            outcomes = [
                judged(arguments.directory, run, runs.question(run.question), library.cited, body)
                for run in judging.each(runs.runs, lambda one: one.id)
            ]
    except (AgentsError, UnanswerableError) as error:
        structlog.get_logger().error("eval.agent.refused", reason=str(error))
        return ExitStatus.REFUSED, None
    results = concluded(arguments.directory, runs, outcomes)
    done = [outcome for outcome in outcomes if outcome.result != "pending"]
    handed = sum(outcome.handed for outcome in done)
    spent = sum(outcome.model_tokens or 0 for outcome in done)
    if handed > PAST * HANDED * len(done) or spent > PAST * (INPUT + OUTPUT) * len(done):
        structlog.get_logger().error(
            "eval.agent.past_estimates",
            times=PAST,
            handed=handed,
            model_tokens=spent,
            hint="stop the runs, and set the estimates from these",
        )
        return ExitStatus.FAILED, results
    return ExitStatus.OK, results


STEPS: dict[str, Callable[[argparse.Namespace, Loaded], tuple[ExitStatus, object]]] = {
    "prepare": prepared,
    "call": bridged,
    "answer": answered,
    "grade": graded,
}


def run(arguments: argparse.Namespace, loaded: Loaded) -> tuple[ExitStatus, object]:
    """Run the step parsed."""
    return STEPS[arguments.step](arguments, loaded)


def text(result: object, detail: Detail) -> str:
    """Write a step's result: the runs prepared, a tool's answer alone, an answer kept, a grading.

    A grading gives the runs counted, B against A on each measure, the verdict on ask,
    or why there is none, with the runs without a result that it counts as failures, and
    in detail each run.
    """
    match result:
        case RunsPrepared():
            said = (
                f"{result.runs} runs prepared in {result.directory}: runs.json, prompts/"
                if result.written
                else f"{result.runs} runs would be prepared in {result.directory}"
            )
            return "\n".join([said, *skipping(result.skipped), ""])
        case Results():
            counted = ", ".join(f"{name} {count}" for name, count in result.counted.items())
            verdict = {
                None: "no verdict on ask, since no question is in the tests",
                True: "ask stays among the default tools",
                False: "ask leaves the default tools: B's success is lower",
            }[result.verdict.keeps_ask]
            failures = ", ".join(f"{side} {count}" for side, count in result.no_result.items())
            lines = [
                (
                    f"runs: {counted or 'none'}; questions in the tests: {result.pairs}; left"
                    f" out, a run never attempted: {result.left_out}"
                ),
                *(
                    f"{name}, B with ask against A without: {each.difference:+.3f}"
                    f" [{each.interval[0]:+.3f}, {each.interval[1]:+.3f}], p = {each.pvalue:.4f},"
                    f" adjusted (Holm) {each.adjusted:.4f}"
                    for name, each in result.verdict.differences.items()
                ),
                f"{verdict}; runs without a result, counted as failures: {failures}",
            ]
            lines += [
                f"{each.run} {each.question} {each.surface}: {each.result}"
                f"{f' ({each.reason})' if each.reason else ''}; calls: {made or 'none'};"
                f" {each.handed:,} tokens handed over; {each.seconds:.1f} s"
                for each in result.outcomes
                if detail == "detailed"
                for made in [", ".join(f"{tool} {count}" for tool, count in each.calls.items())]
            ]
            return "\n".join([*lines, ""])
        case Called():
            return f"{result.text}\n"
        case _:
            return "the answer is kept\n"
