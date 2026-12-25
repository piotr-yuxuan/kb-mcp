"""What a reader sees on a site's page is what the copy says, and nothing that only draws it."""

from __future__ import annotations

from pathlib import Path

import pytest

from kb_mcp.world.html import markdown

SITE = "https://site.example.invalid"
RECORDED = Path(__file__).parent / "fixtures" / "sandbox"


def written(html: str) -> str:
    """Write a page whose links stay as they are."""
    return markdown(html, lambda address: address)


@pytest.mark.parametrize(
    ("html", "wanted"),
    [
        ("<p>zero&#x200b;width</p>", "zerowidth"),
        ("<p>launched \\uD83D\\uDE80.</p>", "launched 🚀."),
        ("<p>one\nline</p>", "one line"),
        ("<p>one<br/>two</p>", "one\ntwo"),
        ("<h2>A<br/>b</h2>", "## A b"),
        ("<p>10<sup>6</sup> of H<sub>2</sub>O</p>", "10^6 of H_2O"),
        ("<p><strong><br/></strong></p>", ""),
        ("<p>&lt;script&gt;x&lt;/script&gt;</p>", "<script>x</script>"),
        ("<p>a</p><script>steal()</script>", "a"),
        ('<p>a</p><iframe src="http://x"></iframe>', "a\n\n[iframe, not copied]"),
        ('<ol start="3"><li>c</li><li>d</li></ol>', "3. c\n4. d"),
        (
            '<ul class="inline-task-list"><li class="checked">Ship</li><li>Test</li></ul>',
            "- [x] Ship\n- [ ] Test",
        ),
        ("<ul><li>Outer<ul><li>Inner</li></ul></li></ul>", "- Outer\n  - Inner"),
        ('<p><a href="javascript:alert(1)">here</a></p>', "here"),
        ('<p><a href="https://a.example/x">https://a.example/x</a></p>', "https://a.example/x"),
        ('<p><a href="/x" class="user-mention">A Person</a></p>', "@A Person"),
        (
            '<p><img class="emoticon" data-emoji-fallback=":tick:" alt="(tick)"/></p>',
            "(tick)",
        ),
        ('<p><img src="/a/my%20plan.png?width=4"/></p>', "[image: my plan.png]"),
        ('<p><img src="http://[your-host]/logo.png"/></p>', "[image: logo.png]"),
        ('<p><img src="https://a.example"/></p>', "[image]"),
        (f'<ol start="{"9" * 5_000}"><li>c</li></ol>', "999999999. c"),
        ("<pre>a ``` b</pre>", "````\na ``` b\n````"),
        ("<p>run <code>ls</code></p>", "run `ls`"),
    ],
)
def test_a_shape_says_what_a_reader_sees(html: str, wanted: str) -> None:
    """Each shape that the site was seen to send."""
    assert written(html) == wanted


def test_a_merged_cell_is_said_in_each_row() -> None:
    """A row of a table can be read alone, as a passage that holds it is."""
    html = (
        "<table><tr><th>A</th><th>B</th><th>C</th></tr>"
        '<tr><td colspan="2">Wide</td><td rowspan="3">Tall</td></tr>'
        "<tr><td>Left</td><td>a|b</td></tr><tr><td>Short</td></tr></table>"
    )

    assert written(html).splitlines() == [
        "| A | B | C |",
        "| --- | --- | --- |",
        "| Wide | Wide | Tall |",
        "| Left | a\\|b | Tall |",
        "| Short |  | Tall |",
    ]


def test_no_table_grows_without_measure() -> None:
    """A cell may say that it spans a hundred places, and a thousand of them may."""
    cell = f'<td colspan="100" rowspan="100">{"word " * 100}</td>'
    page = f"<table><tr>{cell * 1_000}</tr>{'<tr><td>x</td></tr>' * 300}</table>"

    said = written(page)

    assert len(said) < 10 * len(page)
    assert said.count("word") == 100 * 1_000


def test_what_only_a_browser_fills_in_is_said_to_be_missing() -> None:
    """A gap is named, with what the site would have asked, and never passed off as a text."""
    said = written((RECORDED / "view-probe-classic-jira.html").read_text())

    assert "issues of Jira (project = PRB ORDER BY key)" in said
    assert "Loading" not in said
    assert "Getting issue details" not in said
    assert "[PRB-3](https://site.example.invalid/browse/PRB-3) in a sentence." in said


def test_what_is_folded_away_is_read() -> None:
    """A text that the site hides behind a title is there for whoever opens it."""
    said = written((RECORDED / "view-probe-inline-elements.html").read_text())

    assert "## Outer\n\nOuter text.\n\n### Inner\n\nInner text." in said


def test_a_language_that_the_site_does_not_know_is_kept() -> None:
    """The complaint of the site's formatter goes, and the language that it names stays."""
    said = written((RECORDED / "description-eng-code.html").read_text())

    assert "```typescript\n<ThemeProvider" in said
    assert "Unable to find" not in said


def test_no_attribute_of_the_page_is_said() -> None:
    """Accounts, colours and ids are in the page, and no reader sees them."""
    for page in RECORDED.glob("*.html"):
        said = written(page.read_text())
        assert "account-1" not in said
        assert "local-id" not in said
        assert "style=" not in said


def test_a_text_nested_too_deep_is_refused_whole() -> None:
    """The parser would cut it without a word, and its first part would pass for all of it."""
    with pytest.raises(ValueError, match="too deep"):
        written("<div>" * 5000 + "the end" + "</div>" * 5000)
