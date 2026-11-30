"""Confluence's and Jira's connectors: what each reads of the site, its table and stages."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from kb_mcp.sources import atlassian
from kb_mcp.sources.declaration import Connector, Option

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from kb_mcp.sources.declaration import Source

SITE, EMAIL, API_TOKEN = SIGN_IN = ("site", "email", "api_token")


def signs_in_by_token(source: Source, settings: Mapping[str, object]) -> bool:
    """Say that a login that names no source leaves one that signs in by an API token."""
    return settings[source.path(API_TOKEN)] is not None


def email_without_token(
    source: Source, _options: object, settings: Mapping[str, object]
) -> dict[str, str]:
    """Without an API token, the browser's session signs in, and an email goes unused."""
    if settings[source.path(API_TOKEN)] is not None:
        return {}
    return {source.path(EMAIL): "without an API token, the browser's session signs in"}


def since_at(text: object, start: datetime) -> str | None:
    """Give --since as a time as of a run's start; not given, it stays a rule: none."""
    return None if text is None else atlassian.moment(str(text), start, SINCE.flag).isoformat()


def until_at(text: object, start: datetime) -> str:
    """Give --until as a time as of a run's start; not given, the period ends at that start."""
    return (start if text is None else atlassian.moment(str(text), start, UNTIL.flag)).isoformat()


SINCE, UNTIL, MAX_FILE_MB = PERIOD = (
    Option(
        flag=atlassian.SINCE_FLAG,
        help="12h, 7d, 6mo, an ISO date or time, or all; by default, each scope's last fetch",
        absolute=since_at,
    ),
    Option(
        flag=atlassian.UNTIL_FLAG,
        help="12h, 7d, or an ISO date or time, excluded; by default, now",
        absolute=until_at,
    ),
    Option(
        flag=atlassian.MAX_FILE_MB_FLAG,
        help=f"the largest file kept, in MiB; {atlassian.DEFAULT_MAX_FILE_MB} by default",
        parse=int,
    ),
)


PREPARER = "kb_mcp.sources.atlassian.prepare"
LOGIN = "kb_mcp.sources.atlassian.fetch.app.login:login"


def period_refused(options: Mapping[str, object]) -> str | None:
    """Refuse a largest file under 1 MB, or an option of the period, by flag, that does not read.

    Whether one reads does not depend on when the run starts, so the epoch stands for it.
    """
    largest = options[MAX_FILE_MB.flag]
    if isinstance(largest, int) and largest < 1:
        return f"{MAX_FILE_MB.flag}: at least 1"
    try:
        for option in (SINCE, UNTIL):
            text = options[option.flag]
            if isinstance(text, str):
                atlassian.moment(text, atlassian.EPOCH, option.flag)
    except atlassian.PeriodError as error:
        return str(error)
    return None


def refused(source: Source, settings: Mapping[str, object]) -> str | None:
    """Refuse a site not set (``Source.unlocated``), then an API token without its email."""
    email = source.path(EMAIL)
    alone = settings[source.path(API_TOKEN)] is not None and settings[email] is None
    return source.unlocated(settings) or (
        f"{email}: not set; an API token signs in with its account's email" if alone else None
    )


def described(
    source: Source, options: Mapping[str, object], settings: Mapping[str, object]
) -> tuple[str, ...]:
    """Say how a source signs in, and where each scope's window starts, by the rule."""
    token = settings[source.path(API_TOKEN)] is not None
    by = "an API token" if token else "the session saved by login"
    return (
        f"source {source.name}: signs in by {by}",
        atlassian.period_rule(since=options[SINCE.flag] is not None),
    )


# What Confluence and Jira share: the site, its sign-in, the period and the stages.
ON_THE_SITE = partial(
    Connector,
    preparers=(PREPARER,),
    fetcher="kb_mcp.sources.atlassian.fetch.app.fetcher",
    location=SITE,
    login=LOGIN,
    left_by_login=signs_in_by_token,
    checks="kb_mcp.sources.atlassian.fetch.app.doctor:checks",
    options=PERIOD,
    refused=refused,
    options_refused=period_refused,
    unapplied=email_without_token,
    described=described,
)
CONFLUENCE = ON_THE_SITE(
    name=atlassian.CONFLUENCE,
    help="Confluence, on the Atlassian site: the pages and blog posts of its spaces,"
    " with their files",
    scope_types=(atlassian.SPACE,),
    settings=("spaces", *SIGN_IN),
    table_path="kb_mcp.sources.atlassian.settings:ConfluenceTable",
)
JIRA = ON_THE_SITE(
    name=atlassian.JIRA,
    help="Jira, on the Atlassian site: the issues of its projects, with their comments and files",
    scope_types=(atlassian.PROJECT,),
    settings=("projects", *SIGN_IN),
    table_path="kb_mcp.sources.atlassian.settings:JiraTable",
)
CONNECTORS = (CONFLUENCE, JIRA)
