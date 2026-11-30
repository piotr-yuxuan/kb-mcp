"""The settings' model and rules, composed with each source's table, and their layers merged."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from functools import partial, reduce
from operator import getitem
from pathlib import Path
from types import NoneType
from typing import TYPE_CHECKING, Annotated, Literal, TypeAliasType, Union, get_args, get_origin
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    SerializeAsAny,
    ValidationError,
    create_model,
)
from pydantic_core import PydanticCustomError

from kb_mcp.kernel import names
from kb_mcp.kernel.records import Record, refused_fields

if TYPE_CHECKING:
    import re
    from collections.abc import Iterable

    from kb_mcp.kernel.names import Service

DEFAULT_DATA_DIR = "~/kb-mcp"
# The embedding model, as the endpoint names it: docs/how-to/embeddings.md says why.
DEFAULT_MODEL = "qwen3-embedding:0.6b"
# The OpenAI-compatible API that embeds: Ollama on this machine, where it listens.
DEFAULT_EMBEDDING_URL = "http://127.0.0.1:11434/v1"
# How search ranks: by words, by meaning, or by both fused.
type SearchMode = Literal["lexical", "semantic", "hybrid"]
# The default search mode: docs/explanation/chunking.md says why.
DEFAULT_SEARCH_MODE: SearchMode = "hybrid"
# How index cuts documents into the chunks it embeds: docs/explanation/chunking.md says why.
DEFAULT_CHUNKING: names.Chunking = "windows"
# The reranking server: llama.cpp's llama-server on this machine, where the how-to page starts it.
DEFAULT_RERANK_URL = "http://127.0.0.1:9931/v1"
# The reranker, Qwen3-Reranker-0.6B, under the alias that the how-to page gives it:
# docs/explanation/reranking.md says why.
DEFAULT_RERANKER = "qwen3-reranker-0.6b"
# The documents reranked after those named: docs/explanation/reranking.md says why about 30.
DEFAULT_RERANK_DEPTH = 30
# The layer of a setting that no layer gives, as it is named.
DEFAULT_LAYER = "default"
# The type of every refusal of a value by the settings' rules.
RULE = "setting"
# What each source's ``connector`` says, which the model adds to its connector's table.
CONNECTOR_DESCRIPTION = (
    "The connector that reads the source: by default the one of its name, which a source"
    " of the registry always keeps."
)
# Folders that may be synchronised to a cloud, under the home directory or by name.
SYNCED_UNDER_HOME = ("Library/Mobile Documents", "Library/CloudStorage", "Desktop", "Documents")
SYNCED_NAMES = ("Dropbox", "OneDrive", "Google Drive", "GoogleDrive")


class SettingsError(ValueError):
    """A setting that cannot be used; the message names it and its layer, never its value."""


def matching(pattern: re.Pattern[str], expected: str) -> AfterValidator:
    """Check a text by a pattern, whole; refuse another as ``expected``."""

    def check(value: str) -> str:
        if not pattern.fullmatch(value):
            raise PydanticCustomError(RULE, expected)
        return value

    return AfterValidator(check)


def endpoint_address(value: str) -> str:
    """Give an embedding endpoint's address without its trailing slash; refuse another."""
    if names.endpoint_host(value) is None:
        message = "an http or https address with a host, such as http://127.0.0.1:11434/v1"
        raise PydanticCustomError(RULE, message)
    return value.rstrip("/")


def local_address(value: str, service: Service) -> str:
    """Give a service's address on this machine without its trailing slash; refuse another."""
    refusal = names.refused_endpoint(value, service, remote_allowed=False)
    if refusal:
        raise PydanticCustomError(RULE, refusal)
    return value.rstrip("/")


def telemetry_address(value: str) -> str:
    """Give telemetry's endpoint as ``http://<address>:<port>``; refuse another, a ValueError."""
    return f"http://{urlsplit(local_address(value, names.TELEMETRY)).netloc}"


def local_path(path: Path) -> Path:
    """Accept an absolute path, as ``settings_of`` makes one under ``~``; refuse another."""
    if "\0" in str(path) or not path.is_absolute():
        raise PydanticCustomError(RULE, "an absolute path, or one under ~")
    return path


# A path on this machine, such as the data directory: absolute.
LocalPath = Annotated[Path, AfterValidator(local_path)]
# Every table of the settings: frozen, and refusing a key it does not know.
TABLE = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class Sources(BaseModel):
    """The sources of the mirror, each a table of its own, which ``settings_model`` adds."""

    model_config = TABLE


class Logs(BaseModel):
    """Where each run writes its log file."""

    model_config = TABLE

    dir: LocalPath | None = Field(
        default=None,
        description=(
            "The folder of each run's log file, ~ being the home directory: by default the"
            " user's log folder, where the platform keeps them; never under a synchronised"
            " folder, nor inside a git working tree."
        ),
    )


class Telemetry(BaseModel):
    """Where traces, metrics and logs go, if anywhere: nowhere unless an endpoint is set."""

    model_config = TABLE

    endpoint: Annotated[str, AfterValidator(telemetry_address)] | None = Field(
        default=None,
        description=(
            "The OTLP endpoint on this machine that traces, metrics and logs go to, over"
            " http with a port and no path, such as http://127.0.0.1:4318; unset, none is"
            " sent. Else OTEL_EXPORTER_OTLP_ENDPOINT gives it, below the settings file;"
            " OTEL_SDK_DISABLED=true leaves it unset."
        ),
    )


class Rerank(BaseModel):
    """Reranking of search's first documents by a server on this machine, off by default."""

    model_config = TABLE

    enabled: bool = Field(
        default=False,
        description=(
            "Whether search and ask rerank their first documents through the reranking"
            " server: off by default, as it ranked worse on the sandbox."
        ),
    )
    url: Annotated[str, AfterValidator(partial(local_address, service=names.RERANKING))] = Field(
        default=DEFAULT_RERANK_URL,
        description=(
            "The reranking server's API, up to /rerank, excluded: an address of this"
            " machine, never another."
        ),
    )
    model: Annotated[
        str,
        matching(names.MODEL_NAME, "the name of a reranking model, such as qwen3-reranker-0.6b"),
    ] = Field(default=DEFAULT_RERANKER, description="The reranking model, as the server names it.")
    depth: int = Field(
        default=DEFAULT_RERANK_DEPTH,
        ge=names.DEPTHS.start,
        le=names.DEPTHS[-1],
        description=(
            f"How many documents, after those a query names, are reranked: {names.DEPTHS.start}"
            f" to {names.DEPTHS[-1]}."
        ),
    )
    gated: bool = Field(
        default=False,
        description=(
            "Whether reranking, when on, reranks only the searches whose searches by words"
            " and by meaning disagree on their first places: in the hybrid mode alone, as one"
            " search has nothing to disagree with; measured only at depth 10, so off until a"
            " run says otherwise."
        ),
    )


def place(name: str, doc: str) -> property:
    """Give the settings a place under their data directory, by its name there, as a property."""
    return property(lambda settings: settings.data_dir / name, doc=doc)


class Settings(BaseModel):
    """The core's settings, whose ``sources`` holds no table, and the data directory's places."""

    model_config = TABLE

    data_dir: LocalPath = Field(
        default=Path(DEFAULT_DATA_DIR),
        validate_default=True,
        description=(
            "Where the data lives, ~ being the home directory: never under a synchronised"
            " folder, nor inside a git working tree."
        ),
    )
    model: Annotated[
        str,
        matching(names.MODEL_NAME, "the name of an embedding model, such as qwen3-embedding:0.6b"),
    ] = Field(
        default=DEFAULT_MODEL,
        description="The embedding model that embed embeds with, as the endpoint names it.",
    )
    search_mode: SearchMode = Field(
        default=DEFAULT_SEARCH_MODE,
        description=(
            "How search ranks: by words (lexical), by meaning (semantic), or both (hybrid),"
            " the default; all but lexical need the embedding endpoint."
        ),
    )
    chunking: names.Chunking = Field(
        default=DEFAULT_CHUNKING,
        description=(
            f"How embed cuts documents into the chunks it embeds: {', '.join(names.CHUNKINGS)};"
            " search follows the index. By default windows, which ranked best when the"
            " chunkings were compared."
        ),
    )
    embedding_url: Annotated[str, AfterValidator(endpoint_address)] = Field(
        default=DEFAULT_EMBEDDING_URL,
        description="The OpenAI-compatible API that embeds, up to /embeddings, excluded.",
    )
    embedding_api_key: SecretStr | None = Field(
        default=None,
        description=(
            "The embedding endpoint's API key, if it needs one, a secret: from the environment"
            " alone."
        ),
    )
    sources: Sources = Field(
        default_factory=Sources, description="The sources of the mirror, each a table."
    )
    logs: Logs = Field(default_factory=Logs, description="The log file of each run.")
    telemetry: Telemetry = Field(
        default_factory=Telemetry,
        description="Traces, metrics and logs sent by OpenTelemetry, off by default.",
    )
    rerank: Rerank = Field(
        default_factory=Rerank,
        description="Reranking by a server on this machine, off by default.",
    )

    raw = place("raw", "The raw store: responses as received, and attached files.")
    copies = place("copies", "The copy stores of the sources read in place, a folder each.")
    docs = place("docs", "The Markdown mirror that agents read.")
    index = place("index.sqlite", "The search index, built from the mirror alone.")
    vectors = place("vectors.sqlite", "The vectors embedded so far, kept across index builds.")
    aliases = place(
        "aliases.toml",
        "The aliases that the user writes and each index build reads, to join names.",
    )
    conversions = place(
        "conversions.sqlite", "Pandoc's conversions so far, by their input, kept across prepares."
    )
    evaluations = place(
        "eval", "Golden questions, the indexes of models under evaluation, and their results."
    )
    evaluation_indexes = place(
        "eval/indexes",
        "The indexes that eval builds, one per chunking and model, whose vectors stay.",
    )
    session = place("session", "The browser profile and the saved session, never read by agents.")
    runs = place(
        "runs", "A folder per recorded run: its configuration, its units' last entries, its lock."
    )

    @property
    def parts(self) -> tuple[Path, ...]:
        """Every place under the data directory where data is written."""
        stores = self.raw, self.copies, self.docs, self.index, self.vectors, self.conversions
        return (*stores, self.evaluations, self.session, self.runs)


# What a setting is: a table of settings, a list, a secret, a path, or another value.
type SettingKind = Literal["table", "list", "secret", "path", "value"]


def bare(annotation: object) -> object:
    """Give a type without its alias and ``Annotated``, which say nothing of its kind."""
    if isinstance(annotation, TypeAliasType):
        return bare(annotation.__value__)
    return bare(get_args(annotation)[0]) if get_origin(annotation) is Annotated else annotation


def kind_of(annotation: object) -> SettingKind:
    """Give a setting's kind through aliases and ``| None``, a list a tuple of text; or TypeError.

    Text is str, or a choice among texts.
    """
    annotation = bare(annotation)
    origin, arguments = get_origin(annotation), get_args(annotation)
    others = [argument for argument in arguments if argument is not NoneType]
    if origin is Union and len(others) == 1:
        return kind_of(others[0])
    texts = [
        item is str
        or (get_origin(item) is Literal and all(isinstance(each, str) for each in get_args(item)))
        for item in map(bare, arguments)
        if item is not Ellipsis
    ]
    if origin is tuple and all(texts):
        return "list"
    kinds = {SecretStr: "secret", Path: "path", str: "value", bool: "value", int: "value"}
    if origin is Literal or annotation in kinds:
        return "value" if origin is Literal else kinds[annotation]
    message = f"a setting of a type that has no kind: {annotation}"
    raise TypeError(message)


def setting_paths(
    model: type[BaseModel], above: tuple[str, ...] = ()
) -> dict[tuple[str, ...], SettingKind]:
    """Give the path of each setting of a model, a table's then those inside, and its kind."""
    paths: dict[tuple[str, ...], SettingKind] = {}
    for name, info in model.model_fields.items():
        path = (*above, name)
        if isinstance(info.annotation, type) and issubclass(info.annotation, BaseModel):
            paths[path] = "table"
            paths.update(setting_paths(info.annotation, path))
        else:
            paths[path] = kind_of(info.annotation)
    return paths


def settings_model(sources: Mapping[str, tuple[str, type[BaseModel]]]) -> type[Settings]:
    """Compose the settings' model: the core's, with each source's connector's table, by name.

    Raises SettingsError for a name that the model holds, such as ``json``; TypeError for a
    table holding a setting of no kind, one without a default, or a table.
    """
    tables = {}
    for name, (connector, table) in sources.items():
        if hasattr(Sources, name):
            message = f"sources.{name}: a name that the settings' model holds; name it otherwise"
            raise SettingsError(message)
        field = Literal[connector], Field(default=connector, description=CONNECTOR_DESCRIPTION)
        composed = create_model(
            table.__name__, __base__=table, __doc__=table.__doc__, **{names.CONNECTOR: field}
        )
        try:
            kinds = setting_paths(composed)
            composed()
        except TypeError as error:
            message = f"sources.{name}: {error}"
            raise TypeError(message) from None
        except ValidationError as error:
            without = [".".join(map(str, each["loc"])) for each in error.errors()]
            message = f"sources.{name}: a setting without a default: {', '.join(without)}"
            raise TypeError(message) from None
        inner = [".".join(path) for path, kind in kinds.items() if kind == "table"]
        if inner:
            message = f"sources.{name}: a table inside a table: {', '.join(inner)}"
            raise TypeError(message)
        tables[name] = composed, Field(default_factory=composed, description=composed.__doc__)
    held = create_model(Sources.__name__, __base__=Sources, **dict(sorted(tables.items())))
    field = Field(default_factory=held, description=Settings.model_fields["sources"].description)
    return create_model("Settings", __base__=Settings, sources=(held, field))


def values_of(settings: Settings) -> dict[str, object]:
    """Give every setting's value by its path joined by dots, a table's aside."""
    return {
        ".".join(path): reduce(getattr, path, settings)
        for path, kind in setting_paths(type(settings)).items()
        if kind != "table"
    }


def variable(path: tuple[str, ...]) -> str:
    """Name the environment variable of the setting at a path."""
    return f"{names.PREFIX}{names.NESTING.join(path).upper()}"


class Ignored(Record):
    """A value read and not used: the setting it would set, if any, its layer, and why."""

    setting: str | None
    layer: str
    why: str


class Loaded(Record):
    """The settings, each one's layer, the values ignored, and those that a stronger replaced."""

    settings: SerializeAsAny[Settings]
    layers: Mapping[str, str] = Field(default_factory=dict)
    ignored: tuple[Ignored, ...] = ()
    replaced: frozenset[str] = frozenset()

    @property
    def paths(self) -> dict[tuple[str, ...], SettingKind]:
        """Give the path of each setting of the settings' model, and its kind."""
        return setting_paths(type(self.settings))

    def layer(self, setting: str) -> str:
        """Name the layer that gave a setting, or default; KeyError for no setting."""
        if tuple(setting.split(".")) not in self.paths:
            raise KeyError(setting)
        return self.layers.get(setting, DEFAULT_LAYER)


def refuse_not_a_source(path: tuple[str, ...], layer: str, model: type[Settings]) -> None:
    """Raise SettingsError for a path under ``sources`` of a source that the model lacks."""
    tables = model.model_fields["sources"].annotation.model_fields
    if path[:1] != ("sources",) or len(path) == 1 or path[1] in tables:
        return
    connectors = sorted(
        {each.annotation.model_fields[names.CONNECTOR].default for each in tables.values()}
    )
    message = (
        f"sources.{path[1]} ({layer}): not a source: a source's name matches"
        f" {names.SOURCE_NAME.pattern}, is none of {', '.join(names.RESERVED)}, and its"
        f" connector, sources.{path[1]}.{names.CONNECTOR} or its name, is one of"
        f" {', '.join(connectors)}"
    )
    raise SettingsError(message)


def flattened(
    value: object, path: tuple[str, ...], layer: str, model: type[Settings]
) -> list[tuple]:
    """Give a value that a layer read at a path as (path, value, layer, implicit), a table's flat.

    An empty table of the model gives each setting under it its default, ``implicit``.
    """
    if isinstance(value, dict) and value:
        return [
            each
            for name, inner in value.items()
            for each in flattened(inner, (*path, name), layer, model)
        ]
    if value == {} and setting_paths(model).get(path) == "table":
        defaults = values_of(model.model_construct()).items()
        return [
            (tuple(setting.split(".")), default, layer, True)
            for setting, default in defaults
            if setting.startswith(f"{'.'.join(path)}.")
        ]
    return [(path, value, layer, False)]


def refuse_secrets(values: Iterable[tuple], paths: Mapping[tuple[str, ...], SettingKind]) -> None:
    """Raise SettingsError for a secret that one of these values gives, naming its own variable."""
    for path, _, layer, implicit in values:
        if paths.get(path) == "secret" and not implicit:
            message = f"{'.'.join(path)} ({layer}): a secret, read from {variable(path)} alone"
            raise SettingsError(message)


def file_values(values: Mapping[str, object], layer: str, model: type[Settings]) -> list[tuple]:
    """Give the settings file's values; refuse one of no source or no setting, then a secret."""
    flat = flattened(values, (), layer, model) if values else []
    paths = setting_paths(model)
    for path, _, _, _ in flat:
        refuse_not_a_source(path, layer, model)
        if path not in paths:
            message = f"{'.'.join(path)} ({layer}): not a setting"
            raise SettingsError(message)
    refuse_secrets(flat, paths)
    return flat


# How the environment writes a table and a list: in JSON, as an object and an array.
JSON_TYPES: dict[SettingKind, type] = {"table": dict, "list": list}


def environment_values(
    environ: Mapping[str, str], model: type[Settings]
) -> tuple[list[tuple], list[Ignored]]:
    """Give the variables of the prefix as values, without regard to case, and those ignored.

    Ignored: one naming no setting, or empty. Refused: a table or a list not in JSON, two
    variables of one setting, and a secret in a table's JSON.
    """
    paths, given, ignored = setting_paths(model), {}, []
    for name in sorted(name for name in environ if name.lower().startswith(names.PREFIX.lower())):
        path = tuple(name.lower().removeprefix(names.PREFIX.lower()).split(names.NESTING))
        text = environ[name]
        if text:
            refuse_not_a_source(path, name, model)
        if path not in paths or not text:
            setting = ".".join(path) if path in paths else None
            why = "empty" if setting else "names no setting"
            ignored.append(Ignored(setting=setting, layer=name, why=why))
            continue
        try:
            value = json.loads(text) if paths[path] in JSON_TYPES else text
        except ValueError:
            value = text
        if not isinstance(value, JSON_TYPES.get(paths[path], str)):
            message = f"{name}: not a {paths[path]} in JSON"
            raise SettingsError(message)
        given[name] = path, value
    for name, (path, _) in given.items():
        inner = [other for other in given if other != name and given[other][0][: len(path)] == path]
        if inner:
            message = (
                f"{name}, {inner[0]}: both set {'.'.join(path)}, which one variable alone may set"
            )
            raise SettingsError(message)
    values = []
    for name, (path, value) in given.items():
        flat = flattened(value, path, name, model)
        refuse_secrets(flat if paths[path] == "table" else (), paths)
        values += flat
    return values, ignored


# OpenTelemetry's own variables, which other programs share: its endpoint, a layer of
# telemetry's below the settings file, and the switch that turns it off, above all.
SHARED_ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"
SDK_DISABLED = "OTEL_SDK_DISABLED"
# Telemetry's endpoint, by its path among the settings.
ENDPOINT = ("telemetry", "endpoint")


def shared_values(environ: Mapping[str, str]) -> tuple[list[tuple], list[tuple], list[Ignored]]:
    """Give OTEL's endpoint below the file, ignored if refused; its switch, when true, above all."""
    below, ignored, shared = [], [], environ.get(SHARED_ENDPOINT)
    if shared is not None:
        try:
            below = [(ENDPOINT, telemetry_address(shared), SHARED_ENDPOINT, False)]
        except ValueError as error:
            ignored = [Ignored(setting=".".join(ENDPOINT), layer=SHARED_ENDPOINT, why=str(error))]
    disabled = environ.get(SDK_DISABLED, "").strip().lower() == "true"
    return below, [(ENDPOINT, None, SDK_DISABLED, False)] if disabled else [], ignored


def overlapping(path: tuple[str, ...], other: tuple[str, ...]) -> bool:
    """Say whether one path is at, under or above another."""
    return path[: len(other)] == other or other[: len(path)] == path


def settings_of(values: Iterable[tuple], home: Path, model: type[Settings]) -> Loaded:
    """Merge the values, weakest first, each replacing any at, under or above its path, and build.

    Each is (path, value, layer, implicit); ``~`` is ``home`` in a value of the path kind, a
    default's included.
    Raises SettingsError naming each refusal's setting and layers, never values.
    """
    paths, kept, replaced = setting_paths(model), {}, []
    defaults = values_of(model.model_construct())
    at_defaults = [
        (each, defaults[".".join(each)], None, True) for each in paths if paths[each] == "path"
    ]
    for path, value, layer, implicit in [*at_defaults, *values]:
        if path not in paths:
            message = f"{'.'.join(path)} ({layer}): not a setting"
            raise SettingsError(message)
        weaker = [kept.pop(other) for other in list(kept) if overlapping(other, path)]
        replaced += [
            Ignored(setting=".".join(other), layer=by, why=f"replaced by {layer}")
            for other, _, by, unsaid in weaker
            if not unsaid
        ]
        kept[path] = path, value, layer, implicit
    tree: dict[str, object] = {}
    for path, value, _, _ in kept.values():
        tilde = isinstance(value, str | Path) and Path(value).parts[:1] == ("~",)
        made = home.joinpath(*Path(value).parts[1:]) if tilde and paths[path] == "path" else value
        reduce(lambda table, name: table.setdefault(name, {}), path[:-1], tree)[path[-1]] = made
    layers = {".".join(path): layer for path, _, layer, _ in kept.values() if layer is not None}
    try:
        settings = model.model_validate(tree)
    except ValidationError as error:
        problems = []
        for problem in error.errors(include_input=False):
            where = tuple(map(str, problem["loc"]))
            given = sorted(
                {
                    by
                    for other, _, by, _ in kept.values()
                    if by is not None and overlapping(other, where)
                }
            )
            named = ", ".join(given) or DEFAULT_LAYER
            problems.append(f"{'.'.join(where)} ({named}): {problem['msg']}")
        raise SettingsError("; ".join(problems)) from None
    said = frozenset(each.setting for each in replaced)
    return Loaded(settings=settings, layers=layers, ignored=tuple(replaced), replaced=said)


def without_secrets(settings: Settings) -> dict[str, object]:
    """Give the settings' values as JSON, each table nested, every secret left out."""
    values = settings.model_dump(mode="json")
    for path in (path for path, kind in setting_paths(type(settings)).items() if kind == "secret"):
        reduce(getitem, path[:-1], values).pop(path[-1])
    return values


def with_secrets(values: Mapping[str, object], secrets: Settings) -> Settings:
    """Build settings of the model of ``secrets`` from values without secrets, and its secrets.

    Raises SettingsError naming each setting refused, never its value.
    """
    tree = copy.deepcopy(dict(values))
    for path in (path for path, kind in setting_paths(type(secrets)).items() if kind == "secret"):
        table = reduce(lambda inner, name: inner.setdefault(name, {}), path[:-1], tree)
        table[path[-1]] = reduce(getattr, path, secrets)
    try:
        return type(secrets).model_validate(tree)
    except ValidationError as error:
        raise SettingsError(refused_fields(error)) from None


def unsafe_location(path: Path, home: Path, git_root: Path | None) -> str | None:
    """Say why company data must not live at a resolved path: in a git tree or synced; else None.

    Names compare without regard to case, as on macOS.
    """
    if git_root is not None:
        return f"inside the git working tree {git_root}"
    parts = [part.casefold() for part in path.parts]
    for folder in SYNCED_UNDER_HOME:
        under = [part.casefold() for part in (home / folder).parts]
        if parts[: len(under)] == under:
            return f"under ~/{folder}, which may be synchronised"
    for name in SYNCED_NAMES:
        if any(part.startswith(name.casefold()) for part in parts):
            return f"under a {name} folder"
    return None
