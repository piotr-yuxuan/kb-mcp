"""Loading the settings from the file, the environment and the flags, and the guard on places."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import platformdirs

from kb_mcp.config.file import git_root, read_settings_file
from kb_mcp.config.settings import (
    SettingsError,
    environment_values,
    file_values,
    settings_of,
    shared_values,
    unsafe_location,
)
from kb_mcp.kernel.names import PROGRAM

if TYPE_CHECKING:
    from collections.abc import Mapping

    from kb_mcp.config.settings import Loaded, Settings


def default_log_folder() -> Path:
    """Return the user's log folder for this program, as platformdirs places it."""
    return Path(platformdirs.user_log_dir(PROGRAM, appauthor=False))


def load_settings(
    path: Path, flags: Mapping[str, tuple[str, object]], home: Path, model: type[Settings]
) -> Loaded:
    """Read the settings file, the environment and ``flags``, each stronger, and guard the places.

    ``flags`` maps a flag to its setting and its value, None when not given. The data
    directory and the log folder are resolved before the guard, and given so.
    """
    try:
        values = read_settings_file(path)
    except ValueError as error:
        message = f"{path}: not a TOML file"
        raise SettingsError(message) from error
    except OSError as error:
        message = f"{path}: not readable ({type(error).__name__})"
        raise SettingsError(message) from error
    environment, unread = environment_values(os.environ, model)
    below, above, unshared = shared_values(os.environ)
    given = [
        (tuple(setting.split(".")), value, flag, False)
        for flag, (setting, value) in flags.items()
        if value is not None
    ]
    loaded = settings_of(
        [*below, *file_values(values, path.name, model), *environment, *given, *above], home, model
    )
    folder = (loaded.settings.logs.dir or default_log_folder()).resolve()
    logs = loaded.settings.logs.model_copy(update={"dir": folder})
    changed = {"data_dir": loaded.settings.data_dir.resolve(), "logs": logs}
    settings = loaded.settings.model_copy(update=changed)
    places = [("data_dir", part, f"{part.name}: ") for part in settings.parts]
    places = [("data_dir", settings.data_dir, ""), *places, ("logs.dir", settings.logs.dir, "")]
    for setting, place, where in places:
        resolved = place.resolve()
        problem = unsafe_location(resolved, home, git_root(resolved))
        if problem is not None:
            message = f"{setting} ({loaded.layer(setting)}): {where}{problem}"
            raise SettingsError(message)
    return loaded.model_copy(
        update={"settings": settings, "ignored": (*unread, *unshared, *loaded.ignored)}
    )
