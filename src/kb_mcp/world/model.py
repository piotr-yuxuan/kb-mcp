"""The server that holds the model of meanings: Ollama, or any that speaks the same API."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from kb_mcp.world.http import TRIES, Reply, UnansweredError, patiently, understood

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import httpx

# This family was taught to be told what a question is asked for; its passages come as they are.
TOLD = "qwen3-embedding"
TASK = "Instruct: Given a question, find the passages that answer it\nQuery: "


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
        """Name the model as it is now: one that was pulled anew under its name is another."""
        known = self._known()
        return self.name if known is None else f"{self.name}@{str(known.get('digest', ''))[:12]}"

    def _known(self) -> dict[str, Any] | None:
        """Give what Ollama says of the model; nothing where the server is no Ollama."""
        # A server that is not started is found out at once: a question does not wait for it.
        reply = self._send("GET", "/api/tags", None, tries=1)
        if reply.status != 200:  # noqa: PLR2004
            return None
        with understood("the server's list of models"):
            for model in reply.read("the server's list of models")["models"]:
                if model["name"].removesuffix(":latest") == self.name.removesuffix(":latest"):
                    return dict(model)
        message = (
            f"{self.server} does not have the model {self.name}: run `ollama pull {self.name}`"
        )
        raise UnansweredError(message)

    def meanings(self, texts: Sequence[str]) -> list[list[float]]:
        """Ask what each of these texts means."""
        asked = {"model": self.name, "input": list(texts)}
        reply = self._send("POST", "/v1/embeddings", asked)
        if reply.status != 200:  # noqa: PLR2004
            message = f"{self.server} answered HTTP {reply.status} for the model {self.name}"
            raise UnansweredError(message)
        with understood("the meanings"):
            said = sorted(reply.read("the meanings")["data"], key=lambda one: one["index"])
            found = [[float(number) for number in one["embedding"]] for one in said]
        if len(found) != len(texts):
            message = f"{self.server} gave {len(found)} meanings for {len(texts)} texts"
            raise UnansweredError(message)
        return found

    def meaning_of_question(self, question: str) -> list[float]:
        """Ask what a question means, so that it is near to the passages that answer it."""
        told = TASK if self.name.startswith(TOLD) else ""
        return self.meanings([told + question])[0]

    def _send(
        self, method: str, path: str, asked: dict[str, Any] | None, tries: int = TRIES
    ) -> Reply:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        request = self.client.build_request(method, self.server + path, json=asked, headers=headers)
        return patiently(self.client, request, self.wait, tries)
