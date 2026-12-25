"""A file of questions and of what answers them, which I wrote by hand or keep from before."""

from __future__ import annotations

from typing import TYPE_CHECKING

import yaml

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from pathlib import Path


def read(path: Path) -> list[object]:
    """Read the questions of a file, or say where it goes wrong, and never what stands there."""
    try:
        # This loader makes texts, lists and tables, and never a date or a number of a text.
        said = yaml.load(path.read_bytes(), Loader=yaml.BaseLoader)  # noqa: S506
    except OSError as error:
        message = f"{path} cannot be read: {error.strerror}."
        raise RefusedError(message) from None
    except (yaml.YAMLError, RecursionError) as error:
        mark = getattr(error, "problem_mark", None)
        message = f"{path} is not in YAML{f', from line {mark.line + 1} on' if mark else ''}."
        raise RefusedError(message) from None
    if not isinstance(said, list):
        message = f"{path} is not a list of questions."
        raise RefusedError(message)
    return said


def understood(said: object) -> tuple[str, list[tuple[str, str]]]:
    """Give a question of the file, and the words that answer it, each with its document."""
    fields = said if isinstance(said, dict) else {}
    question = fields.get("question")
    expected = fields.get("expected")
    words = fields.get("evidence") or {}
    right = {
        "question, a text": isinstance(question, str) and question.strip(),
        "expected, a list of refs, empty where nothing answers": isinstance(expected, list),
        "evidence, words for each of these refs": isinstance(words, dict)
        and all(isinstance(one, str) for one in words.values())
        and isinstance(expected, list)
        and sorted(words) == sorted(map(str, expected)),
    }
    if wrong := [name for name, is_right in right.items() if not is_right]:
        message = f"it needs {'; '.join(wrong)}."
        raise RefusedError(message)
    return question, list(words.items())
