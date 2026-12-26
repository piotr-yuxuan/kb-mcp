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


def code(words: str, title: str = "") -> str:
    """Give a block of code as the site sends it, under its own title if it has one."""
    head = f'<div class="codeHeader panelHeader pdl"><b>{title}</b></div>' if title else ""
    pre = f'<pre data-syntaxhighlighter-params="brush: bash">{words}</pre>'
    inside = f'{head}<div class="codeContent panelContent pdl">{pre}</div>'
    return f'<div class="code panel pdl conf-macro output-block">{inside}</div>'


def warned(inside: str) -> str:
    """Give a warning as the site sends it."""
    kind = "confluence-information-macro"
    return f'<div class="{kind} {kind}-warning"><div class="{kind}-body">{inside}</div></div>'


def panel(inside: str, title: str = "") -> str:
    """Give a panel as the site sends it, under its own title if it has one."""
    head = f'<div class="panelHeader"><b>{title}</b></div>' if title else ""
    return f'<div class="panel">{head}<div class="panelContent">{inside}</div></div>'


ONE, TWO = "```bash\none\n```", "```bash\ntwo\n```"
PREFORMATTED = '<div class="preformattedContent panelContent"><pre>as is</pre></div>'


@pytest.mark.parametrize(
    ("html", "wanted"),
    [
        (code("one", "Deploy"), ["**Deploy**", ONE]),
        (f'<div class="preformatted panel">{PREFORMATTED}</div>', ["```\nas is\n```"]),
    ],
)
def test_a_block_of_code_is_no_quote(html: str, wanted: list[str]) -> None:
    """The site calls it a panel too, and a reader sees code under its title."""
    assert written(html) == "\n\n".join(wanted)


@pytest.mark.parametrize(
    ("html", "wanted"),
    [
        (
            warned(f"<p>Drain it.</p>{code('one')}<p>Then</p>{code('two', 'Second')}<p>Ask.</p>"),
            ["**Warning:** Drain it.", ONE, "Then", "**Second**", TWO, "Ask."],
        ),
        (
            panel(f"<p>Pause it.</p>{code('one', 'Undo it')}", "Rollback"),
            ["**Rollback:** Pause it.", "**Undo it**", ONE],
        ),
        (panel(code("one", "Undo it")), ["**Panel:** **Undo it**", ONE]),
        (warned(f"{code('one')}<p>After.</p>"), ["**Warning:**", ONE, "After."]),
        (panel(code("one")), ["**Panel:**", ONE]),
        (panel("<ul><li>a</li><li>b</li></ul>", "Steps"), ["**Steps:**", "- a\n- b"]),
        (panel(panel("<p>In.</p>", "Inner"), "Outer"), ["**Outer:**", "> **Inner:** In."]),
        (
            panel(f"<p>Out.</p>{panel('<p>In.</p>', 'Inner')}", "Outer"),
            ["**Outer:** Out.", "> **Inner:** In."],
        ),
    ],
)
def test_a_panel_keeps_all_that_it_holds(html: str, wanted: list[str]) -> None:
    """What a reader sees is kept: the words around each block, and each title over its own."""
    lines = "\n\n".join(wanted).split("\n")
    assert written(html) == "\n".join(f"> {line}".rstrip() for line in lines)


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
