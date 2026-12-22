"""The chat connector: the conversations that it reads in place, its table and its preparer."""

from __future__ import annotations

import re

from kb_mcp.sources.declaration import Connector, DocumentType, ScopeType

CHAT = Connector(
    name="chat",
    help="Conversations: an archive that another program writes, read in place, never written",
    scope_types=(
        ScopeType(
            name="conversation",
            key=re.compile(r"(?=.{1,40}\Z)[a-z0-9]+(-[a-z0-9]+)*"),
            enumeration="in place",
            document_types=(DocumentType(name="messages", plural="messages"),),
        ),
    ),
    settings=("path",),
    table_path="kb_mcp.sources.chat.settings:ChatTable",
    preparers=("kb_mcp.sources.chat.prepare",),
)
