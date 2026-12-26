"""A copy is made again by its next refresh, once this program would make it otherwise."""

from __future__ import annotations

import hashlib
from pathlib import Path

from kb_mcp.search.passages import CUT_BY, Part, cut
from kb_mcp.world.confluence import Confluence
from kb_mcp.world.html import markdown
from kb_mcp.world.jira import Jira

RECORDED = Path(__file__).parent / "fixtures" / "sandbox"
CODE = '<div class="code panel"><div class="codeContent"><pre>ls -l</pre></div></div>'
PANELS = [
    f'<div class="panel"><div class="panelContent">{inside}</div></div>'
    for inside in (f"<p>Stop it.</p>{CODE}<p>Then ask.</p>", CODE, "<ul><li>One</li></ul>")
]
LONG = [
    " ".join(f"Rule {number} says that nobody keeps it." for number in range(100)),
    "\n".join(f"| {number} | Kept. By whom? | for ten years |" for number in range(100)),
    " ".join(f"word{number}" for number in range(400)),
]


def digest(made: list[str]) -> str:
    """Give what tells one way of making these from another."""
    return hashlib.sha256("\0".join(made).encode()).hexdigest()[:12]


def test_what_a_page_is_written_as_goes_with_its_number() -> None:
    """The data layout, `made_by`: where this fails, raise it in both readers, then note both here.

    Else a copy keeps what the program before made of its pages, and an evaluation measures that.
    """
    pages = [path.read_text() for path in sorted(RECORDED.glob("*.html"))]

    made = digest([markdown(page, str) for page in (*pages, *PANELS)])

    assert (Confluence.made_by, Jira.made_by, made) == ("confluence 4", "jira 4", "2eda894e5b66")


def test_how_a_text_is_cut_goes_with_its_number() -> None:
    """The data layout, `cut_by`: where this fails, raise the number in `CUT_BY`, as above."""
    made = digest([one.words for one in cut([Part(text) for text in LONG], "\n\n")])

    assert (CUT_BY.rpartition("(")[2], made) == ("cut 2)", "37141910fc8b")
