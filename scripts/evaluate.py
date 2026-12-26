#!/usr/bin/env python3
"""Evaluate the search of kb-mcp on my own questions, and pack the figures to hand them on.

It has the model of the settings learnt, asks each question that I judged by words, by meaning
and by both, then does the same with each model that `--compare` names, against the first. What
it packs into `~/Downloads/kb-mcp evals <moment>.zip` holds numbers, names of models, refs of
documents, and the names and groups of my questions, and no word of a question nor of a document.

It needs Python 3.12 or later, and `kb-mcp` on the PATH. `evaluate.command` runs it from Finder.
Status 0: every step was done. Status 1: one was not, which it says; the others were.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path


def run(*said: str, **environ: str) -> str | None:
    """Run a command, shown as it goes; give what it said, or nothing if it failed."""
    lines = []
    shown = [*(f"{name}={value}" for name, value in environ.items()), *said]
    sys.stdout.write(f"\n$ {' '.join(shown)}\n")
    try:
        with subprocess.Popen(  # noqa: S603 - the commands are this file's own
            said,
            env=os.environ | environ,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as running:
            for line in running.stdout or ():
                sys.stdout.write(line)
                sys.stdout.flush()
                lines.append(line)
    except FileNotFoundError:
        sys.stdout.write(f"{said[0]} is not on the PATH: install it, then run this again.\n")
        return None
    return "".join(lines) if running.returncode == 0 else None


def main() -> int:
    """Try each model in turn, then pack what was found."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument(
        "--questions", metavar="FILE", help="judge the questions of this file first"
    )
    parser.add_argument(
        "--compare", action="append", default=[], metavar="MODEL", help="try this model too"
    )
    given = parser.parse_args()
    failed = []
    control = None
    with tempfile.TemporaryDirectory(prefix="kb-mcp-evals-") as folder:
        if (which := run("kb-mcp", "--version")) is None:
            return 1
        told = [f"{platform.platform()}, {platform.machine()}\n{which}"]
        if given.questions and not run(
            "kb-mcp", "judge", "--file", str(Path(given.questions).expanduser()), "--yes"
        ):
            failed.append("some questions were left out")
        for number, model in enumerate(["", *given.compare]):
            environ = {"KB_MCP_MODEL": model} if model else {}
            name = model or "the model of your settings"
            if model and run("ollama", "pull", model) is None:
                failed.append(f"{name} could not be had")
                continue
            if run("kb-mcp", "refresh", "--yes", **environ) is None:
                failed.append(f"the refresh with {name} was not whole")
            ways = ["--way", "words", "--way", "meaning"] if not number else []
            against = ["--against", control] if control else []
            figures = str(Path(folder) / f"figures-{number}.json")
            said = run(
                *("kb-mcp", "evaluate", "--yes", *ways, "--way", "both"),
                *(*against, "--figures", figures),
                **environ,
            )
            if said is None:
                failed.append(f"{name} was not tried")
                continue
            # What else a command says may name a site or a folder of mine.
            told += re.findall(r"^(?:Trial|Between|Limits) .*\n", said, re.MULTILINE)
            control = control or re.findall(r"^Trial (\d+), both", said, re.MULTILINE)[-1]
        Path(folder, "trials.txt").write_text("".join(told), encoding="utf-8")
        moment = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
        packed = Path.home() / "Downloads" / f"kb-mcp evals {moment}.zip"
        packed.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(packed, "x", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(Path(folder).iterdir()):
                archive.write(path, path.name)
    sys.stdout.writelines([f"\nPacked: {packed}\n", *(f"Not done: {one}.\n" for one in failed)])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
