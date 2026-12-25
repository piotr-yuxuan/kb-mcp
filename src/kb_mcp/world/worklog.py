"""A work log: a folder of org files, read in place.

It has two scopes: `notes`, the entries, days and meetings of its journal, and `transcripts`, the
word-by-word records of meetings. What is moved to an archive keeps its ref.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kb_mcp.copy import Document, Mention, Part, Shown
from kb_mcp.shared import moments
from kb_mcp.shared.refused import RefusedError
from kb_mcp.shared.whole_name import whole_name
from kb_mcp.world import files, marks, org
from kb_mcp.world.org import Heading
from kb_mcp.world.received import understood

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator


SCOPES = ("notes", "transcripts")
JOURNAL = "todo.org"
ARCHIVE = "todo.org_archive"
OF_TRANSCRIPTS = ("transcripts", "meetings")

DAY = re.compile(r"<(\d{4}-\d{2}-\d{2})(?: [^\s\d>]+)?>")
# Where an archived heading stood: some titles, then a day, then what was below it.
STOOD = re.compile(r"(?:^|.*/)(<\d{4}-\d{2}-\d{2}[^>/]*>)(?:/(.*))?")
MOMENT = re.compile(
    r"[<\[](\d{4}-\d{2}-\d{2})(?: [^\s\d>\]]+)?(?: (\d{1,2}:\d{2}))?[^>\]\n]{0,60}[>\]]"
)
FILE_LINK = re.compile(r"\[\[(?:file(?:\+\w+)?:|(?=\./))(.+?\.org)(?:::[^\]]*)?\](?:\[[^\]]*\])?\]")
LINK = re.compile(r"\[\[([^\]]+)\](?:\[([^\]]+)\])?\]")
QUOTE = re.compile(r"\s*#\+begin_quote\b", re.IGNORECASE)
QUOTE_END = re.compile(r"\s*#\+end_quote\b", re.IGNORECASE)
# Who speaks: a time perhaps, then a name of a few words, a colon, and what they say.
TURN = re.compile(r"\s*(\[[^\]]*\]\s+)?([^\W\d_][^:\[\]]{0,63}?)\s*:\s+(.*)")
NO_NAMES = frozenset({*org.DATES, "CLOCK"})
# What stands in small between the words of a name, in the languages that have it.
PARTICLES = re.compile(
    "abu|a[flv]|bint?|d[aeio]|d[ao]s|de[lnr]|du|el?|ibn|l[aeo]s?|te[nr]|v[ao]n|y|zu[mr]?"
)
SMALL_WORDS, CAPITAL_WORDS = 2, 5
BETWEEN_NAMES = re.compile(r",(?![^(\[]*[)\]])")
ELIDED = re.compile(r"^[dl]['\u2019](?=\w)")
OWN_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


@dataclass(slots=True)
class _Day:
    """A day of the journal: its headings, its meetings with what joined them, and other pieces."""

    headings: list[Heading] = field(default_factory=list)
    meetings: list[list[Heading]] = field(default_factory=list)
    pieces: list[Heading] = field(default_factory=list)


class WorkLog:
    """Reads one work log, under the name that I gave to this source."""

    kind = "worklog"
    made_by = "worklog 1"

    def __init__(self, name: str, folder: str) -> None:
        """Take the name that begins every ref, and the folder."""
        self._name = name
        self._root = Path(folder)
        self._found: dict[str, bytes] = {}
        self._transcripts: dict[str, Path] = {}

    @staticmethod
    def key(said: str) -> str:
        """Give the key of one of the two scopes."""
        if said not in SCOPES:
            message = f"A work log has the scopes {' and '.join(SCOPES)}, and not {said}."
            raise RefusedError(message)
        return said

    @staticmethod
    def keys(_: str) -> list[str]:
        """Give the keys of all the scopes of a work log."""
        return list(SCOPES)

    def list(self, key: str, _: Collection[str] = ()) -> Shown:
        """List a scope whole: what changes with each document, by its ref."""
        # A disk that is not mounted leaves an empty folder: no work log is without its journal.
        journal = files.read(self._root, self._root / JOURNAL)
        self._transcripts = self._list_transcripts()
        if key == "transcripts":
            return Shown({ref: self._touched(path) for ref, path in self._transcripts.items()})
        with understood(JOURNAL):
            self._found = {
                whole_name(self._name, name): json.dumps(sent).encode()
                for name, sent in self._notes(journal)
            }
        return Shown({ref: files.digest(sent) for ref, sent in self._found.items()})

    def fetch(self, ref: str) -> Document:
        """Read a document that the last list named."""
        if ref in self._found:
            return self.make(ref, self._found[ref])
        path = self._transcripts[ref]
        sent = {
            "kind": "transcript",
            "revision": self._touched(path),
            "day": _day_of(path),
            "file": path.stem,
            "text": files.read(self._root, path),
        }
        return self.make(ref, json.dumps(sent).encode())

    def make(self, ref: str, received: bytes) -> Document:
        """Make a document of what the folder held for it."""
        with understood(ref):
            sent = json.loads(received)
            made = _transcript(sent) if sent["kind"] == "transcript" else _note(sent)
            changed = sent["day"] or sent.get("changed")
            return Document(
                ref=ref,
                kind=sent["kind"],
                revision=sent.get("revision") or files.digest(received),
                above=sent.get("above") and whole_name(self._name, sent["above"]),
                changed=moments.read(changed),
                received=received,
                made_by=self.made_by,
                **made,
            )

    def _touched(self, path: Path) -> str:
        """Give what changes when a file is saved; nothing for one that reading it then refuses."""
        try:
            found = files.seen(self._root, path)
        except RefusedError:
            return ""
        return f"{found.st_mtime_ns} {found.st_size}"

    def _list_transcripts(self) -> dict[str, Path]:
        """Name each transcript by its day and its file, so that archiving it changes nothing."""
        found: dict[str, Path] = {}
        paths = files.under(self._root, OF_TRANSCRIPTS, ".org")
        for path in sorted(paths, key=lambda path: (path.parent.name, path.name, path)):
            within = path.relative_to(self._root)
            ref = whole_name(self._name, _own_name(within))
            if ref in found:
                ref = whole_name(self._name, f"t-{files.digest(str(within).encode())}")
            found[ref] = path
        return found

    def _notes(self, said: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Cut the journal and its archive into entries, days and meetings, each under its name."""
        journal = org.parse(said)
        # As the clock on the wall said, which is what org writes.
        saved = datetime.fromtimestamp(  # noqa: DTZ006
            files.seen(self._root, self._root / JOURNAL).st_mtime
        )
        texts = [journal]
        # A link that leads nowhere is an archive that cannot be read, and not one that is not.
        if (self._root / ARCHIVE).exists(follow_symlinks=False):
            said = files.read(self._root, self._root / ARCHIVE)
            texts.append(org.parse(said, journal.states))
        days: dict[str, _Day] = defaultdict(_Day)
        entries = [entry for text in texts for entry in _sort(text.top, days)]
        known = [(f"e-{files.digest(_lasting(entry).encode())}", entry) for entry in entries]
        for name, entry in _apart(known):
            yield name, {**_sent("entry", [entry], []), "changed": _latest(entry, saved)}
        for day, held in sorted(days.items()):
            above = f"d-{day.replace('-', '')}"
            yield above, {**_sent("day", held.headings, held.pieces), "day": day}
            titled = [(f"m{above[1:]}-{_slug(first.title)}", first) for first, *_ in held.meetings]
            for (name, _), meeting in zip(_apart(titled), held.meetings, strict=True):
                sent = {**_sent("meeting", meeting[:1], meeting[1:]), "day": day, "above": above}
                yield name, {**sent, "transcript": self._transcript_of(meeting[0])}

    def _transcript_of(self, meeting: Heading) -> str | None:
        """Give the ref of the transcript that a meeting names, wherever its file is by now."""
        # What this drawer says may hold the passcode of a call: nothing of it is ever told.
        link = FILE_LINK.search(meeting.properties.get("MEETING", ""))
        if link is None:
            return None
        ref = whole_name(self._name, _own_name(Path(link[1])))
        return ref if ref in self._transcripts else None


def _apart(known: Iterable[tuple[str, Heading]]) -> list[tuple[str, Heading]]:
    """Tell headings of one name apart by their drawers, and those of one drawer by their words.

    Their order would not do: archiving one changes it, and its ref would then open another. Two
    that are alike in all are one.
    """
    known = list(known)
    for told in (_drawer, _words):
        alike = Counter(name for name, _ in known)
        known = [
            (f"{name}--{files.digest(said.encode())[:8]}", one)
            if alike[name] > 1 and (said := told(one))
            else (name, one)
            for name, one in known
        ]
    return known


def _drawer(heading: Heading) -> str:
    """Give what a drawer says of its heading, but for what archiving adds to it."""
    said = (heading.properties.get(one) for one in ("ID", "MEETING", "PARTICIPANTS"))
    return "\n".join(filter(None, said))


def _words(heading: Heading) -> str:
    """Give the words of a heading and of all below it, but not whether it is done."""
    return org.markdown(replace(heading, written=heading.title))


def _sort(top: list[Heading], days: dict[str, _Day]) -> list[Heading]:
    """Give each heading of a file to its day, or among the entries, which are what is left."""
    entries: list[Heading] = []
    joining: list[tuple[str, str, Heading]] = []
    for heading in top:
        stood = STOOD.fullmatch(heading.properties.get("ARCHIVE_OLPATH", ""))
        if stood and (day := _day(stood[1])):
            joining.append((day, stood[2] or "", heading))
        elif day := _day(heading.title):
            _add_day(days[day], heading)
        elif any(_day(below.title) for below in heading.below):
            for below in heading.below:
                if day := _day(below.title):
                    _add_day(days[day], below)
                else:
                    entries.append(below)
            if any(line.strip() for line in heading.lines):
                entries.append(replace(heading, below=[]))
        else:
            entries.append(heading)
    # A piece may be archived before its meeting: each finds its place once all meetings are known.
    for day, below, heading in sorted(joining, key=lambda one: bool(one[1])):
        if not days[day].headings:
            date = f"<{day}>"
            days[day].headings.append(Heading(1, "", date, date, ()))
        _join(days[day], below, heading)
    return entries


def _add_day(day: _Day, heading: Heading) -> None:
    meetings = [below for below in heading.below if _is_meeting(below)]
    day.meetings.extend([meeting] for meeting in meetings)
    day.headings.append(heading)


def _join(day: _Day, below: str, heading: Heading) -> None:
    """Give an archived heading to the day it stood in, or to the meeting that it stood under."""
    if not below and _is_meeting(heading):
        day.meetings.append([heading])
        day.headings[0].below.append(heading)
        return
    # A title may hold a slash, as the path does between two: the longest that fits is meant.
    titles = [_in_path(meeting[0]) for meeting in day.meetings]
    meant = max((one for one in titles if f"{below}/".startswith(f"{one}/")), key=len, default=None)
    longest = [meeting for one, meeting in zip(titles, day.meetings, strict=True) if one == meant]
    (longest[0] if len(longest) == 1 else day.pieces).append(heading)


def _is_meeting(heading: Heading) -> bool:
    return not heading.properties.keys().isdisjoint({"MEETING", "PARTICIPANTS"})


def _in_path(heading: Heading) -> str:
    """Write a title as org does in the path of what it archives: a link by its words alone."""
    return LINK.sub(lambda link: link[2] or link[1], heading.title)


def _day(title: str) -> str | None:
    """Give the date that a title is, and nothing for one that only holds a date."""
    found = DAY.fullmatch(title)
    try:
        return found and datetime.fromisoformat(found[1]).date().isoformat()
    except ValueError:
        return None


def _sent(kind: str, headings: list[Heading], joined: list[Heading]) -> dict[str, Any]:
    """Write down what a document is made of: its headings, then what joined them from an archive.

    A day names its meetings, and holds no more of them: each is a document of its own.
    """
    first = (headings + joined)[0]
    texts = []
    for heading in headings:
        meetings = [below for below in heading.below if kind == "day" and _is_meeting(below)]
        others = [below for below in heading.below if below not in meetings]
        texts.append(org.markdown(replace(heading, below=others)))
        texts.extend(marks.heading(2, meeting.written) for meeting in meetings)
    texts.extend(org.markdown(piece, 2) for piece in joined)
    return {
        "kind": kind,
        "title": " ".join(filter(None, (first.state, first.title.strip("<>")))),
        "text": "\n\n".join(texts),
        "labels": list(dict.fromkeys(tag for one in headings for tag in one.tags)),
        "participants": _participants(first) if kind == "meeting" else [],
        "state": first.state,
        "day": None,
    }


def _participants(meeting: Heading) -> list[str]:
    said = BETWEEN_NAMES.split(meeting.properties.get("PARTICIPANTS", ""))
    return list(dict.fromkeys(name.strip() for name in said if name.strip()))


def _note(sent: dict[str, Any]) -> dict[str, Any]:
    facts = [("label", label) for label in sent["labels"]]
    if sent["state"]:
        facts.append(("status", sent["state"]))
    if sent.get("transcript"):
        facts.append(("transcript", sent["transcript"]))
    return {
        "title": sent["title"],
        "parts": (Part(sent["text"]),),
        "facts": tuple(facts),
        "mentions": tuple(Mention(name, role="participant") for name in sent["participants"]),
    }


def _transcript(sent: dict[str, Any]) -> dict[str, Any]:
    text = org.parse(sent["text"])
    lines = list(text.lines)
    for heading in (one for top in text.top for one in top.whole()):
        lines += ["", marks.heading(heading.level + 1, heading.written), *heading.lines]
    parts = tuple(_turns(lines))
    first = text.top[0].title if text.top else ""
    title = text.keywords.get("TITLE") or first or f"Transcript {sent['file']}"
    labels = filter(None, text.keywords.get("FILETAGS", "").split(":"))
    return {
        "title": title if not sent["day"] or sent["day"] in title else f"{title}, {sent['day']}",
        "parts": parts,
        "facts": tuple(("label", label) for label in labels),
    }


def _turns(lines: list[str]) -> Iterator[Part]:
    """Part a transcript by who speaks.

    Where it has quotes, speech is in them alone: what stands outside is the notes of the log's
    owner, who is not named there. Words are never given to the speaker of another quote.
    """
    ends = [at for at, line in enumerate(lines) if QUOTE_END.match(line)]
    closed = {at for at, line in enumerate(lines) if QUOTE.match(line) and ends and at < ends[-1]}
    speech = not closed
    by: Mention | None = None
    said: list[str] = []
    for at, line in enumerate(lines):
        turn = TURN.fullmatch(line) if speech and not org.KEYWORD.fullmatch(line) else None
        begins, ends_here = at in closed, bool(closed and QUOTE_END.match(line))
        begun, who = _speaker(turn[2]) if turn else (False, None)
        if begun or begins or ends_here or (speech and org.is_heading(line)):
            if words := org.words(said):
                yield Part(words, by)
            by, said = None, []
        if turn and who:
            by = who
            line = f"{turn[1] or ''}{turn[3]}"  # noqa: PLW2901 - the name goes before the words
        if begins or ends_here:
            speech = begins
        elif not org.KEYWORD.fullmatch(line):
            said.append(line)
    if words := org.words(said):
        yield Part(words, by)


def _speaker(said: str) -> tuple[bool, Mention | None]:
    """Say whether what stands before a colon begins what somebody says, and who that is.

    A name has few words, each with a capital but for such as `de`; or is one or two in small. What
    only begins and ends with a capital may be one: nobody is named, least of all who spoke before.
    """
    words = [ELIDED.sub("", word) for word in said.split() if not PARTICLES.fullmatch(word)]
    small = [word for word in words if word[0].islower()]
    few = SMALL_WORDS if small else CAPITAL_WORDS
    if said in NO_NAMES or not words:
        return False, None
    if len(words) <= few and small in ([], words):
        return True, Mention(said, role="speaker")
    return words[0] not in small and words[-1] not in small, None


def _own_name(within: Path) -> str:
    """Give the name of a transcript from where its file is, whichever archive that is in."""
    day = (_day_of(within) or "").replace("-", "")
    name = f"{'meeting-' if 'meetings' in within.parts[:-1] else ''}{within.stem}"
    if not day:
        return f"t-{files.digest(within.name.encode())}"
    fits = name if OWN_NAME.fullmatch(name) else _slug(name)
    return f"t-{day}-{fits}"


def _day_of(path: Path) -> str | None:
    """Give the day that begins the name of a file's folder, or its own."""
    for name in (path.parent.name, path.name):
        if (day := _day(f"<{name[:10]}>")) is not None:
            return day
    return None


def _lasting(entry: Heading) -> str:
    """Give what an entry stays known by when it is closed, tagged, moved or archived."""
    created = entry.properties.get("CREATED")
    return entry.properties.get("ID") or "\n".join(filter(None, (entry.title, created)))


def _latest(entry: Heading, saved: datetime) -> str | None:
    """Give the latest moment that is written there; one after the file was saved is a plan."""
    written = []
    for day, time in MOMENT.findall(org.markdown(entry)):
        try:
            written.append(datetime.fromisoformat(f"{day}T{(time or '0:00').zfill(5)}"))
        except ValueError:
            continue
    latest = max((one for one in written if one <= saved), default=None)
    return latest and latest.isoformat()


def _slug(title: str) -> str:
    parted = unicodedata.normalize("NFKD", title.lower())
    plain = "".join(one for one in parted if not unicodedata.combining(one))
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60].strip("-")
    return slug or files.digest(title.encode())
