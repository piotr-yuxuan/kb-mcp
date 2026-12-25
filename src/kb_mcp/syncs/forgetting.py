"""Forgetting: what leaves the copy is found no more, nor whom it named, nor what came of it."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kb_mcp.syncs import Run


def forget(run: Run, place: str) -> int:
    """Remove a scope with all its documents, or one document, and say how many went."""
    with run.together():
        if ":" in place:
            refs = [run.copy.forget_document(place)]
        else:
            refs = run.copy.forget_scope(run.copy.scope(place))
        for ref in refs:
            run.search.take_out(ref)
            run.persons.meet(ref, ())
            run.evaluation.take_out(ref)
        run.search.drop_unused()
    return len(refs)
