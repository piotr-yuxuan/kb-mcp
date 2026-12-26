"""The few settings, from the environment before the file, and the machine that they are read on."""

from __future__ import annotations

import base64
import time
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import platformdirs

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world import browser, files, site

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import httpx

PREFIX = "KB_MCP_"
IN_FILE = ("data_dir", "model", "model_url", "limits")
# What proves who I am comes from the environment of one run alone, and is never kept.
LENT = ("site", "site_email", "site_token")
MODEL = "qwen3-embedding:0.6b"
MODEL_URL = "http://127.0.0.1:11434"
# Of the passages that a question finds: these leave none out.
LIMITS = "0 0"


@dataclass(frozen=True, slots=True)
class Machine:
    """What the program finds around it, so that a test can give it another."""

    environ: Mapping[str, str]
    home: Path
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    wait: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.perf_counter
    transport: httpx.BaseTransport | None = None
    browser: Callable[[str], Mapping[str, str]] = browser.signed_in


@dataclass(frozen=True, slots=True)
class Settings:
    """Where the copy is kept, which model says what texts mean, and what I lend for this run.

    `limits` say how good a passage must be, for the search to read.
    """

    folder: Path
    model: str
    model_url: str
    limits: str = LIMITS
    model_key: str | None = field(default=None, repr=False)
    lent: Mapping[str, Mapping[str, str]] = field(default_factory=dict, repr=False)


def load(machine: Machine, data_dir: str | None = None) -> Settings:
    """Read the settings: an option goes before the environment, and that before the file."""
    said = _file(machine)
    for name in (*IN_FILE, "model_key", *LENT):
        if value := machine.environ.get(PREFIX + name.upper()):
            said[name] = value
    if data_dir is not None:
        said["data_dir"] = data_dir
    folder = said.get("data_dir")
    return Settings(
        folder=files.folder(folder, machine.home) if folder else _own_folder(machine),
        model=said.get("model", MODEL),
        model_url=_server(said.get("model_url", MODEL_URL)),
        limits=said.get("limits", LIMITS),
        model_key=said.get("model_key"),
        lent=_lent(said),
    )


def _file(machine: Machine) -> dict[str, str]:
    folder = machine.environ.get("XDG_CONFIG_HOME") or machine.home / ".config"
    path = Path(folder) / "kb-mcp" / "settings.toml"
    try:
        said = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        message = f"{path} cannot be read ({type(error).__name__}): write it as TOML, or remove it."
        raise RefusedError(message) from None
    for name, value in said.items():
        if name not in IN_FILE or not isinstance(value, str):
            message = (
                f"{path}: {name} is not a setting of this file, which takes {', '.join(IN_FILE)},"
                " each a text. A key or a token goes in the environment alone."
            )
            raise RefusedError(message)
    return said


def _own_folder(machine: Machine) -> Path:
    """Give the folder that the system keeps for a program's data, under the home at hand."""
    usual = platformdirs.user_data_path("kb-mcp")
    if usual.is_relative_to(Path.home()):
        return machine.home / usual.relative_to(Path.home())
    return usual


def _server(said: str) -> str:
    """Give the address of the model's server; localhost becomes the number that it stands for."""
    try:
        split = urlsplit(said)
        port = f":{split.port}" if split.port else ""
        known = split.scheme in {"http", "https"} and split.hostname and "@" not in split.netloc
    except ValueError:
        known = False
    if not known:
        message = (
            f"KB_MCP_MODEL_URL is not an address such as {MODEL_URL}, without a name or a key."
        )
        raise RefusedError(message)
    host = "127.0.0.1" if split.hostname == "localhost" else split.netloc.removesuffix(port)
    return f"{split.scheme}://{host}{port}{split.path.rstrip('/').removesuffix('/v1')}"


def _lent(said: Mapping[str, str]) -> dict[str, dict[str, str]]:
    given = [name for name in LENT if name in said]
    if not given:
        return {}
    if len(given) < len(LENT):
        missing = " and ".join(PREFIX + name.upper() for name in LENT if name not in said)
        message = f"To lend a token for this run, set {missing} too."
        raise RefusedError(message)
    pair = f"{said['site_email']}:{said['site_token']}".encode()
    headers = {"Authorization": f"Basic {base64.b64encode(pair).decode()}"}
    return {site.address(said["site"]): headers}
