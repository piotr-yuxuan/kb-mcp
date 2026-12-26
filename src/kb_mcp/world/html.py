"""The one place that knows a site's HTML: what each of its shapes says, in Markdown.

What a reader sees is kept; what only draws it is not. A text is written as its author typed it.
Whoever changes what this gives raises `made_by` in the readers of Confluence and of Jira.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import unquote

from lxml import html

from kb_mcp.copy import seen
from kb_mcp.world import marks

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from lxml.html import HtmlElement

HEADINGS = frozenset(f"h{level}" for level in range(1, marks.DEEPEST + 1))
LISTS = frozenset({"ul", "ol"})
BLOCKS = frozenset(
    {*HEADINGS, *LISTS, "p", "div", "table", "pre", "blockquote", "hr", "section", "details", "dl"}
)
# What stands before and after the words of an element. Without the mark of an exponent, ten to
# the sixth would read as one hundred and six.
EMPHASIS = {
    **dict.fromkeys(("strong", "b"), ("**", "**")),
    **dict.fromkeys(("em", "i"), ("*", "*")),
    **dict.fromkeys(("del", "s"), ("~~", "~~")),
    "sup": ("^", ""),
    "sub": ("_", ""),
}
NOT_COPIED = frozenset(
    {"iframe", "frame", "object", "embed", "video", "audio", "canvas", "svg", "math"}
)
CODE = frozenset({"code", "tt", "kbd", "samp"})
# What only draws, waits or controls: its words are nobody's.
UNSAID = frozenset(
    {"toc-macro", "aui-icon", "refresh-issues-bottom", "expand-control-icon", "hidden", "icon"}
    | {"issue-placeholder", "error", "jim-sortable-dark-layout"}
)
UNSAID_TAGS = frozenset(
    {"script", "style", "noscript", "template", "button", "input", "select", "textarea"}
    | {"colgroup", "caption"}
)
# What the site fills in once the page is open in a browser: the page itself does not hold it.
FILLED_LATER = {
    "jira-table": "issues of Jira",
    "metadata-summary-macro": "a report of page properties",
}
# No table that somebody reads is wider, and longer words are not said again where a cell spans.
WIDEST = 100
LONGEST_REPEATED = 200
NO_LANGUAGE = frozenset({"none", "plain", "text"})
JIRA_QUERY = re.compile(r'"jqlQuery">([^<]+)<')
PANELS = {"information": "Info", "note": "Note", "tip": "Tip", "warning": "Warning"}
# How a block that is no plain words begins, as this module writes it.
BLOCK_MARK = re.compile(r"```|~~~|[-*+] |\d+\. |\||>|#{1,6} ")
LANGUAGE = re.compile(r"brush:\s*([\w+#-]+)")
LANGUAGE_CLASS = re.compile(r"\b(?:code|language)-([\w+#-]+)")
LANGUAGE_REFUSED = re.compile(r"formatter for language: ([^\s.]+)")


def markdown(said: str, link: Callable[[str], str]) -> str:
    """Write a page's HTML as Markdown; `link` says what an address is written as."""
    said = seen.words(said)
    if not said.strip():
        return ""
    parser = html.HTMLParser(huge_tree=True)
    whole = html.document_fromstring(f"<div>{said}</div>", parser=parser)
    if any("LIMIT" in fault.type_name or "depth" in fault.message for fault in parser.error_log):
        message = "the text is nested too deep to be read whole"
        raise ValueError(message)
    try:
        return seen.words("\n\n".join(_Writer(link).blocks(whole)))
    except RecursionError:
        message = "the text is nested too deep to be read whole"
        raise ValueError(message) from None


class _Writer:
    def __init__(self, link: Callable[[str], str]) -> None:
        self.link = link
        self.level = 1
        self.by_tag = {
            **dict.fromkeys(HEADINGS, self.heading),
            **dict.fromkeys(LISTS, lambda element: ["\n".join(self.items(element))]),
            "table": self.table,
            "hr": lambda _: ["---"],
            "pre": self.code,
            "blockquote": lambda element: [_quoted(self.blocks(element))],
        }
        self.among = {
            "br": lambda _: "\n",
            "img": _image,
            "a": self.anchor,
            **dict.fromkeys(CODE, self.literal),
            **dict.fromkeys(NOT_COPIED, lambda element: f"[{element.tag}, not copied]"),
        }
        # The first that an element is of: a block of code is a panel too.
        self.by_kind = {
            "codeContent": self.code,
            "preformattedContent": self.code,
            "code": self.code_panel,
            "preformatted": self.code_panel,
            "confluence-information-macro": self.panel,
            "panel": self.panel,
            "expand-container": self.fold,
        }

    def blocks(self, element: HtmlElement) -> list[str]:
        """Give the blocks that an element holds, each run of plain words being one."""
        written: list[str] = []
        run = _words(element.text)
        for child in element:
            if _is_block(child):
                written.extend((_tidy(run), *self.block(child)))
                run = _words(child.tail)
            else:
                run += self.inline(child) + _words(child.tail)
        return [block for block in (*written, _tidy(run)) if block.strip()]

    def block(self, element: HtmlElement) -> list[str]:
        """Write one element that stands apart from the words around it."""
        kinds = _kinds(element)
        if _unsaid(element):
            return []
        later = _filled_later(element)
        if later:
            return [later]
        if element.tag in self.by_tag:
            return self.by_tag[element.tag](element)
        write = next((self.by_kind[kind] for kind in self.by_kind if kind in kinds), self.blocks)
        return write(element)

    def heading(self, element: HtmlElement) -> list[str]:
        """Write a heading on one line."""
        said = " ".join(self.blocks(element)).replace("\n", " ")
        if not said:
            return []
        self.level = int(element.tag[1])
        return [marks.heading(self.level, said)]

    def fold(self, element: HtmlElement) -> list[str]:
        """Write what the site folds away under a title: the title is a heading one level down."""
        above = self.level
        self.level = above + 1
        title = " ".join(
            _tidy(self.within(one)) for one in element.find_class("expand-control")[:1]
        )
        inside = [
            block
            for child in element
            if "expand-control" not in _kinds(child)
            for block in self.block(child)
        ]
        written = [marks.heading(self.level, title or "Folded"), *inside]
        self.level = above
        return written

    def code_panel(self, element: HtmlElement) -> list[str]:
        """Write a panel that is a block of code, under its title if it has one."""
        headers = element.find_class("codeHeader")
        title = [f"**{_tidy(self.within(one)).strip('*')}**" for one in headers]
        return title + self.code(element)

    def panel(self, element: HtmlElement) -> list[str]:
        """Write a panel as a quote that opens with its title, or with what kind it is.

        The title is its own: that of a block of code within it stands over that block.
        """
        names = (PANELS.get(kind.rpartition("-")[2]) for kind in _kinds(element))
        name = next(filter(None, names), "Panel")
        for header in [child for child in element if "panelHeader" in _kinds(child)]:
            name = _tidy(self.within(header)).strip("*") or name
            header.drop_tree()
        inside = self.blocks(element)
        if inside and not BLOCK_MARK.match(inside[0]):
            inside[0] = f"**{name}:** {inside[0]}"
        elif inside:
            # What opens with a mark, such as a block of code, is one at the start of a line alone.
            inside.insert(0, f"**{name}:**")
        return [_quoted(inside)] if inside else []

    def code(self, element: HtmlElement) -> list[str]:
        """Write a block of code, with the language that the site says it is in."""
        pre = element if element.tag == "pre" else next(element.iter("pre"), element)
        said = pre.text_content()
        looked = (
            LANGUAGE.search(pre.get("data-syntaxhighlighter-params", "")),
            LANGUAGE_CLASS.search(pre.get("class", "")),
            LANGUAGE_REFUSED.search(element.text_content()),
        )
        language = next((found[1] for found in looked if found), "")
        language = "" if language in NO_LANGUAGE else language
        return [marks.fenced(said, language)] if said.strip("\n") else []

    def items(self, element: HtmlElement) -> Iterator[str]:
        """Write the lines of a list, what an item holds being set in under its mark."""
        number = _count(element, "start")
        for child in element:
            if child.tag in LISTS:
                yield from ("  " + line for line in self.items(child))
                continue
            if child.tag != "li":
                continue
            mark = f"{number}. " if element.tag == "ol" else "- "
            if "data-inline-task-id" in child.attrib or "inline-task-list" in _kinds(element):
                mark += "[x] " if "checked" in child.get("class", "") else "[ ] "
            number += 1
            blocks = self.blocks(child)
            lines = "\n".join(blocks).split("\n") if blocks else []
            if lines:
                yield mark + lines[0]
                yield from (" " * (3 if element.tag == "ol" else 2) + line for line in lines[1:])

    def table(self, element: HtmlElement) -> list[str]:
        """Write a table; a cell that spans several places is said again in each of them."""
        rows: list[list[str]] = []
        headed = False
        down: dict[int, tuple[int, str]] = {}
        for row in element.iter("tr"):
            if next(row.iterancestors("table")) is not element:
                continue
            cells = [cell for cell in row if cell.tag in {"td", "th"}]
            headed = headed or (not rows and bool(cells) and all(c.tag == "th" for c in cells))
            line = self.row(cells, down)
            if any(line):
                rows.append(line)
        if not rows:
            return []
        width = max(map(len, rows))
        head = rows.pop(0) if headed else []
        head += [""] * (width - len(head))
        return ["\n".join(f"| {' | '.join(row)} |" for row in (head, ["---"] * width, *rows))]

    def row(self, cells: list[HtmlElement], down: dict[int, tuple[int, str]]) -> list[str]:
        """Give the cells of one row, `down` holding those that reach it from above."""
        line: list[str] = []
        waiting = iter(cells)
        farthest = max(down, default=-1)
        while True:
            left, said = down.pop(len(line), (0, ""))
            if left:
                if left > 1:
                    down[len(line)] = (left - 1, said)
                line.append(said)
                continue
            cell = next(waiting, None)
            if cell is None:
                if farthest < len(line):
                    return line
                line.append("")
                continue
            blocks = self.blocks(cell)
            said = "<br>".join(blocks).replace("\n", "<br>").replace("|", "\\|")
            below = min(_count(cell, "rowspan"), WIDEST) - 1
            for _ in range(max(min(_count(cell, "colspan"), WIDEST - len(line)), 1)):
                if below > 0:
                    down[len(line)] = (below, said if len(said) <= LONGEST_REPEATED else "")
                line.append(said)
                # Words are said again wherever the cell reaches; what is longer, only once.
                said = "" if "<br>" in said or len(said) > LONGEST_REPEATED else said

    def inline(self, element: HtmlElement) -> str:
        """Write an element that stands among words."""
        if not isinstance(element.tag, str) or _unsaid(element):
            return ""
        if element.tag in self.among:
            return self.among[element.tag](element)
        kinds = _kinds(element)
        if "jira-issue" in kinds and element.find_class("issue-placeholder"):
            return "".join(map(self.anchor, element.find_class("jira-issue-key")))
        said = self.within(element)
        core = said.strip()
        if not core:
            return said
        before, after = EMPHASIS.get(element.tag, ("", ""))
        if before and not core.startswith(before):
            return said.replace(core, f"{before}{core}{after}", 1)
        return f"[{core}]" if kinds & {"status-macro", "aui-lozenge"} else said

    def literal(self, element: HtmlElement) -> str:
        """Write words of code between marks that they cannot close."""
        said = self.within(element)
        mark = "``" if "`" in said else "`"
        return f"{mark}{said}{mark}" if said.strip() else said

    def within(self, element: HtmlElement) -> str:
        """Write all that an element holds, as words among words."""
        said = _words(element.text)
        for child in element:
            said += self.inline(child) + _words(child.tail)
        return said

    def anchor(self, element: HtmlElement) -> str:
        """Write a link; one whose words are its own address is that address alone."""
        said = _tidy(self.within(element)).replace("\n", " ")
        address = element.get("href", "")
        if "confluence-embedded-file" in _kinds(element):
            return f"[file: {element.get('data-linked-resource-default-alias') or 'unnamed'}]"
        if "user" in element.get("class", ""):
            return f"@{said.removeprefix('@')}" if said else ""
        address = f"https:{address}" if address.startswith("//") else address
        if not address.startswith(("http://", "https://", "/", "mailto:")):
            return said
        target = self.link(address)
        if said in {"", address, target}:
            return target
        return f"[{said}]({target})"


def _is_block(element: HtmlElement) -> bool:
    return element.tag in BLOCKS or any(True for _ in element.iter(*BLOCKS))


def _kinds(element: HtmlElement) -> set[str]:
    return set(element.get("class", "").split())


def _unsaid(element: HtmlElement) -> bool:
    return element.tag in UNSAID_TAGS or not UNSAID.isdisjoint(_kinds(element))


def _words(said: str | None) -> str:
    """Give the words of a source, whose lines end where its editor pleased."""
    return re.sub(r"\s+", " ", said or "")


def _filled_later(element: HtmlElement) -> str:
    """Say what stands where the site leaves a gap that only a browser fills."""
    name = next((FILLED_LATER[kind] for kind in _kinds(element) if kind in FILLED_LATER), None)
    if name is None or element.xpath(".//td"):
        return ""
    asked = [element.get("data-cql", "")]
    asked += [JIRA_QUERY.search(said) for said in element.xpath(".//@data-wikimarkup")]
    query = next((one if isinstance(one, str) else one[1] for one in asked if one), "")
    said = f"{name} ({query})" if query else name
    return f"[{said}, which the site fills in only when the page is open in a browser]"


def _count(element: HtmlElement, name: str) -> int:
    """Give a number that an element states of itself, or one; of a number without end, a part."""
    said = element.get(name, "1")
    return int(said[:9]) if said.isdecimal() else 1


def _tidy(said: str) -> str:
    lines = (re.sub(r" {2,}", " ", line).strip() for line in said.split("\n"))
    return "\n".join(line for line in lines if line)


def _quoted(blocks: list[str]) -> str:
    lines = "\n\n".join(blocks).split("\n")
    return "\n".join(f"> {line}".rstrip() for line in lines)


def _image(element: HtmlElement) -> str:
    alt = element.get("alt", "").strip()
    if "emoticon" in element.get("class", ""):
        shown = element.get("data-emoji-fallback", "")
        return alt if not shown or shown.startswith(":") else shown
    address = element.get("src", "")
    if "/images/icons/" in address or "/universal_avatar/" in address:
        return alt
    # Its author may have typed anything there: it is taken apart as words, and never refused.
    path = re.split(r"[?#]", address, maxsplit=1)[0].rpartition("//")[2].partition("/")[2]
    last = unquote(path.rpartition("/")[2])
    name = element.get("data-linked-resource-default-alias") or alt or (last if "." in last else "")
    return f"[image: {name}]" if name else "[image]"
