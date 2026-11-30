"""Confluence and Jira Cloud: their fetch into the raw store, and their documents from it.

What its declaration, its fetch, its prepare and its settings share, each declared once:
the connectors' names, document types and scope types, and the period that a fetch covers,
documents updated from its start until its end. A connector's name is also that of the
source declared for it. Standard library and the shared declaration alone, as the
declaration, which ``--help`` imports, reads it too (contract G).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kb_mcp.sources.declaration import DocumentType, Option, ScopeType, key_of

# A Confluence space key; a personal space's key begins with a tilde.
SPACE_KEY = re.compile(r"~?[A-Za-z0-9]+")
PROJECT_KEY = re.compile(r"[A-Z][A-Z0-9_]+")
CONFLUENCE = "confluence"
JIRA = "jira"
PAGE = DocumentType(name="page", plural="pages")
BLOGPOST = DocumentType(name="blogpost", plural="blogposts")
FOLDER = DocumentType(name="folder", plural="folders", container=True)
ISSUE = DocumentType(name="issue", plural="issues")
SPACE = ScopeType(
    name="space",
    key=SPACE_KEY,
    enumeration="listed",
    document_types=(PAGE, BLOGPOST, FOLDER),
    option=Option(
        flag="--space",
        help="a space key, in place of the setting's; repeat for more",
        parse=key_of("space", SPACE_KEY),
        setting="spaces",
    ),
)
PROJECT = ScopeType(
    name="project",
    key=PROJECT_KEY,
    enumeration="searched",
    document_types=(ISSUE,),
    option=Option(
        flag="--project",
        help="a project key, in place of the setting's; repeat for more",
        parse=key_of("project", PROJECT_KEY),
        setting="projects",
    ),
    # A search by update time sees no deletion: a week bounds how long a deleted issue
    # stays, at the cost of one listing of the project's issue ids a week.
    whole_read_every=timedelta(days=7),
)

# A length of time in hours, days, weeks, months or years; a month counts 30 days, a year 365.
AGO = re.compile(r"([1-9][0-9]{0,3})(h|d|w|mo|y)")
UNITS = {
    "h": timedelta(hours=1),
    "d": timedelta(days=1),
    "w": timedelta(days=7),
    "mo": timedelta(days=30),
    "y": timedelta(days=365),
}
# Before any content of Atlassian Cloud: the start of a window back to everything, which
# --since all names.
EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
# The longest length of time read: a hundred years, far past the epoch, never past the
# calendar.
LONGEST = timedelta(days=100 * 365)
# How far back a scope never covered starts without --since.
FIRST_FETCH = timedelta(days=7)
# The options of a fetch's period, by flag: from when, until when, the largest file kept.
SINCE_FLAG, UNTIL_FLAG, MAX_FILE_MB_FLAG = "--since", "--until", "--max-file-mb"
# The largest file that a fetch keeps when no --max-file-mb says, in MiB.
DEFAULT_MAX_FILE_MB = 50


class PeriodError(ValueError):
    """A period that cannot be used; the message names the option at fault."""


@dataclass(frozen=True)
class Period:
    """From ``start``, included, to ``end``, excluded; both aware of their offset."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        """Refuse a period that ends before it starts."""
        if not self.start < self.end:
            message = f"{UNTIL_FLAG}: must come after {SINCE_FLAG}"
            raise PeriodError(message)

    def __contains__(self, moment: datetime) -> bool:
        """Say whether a moment falls in the period."""
        return self.start <= moment < self.end


def moment(text: str, now: datetime, option: str) -> datetime:
    """Read ``12h``, ``7d``, ``6mo`` and the like before now, or an ISO date (midnight UTC) or time.

    ``all``, for ``--since`` alone, is the epoch: everything. A time is given in UTC,
    whatever offset it carries, so that the dates searched hold it in every time zone.
    """
    if option == SINCE_FLAG and text == "all":
        return EPOCH
    ago = AGO.fullmatch(text)
    if ago and int(ago[1]) * UNITS[ago[2]] <= LONGEST:
        return now - int(ago[1]) * UNITS[ago[2]]
    try:
        parsed = datetime.fromisoformat(text)
        # A time at the calendar's edge, once in UTC, can fall out of it.
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(UTC)
    except ValueError, OverflowError:
        everything = ", or all" if option == SINCE_FLAG else ""
        message = (
            f"{option}: a length before now (12h, 7d, 2w, 6mo, 1y), an ISO date or time{everything}"
        )
        raise PeriodError(message) from None


def period_rule(*, since: bool) -> str:
    """Say in words where a fetch's windows start, with --since given or not.

    Said before a run, which reads no store yet: the rule, not each scope's window.
    """
    if since:
        return "period: from --since"
    return (
        "period: since each scope's last fetch;"
        f" the last {FIRST_FETCH.days} days for one never fetched"
    )
