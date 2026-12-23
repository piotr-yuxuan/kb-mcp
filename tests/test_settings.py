"""Tests of the settings, their layers, and the guard on where data may live.

Each layer is arranged as a run meets it: a settings file under ``tmp_path``, the
environment by ``monkeypatch``, and flags, all read by ``load_settings``.
"""

from __future__ import annotations

import json
import re
import sys
from ipaddress import IPv4Address
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

import pytest
from pydantic import BaseModel, Field, SecretStr, ValidationError, create_model
from pydantic_core import to_jsonable_python

from kb_mcp.cli.main import main
from kb_mcp.config.load import load_settings
from kb_mcp.config.settings import (
    TABLE,
    Ignored,
    Loaded,
    Settings,
    SettingsError,
    setting_paths,
    settings_model,
    unsafe_location,
)
from kb_mcp.kernel.names import (
    EMBEDDINGS,
    RERANKING,
    TELEMETRY,
    ExitStatus,
    Service,
    loopback,
    refused_endpoint,
)
from kb_mcp.sources.atlassian.settings import ConfluenceTable
from kb_mcp.sources.worklog.settings import WorklogTable
from tests.composed import MODEL

if TYPE_CHECKING:
    from _pytest.capture import CaptureFixture
    from _pytest.monkeypatch import MonkeyPatch

HOME = Path("/home/someone")
FILE = "config.toml"
# Values that no output may hold, as a secret or a value given.
SENTINEL = "sentinel-0c1e5a"
# What a table or a variable under ``sources`` of no known connector is told, by its
# source's name and its layer.
NOT_A_SOURCE = (
    "sources.{name} ({layer}): not a source: a source's name matches [a-z][a-z0-9]*, is"
    " none of assets, blobs, http, https, and its connector, sources.{name}.connector or"
    " its name, is one of chat, confluence, jira, worklog"
)


def loaded_from(
    tmp_path: Path, text: str, flags: dict[str, tuple[str, object]] | None = None
) -> Loaded:
    """Load the settings from a settings file of this text, the environment and flags.

    The home is ``home`` under ``tmp_path``, resolved.
    """
    home = (tmp_path / "home").resolve()
    config = tmp_path / FILE
    config.write_text(text, "utf-8")
    return load_settings(config, flags or {}, home, MODEL)


def toml(value: object) -> str:
    """Write a value as TOML reads it back: a table inline, any other as JSON writes it."""
    if isinstance(value, dict):
        pairs = ", ".join(f"{json.dumps(key)} = {toml(inner)}" for key, inner in value.items())
        return f"{{{pairs}}}"
    return json.dumps(value)


def from_file(tmp_path: Path, values: dict[str, object]) -> Settings:
    """Load the settings from a settings file of these values alone, as ``loaded_from``."""
    text = "".join(f"{json.dumps(key)} = {toml(value)}\n" for key, value in values.items())
    return loaded_from(tmp_path, text).settings


def jira(**values: object) -> dict[str, object]:
    """Give a settings file's values that hold these of Jira's source alone."""
    return {"sources": {"jira": values}}


def user_log_folder(home: Path) -> Path:
    """Give the user's log folder under a home, where the platform keeps it, by plan 016.

    On Linux, without ``XDG_STATE_HOME``, as platformdirs places it.
    """
    return {
        "darwin": home / "Library" / "Logs" / "kb-mcp",
        "linux": home / ".local" / "state" / "kb-mcp" / "log",
    }[sys.platform]


def test_settings_are_normalised(tmp_path: Path) -> None:
    """The site becomes https://<host>, the endpoint loses its trailing slash."""
    settings = from_file(
        tmp_path,
        {
            "data_dir": "~/mirror",
            "model": "hf.co/Qwen/Qwen3-Embedding-0.6B-GGUF:Q8_0",
            "search_mode": "hybrid",
            "embedding_url": "http://127.0.0.1:8080/v1/",
            "sources": {
                "confluence": {"spaces": ["ENG", "~5f1a2b"]},
                "jira": {
                    "projects": ["PAY"],
                    "site": "https://Example.atlassian.net/",
                    "email": "someone@example.invalid",
                },
            },
        },
    )
    assert settings.sources.jira.site == "https://example.atlassian.net"
    assert settings.sources.jira.email == "someone@example.invalid"
    assert settings.data_dir == (tmp_path / "home").resolve() / "mirror"
    assert settings.sources.confluence.spaces == ("ENG", "~5f1a2b")
    assert settings.sources.jira.projects == ("PAY",)
    assert (settings.model, settings.search_mode, settings.embedding_url) == (
        "hf.co/Qwen/Qwen3-Embedding-0.6B-GGUF:Q8_0",
        "hybrid",
        "http://127.0.0.1:8080/v1",
    )
    mirror = Path("/data/mirror")
    parts = Settings(data_dir=mirror).parts
    assert {mirror / "vectors.sqlite", mirror / "conversions.sqlite", mirror / "eval"} <= set(parts)
    assert mirror / "models" not in parts


def test_the_alias_file_is_in_the_data_directory() -> None:
    """The user's aliases are <data>/aliases.toml, by plan 043, and no setting names them."""
    assert Settings(data_dir=Path("/data/mirror")).aliases == Path("/data/mirror/aliases.toml")
    assert not any("alias" in ".".join(path) for path in setting_paths(MODEL))


def test_the_default_embeddings_come_from_ollama_on_this_machine(tmp_path: Path) -> None:
    """Ollama's own address, and the model that plan 018 chose."""
    settings = from_file(tmp_path, {})
    assert (settings.embedding_url, settings.model) == (
        "http://127.0.0.1:11434/v1",
        "qwen3-embedding:0.6b",
    )


def test_by_default_index_cuts_windows_and_search_is_hybrid(tmp_path: Path) -> None:
    """Plan 025: with no file, variable or flag, windows, searched by words and meaning."""
    settings = from_file(tmp_path, {})
    assert (settings.chunking, settings.search_mode) == ("windows", "hybrid")


def test_the_default_data_directory_is_under_the_home(tmp_path: Path) -> None:
    """With nothing set, the data lives in ~/kb-mcp and no site is known."""
    settings = from_file(tmp_path, {})
    home = (tmp_path / "home").resolve()
    assert (settings.sources.jira.site, settings.data_dir) == (None, home / "kb-mcp")
    assert (settings.sources.confluence.spaces, settings.sources.jira.projects) == ((), ())


@pytest.mark.parametrize(
    ("given", "data_dir"),
    [(None, "kb-mcp"), ("~", ""), ("~/mirror", "mirror"), ("/data/mirror", "/data/mirror")],
)
def test_the_data_directory_is_absolute_with_the_home_given_for_the_tilde(
    tmp_path: Path, given: str | None, data_dir: str
) -> None:
    """Data written under a relative path would land below the current directory.

    ``data_dir`` is under the home, or absolute, which ``/`` keeps whole.
    """
    flags = {"--data-dir": ("data_dir", given)}
    settings = loaded_from(tmp_path, "", flags).settings
    assert settings.data_dir == (tmp_path / "home").resolve() / data_dir


def test_no_settings_hold_a_path_under_the_tilde_without_a_home() -> None:
    """Built without the loader's home, the default data directory is refused too."""
    with pytest.raises(ValidationError):
        Settings()
    with pytest.raises(ValidationError):
        Settings(data_dir=Path("~/mirror"))


def test_every_setting_is_described() -> None:
    """Plan 020 writes the settings' reference from these descriptions, at every depth."""
    for path in setting_paths(MODEL):
        model: type[BaseModel] = MODEL
        for name in path[:-1]:
            model = model.model_fields[name].annotation
        assert model.model_fields[path[-1]].description, path


def test_each_setting_is_read_by_its_kind() -> None:
    """Tables and lists are JSON; the token and the embedding key are the secrets.

    The data directory, the log folder and the work log's folder are paths, in which
    ``~`` is the home.
    """
    assert {path: kind for path, kind in setting_paths(MODEL).items() if kind != "value"} == {
        ("data_dir",): "path",
        ("embedding_api_key",): "secret",
        ("logs",): "table",
        ("logs", "dir"): "path",
        ("telemetry",): "table",
        ("rerank",): "table",
        ("sources",): "table",
        ("sources", "confluence"): "table",
        ("sources", "confluence", "spaces"): "list",
        ("sources", "confluence", "api_token"): "secret",
        ("sources", "jira"): "table",
        ("sources", "jira", "projects"): "list",
        ("sources", "jira", "api_token"): "secret",
        ("sources", "chat"): "table",
        ("sources", "chat", "path"): "path",
        ("sources", "worklog"): "table",
        ("sources", "worklog", "path"): "path",
    }


@pytest.mark.parametrize(
    ("annotation", "kind"),
    [
        (tuple[str, ...] | None, "list"),
        (Annotated[SecretStr, Field(min_length=1)] | None, "secret"),
        (Literal["a", "b"] | None, "value"),
        (Annotated[Path, Field(description="a path")], "path"),
        (tuple[Annotated[str, Field(min_length=1)], ...], "list"),
        (tuple[Literal["a", "b"], ...], "list"),
        (tuple[Annotated[Literal["a", "b"], Field(description="a choice")], ...] | None, "list"),
    ],
)
def test_a_setting_s_kind_is_seen_through_none_and_annotated(annotation: object, kind: str) -> None:
    """A setting that may be None, or carries rules, is read as its type is."""
    model = create_model("Table", setting=(annotation, None))
    assert setting_paths(model) == {("setting",): kind}


@pytest.mark.parametrize(
    "annotation",
    [
        list[str],
        frozenset[str],
        dict[str, str],
        ConfluenceTable | None,
        SecretStr | int,
        tuple[int, ...],
        tuple[Path, ...],
        tuple[SecretStr, ...],
        tuple[str, int],
        tuple[str | None, ...],
        tuple[Literal[1, 2], ...],
        tuple[Annotated[int, Field(ge=0)], ...],
    ],
)
def test_a_setting_of_a_type_that_has_no_kind_is_refused(annotation: object) -> None:
    """Read as text, a list would not be parsed as JSON, and a secret taken from the file.

    A list is of text, each item as it is shown: a number or a path would not join, and a
    path would keep its ``~``, and pass the rules of a path's setting.
    """
    model = create_model("Table", setting=(annotation, None))
    with pytest.raises(TypeError, match="a type that has no kind"):
        setting_paths(model)


def test_each_source_s_table_is_composed_under_sources_in_name_order(tmp_path: Path) -> None:
    """Plan 030: ``[sources.<name>]``, in name order, with the core's settings in theirs.

    Plan 059: each table ends with ``connector``, which names its connector.
    """
    model = settings_model(
        {"worklog": ("worklog", WorklogTable), "confluence": ("confluence", ConfluenceTable)}
    )
    assert list(model.model_fields) == list(Settings.model_fields)
    assert [path for path in setting_paths(model) if path[0] == "sources"] == [
        ("sources",),
        ("sources", "confluence"),
        ("sources", "confluence", "spaces"),
        ("sources", "confluence", "site"),
        ("sources", "confluence", "email"),
        ("sources", "confluence", "api_token"),
        ("sources", "confluence", "connector"),
        ("sources", "worklog"),
        ("sources", "worklog", "path"),
        ("sources", "worklog", "archives"),
        ("sources", "worklog", "connector"),
    ]
    config = tmp_path / FILE
    config.write_text(
        '[sources.worklog]\narchives = false\n[sources.confluence]\nspaces = ["MFS"]\n', "utf-8"
    )
    settings = load_settings(config, {}, (tmp_path / "home").resolve(), model).settings
    assert (settings.sources.confluence.spaces, settings.sources.worklog.archives) == (
        ("MFS",),
        False,
    )


def test_a_source_s_table_with_a_type_that_has_no_kind_is_refused_naming_it() -> None:
    """Refused as the model is composed, before any value is read, naming the source."""
    table = create_model("Memo", folder=(list[str], []))
    with pytest.raises(TypeError, match=r"^sources\.memo: a setting of a type that has no kind"):
        settings_model({"memo": ("memo", table)})


def test_a_table_inside_a_source_s_table_is_refused_naming_it() -> None:
    """Plan 030: a source's settings are values, each shown, given and judged by its path."""
    inner = create_model("Inner", value=(str, "a"), __config__=TABLE)
    table = create_model("Outer", first=(str | None, None), inner=(inner, inner()))
    with pytest.raises(TypeError, match=r"^sources\.outer: a table inside a table: inner$"):
        settings_model({"outer": ("outer", table)})


@pytest.mark.parametrize(
    ("values", "named"),
    [
        ({"sight": "https://x.atlassian.net"}, "sight (config.toml): not a setting"),
        ({"sources": {"jira": {"projets": ["PLAT"]}}}, "sources.jira.projets (config.toml):"),
        ({"sources": {"worklog": {"spaces": []}}}, "sources.worklog.spaces (config.toml):"),
        ({"unknown": {}}, "unknown (config.toml): not a setting"),
        ({"sources": {"gitlab": {}}}, "sources.gitlab (config.toml): not a source"),
        (jira(site="http://x.atlassian.net"), "sources.jira.site (config.toml):"),
        (jira(site="https://user@x.atlassian.net"), "sources.jira.site (config.toml):"),
        (jira(site="https://x.atlassian.net/wiki"), "sources.jira.site (config.toml):"),
        (
            jira(site="https://["),
            "sources.jira.site (config.toml): an https address with a host name alone",
        ),
        *(
            (jira(site=site), "sources.jira.site (config.toml): an https address with a host")
            for site in ("https://..", "https://.", "https://x..atlassian.net", "https://-x.net")
        ),
        ({"data_dir": 3}, "data_dir (config.toml):"),
        ({"data_dir": "relative/path"}, "data_dir (config.toml): an absolute path"),
        ({"data_dir": "~/mirror\0"}, "data_dir (config.toml):"),
        ({"data_dir": "~someone/mirror"}, "data_dir (config.toml):"),
        (
            {"sources": {"confluence": {"spaces": "ENG"}}},
            "sources.confluence.spaces (config.toml):",
        ),
        (
            {"sources": {"confluence": {"spaces": ["ENG", "not a key"]}}},
            "sources.confluence.spaces.1 (config.toml): a space key",
        ),
        ({"sources": {"jira": {"projects": ["pay"]}}}, "sources.jira.projects.0 (config.toml)"),
        ({"sources": {"jira": 3}}, "sources.jira (config.toml):"),
        ({"model": "../elsewhere"}, "model (config.toml):"),
        ({"model": ["bge-small-en-v1.5"]}, "model (config.toml):"),
        ({"model": "qwen3 embedding"}, "model (config.toml):"),
        ({"model": "a" * 129}, "model (config.toml): the name of an embedding model, such as"),
        ({"embedding_url": "http://user@127.0.0.1:11434/v1"}, "embedding_url (config.toml):"),
        ({"embedding_url": "http://127.0.0.1:11434/v1?key=1"}, "embedding_url (config.toml):"),
        ({"embedding_url": "http://127.0.0.1:11434/v1#here"}, "embedding_url (config.toml):"),
        ({"embedding_url": "http://127.0.0.1:port/v1"}, "embedding_url (config.toml):"),
        ({"embedding_url": "http://127.0.0.1:0/v1"}, "embedding_url (config.toml):"),
        ({"embedding_url": "http://[::1/v1"}, "embedding_url (config.toml):"),
        ({"embedding_url": "ftp://127.0.0.1/v1"}, "embedding_url (config.toml):"),
        ({"embedding_url": "http:///v1"}, "embedding_url (config.toml):"),
        ({"embedding_url": 11434}, "embedding_url (config.toml):"),
        ({"search_mode": "fuzzy"}, "search_mode (config.toml):"),
        ({"logs": {"dir": "relative/logs"}}, "logs.dir (config.toml): an absolute path"),
        ({"logs": "~/logs"}, "logs (config.toml):"),
    ],
)
def test_unusable_settings_are_refused_by_name_and_layer(
    tmp_path: Path, values: dict[str, object], named: str
) -> None:
    """Each refusal names the setting at fault and the layer that gave it."""
    with pytest.raises(SettingsError, match=re.escape(named)):
        from_file(tmp_path, values)


@pytest.mark.parametrize(
    ("given", "endpoint"),
    [
        ("http://127.0.0.1:4318", "http://127.0.0.1:4318"),
        ("http://127.0.0.1:4318/", "http://127.0.0.1:4318"),
        ("HTTP://127.1.2.3:4318", "http://127.1.2.3:4318"),
        ("http://[::1]:4318", "http://[::1]:4318"),
    ],
)
def test_telemetry_s_endpoint_is_an_http_address_of_this_machine(
    tmp_path: Path, given: str, endpoint: str
) -> None:
    """A literal address of this machine, with a port, which OTLP's paths follow."""
    settings = from_file(tmp_path, {"telemetry": {"endpoint": given}})
    assert settings.telemetry.endpoint == endpoint


def test_telemetry_is_off_by_default(tmp_path: Path) -> None:
    """No endpoint is set, so nothing is sent anywhere."""
    assert from_file(tmp_path, {}).telemetry.endpoint is None


# What telemetry's endpoint off this machine, or not written as its address, is told.
TELEMETRY_ELSEWHERE = (
    "telemetry.endpoint (config.toml): not an address of this machine, where what a run"
    " records would go; write 127.0.0.1 for this one"
)
TELEMETRY_FORM = (
    "telemetry.endpoint (config.toml): not an http address with a port and no path, such"
    " as http://127.0.0.1:4318"
)


@pytest.mark.parametrize(
    ("given", "refusal"),
    [
        ("http://localhost:4318", TELEMETRY_ELSEWHERE),
        ("http://192.0.2.1:4318", TELEMETRY_ELSEWHERE),
        ("http://user@127.0.0.1:4318", TELEMETRY_FORM),
        ("https://127.0.0.1:4318", TELEMETRY_FORM),
        ("http://127.0.0.1", TELEMETRY_FORM),
        ("http://127.0.0.1:4318/v1/traces", TELEMETRY_FORM),
        ("http://127.0.0.1:4318?key=1", TELEMETRY_FORM),
        ("http://127.0.0.1:4318#here", TELEMETRY_FORM),
        ("http://127.0.0.1:0", TELEMETRY_FORM),
        ("http://[::1:4318", TELEMETRY_FORM),
        ("127.0.0.1:4318", TELEMETRY_FORM),
    ],
)
def test_telemetry_s_endpoint_elsewhere_or_with_more_than_its_address_is_refused(
    tmp_path: Path, given: str, refusal: str
) -> None:
    """Telemetry holds titles and queries: this machine alone, written as an address.

    Named, the setting and its layer, with why, never its value.
    """
    with pytest.raises(SettingsError) as refused:
        from_file(tmp_path, {"telemetry": {"endpoint": given}})
    assert str(refused.value) == refusal


def test_an_empty_table_of_settings_leaves_them_at_their_defaults(tmp_path: Path) -> None:
    """``[sources.jira]`` with nothing under it yet is a table of the settings."""
    assert from_file(tmp_path, {"sources": {"jira": {}}}).sources.jira.projects == ()


def test_an_empty_table_gives_each_setting_under_it_and_none_other(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Each at its default, by the table's layer, so that it replaces a weaker value there.

    The stronger layer is the variable of ``sources``, an empty object.
    """
    stronger = "KB_MCP_SOURCES"
    monkeypatch.setenv(stronger, "{}")
    loaded = loaded_from(tmp_path, 'model = "tiny"\n[sources.confluence]\nspaces = ["ENG"]\n')
    assert loaded.settings.sources.confluence.spaces == ()
    under = [path for path, kind in setting_paths(MODEL).items() if path[0] == "sources"]
    assert loaded.layers == {
        "model": FILE,
        **{".".join(path): stronger for path in under if setting_paths(MODEL)[path] != "table"},
    }
    assert loaded.ignored == (
        Ignored(setting="sources.confluence.spaces", layer=FILE, why=f"replaced by {stronger}"),
    )
    assert loaded.replaced == {"sources.confluence.spaces"}


def test_a_value_replacing_an_empty_table_s_default_replaces_no_value_given(
    tmp_path: Path,
) -> None:
    """The table's layer wrote none: the stronger value is its setting's, nothing ignored."""
    flags = {"--project": ("sources.jira.projects", ["PRB"])}
    loaded = loaded_from(tmp_path, "[sources.jira]\n", flags)
    assert loaded.settings.sources.jira.projects == ("PRB",)
    assert loaded.layers == {
        "sources.jira.projects": "--project",
        **{f"sources.jira.{key}": FILE for key in ("site", "email", "api_token", "connector")},
    }
    assert loaded.ignored == ()
    assert loaded.replaced == frozenset()


def test_connector_at_the_top_is_not_a_setting_rather_than_moved(tmp_path: Path) -> None:
    """Every source's table holds ``connector``, which no settings file held at its top."""
    with pytest.raises(SettingsError, match=re.escape(f"connector ({FILE}): not a setting")):
        loaded_from(tmp_path, 'connector = "jira"\n')


@pytest.mark.parametrize("key", ["_cli_parse_args", "_env_file", "DATA_DIR", "unknown"])
def test_the_model_refuses_a_key_that_names_no_setting_whatever_its_layer(
    tmp_path: Path, key: str
) -> None:
    """A key that names no setting is refused, from any layer, never taken as an option.

    Here the layer is a flag named ``a layer``.
    """
    with pytest.raises(SettingsError, match=re.escape(f"{key} (a layer):")):
        loaded_from(tmp_path, "", {"a layer": (key, "/etc/passwd")})


def test_a_refusal_never_holds_the_value(tmp_path: Path) -> None:
    """The setting and its layer are named; what the layer held is not."""
    with pytest.raises(SettingsError) as refused:
        from_file(tmp_path, jira(site="https://secret-host.example.invalid/wiki"))
    assert "secret-host" not in str(refused.value)


def test_the_layer_of_a_path_that_names_no_setting_is_refused(tmp_path: Path) -> None:
    """A misspelt path would otherwise name the default layer, silently."""
    with pytest.raises(KeyError):
        loaded_from(tmp_path, "").layer("sources.confluence.spacez")


def test_a_stronger_layer_replaces_a_weaker_one_and_the_weaker_is_ignored(
    tmp_path: Path,
) -> None:
    """A flag wins over the file; the file's value is recorded as replaced."""
    flags = {"--a-flag": ("sources.jira.site", "https://flag.example.invalid")}
    loaded = loaded_from(tmp_path, '[sources.jira]\nsite = "https://file.example.invalid"\n', flags)
    assert loaded.settings.sources.jira.site == "https://flag.example.invalid"
    assert loaded.layers == {"sources.jira.site": "--a-flag"}
    assert loaded.ignored == (
        Ignored(setting="sources.jira.site", layer=FILE, why="replaced by --a-flag"),
    )


def test_a_stronger_list_replaces_a_weaker_one_whole(tmp_path: Path) -> None:
    """A list is never joined to another: the flag's spaces are all the spaces."""
    flags = {"--space": ("sources.confluence.spaces", ["MFS"])}
    loaded = loaded_from(tmp_path, '[sources.confluence]\nspaces = ["ENG", "OPS"]\n', flags)
    assert loaded.settings.sources.confluence.spaces == ("MFS",)
    assert loaded.layers == {"sources.confluence.spaces": "--space"}
    assert loaded.ignored == (
        Ignored(setting="sources.confluence.spaces", layer=FILE, why="replaced by --space"),
    )


def test_a_value_replaces_a_weaker_table_above_or_below_it(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """A value at a table's place replaces the values under it, and the reverse.

    The variable of ``sources`` gives Jira's table a value, which no rule checks once
    the flag's projects, under it, have replaced it.
    """
    stronger, strongest = "KB_MCP_SOURCES", "--project"
    monkeypatch.setenv(stronger, '{"jira": 3}')
    flags = {strongest: ("sources.jira.projects", ["PRB"])}
    loaded = loaded_from(tmp_path, '[sources.jira]\nprojects = ["PLAT"]\n', flags)
    assert loaded.settings.sources.jira.projects == ("PRB",)
    assert loaded.ignored == (
        Ignored(setting="sources.jira.projects", layer=FILE, why=f"replaced by {stronger}"),
        Ignored(setting="sources.jira", layer=stronger, why=f"replaced by {strongest}"),
    )


def test_the_loader_takes_the_file_then_the_flags_and_makes_the_home_s_path(
    tmp_path: Path,
) -> None:
    """The flags given override the file; one not given leaves it; ~ is the home given."""
    home = (tmp_path / "home").resolve()
    config = tmp_path / "work.toml"
    config.write_text(
        'data_dir = "~/from-file"\n'
        '[sources.jira]\nsite = "https://file.example.invalid"\nprojects = ["PLAT"]\n',
        "utf-8",
    )
    loaded = load_settings(
        config,
        {
            "--data-dir": ("data_dir", "~/from-flag"),
            "--a-flag": ("sources.jira.site", None),
            "--project": ("sources.jira.projects", ["PRB", "PAY"]),
        },
        home,
        MODEL,
    )
    assert loaded.settings.data_dir == home / "from-flag"
    assert loaded.settings.sources.jira.site == "https://file.example.invalid"
    assert loaded.settings.sources.jira.projects == ("PRB", "PAY")
    assert loaded.layers == {
        "sources.jira.site": "work.toml",
        "data_dir": "--data-dir",
        "sources.jira.projects": "--project",
    }
    assert set(loaded.ignored) == {
        Ignored(setting="data_dir", layer="work.toml", why="replaced by --data-dir"),
        Ignored(setting="sources.jira.projects", layer="work.toml", why="replaced by --project"),
    }


def test_the_log_folder_is_the_user_s_unless_one_is_set(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """By default where the platform keeps the user's logs, an empty table too; else as set.

    ``~`` in the one set is the home.
    """
    home = (tmp_path / "home").resolve()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    by_default = loaded_from(tmp_path, "")
    assert by_default.settings.logs.dir == user_log_folder(home)
    assert by_default.layer("logs.dir") == "default"
    empty = loaded_from(tmp_path, "[logs]\n")
    assert empty.settings.logs.dir == user_log_folder(home)
    assert empty.layer("logs.dir") == FILE
    assert loaded_from(tmp_path, '[logs]\ndir = "~/logs"\n').settings.logs.dir == home / "logs"


def test_an_unsafe_place_is_a_settings_error(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """The guard on places refuses as any setting is refused: its setting, its layer, why.

    A data directory under a folder that may be synchronised is refused naming the
    variable that gave it. The user's log folder passes the guard too: a home inside a
    git working tree holds it, refused naming the default layer.
    """
    monkeypatch.setenv("KB_MCP_DATA_DIR", "~/Documents/mirror")
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value) == (
        "data_dir (KB_MCP_DATA_DIR): under ~/Documents, which may be synchronised"
    )
    (tmp_path / "repository" / ".git").mkdir(parents=True)
    home = (tmp_path / "repository" / "home").resolve()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    elsewhere = {"--data-dir": ("data_dir", str(tmp_path / "data"))}
    with pytest.raises(SettingsError, match=r"^logs\.dir \(default\): inside the git"):
        load_settings(tmp_path / FILE, elsewhere, home, MODEL)


def test_opentelemetry_s_endpoint_is_a_layer_below_the_file(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Shared by other programs, it gives the endpoint that no setting gives, named.

    The file's, then the variable's, replace it, and it is said to be replaced.
    """
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4317")
    shared = loaded_from(tmp_path, "")
    assert shared.settings.telemetry.endpoint == "http://127.0.0.1:4317"
    assert shared.layers == {"telemetry.endpoint": "OTEL_EXPORTER_OTLP_ENDPOINT"}
    assert shared.ignored == ()

    text = '[telemetry]\nendpoint = "http://127.0.0.1:4318"\n'
    from_the_file = loaded_from(tmp_path, text)
    assert from_the_file.settings.telemetry.endpoint == "http://127.0.0.1:4318"
    assert from_the_file.layers == {"telemetry.endpoint": FILE}
    assert from_the_file.ignored == (
        Ignored(
            setting="telemetry.endpoint",
            layer="OTEL_EXPORTER_OTLP_ENDPOINT",
            why=f"replaced by {FILE}",
        ),
    )

    variable = "KB_MCP_TELEMETRY__ENDPOINT"
    monkeypatch.setenv(variable, "http://127.0.0.1:4319")
    from_the_variable = loaded_from(tmp_path, text)
    assert from_the_variable.settings.telemetry.endpoint == "http://127.0.0.1:4319"
    assert from_the_variable.layers == {"telemetry.endpoint": variable}


@pytest.mark.parametrize(
    "given",
    [
        "http://localhost:4318",
        f"http://{SENTINEL}.example.invalid:4318",
        f"http://{SENTINEL}@127.0.0.1:4318",
        "https://127.0.0.1:4318",
        "http://127.0.0.1:4318/v1/traces",
        "",
    ],
)
def test_opentelemetry_s_endpoint_that_the_setting_would_refuse_is_ignored(
    tmp_path: Path, monkeypatch: MonkeyPatch, given: str
) -> None:
    """Said, with what it must be, never its value; telemetry stays off, or as set."""
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", given)
    loaded = loaded_from(tmp_path, "")
    assert loaded.settings.telemetry.endpoint is None
    assert loaded.layers == {}
    (ignored,) = loaded.ignored
    assert (ignored.setting, ignored.layer) == ("telemetry.endpoint", "OTEL_EXPORTER_OTLP_ENDPOINT")
    assert ignored.why.startswith("not an ")
    assert SENTINEL not in ignored.why
    text = '[telemetry]\nendpoint = "http://127.0.0.1:4318"\n'
    assert loaded_from(tmp_path, text).settings.telemetry.endpoint == "http://127.0.0.1:4318"


@pytest.mark.parametrize("disabled", ["true", "TRUE", " True\n"])
def test_opentelemetry_disabled_leaves_telemetry_s_endpoint_unset_whatever_gave_it(
    tmp_path: Path, monkeypatch: MonkeyPatch, disabled: str
) -> None:
    """``OTEL_SDK_DISABLED``, true as the SDK reads it, is above every layer.

    The values it replaces are said to be, the file's and the variables' alike.
    """
    monkeypatch.setenv("OTEL_SDK_DISABLED", disabled)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4317")
    loaded = loaded_from(tmp_path, '[telemetry]\nendpoint = "http://127.0.0.1:4318"\n')
    assert loaded.settings.telemetry.endpoint is None
    assert loaded.layers == {"telemetry.endpoint": "OTEL_SDK_DISABLED"}
    assert loaded.ignored == (
        Ignored(
            setting="telemetry.endpoint",
            layer="OTEL_EXPORTER_OTLP_ENDPOINT",
            why=f"replaced by {FILE}",
        ),
        Ignored(setting="telemetry.endpoint", layer=FILE, why="replaced by OTEL_SDK_DISABLED"),
    )


@pytest.mark.parametrize("enabled", ["false", "1", "yes", ""])
def test_opentelemetry_disabled_by_any_other_value_leaves_telemetry_on(
    tmp_path: Path, monkeypatch: MonkeyPatch, enabled: str
) -> None:
    """OpenTelemetry's specification takes any value but true as false, so does the SDK."""
    monkeypatch.setenv("OTEL_SDK_DISABLED", enabled)
    loaded = loaded_from(tmp_path, '[telemetry]\nendpoint = "http://127.0.0.1:4318"\n')
    assert loaded.settings.telemetry.endpoint == "http://127.0.0.1:4318"
    assert loaded.ignored == ()


def test_each_layer_wins_over_the_weaker_and_the_weaker_is_ignored(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The file, then the variable, then the flag: each wins and names its layer.

    The value replaced is recorded as ignored, with what replaced it.
    """
    text = '[sources.jira]\nsite = "https://file.example.invalid"\n'
    site, variable = "sources.jira.site", "KB_MCP_SOURCES__JIRA__SITE"
    from_the_file = loaded_from(tmp_path, text)
    assert from_the_file.settings.sources.jira.site == "https://file.example.invalid"
    assert from_the_file.layers[site] == FILE
    assert from_the_file.ignored == ()

    monkeypatch.setenv(variable, "https://variable.example.invalid")
    from_the_variable = loaded_from(tmp_path, text)
    assert from_the_variable.settings.sources.jira.site == "https://variable.example.invalid"
    assert from_the_variable.layers[site] == variable
    assert from_the_variable.ignored == (
        Ignored(setting=site, layer=FILE, why=f"replaced by {variable}"),
    )

    from_the_flag = loaded_from(
        tmp_path, text, {"--a-flag": (site, "https://flag.example.invalid")}
    )
    assert from_the_flag.settings.sources.jira.site == "https://flag.example.invalid"
    assert from_the_flag.layers[site] == "--a-flag"
    assert set(from_the_flag.ignored) == {
        Ignored(setting=site, layer=FILE, why=f"replaced by {variable}"),
        Ignored(setting=site, layer=variable, why="replaced by --a-flag"),
    }


def test_a_list_from_the_environment_replaces_the_file_s_whole(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The variable's projects are all the projects, in JSON."""
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__PROJECTS", '["PRB"]')
    loaded = loaded_from(tmp_path, '[sources.jira]\nprojects = ["PLAT", "PAY"]\n')
    assert loaded.settings.sources.jira.projects == ("PRB",)
    assert loaded.layers["sources.jira.projects"] == "KB_MCP_SOURCES__JIRA__PROJECTS"


def test_each_setting_s_variable_gives_its_value_and_names_its_layer(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Every setting that is no table has a variable: the prefix, then its path."""
    given = {
        "KB_MCP_SOURCES__JIRA__SITE": "https://variable.example.invalid",
        "KB_MCP_SOURCES__JIRA__EMAIL": "someone@example.invalid",
        "KB_MCP_SOURCES__JIRA__API_TOKEN": SENTINEL,
        "KB_MCP_DATA_DIR": "~/from-variable",
        "KB_MCP_MODEL": "bge-m3",
        "KB_MCP_SEARCH_MODE": "hybrid",
        "KB_MCP_EMBEDDING_URL": "http://127.0.0.1:8080/v1",
        "KB_MCP_EMBEDDING_API_KEY": f"{SENTINEL}-key",
        "KB_MCP_SOURCES__CONFLUENCE__SPACES": '["ENG"]',
        "KB_MCP_SOURCES__JIRA__PROJECTS": '["PRB", "PAY"]',
        "KB_MCP_LOGS__DIR": "~/logs",
        "KB_MCP_TELEMETRY__ENDPOINT": "http://127.0.0.1:4318",
    }
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    loaded = loaded_from(tmp_path, "")
    settings = loaded.settings
    account = settings.sources.jira
    assert (account.site, account.email, settings.model, settings.search_mode) == (
        "https://variable.example.invalid",
        "someone@example.invalid",
        "bge-m3",
        "hybrid",
    )
    assert settings.data_dir == (tmp_path / "home" / "from-variable").resolve()
    assert settings.embedding_url == "http://127.0.0.1:8080/v1"
    assert account.api_token is not None
    assert account.api_token.get_secret_value() == SENTINEL
    assert settings.embedding_api_key is not None
    assert settings.embedding_api_key.get_secret_value() == f"{SENTINEL}-key"
    assert settings.sources.confluence.spaces == ("ENG",)
    assert settings.sources.jira.projects == ("PRB", "PAY")
    assert settings.logs.dir == (tmp_path / "home" / "logs").resolve()
    assert settings.telemetry.endpoint == "http://127.0.0.1:4318"
    assert loaded.layers == {
        name.removeprefix("KB_MCP_").lower().replace("__", "."): name for name in given
    }
    assert loaded.ignored == ()


def test_a_table_from_the_environment_is_a_json_object(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """At the top or below it; each value it gives names its variable."""
    monkeypatch.setenv("KB_MCP_SOURCES", '{"confluence": {"spaces": ["ENG"]}}')
    loaded = loaded_from(tmp_path, "")
    assert loaded.settings.sources.confluence.spaces == ("ENG",)
    assert loaded.layers["sources.confluence.spaces"] == "KB_MCP_SOURCES"
    monkeypatch.delenv("KB_MCP_SOURCES")
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA", '{"projects": ["PRB"]}')
    loaded = loaded_from(tmp_path, "")
    assert loaded.settings.sources.jira.projects == ("PRB",)
    assert loaded.layers["sources.jira.projects"] == "KB_MCP_SOURCES__JIRA"


def test_an_empty_table_from_the_environment_replaces_the_file_s_values_under_it(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """``{}`` leaves the table's settings at their defaults, the file's recorded as replaced."""
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA", "{}")
    loaded = loaded_from(tmp_path, '[sources.jira]\nprojects = ["PLAT"]\n')
    assert loaded.settings.sources.jira.projects == ()
    assert loaded.ignored == (
        Ignored(
            setting="sources.jira.projects", layer=FILE, why="replaced by KB_MCP_SOURCES__JIRA"
        ),
    )


@pytest.mark.parametrize(
    ("outer", "inner"),
    [
        (
            ("KB_MCP_SOURCES", f'{{"jira": {{"projects": ["{SENTINEL}"]}}}}'),
            ("KB_MCP_SOURCES__JIRA__PROJECTS", '["PRB"]'),
        ),
        (
            ("KB_MCP_SOURCES", "{}"),
            ("KB_MCP_SOURCES__JIRA", f'{{"projects": ["{SENTINEL}"]}}'),
        ),
        (
            ("KB_MCP_SOURCES__JIRA", '{"projects": ["PLAT"]}'),
            ("KB_MCP_SOURCES__JIRA__PROJECTS", f'["{SENTINEL}"]'),
        ),
        (
            ("KB_MCP_SOURCES__JIRA__SITE", f"https://{SENTINEL}.example.invalid"),
            ("kb_mcp_sources__jira__site", "https://other.example.invalid"),
        ),
    ],
)
@pytest.mark.parametrize("inner_first", [True, False])
def test_two_variables_of_one_setting_or_of_a_table_and_inside_it_are_refused(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    outer: tuple[str, str],
    inner: tuple[str, str],
    *,
    inner_first: bool,
) -> None:
    """Both are named, in either order, never what they hold: no merge could name its variable."""
    for name, value in [inner, outer] if inner_first else [outer, inner]:
        monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    named, _, _ = str(refused.value).partition(": ")
    assert set(named.split(", ")) == {outer[0], inner[0]}
    assert SENTINEL not in str(refused.value)


@pytest.mark.parametrize(
    ("given", "unknown"),
    [
        (
            ("KB_MCP_SOURCES", '{"jira": {"projects": ["PRB"]}}'),
            "KB_MCP_SOURCES__JIRA__PROJETS",
        ),
        (
            ("KB_MCP_SOURCES__JIRA", '{"projects": ["PRB"]}'),
            "KB_MCP_SOURCES__JIRA__PROJETS",
        ),
        (
            ("KB_MCP_SOURCES", '{"jira": {"projects": ["PRB"]}}'),
            "KB_MCP_SOURCES__JIRA__PROJECTS__0",
        ),
        (
            ("KB_MCP_SOURCES__JIRA__PROJECTS", '["PRB"]'),
            "KB_MCP_SOURCES__JIRA__PROJECTS__0",
        ),
    ],
)
@pytest.mark.parametrize("unknown_first", [True, False])
def test_a_variable_naming_no_setting_inside_another_s_setting_is_ignored_alone(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    given: tuple[str, str],
    unknown: str,
    *,
    unknown_first: bool,
) -> None:
    """The other gives its value whole, in either order; this one is ignored, as alone."""
    named = (unknown, f'["{SENTINEL}"]')
    for name, value in [named, given] if unknown_first else [given, named]:
        monkeypatch.setenv(name, value)
    loaded = loaded_from(tmp_path, "")
    assert loaded.settings.sources.jira.projects == ("PRB",)
    assert loaded.layers == {"sources.jira.projects": given[0]}
    assert loaded.ignored == (Ignored(setting=None, layer=unknown, why="names no setting"),)


def test_a_variable_naming_no_setting_below_a_value_is_ignored_alone(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """A value has nothing below it: the site is the variable's, the other is ignored."""
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__SITE", "https://variable.example.invalid")
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__SITE__X", "1")
    loaded = loaded_from(tmp_path, "")
    assert loaded.settings.sources.jira.site == "https://variable.example.invalid"
    assert loaded.ignored == (
        Ignored(setting=None, layer="KB_MCP_SOURCES__JIRA__SITE__X", why="names no setting"),
    )


def test_a_variable_is_read_without_regard_to_case_and_named_as_written(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The layer is the variable's own name, as written."""
    monkeypatch.setenv("kb_mcp_sources__jira__site", "https://lower.example.invalid")
    monkeypatch.setenv("Kb_Mcp_Spaces", '["X"]')
    loaded = loaded_from(tmp_path, "")
    assert loaded.settings.sources.jira.site == "https://lower.example.invalid"
    assert loaded.layers == {"sources.jira.site": "kb_mcp_sources__jira__site"}
    assert loaded.ignored == (Ignored(setting=None, layer="Kb_Mcp_Spaces", why="names no setting"),)


def test_the_generic_atlassian_names_are_not_read(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """One prefix alone: a token exported for another tool never switches the sign-in."""
    monkeypatch.setenv("ATLASSIAN_SITE", "https://other.example.invalid")
    monkeypatch.setenv("ATLASSIAN_EMAIL", "someone@example.invalid")
    monkeypatch.setenv("ATLASSIAN_API_TOKEN", SENTINEL)
    loaded = loaded_from(tmp_path, "")
    account = loaded.settings.sources.jira
    assert (account.site, account.email, account.api_token) == (None, None, None)
    assert loaded.ignored == ()


def test_secrets_come_from_the_environment_and_are_never_shown(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The token and the embedding key are read, and their text is in no representation.

    Neither the settings nor what the loader gives show them.
    """
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__API_TOKEN", SENTINEL)
    monkeypatch.setenv("KB_MCP_EMBEDDING_API_KEY", f"{SENTINEL}-key")
    loaded = loaded_from(tmp_path, "")
    settings = loaded.settings
    assert settings.sources.jira.api_token is not None
    assert settings.sources.jira.api_token.get_secret_value() == SENTINEL
    assert settings.embedding_api_key is not None
    assert settings.embedding_api_key.get_secret_value() == f"{SENTINEL}-key"
    assert SENTINEL not in f"{settings!r} {settings} {loaded!r}"


@pytest.mark.parametrize(
    ("key", "variable"),
    [
        ("sources.jira.api_token", "KB_MCP_SOURCES__JIRA__API_TOKEN"),
        ("embedding_api_key", "KB_MCP_EMBEDDING_API_KEY"),
    ],
)
def test_a_secret_in_the_file_is_refused_by_name_never_by_value(
    tmp_path: Path, key: str, variable: str
) -> None:
    """A secret would sit in a file other tools read: it is refused, naming its variable."""
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, f'{key} = "{SENTINEL}"\n')
    assert str(refused.value) == f"{key} ({FILE}): a secret, read from {variable} alone"


def test_a_secret_written_under_its_table_is_refused_by_name_never_by_value(
    tmp_path: Path,
) -> None:
    """Under ``[sources.jira]``, as at its dotted path."""
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, f'[sources.jira]\napi_token = "{SENTINEL}"\n')
    variable = "KB_MCP_SOURCES__JIRA__API_TOKEN"
    assert str(refused.value) == (
        f"sources.jira.api_token ({FILE}): a secret, read from {variable} alone"
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("KB_MCP_SOURCES__JIRA", f'{{"api_token": "{SENTINEL}"}}'),
        ("KB_MCP_SOURCES", f'{{"jira": {{"api_token": "{SENTINEL}"}}}}'),
        ("kb_mcp_sources__jira", f'{{"api_token": "{SENTINEL}"}}'),
    ],
)
def test_a_secret_written_by_a_table_s_variable_is_refused_naming_its_own_never_its_value(
    tmp_path: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str], name: str, value: str
) -> None:
    """Criterion 5: the token comes from ``KB_MCP_SOURCES__JIRA__API_TOKEN`` alone."""
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value) == (
        f"sources.jira.api_token ({name}): a secret, read from"
        " KB_MCP_SOURCES__JIRA__API_TOKEN alone"
    )
    config = tmp_path / "none.toml"
    assert main(["check", "--config", str(config)]) == ExitStatus.REFUSED
    out, err = capsys.readouterr()
    assert SENTINEL not in out
    assert SENTINEL not in err


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("KB_MCP_SOURCES__JIRA", "{}"),
        ("KB_MCP_SOURCES__JIRA", '{"site": "https://x.atlassian.net"}'),
        ("KB_MCP_SOURCES", "{}"),
    ],
)
def test_a_table_s_variable_that_writes_no_secret_loads(
    tmp_path: Path, monkeypatch: MonkeyPatch, name: str, value: str
) -> None:
    """A table's variable may give the table whole, but for the value of its secret."""
    monkeypatch.setenv(name, value)
    assert loaded_from(tmp_path, "").settings.sources.jira.api_token is None


@pytest.mark.parametrize("table", ["[sources.jira]", "[sources]"])
def test_an_empty_table_that_holds_a_secret_writes_none_and_loads(
    tmp_path: Path, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str], table: str
) -> None:
    """Its only line commented out, it names no value: every command runs, as of any table.

    The token stays the environment's, the stronger layer.
    """
    text = f'{table}\n# site = "https://x.atlassian.net"\n'
    config = tmp_path / FILE
    config.write_text(text, "utf-8")
    assert main(["check", "--config", str(config)]) == ExitStatus.OK
    assert capsys.readouterr().err == ""
    variable = "KB_MCP_SOURCES__JIRA__API_TOKEN"
    monkeypatch.setenv(variable, SENTINEL)
    loaded = loaded_from(tmp_path, text)
    assert loaded.settings.sources.jira.api_token.get_secret_value() == SENTINEL
    assert loaded.layer("sources.jira.api_token") == variable


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("KB_MCP_SOURCES__JIRA__PROJECTS", "PLAT,PRB"),
        ("KB_MCP_SOURCES__JIRA__PROJECTS", '{"PLAT": "PRB"}'),
        ("KB_MCP_SOURCES__JIRA", '["PLAT", "PRB"]'),
        ("KB_MCP_SOURCES", "null"),
    ],
)
def test_a_list_or_a_table_not_in_json_is_refused_by_its_variable_never_its_value(
    tmp_path: Path, monkeypatch: MonkeyPatch, name: str, value: str
) -> None:
    """PLAT,PRB is not JSON, nor an object a list, nor null a table: the variable is named."""
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value).startswith(f"{name}: ")
    assert "PLAT" not in str(refused.value)
    assert value not in str(refused.value)


@pytest.mark.parametrize(
    ("variable", "value", "named"),
    [
        (
            "KB_MCP_SOURCES",
            f'{{"worklog": "{SENTINEL}"}}',
            "sources.worklog (KB_MCP_SOURCES):",
        ),
        (
            "KB_MCP_SEARCH_MODE",
            SENTINEL,
            "search_mode (KB_MCP_SEARCH_MODE):",
        ),
    ],
)
def test_a_bad_value_from_the_environment_is_refused_naming_its_variable(
    tmp_path: Path, monkeypatch: MonkeyPatch, variable: str, value: str, named: str
) -> None:
    """The layer of a refused value is the variable that gave it, never what it held."""
    monkeypatch.setenv(variable, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    message = str(refused.value)
    assert named in message
    assert SENTINEL not in message


def test_variables_naming_no_setting_or_empty_are_ignored(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Other tools and versions share the environment: such a variable is ignored, and said."""
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__PROJETS", '["X"]')
    monkeypatch.setenv("KB_MCP_SPACES", '["X"]')
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__SITE", "")
    loaded = loaded_from(tmp_path, '[sources.jira]\nsite = "https://file.example.invalid"\n')
    assert loaded.settings.sources.jira.site == "https://file.example.invalid"
    assert loaded.settings.sources.jira.projects == ()
    assert set(loaded.ignored) == {
        Ignored(setting=None, layer="KB_MCP_SOURCES__JIRA__PROJETS", why="names no setting"),
        Ignored(setting=None, layer="KB_MCP_SPACES", why="names no setting"),
        Ignored(setting="sources.jira.site", layer="KB_MCP_SOURCES__JIRA__SITE", why="empty"),
    }


def test_loaded_json_keys(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """What ``run.start`` logs as the settings: four keys, and no secret's value.

    Each value ignored is its setting, if any, its layer and why; those replaced, a list.
    """
    variable = "KB_MCP_SOURCES__JIRA__SITE"
    monkeypatch.setenv("KB_MCP_SOURCES__JIRA__API_TOKEN", SENTINEL)
    monkeypatch.setenv("KB_MCP_UNKNOWN", SENTINEL)
    monkeypatch.setenv(variable, "https://variable.example.invalid")
    loaded = loaded_from(tmp_path, '[sources.jira]\nsite = "https://file.example.invalid"\n')
    data = to_jsonable_python(loaded)
    assert data.keys() == {"settings", "layers", "ignored", "replaced"}
    assert data["layers"] == {
        "sources.jira.api_token": "KB_MCP_SOURCES__JIRA__API_TOKEN",
        "sources.jira.site": variable,
    }
    assert data["ignored"] == [
        {"setting": None, "layer": "KB_MCP_UNKNOWN", "why": "names no setting"},
        {"setting": "sources.jira.site", "layer": FILE, "why": f"replaced by {variable}"},
    ]
    assert data["replaced"] == ["sources.jira.site"]
    assert SENTINEL not in json.dumps(data)


def test_layering_takes_each_setting_from_the_strongest_of_five_layers(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """OpenTelemetry's endpoint, the file, a variable, a flag, then OpenTelemetry's switch.

    Each layer added gives the endpoint and is named; with all five, each that lost is
    ignored, replaced by the next.
    """
    shared, variable = "OTEL_EXPORTER_OTLP_ENDPOINT", "KB_MCP_TELEMETRY__ENDPOINT"
    flag, disabled = "--telemetry-endpoint", "OTEL_SDK_DISABLED"
    text = '[telemetry]\nendpoint = "http://127.0.0.1:4318"\n'
    flags = {flag: ("telemetry.endpoint", "http://127.0.0.1:4320")}
    monkeypatch.setenv(shared, "http://127.0.0.1:4317")
    steps = [loaded_from(tmp_path, ""), loaded_from(tmp_path, text)]
    monkeypatch.setenv(variable, "http://127.0.0.1:4319")
    steps += [loaded_from(tmp_path, text), loaded_from(tmp_path, text, flags)]
    monkeypatch.setenv(disabled, "true")
    steps.append(loaded_from(tmp_path, text, flags))
    won = [(each.settings.telemetry.endpoint, each.layers) for each in steps]
    assert won == [
        ("http://127.0.0.1:4317", {"telemetry.endpoint": shared}),
        ("http://127.0.0.1:4318", {"telemetry.endpoint": FILE}),
        ("http://127.0.0.1:4319", {"telemetry.endpoint": variable}),
        ("http://127.0.0.1:4320", {"telemetry.endpoint": flag}),
        (None, {"telemetry.endpoint": disabled}),
    ]
    assert steps[-1].ignored == (
        Ignored(setting="telemetry.endpoint", layer=shared, why=f"replaced by {FILE}"),
        Ignored(setting="telemetry.endpoint", layer=FILE, why=f"replaced by {variable}"),
        Ignored(setting="telemetry.endpoint", layer=variable, why=f"replaced by {flag}"),
        Ignored(setting="telemetry.endpoint", layer=flag, why=f"replaced by {disabled}"),
    )


def test_layering_ignores_a_variable_naming_no_setting_and_an_empty_one_as_written(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Read without regard to case, each is named as written; the empty one by its setting.

    Neither is refused: other tools and versions share the environment.
    """
    monkeypatch.setenv("Kb_Mcp_Nothing", "1")
    monkeypatch.setenv("kb_mcp_Model", "")
    loaded = loaded_from(tmp_path, "")
    assert loaded.ignored == (
        Ignored(setting=None, layer="Kb_Mcp_Nothing", why="names no setting"),
        Ignored(setting="model", layer="kb_mcp_Model", why="empty"),
    )
    assert loaded.layers == {}


@pytest.mark.parametrize("text", ['[sources.gitlab]\nsite = "x"\n', "[sources]\ngitlab = 3\n"])
def test_layering_refuses_a_file_s_source_of_no_connector_with_the_rule(
    tmp_path: Path, text: str
) -> None:
    """A table, or a value, under ``sources`` that names no source, with what a source is.

    Its name a lower-case word that starts with a letter, none of the reserved names, and
    its connector one of those always there.
    """
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, text)
    assert str(refused.value) == NOT_A_SOURCE.format(name="gitlab", layer=FILE)


@pytest.mark.parametrize(
    ("text", "setting"),
    [
        ('sight = "x"\n', "sight"),
        ("[unknown]\n", "unknown"),
        ('[sources.jira]\nprojets = ["PLAT"]\n', "sources.jira.projets"),
        ('[logs]\nfolder = "x"\n', "logs.folder"),
    ],
)
def test_layering_refuses_a_file_s_key_naming_no_setting_by_its_path_and_file(
    tmp_path: Path, text: str, setting: str
) -> None:
    """The file may hold no key that names no setting: named by its path and the file's name."""
    config = tmp_path / "work.toml"
    config.write_text(text, "utf-8")
    with pytest.raises(SettingsError) as refused:
        load_settings(config, {}, (tmp_path / "home").resolve(), MODEL)
    assert str(refused.value) == f"{setting} (work.toml): not a setting"


@pytest.mark.parametrize(
    ("name", "value", "kind"),
    [
        ("KB_MCP_LOGS", "notjson", "table"),
        ("KB_MCP_SOURCES__JIRA", '["PLAT"]', "table"),
        ("KB_MCP_SOURCES__JIRA__PROJECTS", "PLAT,PRB", "list"),
        ("kb_mcp_sources__jira__projects", '{"PLAT": "PRB"}', "list"),
    ],
)
def test_layering_refuses_a_table_or_a_list_variable_not_in_json_by_its_kind(
    tmp_path: Path, monkeypatch: MonkeyPatch, name: str, value: str, kind: str
) -> None:
    """A table is a JSON object, a list a JSON array: the variable is named as written."""
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value) == f"{name}: not a {kind} in JSON"


@pytest.mark.parametrize(
    ("first", "second", "setting"),
    [
        (
            ("KB_MCP_SOURCES__JIRA", '{"projects": ["PRB"]}'),
            ("KB_MCP_SOURCES__JIRA__SITE", "https://x.atlassian.net"),
            "sources.jira",
        ),
        (
            ("kb_mcp_sources__jira", "{}"),
            ("KB_MCP_SOURCES__JIRA__SITE", "https://x.atlassian.net"),
            "sources.jira",
        ),
        (
            ("KB_MCP_SOURCES__JIRA__SITE", "https://x.atlassian.net"),
            ("kb_mcp_sources__jira__site", "https://y.atlassian.net"),
            "sources.jira.site",
        ),
    ],
)
def test_layering_refuses_two_variables_of_one_setting_naming_both(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    first: tuple[str, str],
    second: tuple[str, str],
    setting: str,
) -> None:
    """A table's variable and one of its settings', the table's first; or one setting's twice.

    No merge could name the one variable that gave the setting.
    """
    for name, value in (first, second):
        monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value) == (
        f"{first[0]}, {second[0]}: both set {setting}, which one variable alone may set"
    )


@pytest.mark.parametrize(
    ("name", "value", "setting"),
    [
        ("KB_MCP_SOURCES__JIRA", '{"projets": []}', "sources.jira.projets"),
        ("KB_MCP_SOURCES", '{"jira": {"projets": []}}', "sources.jira.projets"),
        ("KB_MCP_LOGS", '{"folder": "x"}', "logs.folder"),
    ],
)
def test_layering_refuses_a_key_naming_no_setting_in_a_variable_s_json(
    tmp_path: Path, monkeypatch: MonkeyPatch, name: str, value: str, setting: str
) -> None:
    """A table's variable gives its settings by their keys: one naming none, by its path."""
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value) == f"{setting} ({name}): not a setting"


@pytest.mark.parametrize(
    ("text", "environment", "flags"),
    [
        pytest.param(
            'data_dir = "~/data"\n[sources.worklog]\npath = "~/todo"\n', {}, {}, id="file"
        ),
        pytest.param(
            "",
            {"KB_MCP_DATA_DIR": "~/data", "KB_MCP_SOURCES__WORKLOG__PATH": "~/todo"},
            {},
            id="variables",
        ),
        pytest.param(
            "",
            {"KB_MCP_DATA_DIR": "~/data", "KB_MCP_SOURCES__WORKLOG": '{"path": "~/todo"}'},
            {},
            id="a-table-s-variable",
        ),
        pytest.param(
            "",
            {},
            {"--data-dir": ("data_dir", "~/data"), "--path": ("sources.worklog.path", "~/todo")},
            id="flags",
        ),
    ],
)
def test_layering_makes_a_path_under_the_tilde_the_home_s_whatever_its_layer(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    text: str,
    environment: dict[str, str],
    flags: dict[str, tuple[str, object]],
) -> None:
    """The data directory and the work log's folder start in the home, whoever gives them."""
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    settings = loaded_from(tmp_path, text, flags).settings
    home = (tmp_path / "home").resolve()
    assert (settings.data_dir, settings.sources.worklog.path) == (home / "data", home / "todo")


def test_layering_refuses_values_off_their_rules_naming_each_setting_and_its_layer(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Every refusal at once, each by its setting and the layer that gave it, never its value.

    A default refused names ``default``: the data directory's, under a home given relative.
    """
    variable = "KB_MCP_EMBEDDING_URL"
    monkeypatch.setenv(variable, f"ftp://{SENTINEL}/v1")
    flags = {"--data-dir": ("data_dir", f"{SENTINEL}/data")}
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, f'model = "../{SENTINEL}"\n', flags)
    assert str(refused.value) == (
        "data_dir (--data-dir): an absolute path, or one under ~;"
        " model (config.toml): the name of an embedding model, such as qwen3-embedding:0.6b;"
        " embedding_url (KB_MCP_EMBEDDING_URL): an http or https address with a host, such"
        " as http://127.0.0.1:11434/v1"
    )
    monkeypatch.delenv(variable)
    with pytest.raises(SettingsError) as refused:
        load_settings(tmp_path / "none.toml", {}, Path("relative"), MODEL)
    assert str(refused.value) == "data_dir (default): an absolute path, or one under ~"


@pytest.mark.parametrize(
    ("given", "refusal"),
    [("http://localhost:4318", TELEMETRY_ELSEWHERE), ("https://127.0.0.1:4318", TELEMETRY_FORM)],
)
def test_layering_ignores_opentelemetry_s_endpoint_with_the_setting_s_refusal(
    tmp_path: Path, monkeypatch: MonkeyPatch, given: str, refusal: str
) -> None:
    """Shared by other programs, it is ignored, why the refusal that the setting's rule gives."""
    shared = "OTEL_EXPORTER_OTLP_ENDPOINT"
    monkeypatch.setenv(shared, given)
    ignored = loaded_from(tmp_path, "").ignored
    why = refusal.removeprefix(f"telemetry.endpoint ({FILE}): ")
    assert ignored == (Ignored(setting="telemetry.endpoint", layer=shared, why=why),)


@pytest.mark.parametrize(
    ("name", "value", "refusal"),
    [
        ("KB_MCP_SOURCES", '{"x": {}}', "sources.x (KB_MCP_SOURCES): not a setting"),
        ("KB_MCP_SOURCES__X", "{}", NOT_A_SOURCE.format(name="x", layer="KB_MCP_SOURCES__X")),
        (
            "KB_MCP_SOURCES__X__URL",
            "1",
            NOT_A_SOURCE.format(name="x", layer="KB_MCP_SOURCES__X__URL"),
        ),
    ],
)
def test_layering_refuses_a_variable_of_an_unknown_source_each_by_its_own_message(
    tmp_path: Path, monkeypatch: MonkeyPatch, name: str, value: str, refusal: str
) -> None:
    """A variable under a source of its own names no source, with what a source is.

    A source inside the JSON of the variable of ``sources`` names no setting.
    """
    monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, "")
    assert str(refused.value) == refusal


@pytest.mark.parametrize(
    "text",
    [
        'embedding_api_key = "s"\n[sources.gitlab]\nsite = "x"\n',
        '[sources.gitlab]\nsite = "x"\n[sources.jira]\napi_token = "s"\n',
        '[sources.jira]\napi_token = "s"\n[sources.gitlab]\nsite = "x"\n',
    ],
)
def test_layering_refuses_a_file_s_source_of_no_connector_before_its_secret(
    tmp_path: Path, text: str
) -> None:
    """Of the file's two refusals, the source is named, wherever the secret is written."""
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, text)
    assert str(refused.value) == NOT_A_SOURCE.format(name="gitlab", layer=FILE)


# A table's variable whose JSON holds a key that names no setting.
MISSPELT = {"KB_MCP_SOURCES__JIRA": '{"projets": []}'}


@pytest.mark.parametrize(
    ("text", "environment", "refusal"),
    [
        pytest.param(
            'sight = "x"\n', MISSPELT, f"sight ({FILE}): not a setting", id="file-key-json-key"
        ),
        pytest.param(
            'embedding_api_key = "s"\n',
            MISSPELT,
            f"embedding_api_key ({FILE}): a secret, read from KB_MCP_EMBEDDING_API_KEY alone",
            id="file-secret-json-key",
        ),
        pytest.param(
            'sight = "x"\n',
            {"KB_MCP_LOGS": "notjson"},
            "KB_MCP_LOGS: not a table in JSON",
            id="file-key-not-json",
        ),
        pytest.param(
            'sight = "x"\n',
            {"KB_MCP_SOURCES__X__URL": "1"},
            NOT_A_SOURCE.format(name="x", layer="KB_MCP_SOURCES__X__URL"),
            id="file-key-variable-of-no-source",
        ),
        pytest.param(
            "",
            {
                "KB_MCP_SOURCES__JIRA": '{"api_token": "s"}',
                "KB_MCP_SOURCES__CONFLUENCE": '{"spacez": []}',
            },
            "sources.jira.api_token (KB_MCP_SOURCES__JIRA): a secret, read from"
            " KB_MCP_SOURCES__JIRA__API_TOKEN alone",
            id="json-secret-json-key",
        ),
        pytest.param(
            "",
            {
                "KB_MCP_SOURCES__JIRA": '{"api_token": "s"}',
                "KB_MCP_SOURCES__JIRA__SITE": "https://x.atlassian.net",
            },
            "KB_MCP_SOURCES__JIRA, KB_MCP_SOURCES__JIRA__SITE: both set sources.jira, which one"
            " variable alone may set",
            id="two-variables-one-secret",
        ),
        pytest.param(
            'sight = "x"\n[sources.gitlab]\n',
            {},
            f"sight ({FILE}): not a setting",
            id="file-key-then-no-source",
        ),
        pytest.param(
            "[sources.gitlab]\n[unknown]\n",
            {},
            NOT_A_SOURCE.format(name="gitlab", layer=FILE),
            id="file-no-source-then-key",
        ),
    ],
)
def test_layering_names_today_s_first_of_two_refusals_across_layers(
    tmp_path: Path, monkeypatch: MonkeyPatch, text: str, environment: dict[str, str], refusal: str
) -> None:
    """The environment's own refusals first; then the file's, value by value, its secrets last.

    In the environment, variable by variable: a source of no connector, then a table or
    a list not in JSON; then two variables of one setting; then a secret in a variable's
    JSON. Last of all, a key naming no setting in a variable's JSON.
    """
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SettingsError) as refused:
        loaded_from(tmp_path, text)
    assert str(refused.value) == refusal


def test_layering_lists_the_values_ignored_in_order(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The variables that name no setting or are empty, by name; the shared endpoint refused.

    Then the values replaced, the weakest first.
    """
    variable = "KB_MCP_SOURCES__JIRA__SITE"
    given = {
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4318",
        variable: "https://variable.example.invalid",
        "KB_MCP_ZZZ": "1",
        "KB_MCP_MODEL": "",
        "KB_MCP_AAA": "1",
    }
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    flags = {"--a-flag": ("sources.jira.site", "https://flag.example.invalid")}
    loaded = loaded_from(tmp_path, '[sources.jira]\nsite = "https://file.example.invalid"\n', flags)
    elsewhere = TELEMETRY_ELSEWHERE.removeprefix(f"telemetry.endpoint ({FILE}): ")
    assert loaded.ignored == (
        Ignored(setting=None, layer="KB_MCP_AAA", why="names no setting"),
        Ignored(setting="model", layer="KB_MCP_MODEL", why="empty"),
        Ignored(setting=None, layer="KB_MCP_ZZZ", why="names no setting"),
        Ignored(setting="telemetry.endpoint", layer="OTEL_EXPORTER_OTLP_ENDPOINT", why=elsewhere),
        Ignored(setting="sources.jira.site", layer=FILE, why=f"replaced by {variable}"),
        Ignored(setting="sources.jira.site", layer=variable, why="replaced by --a-flag"),
    )


@pytest.mark.parametrize(
    "path",
    [
        HOME / "Library/CloudStorage/OneDrive-Company/mirror",
        HOME / "Library/Mobile Documents/com~apple~CloudDocs/mirror",
        HOME / "Documents/mirror",
        HOME / "Desktop/mirror",
        Path("/home/someone/Dropbox (Maestral)/mirror"),
        Path("/Volumes/data/OneDrive/mirror"),
        Path("/data/Google Drive/mirror"),
        HOME / "documents/mirror",
        HOME / "library/cloudstorage/mirror",
        Path("/home/someone/dropbox/mirror"),
        Path("/home/someone/GoogleDrive/mirror"),
    ],
)
def test_synchronised_folders_are_refused(path: Path) -> None:
    """A folder that may be copied to a cloud is no place for company data, in any case.

    The default file system of macOS ignores case, so ~/documents is ~/Documents.
    """
    assert unsafe_location(path, HOME, git_root=None) is not None


def test_a_git_working_tree_is_refused() -> None:
    """Data inside a working tree could be committed."""
    reason = unsafe_location(HOME / "src/project/data", HOME, git_root=HOME / "src/project")
    assert reason == f"inside the git working tree {HOME / 'src/project'}"


def test_a_plain_folder_under_the_home_is_accepted() -> None:
    """The default place passes."""
    assert unsafe_location(HOME / "kb-mcp", HOME, git_root=None) is None


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:11434/v1", "http://127.1.2.3/v1", "https://[::1]:8443/v1"]
)
def test_a_literal_address_of_this_machine_is_loopback(url: str) -> None:
    """127.0.0.0/8 and ::1, written as addresses."""
    assert loopback(url)


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "LOCALHOST",
        "localhost.",
        str(IPv4Address(0)),  # 0.0.0.0, which some systems route to this machine
        "10.0.0.1",
        "2130706433",
        "0x7f.1",
        "127.0.0.1.example.com",
        "example.com",
    ],
)
def test_any_other_host_is_not_loopback(host: str) -> None:
    """A name may resolve anywhere; any other address is another machine."""
    assert not loopback(f"http://{host}:11434/v1")


def test_an_address_with_a_user_part_is_neither_a_setting_nor_loopback(tmp_path: Path) -> None:
    """``127.0.0.1@example.com`` is example.com, with a user named 127.0.0.1."""
    url = "http://127.0.0.1@example.com/v1"
    assert not loopback(url)
    with pytest.raises(SettingsError, match="embedding_url"):
        from_file(tmp_path, {"embedding_url": url})


ARCHIVES = "KB_MCP_SOURCES__WORKLOG__ARCHIVES"


def check_work_log(
    tmp_path: Path, monkeypatch: MonkeyPatch, table: str, environment: dict[str, str]
) -> int:
    """Run check with a settings file holding plan 015's shape and this work-log table."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    config = tmp_path / "config.toml"
    config.write_text(
        '[sources.confluence]\nspaces = ["MFS"]\n'
        '[sources.jira]\nprojects = ["PRB"]\nsite = "https://x.atlassian.net"\n'
        f"[sources.worklog]\n{table}\n",
        "utf-8",
    )
    return main(["check", "--config", str(config)])


def test_the_work_log_s_table_passes_check_which_lists_both_keys(
    tmp_path: Path, monkeypatch: MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The folder under ~ is the home's; archives as written."""
    assert check_work_log(tmp_path, monkeypatch, 'path = "~/todo"\narchives = false', {}) == 0
    out = capsys.readouterr().out
    assert f"sources.worklog.path: {tmp_path / 'home' / 'todo'}\n" in out
    assert "sources.worklog.archives: False\n" in out


@pytest.mark.parametrize(
    "case",
    [
        ('path = "todo"', {}, "sources.worklog.path (config.toml): an absolute path"),
        ('folder = "~/todo"', {}, "sources.worklog.folder (config.toml): not a setting"),
        ('path = "~/todo"', {ARCHIVES: "maybe"}, f"sources.worklog.archives ({ARCHIVES}):"),
    ],
)
def test_a_work_log_table_off_its_rules_exits_2_by_name(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: tuple[str, dict[str, str], str],
) -> None:
    """A relative folder, an unknown key, an archives that is no boolean: never the value."""
    table, environment, named = case
    assert check_work_log(tmp_path, monkeypatch, table, environment) == ExitStatus.REFUSED
    err = capsys.readouterr().err
    assert named in err
    assert "maybe" not in err


def test_archives_false_in_the_environment_turns_archives_off(
    tmp_path: Path, monkeypatch: MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The variable is stronger than the file, as for every setting."""
    assert check_work_log(tmp_path, monkeypatch, 'path = "~/todo"', {ARCHIVES: "false"}) == 0
    assert "sources.worklog.archives: False\n" in capsys.readouterr().out


def test_a_refusal_offers_the_flag_that_allows_its_service() -> None:
    """Each service is refused in its own words, ending on the flag that allows it."""
    other = Service(
        name="the other server",
        setting="other.url",
        sends="x",
        flag="--allow-remote-other",
        start="x",
    )
    url = "http://10.0.0.1:9931/v1"
    elsewhere = refused_endpoint(url, other, remote_allowed=False) or ""
    assert elsewhere.startswith("not an address of this machine")
    assert elsewhere.endswith("or pass --allow-remote-other")
    https_only = "an endpoint off this machine is reached over https only"
    assert refused_endpoint(url, other, remote_allowed=True) == https_only
    assert refused_endpoint("http://127.0.0.1:9931/v1", other, remote_allowed=False) is None


@pytest.mark.parametrize("service", [RERANKING, TELEMETRY])
def test_a_service_on_this_machine_only_is_refused_off_it_whatever_the_run_says(
    service: Service,
) -> None:
    """The reranking server and the telemetry endpoint: no option widens their rule."""
    for allowed in (False, True):
        refusal = refused_endpoint("http://192.0.2.1:4318", service, remote_allowed=allowed)
        assert (refusal or "").startswith("not an address of this machine")
    assert refused_endpoint("http://127.0.0.1:4318", service, remote_allowed=False) is None


def test_a_service_reached_off_this_machine_takes_no_form() -> None:
    """The form asks for http; off this machine, https alone: no address meets both."""
    with pytest.raises(ValueError, match="a form, or a flag, not both"):
        Service(name="x", setting="x.url", sends="x", flag="--allow-x", form="an address")


def test_only_a_service_with_a_form_needs_a_port_and_no_path() -> None:
    """The embedding endpoint's address goes up to its API's path."""
    assert refused_endpoint("http://127.0.0.1/v1", EMBEDDINGS, remote_allowed=False) is None
