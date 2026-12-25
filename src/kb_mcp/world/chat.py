"""An archive of conversations, which another program keeps: a scope is a conversation.

A document is one file of its messages. `docs/reference/conversation-archive.md` gives the format,
and what a reader refuses: a conversation whole, by the file, the line and the field, and never by
what stands there.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kb_mcp.copy import Document, Mention, Part, Shown, seen
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import whole_name
from kb_mcp.world import files
from kb_mcp.world.received import an_object, understood

if TYPE_CHECKING:
    from collections.abc import Collection

FORMAT = 1
ID = r"(?=.{1,40}\Z)[a-z0-9]+(?:-[a-z0-9]+)*"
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
SOMEBODY = {"type": (True, "Person|Application"), "name": (True, LINE)}
IDENTITY = {"issuer": (True, "[a-z][a-z0-9-]*"), "value": (True, LINE)}


class Chat:
    """Reads one archive, under the name that I gave to this source."""

    kind = "chat"
    made_by = "chat 2"

    def __init__(self, name: str, folder: str) -> None:
        """Take the name that begins every ref, and the folder of the archive."""
        self._name = name
        self._root = Path(folder)
        self._found: dict[str, bytes] = {}

    @staticmethod
    def key(said: str) -> str:
        """Give the key of a conversation, which is the name of its folder."""
        if not re.fullmatch(ID, said):
            message = f"{seen.line(said)} is not the id of a conversation, such as orchard-rota."
            raise RefusedError(message)
        return said

    @staticmethod
    def keys(folder: str) -> list[str]:
        """Give the keys of all the conversations that an archive holds."""
        found = files.under(Path(folder), (".",), "conversation.json")
        if names := sorted(one.parent.name for one in found if one.parent.parent == Path(folder)):
            return [Chat.key(name) for name in names]
        message = (
            f"{folder} holds no conversation: give the folder in which source.json stands, once"
            " there is one beside it."
        )
        raise RefusedError(message)

    def list(self, key: str, held: Collection[str] = ()) -> Shown:
        """List a conversation whole: what changes with each file of its messages, by its ref.

        The archive takes no file away: where one that was there is not, the archive is at fault.
        """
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
        if gone := sorted(set(held).difference(self._ref(key, one) for one, _ in periods)):
            message = (
                f"{key}/messages no longer has the file of {', '.join(gone)}: put it back or, to do"
                f" without it, `kb-mcp forget {gone[0]}`"
            )
            raise RefusedError(message)
        periods.sort(key=lambda period: [_published(period[1][at]) for at in (0, -1)])
        self._see_that_they_follow(key, periods)
        said = {message["id"]: message for _, messages in periods for message in messages}
        # The moment up to which it is known whole moves on, though no message has changed.
        lasting = {name: about[name] for name in ("title", "type", "url") if name in about}
        found = {}
        for period, messages in periods:
            answered = {
                one: {name: said[one].get(name) for name in ("attributedTo", "published")}
                for message in messages
                if (one := _answers(message)) in said
            }
            sent = {"about": lasting, "messages": messages, "answered": answered}
            found[self._ref(key, period)] = json.dumps(sent).encode()
        self._found |= found
        revisions = {ref: files.digest(sent) for ref, sent in found.items()}
        return Shown(
            revisions, moments.read(about["as_of"]), moments.read(about.get("complete_from"))
        )

    def _ref(self, key: str, period: str) -> str:
        return whole_name(self._name, f"{key}-{period}")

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
            return Document(
                ref=ref,
                title=f"{about['title']}, {first}{f' to {last}' if last != first else ''}",
                kind="messages",
                revision=files.digest(received),
                parts=parts,
                address=about.get("url"),
                dated=max(moments.read(one.get("updated", one["published"])) for one in messages),
                facts=(("type", about["type"]),),
                received=received,
                made_by=self.made_by,
            )

    def _know_the_format(self) -> None:
        said = an_object(files.read(self._root, self._root / "source.json"), "source.json")
        # True and "1" are no number, though Python would call the first of them one.
        if type(said.get("format")) is not int or said["format"] != FORMAT:
            message = (
                f"source.json: the format is not {FORMAT}, the only one that this version reads"
            )
            raise RefusedError(message)

    def _object(self, path: Path, rules: dict[str, tuple[bool, str]]) -> dict[str, Any]:
        where = str(path.relative_to(self._root))
        said = an_object(files.read(self._root, path), where)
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
            message = an_object(line, at)
            _hold(message, MESSAGE, at)
            if message["type"] == "Note":
                _hold(message, NOTE, at)
            if message["type"] == "Note" or "attributedTo" in message:
                who = message.get("attributedTo")
                _hold(who, SOMEBODY, f"{at}, attributedTo")
                if "identity" in who:
                    _hold(who["identity"], IDENTITY, f"{at}, identity")
            found.append(message)
        return found

    def _see_that_they_follow(self, key: str, periods: list[tuple[str, list]]) -> None:
        """Refuse messages that are out of order, or of which two have one id."""
        ids: set[str] = set()
        last = datetime.min.replace(tzinfo=UTC)
        for period, messages in periods:
            for number, message in enumerate(messages, 1):
                at = f"{key}/messages/{period}.jsonl, line {number}"
                if _published(message) < last:
                    fault = f"{at}: published before the message that stands above it"
                    raise RefusedError(fault)
                if message["id"].lower() in ids:
                    fault = f"{at}: another message has this id"
                    raise RefusedError(fault)
                last = _published(message)
                ids.add(message["id"].lower())


def _published(message: dict[str, Any]) -> datetime:
    return moments.read(message["published"])


def _answers(message: dict[str, Any]) -> str | None:
    """Give the id of the message that this one answers, or of the one that began its thread."""
    return message.get("inReplyTo") or message.get("thread")


def _by(message: dict[str, Any]) -> Mention | None:
    who = message.get("attributedTo")
    if not who:
        return None
    identity = who.get("identity")
    return Mention(
        who["name"],
        identity and whole_name(identity["issuer"], identity["value"]),
        program=who["type"] == "Application",
    )


def _part(message: dict[str, Any], answered: dict[str, Any]) -> Part:
    said = []
    if first := answered.get(_answers(message)):
        to = _by(first)
        whom = to.shown if to else "somebody"
        said.append(f"(To {whom}, {moments.told(_published(first))})")
    said.append(message["content"] if message["type"] == "Note" else "(This message was deleted.)")
    if edited := message.get("updated"):
        said.append(f"(Edited {moments.told(moments.read(edited))})")
    return Part("\n".join(said), _by(message), _published(message))


def _hold(said: object, rules: dict[str, tuple[bool, str]], where: str) -> None:
    """Refuse an object of which a field that I know is missing, or off its rule."""
    if not isinstance(said, dict):
        message = f"{where} is not a JSON object"
        raise RefusedError(message)
    for name, (required, rule) in rules.items():
        if name not in said:
            if required:
                message = f"{where}: {name} is missing"
                raise RefusedError(message)
            continue
        value = said[name]
        try:
            fits = isinstance(value, str) and re.fullmatch(rule, value) is not None
            if fits and rule is MOMENT:
                moments.read(value)
        except ValueError:
            fits = False
        if not fits:
            message = f"{where}: {name} is off its rule"
            raise RefusedError(message)
