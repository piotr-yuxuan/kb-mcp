"""Refresh: what a source shows is copied, then made searchable by its words and its meaning."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from typing import TYPE_CHECKING

from kb_mcp.search import Meaning, Piece
from kb_mcp.shared.refused import RefusedError
from kb_mcp.sign_in import SignInNeededError, SignIns
from kb_mcp.world import database, http, sources
from kb_mcp.world.site import Site

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator
    from datetime import datetime

    from kb_mcp.copy import Document, Scope
    from kb_mcp.syncs import Run
    from kb_mcp.world.sources import Reader

# A site bears four readers at once; more would make it ask us to wait.
AT_ONCE = 4
# So many documents that cannot be read, one after the other, are the fault of their source.
MOST_FAILURES = 20
# How many texts the model is given at once.
TOGETHER = 32
# After how many documents, or batches of passages, a long run says where it stands.
SAID_EVERY = 100


def refresh(run: Run) -> None:
    """Read every scope that is followed, one after the other; each fails alone."""
    with (
        database.opened(run.settings.folder, database.SIGN_INS) as proofs,
        http.client(transport=run.machine.transport) as asking,
    ):
        sign_ins = SignIns(proofs, run.settings.lent)

        def at(address: str) -> Site:
            return Site(
                address,
                asking,
                proof=lambda: sign_ins.credential(address).headers,
                refused=lambda: sign_ins.expire(sign_ins.credential(address)),
                wait=run.machine.wait,
            )

        for age in run.copy.ages():
            if age.followed:
                _read(run, sources.reader(run.copy.source(age.scope.source), at), age.scope)
    _learn(run)


def _read(run: Run, reader: Reader, scope: Scope) -> None:
    """Read one scope: list it whole, then read what changed."""
    at = run.machine.now()
    run.copy.begin(scope)
    try:
        for ref, stood, received in run.copy.made_otherwise(scope.source, reader.made_by):
            made = reader.make(ref, received)
            with run.together():
                _put(run, stood, run.copy.make_again(made))
        there = [line.ref for line in run.copy.list(scope) if line.gone is None]
        shown = reader.list(scope.key, there)
        held = run.copy.revisions(scope.source)
        same = {ref for ref, revision in shown.items() if held.get(ref) == revision}
        with run.together():
            run.copy.show(scope, shown, same, at)
        run.tell(
            f"{scope}: {len(shown)} documents, {len(shown) - len(same)} of them new or changed"
        )
        _bring(run, reader, scope, shown.keys() - same, at)
    except RefusedError as error:
        run.copy.break_off(scope, str(error))
        run.tell(f"{scope}: broken off: {error}")
    else:
        with run.together():
            run.copy.read_whole(scope, shown, at)


def _bring(run: Run, reader: Reader, scope: Scope, refs: Collection[str], at: datetime) -> None:
    """Copy these documents; those that fail are named at the end, once the others have come."""
    failed: list[str] = []
    in_a_row = 0
    # In another order each time: else those that never come would hide the same ones behind them.
    order = sorted(refs, key=lambda ref: hashlib.sha256(f"{at} {ref}".encode()).digest())
    for number, (ref, brought) in enumerate(_fetched(reader, order), 1):
        if isinstance(brought, RefusedError):
            failed.append(f"{ref}: {brought}")
            in_a_row += 1
            if in_a_row == MOST_FAILURES:
                break
            continue
        in_a_row = 0
        with run.together():
            _put(run, scope, run.copy.bring(scope, brought, at))
        if number % SAID_EVERY == 0:
            run.tell(f"{scope}: {number} of {len(refs)} read")
    if failed:
        message = f"{len(failed)} of its documents could not be read, such as {min(failed)}"
        raise RefusedError(message)


def _fetched(reader: Reader, refs: list[str]) -> Iterator[tuple[str, Document | RefusedError]]:
    """Fetch a few documents at once, and give each, or why it did not come, in their order.

    What concerns the whole site, and no single document, ends it: nothing more is asked.
    """
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for some in batched(refs, AT_ONCE, strict=False):
            for ref, coming in [(ref, pool.submit(reader.fetch, ref)) for ref in some]:
                try:
                    yield ref, coming.result()
                except SignInNeededError, http.UnreachableError:
                    raise
                except RefusedError as error:
                    yield ref, error


def _put(run: Run, scope: Scope, document: Document) -> None:
    """Make a document searchable, each part under what is known of it."""
    tags: dict[str, tuple[str, ...]] = defaultdict(tuple)
    tags |= {"source": (scope.source,), "scope": (str(scope),), "kind": (document.kind,)}
    for name, value in document.facts:
        tags[name] = (*tags[name], value)
    run.search.put(
        document.ref,
        document.title,
        [
            Piece(said, tags, part.at)
            for part, said in zip(document.parts, document.said, strict=True)
        ],
    )


def _learn(run: Run) -> None:
    """Have the model say what each new passage means, as far as I let text go to its server."""
    run.search.drop_unused()
    try:
        run.consent.ask(run.model.server, run.model.hands_on_to)
        made_by = run.model.made_by()
        waiting = run.search.to_learn(made_by)
        if waiting:
            run.tell(f"{len(waiting)} passages to learn the meaning of")
        for number, some in enumerate(batched(waiting, TOGETHER, strict=False), 1):
            meanings = run.model.meanings([text for _, text in some])
            with run.together():
                for (digest, _), direction in zip(some, meanings, strict=True):
                    run.search.learn(digest, Meaning(made_by, direction))
            if number % SAID_EVERY == 0:
                run.tell(f"{number * TOGETHER} of {len(waiting)} learnt")
    except RefusedError as error:
        run.tell(f"New passages can be found by their words alone. {error}")
