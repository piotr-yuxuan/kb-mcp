"""Refresh: what a source shows is copied, then made searchable by its words and its meaning."""

from __future__ import annotations

import contextlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from functools import partial
from itertools import batched, filterfalse
from operator import attrgetter
from typing import TYPE_CHECKING

from kb_mcp import person, search
from kb_mcp.copy import BETWEEN, OvertakenError
from kb_mcp.shared.refused import RefusedError
from kb_mcp.sign_in import SignInNeededError, SignIns
from kb_mcp.syncs import SCOPE, WHO, tag_who
from kb_mcp.world import database, http, sources
from kb_mcp.world.site import AsMe, Site

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from concurrent.futures import Future

    from kb_mcp.copy import Age, Document, Reading, Scope
    from kb_mcp.syncs import Run
    from kb_mcp.world.sources import Reader

# How many documents a site is asked for at once: more would make it ask us to wait.
FETCHES_AT_ONCE = 4
# The seconds after which a wait for these fetches looks whether it was stopped.
HEARS_EACH_S = 0.5
# How many texts the model is given at once.
TEXTS_AT_ONCE = 32
# After how many documents, and how many batches of texts, a long run says where it stands.
READ_BETWEEN_WORDS = 100
LEARNT_BETWEEN_WORDS = 10
PROGRAM = attrgetter("program")


def refresh(run: Run) -> list[Age]:
    """Read every scope that is followed, one after the other, and give those that broke off."""
    with (
        database.opened(run.settings.folder, database.SIGN_INS) as kept,
        http.opened(transport=run.machine.transport) as client,
    ):
        sign_ins = SignIns(kept, run.settings.lent)

        def site(address: str) -> Site:
            as_me = AsMe(
                headers=lambda: sign_ins.credential(address),
                renew=partial(sign_ins.renew, address),
                expire=partial(sign_ins.expire, address),
            )
            return Site(address, client, as_me, run.machine.wait)

        for ref in run.search.cut_otherwise():
            # One that I have just forgotten needs no new cut.
            with contextlib.suppress(RefusedError), run.together():
                _put_again(run, ref)
        followed = [age.scope for age in run.copy.ages() if age.followed]
        broken = []
        for scope in followed:
            try:
                if not _read(run, scope, site):
                    broken.append(scope)
            except OvertakenError as error:
                run.tell(f"{error}.")
    _learn(run)
    return [age for age in run.copy.ages() if age.broken and age.scope in broken]


def _read(run: Run, scope: Scope, site: Callable[[str], Site]) -> bool:
    """Read one scope: list it whole, then read what changed; it fails alone."""
    with run.together():
        reading = run.copy.begin(scope, run.machine.now())
    try:
        reader = sources.reader(reading.source, site)
        _make_again(run, reader, scope.source)
        shown = reader.list(scope.key, run.copy.refs(scope))
        with run.together():
            run.copy.show(reading, shown, reader.made_by)
            for ref in reading.moved:
                _put_again(run, ref)
        new = f"{len(reading.wanted)} of them new or changed"
        run.tell(f"{scope}: {len(shown.revisions)} documents, {new}")
        _bring(run, reader, reading)
        with run.together():
            run.copy.read_whole(reading)
    except RefusedError as error:
        with run.together():
            run.copy.break_off(reading, str(error))
        run.tell(f"{scope}: broken off")
        return False
    return True


def _make_again(run: Run, reader: Reader, source: str) -> None:
    """Make the documents of a source as its reader does now, of what was received for them."""
    for ref, received in run.copy.made_otherwise(source, reader.made_by):
        # One that cannot be made is read anew with those that changed, and named if it fails. One
        # that another refresh has brought anew meanwhile, or that I forgot, is left as it is.
        with contextlib.suppress(RefusedError):
            made = reader.make(ref, received)
            with run.together():
                run.copy.make_again(made, received)
                _put_again(run, ref)


def _bring(run: Run, reader: Reader, reading: Reading) -> None:
    """Copy the documents that a reading wants; one that fails is noted, and the others come."""
    for number, (ref, coming) in enumerate(_fetched(reader, reading.wanted), 1):
        try:
            sent = coming.result()
            with run.together():
                put(run, reading.scope, run.copy.bring(reading, sent))
        except SignInNeededError, http.UnreachableError:
            # This concerns the whole scope, and no single document: nothing more is asked.
            raise
        except RefusedError as error:
            reading.fail(ref, str(error))
        if number % READ_BETWEEN_WORDS == 0:
            run.tell(f"{reading.scope}: {number} of {len(reading.wanted)} read")


def _fetched(reader: Reader, refs: list[str]) -> Iterator[tuple[str, Future[Document]]]:
    """Fetch a few documents at once, and give each, come or not, in their order."""
    pool = ThreadPoolExecutor(FETCHES_AT_ONCE)
    try:
        for some in batched(refs, FETCHES_AT_ONCE, strict=False):
            coming = {ref: pool.submit(reader.fetch, ref) for ref in some}
            # Python may miss a Ctrl-C until a wait ends, and a busy site can take minutes.
            while wait(coming.values(), timeout=HEARS_EACH_S).not_done:
                pass
            yield from coming.items()
    finally:
        # Nothing is under way but after Ctrl-C, and a busy site may be waited for during minutes.
        pool.shutdown(wait=False)


def _put_again(run: Run, ref: str) -> None:
    held = run.copy.open(ref)
    put(run, held.scope, held.document)


def put(run: Run, scope: Scope, document: Document) -> None:
    """Make a document searchable, each part under who wrote or said it, when, and what it is.

    A program is no person: what it wrote is found by its words alone.
    """
    facts: dict[str, tuple[str, ...]] = defaultdict(tuple)
    for name, value in document.facts:
        facts[name] = (*facts[name], value)
    tags = facts | {"kind": (document.kind,), SCOPE: (str(scope),)}
    parts = []
    for part, said in zip(document.parts, document.said, strict=True):
        who = set()
        for one in filterfalse(PROGRAM, document.concerned(part)):
            known_by = person.known_by(one.name, one.identity)
            who |= {tag_who(known_by), tag_who(known_by, one.role)}
        parts.append(search.Part(said, tags | {WHO: tuple(who)}, part.at or document.dated))
    run.search.put(document.ref, document.title, parts, BETWEEN)
    everybody = (*document.mentions, *(part.by for part in document.parts if part.by))
    persons = filterfalse(PROGRAM, everybody)
    run.persons.meet(document.ref, [(one.name, one.identity) for one in persons])


def _learn(run: Run) -> None:
    """Have the model say what each new passage means, as far as I let text go to its server."""
    run.search.drop_unused()
    try:
        model = run.allowed_model()
        made_by = model.made_by()
        waiting = run.search.to_learn(made_by)
        if waiting:
            run.tell(f"{len(waiting)} passages to learn the meaning of")
        refused = 0
        for number, some in enumerate(batched(waiting, TEXTS_AT_ONCE, strict=False), 1):
            meanings = model.meanings([text for _, text in some])
            refused += meanings.count(None)
            with run.together():
                for (digest, _), direction in zip(some, meanings, strict=True):
                    if direction is not None:
                        run.search.learn(digest, search.Meaning(made_by, direction))
            if number % LEARNT_BETWEEN_WORDS == 0:
                run.tell(f"{number * TEXTS_AT_ONCE} of {len(waiting)} learnt")
        if refused:
            run.tell(f"{refused} passages are found by their words alone: {made_by} refuses them")
    except RefusedError as error:
        run.tell(f"New passages can be found by their words alone: {error}")
