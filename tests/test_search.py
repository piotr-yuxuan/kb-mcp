"""What Search claims, by its interface."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from time import monotonic

import pytest

from kb_mcp.search import Limits, Meaning, Narrowing, Part, Search
from kb_mcp.search.passages import cut
from kb_mcp.shared.refused import RefusedError

MONDAY = datetime(2026, 10, 19, tzinfo=UTC)
FRIDAY = datetime(2026, 10, 23, tzinfo=UTC)


@pytest.fixture
def search() -> Search:
    """Give a search in which no text was put."""
    return Search(sqlite3.connect(":memory:"))


def meaning(*direction: float, made_by: str = "a model") -> Meaning:
    """Give what a model says that a text means."""
    return Meaning(made_by, direction)


def words(search: Search, question: str, **how: object) -> list[str]:
    """Give the words of the passages that a question finds, the best first."""
    return [passage.words for passage in search.ask(question, **how).passages]


def test_nothing_old_is_given(search: Search) -> None:
    """NothingOldIsGiven: new passages take the place of the old."""
    search.put("a", "Invoices", [Part("We keep each invoice for ten years.")])
    search.put("a", "Invoices", [Part("We keep each invoice for six years.")])

    assert words(search, "invoice") == ["We keep each invoice for six years."]


def test_taken_out_is_not_found(search: Search) -> None:
    """TakenOutIsNotFound: neither by its words nor by its meaning."""
    search.put("a", "Invoices", [Part("We keep each invoice.")])
    ((digest, _),) = search.to_learn("a model")
    search.learn(digest, meaning(1, 0))

    search.take_out("a")

    assert words(search, "invoice", meaning=meaning(1, 0)) == []


def test_every_passage_fits_whole(search: Search) -> None:
    """EveryPassageFits: one part must fit whole, not one part by its author, one by its day."""
    search.put(
        "talk",
        "A talk",
        [
            Part("The payout is late.", {"who": ("ada",)}, MONDAY),
            Part("The payout came.", {"who": ("bo",)}, FRIDAY),
        ],
    )

    ada_on_monday = Narrowing([("who", frozenset({"ada"}))], until=FRIDAY)
    ada_on_friday = Narrowing([("who", frozenset({"ada"}))], since=FRIDAY)

    assert len(words(search, "payout", narrowing=ada_on_monday)) == 1
    assert words(search, "payout", narrowing=ada_on_friday) == []


def test_a_value_is_found_however_it_is_typed(search: Search) -> None:
    """EveryPassageFits: a value is that of the texts in any case; an identity is as it stands."""
    search.put("a", "A", [Part("zebra", {"status": ("À faire",), "who": ("x:AB",)})])
    search.put("b", "B", [Part("zebra", {"status": ("Done",), "who": ("x:ab",)})])

    def found(key: str, values: frozenset[str]) -> list[str]:
        fits = Narrowing([(key, values)])
        return [one.ref for one in search.ask("zebra", narrowing=fits).passages]

    assert found("status", search.tagged("status", "à FAIRE")) == ["a"]
    assert found("who", frozenset({"x:ab"})) == ["b"]


def test_words_alone_still_find(search: Search) -> None:
    """WordsAloneStillFind: a passage of unknown meaning is found, and counted as unknown."""
    search.put("a", "Invoices", [Part("We keep each invoice.")])
    search.put("b", "Leave", [Part("Ask for leave a week before.")])

    found = search.ask("invoice", meaning=meaning(1, 0))

    assert [(one.words, one.by_words, one.by_meaning) for one in found.passages] == [
        ("We keep each invoice.", 1, None)
    ]
    assert found.not_learnt == 2


@pytest.mark.parametrize("few", [0, 1_000])
def test_what_shares_only_the_meaning_is_found(
    search: Search, few: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operational principle: a question asked in other words, however meanings are read."""
    monkeypatch.setattr("kb_mcp.search.FEW", few)
    search.put("a", "Invoices", [Part("We keep each invoice.", {"who": ("ada",)})])
    search.put("b", "Leave", [Part("Ask for leave a week before.", {"who": ("bo",)})])
    for digest, text in search.to_learn("a model"):
        search.learn(digest, meaning(1, 0) if "invoice" in text else meaning(0, 1))

    assert words(search, "bills", meaning=meaning(1, 0.1))[0] == "We keep each invoice."
    bo_alone = Narrowing([("who", frozenset({"bo"}))])
    assert words(search, "bills", meaning=meaning(1, 0.1), narrowing=bo_alone) == [
        "Ask for leave a week before."
    ]


@pytest.mark.parametrize("asked", [meaning(1, 0, made_by="a newer one"), meaning(1, 0, 0)])
def test_two_models_are_not_compared(search: Search, asked: Meaning) -> None:
    """WordsAloneStillFind: what another model learnt counts as not learnt, and breaks nothing."""
    search.put("a", "Invoices", [Part("We keep each invoice.")])
    ((digest, _),) = search.to_learn("a model")
    search.learn(digest, meaning(1, 0))

    found = search.ask("invoice", meaning=asked)

    assert [one.by_meaning for one in found.passages] == [None]
    assert found.not_learnt == 1
    assert len(search.to_learn("a newer one")) == 1


def test_what_is_beyond_the_limits_comes_last(search: Search) -> None:
    """The operational principle: after all that comes up to them in one way, and is not lost."""
    texts = {
        "both": ("Invoices are kept: invoice by invoice.", (1, 0)),
        "words": ("An invoice, an invoice, an invoice.", (0, 1)),
        "meaning": ("Bills are retained.", (1, 0.1)),
        "neither": ("Of the many things that somebody said that day, one was the invoice.", (0, 1)),
    }
    for ref, (said, _) in texts.items():
        search.put(ref, "", [Part(said)])
    for digest, text in search.to_learn("a model"):
        direction = next(means for said, means in texts.values() if said in text)
        search.learn(digest, meaning(*direction))

    found = search.ask("invoice", meaning=meaning(1, 0))
    limited = found.limited(Limits(0.7, 0.9))

    assert found.within == 4
    assert limited.within == 3
    assert [one.ref for one in limited.passages][3] == "neither"
    assert set(limited.passages) == set(found.passages)
    kept = [one.ref for one in found.passages if one.ref != "neither"]
    assert [one.ref for one in limited.passages][:3] == kept
    assert found.limited(Limits(1, 1)).within == 2


def test_no_limit_leaves_nothing_out(search: Search) -> None:
    """The word limit: with 0 and 0, what points away from the question comes in its turn too."""
    search.put("a", "A", [Part("An invoice.")])
    search.put("b", "B", [Part("Rota.")])
    for (digest, _), direction in zip(search.to_learn("a model"), [(1, 0), (-1, 0.1)], strict=True):
        search.learn(digest, meaning(*direction))

    found = search.ask("invoice", meaning=meaning(1, 0))

    assert found.limited(Limits(0, 0)) == found
    assert found.within == 2


def test_what_points_elsewhere_is_as_good_as_the_nearest(search: Search) -> None:
    """The operational principle: where nothing is near, no limit tells one from another."""
    search.put("a", "A", [Part("Leave.")])
    search.put("b", "B", [Part("Rota.")])
    for number, (digest, _) in enumerate(search.to_learn("a model"), 1):
        search.learn(digest, meaning(-number, 1))

    found = search.ask("zebra", meaning=meaning(1, 0))

    assert found.limited(Limits(1, 1)).within == 2


@pytest.mark.parametrize("said", ["", "0.4", "0.4 0.8 1", "40 85", "0.4 nan", "-0.1 0", "a b"])
def test_what_is_no_share_is_refused(said: str) -> None:
    """The message says which limits there are to set."""
    with pytest.raises(RefusedError, match="not two shares from 0 to 1, for words and for meaning"):
        Limits.read(said)


def test_a_search_says_how_deep_it_went(search: Search) -> None:
    """What was left out because there were too many is not passed over in silence."""
    for number in range(201):
        search.put(str(number), "Invoices", [Part(f"Invoice number {number}.")])

    assert search.ask("invoice").deeper
    assert not search.ask("number 7", narrowing=Narrowing([("none", frozenset({"x"}))])).deeper


def test_a_passage_stands_where_it_is_said_to(search: Search) -> None:
    """PassagesAreOfTheirText: word for word, at its place, under its heading, and none missing."""
    paragraphs = [f"Step {number}. " + "Pause the queue and look. " * 12 for number in range(20)]
    text = "# Rollback\n\nBefore.\n\n## Steps\n\n" + "\n\n".join(paragraphs)
    search.put("a", "Runbook", [Part(text)])

    found = search.ask("queue look rollback").passages

    assert len(found) > 3
    assert all(text[one.start : one.start + len(one.words)] == one.words for one in found)
    assert {one.heading for one in found} == {"Rollback", "Rollback > Steps"}
    assert all(any(f"Step {number}. " in one.words for one in found) for number in range(20))


def test_no_passage_is_a_heading_alone(search: Search) -> None:
    """The purpose, passages that answer: a heading goes with what stands below it."""
    long = "The queue was full. " * 58
    search.put("a", "A", [Part(f"# Talk\n\nShort words.\n\n## Details\n\n### Morning\n\n{long}")])
    search.put("b", "B", [Part("## To do\n\n### Water it\n\n### Sell it\n\n")])

    assert [one[:25] for one in search.passages("a")] == [
        "# Talk\n\nShort words.",
        "## Details\n\n### Morning\n\n",
    ]
    assert search.passages("b") == ["## To do\n\n### Water it\n\n### Sell it"]


def test_a_long_block_is_cut_and_a_fence_is_not_a_heading(search: Search) -> None:
    """PassagesAreOfTheirText: a paragraph without an end is cut, and a comment is no heading."""
    search.put("a", "Notes", [Part("```sh\n# not a heading\n\nls\n```\n\n" + "word " * 2000)])

    found = search.ask("word heading").passages

    assert all(len(one.words) <= 1_200 for one in found)
    assert {one.heading for one in found} == {""}


@pytest.mark.parametrize(
    ("piece", "ends"),
    [
        ("Rule {} says that no invoice of that year is kept for longer. ", "longer. "),
        ("See the rule {} (it says that no invoice is kept!) ", "kept!) "),
        ("| Region {} | Kept. Each invoice, for ten years, by its clerk |\n", "clerk |\n"),
        ("- Region {} keeps each. None is lost, whatever its year\n", "year\n"),
        ("region {} and then ", " "),
        ("x{}", ""),
    ],
)
def test_a_long_paragraph_is_cut_where_something_ends(piece: str, ends: str) -> None:
    """The trade-off on the cut: after a line, a sentence, or a word, the first that there is."""
    text = "".join(piece.format(number) for number in range(1_000))

    cuts = cut([Part(text)], "")

    assert len(cuts) > 3
    assert all(600 <= len(one.words) <= 1_200 for one in cuts[:-1])
    assert [one.words for one in cuts[:-1] if not one.words.endswith(ends)] == []


def test_a_sentence_that_ends_early_is_no_place_to_cut() -> None:
    """The trade-off on the cut: a passage is not made short to end with a sentence."""
    cuts = cut([Part("It is late. " + "word " * 1_000)], "")

    assert len(cuts[0].words) > 1_100


@pytest.mark.parametrize("question", ["a AND (", "NEAR(", '"of', "the of", "col:umn"])
def test_a_question_is_words_and_no_query(search: Search, question: str) -> None:
    """Whatever is typed is looked for as it stands, and breaks nothing."""
    search.put("a", "Invoices", [Part("We keep each invoice.")])

    assert words(search, question) == []


@pytest.mark.parametrize("question", ["", "?", '"', "*", "-"])
def test_a_question_without_a_word_is_refused(search: Search, question: str) -> None:
    """To have found nothing says something only where something was looked for."""
    with pytest.raises(RefusedError, match="needs a word"):
        search.ask(question)


def test_a_heading_without_measure_costs_no_more_than_its_length(search: Search) -> None:
    """One line of a page holds up neither a refresh nor whoever asks meanwhile."""
    heading = f"# {'#' * 200_000} x{' ' * 200_000}y"
    began = monotonic()

    search.put("a", "Odd " * 10_000, [Part("\n\n".join([heading, *["A word."] * 5_000]))])

    assert monotonic() - began < 10
    assert max(len(text) for _, text in search.to_learn("model")) < 2_000


def test_a_question_of_small_words_is_asked_too(search: Search) -> None:
    """WordsAloneStillFind: words that any text holds are left out only when others are left."""
    search.put("wiki:9", "Who we are", [Part("Who are we?")])

    assert [one.ref for one in search.ask("Who are we?").passages] == ["wiki:9"]


def test_every_word_of_a_question_is_looked_for(search: Search) -> None:
    """The operational principle: a long question may hold the word that counts at its end."""
    search.put("wiki:9", "Rare", [Part("The zyzzyva sleeps.")])
    asked = " ".join(f"word{number}" for number in range(100))

    assert [one.ref for one in search.ask(f"{asked} zyzzyva").passages] == ["wiki:9"]
    with pytest.raises(RefusedError, match="2000 characters at most"):
        search.ask("long " * 500)


def test_two_values_of_one_tag_are_both_asked_for(search: Search) -> None:
    """EveryPassageFits: neither of two labels takes the place of the other."""
    search.put("a", "A", [Part("zebra", {"label": ("api", "late")})])
    search.put("b", "B", [Part("zebra", {"label": ("late",)})])
    both = Narrowing([("label", frozenset({"api"})), ("label", frozenset({"late"}))])

    assert [one.ref for one in search.ask("zebra", narrowing=both).passages] == ["a"]


def test_copies_of_one_text_take_one_place(search: Search) -> None:
    """TheSameWordsAreGivenOnce: what others say in the same words is named, and not repeated."""
    said = "The parrot protocol says that nobody feeds the bird after noon. " * 5
    search.put("wiki:7", "Parrot", [Part(said)])
    search.put("wiki:8", "Copy of Parrot", [Part(said)])
    search.put("chat:1", "Monday", [Part("Parrot, yes.")])
    search.put("chat:2", "Tuesday", [Part("Parrot, yes.")])

    found = {one.ref: [same.ref for same in one.also] for one in search.ask("parrot").passages}

    assert found in (
        {"wiki:7": ["wiki:8"], "chat:1": [], "chat:2": []},
        {"wiki:8": ["wiki:7"], "chat:1": [], "chat:2": []},
    )


def test_who_says_the_same_is_found_by_it(search: Search) -> None:
    """TheSameWordsAreGivenOnce: one whose title the question does not share is named as well."""
    said = "The parrot protocol says that nobody feeds the bird after noon. " * 5
    search.put("wiki:7", "Zebra", [Part(said, {"scope": ("wiki/ENG",)})])
    search.put("wiki:8", "Parrots", [Part(said, {"scope": ("wiki/HR",)})])
    within = Narrowing([("scope", frozenset({"wiki/ENG"}))])

    (one,) = search.ask("zebra").passages
    (alone,) = search.ask("zebra", narrowing=within).passages

    assert (one.ref, [same.ref for same in one.also]) == ("wiki:7", ["wiki:8"])
    assert (alone.ref, alone.also) == ("wiki:7", ())


def test_what_no_moment_is_known_of_is_counted(search: Search) -> None:
    """TheUndatedAreCounted: left out of a question about some days, unless another part fits."""
    ada, bo = {"who": ("ada",)}, {"who": ("bo",)}
    search.put("a", "A", [Part("The zebra eats.", ada)])
    search.put("b", "B", [Part("The zebra eats.", ada), Part("It sleeps.", ada, MONDAY)])
    search.put("c", "C", [Part("The zebra eats.", bo), Part("It sleeps.", ada, FRIDAY)])
    about = Narrowing([("who", frozenset({"ada"}))], until=FRIDAY)

    found = search.ask("zebra", narrowing=about)

    assert [one.ref for one in found.passages] == ["b"]
    assert found.undated == 1
    assert search.ask("zebra").undated == 0


def test_accents_and_case_part_no_words(search: Search) -> None:
    """The words of a question are found however they are written."""
    search.put("a", "Congés", [Part("Les congés sont à demander en août.")])

    assert words(search, "AOUT conges") == ["Les congés sont à demander en août."]


@pytest.mark.parametrize("direction", [(0.0, 0.0), (float("nan"), 1.0), (float("inf"), 1.0), ()])
def test_a_meaning_without_direction_is_refused(direction: tuple[float, ...]) -> None:
    """What a model sends is not trusted: such a meaning would be near to nothing, or to all."""
    with pytest.raises(RefusedError, match="nothing can be compared with"):
        meaning(*direction)
