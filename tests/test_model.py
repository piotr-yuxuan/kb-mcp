"""How the program bears with the server of the model, seen from outside."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

from kb_mcp.world.model import TAUGHT

if TYPE_CHECKING:
    from tests.office import Office

ASKED = "How long are bills retained?"


def test_a_text_that_the_model_refuses_leaves_the_others(office: Office) -> None:
    """Some servers fail a whole batch for one text: it alone is found by its words alone."""
    office.model.refuses = "Pause the queue"

    said = office.run("refresh", "--yes")

    assert said.status == 0
    assert "1 passages are found by their words alone: qwen3-embedding:0.6b@" in said.aside
    answer = office.run("ask", ASKED).out
    assert "We keep each invoice for ten years." in answer
    assert "1 passages were looked for by their words alone" in answer


def test_a_model_that_refuses_every_text_is_at_fault(office: Office) -> None:
    """It is no fault of the texts, and is told as what it is."""
    office.model.refuses = ""

    said = office.run("refresh", "--yes")

    assert "http://127.0.0.1:11434 refuses every text for the model qwen3" in said.aside


def test_a_list_that_fails_is_not_a_missing_one(office: Office) -> None:
    """Else each meaning would be kept under another name, and all be learnt again."""
    office.run("refresh", "--yes")
    learnt = len(office.model.texts)
    office.model.list_status = 500
    office.run("refresh", "--yes")
    office.model.list_status = 200

    assert "to learn" not in office.run("refresh", "--yes").aside
    assert len(office.model.texts) == learnt


@pytest.mark.parametrize(
    ("answer", "told"),
    [
        (httpx.Response(200, json={"data": [{"index": 7, "embedding": [1]}]}), "has no field 0"),
        (httpx.Response(200, json={"data": "text"}), "has not the shape that this version knows"),
        (httpx.Response(200, content=b"[" * 200_000), "is not a JSON object"),
        (httpx.Response(307, headers={"Location": "https://x.example.invalid"}), "HTTP 307"),
        (httpx.Response(401), "refuses the key: check KB_MCP_MODEL_KEY"),
    ],
)
def test_what_is_no_meaning_is_told(office: Office, answer: httpx.Response, told: str) -> None:
    """A question is answered by its words, says why, and nobody else is asked."""
    office.run("refresh", "--yes")
    known = office.model.answer
    office.model.answer = lambda one: answer if "embeddings" in one.url.path else known(one)

    said = office.run("ask", "invoice").out

    assert told in said
    assert "We keep each invoice for ten years." in said


def test_whoever_asks_does_not_wait_for_a_busy_model(office: Office) -> None:
    """A refresh asks a busy server again; an agent has its answer by words, at once."""
    office.run("refresh", "--yes")
    known = office.model.answer
    office.model.answer = lambda one: (
        httpx.Response(503) if "embeddings" in one.url.path else known(one)
    )

    assert "(HTTP 503): start the model's server" in office.run("ask", "invoice").out
    assert office.waited == []


@pytest.mark.parametrize(
    ("model", "question", "passage"),
    [
        ("qwen3-embedding:0.6b", "Instruct: Given a web search query, ", "Invoices"),
        ("embeddinggemma:300m", "task: search result | query: ", "title: none | text: Invoices"),
        ("nomic-embed-text", "search_query: ", "search_document: Invoices"),
        ("someone/qwen3-embedding", ASKED, "Invoices"),
    ],
)
def test_a_model_is_given_the_words_that_it_was_taught(
    office: Office, model: str, question: str, passage: str
) -> None:
    """With other words it would find worse, and say nothing of it."""
    office.environ["KB_MCP_MODEL"] = model
    known = office.model.answer
    office.model.answer = lambda one: (
        httpx.Response(200, json={"models": [{"name": model, "digest": "d"}]})
        if one.url.path == "/api/tags"
        else known(one)
    )

    office.run("refresh", "--yes")
    office.run("ask", ASKED)

    assert any(text.startswith(passage) for text in office.model.texts[:2])
    assert office.model.texts[-1].startswith(question)
    assert office.model.texts[-1].endswith(ASKED)


def test_a_model_that_is_told_otherwise_learns_anew(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two meanings can be compared only where the model was told the same before each text."""
    office.run("refresh", "--yes")
    learnt = len(office.model.texts)
    monkeypatch.setitem(TAUGHT, "qwen3-embedding", ("Question: ", "Text: "))

    assert "2 passages to learn" in office.run("refresh", "--yes").aside
    assert len(office.model.texts) == 2 * learnt


def test_no_text_goes_elsewhere_in_clear(office: Office) -> None:
    """NothingLeavesUnasked: a yes is for the server, and not for all who stand on the way."""
    server = "http://models.example.invalid"
    office.environ["KB_MCP_MODEL_URL"] = server

    said = office.run("refresh", "--yes", "--send-text-to", server)

    assert f"no text is ever sent to {server}" in said.aside
    assert not [one for one in office.requests if one.url.host == "models.example.invalid"]
