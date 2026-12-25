"""Signing in: what a site gives in my browser is kept, for that site alone."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.sign_in import SignIns
from kb_mcp.world import database

if TYPE_CHECKING:
    from kb_mcp.syncs import Run


def sign_in(run: Run, site: str) -> None:
    """Let me sign in to a site, in a window that the program opens there."""
    headers = run.machine.browser(site)
    with database.opened(run.settings.folder, database.SIGN_INS) as proofs:
        SignIns(proofs, {}).sign_in(site, headers)


def sign_out(run: Run, site: str) -> bool:
    """Remove what proves to a site that it is me, and say whether there was anything."""
    with database.opened(run.settings.folder, database.SIGN_INS) as proofs:
        return SignIns(proofs, {}).sign_out(site)
