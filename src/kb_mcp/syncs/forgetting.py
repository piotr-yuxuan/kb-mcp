"""Forgetting: what leaves the copy can be found no more, nor whom it mentioned."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kb_mcp.syncs import Run


def forget(run: Run, place: str) -> int:
    """Remove a scope with all its documents, or one document, and say how many went."""
    with run.together():
        if ":" in place:
            run.copy.forget_document(place)
            refs = [place]
        else:
            refs = run.copy.forget_scope(run.copy.scope(place))
        for ref in refs:
            run.search.take_out(ref)
            run.persons.meet(ref, ())
        run.search.drop_unused()
    return len(refs)
