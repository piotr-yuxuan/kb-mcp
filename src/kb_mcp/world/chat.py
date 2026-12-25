"""An archive of conversations, which another program keeps: a scope is a conversation.

A document is one file of its messages. `docs/reference/conversation-archive.md` gives the format,
and what a reader refuses: a conversation whole, by the file, the line and the field, and never by
what stands there.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kb_mcp.copy import Document, Named, Part, Shown
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.world import files
from kb_mcp.world.http import understood

if TYPE_CHECKING:
    from collections.abc import Collection

FORMAT = 1
ID = r"[a-z0-9]+(?:-[a-z0-9]+)*"
MOMENT = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z"
LINE = r"[^\x00-\x1f\x7f\x85\u2028\u2029]*\S[^\x00-\x1f\x7f\x85\u2028\u2029]*"
MESSAGE_ID = r"[A-Za-z0-9]{1,64}"
PERIOD = re.compile(r"\d{4}[0-9A-Z-]{0,36}\.jsonl")
# The fields that a reader knows: whether each must be there, and the rule of its value.
CONVERSATION = {
    "id": (True, ID),
    "title": (True, LINE),
    "type": (True, LINE),
    "as_of": (True, MOMENT),
    "complete_from": (False, MOMENT),
    "url": (False, r"https://[\x21-\x7e]{1,192}"),
}
MESSAGE = {
    "type": (True, "Note|Tombstone"),
    "id": (True, MESSAGE_ID),
    "published": (True, MOMENT),
    "updated": (False, MOMENT),
    "inReplyTo": (False, MESSAGE_ID),
    "thread": (False, MESSAGE_ID),
}
NOTE = {"content": (True, r"(?s).*\S.*"), "mediaType": (True, "text/markdown")}
WHO = {"type": (True, "Person|Application"), "name": (True, LINE)}
IDENTITY = {"issuer": (True, "[a-z][a-z0-9-]*"), "value": (True, LINE)}


class Chat:
    """Reads one archive, under the name that I gave to this source."""

    kind = "chat"
    made_by = "chat 1"

    def __init__(self, name: str, place: str) -> None:
        """Take the name that begins every ref, and the folder of the archive."""
        self._name = name
        self._root = Path(place)
        self._found: dict[str, bytes] = {}

    @staticmethod
    def key(said: str) -> str:
        """Give the key of a conversation, which is the name of its folder."""
        if not re.fullmatch(ID, said):
            message = f"{said} is not the id of a conversation, such as orchard-rota."
            raise RefusedError(message)
        return said

    @staticmethod
    def keys(place: str) -> list[str]:
        """Give the keys of all the conversations that an archive holds."""
        found = files.under(Path(place), (".",), "conversation.json")
        return sorted(path.parent.name for path in found if path.parent.parent == Path(place))

    def list(self, key: str, _: Collection[str] = ()) -> Shown:
        """List a conversation whole: what changes with each file of its messages, by its ref."""
        self._know_the_format()
        # Read before the messages: newer ones may stand beside an older moment, never the reverse.
        about = self._object(self._root / key / "conversation.json", CONVERSATION)
        if about["id"] != key:
            message = f"{key}/conversation.json has the id of another conversation"
            raise RefusedError(message)
        periods = [
            (path.stem, self._messages(path))
            for path in files.under(self._root / key, ("messages",), ".jsonl")
        ]
        periods.sort(key=lambda period: (period[1][0]["published"], period[1][-1]["published"]))
        self._see_that_they_follow(key, periods)
        said = {message["id"]: message for _, messages in periods for message in messages}
        found = {}
        for period, messages in periods:
            answered = {
                one: {name: said[one].get(name) for name in ("attributedTo", "published")}
                for message in messages
                if (one := message.get("inReplyTo") or message.get("thread")) in said
            }
            sent = {"about": about, "messages": messages, "answered": answered}
            found[f"{self._name}:{key}-{period}"] = json.dumps(sent).encode()
        self._found |= found
        revisions = {ref: files.digest(sent) for ref, sent in found.items()}
        return Shown(revisions, as_of=moments.read(about["as_of"]))

    def fetch(self, ref: str) -> Document:
        """Read a document that the last list named."""
        return self.make(ref, self._found[ref])

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of one file of messages."""
        with understood(ref):
            sent = json.loads(received)
            about, messages, answered = sent["about"], sent["messages"], sent["answered"]
            first, last = (messages[at]["published"][:10] for at in (0, -1))
            parts = tuple(_part(message, answered) for message in messages)
            changed = max(one.get("updated", one["published"]) for one in messages)
            return Document(
                ref=ref,
                title=f"{about['title']}, {first}{f' to {last}' if last != first else ''}",
                kind="messages",
                revision=files.digest(received),
                parts=parts,
                address=about.get("url"),
                changed=moments.read(changed),
                facts=(("conversation", about["type"]),),
                received=received,
                made_by=self.made_by,
            )

    def _know_the_format(self) -> None:
        said = _json(files.read(self._root, self._root / "source.json"), "source.json")
        # True and "1" are no number, though Python would call the first of them one.
        if type(said.get("format")) is not int or said["format"] != FORMAT:
            message = f"source.json: the format is not {FORMAT}, the only one that I can read"
            raise RefusedError(message)

    def _object(self, path: Path, rules: dict[str, tuple[bool, str]]) -> dict[str, Any]:
        where = str(path.relative_to(self._root))
        said = _json(files.read(self._root, path), where)
        _hold(said, rules, where)
        return said

    def _messages(self, path: Path) -> list[dict[str, Any]]:
        """Read one file of messages, or say which line of it is off its rule."""
        where = str(path.relative_to(self._root))
        text = files.read(self._root, path)
        if not PERIOD.fullmatch(path.name):
            message = f"{where}: the name of the file is not that of a period, such as 2026-W51"
            raise RefusedError(message)
        if not text.endswith("\n"):
            message = f"{where}: the file is empty, or its last line has no end"
            raise RefusedError(message)
        found = []
        for number, line in enumerate(text[:-1].split("\n"), 1):
            at = f"{where}, line {number}"
            message = _json(line, at)
            _hold(message, MESSAGE, at)
            if message["type"] == "Note":
                _hold(message, NOTE, at)
            if message["type"] == "Note" or "attributedTo" in message:
                who = message.get("attributedTo")
                _hold(who, WHO, f"{at}, attributedTo")
                if "identity" in who:
                    _hold(who["identity"], IDENTITY, f"{at}, identity")
            found.append(message)
        return found

    def _see_that_they_follow(self, key: str, periods: list[tuple[str, list]]) -> None:
        """Refuse messages that are out of order, or of which two have one id."""
        ids: set[str] = set()
        last = ""
        for period, messages in periods:
            for number, message in enumerate(messages, 1):
                at = f"{key}/messages/{period}.jsonl, line {number}"
                if message["published"] < last:
                    fault = f"{at}: published before the message that stands above it"
                    raise RefusedError(fault)
                if message["id"].lower() in ids:
                    fault = f"{at}: another message has this id"
                    raise RefusedError(fault)
                last = message["published"]
                ids.add(message["id"].lower())


def _part(message: dict[str, Any], answered: dict[str, Any]) -> Part:
    who = message.get("attributedTo")
    identity = who and who.get("identity")
    by = who and Named(who["name"], identity and f"{identity['issuer']}:{identity['value']}")
    at = moments.read(message["published"])
    said = []
    if first := answered.get(message.get("inReplyTo") or message.get("thread")):
        whom = (first["attributedTo"] or {}).get("name", "somebody")
        said.append(f"(To {whom}, {first['published'][:16].replace('T', ' ')})")
    said.append(message["content"] if message["type"] == "Note" else "(This message was deleted.)")
    if edited := message.get("updated"):
        said.append(f"(Edited {edited[:16].replace('T', ' ')})")
    return Part("\n".join(said), by or None, at)


def _json(said: str, where: str) -> dict[str, Any]:
    try:
        found = json.loads(said)
    except ValueError, RecursionError:
        found = None
    if not isinstance(found, dict):
        message = f"{where}: this is not a JSON object"
        raise RefusedError(message)
    return found


def _hold(said: object, rules: dict[str, tuple[bool, str]], where: str) -> None:
    """Refuse an object of which a field that I know is missing, or off its rule."""
    if not isinstance(said, dict):
        message = f"{where}: this is not a JSON object"
        raise RefusedError(message)
    for name, (required, rule) in rules.items():
        if name not in said:
            if required:
                message = f"{where}: {name} is missing"
                raise RefusedError(message)
        elif not isinstance(said[name], str) or not re.fullmatch(rule, said[name]):
            message = f"{where}: {name} is off its rule"
            raise RefusedError(message)
