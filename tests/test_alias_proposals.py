"""One full name that identities of two issuers hold: ``index`` proposes, and never joins.

The rules are the concepts page's, "person", and the data layout's, "Persons": a full name
that one identity alone holds in each of two issuers or more is perhaps one person's, and
the line of ``aliases.toml`` that would join them is given. The people are invented.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from kb_mcp.cli.main import main
from kb_mcp.kernel.names import ExitStatus
from kb_mcp.mirror.markdown import Mention
from kb_mcp.search.persons import PersonRow, Proposal, joined
from tests.mirrors import issue, page, write
from tests.test_cli import logged_as

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.capture import CaptureFixture

NOW = datetime(2026, 10, 20, tzinfo=UTC)
ADA = "atlassian:5b10a"
ADA_CHAT = "entra-1:a"
ADA_FORUM = "forum:77"


def proposed(
    *held: tuple[str, str | None, int], aliases: dict[str, str] | None = None
) -> tuple[Proposal, ...]:
    """Give what the join proposes for names, each with its identity and its count of mentions."""
    rows = [
        PersonRow(document=document, role="commenter", name=name, identity=identity, updated=NOW)
        for number, (name, identity, count) in enumerate(held)
        for document in range(number * 100, number * 100 + count)
    ]
    found = joined(rows, {}, aliases or {})
    assert found == joined(reversed(rows), {}, aliases or {})
    return found.proposed


def test_one_full_name_of_two_issuers_is_proposed() -> None:
    """To Atlassian's identity, however few its mentions, else to the one with the most.

    Names are compared by their keys, whatever their case, accents and annotation. Three
    issuers make two proposals of one target, and a tie of mentions goes by text.
    """
    atlassian, chat = ("Ada Example", ADA, 2), ("Adá EXAMPLE (Guest)", ADA_CHAT, 3)
    assert proposed(atlassian, chat) == (
        Proposal(name="Ada Example", identity=ADA_CHAT, target=ADA, mentions=(3, 2)),
    )
    forum = ("Ada Example", ADA_FORUM, 4)
    assert [(each.identity, each.target, each.mentions) for each in proposed(chat, forum)] == [
        (ADA_CHAT, ADA_FORUM, (3, 4))
    ]
    tied = proposed(chat, ("Ada Example", ADA_FORUM, 3))
    assert [(each.identity, each.target) for each in tied] == [(ADA_FORUM, ADA_CHAT)]
    assert [(each.identity, each.target) for each in proposed(forum, chat, atlassian)] == [
        (ADA_CHAT, ADA),
        (ADA_FORUM, ADA),
    ]


def test_two_names_of_one_pair_are_proposed_once() -> None:
    """A person renamed on both sides holds both names: one line would join them."""
    pair = [(name, held, 1) for name in ("Ada Example", "Ada Sample") for held in (ADA, ADA_CHAT)]
    assert [(each.identity, each.target, each.mentions) for each in proposed(*pair)] == [
        (ADA_CHAT, ADA, (2, 2))
    ]


def test_an_identity_whose_names_are_two_persons_is_not_proposed() -> None:
    """Two lines of one identity would make a file that is refused, and one would be a guess."""
    names = [("Ada Example", ADA, 1), ("Ada Sample", "atlassian:other", 1)]
    both = [("Ada Example", ADA_CHAT, 1), ("Ada Sample", ADA_CHAT, 1)]
    assert proposed(*names, *both) == ()


@pytest.mark.parametrize(
    ("held", "aliases"),
    [
        ([("Ada", ADA, 1), ("Ada", ADA_CHAT, 1)], {}),
        ([("Ada (Data team)", ADA, 1), ("Ada (Data team)", ADA_CHAT, 1)], {}),
        ([("Ada Example", ADA, 1), ("Ada Sample", ADA_CHAT, 1)], {}),
        ([("Ada Example", None, 1), ("Ada Example", ADA_CHAT, 1)], {}),
        ([("Ada Example", ADA_CHAT, 1), ("Ada Example", "entra-1:b", 1)], {}),
        (
            [
                ("Ada Example", ADA, 1),
                ("Ada Example", ADA_CHAT, 1),
                ("Ada Example", "entra-1:b", 1),
            ],
            {},
        ),
        # The user has said which of the two is Ada: the other is her namesake.
        (
            [
                ("Ada Example", ADA, 1),
                ("Ada Example", ADA_CHAT, 1),
                ("Ada Example", "entra-1:b", 1),
            ],
            {ADA_CHAT: ADA},
        ),
        # The user has said that this one is Bo, whom no identity names.
        (
            [("Ada Example", ADA, 1), ("Ada Example", ADA_CHAT, 1), ("Bo Example", None, 1)],
            {ADA_CHAT: "Bo Example"},
        ),
    ],
    ids=[
        "one word",
        "one word annotated",
        "two names",
        "a name alone",
        "one issuer",
        "twice in one issuer",
        "a namesake left",
        "said to be another",
    ],
)
def test_namesakes_and_single_words_are_not_proposed(
    held: list[tuple[str, str | None, int]], aliases: dict[str, str]
) -> None:
    """Nor a name that no other issuer gives, nor what the aliases have settled."""
    assert proposed(*held, aliases=aliases) == ()


def test_identities_that_an_alias_makes_one_are_one() -> None:
    """Two accounts of one issuer joined by the user hold the name once, all mentions theirs."""
    held = [("Ada Example", ADA_CHAT, 2), ("Ada Example", "entra-1:b", 3), ("Ada Example", ADA, 1)]
    (found,) = proposed(*held, aliases={"entra-1:b": ADA_CHAT})
    assert (found.identity, found.target, found.mentions) == (ADA_CHAT, ADA, (5, 1))


def test_what_an_alias_settles_leaves_the_other_issuers_to_propose() -> None:
    """One of three said to be a person whom no identity names: the other two are perhaps one."""
    held = [(name, each, 1) for name, each in (("Ada Example", ADA), ("Ada Example", ADA_CHAT))]
    more = [("Ada Example", ADA_FORUM, 1), ("Bo Example", None, 1)]
    (found,) = proposed(*held, *more, aliases={ADA_CHAT: "Bo Example"})
    assert (found.identity, found.target) == (ADA_FORUM, ADA)


def test_a_pasted_proposal_joins_and_is_not_proposed_again(
    home: Path, tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    """The warning's line, pasted into ``aliases.toml``, makes one person of the two.

    It comes before the warning of the ambiguous name that it repairs, in the JSON's own
    list and in the log; a run that writes nothing gives none.
    """
    data, config = tmp_path / "data", tmp_path / "config.toml"
    config.write_text(f'data_dir = {json.dumps(str(data))}\nsearch_mode = "lexical"\n', "utf-8")
    ada = Mention(role="author", name="Ada Example", identity=ADA)
    chat = Mention(role="commenter", name="Ada Example", identity=ADA_CHAT, at=(NOW,))
    alone = Mention(role="author", name="Ada Example")
    write(data / "docs", page("1", "Loader", people=(ada,)))
    write(data / "docs", issue("PRB-1", "Loader fails", people=(chat,)))
    write(data / "docs", issue("PRB-2", "Loader fails again", people=(chat,)))
    write(data / "docs", page("2", "Rota", people=(alone,)))

    def index(*options: str) -> dict[str, object]:
        given = ["index", "--yes", "--config", str(config), "--format", "json", *options]
        assert main(given) == ExitStatus.OK
        return json.loads(capsys.readouterr().out)

    first = index()
    line = f'"{ADA_CHAT}" = "{ADA}"'
    assert first["warnings"] == [
        {
            "where": "Ada Example",
            "reason": "perhaps one person; if so, add to aliases.toml:"
            f" {line} (2 mentions, 1 mentions)",
        },
        {"where": "Ada Example", "reason": "could be 2 persons"},
    ]
    proposal = {"name": "Ada Example", "identity": ADA_CHAT, "target": ADA, "mentions": [2, 1]}
    assert first["counts"]["persons"]["proposed"] == [proposal]
    # A person each, and the name alone, which could be either.
    assert first["counts"]["persons"]["count"] == len([ADA, ADA_CHAT, "alone"])
    (logged,) = logged_as(home, "index.person_proposed")
    # A log's record has a name of its own.
    spelt = {"spelling" if key == "name" else key: each for key, each in proposal.items()}
    assert {key: logged[key] for key in spelt} == spelt

    unchanged = index()
    assert (unchanged["counts"]["persons"]["proposed"], unchanged["warnings"]) == ([], [])
    assert index("--rebuild")["warnings"] == first["warnings"]

    pasted = first["warnings"][0]["reason"].partition("aliases.toml: ")[2].rpartition(" (")[0]
    (data / "aliases.toml").write_text(f"{pasted}\n", "utf-8")
    after = index()
    assert (after["counts"]["persons"]["count"], after["warnings"]) == (1, [])
    assert after["counts"]["persons"]["proposed"] == []
