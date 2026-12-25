"""Signing in: I do it myself, in a window of my own browser, and the program looks on."""

from __future__ import annotations

import shutil
from contextlib import suppress
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world.site import ACCOUNT
from kb_mcp.world.sources import SITES

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from playwright.sync_api import BrowserContext

# A person needs minutes: a password, a telephone, sometimes a second attempt.
PATIENCE_S = 300
EVERY_S = 2
# Chrome under the names that Linux gives it; elsewhere the driver knows where it is.
NAMES = ("google-chrome-stable", "google-chrome", "chromium")
# Asked from a page of the site itself, of each path until one says who I am.
KNOWS_ME = """async ([paths, account]) => {
  for (const path of paths) {
    const reply = await fetch(path).catch(() => null);
    if (reply?.ok && (await reply.json().catch(() => ({})))[account]) return true;
  }
  return false;
}"""


def signed_in(address: str) -> dict[str, str]:
    """Open a window at a site, wait until it knows me there, and give what proves that it does.

    The window has a profile of its own, which is gone with it: no password can stay in it.
    """
    # Every other command would wait for the driver to load.
    from playwright.sync_api import Error, sync_playwright  # noqa: PLC0415

    named = next(filter(None, map(shutil.which, NAMES)), None)
    which: dict[str, Any] = {"executable_path": named} if named else {"channel": "chrome"}
    with TemporaryDirectory(prefix="kb-mcp-") as profile, sync_playwright() as driver:
        try:
            window = driver.chromium.launch_persistent_context(
                profile,
                headless=False,
                # Some companies have an extension vouch for the machine.
                ignore_default_args=["--disable-extensions"],
                **which,
            )
        except Error:
            message = "Chrome could not be started: install it, or lend a token for each run."
            raise RefusedError(message) from None
        try:
            cookies = known(window, address)
        except Error:
            message = f"The window was closed before {address} knew who you are: sign in again."
            raise RefusedError(message) from None
        finally:
            with suppress(Error):
                window.close()
    return {"Cookie": cookies_for(cookies, address)}


def known(window: BrowserContext, address: str) -> list[Any]:
    """Wait until the site knows who is at the window, and give the cookies that it holds then."""
    from playwright.sync_api import Error  # noqa: PLC0415
    from playwright.sync_api import TimeoutError as TooLateError  # noqa: PLC0415

    page = window.pages[0] if window.pages else window.new_page()
    # The page of whoever checks my identity may take its time: that is no failure.
    with suppress(TooLateError):
        page.goto(f"{address}/wiki/home", wait_until="commit")
    host = urlsplit(address).netloc
    # An account may have one of the products of a site alone.
    asked = [[reader.WHO_I_AM for reader in SITES.values()], ACCOUNT]
    for _ in range(PATIENCE_S // EVERY_S):
        for one in window.pages:
            # A page that is on its way to another cannot be asked: its turn comes again.
            with suppress(Error):
                # Nothing is ever run in the pages of whoever checks my identity.
                if urlsplit(one.url).netloc == host and one.evaluate(KNOWS_ME, asked):
                    return window.cookies()
        # The driver's own wait: a plain sleep would let it hear of no new page.
        page.wait_for_timeout(EVERY_S * 1000)
    message = f"{address} did not know who you are after {PATIENCE_S // 60} minutes: try again."
    raise RefusedError(message)


def cookies_for(cookies: Iterable[Mapping[str, Any]], address: str) -> str:
    """Give the cookies that a browser would show to this site: others may sign in to far more."""
    host = urlsplit(address).netloc
    # One that begins with a dot is meant for all that stands below it, any other for itself alone.
    above = {f".{host}"[at:] for at, one in enumerate(f".{host}") if one == "."}
    mine = {
        one["name"]: one["value"]
        for one in cookies
        if one["value"] and one["domain"] in {host, *above}
    }
    return "; ".join(f"{name}={value}" for name, value in mine.items())
