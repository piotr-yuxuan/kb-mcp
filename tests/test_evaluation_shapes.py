"""The shapes of what the evaluation prints and writes, held at parity (082, D4).

Each command runs through ``main`` on the tests' fakes. What it prints with ``--format
json``, and each format that it stores, is read as the paths of its values, each with
their types; a dict whose keys are data, such as modes, groups, question ids or models,
has its keys written as a placeholder. The fixture is a snapshot of the formats at parity,
checked against the data layout by eye: run with KB_MCP_WRITE_SHAPES=1 to write it.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from kb_mcp.cli.main import main
from kb_mcp.kernel.names import ExitStatus
from tests.endpoint import Reranks, serving
from tests.test_agents_eval import (
    GOLDEN,
    NONE_FOUND,
    NOT_HELD,
    PROGRAM,
    QUESTIONS,
    VALID,
    World,
    harness,
    runs_of,
    world,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch

__all__ = ["world"]  # the fixture of test_agents_eval, used here

FIXTURE = Path(__file__).parent / "fixtures" / "evaluation-shapes.json"
# Read at import, since each test runs without the variables named KB_MCP_*.
WRITING = os.environ.get("KB_MCP_WRITE_SHAPES") == "1"
# The command that measures reranking depths, named here alone: its shapes are the
# depths', whichever command measures them. Depth 2 is of no rule's family, 10 is.
DEPTHS = ["eval", "--yes", "--depth", "2", "--depth", "10", "--sample", "2"]
TYPES = {str: "str", int: "int", float: "float", bool: "bool", type(None): "null"}
# The dicts whose keys are data, by the path of the dict, and the placeholder of its keys:
# an index's measures, by mode; a default rule's verdict, by value measured; a depth's arm.
MEASURED = {
    "per": "<mode>",
    "per.<mode>": "<question>",
    "groups": "<mode>",
    "groups.<mode>": "<group>",
    "ranks": "<mode>",
    "ranks.<mode>": "<question>",
    "times": "<mode>",
    "ask_times": "<mode>",
    "asked_per": "<mode>",
    "asked_per.<mode>": "<question>",
    "asked_groups": "<mode>",
    "asked_groups.<mode>": "<group>",
    "raw": "<mode>",
    "raw.<mode>": "<question>",
    "warned": "<mode>",
    "warned.<mode>": "<question>",
    "documents": "<source>",
    "documents.<source>": "<type>",
}
VERDICT = {
    "means": "<value>",
    "adjusted": "<value>",
    "losses": "<value>",
    "losses.<value>": "<group>",
    "spent": "<value>",
    "failed": "<value>",
}
ARM = {
    "per": "<question>",
    "groups": "<group>",
    "asked": "<group>",
    "ranks": "<question>",
    "recall": "<depth>",
}
# The evaluated indexes' chunkings and model, in their paths.
INDEXED = {
    "sections": "<chunking>",
    "section-paths": "<chunking>",
    "windows": "<chunking>",
    "tiny": "<model>",
}
GRADED = {
    "outcomes[].calls": "<tool>",
    "counted": "<result>",
    "no_result": "<surface>",
    "declined": "<surface>",
}


def under(prefix: str, keyed: Mapping[str, str]) -> dict[str, str]:
    """Give the paths of ``keyed`` under ``prefix``, as a record nested there has them."""
    return {f"{prefix}.{path}": placeholder for path, placeholder in keyed.items()}


# eval's JSON gives ask's measures by mode, then question; its results file, by group.
EVALUATED = {
    **under("indexes[]", {**MEASURED, "asked": "<mode>", "asked.<mode>": "<question>"}),
    **under("verdicts[]", VERDICT),
}
EVALUATED_KEPT = {
    **under("indexes[]", {**MEASURED, "asked": "<mode>", "asked.<mode>": "<group>"}),
    **under("verdicts[]", VERDICT),
}
DEPTHS_EVALUATED = {**under("arms[]", ARM), **under("verdicts[]", VERDICT)}
DEPTHS_KEPT = {**DEPTHS_EVALUATED, "documents": "<source>", "documents.<source>": "<type>"}


def shapes(value: object, keyed: Mapping[str, str], at: str = "") -> Iterator[tuple[str, str]]:
    """Give each value's path and type; a dict at a path of ``keyed`` has its keys as data.

    An empty dict or list is a value of its own, typed ``dict`` or ``list``.
    """
    match value:
        case dict() if value:
            for key, each in value.items():
                name = keyed.get(at, key)
                yield from shapes(each, keyed, f"{at}.{name}" if at else name)
        case list() if value:
            for each in value:
                yield from shapes(each, keyed, f"{at}[]")
        case dict() | list():
            yield at, type(value).__name__
        case _:
            yield at, TYPES[type(value)]


def typed(documents: Iterable[object], keyed: Mapping[str, str] | None = None) -> list[str]:
    """Write each path of the documents with the types of its values: ``path: type | type``."""
    types: dict[str, set[str]] = {}
    for document in documents:
        for path, kind in shapes(document, keyed or {}):
            types.setdefault(path, set()).add(kind)
    return [f"{path}: {' | '.join(sorted(kinds))}" for path, kinds in sorted(types.items())]


def printed(capsys: CaptureFixture[str], command: list[str]) -> object:
    """Run a command that prints JSON, and give what it printed."""
    capsys.readouterr()
    assert main(command) == 0
    return json.loads(capsys.readouterr().out)


def listed(folder: Path, names: Mapping[str, str]) -> list[str]:
    """List what a folder holds, each name of ``names`` in its paths written as its placeholder.

    So is a run's start, as the results files are named.
    """
    found = set()
    for path in folder.rglob("*"):
        relative = re.sub(r"\d{8}T\d{6}Z", "<stamp>", path.relative_to(folder).as_posix())
        for name, placeholder in names.items():
            relative = re.sub(rf"(?<![\w-]){re.escape(name)}(?![\w-])", placeholder, relative)
        found.add(relative)
    return sorted(found)


def test_the_shapes_of_what_the_evaluation_prints_and_writes(
    world: World, capsys: CaptureFixture[str], monkeypatch: MonkeyPatch
) -> None:
    """D4: every key path and value type of the commands' JSON and stored formats, as fixed.

    eval on two chunkings, one rule without a verdict, a question skipped, one not held; the
    reranking depths on a sample; and eval-agents' runs on one question, a call and an
    answer on each surface, one answer refused first, and on one not held, which A declines,
    naming what it read, and B answers, then graded. The harness files are the orchestrator's.
    """
    golden = world.root / "stale.yaml"
    stale = {"id": "q5", "question": "Where is the lost page?", "expected": ["9999"]}
    golden.write_text(json.dumps([*json.loads(GOLDEN), stale, NOT_HELD]), encoding="utf-8")
    # Without windows, the setting's, the chunking's rule gives no verdict, and says why.
    chunkings = ["--chunking", "sections", "--chunking", "section-paths", "--format", "json"]
    evaluated = printed(capsys, ["eval", "--yes", str(golden), *chunkings])
    with serving(Reranks()) as rerank_url:
        monkeypatch.setenv("KB_MCP_RERANK__URL", rerank_url)
        depths = printed(capsys, [*DEPTHS, str(golden), "--format", "json"])
    results = world.data / "eval" / "results"
    [depths_kept] = results.glob("*-rerank.json")
    [kept] = [path for path in results.glob("*.json") if path != depths_kept]
    found = {
        "eval --format json": typed([evaluated], EVALUATED),
        "<data>/eval/results/<stamp>.json": typed([json.loads(kept.read_text())], EVALUATED_KEPT),
        "reranking depths, --format json": typed([depths], DEPTHS_EVALUATED),
        "<data>/eval/results/<stamp>-rerank.json": typed(
            [json.loads(depths_kept.read_text())], DEPTHS_KEPT
        ),
        "<data>/eval/": listed(world.data / "eval", INDEXED),
    }

    out, agents = world.root / "runs", ["eval-agents", "--format", "json"]
    world.golden.write_text(json.dumps([json.loads(GOLDEN)[0], NOT_HELD]), encoding="utf-8")
    given = [str(world.golden), "--out", str(out), "--model", "haiku", "--yes"]
    prepared = printed(capsys, [*agents, "prepare", *given])
    runs = {run["surface"]: run for run in runs_of(out) if run["question"] != NOT_HELD["id"]}
    asked = {"A": ["search", '{"query": "kafka logs"}'], "B": ["ask", '{"question": "Kafka?"}']}
    called = [
        printed(capsys, [*agents, "call", str(out), run["id"], *asked[surface]])
        for surface, run in runs.items()
    ]
    capsys.readouterr()
    assert main(["eval-agents", "answer", str(out), runs["A"]["id"], "{}"]) == ExitStatus.REFUSED
    quoted = VALID | {"quotes": [{"ref": "196845", "text": "Kafka keeps its logs for seven days."}]}
    answered = [
        printed(capsys, [*agents, "answer", str(out), runs[surface]["id"], json.dumps(answer)])
        for surface, answer in (("A", VALID), ("B", quoted))
    ]
    read = NONE_FOUND | {"sources": VALID["sources"]}
    not_held = {run["surface"]: run for run in runs_of(out) if run["question"] == NOT_HELD["id"]}
    for surface, answer in (("A", read), ("B", VALID)):
        run = not_held[surface]["id"]
        called.append(printed(capsys, [*agents, "call", str(out), run, *asked[surface]]))
        answered.append(printed(capsys, [*agents, "answer", str(out), run, json.dumps(answer)]))
    ids = [run["id"] for run in (*runs.values(), *not_held.values())]
    for run in ids:
        harness(out, run, status="returned", model="claude-haiku-test", tokens=1000)
    graded = printed(capsys, [*agents, "grade", str(out), "--yes"])
    prompt = (out / runs["A"]["prompt"]).read_text("utf-8")
    schema = prompt.split("The answer's schema:\n")[1]
    instructions = prompt.split("The server's instructions:\n")[1].split("\n\nIts tools,")[0]
    filled = {
        instructions: "<instructions>",
        prompt.split("as it lists them:\n")[1].split("\n\nTo call a tool")[0]: "<tools>",
        schema: "<schema>\n",
        QUESTIONS[runs["A"]["question"]]: "<question>",
        shlex.join(PROGRAM): "<eval-agents>",
        shlex.quote(str(out.resolve())): "<out>",
        runs["A"]["id"]: "<run>",
    }
    for text, placeholder in filled.items():
        prompt = prompt.replace(text, placeholder)
    found |= {
        "eval-agents prepare --format json": typed([prepared]),
        "eval-agents call --format json": typed(called),
        "eval-agents answer --format json": typed(answered),
        "eval-agents grade --format json": typed([graded], GRADED),
        "<out>/runs.json": typed(
            [json.loads((out / "runs.json").read_text())], {"questions[].evidence": "<path>"}
        ),
        "<out>/prompts/<run>.md": prompt.splitlines(),
        "<out>/prompts/<run>.md, the answer's schema": typed(
            [json.loads(schema)], {"properties": "<field>", "$defs": "<definition>"}
        ),
        "<out>/calls/<run>.jsonl, each line": typed(
            [
                json.loads(line)
                for run in ids
                for line in (out / "calls" / f"{run}.jsonl").read_text().splitlines()
            ],
            {"arguments": "<argument>"},
        ),
        "<out>/answers/<run>.json": typed(
            json.loads((out / "answers" / f"{run}.json").read_text()) for run in ids
        ),
        "<out>/answers/<run>.refused, each line": sorted(
            set((out / "answers" / f"{runs['A']['id']}.refused").read_text().splitlines())
        ),
        "<out>/harness/<run>.json": typed(
            json.loads((out / "harness" / f"{run}.json").read_text()) for run in ids
        ),
        "<out>/results.json": typed([json.loads((out / "results.json").read_text())], GRADED),
        "<out>/": listed(out, dict.fromkeys(ids, "<run>")),
    }
    if WRITING:
        FIXTURE.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
        pytest.fail(f"wrote {FIXTURE}: check it against docs/reference/data-layout.md")
    assert found == json.loads(FIXTURE.read_text("utf-8"))
