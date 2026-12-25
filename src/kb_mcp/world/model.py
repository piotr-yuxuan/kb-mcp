"""The server that holds the model of meanings: Ollama, or any that speaks the same API."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from kb_mcp.shared.refused import RefusedError
from kb_mcp.world.http import TRIES, Reply, UnreachableError, patiently
from kb_mcp.world.received import understood

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import httpx

TASK = "Given a web search query, retrieve relevant passages that answer the query"
# What each family of models was taught to read before a question, and before a passage: with
# other words, or none, it finds worse, and says nothing of it.
TAUGHT = {
    "qwen3-embedding": (f"Instruct: {TASK}\nQuery:", ""),
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
    "nomic-embed-text": ("search_query: ", "search_document: "),
    "snowflake-arctic-embed2": ("query: ", ""),
}
# A server that is no Ollama has not this list.
NO_LIST = frozenset({404, 405})
# These may be the fault of one text among many, such as one that is too long for the model.
FAULT_OF_A_TEXT = frozenset({400, 413, 422, 500})


@dataclass(frozen=True, slots=True)
class Model:
    """One model of one server, asked what texts mean."""

    server: str
    name: str
    client: httpx.Client
    key: str | None = field(default=None, repr=False)
    wait: Callable[[float], None] = time.sleep

    def hands_on_to(self) -> str | None:
        """Ask Ollama whether it runs the model elsewhere; nothing where the server cannot say."""
        known = self._known()
        return None if known is None else str(known.get("remote_host", ""))

    def made_by(self) -> str:
        """Name the model as it is now, by its digest, and by one of what it was taught to read.

        One that was pulled anew under its name is another, and so is one that is told otherwise.
        """
        known = self._known()
        digest = "" if known is None else f"@{str(known.get('digest', ''))[:12]}"
        told = hashlib.sha256("\n".join(self._taught()).encode()).hexdigest()[:4]
        return f"{self.name}{digest}+{told}"

    def _known(self) -> dict[str, Any] | None:
        """Give what Ollama says of the model; nothing where the server is no Ollama."""
        # A server that is not started is found out at once: a question does not wait for it.
        reply = self._send("GET", "/api/tags", None, tries=1)
        if reply.status in NO_LIST:
            return None
        if reply.status != 200:  # noqa: PLR2004
            message = f"{self.server} answered HTTP {reply.status} for its list of models"
            raise RefusedError(message)
        with understood("the server's list of models"):
            for model in reply.read("the server's list of models")["models"]:
                if model["name"].removesuffix(":latest") == self.name.removesuffix(":latest"):
                    return dict(model)
        message = (
            f"{self.server} does not have the model {self.name}: run `ollama pull {self.name}`"
        )
        raise RefusedError(message)

    def meanings(self, texts: Sequence[str]) -> list[list[float] | None]:
        """Ask what each of these passages means; nothing for one that the model cannot take."""
        before = self._taught()[1]
        found = self._meanings([before + text for text in texts])
        if found is None and len(texts) > 1:
            each = [self._meanings([before + text]) for text in texts]
            found = [one[0] if one else None for one in each]
            if not any(found):
                message = f"{self.server} refuses every text for the model {self.name}"
                raise RefusedError(message)
        return found or [None]

    def meaning_of_question(self, question: str) -> list[float]:
        """Ask what a question means, so that it is near to the passages that answer it."""
        # Somebody waits for the answer: a server that is busy or stopped is not asked again.
        found = self._meanings([self._taught()[0] + question], tries=1)
        if found is None:
            message = f"{self.server} does not take this question for the model {self.name}"
            raise RefusedError(message)
        return found[0]

    def _taught(self) -> tuple[str, str]:
        name = self.name.removeprefix("library/")
        return next((said for family, said in TAUGHT.items() if name.startswith(family)), ("", ""))

    def _meanings(self, texts: Sequence[str], tries: int = TRIES) -> list[list[float]] | None:
        """Ask what these texts mean, or give nothing where one of them may not be taken."""
        asked = {"model": self.name, "input": list(texts)}
        reply = self._send("POST", "/v1/embeddings", asked, tries)
        if reply.status in FAULT_OF_A_TEXT:
            return None
        if reply.status in {401, 403}:
            message = f"{self.server} refuses the key: check KB_MCP_MODEL_KEY"
            raise RefusedError(message)
        if reply.status != 200:  # noqa: PLR2004
            message = f"{self.server} answered HTTP {reply.status} for the model {self.name}"
            raise RefusedError(message)
        with understood("the meanings"):
            said = {one["index"]: one["embedding"] for one in reply.read("the meanings")["data"]}
            return [[float(number) for number in said[at]] for at in range(len(texts))]

    def _send(
        self, method: str, path: str, asked: dict[str, Any] | None, tries: int = TRIES
    ) -> Reply:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        request = self.client.build_request(method, self.server + path, json=asked, headers=headers)
        try:
            return patiently(self.client, request, self.wait, tries)
        except UnreachableError as error:
            message = f"{error}: start the model's server, such as with `ollama serve`"
            raise UnreachableError(message) from None
