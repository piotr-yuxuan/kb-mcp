"""The conversations' table of settings, ``[sources.chat]``."""

from __future__ import annotations

from pydantic import BaseModel, Field

from kb_mcp.config.settings import TABLE, LocalPath


class ChatTable(BaseModel):
    """The archive of conversations, read in place and never written."""

    model_config = TABLE

    path: LocalPath | None = Field(
        default=None,
        description=(
            "The conversation archive's folder, absolute or under ~, which holds source.json"
            " and a folder for each conversation; read in place, never written."
        ),
    )
