"""A file of questions and of what answers them, which I wrote by hand or keep from before."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import yaml

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path


# What a file calls a question, or a group of them.
LONGEST_NAME = 64


@dataclass(frozen=True, slots=True, kw_only=True)
class Filed:
    """What a file says of a question, but for what answers it.

    `narrowed` is as it stands there. The `name`, the `groups` and what `helps` are None where the
    file does not say them, and empty where it says that there is none.
    """

    words: str
    narrowed: object
    name: str | None
    groups: Sequence[str] | None
    helps: Sequence[str] | None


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


def question(said: object) -> Filed:
    """Give a question of the file."""
    fields = said if isinstance(said, dict) else {}
    asked = fields.get("question")
    name = (fields["id"] or "") if "id" in fields else None
    groups, helps = (
        (fields[one] or []) if one in fields else None for one in ("groups", "partial")
    )
    _see(
        {
            "question, a text": isinstance(asked, str) and asked.strip(),
            f"id, a line of {LONGEST_NAME} characters at most": not name or _is_name(name),
            "groups, a list of such lines": isinstance(groups or [], list)
            and all(map(_is_name, groups or [])),
            "partial, a list of refs": isinstance(helps or [], list)
            and all(isinstance(one, str) for one in helps or []),
        }
    )
    return Filed(
        words=asked,
        narrowed=fields.get("narrowed") or {},
        name=name,
        groups=groups,
        helps=helps,
    )


def expected(said: dict[str, object]) -> list[tuple[str, str]] | None:
    """Give the words that answer a question of the file, each with its document.

    One of which it says neither what answers it nor that nothing does waits to be judged.
    """
    if not said.keys() & {"expected", "evidence"}:
        return None
    refs = said.get("expected")
    words = said.get("evidence") or {}
    _see(
        {
            "expected, a list of refs, empty where nothing answers": isinstance(refs, list),
            "evidence, words for each of these refs, or a list of them": isinstance(words, dict)
            and all(isinstance(one, str) for some in words.values() for one in _several(some))
            and all(words.values())
            and isinstance(refs, list)
            and sorted(words) == sorted(map(str, refs)),
        }
    )
    return [(ref, one) for ref, some in words.items() for one in _several(some)]


def written(questions: Iterable[tuple[Filed, Iterable[tuple[str, str]] | None]]) -> str:
    """Write questions in the form that is read here, each with what answers it, where known."""
    said = ""
    for filed, answers in questions:
        fields = {
            "id": filed.name,
            "question": filed.words,
            "narrowed": filed.narrowed,
            "groups": [*(filed.groups or ())],
            "partial": [*(filed.helps or ())],
        }
        one: dict[str, object] = {field: value for field, value in fields.items() if value}
        if answers is not None:
            words: dict[str, list[str]] = {}
            for ref, some in answers:
                words.setdefault(ref, []).append(some)
            one |= {"expected": [*words], "evidence": words}
        # YAML takes U+0085 for the end of a line: written plainly, it would come back as a space.
        plain = yaml.safe_dump([one], allow_unicode=True, sort_keys=False)
        said += yaml.safe_dump([one], sort_keys=False) if "\x85" in plain else plain
    return said.rstrip() or "[]"


def _several(said: object) -> list[object]:
    return said if isinstance(said, list) else [said]


def _is_name(said: object) -> bool:
    return isinstance(said, str) and said.isprintable() and 0 < len(said.strip()) <= LONGEST_NAME


def _see(right: dict[str, object]) -> None:
    if wrong := [name for name, is_right in right.items() if not is_right]:
        message = f"it needs {'; '.join(wrong)}."
        raise RefusedError(message)
