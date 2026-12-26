"""What Person claims, by its interface."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import pytest

from kb_mcp.person import Persons
from kb_mcp.shared.refused import RefusedError
from tests.office import SITE

if TYPE_CHECKING:
    from tests.office import Office

ADA_WIKI, ADA_CHAT, BO, ADA_TOO = "wiki:ada", "chat:u1", "wiki:bo", "wiki:ada2"


@pytest.fixture
def persons() -> Persons:
    """Give what the sources mentioned: Ada under two issuers, and Bo."""
    persons = Persons(sqlite3.connect(":memory:"))
    persons.meet("page", [("Ada Example", ADA_WIKI), ("Bo Sample", BO)])
    persons.meet("talk", [("ada  éxample", ADA_CHAT)])
    return persons


def identities(persons: Persons, said: str) -> list[tuple[str, ...]]:
    """Give the identities of each person that a name could be of."""
    return [one.identities for one in persons.ask(said)]


def test_never_joined_unasked(persons: Persons) -> None:
    """NeverJoinedUnasked: two identities of one name stay two persons until I join them."""
    assert identities(persons, "Ada Example") == [(ADA_CHAT,), (ADA_WIKI,)]

    persons.join(ADA_WIKI, ADA_CHAT)

    assert identities(persons, "Ada Example") == [(ADA_CHAT, ADA_WIKI)]


def test_an_identity_is_never_open(persons: Persons) -> None:
    """AnIdentityIsNeverOpen: whoever asks by identity is given one person."""
    assert identities(persons, ADA_WIKI) == [(ADA_WIKI,)]


def test_three_are_one(persons: Persons) -> None:
    """ThreeAreOne, and EveryIdentityOfTheirs: joined to a second, and that one to a third."""
    persons.meet("mail", [("A. Example", "mail:a")])
    persons.join(ADA_WIKI, ADA_CHAT)
    persons.join(ADA_CHAT, "mail:a")

    ((found),) = persons.ask("A. Example")

    assert set(found.identities) == {ADA_WIKI, ADA_CHAT, "mail:a"}
    assert set(found.names) == {"Ada Example", "ada  éxample", "A. Example"}


def test_what_i_said_of_a_name_counts(persons: Persons) -> None:
    """WhatISaidOfANameCounts: a bare name is of whom I said it means, and of nobody else."""
    persons.meet("notes", [("Ada Example", None)])
    persons.mean("ada example", ADA_WIKI)

    (wiki,) = persons.ask(ADA_WIKI)
    (chat,) = persons.ask(ADA_CHAT)

    assert ":ada example" in wiki.known_by
    assert ":ada example" not in chat.known_by
    assert chat.perhaps == ()


def test_nobody_is_chosen(persons: Persons) -> None:
    """NobodyIsChosen: a name of two persons gives both, each with an identity to ask by."""
    persons.meet("other page", [("Ada Example", ADA_TOO)])

    assert len(persons.ask("ADA EXAMPLE")) == 3


def test_no_issuer_can_take_a_bare_name(persons: Persons) -> None:
    """AnOpenMentionIsTold: an identity that is written as a name is still no such name."""
    persons.meet("page 2", [("Bo Sample", "name:ada example"), ("Ada Example", None)])

    (bo,) = persons.ask("name:ada example")

    assert ":ada example" not in bo.known_by


def test_an_open_mention_is_told(persons: Persons) -> None:
    """AnOpenMentionIsTold: it counts for neither, and whoever asks about one hears of it."""
    persons.meet("notes", [("Ada Example", None)])

    (wiki,) = persons.ask(ADA_WIKI)

    assert wiki.known_by == {ADA_WIKI}
    assert wiki.perhaps == ("Ada Example",)


def test_a_bare_name_waits_for_its_identity(persons: Persons) -> None:
    """ABareNameWaitsForItsIdentity: known by name alone, then by the one who bears it."""
    persons.meet("notes", [("Cy Sample", None)])
    (alone,) = persons.ask("cy sample")
    assert (alone.names, alone.identities, alone.known_by) == (
        ("Cy Sample",),
        (),
        frozenset({":cy sample"}),
    )

    persons.meet("page", [("Cy Sample", "wiki:cy")])

    (known,) = persons.ask("Cy Sample")
    assert known.known_by == {"wiki:cy", ":cy sample"}


def test_a_bare_name_is_one_person_s(persons: Persons) -> None:
    """The operational principle: mentions of one name by which nobody has an identity are one's."""
    persons.meet("notes", [("Cy Sample", None)])
    persons.meet("chat", [("cy  sample", None)])

    (found,) = persons.ask("Cy Sample")

    assert set(found.names) == {"Cy Sample", "cy  sample"}


def test_the_last_meaning_of_a_name_counts(persons: Persons) -> None:
    """The action mean: whom I say last takes the place of whom I had said before."""
    persons.mean("Ada", ADA_WIKI)
    persons.mean("ada", ADA_CHAT)

    (found,) = persons.ask("Ada")

    assert found.identities == (ADA_CHAT,)


def test_taken_back_is_as_before(persons: Persons) -> None:
    """TakenBackIsAsBefore: one thing that I said holds no more, and all else stands."""
    persons.meet("notes", [("Ada", None)])
    before = persons.ask(ADA_WIKI)
    persons.join(BO, "wiki:bo")
    persons.join(ADA_WIKI, ADA_CHAT)
    persons.mean("Ada", ADA_WIKI)

    persons.take_back("Ada")
    persons.take_back(ADA_CHAT, ADA_WIKI)

    assert persons.ask(ADA_WIKI) == before
    with pytest.raises(RefusedError):
        persons.take_back("Ada")


def test_a_name_may_mean_a_name(persons: Persons) -> None:
    """The action mean: a short name leads to a full one, and a ring of names ends."""
    persons.meet("notes", [("Sam", None), ("Samuel Sample", None)])
    persons.mean("Sam", "Samuel Sample")

    (found,) = persons.ask("sam")
    assert found.known_by == {":sam", ":samuel sample"}

    persons.mean("Samuel Sample", "Sam")
    assert len(persons.ask("sam")) == 1


def test_proposed_are_the_same_names_of_two_issuers(persons: Persons) -> None:
    """The action propose: until I have joined them."""
    persons.mean("Ada Example", ADA_WIKI)
    assert [by for _, _, by in persons.propose()] == [(ADA_CHAT, ADA_WIKI)]

    persons.join(ADA_WIKI, ADA_CHAT)

    assert persons.propose() == []


def test_two_of_one_issuer_are_not_proposed(persons: Persons) -> None:
    """The action propose: whoever issues identities tells its own persons apart by them."""
    persons.meet("page", [("Ada Example", ADA_WIKI), ("Ada Example", ADA_TOO)])

    assert [by for _, _, by in persons.propose()] == [(ADA_CHAT, ADA_WIKI), (ADA_CHAT, ADA_TOO)]


def test_nobody_is_nobody(persons: Persons) -> None:
    """The action ask: a name that no source has mentioned is of nobody, and joins nothing."""
    assert persons.ask("Zed") == ()
    with pytest.raises(RefusedError, match="No source says that"):
        persons.join(ADA_WIKI, "wiki:zed")
    with pytest.raises(RefusedError, match="No source says that"):
        persons.mean("Ada", "Zed")


def test_a_name_that_means_somebody_forgotten_is_nobody(persons: Persons) -> None:
    """The actions: nobody is given, where no source has mentioned them."""
    persons.meet("wiki:9", [("Zed Example", "a:9")])
    persons.mean("Zeddy", "a:9")
    persons.meet("wiki:9", [])

    assert persons.ask("Zeddy") == ()
    with pytest.raises(RefusedError, match="No source says that a person known as Zeddy"):
        persons.one("Zeddy")


def test_a_document_that_mentions_nobody_any_more(persons: Persons) -> None:
    """The action meet: what a document said before is taken back when it is read again."""
    persons.meet("talk", [])

    assert identities(persons, "Ada Example") == [(ADA_WIKI,)]


def test_joined_by_a_command_i_am_asked_about_as_one(office: Office) -> None:
    """The operational principle: what is written under two names reaches whoever asks about one."""
    office.site.people |= {"acc-9": "A. Example"}
    office.site.write("3", "Refunds", "<p>A refund takes two days.</p>", authorId="acc-9")
    office.run("refresh", "--yes")
    assert "Refunds" not in office.run("ask", "refund", "--who", "Ada Example").out

    assert office.run("join", "atlassian:acc-1", "atlassian:acc-9", "--yes").status == 0

    assert "[wiki:3] Refunds" in office.run("ask", "refund", "--who", "Ada Example").out
    assert "atlassian:acc-1 and atlassian:acc-9 are one person" in office.run("person").out
    office.run("take-back", "atlassian:acc-9", "atlassian:acc-1", "--yes")
    assert "Refunds" not in office.run("ask", "refund", "--who", "Ada Example").out


def test_all_that_i_said_outlives_the_copy(office: Office) -> None:
    """MyFileSaysAllISaid: taken in by a new copy, it says the same of everybody."""
    odd = 'O"Brien \\ \x7f=[#] É'
    office.site.people |= {"acc-8": "A. Example", "acc-9": odd}
    for number, who in (("3", "acc-8"), ("4", "acc-9")):
        office.site.write(number, "Refunds", "<p>A refund takes two days.</p>", authorId=who)
    office.run("refresh", "--yes")
    office.run("join", "atlassian:acc-1", "atlassian:acc-8", "--yes")
    office.run("join", "atlassian:acc-1", "atlassian:acc-9", "--yes")
    office.run("mean", odd, "Ada Example", "--yes")
    office.run("mean", "Ada", odd, "--yes")
    file = office.home / "names.toml"
    file.write_text(office.run("person", "--toml").out)
    said = office.run("person").out
    assert said.count("are one person") == said.count(" means ") == 2

    office.environ["KB_MCP_DATA_DIR"] = str(office.home / "new")
    office.run("follow", "confluence", SITE, "ENG", "--name", "wiki", "--yes")
    office.run("refresh", "--yes")
    assert office.run("person").out == ""

    assert "4 lines taken in" in office.run("join", "--file", str(file), "--yes").aside
    assert office.run("person").out == said


def test_names_of_the_old_program_are_taken_in(office: Office) -> None:
    """The action take in: a name, or an identity, then who it is; one that cannot be is named."""
    office.site.people |= {"acc-9": "Ada Example"}
    office.site.write("3", "Refunds", "<p>A refund takes two days.</p>", authorId="acc-9")
    office.run("refresh", "--yes")
    file = office.home / "aliases.toml"
    file.write_text(
        '"atlassian:acc-9" = "atlassian:acc-1"\n'
        '"Ada" = "atlassian:acc-1"\n'
        '"Bo" = "p-0123456789abcdef"\n'
        '"entra-1:a77" = "atlassian:acc-1"\n'
        '"atlassian:acc-1" = "Ada Example"\n'
    )

    taken = office.run("join", "--file", str(file), "--yes")

    assert taken.status == 1
    assert "2 lines taken in" in taken.aside
    for left_out in ("Bo = p-", "entra-1:a77 = ", "atlassian:acc-1 = Ada Example"):
        assert f"Left out: {left_out}" in taken.aside
    assert "No source says that Ada Example is an identity" in taken.aside
    said = office.run("person").out
    assert "atlassian:acc-1 and atlassian:acc-9 are one person" in said
    assert "Ada means atlassian:acc-1" in said
    assert said.count("\n") == 2


@pytest.mark.parametrize(
    "written",
    [
        '"Ada" = ["atlassian:acc-1", "atlassian:acc-9"]',
        '"Ada" = "atlassian:acc-1"\n"áda" = "atlassian:acc-9"',
    ],
)
def test_a_file_gives_a_name_one_meaning(office: Office, written: str) -> None:
    """The action take in: each thing that the file says holds, or I am told why it does not."""
    office.site.people |= {"acc-9": "A. Example"}
    office.site.write("3", "Refunds", "<p>A refund takes two days.</p>", authorId="acc-9")
    office.run("refresh", "--yes")
    file = office.home / "names.toml"
    file.write_text(written)

    for _ in range(2):
        taken = office.run("join", "--file", str(file), "--yes")

        assert taken.status == 1
        assert "1 lines taken in" in taken.aside
        assert "= atlassian:acc-9: An earlier line of this file says whom" in taken.aside
        assert "Ada means atlassian:acc-1" in office.run("person").out


def test_a_name_that_holds_a_colon_comes_back(office: Office) -> None:
    """MyFileSaysAllISaid: also where no source gives the name, which is no identity."""
    office.run("refresh", "--yes")
    office.run("mean", "Team: Ops", "Ada Example", "--yes")
    file = office.home / "names.toml"
    file.write_text(office.run("person", "--toml").out)
    office.run("take-back", "Team: Ops", "--yes")

    assert office.run("join", "--file", str(file), "--yes").status == 0

    assert "Team: Ops means Ada Example" in office.run("person").out


@pytest.mark.parametrize(
    ("written", "why"),
    [
        ("Ada = ", "is not in TOML, at line 1"),
        (f"Ada = {'[' * 100_000}", "is not in TOML"),
        ('Ada = "Ada Example"\n[more]\nBo = "Bo Sample"', "more is not a text, nor a list of"),
        ("Ada = 7", "Ada is not a text, nor a list of"),
        (None, "cannot be read: No such file"),
    ],
)
def test_a_file_of_names_that_is_none_is_refused(
    office: Office, written: str | None, why: str
) -> None:
    """The action take in: nothing is taken from it, and it is said where it goes wrong."""
    file = office.home / "names.toml"
    if written is not None:
        file.write_text(written)

    refused = office.run("join", "--file", str(file), "--yes")

    assert (refused.status, why in refused.aside) == (1, True), refused.aside
    assert office.run("person").out == ""


def test_to_join_takes_two(office: Office) -> None:
    """The message says what to type."""
    file = ("--file", "names.toml")
    for typed in ((), ("a:1",), ("a:1", *file), ("a:1", "a:2", *file)):
        assert "Give two identities, or --file" in office.run("join", *typed, "--yes").aside
    assert "Give a name, or --toml" in office.run("person", "Ada", "--toml").aside


def test_an_accent_is_not_a_letter_of_another_script(persons: Persons) -> None:
    """Two that differ only in case, accents or spaces are one name; two letters are not."""
    persons.meet("a", [("Hélène  Example", "x:1"), ("ガ", "x:2")])

    assert persons.one("helene example").identities == ("x:1",)
    with pytest.raises(RefusedError, match="No source says that a person known as カ"):
        persons.one("カ")


def test_whoever_asks_is_told_whom_to_ask_about(persons: Persons) -> None:
    """Nobody is chosen: the refusal says who it could be, or who bears a part of the name."""
    persons.meet("a", [("Sam Sample", "x:1"), ("Sam Sample", "x:2"), ("Sam Other", "x:3")])

    with pytest.raises(RefusedError, match=r"any of 2.*Sam Sample \(x:1\); Sam Sample \(x:2\)"):
        persons.one("Sam Sample")
    with pytest.raises(RefusedError, match="There is Sam Other; Sam Sample"):
        persons.one("Sam")
