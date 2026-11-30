"""Embeddings from an OpenAI-compatible API: Ollama on this machine, by default.

Only this module knows the API. The mirror's text leaves this machine only when the run's
command line allows it: ``endpoint`` is the only way to a client, and refuses an address
that the run may not reach; ``send`` makes a request within its bounds.
"""

from __future__ import annotations

import hashlib
import json
import ssl
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, Self

import httpx
import numpy as np
import truststore
from numpy.typing import NDArray
from opentelemetry import metrics, trace
from pydantic import ConfigDict

from kb_mcp.config.settings import SettingsError
from kb_mcp.kernel.names import loopback, refused_endpoint
from kb_mcp.kernel.records import Record
from kb_mcp.observability.http import ObservedTransport, client_span, server
from kb_mcp.search.index import Prefixes, ollama_name, prefixes

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from kb_mcp.kernel.names import Service


MAX_ANSWER_BYTES = 64 * 1024 * 1024


# The buckets of an operation's duration, in seconds, that the GenAI conventions advise.
BUCKETS_S = (0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.64, 1.28, 2.56, 5.12, 10.24, 20.48, 40.96, 81.92)


# How long each operation of a model server took, an embedding or a reranking, its
# attempts and waits included, as the GenAI conventions measure an operation.
OPERATION_DURATION = metrics.get_meter(__name__).create_histogram(
    "gen_ai.client.operation.duration",
    unit="s",
    description="GenAI operation duration.",
    explicit_bucket_boundaries_advisory=BUCKETS_S,
)


# The tokens that each answer of a model server counted, in the buckets that the GenAI
# conventions advise, when the server counts them.
TOKEN_BUCKETS = tuple(4**power for power in range(14))  # 1 to 67,108,864


TOKEN_USAGE = metrics.get_meter(__name__).create_histogram(
    "gen_ai.client.token.usage",
    unit="{token}",
    description="Number of input and output tokens used.",
    explicit_bucket_boundaries_advisory=TOKEN_BUCKETS,
)


# Statuses that may point at what was sent, not at the server: 500 too, as bge-m3 answers
# to some Markdown and llama.cpp fails a whole request for one document that it cannot
# score. A gateway's 502, 503 or 504, and a 429, are the server's, never what was sent.
REFUSING = frozenset({400, 413, 422, 500})


# Statuses worth another attempt: the endpoint busy, or failing for a while.
RETRIED = frozenset({429, 500, 502, 503, 504})


# Seconds waited before the second attempt, and before the third.
WAITS_S = (1.0, 4.0)


class Bounds(Record):
    """How long one attempt may take, in seconds, and how many attempts a request gets."""

    deadline_s: float
    attempts: int


class ModelError(Exception):
    """An answer that a model server did not give; the message says why and what to do."""


@dataclass(frozen=True)
class Endpoint:
    """An open client to a model server, the service it is, what this run allows, its clock.

    Closed after use, as a context manager.
    """

    http: httpx.Client
    service: Service
    remote_allowed: bool
    sleep: Callable[[float], None] = field(default=time.sleep)
    clock: Callable[[], float] = field(default=time.monotonic)

    def __enter__(self) -> Self:
        """Use the endpoint."""
        return self

    def __exit__(self, *_: object) -> None:
        """Close its client."""
        self.http.close()


def endpoint(
    url: str,
    key: str | None,
    service: Service,
    *,
    remote_allowed: bool,
    transport: httpx.BaseTransport | None = None,
) -> Endpoint:
    """Open a client to the service's API at ``url``, with ``key`` as its bearer token, if any.

    Raises SettingsError for an address that is not a literal address of this machine,
    unless ``remote_allowed``, and for plain http to one even then. On this machine the
    environment's proxies are ignored, since one would carry the text away; redirects
    are never followed.
    """
    refusal = refused_endpoint(url, service, remote_allowed=remote_allowed)
    if refusal is not None:
        message = f"{service.setting}: {refusal}"
        raise SettingsError(message)
    here = loopback(url)
    network = httpx.Client(
        verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
        trust_env=not here,
        transport=transport,
    )
    http = httpx.Client(
        base_url=url,
        headers={"Authorization": f"Bearer {key}"} if key else {},
        follow_redirects=False,
        transport=ObservedTransport(network, httpx.URL(url).host),
    )
    return Endpoint(http, service, remote_allowed)


def send(
    endpoint: Endpoint, method: str, url: str, bounds: Bounds, payload: object = None
) -> tuple[int, bytes]:
    """Make a request within its bounds; give the status and body of its last answer.

    Each phase of an attempt, and its whole body of at most MAX_ANSWER_BYTES, ends by the
    deadline. A transport error, a passed deadline, an answer too large or a status of
    RETRIED is tried again, after a wait, while attempts remain. Raises ModelError when no
    attempt got a whole answer.
    """
    reason = "no attempt"
    for attempt in range(bounds.attempts):
        if attempt:
            endpoint.sleep(WAITS_S[attempt - 1])
        deadline = endpoint.clock() + bounds.deadline_s
        answer = None
        try:
            with endpoint.http.stream(
                method, url, json=payload, timeout=bounds.deadline_s
            ) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_ANSWER_BYTES or endpoint.clock() > deadline:
                        reason = "an answer too large or too slow"
                        break
                else:
                    answer = (response.status_code, bytes(body))
        except httpx.HTTPError as error:
            reason = type(error).__name__
        if answer is not None and (answer[0] not in RETRIED or attempt + 1 == bounds.attempts):
            return answer
    message = (
        f"no answer from {endpoint.service.name} ({reason}); is it running?"
        f" {endpoint.service.start}"
    )
    raise ModelError(message)


# The texts' unit vectors, one row each.
type Vectors = NDArray[np.float32]


# The environment variable that holds the endpoint's API key, if it needs one.
KEY_VARIABLE = "KB_MCP_EMBEDDING_API_KEY"


# Texts sent in one request; a chunk is at most about 1,500 characters.
BATCH = 32


MAX_DIMENSIONS = 8192


PROBE = "probe"


# The version of how this module turns texts into vectors; a change that alters any
# vector raises it, so that no vector embedded before is reused.
FORMAT = 1


# The provider, as the GenAI conventions name it by the client's best knowledge: the API
# that this module speaks, whichever server answers.
PROVIDER = "openai"


DOCUMENTS = Bounds(deadline_s=120, attempts=len(WAITS_S) + 1)


# Queries, the probe, the list of models and texts tried alone: a search falls back to
# words at once, and the next one tries again.
SINGLE = Bounds(deadline_s=30, attempts=1)


class EmbeddingRefusedError(ModelError):
    """An answer that points at what was sent: a text sent alone may still embed."""


class Embedder(Protocol):
    """Texts in, unit vectors of float32 out.

    Raises ModelError when the model does not embed.
    """

    @property
    def name(self) -> str:
        """The model's name, as the endpoint knows it and the index records it."""
        ...

    @property
    def fingerprint(self) -> str:
        """What the model's vectors depend on; vectors of another one are never reused."""
        ...

    @property
    def dimensions(self) -> int:
        """The length of each vector."""
        ...

    @property
    def tokens(self) -> int | None:
        """The tokens counted for the texts of ``documents`` so far, None if not all were."""
        ...

    def documents(self, texts: Sequence[str]) -> list[NDArray[np.float32] | None]:
        """Embed texts to be found: a vector for each, or None for one the model refuses."""
        ...

    def query(self, text: str) -> Vectors:
        """Embed a query, as a vector of one row."""
        ...


class Embeddings(Record):
    """What the endpoint gave for texts: a unit vector each, and the tokens it counted."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    vectors: Vectors
    tokens: int | None  # the answer's usage.prompt_tokens, None when it says none


def embeddings(
    endpoint: Endpoint, model: str, texts: Sequence[str], bounds: Bounds, dimensions: int = 0
) -> Embeddings:
    """Embed texts with a model, each to a unit vector, in the order given.

    ``dimensions``, when not 0, is the length that every vector must have. The tokens are
    ``usage.prompt_tokens``, None when it gives none; a usage that is no count of 0 or more
    refuses the answer. Raises EmbeddingRefusedError when the answer points at what was
    sent, and ModelError otherwise.
    """
    measured = {
        "gen_ai.operation.name": "embeddings",
        "gen_ai.provider.name": PROVIDER,
        "gen_ai.request.model": model,
        **server(endpoint.http.base_url),
    }
    with client_span(f"embeddings {model}", OPERATION_DURATION, measured, {}):
        status, body = send(
            endpoint, "POST", "embeddings", bounds, {"model": model, "input": texts}
        )
        if status in {401, 403}:
            message = f"{model}: the endpoint refused its key ({status}); see {KEY_VARIABLE}"
            raise ModelError(message)
        if status == httpx.codes.NOT_FOUND:
            message = (
                f"{model}: not there, or the address is not the API's (Ollama's ends in /v1);"
                f" with Ollama: ollama pull {model}"
            )
            raise ModelError(message)
        if status != httpx.codes.OK:
            message = f"{model}: the endpoint answered {status}"
            raise (EmbeddingRefusedError if status in REFUSING else ModelError)(message)
        try:
            answer = json.loads(body)
            items = sorted(answer["data"], key=lambda item: item["index"])
            indexes = [item["index"] for item in items]
            vectors = np.array([item["embedding"] for item in items])
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            message = f"{model}: the endpoint's answer is not embeddings ({type(error).__name__})"
            raise ModelError(message) from None
        wanted = (len(texts), dimensions or vectors.shape[-1])
        if (
            indexes != list(range(len(texts)))
            or vectors.dtype.kind not in "iuf"
            or vectors.shape != wanted
            or not 0 < wanted[1] <= MAX_DIMENSIONS
        ):
            message = f"{model}: the endpoint's answer is not one vector of {wanted[1]} per text"
            raise ModelError(message)
        usage = answer.get("usage")  # an object, since its "data" was read
        tokens = usage.get("prompt_tokens") if type(usage) is dict else None
        if (usage is not None and type(usage) is not dict) or (
            tokens is not None and (type(tokens) is not int or tokens < 0)
        ):
            message = f"{model}: the endpoint's usage is not a count of tokens"
            raise ModelError(message)
        if tokens is not None:
            trace.get_current_span().set_attribute("gen_ai.usage.input_tokens", tokens)
            TOKEN_USAGE.record(tokens, {**measured, "gen_ai.token.type": "input"})
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.all(np.isfinite(norms) & (norms > 0)):
            message = f"{model}: the endpoint gave a vector of no length, or not of numbers"
            raise ModelError(message)
        return Embeddings(vectors=(vectors / norms).astype(np.float32), tokens=tokens)


def digest(endpoint: Endpoint, model: str) -> str:
    """Give the digest that Ollama lists for a model, or "" from a server that lists none.

    The digests of every row of the name are joined, as Ollama has listed one model twice.
    Raises ModelError when the list cannot be read, lacks the model, or serves it from
    elsewhere (a cloud model) unless the run allows it.
    """
    root = str(endpoint.http.base_url).removesuffix("/").removesuffix("/v1")
    status, body = send(endpoint, "GET", f"{root}/api/tags", SINGLE)
    if status in {httpx.codes.NOT_FOUND, httpx.codes.METHOD_NOT_ALLOWED}:
        return ""
    if status != httpx.codes.OK:
        message = f"{model}: the endpoint's list of models answered {status}"
        raise ModelError(message)
    wanted = ollama_name(model)
    try:
        rows = [row for row in json.loads(body)["models"] if ollama_name(row["name"]) == wanted]
        found = "+".join(sorted(row["digest"] for row in rows))
        elsewhere = any(row.get("remote_host") for row in rows)
    except ValueError, KeyError, TypeError, AttributeError, RecursionError:
        return ""  # not Ollama's list: a server that reports no digest
    if not rows:
        message = f"{model}: not in Ollama's list of models; with Ollama: ollama pull {model}"
        raise ModelError(message)
    if elsewhere and not endpoint.remote_allowed:
        message = (
            f"{model}: Ollama serves it from elsewhere (a cloud model), where the mirror's"
            f" text would go; pass {endpoint.service.flag}"
        )
        raise ModelError(message)
    return found


@dataclass(frozen=True)
class ApiEmbedder:
    """A model behind the endpoint, as connected: what its vectors depend on, and how to ask."""

    endpoint: Endpoint
    name: str
    digest: str
    dimensions: int
    prefixes: Prefixes
    # The tokens that the endpoint counted in each answer to ``documents``, if it did.
    counted: list[int | None] = field(default_factory=list, init=False, compare=False)

    @property
    def tokens(self) -> int | None:
        """Sum the tokens counted for ``documents`` so far; None unless every answer counted."""
        return None if not self.counted or None in self.counted else sum(self.counted)

    @property
    def fingerprint(self) -> str:
        """Name everything that makes the model's vectors, and how this module asks for them."""
        described = json.dumps(
            {
                "model": self.name,
                "digest": self.digest,
                "dimensions": self.dimensions,
                "query": self.prefixes.query,
                "document": self.prefixes.document,
                "format": FORMAT,
            }
        )
        return hashlib.sha256(described.encode()).hexdigest()

    def check(self) -> None:
        """Refuse when the model's digest is no longer the one connected to."""
        if digest(self.endpoint, self.name) != self.digest:
            message = f"{self.name}: the model changed during this run (ollama pull?); run again"
            raise ModelError(message)

    def documents(self, texts: Sequence[str]) -> list[NDArray[np.float32] | None]:
        """Embed texts to be found, BATCH at a time; None for a text the endpoint refuses.

        A batch refused goes again text by text; every text of several refused alone, or
        one and the probe, raises ModelError, as any other failure does. The digest is read
        before and after, so that no vector of other weights is given under this fingerprint.
        """
        self.check()
        found: list[NDArray[np.float32] | None] = []
        for start in range(0, len(texts), BATCH):
            batch = [self.prefixes.document + text for text in texts[start : start + BATCH]]
            try:
                answer = embeddings(self.endpoint, self.name, batch, DOCUMENTS, self.dimensions)
                found += list(answer.vectors)
                self.counted.append(answer.tokens)
            except EmbeddingRefusedError:
                alone: list[NDArray[np.float32] | None] = []
                for text in batch:
                    try:
                        answer = embeddings(
                            self.endpoint, self.name, [text], SINGLE, self.dimensions
                        )
                        alone.append(answer.vectors[0])
                        self.counted.append(answer.tokens)
                    except EmbeddingRefusedError:
                        alone.append(None)
                if all(vector is None for vector in alone):
                    if len(alone) > 1:
                        message = f"{self.name}: the endpoint refuses every text, each alone"
                        raise ModelError(message) from None
                    probe = [self.prefixes.query + PROBE]
                    embeddings(self.endpoint, self.name, probe, SINGLE, self.dimensions)
                found += alone
        self.check()
        return found

    def query(self, text: str) -> Vectors:
        """Embed a query, with the model's query prefix."""
        return embeddings(
            self.endpoint, self.name, [self.prefixes.query + text], SINGLE, self.dimensions
        ).vectors


def connect(endpoint: Endpoint, model: str) -> ApiEmbedder:
    """Connect to a model behind the endpoint: its digest, then a probe for its dimensions.

    Raises ModelError, saying what to do, when the endpoint does not answer, lacks the
    model, or gives vectors that cannot be used.
    """
    known = prefixes(model) or Prefixes(query="", document="")
    found = digest(endpoint, model)
    probe = embeddings(endpoint, model, [known.query + PROBE], SINGLE).vectors
    return ApiEmbedder(endpoint, model, found, probe.shape[1], known)
