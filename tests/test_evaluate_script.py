"""What `scripts/evaluate.py` does on the machine where I evaluate the search."""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "evaluate.py"
# Stands for kb-mcp: it says which command it was given, and numbers its trials from 7 on.
STAND_IN = """#!/bin/sh
echo "$KB_MCP_MODEL|$*" >> "$HOME/given.txt"
case "$1" in
  --version) echo "kb-mcp 9";;
  refresh) echo "wiki/ENG: broken off: https://office.example.invalid is away" >&2;;
  evaluate)
    [ "$KB_MCP_MODEL" = broken ] && { echo "broken has learnt nothing yet" >&2; exit 1; }
    echo "Trial 7, words: 0.500"; echo "Trial 9, both, by a-model@1: 0.700"
    for last; do [ "$before" = --figures ] && echo "[]" > "$last"; before="$last"; done;;
esac
"""


def test_each_model_is_compared_with_the_first(tmp_path: Path) -> None:
    """One that fails is told, and the others are tried; the figures are packed."""
    programs = tmp_path / "bin"
    programs.mkdir()
    for name, said in (("kb-mcp", STAND_IN), ("ollama", "#!/bin/sh\n")):
        (programs / name).write_text(said)
        (programs / name).chmod(0o700)

    said = subprocess.run(
        [
            *(sys.executable, SCRIPT, "--questions", "~/mine.yaml"),
            *("--compare", "broken", "--compare", "other"),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={"PATH": f"{programs}:{os.environ['PATH']}", "HOME": str(tmp_path)},
    )

    assert said.returncode == 1
    assert "Not done: broken was not tried." in said.stdout
    given = (tmp_path / "given.txt").read_text().splitlines()
    assert given[1] == f"|judge --file {tmp_path}/mine.yaml --yes"
    tried = [one.split(" --figures")[0] for one in given if "|evaluate" in one]
    assert tried == [
        "|evaluate --yes --way words --way meaning --way both",
        "broken|evaluate --yes --way both --against 9",
        "other|evaluate --yes --way both --against 9",
    ]
    (packed,) = (tmp_path / "Downloads").iterdir()
    with zipfile.ZipFile(packed) as archive:
        assert archive.namelist() == ["figures-0.json", "figures-2.json", "trials.txt"]
        packed_text = archive.read("trials.txt").decode()
    assert "\nkb-mcp 9\nTrial 7, words: 0.500\nTrial 9, both" in packed_text
    assert "office.example" not in packed_text
    assert str(tmp_path) not in packed_text
