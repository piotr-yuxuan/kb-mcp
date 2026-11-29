"""``doctor``: check the machine, the data directory and each sign-in, by session or token."""

from __future__ import annotations

import pkgutil
import shutil
import sys
from typing import TYPE_CHECKING

from kb_mcp.cli.domain.sources import refusals
from kb_mcp.cli.options.doctor import checked
from kb_mcp.config.settings import values_of
from kb_mcp.kernel.names import ExitStatus, folded
from kb_mcp.sources.stages import Check

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence

    from kb_mcp.config.settings import Loaded, Settings
    from kb_mcp.kernel.names import Detail
    from kb_mcp.sources.declaration import Source


def doctor(settings: Settings, sources: Sequence[Source]) -> list[Check]:
    """Check the machine, then the sources by the checks that their connectors name.

    The sources of one checks' function are checked once, by one call, in the order of the
    first of them; one that its light check refuses fails a check of its own instead, after
    the others.
    """
    found = shutil.which("pandoc")  # The mirror needs it.
    checks = [
        Check(name="python", found=sys.version.split()[0]),
        Check(name="pandoc", found=found)
        if found
        else Check(name="pandoc", found="not found on PATH", state="failed"),
        Check(name="data directory", found=f"{settings.data_dir}: allowed"),
    ]
    refused = refusals(sources, values_of(settings))
    by_checks: dict[str, list[Source]] = {}
    for each in (each for each in sources if each.name not in refused):
        by_checks.setdefault(str(each.connector.checks), []).append(each)
    for path, grouped in by_checks.items():
        checks += pkgutil.resolve_name(path)(settings, tuple(grouped))
    return checks + [Check(name=name, found=why, state="failed") for name, why in refused.items()]


def run(arguments: argparse.Namespace, loaded: Loaded) -> tuple[ExitStatus, list[Check]]:
    """Give each check; exit as the worst of them ends the run: 1 failed, 3 to sign in again.

    A machine that configures no source that signs in, as ``checked`` judges, gets the
    machine's alone.
    """
    checks = doctor(loaded.settings, checked(arguments, values_of(loaded.settings)))
    return folded("done" if each.state == "well" else each.state for each in checks), checks


def text(checks: list[Check], detail: Detail) -> str:
    """Write what the checks not well found, in detail every one, then how many are well."""
    shown = [each for each in checks if detail == "detailed" or each.state != "well"]
    well = sum(each.state == "well" for each in checks)
    return "".join(f"{each.name}: {each.found}\n" for each in shown) + (
        f"{well} of {len(checks)} checks well\n"
    )
