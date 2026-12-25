"""A file of questions and of what answers them, which I wrote by hand or keep from before."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import yaml

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class Written:
    """One question of the file: `words` says what answers it, by the document that holds it."""

    place: str
    question: str
    words: dict[str, str]


def read(path: Path) -> list[Written]:
    """Read the questions of a file, or say where it goes wrong, and never what stands there."""
    try:
        said = yaml.safe_load(path.read_bytes())
    except OSError as error:
        message = f"{path} cannot be read: {error.strerror}."
        raise RefusedError(message) from None
    except (yaml.YAMLError, UnicodeDecodeError) as error:
        mark = getattr(error, "problem_mark", None)
        message = f"{path} is not in YAML{f', from line {mark.line + 1} on' if mark else ''}."
        raise RefusedError(message) from None
    if not isinstance(said, list):
        message = f"{path} is not a list of questions."
        raise RefusedError(message)
    return [_one(path, f"question {number}", one) for number, one in enumerate(said, 1)]


def _one(path: Path, place: str, said: object) -> Written:
    fields = said if isinstance(said, dict) else {}
    question = fields.get("question")
    expected = fields.get("expected")
    words = fields.get("evidence") or {}
    right = {
        "question, a text": isinstance(question, str) and question.strip(),
        "expected, a list of refs, empty where nothing answers": isinstance(expected, list),
        "evidence, words by ref": isinstance(words, dict)
        and all(isinstance(one, str) for one in words.values()),
    }
    if wrong := [name for name, is_right in right.items() if not is_right]:
        message = f"{path}: {place} needs {'; '.join(wrong)}."
        raise RefusedError(message)
    if expected and not words:
        message = (
            f"{path}: {place} names what answers it, and not in which words: add its evidence."
        )
        raise RefusedError(message)
    return Written(place, question, {str(ref): said for ref, said in words.items()})
