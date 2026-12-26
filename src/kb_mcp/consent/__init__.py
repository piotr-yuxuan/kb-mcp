"""Consent: no text leaves this machine unless I have said yes in the same run.

`CONCEPT.md`, beside this file, says what the words mean.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from kb_mcp.shared.refused import RefusedError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# How the names of folders begin whose programs send away what they hold, in any case.
SENT_AWAY = (
    "dropbox",
    "onedrive",
    "google drive",
    "googledrive",
    "icloud",
    "nextcloud",
    "owncloud",
    "box sync",
    "megasync",
    "pcloud",
    "proton drive",
    "protondrive",
    "seafile",
    "syncthing",
)
# Those that are named by a word that others may begin with.
SENT_AWAY_WHOLE = frozenset({"box", "mega", "sync"})
# macOS keeps synchronised folders under Library; whether it sends the two others is a setting of
# its own, which nothing here can tell.
MAYBE_SENT_AWAY = ("Desktop", "Documents", "Library/CloudStorage", "Library/Mobile Documents")


class HeldBackError(RefusedError):
    """No text went to a server, which would need my yes."""

    def __init__(self, server: str, why: str) -> None:
        """Say what was held back, and how I would say yes."""
        super().__init__(
            f"no text was sent to {server}: {why}. Only the person whose copy this is"
            f" can say yes to it, for one run, by --send-text-to {server}; or set a model that"
            " runs on this machine."
        )


@dataclass(frozen=True, slots=True)
class Consent:
    """The servers to which I have said yes, in the run under way."""

    yes: frozenset[str] = frozenset()

    def before_sending(self, server: str, hands_on_to: Callable[[], str | None]) -> None:
        """Refuse to send a server text that would leave this machine by it, but for my yes.

        `hands_on_to` finds out whom the server hands text on to: empty for nobody, and nothing
        where it cannot say. A server elsewhere is not even asked that.
        """
        if not is_here(server) and not server.startswith("https://"):
            message = f"no text is ever sent to {server}: others on its way could read it by http."
            raise RefusedError(message)
        if server in self.yes:
            return
        if not is_here(server):
            raise HeldBackError(server, "it is not on this machine")
        whom = hands_on_to()
        if whom is None:
            raise HeldBackError(
                server, "it does not say whether it hands text on to another machine"
            )
        if whom:
            raise HeldBackError(server, f"it hands text on to {whom}")


def is_here(server: str) -> bool:
    """Say whether an address is one of this machine: a name may lead anywhere, a number cannot."""
    try:
        return ipaddress.ip_address(urlsplit(server).hostname or "").is_loopback
    except ValueError:
        return False


def _low(path: Path) -> str:
    """Write a folder in one case, since a Mac opens the same one by either."""
    return f"{path}/".casefold()


def before_keeping(folder: Path, home: Path, followed_by_git: Path | None) -> None:
    """Refuse to keep text in a folder that something else may send away, whatever I say."""
    names = [
        part
        for part in folder.parts
        if part.casefold().startswith(SENT_AWAY) or part.casefold() in SENT_AWAY_WHOLE
    ]
    why = ""
    if followed_by_git is not None:
        why = f"git follows {followed_by_git}, and could push what it holds"
    elif names:
        why = f"{names[0]} is synchronised"
    elif any(_low(folder).startswith(_low(home / name)) for name in MAYBE_SENT_AWAY):
        why = "a Mac may synchronise it with iCloud"
    if why:
        message = (
            f"{folder} never gets a copy of what you can read: {why}. Name another folder with"
            " --data-dir or KB_MCP_DATA_DIR."
        )
        raise RefusedError(message)
