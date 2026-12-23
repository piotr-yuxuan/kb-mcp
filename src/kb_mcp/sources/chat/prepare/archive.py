"""The conversation archive, format 1, read strictly: the one module that knows its files.

docs/reference/conversation-archive.md gives the format. Whatever is off it is refused by
``RepresentationError`` or ``RefusedError``, whose message names the file, the line and the
field, then says why, and never the value. Every text comes out visible, and every name,
title and type one visible line.
"""

from __future__ import annotations

import json
import re
from hashlib import sha256
from itertools import pairwise
from typing import TYPE_CHECKING

from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.kernel.names import require
from kb_mcp.mirror.markdown import one_line, visible
from kb_mcp.sources.chat.prepare.conversation import Author, Conversation, Message

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime
    from pathlib import Path

FORMAT = 1
SOURCE = "source.json"
CONVERSATION = "conversation.json"
NOTE = "Note"
PERSON = "Person"
# Each field's rule, as the format's page gives it; a file's name but its ending is a period.
MESSAGE_TYPE = re.compile(f"{NOTE}|Tombstone")
AUTHOR_TYPE = re.compile(f"{PERSON}|Application")
MEDIA_TYPE = re.compile("text/markdown")
MESSAGE_ID = re.compile(r"[A-Za-z0-9]{1,64}")
ISSUER = re.compile(r"[a-z][a-z0-9-]*")
PERIOD = re.compile(r"(?=.{1,40}\Z)[0-9]{4}[0-9A-Z-]*")
# A line break, other than a line feed, that ``visible`` drops: a space keeps its words apart.
BREAK = re.compile(r"\r(?!\n)|[\x0b\x0c\x1c-\x1e\x85]")
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z")
URL = re.compile(r"(?=.{1,200}\Z)https://([A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=-]|%[0-9A-Fa-f]{2})+")


def read_file(path: Path, where: str) -> bytes:
    """Read a file of the archive, which ``where`` names, or refuse one that cannot be read."""
    try:
        return path.read_bytes()
    except OSError as error:
        message = f"{where}: {error.strerror}"
        raise RepresentationError(message) from None


def listed(folder: Path, where: str) -> list[Path]:
    """List a folder of the archive by name, none for one not there; refuse one not readable."""
    try:
        return sorted(folder.iterdir())
    except FileNotFoundError:
        return []
    except OSError as error:
        message = f"{where}: {error.strerror}"
        raise RepresentationError(message) from None


def decoded(data: bytes, where: str) -> Fields:
    """Read one JSON object in UTF-8, which ``where`` names."""
    try:
        value = json.loads(data.decode())
    except ValueError, RecursionError:
        message = f"{where}: not JSON in UTF-8"
        raise RepresentationError(message) from None
    return Fields(value, where)


def ruled(fields: Fields, key: str, rule: re.Pattern[str], *, absent: bool = False) -> str | None:
    """Read a text by its rule; None for a field left out where it may be ``absent``."""
    if absent and key not in fields.value:
        return None
    text = fields.text(key)
    require(rule, text, f"{fields.path}.{key}")
    return text


def moment(fields: Fields, key: str, *, absent: bool = False) -> datetime | None:
    """Read a time in UTC, to the second or finer; None as ``ruled`` gives it."""
    return None if ruled(fields, key, TIME, absent=absent) is None else fields.time(key)


def line(fields: Fields, key: str) -> str:
    """Read a text of one line, not blank, made visible."""
    text = fields.text(key)
    shown = one_line(text).strip()
    if len(text.splitlines()) != 1 or not shown:
        message = f"{fields.path}.{key}: expected one line, not blank"
        raise RepresentationError(message)
    return shown


def unread(archive: Path) -> str | None:
    """Say why no conversation of the archive can be read, by its ``source.json``, or None."""
    if not archive.is_dir():
        return "not a folder"
    try:
        listed(archive, "the archive")
        value = decoded(read_file(archive / SOURCE, SOURCE), SOURCE).value
    except RepresentationError as error:
        return str(error)
    found = value.get("format")
    if type(found) is int and found == FORMAT:
        return None
    given = f"format {one_line(json.dumps(found))[:40]}" if "format" in value else "no format"
    return f"{SOURCE}: {given}, and this program reads {FORMAT}"


def read_conversation(folder: Path, rule: re.Pattern[str]) -> Conversation | None:
    """Read a conversation whole, its id by ``rule``, or refuse it; None for a folder of none.

    Its ``conversation.json`` is read first: the messages may then be newer than it says.
    """
    if folder / CONVERSATION not in listed(folder, folder.name):
        return None
    where = f"{folder.name}/{CONVERSATION}"
    fields = decoded(read_file(folder / CONVERSATION, where), where)
    if ruled(fields, "id", rule) != folder.name:
        message = f"{where}.id: not its folder's name"
        raise RepresentationError(message)
    title, kind, as_of = line(fields, "title"), line(fields, "type"), moment(fields, "as_of")
    moment(fields, "complete_from", absent=True)  # checked, and served nowhere
    url = ruled(fields, "url", URL, absent=True)
    periods: dict[str, tuple[Message, ...]] = {}
    revisions: dict[str, str] = {}
    places: dict[str, str] = {}  # each message's file and line, by its id in one case
    files = listed(folder / "messages", f"{folder.name}/messages")
    for path in (each for each in files if each.match("[!.]*.jsonl")):
        where = f"{folder.name}/messages/{path.name}"
        require(PERIOD, path.stem, where)
        data = read_file(path, where)
        periods[path.stem] = tuple(messages(data, where, places))
        revisions[path.stem] = sha256(data).hexdigest()
    ordered = sorted(periods, key=lambda each: [periods[each][at].published for at in (0, -1)])
    for before, after in pairwise(ordered):
        if periods[after][0].published < periods[before][-1].published:
            message = (
                f"{places[periods[after][0].id.lower()]}.published: within {before}, another period"
            )
            raise RepresentationError(message)
    return Conversation(
        id=folder.name,
        title=title,
        type=kind,
        as_of=as_of,
        url=url,
        periods=periods,
        revisions=revisions,
    )


def messages(data: bytes, where: str, places: dict[str, str]) -> Iterator[Message]:
    """Read a file's messages in their order, adding to ``places`` where each id was given."""
    lines = data.split(b"\n")
    if lines.pop():
        message = f"{where}, line {len(lines) + 1}: without its line end"
        raise RepresentationError(message)
    if not lines:
        message = f"{where}: empty, and a period without messages has no file"
        raise RepresentationError(message)
    before = None
    for number, each in enumerate(lines, 1):
        fields = decoded(each, f"{where}, line {number}")
        found = read_message(fields)
        if before is not None and found.published < before:
            message = f"{fields.path}.published: before the line above"
            raise RepresentationError(message)
        if (key := found.id.lower()) in places:
            message = f"{fields.path}.id: given already, by {places[key]}"
            raise RepresentationError(message)
        before, places[key] = found.published, fields.path
        yield found


def read_message(fields: Fields) -> Message:
    """Read one message: a note, or what is left of a deleted one."""
    noted = ruled(fields, "type", MESSAGE_TYPE) == NOTE
    author = text = None
    if noted or "attributedTo" in fields.value:
        by = fields.object("attributedTo")
        person, identity = ruled(by, "type", AUTHOR_TYPE) == PERSON, None
        if "identity" in by.value:
            known = by.object("identity")
            identity = f"{ruled(known, 'issuer', ISSUER)}:{line(known, 'value')}"
        author = Author(name=line(by, "name"), identity=identity, person=person)
    if noted:
        ruled(fields, "mediaType", MEDIA_TYPE)
        text = visible(BREAK.sub(" ", fields.text("content")))
    return Message(
        id=ruled(fields, "id", MESSAGE_ID),
        published=moment(fields, "published"),
        author=author,
        text=text,
        updated=moment(fields, "updated", absent=True),
        answers=ruled(fields, "inReplyTo", MESSAGE_ID, absent=True),
        thread=ruled(fields, "thread", MESSAGE_ID, absent=True),
    )
