"""A transcript's turn groups and notes, each under a heading of its kind (plan 089).

The expectations come from the plan's D2 and the data layout's "The work log", written
by hand: consecutive turns of at most 900 characters of org text, each line's line feed
counted, but a turn longer alone, headed ``Transcript HH:MM: <speakers>``; a stretch of
blank lines unheaded; no heading inside a block or a drawer, nor after a line that names
the element below it; the user's notes outside the quote blocks headed ``Notes`` after a
turn group or before any heading; a bare transcript grouped as its speakers are read,
without ``Notes``; a heading one level below the user's, else level 2; every line kept,
in order. The prepare and pandoc's words run the real pandoc, as
``tests/test_prepare_worklog.py`` does.
"""

from __future__ import annotations

import copy
import re
import time
from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import numpy as np
import pytest

from kb_mcp.mirror import conversions
from kb_mcp.mirror.conversions import Pandoc
from kb_mcp.mirror.markdown import load
from kb_mcp.search.domain.search import sections
from kb_mcp.sources.worklog.fetch.domain import org
from kb_mcp.sources.worklog.fetch.domain.copies import Copies, WorklogCopy
from kb_mcp.sources.worklog.fetch.domain.worklog import speakers
from kb_mcp.sources.worklog.prepare.app.prepare import prepare_worklog
from kb_mcp.sources.worklog.prepare.domain.turn_groups import headed

if TYPE_CHECKING:
    from pathlib import Path

# A quote block of one turn, and the heading of its group at level 2.
BLOCK = ("#+begin_quote", "Alex: x", "#+end_quote")
ALEX = "** Transcript: Alex"
# A heading that headed adds, at any level, and a quote block's delimiter line.
ADDED = re.compile(r"\*+ (?:Transcript(?: [0-9]{1,2}:[0-9]{2})?(?:: .+)?|Notes)")
DELIMITER = re.compile(r"[ \t]*#\+(?:begin|end)_quote.*", re.IGNORECASE)
WORD = re.compile(r"\w+")
SEED, TRANSCRIPTS = 89, 300
# The lines that the generated transcripts are made of; a turn's text is added to some.
POOL = (
    "#+TITLE: Stand-up",
    "#+begin_quote",
    "#+BEGIN_QUOTE :x y",
    "#+end_quote",
    "  #+End_Quote  ",
    "* Agenda",
    "*** Deep",
    "******* Seven",
    "XQ: a note of mine.",
    "Prose without a speaker.",
    "[Capture 2: resumed]",
    ":PROPERTIES:",
    ":END:",
    "SCHEDULED: <2026-10-27 Tue>",
    "# a comment",
    "",
    "[09:31] Alex Example: ",
    "[1:02:03.5] Sam: ",
    "Kim (lead): ",
)
DAY = datetime(2026, 10, 27, tzinfo=UTC)
# Characters of a section of the Markdown, at most, unless it holds one turn alone: a
# group's 900 with each line's > and escapes, and its heading.
SECTION = 1_300


def org_text(*lines: str) -> str:
    """Join lines as an org file holds them, each ending with a line feed."""
    return "".join(f"{line}\n" for line in lines)


def test_transcript_turn_groups_and_notes_are_headed_by_their_kind() -> None:
    """Notes before and between the quote blocks under Notes; each block under Transcript."""
    text = org_text(
        "#+TITLE: Stand-up",
        "XQ: ask about the budget.",
        "#+begin_quote",
        "[09:31] Alex Example: Morning.",
        "[09:32] Sam Sample: Hello.",
        "#+end_quote",
        "XQ: between the captures.",
        "#+BEGIN_QUOTE",
        "[09:50] Kim: Bye.",
        "#+END_QUOTE",
    )
    assert headed(text) == org_text(
        "#+TITLE: Stand-up",
        "** Notes",
        "XQ: ask about the budget.",
        "** Transcript 09:31: Alex Example, Sam Sample",
        "#+begin_quote",
        "[09:31] Alex Example: Morning.",
        "[09:32] Sam Sample: Hello.",
        "#+end_quote",
        "** Notes",
        "XQ: between the captures.",
        "** Transcript 09:50: Kim",
        "#+BEGIN_QUOTE",
        "[09:50] Kim: Bye.",
        "#+END_QUOTE",
    )


@pytest.mark.parametrize(
    ("sizes", "groups"),
    [
        (((300,), (300,), (300,), (300,)), ((0, 1, 2), (3,))),
        (((900,),), ((0,),)),
        (((901,), (10,)), ((0,), (1,))),
        (((100,), (1_000,), (100,)), ((0,), (1,), (2,))),
        (((890,), (10,), (10,)), ((0, 1), (2,))),
        (((500, 400), (10,)), ((0,), (1,))),
        (((300, 300, 300, 300),), ((0,),)),
        (((451,), (451,)), ((0,), (1,))),
        (((449,), (450,)), ((0, 1),)),
    ],
    ids=[
        "three-a-group",
        "at-the-bound",
        "longer-alone",
        "longer-between",
        "to-the-bound",
        "two-lines-a-turn",
        "never-split",
        "line-feeds-counted",
        "line-feeds-within",
    ],
)
def test_turn_groups_hold_at_most_group_characters_but_a_longer_turn(
    sizes: tuple[tuple[int, ...], ...], groups: tuple[tuple[int, ...], ...]
) -> None:
    """A group ends before the turn that would take it past 900 characters; none is split.

    Each turn has its own speaker, then lines that name none, each line of the size given
    with its line feed, which counts: two turns of 451 are 902; a block cut in several is
    closed and opened again.
    """
    names = [f"S{chr(ord('a') + index)}" for index in range(len(sizes))]
    lines = [
        [f"{name}: ".ljust(turn[0] - 1, "x"), *("y" * (size - 1) for size in turn[1:])]
        for name, turn in zip(names, sizes, strict=True)
    ]
    expected = [
        line
        for group in groups
        for line in (
            f"** Transcript: {', '.join(names[index] for index in group)}",
            "#+begin_quote",
            *(line for index in group for line in lines[index]),
            "#+end_quote",
        )
    ]
    text = org_text("#+begin_quote", *(line for turn in lines for line in turn), "#+end_quote")
    assert headed(text) == org_text(*expected)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (("XQ: first.", *BLOCK), ("** Notes", "XQ: first.", ALEX, *BLOCK)),
        (("* Agenda", "XQ: mine.", *BLOCK), ("* Agenda", "XQ: mine.", ALEX, *BLOCK)),
        ((*BLOCK, "XQ: after."), (ALEX, *BLOCK, "** Notes", "XQ: after.")),
        (
            (*BLOCK, "", "XQ: a.", "", "XQ: b.", *BLOCK),
            (ALEX, *BLOCK, "", "** Notes", "XQ: a.", "", "XQ: b.", ALEX, *BLOCK),
        ),
        ((*BLOCK, "* Mine", "XQ: c."), (ALEX, *BLOCK, "* Mine", "XQ: c.")),
        (
            ("*** Deep", *BLOCK, "XQ: d."),
            ("*** Deep", "**** Transcript: Alex", *BLOCK, "**** Notes", "XQ: d."),
        ),
        (
            ("****** Six", *BLOCK, "XQ: e."),
            ("****** Six", "******* Transcript: Alex", *BLOCK, "******* Notes", "XQ: e."),
        ),
        ((*BLOCK, "#hashtag"), (ALEX, *BLOCK, "** Notes", "#hashtag")),
        ((*BLOCK, "#+begin_src python"), (ALEX, *BLOCK, "** Notes", "#+begin_src python")),
        (
            (*BLOCK, "#+caption: the budget", "| 1 |"),
            (ALEX, *BLOCK, "** Notes", "#+caption: the budget", "| 1 |"),
        ),
        ((*BLOCK, ":NOTE:", "XQ: f.", ":END:"), (ALEX, *BLOCK, ":NOTE:", "XQ: f.", ":END:")),
        (("#+name: x", *BLOCK, "XQ: g."), (ALEX, "#+name: x", *BLOCK, "** Notes", "XQ: g.")),
        (
            ("#+attr_html: :width 9", "#+NAME: x", *BLOCK),
            (ALEX, "#+attr_html: :width 9", "#+NAME: x", *BLOCK),
        ),
        ((*BLOCK, ":not a drawer"), (ALEX, *BLOCK, "** Notes", ":not a drawer")),
    ],
    ids=[
        "before-any-heading",
        "under-the-user-s",
        "after-a-group",
        "one-heading-a-stretch",
        "user-s-after-a-group",
        "one-level-below",
        "a-child-below-six",
        "a-tag-is-text",
        "a-block-of-code-is-text",
        "a-caption-is-its-element-s",
        "none-in-a-drawer",
        "a-name-is-its-block-s",
        "names-are-their-block-s",
        "no-drawer-is-text",
    ],
)
def test_notes_between_quote_blocks_take_a_notes_heading(
    lines: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    """After a turn group or before any heading; none under the user's heading."""
    assert headed(org_text(*lines)) == org_text(*expected)


@pytest.mark.parametrize(
    ("quoted", "heading"),
    [
        (("[09:31] Alex: x", "[09:32] Sam: y", "[09:33] Alex: z"), "Transcript 09:31: Alex, Sam"),
        (("[01:02:03.5] Kim: z",), "Transcript 01:02: Kim"),
        (("[9:31] Alex: x",), "Transcript 9:31: Alex"),
        (("[09:31 AM] Alex: x",), "Transcript 09:31: Alex"),
        (("Alex: x", "[10:00] Sam: y"), "Transcript 10:00: Alex, Sam"),
        (("[Capture 2: resumed]", "Alex: x"), "Transcript: Alex"),
        (("[x] Alex: y", "  Kim : z"), "Transcript: Alex, Kim"),
        (("Alex Example: x", "Kim (lead): y"), "Transcript: Alex Example, Kim (lead)"),
        (("DEADLINE: x", "Alex: y"), "Transcript: Alex"),
    ],
    ids=[
        "first-time",
        "seconds",
        "one-digit-hour",
        "after-the-time",
        "first-timed-turn",
        "a-marker-first",
        "no-time",
        "names-as-written",
        "org-s-own-keyword",
    ],
)
def test_a_turn_group_heading_names_its_first_time_and_speakers(
    quoted: tuple[str, ...], heading: str
) -> None:
    """The H:MM or HH:MM that begins a turn's brackets, as written; speakers once, in order."""
    text = org_text("#+begin_quote", *quoted, "#+end_quote")
    assert headed(text) == org_text(f"** {heading}", "#+begin_quote", *quoted, "#+end_quote")


def test_a_bare_transcript_is_grouped_as_speakers_reads_it() -> None:
    """Without quote blocks, turns on any line of text; a stretch ends at a heading; no Notes."""
    lines = (
        "#+TITLE: Payments",
        "#+FILETAGS: :standup:",
        "",
        "Prose before any turn.",
        "Alex: Morning.",
        "Sam: Hi.",
        "* Agenda",
        ":PROPERTIES:",
        ":ID: 1",
        ":END:",
        "DEADLINE: <2026-10-27 Tue>",
        "Kim: x",
        "# a comment",
        "Decision: we wait.",
        "** Detail",
        "Jo: y",
        "* Empty",
    )
    assert headed(org_text(*lines)) == org_text(
        "#+TITLE: Payments",
        "#+FILETAGS: :standup:",
        "",
        "** Transcript: Alex, Sam",
        "Prose before any turn.",
        "Alex: Morning.",
        "Sam: Hi.",
        "* Agenda",
        ":PROPERTIES:",
        ":ID: 1",
        ":END:",
        "DEADLINE: <2026-10-27 Tue>",
        "** Transcript: Kim, Decision",
        "Kim: x",
        "# a comment",
        "Decision: we wait.",
        "** Detail",
        "*** Transcript: Jo",
        "Jo: y",
        "* Empty",
    )
    assert speakers(lines) == ("Alex", "Sam", "Kim", "Decision", "Jo")


@pytest.mark.parametrize(
    ("quoted", "groups"),
    [
        (("y" * 299,) * 5, (3, 2)),
        (("[Capture 2: resumed after the connection dropped]",), (1,)),
    ],
    ids=["by-size", "a-marker-alone"],
)
def test_a_quote_block_without_turns_is_grouped_by_lines(
    quoted: tuple[str, ...], groups: tuple[int, ...]
) -> None:
    """Each line a turn alone, grouped by size, each group under Transcript."""
    starts = [sum(groups[:index]) for index in range(len(groups))]
    expected = [
        line
        for start, size in zip(starts, groups, strict=True)
        for line in ("** Transcript", "#+begin_quote", *quoted[start : start + size], "#+end_quote")
    ]
    assert headed(org_text("#+begin_quote", *quoted, "#+end_quote")) == org_text(*expected)


@pytest.mark.parametrize(
    "line",
    [
        "#+TITLE: x",
        "#+filetags: :a:",
        ":PROPERTIES:",
        ":ID: 1",
        "  :END:",
        "SCHEDULED: <2026-10-27 Tue>",
        "  DEADLINE: <2026-10-28 Wed>",
        "CLOSED: [2026-10-27 Tue 11:00]",
        "CLOCK: [2026-10-27 Tue 09:00]--[2026-10-27 Tue 10:00] =>  1:00",
        "# a comment",
        "#",
        "",
        " \t",
    ],
)
def test_drawers_settings_and_comments_take_no_notes_heading(line: str) -> None:
    """Nor a planning or clock line, nor a blank one: org reads none of them as text."""
    assert headed(org_text(*BLOCK, line)) == org_text(ALEX, *BLOCK, line)
    assert headed(org_text(line, *BLOCK)) == org_text(line, ALEX, *BLOCK)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (
            (*BLOCK, "#+begin_quote", "Sam: y"),
            (ALEX, *BLOCK, "** Notes", "#+begin_quote", "Sam: y"),
        ),
        (
            ("#+begin_quote", "[09:31] Alex: x"),
            ("** Transcript 09:31: Alex", "#+begin_quote", "[09:31] Alex: x"),
        ),
    ],
    ids=["notes-beside-a-block", "a-bare-transcript"],
)
def test_an_unclosed_quote_block_stays_text(
    lines: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    """Notes after a closed block; with none closed, the speech of a bare transcript."""
    assert headed(org_text(*lines)) == org_text(*expected)


def test_a_stretch_of_blank_lines_takes_no_heading() -> None:
    """A quote block of blank lines alone takes no Transcript; the notes after it, Notes."""
    lines = ("#+begin_quote", "", " \t", "#+end_quote", "XQ: a note.")
    assert headed(org_text(*lines)) == org_text(*lines[:4], "** Notes", "XQ: a note.")


# Turns of about 250 characters, so that four make more than a group.
SAID = [f"[09:{minute:02}] {('Alex', 'Sam')[minute % 2]}: {'said ' * 48}" for minute in range(8)]
# Transcripts where a heading could fall inside a block or a drawer, or between an
# element and the line that captions it.
INSIDE = {
    "a-logbook-in-a-bare-transcript": (
        "#+TITLE: Call with Sam",
        "* Call with Sam",
        ":LOGBOOK:",
        "- Note taken on [2026-10-12 Mon 09:00] \\\\",
        "  remember to send the deck",
        ":END:",
        *SAID,
    ),
    "a-drawer-after-a-quote-block": (
        "#+begin_quote",
        *SAID[:4],
        "#+end_quote",
        ":NOTE:",
        "inside drawer text",
        ":END:",
        "#+begin_quote",
        *SAID[4:],
        "#+end_quote",
    ),
    "a-caption-before-a-table": (
        "#+begin_quote",
        *SAID,
        "#+end_quote",
        "#+caption: the budget table",
        "| a | b |",
    ),
    "a-name-before-a-quote-block": ("#+name: x", "#+begin_quote", *SAID, "#+end_quote", "XQ: g."),
    "attributes-before-a-quote-block": (
        "#+attr_html: :width 9",
        "#+name: x",
        "#+begin_quote",
        *SAID,
        "#+end_quote",
    ),
    "a-bare-transcript-in-an-example": ("#+begin_example", *SAID, "#+end_example"),
    "code-in-a-quote-block": (
        "#+begin_quote",
        *SAID[:2],
        "#+begin_src python",
        *(f"def f{number}(x: int) -> int: return x" for number in range(40)),
        "#+end_src",
        *SAID[2:],
        "#+end_quote",
    ),
}


@pytest.mark.parametrize("lines", INSIDE.values(), ids=INSIDE.keys())
def test_no_heading_goes_inside_a_block_a_drawer_or_after_a_caption(
    lines: tuple[str, ...],
) -> None:
    """Pandoc's Markdown holds the same words before and after, but the headings added.

    Org would end the block or the drawer at a heading, or part a table from its caption,
    and pandoc drop what follows; a heading inside an example would stay literal text, so
    each heading added is one of the Markdown's sections.
    """
    parsed = org.read(org_text(*lines))
    text = org.pandoc_input(parsed.declarations, parsed.lines, parsed.keywords, archives=True)
    pandoc = Pandoc.find()
    added = [line for line in headed(text).split("\n") if line not in text.split("\n")]
    words = Counter(word for line in added if ADDED.fullmatch(line) for word in WORD.findall(line))
    markdown = pandoc.org_markdown(headed(text))
    assert Counter(WORD.findall(markdown)) - words == Counter(
        WORD.findall(pandoc.org_markdown(text))
    )
    titles = [line.split(" ", 1)[1] for line in added if ADDED.fullmatch(line)]
    assert set(titles) <= {each.heading for each in sections(markdown)}


def test_a_heading_added_below_level_six_stays_a_child() -> None:
    """An archived heading of level 6 keeps its speech out of the mirror without archives."""
    text = org.pandoc_input(
        (),
        [
            "* Kept",
            "#+begin_quote",
            "Alex: visible words",
            "#+end_quote",
            "****** Old capture :ARCHIVE:",
            "#+begin_quote",
            "Sam: archived words",
            "#+end_quote",
        ],
        org.DEFAULT_KEYWORDS,
        archives=False,
    )
    markdown = Pandoc.find().org_markdown(headed(text))
    assert "visible" in markdown
    assert "archived" not in markdown
    assert "Sam" not in markdown


# Blocks nested in one another, each of its own name, and the seconds they take at most:
# a pass over them, not one over each block's lines.
NESTED, NESTED_S = 20_000, 5


def test_nested_blocks_are_headed_in_time_that_grows_with_them() -> None:
    """Where no heading may go is found once, not once for each block that holds a line."""
    lines = [
        *(f"#+begin_n{number}" for number in range(NESTED)),
        "Alex: x",
        *(f"#+end_n{number}" for number in reversed(range(NESTED))),
    ]
    began = time.perf_counter()
    assert headed(org_text(*lines)) == org_text("** Transcript: Alex", *lines)
    assert time.perf_counter() - began < NESTED_S


def test_headed_keeps_every_line_in_order() -> None:
    """Over seeded transcripts, the lines given are kept in order, with headings between.

    The others are headings of a turn group or of notes, or a quote block's delimiters
    repeated where a block is cut, in pairs.
    """
    rng = np.random.default_rng(SEED)
    for _ in range(TRANSCRIPTS):
        picked = rng.integers(len(POOL), size=int(rng.integers(0, 40)))
        lines = [
            POOL[each] + "w" * int(rng.integers(0, 400))
            if POOL[each].endswith(": ")
            else POOL[each]
            for each in picked
        ]
        text = org_text(*lines)
        found = headed(text).split("\n")
        given = iter(text.split("\n"))
        wanted = next(given)
        added: list[str] = []
        for line in found:
            if line == wanted:
                wanted = next(given, None)
            else:
                added.append(line)
        assert wanted is None, text
        delimiters = [line for line in added if not ADDED.fullmatch(line)]
        assert all(DELIMITER.fullmatch(line) for line in delimiters), text
        assert len(delimiters) % 2 == 0, text


def test_prepare_heads_only_transcripts(tmp_path: Path) -> None:
    """A transcript's Markdown cuts at its Transcript and Notes headings; a meeting's, at none.

    Each section of the transcript's holds at most 1,300 characters, but the one whose
    group is one turn longer than 900 alone.
    """
    # Thirty turns of 165 characters, five to a group, then one of 1,574, alone.
    turns = [
        f"[10:{minute:02}] {('Alex', 'Sam')[minute % 2]}: {'words ' * 25}" for minute in range(30)
    ]
    long = "[10:30] Kim: " + "a long turn, " * 120
    text = org.pandoc_input(
        (),
        [
            "#+TITLE: Payments stand-up",
            "XQ: ask about the budget.",
            "#+begin_quote",
            *turns,
            long,
            "#+end_quote",
            "XQ: between the captures.",
            "#+begin_quote",
            *turns[:5],
            "#+end_quote",
        ],
        org.DEFAULT_KEYWORDS,
        archives=True,
    )
    transcript = WorklogCopy(
        type="transcript",
        id="t-20261027-1",
        title="Payments stand-up",
        status="current",
        labels=(),
        breadcrumb=("transcripts", "current", "2026-10-27 Tue"),
        people=("Alex", "Sam", "Kim"),
        links=(),
        created=DAY,
        updated=DAY,
        file="transcripts/current/2026-10-27 Tue/1.org",
        text=text,
    )
    meeting = copy.replace(
        transcript, type="meeting", id="m-20261027-payments-stand-up", file="todo.org"
    )
    copies = Copies(
        documents={each.id: each for each in (transcript, meeting)}, migrated={}, as_of=None
    )
    pandoc = Pandoc.find()
    converter = pandoc.org_converter()
    with conversions.opened(
        tmp_path / "conversions.sqlite",
        lambda: converter,
        pandoc.org_markdown,
        source="worklog",
        adopted=(),
    ) as cache:
        outcome = prepare_worklog(copies, tmp_path / "docs", cache, source="worklog")
    assert outcome.problems == ()
    (written,) = (tmp_path / "docs" / "worklog" / "transcripts").glob("*.md")
    cut = sections(load(written.read_text("utf-8"), "x")[1])
    kinds = [each.heading.split(" ")[0] for each in cut if each.text.strip()]
    assert kinds == ["Notes", *["Transcript"] * 7, "Notes", "Transcript"]
    longest = [each for each in cut if len(each.text) > SECTION]
    assert [each.heading for each in longest] == ["Transcript 10:30: Kim"]
    (summary,) = (tmp_path / "docs" / "worklog" / "meetings").glob("*.md")
    assert [each.heading for each in sections(load(summary.read_text("utf-8"), "x")[1])] == [""]
