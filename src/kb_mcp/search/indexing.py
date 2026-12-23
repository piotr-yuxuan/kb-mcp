"""Build the index from the Markdown mirror, and from nothing else.

``update_index`` is ``index``'s, ``fill_and_prune`` is ``embed``'s, and ``build_index``
builds an index whole, as ``eval`` does. Only ``read_aliases`` reads the alias file.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import tomllib
from collections import Counter
from collections.abc import Callable
from copy import replace
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import structlog
from opentelemetry import metrics, trace

from kb_mcp.kernel.fields import RepresentationError
from kb_mcp.kernel.names import Chunking
from kb_mcp.kernel.records import Outcome, OutcomeWarning, Problem, Record
from kb_mcp.mirror import markdown
from kb_mcp.mirror.files import documents, source_files
from kb_mcp.observability.progress import task
from kb_mcp.search.builds import building, fill, update
from kb_mcp.search.embedding import Endpoint, ModelError, connect
from kb_mcp.search.index import (
    CHUNKERS,
    LAYOUT,
    OUTCOMES,
    WORDS,
    Change,
    Chunk,
    DamagedIndexError,
    DuplicateDocumentError,
    Embedded,
    Filled,
    IndexCounts,
    Put,
    Skipped,
    UnavailableIndexError,
    Whole,
    sections,
    sources_digest,
)
from kb_mcp.search.persons import JoinOutcome, aliases_digest, name_key
from kb_mcp.search.reader import SqliteIndex
from kb_mcp.search.vectors import opened, prune, shared, vector_key

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import datetime

    from kb_mcp.mirror.markdown import SourceFile
    from kb_mcp.search.embedding import Embedder
    from kb_mcp.search.index import Held


# The most characters of a name or a value: a name, never a text.
LONGEST = 200


# What makes a name or a value unusable, each with what a refusal says of it. Empty is
# of an empty key, such as white space or accents alone, which no name holds. A line
# break is any of str.splitlines' line boundaries, as the front matter refuses them.
UNUSABLE: tuple[tuple[Callable[[str], bool], str], ...] = (
    (lambda text: not name_key(text), "is empty"),
    (lambda text: text.splitlines() != [text], "holds a line break"),
    (lambda text: len(text) > LONGEST, f"is longer than {LONGEST} characters"),
)


class AliasFileError(ValueError):
    """An alias file that cannot be read as aliases: the message names it and the alias."""


def read_aliases(path: Path) -> dict[str, str]:
    """Read each alias's name and value as the file writes them, in its order; no file, none.

    Raises AliasFileError, naming the file and the alias, for a file that is not UTF-8 TOML,
    a value not text, a name or a value of UNUSABLE, and two names of one key; OSError for
    a file that cannot be read.
    """
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        message = f"{path}: not UTF-8 TOML ({error})"
        raise AliasFileError(message) from error
    names: dict[str, str] = {}  # each name's key, and the name as written
    for name, value in values.items():
        if not isinstance(value, str):
            what = "a table" if isinstance(value, dict) else "not text"
            message = (
                f"{path}: {name!r}: its value is {what};"
                " write a name, an identity or a person's id in quotes"
            )
            raise AliasFileError(message)
        said = [
            f"{side} {problem}"
            for side, text in (("the name", name), ("its value", value))
            for refused, problem in UNUSABLE
            if refused(text)
        ]
        if said:
            message = f"{path}: {name!r}: {said[0]}"
            raise AliasFileError(message)
        key = name_key(name)
        if key in names:
            message = f"{path}: {names[key]!r} and {name!r} are one name: keep one alias"
            raise AliasFileError(message)
        names[key] = name
    return values


TRACER = trace.get_tracer(__name__)


METER = metrics.get_meter(__name__)


# The files and the chunks by meaning that each build counts, by outcome.
FILES = METER.create_counter("kb_mcp.index.files", unit="{file}", description="Files, by outcome")


CHUNKS = METER.create_counter(
    "kb_mcp.index.chunks", unit="{chunk}", description="Chunks by meaning, by outcome"
)


# Why a run stops that found the index written by another, twice, as it was about to.
CHANGED_MEANWHILE = "another kb-mcp index or kb-mcp embed wrote the index during this run, twice"


# Why a document with a chunk without a vector is a problem.
REFUSED = "the model refused a chunk's text"


class MirrorMissingError(Exception):
    """No mirror to index; the message names where it was looked for."""


class ChangedMeanwhileError(Exception):
    """Another run wrote the index each time that this one was about to."""


# What stops a run, the index in place staying, whatever its input: another run writing
# the index at each attempt, a file that cannot be read or written, a lock held too long.
NOT_BUILT = (ChangedMeanwhileError, OSError, sqlite3.OperationalError)


def outcome_of(counts: IndexCounts, problems: Iterable[Problem]) -> Outcome[IndexCounts]:
    """Give a build's outcome, warned of what the join left apart."""
    return Outcome.of(
        counts,
        problems,
        (
            *(
                OutcomeWarning(
                    where=each.name,
                    reason="perhaps one person; if so, add to aliases.toml:"
                    f" {json.dumps(each.identity, ensure_ascii=False)}"
                    f" = {json.dumps(each.target, ensure_ascii=False)}"
                    f" ({each.mentions[0]} mentions, {each.mentions[1]} mentions)",
                )
                for each in counts.persons.proposed
            ),
            *(
                OutcomeWarning(where=each.name, reason=f"could be {len(each.persons)} persons")
                for each in counts.persons.ambiguous
            ),
            *(
                OutcomeWarning(where=each.name, reason=f"alias that changed nothing: {each.reason}")
                for each in counts.persons.unused
            ),
        ),
    )


@dataclass(frozen=True)
class Embedding:
    """What a build embeds by, not ``Embedded``: its embedder, vector cache and chunking."""

    embedder: Embedder
    store: Path
    chunking: Chunking = "sections"


class Indexing(Record):
    """What a build of the index reads and writes, and how it embeds.

    ``endpoint`` opens the embedding endpoint as the run allows, None for words alone;
    ``evaluation_indexes`` holds the indexes whose vectors a prune keeps too.
    """

    docs: Path
    index: Path
    vectors: Path
    evaluation_indexes: Path
    aliases: Path
    model: str
    chunking: Chunking
    endpoint: Callable[[], Endpoint] | None


def described(embedder: Embedder, chunking: Chunking) -> Embedded:
    """Name the model of an index's vectors, as the index records it."""
    return Embedded(
        model=embedder.name,
        fingerprint=embedder.fingerprint,
        dimensions=embedder.dimensions,
        chunking=chunking,
    )


def document_files(docs: Path) -> dict[str, Path]:
    """Give each document file of the mirror at ``docs`` by its path, in the mirror's order.

    A name not in UTF-8 goes in ASCII escapes. Raises MirrorMissingError without a mirror.
    """
    if not docs.is_dir():
        message = f"no mirror at {docs}: nothing is prepared yet; `kb-mcp prepare` writes it"
        raise MirrorMissingError(message)
    return {
        os.fsencode(file.relative_to(docs).as_posix()).decode(errors="backslashreplace"): file
        for file in documents(docs)
    }


def digested(files: Mapping[str, Path]) -> dict[str, str | None]:
    """Give the SHA-256 of each file's bytes, by path; None for a file that cannot be read."""
    digests: dict[str, str | None] = {}
    for path, file in files.items():
        try:
            digests[path] = hashlib.sha256(file.read_bytes()).hexdigest()
        except OSError:
            digests[path] = None
    return digests


def differences(
    digests: Mapping[str, str | None], held: Held
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Give the paths of the mirror's files changed, added and removed since ``held``.

    Changed, its bytes now other; a file that still cannot be read is no change.
    """
    holds = held.documents | {path: each.digest for path, each in held.skipped.items()}
    changed = (path for path in digests.keys() & holds.keys() if digests[path] != holds[path])
    added, removed = digests.keys() - holds.keys(), holds.keys() - digests.keys()
    return frozenset(changed), frozenset(added), frozenset(removed)


def read_document(file: Path, path: str, sources: Mapping[str, SourceFile]) -> Put | Skipped:
    """Read the file of the mirror that ``path`` names: its document, or why it gives none.

    A reason holds no content. A document of a type that its source's file, among
    ``sources``, names a container has no section; any other has one at least.
    """
    digest = None
    try:
        data = file.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        # Line endings are kept as written, so that a body reads back exactly.
        front, body = markdown.load(data.decode("utf-8"), path)
    except UnicodeDecodeError:
        reason = "not UTF-8"
    except OSError as error:
        reason = f"not readable ({type(error).__name__})"
    except RepresentationError as error:
        reason = str(error).removeprefix(f"{path}: ")
    else:
        said = sources.get(front.source)
        cut = () if said is not None and front.type in said.containers else sections(body)
        return Put(path=path, digest=digest, front=front, sections=tuple(cut))
    return Skipped(path=path, digest=digest, reason=reason)


def build_index(
    docs: Path,
    index: Path,
    built_at: datetime,
    embedding: Embedding | None = None,
    aliases: Mapping[str, str] | None = None,
) -> Outcome[IndexCounts]:
    """Index every document of the mirror at ``docs`` into a new index at ``index``.

    A file skipped, or whose document is there already, is a problem by its path; so is a
    document with a chunk that the model refuses. Raises ModelError, and
    RepresentationError for a source's file that does not read; the old index then stays.
    With an embedding, it holds the vector cache's lock shared, as ``shared`` does.
    """
    files, sources = document_files(docs), source_files(docs)
    report, skipped, refused = IndexCounts(index=index), [], []
    model = embedding.embedder if embedding else None
    embedded = described(model, embedding.chunking) if model and embedding else None
    pending: list[tuple[int, int, int, str, str]] = []  # each chunk's section, range,
    # key and document
    texts: dict[str, str] = {}  # what each key's vector embeds
    log = structlog.get_logger()
    with (
        shared(embedding.store) if embedding else contextlib.nullcontext(),
        building(index, built_at, embedded) as writer,
    ):
        with TRACER.start_as_current_span("index.files"), task("files", len(files)) as indexed:
            for path in indexed.each(files, str):
                read = read_document(files[path], path, sources)
                if isinstance(read, Put):
                    try:
                        first = writer.add(read)
                    except DuplicateDocumentError as error:
                        reason = str(error).removeprefix(f"{path}: ")
                        read = Skipped(path=path, digest=read.digest, reason=reason)
                if isinstance(read, Skipped):
                    writer.skip(read)
                    skipped.append(Problem(where=path, reason=read.reason))
                    FILES.add(1, {"kb_mcp.outcome": "skipped"})
                    continue
                front, cut = read.front, read.sections
                report.types[front.type] += 1
                report.sections += len(cut)
                # Cut as the index records it.
                for number, start, end, text in (
                    CHUNKERS[embedded.chunking].cut(front, cut) if embedded else ()
                ):
                    key = vector_key(model.fingerprint, text)
                    pending.append((first + number, start, end, key, path))
                    texts[key] = text
                FILES.add(1, {"kb_mcp.outcome": "indexed"})
                log.debug("index.document", path=path, type=front.type, sections=len(cut))
        writer.describe(sources)
        report.persons = writer.join(aliases or {})
        if embedding is not None:
            with TRACER.start_as_current_span("index.embed"):
                with opened(embedding.store) as store:
                    found, report.embedded = store.vectors(texts, embedding.embedder.documents)
                kept = [(*chunk[:4], found[chunk[3]]) for chunk in pending if chunk[3] in found]
                writer.add_chunks(kept)
            report.chunks = len(kept)
            report.characters = sum(len(text) for text in texts.values())
            refused = sorted({chunk[4] for chunk in pending if chunk[3] not in found})
            CHUNKS.add(len(kept), {"kb_mcp.outcome": "indexed"})
            CHUNKS.add(len(pending) - len(kept), {"kb_mcp.outcome": "refused"})
    log.info(
        "index.built",
        documents=report.types.total(),
        sections=report.sections,
        skipped=len(skipped),
        chunks=report.chunks,
        embedded=report.embedded,
        persons=report.persons.count,
    )
    return outcome_of(
        report, [*skipped, *(Problem(where=each, reason=REFUSED) for each in refused)]
    )


def change_of(
    files: Mapping[str, Path],
    held: Held | None,
    aliases: Mapping[str, str],
    sources: Mapping[str, SourceFile],
    built_at: datetime,
) -> Change | None:
    """Say what an update changes of an index that holds ``held`` of the mirror's ``files``.

    None when nothing changed, files, alias file and ``sources`` alike. Else every file new
    or changed is read, with every file skipped, and every document held whose source's file
    now says the other of its type, so that a type named a container, or no longer, is cut
    anew. With nothing held, the change is whole, every file read.
    """
    paths, removed = files.keys(), frozenset[str]()
    if held is not None:
        changed, added, gone = differences(digested(files), held)
        if not (
            changed
            or added
            or gone
            or held.aliases != aliases_digest(aliases)
            or held.sources != sources_digest(sources)
        ):
            return None
        declared = {(name, each) for name, said in sources.items() for each in said.containers}
        again = {
            path
            for path, kind in held.typed.items()
            if (kind in declared) != (path in held.containers)
        }
        paths = changed | added | again | (held.skipped.keys() & files.keys())
        removed = (changed | gone | again) & held.documents.keys()
    put: list[Put] = []
    skipped: list[Skipped] = []
    log = structlog.get_logger()
    chosen = [path for path in files if path in paths]
    with TRACER.start_as_current_span("index.files"), task("files", len(chosen)) as reading:
        for path in reading.each(chosen, str):
            read = read_document(files[path], path, sources)
            if isinstance(read, Skipped):
                skipped.append(read)
                continue
            put.append(read)
            log.debug(
                "index.document", path=path, type=read.front.type, sections=len(read.sections)
            )
    return Change(
        removed=removed,
        put=tuple(put),
        skipped=tuple(skipped),
        aliases=dict(aliases),
        sources=dict(sources),
        built_at=built_at,
        whole=held is None,
    )


def updated(
    path: Path, docs: Path, aliases: Mapping[str, str], built_at: datetime, whole: Whole | None
) -> Outcome[IndexCounts]:
    """Update the index at ``path`` to the files of the mirror at ``docs``; give its outcome.

    Raises MirrorMissingError, and RepresentationError for a source's file that does not
    read. Whole when ``whole`` says why, or when the index in place cannot be updated.
    Another run that wrote the index meanwhile starts it again, once, else
    ChangedMeanwhileError.
    """
    files, sources = document_files(docs), source_files(docs)
    index = SqliteIndex(path)
    restarted = False
    while True:
        held = state = None
        if whole is None:
            try:
                with index.reading() as reader:
                    held, state = reader.held(), reader.index_status()
            except DamagedIndexError:
                whole = "damaged"
            except UnavailableIndexError:
                whole = "unavailable"
        if held is not None and held.words != WORDS:
            held, whole = None, "another version"
        change = change_of(files, held, aliases, sources, built_at)
        if change is None and held is not None and state is not None:  # nothing changed
            unchanged = IndexCounts(
                index=path,
                types=Counter(state.types),
                sections=state.sections,
                persons=JoinOutcome(count=state.persons.count),
                awaiting=state.awaiting if state.model else None,
                unchanged=True,
            )
            return outcome_of(
                unchanged,
                (
                    Problem(where=path, reason=held.skipped[path].reason)
                    for path in sorted(held.skipped)
                ),
            )
        try:
            done = update(index, change, None if held is None else held.build)
        except DamagedIndexError:
            whole = "damaged"
            continue
        if done is not None:
            return outcome_of(replace(done.counts, rebuilt=whole), done.problems)
        if restarted:
            raise ChangedMeanwhileError(CHANGED_MEANWHILE)
        restarted = True
        structlog.get_logger().info("index.restarted")


def update_index(
    indexing: Indexing, built_at: datetime, *, rebuild: bool = False
) -> Outcome[IndexCounts]:
    """Update the index to the mirror, reading only the files whose bytes changed.

    The alias file is read first. On a bad alias file, mirror or source's file, or as
    NOT_BUILT says, the index in place stays and the outcome fails by a problem of that
    input. Each file skipped is a problem, even when nothing is written.
    """
    log = structlog.get_logger()
    try:
        aliases = read_aliases(indexing.aliases)
        whole = "--rebuild" if rebuild else None
        outcome = updated(indexing.index, indexing.docs, aliases, built_at, whole)
    except (*NOT_BUILT, MirrorMissingError, AliasFileError, RepresentationError) as error:
        structlog.get_logger().error("index.not_built", reason=str(error))
        # By the input that stopped it: the alias file, the mirror, else the index.
        failing = {AliasFileError: indexing.aliases, MirrorMissingError: indexing.docs}
        where = failing.get(type(error), indexing.index)
        return Outcome.of(problems=(Problem(where=str(where), reason=str(error)),))
    report = outcome.counts
    counts = {name: getattr(report, name) for name in OUTCOMES}
    if report.rebuilt:
        log.info("index.whole", reason=report.rebuilt)
    if report.unchanged:
        log.info(
            "index.unchanged",
            documents=report.types.total(),
            sections=report.sections,
            skipped=len(outcome.problems),
        )
    else:
        for name, count in (*counts.items(), ("skipped", len(outcome.problems))):
            FILES.add(count, {"kb_mcp.outcome": name})
        log.info(
            "index.built",
            documents=report.types.total(),
            sections=report.sections,
            skipped=len(outcome.problems),
            persons=report.persons.count,
            chained=list(report.persons.chained),
            **counts,
        )
    for each in outcome.problems:
        log.warning("index.file_skipped", path=each.where, reason=each.reason)
    if outcome.problems:
        log.warning("index.lacks_files", count=len(outcome.problems))
    for proposal in report.persons.proposed:
        said = {"spelling": proposal.name, **proposal.model_dump(exclude={"name"})}
        log.warning("index.person_proposed", **said)
    for ambiguity in report.persons.ambiguous:
        log.warning(
            "index.person_ambiguous", spelling=ambiguity.name, persons=len(ambiguity.persons)
        )
    for alias in report.persons.unused:
        log.warning("index.alias_unused", alias=alias.name, key=alias.key, reason=alias.reason)
    return outcome


def filled_outcome(
    filled: Filled, refused: Iterable[str], warned: Iterable[OutcomeWarning], held: Held
) -> Outcome[Filled]:
    """Give a fill's outcome: a problem by each document refused and each file lacking."""
    problems = [Problem(where=path, reason=REFUSED) for path in refused]
    problems += [
        Problem(where=path, reason=f"not in the index: {each.reason}")
        for path, each in sorted(held.skipped.items())
    ]
    return Outcome.of(filled, problems, warned)


def to_fill(index: SqliteIndex) -> tuple[Held, Embedded | None, list[Put], set[Chunk]]:
    """Read in one use what ``embed`` fills: what is held, the model, documents and chunks.

    Raises UnavailableIndexError, naming ``kb-mcp index``, for an index that this code's
    cut did not write, as its chunks would land on other sections.
    """
    with index.reading() as reader:
        held = reader.held()
        if held.words != WORDS:
            message = (
                "the index is cut otherwise than this version cuts, or records no files:"
                " run kb-mcp index first"
            )
            raise UnavailableIndexError(message)
        return held, reader.embedded(), reader.documents(), set(reader.chunks())


def filling(index: SqliteIndex, indexing: Indexing) -> Outcome[Filled]:
    """Fill the chunks that the index's documents want, by the run's model and chunking.

    Before the endpoint is opened, the index is read and the mirror's files compared with
    it, a difference warned of. Nothing is written when the model refuses every chunk to
    add. Another run that wrote the index meanwhile starts it again, once, else
    ChangedMeanwhileError; ModelError when the model fails. Each document with a chunk
    refused, and each file that the index lacks, is a problem.
    """
    log = structlog.get_logger()
    held, before, stored, chunks = to_fill(index)
    try:
        files = document_files(indexing.docs)
    except MirrorMissingError:
        files = {}
    changed, added, removed = differences(digested(files), held)
    warned: list[OutcomeWarning] = []
    if changed or added or removed:
        reason = (
            f"{len(changed)} changed, {len(added)} added, {len(removed)}"
            " removed since the index: run kb-mcp index"
        )
        warned.append(OutcomeWarning(where="mirror", reason=reason))
        log.warning(
            "embed.mirror_changed",
            changed=len(changed),
            added=len(added),
            removed=len(removed),
            hint="run kb-mcp index",
        )
    with indexing.endpoint() as endpoint:
        embedder = connect(endpoint, indexing.model)
        model = described(embedder, indexing.chunking)
        for attempt in range(2):
            if attempt:
                log.info("index.restarted")
                held, before, stored, chunks = to_fill(index)
            wanted: dict[Chunk, str] = {
                Chunk(
                    path=each.path,
                    number=number + 1,
                    start=start,
                    end=end,
                    vector_key=vector_key(model.fingerprint, text),
                ): text
                for each in stored
                for number, start, end, text in CHUNKERS[model.chunking].cut(
                    each.front, each.sections
                )
            }
            add = {chunk: text for chunk, text in wanted.items() if chunk not in chunks}
            remove = chunks - wanted.keys()
            kept = chunks - remove
            filled = Filled(
                index=indexing.index,
                model=indexing.model,
                chunks=len(kept),
                documents=len(held.documents),
                skipped=len(held.skipped),
                kept=frozenset(chunk.vector_key for chunk in kept),
            )
            if not add and not remove and before == model:
                log.info("embed.unchanged", chunks=filled.chunks)
                return filled_outcome(replace(filled, unchanged=True), (), warned, held)
            texts = {chunk.vector_key: text for chunk, text in add.items()}
            with shared(indexing.vectors):
                with TRACER.start_as_current_span("index.embed"), opened(indexing.vectors) as store:
                    vectors, embedded = store.vectors(texts, embedder.documents)
                given = {
                    chunk: np.frombuffer(vectors[chunk.vector_key], dtype=LAYOUT)
                    for chunk in add
                    if chunk.vector_key in vectors
                }
                build = (
                    fill(index, held.build, model, given, remove)
                    if given or remove or before != model
                    else held.build  # every chunk to add refused: nothing to write
                )
            if build is not None:
                refused = sorted({chunk.path for chunk in add.keys() - given.keys()})
                filled = replace(
                    filled,
                    chunks=len(kept) + len(given),
                    added=len(given),
                    removed=len(remove),
                    embedded=embedded,
                    found=len(texts.keys() & vectors.keys()) - embedded,
                    kept=filled.kept | {chunk.vector_key for chunk in given},
                    unchanged=build == held.build,
                )
                counts = {"added": filled.added, "removed": filled.removed}
                for outcome, count in (*counts.items(), ("refused", len(add) - len(given))):
                    CHUNKS.add(count, {"kb_mcp.outcome": outcome})
                for path in refused:
                    log.warning("index.chunk_refused", path=path)
                if filled.unchanged:
                    log.info("embed.unchanged", chunks=filled.chunks)
                    return filled_outcome(filled, refused, warned, held)
                log.info(
                    "embed.filled",
                    **counts,
                    embedded=filled.embedded,
                    found=filled.found,
                    refused=len(refused),
                    chunks=filled.chunks,
                )
                return filled_outcome(filled, refused, warned, held)
    raise ChangedMeanwhileError(CHANGED_MEANWHILE)


def fill_and_prune(indexing: Indexing) -> Outcome[Filled]:
    """Fill the index's chunks, as ``filling`` does, then prune the vector cache.

    Without a usable index, when the model fails, or as NOT_BUILT says, the index in place
    stays and the outcome fails by a problem of the index.
    """
    try:
        outcome = filling(SqliteIndex(indexing.index), indexing)
    except (*NOT_BUILT, UnavailableIndexError, ModelError) as error:
        structlog.get_logger().error("index.not_built", reason=str(error))
        not_built = Problem(where=str(indexing.index), reason=str(error))
        return Outcome.of(problems=(not_built,))
    filled = outcome.counts
    pruned = prune(indexing.vectors, indexing.index, indexing.evaluation_indexes, filled)
    return replace(outcome, counts=replace(filled, pruned=pruned))
