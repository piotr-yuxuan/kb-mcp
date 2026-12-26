"""Forgetting: what leaves the copy is found no more, nor whom it named, nor what came of it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from kb_mcp.copy import Scope

if TYPE_CHECKING:
    from kb_mcp.syncs import Run


def forget(run: Run, place: str) -> int:
    """Remove a scope with all its documents, or one document, and say how many went."""
    with run.for_good():
        removed = run.copy.place(place)
        if isinstance(removed, Scope):
            refs = run.copy.forget_scope(removed)
        else:
            refs = [run.copy.forget_document(removed)]
        for ref in refs:
            run.search.take_out(ref)
            run.persons.take_out(ref)
            run.evaluation.take_out(ref)
        run.search.drop_unused()
    return len(refs)
