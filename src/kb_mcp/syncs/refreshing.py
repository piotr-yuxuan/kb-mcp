"""Refresh: what a source shows is copied, then made searchable by its words and its meaning."""

from __future__ import annotations

import contextlib
import hashlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from itertools import batched
from typing import TYPE_CHECKING

from kb_mcp import person
from kb_mcp.copy import BETWEEN
from kb_mcp.search import Meaning, Piece
from kb_mcp.shared.refused import RefusedError
from kb_mcp.sign_in import SignInNeededError, SignIns
from kb_mcp.syncs import tag_who
from kb_mcp.world import database, http, sources
from kb_mcp.world.site import Proof, Site

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator
    from concurrent.futures import Future
    from datetime import datetime

    from kb_mcp.copy import Document, Scope
    from kb_mcp.syncs import Run
    from kb_mcp.world.sources import Reader

# A site bears four readers at once; more would make it ask us to wait.
READERS = 4
# So many documents that cannot be read, one after the other, are the fault of their source.
MOST_FAILURES = 20
# How many texts the model is given at once.
TEXTS_AT_ONCE = 32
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
            proof = Proof(
                headers=lambda: sign_ins.credential(address).headers,
                renew=lambda headers: sign_ins.renew(sign_ins.credential(address), headers),
                expire=lambda: sign_ins.expire(sign_ins.credential(address)),
            )
            return Site(address, asking, proof, run.machine.wait)

        for ref in run.search.cut_otherwise():
            with run.together():
                held = run.copy.open(ref)
                _put(run, held.scope, held.document)
        for age in run.copy.ages():
            if age.followed:
                _read(run, sources.reader(run.copy.source(age.scope.source), at), age.scope)
    _learn(run)


def _read(run: Run, reader: Reader, scope: Scope) -> None:
    """Read one scope: list it whole, then read what changed."""
    now = run.machine.now()
    run.copy.begin(scope)
    try:
        _make_again(run, reader, scope.source)
        shown = reader.list(scope.key, run.copy.refs(scope))
        with run.together():
            wanted, at = run.copy.show(scope, shown, reader.made_by, now)
        run.tell(f"{scope}: {len(shown.revisions)} documents, {len(wanted)} of them new or changed")
        _bring(run, reader, scope, wanted, at)
    except RefusedError as error:
        run.copy.break_off(scope, str(error))
        run.tell(f"{scope}: broken off: {error}")
    else:
        with run.together():
            run.copy.read_whole(scope, shown.revisions, at)


def _make_again(run: Run, reader: Reader, source: str) -> None:
    """Make the documents of a source as its reader does now, of what was received for them."""
    for ref, stood, received in run.copy.made_otherwise(source, reader.made_by):
        # One that cannot be made is read anew with those that changed, and named if it fails.
        with contextlib.suppress(RefusedError):
            made = reader.make(ref, received)
            with run.together():
                _put(run, stood, run.copy.make_again(made))


def _bring(run: Run, reader: Reader, scope: Scope, refs: Collection[str], at: datetime) -> None:
    """Copy these documents; those that fail are named at the end, once the others have come."""
    failed: list[str] = []
    in_a_row = 0
    # In another order each time: else those that never come would hide the same ones behind them.
    order = sorted(refs, key=lambda ref: hashlib.sha256(f"{at} {ref}".encode()).digest())
    for number, (ref, coming) in enumerate(_fetched(reader, order), 1):
        try:
            sent = coming.result()
            with run.together():
                _put(run, scope, run.copy.bring(scope, sent, at))
        except SignInNeededError, http.UnreachableError:
            # This concerns the whole site, and no single document: nothing more is asked.
            raise
        except RefusedError as error:
            failed.append(f"{ref}: {error}")
            in_a_row += 1
            if in_a_row == MOST_FAILURES:
                break
        else:
            in_a_row = 0
        if number % SAID_EVERY == 0:
            run.tell(f"{scope}: {number} of {len(refs)} read")
    if failed:
        message = f"{len(failed)} of its documents could not be read, such as {min(failed)}"
        raise RefusedError(message)


def _fetched(reader: Reader, refs: list[str]) -> Iterator[tuple[str, Future[Document]]]:
    """Fetch a few documents at once, and give each, come or not, in their order."""
    pool = ThreadPoolExecutor(READERS)
    try:
        for some in batched(refs, READERS, strict=False):
            coming = {ref: pool.submit(reader.fetch, ref) for ref in some}
            wait(coming.values())
            yield from coming.items()
    finally:
        # Nothing is under way but after Ctrl-C, and a busy site may be waited for during minutes.
        pool.shutdown(wait=False)


def _put(run: Run, scope: Scope, document: Document) -> None:
    """Make a document searchable, each part under who wrote or said it, when, and what it is."""
    tags: dict[str, tuple[str, ...]] = defaultdict(tuple)
    tags |= {"source": (scope.source,), "scope": (str(scope),), "kind": (document.kind,)}
    for name, value in document.facts:
        tags[name] = (*tags[name], value)
    pieces = []
    for part, said in zip(document.parts, document.said, strict=True):
        who = set()
        for one in document.concerned(part):
            known_by = person.known_by(one.name, one.identity)
            who |= {tag_who(known_by), tag_who(known_by, one.role)}
        pieces.append(Piece(said, tags | {"who": tuple(who)}, part.at or document.changed))
    run.search.put(document.ref, document.title, pieces, BETWEEN)
    everybody = (*document.named, *(part.by for part in document.parts if part.by))
    run.persons.meet(document.ref, [(one.name, one.identity) for one in everybody])


def _learn(run: Run) -> None:
    """Have the model say what each new passage means, as far as I let text go to its server."""
    run.search.drop_unused()
    try:
        run.consent.before_sending(run.model.server, run.model.hands_on_to)
        made_by = run.model.made_by()
        waiting = run.search.to_learn(made_by)
        if waiting:
            run.tell(f"{len(waiting)} passages to learn the meaning of")
        refused = 0
        for number, some in enumerate(batched(waiting, TEXTS_AT_ONCE, strict=False), 1):
            meanings = run.model.meanings([text for _, text in some])
            refused += meanings.count(None)
            with run.together():
                for (digest, _), direction in zip(some, meanings, strict=True):
                    if direction is not None:
                        run.search.learn(digest, Meaning(made_by, direction))
            if number % SAID_EVERY == 0:
                run.tell(f"{number * TEXTS_AT_ONCE} of {len(waiting)} learnt")
        if refused:
            run.tell(f"{refused} passages are found by their words alone: {made_by} refuses them")
    except RefusedError as error:
        run.tell(f"New passages can be found by their words alone: {error}")
