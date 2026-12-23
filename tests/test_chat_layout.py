"""How a conversation is written as a document: its groups, their headings, its message lines.

Every expectation is of the data layout's "Conversations"; the people and their words are
invented.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb_mcp.search.index import sections
from kb_mcp.sources.chat.prepare.conversation import Author, Conversation, Message

# The most characters of a group's text: its messages, whole, a blank line between two.
BOUND = 900
ADA = Author(name="Ada Example", identity="entra-1:a", person=True)
BO = Author(name="Bo Example", identity="entra-1:b", person=True)
CY = Author(name="Cy Sample", identity=None, person=True)


def at(text: str) -> datetime:
    """Read a moment in UTC, as ``2024-12-12 09:50``."""
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def said(identifier: str, when: str, text: str | None = "Yes.", **fields: object) -> Message:
    """Make a message of Ada's, or by the fields given, posted at ``when``."""
    given = {"author": ADA, "updated": None, "answers": None, "thread": None, **fields}
    return Message(id=identifier, published=at(when), text=text, **given)


def body(*messages: Message, **earlier: Message) -> str:
    """Write the document of 2024-W50 of a room, whose other files each hold one message."""
    periods = {name.replace("_", "-"): (message,) for name, message in earlier.items()}
    room = Conversation(
        id="loader-room",
        title="Loader room",
        type="channel",
        as_of=at("2024-12-14 18:00"),
        url=None,
        periods={**periods, "2024-W50": messages},
        revisions={},
    )
    return room.body("2024-W50", "chat")


def lines_of(text: str) -> list[str]:
    """Give the lines of a body that the program writes for its messages, in order."""
    return [line for line in text.split("\n") if line.startswith("**")]


def test_a_document_is_written_as_the_layout_shows_it() -> None:
    """The layout's example, whole: a group of three, a link to another file, an edit."""
    messages = (
        said("1733997000000", "2024-12-12 09:50", "Loader 4.2 refuses the March file.", author=CY),
        said(
            "1733997600000",
            "2024-12-12 10:00",
            "We keep the old header until January. 🎉",
            author=BO,
            answers="1733503200000",
        ),
        said(
            "1733997840000",
            "2024-12-12 10:04",
            "Then I will patch it here.",
            author=CY,
            updated=at("2024-12-12 10:09"),
            answers="1733997600000",
        ),
    )
    asked = said("1733503200000", "2024-12-06 16:40", "Which header do we keep?")
    assert body(*messages, **{"2024_W49": asked}) == (
        "## 2024-12-12, 09:50 to 10:04\n"
        "\n"
        "**Cy Sample**, 2024-12-12 09:50Z `m1733997000000`:\n"
        "> Loader 4.2 refuses the March file.\n"
        "\n"
        "**Bo Example**, 2024-12-12 10:00Z `m1733997600000`, to [Ada Example, 2024-12-06"
        " 16:40Z](chat:loader-room-2024-W49#1733503200000):\n"
        "> We keep the old header until January. 🎉\n"
        "\n"
        "**Cy Sample**, 2024-12-12 10:04Z `m1733997840000`, edited 2024-12-12 10:09Z,"
        " to Bo Example, 10:00Z (1733997600000):\n"
        "> Then I will patch it here.\n"
    )


def test_a_group_holds_whole_messages_of_one_day_within_its_bound() -> None:
    """A group ends at midnight UTC, and before the message that would take it past its bound.

    The bound counts the messages' lines, their quote marks and the blank line between two,
    and not the heading; a message longer than it is a group alone, whole.
    """
    line = "**Ada Example**, 2024-12-12 09:00Z `m1`:\n> "
    half = BOUND // 2 - len(line) - 1
    fits = said("1", "2024-12-12 09:00", "a" * half)
    for more, texts in ((0, [BOUND]), (1, [BOUND // 2 - 1, BOUND // 2])):
        cut = sections(body(fits, said("2", "2024-12-12 09:01", "b" * (half + more))))
        assert [len(each.body.strip("\n")) for each in cut] == texts, more

    long = "word " * 400 + "end"
    cut = sections(
        body(
            said("1", "2024-12-12 23:58"),
            said("2", "2024-12-12 23:59", long),
            said("3", "2024-12-13 00:00"),
            said("4", "2024-12-13 00:01"),
        )
    )
    assert [each.heading for each in cut] == [
        "2024-12-12, 23:58",
        "2024-12-12, 23:59",
        "2024-12-13, 00:00 to 00:01",
    ]
    assert f"> {long}\n" in cut[1].body


def test_a_heading_gives_the_day_and_the_times_alone() -> None:
    """The first and the last message's times, or the one time, first in the body; no name."""
    two = (said("1", "2024-12-12 09:50"), said("2", "2024-12-12 10:04", author=BO))
    assert body(*two).startswith("## 2024-12-12, 09:50 to 10:04\n\n**Ada")
    assert body(*two[:1]).startswith("## 2024-12-12, 09:50\n\n**Ada")
    same = (two[0], said("2", "2024-12-12 09:50:59"))
    assert body(*same).startswith("## 2024-12-12, 09:50\n\n**Ada")


def test_a_message_line_gives_author_time_mark_edit_and_what_it_answers() -> None:
    """The mark in the message's own line alone, the edit after it, then what it answers.

    What it answers is named without its mark: with its day when that differs, as a link
    when another file holds it, and not at all when no file does. A name's Markdown is
    escaped, and so is a name in a link.
    """
    starred = Author(name="Al *[x]* `B_c`", identity=None, person=True)
    asked = said("9", "2024-12-06 16:40", author=starred)
    messages = (
        said("1", "2024-12-11 08:00", author=starred),
        said("2", "2024-12-12 10:00", answers="1"),
        said("3", "2024-12-12 10:01", answers="2", updated=at("2024-12-13 07:05")),
        said("4", "2024-12-12 10:02", answers="9"),
        said("5", "2024-12-12 10:03", answers="404"),
    )
    escaped = r"Al \*\[x\]\* \`B\_c\`"
    assert lines_of(body(*messages, **{"2024_W49": asked})) == [
        f"**{escaped}**, 2024-12-11 08:00Z `m1`:",
        f"**Ada Example**, 2024-12-12 10:00Z `m2`, to {escaped}, 2024-12-11 08:00Z (1):",
        (
            "**Ada Example**, 2024-12-12 10:01Z `m3`, edited 2024-12-13 07:05Z,"
            " to Ada Example, 10:00Z (2):"
        ),
        (
            f"**Ada Example**, 2024-12-12 10:02Z `m4`, to [{escaped}, 2024-12-06 16:40Z]"
            "(chat:loader-room-2024-W49#9):"
        ),
        "**Ada Example**, 2024-12-12 10:03Z `m5`:",
    ]


def test_a_reply_without_a_parent_names_its_threads_root() -> None:
    """What a message answers comes first, else its thread's root, else that it had one.

    A parent that no file holds leaves the thread to name; a root that none holds is an
    earlier thread.
    """
    root = said("9", "2024-12-06 16:40", author=BO)
    messages = (
        said("1", "2024-12-12 10:00", author=CY),
        said("2", "2024-12-12 10:01", thread="1"),
        said("3", "2024-12-12 10:02", thread="1", answers="2"),
        said("4", "2024-12-12 10:03", thread="9", answers="404"),
        said("5", "2024-12-12 10:04", thread="404"),
    )
    assert [
        line.partition("`, ")[2] for line in lines_of(body(*messages, **{"2024_W49": root}))
    ] == [
        "",
        "in the thread of Cy Sample, 10:00Z (1):",
        "to Ada Example, 10:01Z (2):",
        "in the thread of [Bo Example, 2024-12-06 16:40Z](chat:loader-room-2024-W49#9):",
        "in an earlier thread:",
    ]


def test_a_deleted_message_keeps_its_time() -> None:
    """One line, its author's name where known; a reply names it by its author, or as deleted."""
    messages = (
        said("1", "2024-12-12 10:00", None, author=BO),
        said("2", "2024-12-12 10:01", None, author=None),
        said("3", "2024-12-12 10:02", answers="1"),
        said("4", "2024-12-12 10:03", answers="2"),
    )
    assert lines_of(body(*messages)) == [
        "**Bo Example**, 2024-12-12 10:00Z `m1`: deleted",
        "**A deleted message**, 2024-12-12 10:01Z `m2`: deleted",
        "**Ada Example**, 2024-12-12 10:02Z `m3`, to Bo Example, 10:00Z (1):",
        "**Ada Example**, 2024-12-12 10:03Z `m4`, to a deleted message, 10:01Z (2):",
    ]


@pytest.mark.parametrize(
    ("text", "written"),
    [
        ("one\n\ntwo", "> one\n>\n> two"),
        ("# A title\n```\ncode", "> # A title\n> ```\n> code"),
        ("see `m1` and _m1_, M1 too", "> see `1` and _1_, 1 too"),
        ("m2, xm1, m1x, `m404`", "> 2, xm1, m1x, `m404`"),
        ("`mAbC`, MABC, mabc", "> `AbC`, ABC, abc"),
    ],
    ids=["blank", "markup", "marks", "no mark", "another case"],
)
def test_every_line_of_a_message_is_quoted_and_holds_no_mark(text: str, written: str) -> None:
    """Each line is behind ``>``; the mark of a message that is held loses its ``m``.

    In any case, as the index finds words.
    """
    others = (said("2", "2024-12-12 10:01"), said("AbC", "2024-12-12 10:02"))
    found = body(said("1", "2024-12-12 10:00", text), *others)
    assert found.partition(":\n")[2].startswith(f"{written}\n\n**Ada")
