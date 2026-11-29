"""``completion``: print the code that completes the command in bash and zsh."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import argcomplete

from kb_mcp.kernel.names import PROGRAM, ExitStatus

if TYPE_CHECKING:
    import argparse


def run(arguments: argparse.Namespace) -> ExitStatus:
    """Write argcomplete's script, one for both shells, which runs the command at each Tab."""
    if not arguments.quiet:
        sys.stdout.write(argcomplete.shellcode([PROGRAM]))
    return ExitStatus.OK
