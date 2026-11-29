"""The work log's connector: what it reads in place, its table, its fetcher and preparer."""

from __future__ import annotations

from kb_mcp.kernel.names import WORKLOG_SCOPE_TYPE
from kb_mcp.sources.declaration import Connector, DocumentType, ScopeType
from kb_mcp.sources.worklog import WORKLOG_TYPES

WORKLOG = Connector(
    name="worklog",
    help="The user's work log: org files read in place, never written",
    scope_types=(
        ScopeType(
            name=WORKLOG_SCOPE_TYPE,
            key=None,
            enumeration="in place",
            document_types=tuple(
                DocumentType(name=name, plural=each.plural) for name, each in WORKLOG_TYPES.items()
            ),
        ),
    ),
    settings=("path", "archives"),
    table_path="kb_mcp.sources.worklog.settings:WorklogTable",
    preparers=("kb_mcp.sources.worklog.prepare.app.preparer",),
    fetcher="kb_mcp.sources.worklog.fetch.app.fetcher",
)
