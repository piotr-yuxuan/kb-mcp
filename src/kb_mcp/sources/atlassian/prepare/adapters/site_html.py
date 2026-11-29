"""The site's rendered HTML, made plain for pandoc: the one module that knows its markup.

Confluence's ``view`` bodies and Jira's rendered fields are HTML that the site renders
for its own pages. Every class name, data attribute, macro name and address pattern the
mirror relies on is a constant of this module, and each kind of markup is one small
construct: when the site changes its HTML, the fix is here. Markup that no construct
knows stays visible as a placeholder that names it, with its content kept.

``normalise`` returns HTML that pandoc writes as Markdown without raw HTML, apart from
``sub`` and ``sup``: a few tags and attributes, visible text only, a table whose cells
hold blocks as a list of its rows, a mirrored document linked by its ref and an asset by
its relative path, and nothing that runs or fetches.
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from pathlib import PurePosixPath
from typing import Protocol, override
from urllib.parse import parse_qs, unquote, urlsplit

from lxml.etree import ErrorTypes, LxmlError
from lxml.html import Element, HtmlElement, HTMLParser, document_fromstring, tostring
from lxml.html.builder import E
from pydantic import Field, InstanceOf

from kb_mcp.kernel.names import ISSUE_KEY
from kb_mcp.kernel.records import Record
from kb_mcp.mirror.markdown import one_line, visible

# The attribute of the wrapper that the site renders around a macro's output.
MACRO = "data-macro-name"
# What an issue macro, Confluence's or Jira's, names: an issue's key, or a query's id.
JIRA_KEY = "data-jira-key"
# The parts of a panel: its title, and what holds its content.
PANEL_HEADER = "panelHeader"
PANEL_CONTENT = "panelContent"
INFORMATION_BODY = "confluence-information-macro-body"
# The titles of an information panel and of a code macro, as Confluence renders them;
# the sandbox's own panels and code have none.
INFORMATION_TITLE = "title"
CODE_HEADER = "codeHeader"
# A code macro's highlighter parameters, such as "brush: py; gutter: false".
CODE_PARAMETERS = "data-syntaxhighlighter-params"
BRUSH = re.compile(r"(?:^|;)\s*brush:\s*([A-Za-z0-9_+#.-]+)")
PLAIN_BRUSHES = frozenset({"none", "plain", "text"})
# Jira's code: its pre's class, such as "code-python", else its renderer's error message.
CODE_CLASS = re.compile(r"(?:^|\s)code-([A-Za-z0-9_+#.-]+)")
RENDERER_ERROR = "error"
FORMATTER = re.compile(r"source-code formatter for language: ([A-Za-z0-9_+#.-]+)\.")
EXPAND_TITLE = "expand-control-text"
EXPAND_CONTENT = "expand-content"
# The query of a page properties report, which the site computes in the browser.
REPORT_QUERY = "data-cql"
# An inline task list, and a task that is done.
TASK_LIST = "inline-task-list"
TASK_DONE = "checked"
# What an image or a link names: an attachment by id, within the page that holds it, a
# page or a blog post by id, or a person. The view gives an attachment's id without the
# "att" that the v2 API puts before it.
LINKED_ID = "data-linked-resource-id"
LINKED_TYPE = "data-linked-resource-type"
LINKED_CONTAINER = "data-linked-resource-container-id"
LINKED_NAME = "data-linked-resource-default-alias"
LINKED_ATTACHMENT = "attachment"
LINKED_DOCUMENTS = frozenset({"page", "blogpost"})
LINKED_PERSON = "userinfo"
ATTACHMENT_PREFIX = "att"
# Jira's class of a link to a person.
PERSON_CLASS = "user-hover"

# Addresses on the site: an attached file, a page or a blog post, an issue, a profile, an icon.
CONFLUENCE_FILE = re.compile(
    r"/wiki/download/(?:attachments|thumbnails)/(?P<owner>[0-9]+)/(?P<name>[^/?#]+)"
)
JIRA_FILE = re.compile(
    r"/(?:rest/api/[23]/attachment/content|secure/attachment|secure/thumbnail)/(?P<id>[0-9]+)"
)
DOCUMENT_ADDRESSES = (
    re.compile(r"/wiki/spaces/[^/]+/pages/(?P<id>[0-9]+)(?:[/?].*)?"),
    re.compile(
        r"/wiki/spaces/[^/]+/blog/(?:[0-9]{4}/[0-9]{2}/[0-9]{2}/)?(?P<id>[0-9]+)(?:[/?].*)?"
    ),
)
VIEW_PAGE = "/wiki/pages/viewpage.action"
VIEW_PAGE_ID = "pageId"
ISSUE_ADDRESS = re.compile(rf"/browse/(?P<key>{ISSUE_KEY.pattern})(?:[/?].*)?")
PROFILE = re.compile(r"/(?:wiki|jira)/people/[^/]+|/secure/ViewProfile\.jspa")
SITE_ICON = re.compile(r"/images/icons/|/universal_avatar/")
KEPT_SCHEMES = frozenset({"http", "https", "mailto"})
WEB_PREFIXES = ("http://", "https://")
# An emoticon's class, and the emoji that stands for it, unless a short name such as
# ":check_mark:".
EMOTICON = "emoticon"
EMOJI_FALLBACK = "data-emoji-fallback"
SHORT_NAME = re.compile(r"\A:[^:\s]+:\Z")
# An emoji that the site leaves escaped as UTF-16's surrogate pair, such as "\uD83D\uDE80",
# and the elements of code, in which it stays as written.
ESCAPED_PAIR = re.compile(r"\\u(d[89ab][0-9a-f]{2})\\u(d[c-f][0-9a-f]{2})", re.IGNORECASE)
VERBATIM = frozenset({"pre", "code", "tt"})

# Elements that are interface or code, never content: removed with what they hold.
REMOVED = (
    "//comment()|//processing-instruction()|//script|//style|//noscript|//template"
    "|//button|//form|//input|//select|//textarea|//link|//meta"
)
# Embedded content that Markdown cannot show: a placeholder names it.
EMBEDDED = "//iframe|//frame|//object|//embed|//video|//audio|//canvas|//svg|//math"
# The tags that pandoc writes as Markdown, kept with these attributes only.
ATTRIBUTES: dict[str, frozenset[str]] = {
    **dict.fromkeys(
        ("p", "br", "hr", "div", "blockquote", "ul", "li", "dl", "dt", "dd", "pre"),
        frozenset[str](),
    ),
    **dict.fromkeys(("h1", "h2", "h3", "h4", "h5", "h6"), frozenset[str]()),
    **dict.fromkeys(("table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption"), frozenset()),
    **dict.fromkeys(("strong", "b", "em", "i", "s", "del", "strike", "sub", "sup"), frozenset()),
    "ol": frozenset({"start"}),
    "code": frozenset({"class"}),
    "a": frozenset({"href"}),
    "img": frozenset({"src", "alt"}),
}
# Containers of blocks that pandoc would keep as raw HTML: they become plain divisions.
BLOCKS = frozenset(
    {"section", "article", "header", "footer", "main", "aside", "nav", "figure", "figcaption"}
    | {"details", "summary", "center", "address", "fieldset", "legend"}
)
# The only class kept: a code block's language, as pandoc reads it.
LANGUAGE = re.compile(r"language-[A-Za-z0-9_+#.-]+")
HEADING = re.compile(r"h([1-6])")
# An XPath test that an element has the class $name, given with a space on each side.
HAS_CLASS = "contains(concat(' ', normalize-space(@class), ' '), $name)"
# Jira's panels, which no macro wraps, and the test that one holds code.
JIRA_PANEL = f"//*[not(@{MACRO})][{HAS_CLASS.replace('$name', "' panel '")}]"
JIRA_CODE = " or ".join(
    HAS_CLASS.replace("$name", f"' {kind} '") for kind in ("code", "preformatted")
)
DEEPEST = 6
# A table's own rows; what shows, text or an image; a merged cell's span, at most 999; the
# wrapper of a cell's image or macro; and what a cell holds that a pipe table cannot: two
# paragraphs, or one beside more, a line break, another block, code holding a "|".
ROWS = "./tr|./*/tr"
SHOWS = "normalize-space() or descendant-or-self::img"
SPAN = re.compile(r"[1-9][0-9]{0,2}")
CELL_WRAPPER = f"//*[self::td or self::th]/div[{HAS_CLASS.replace('$name', "' content-wrapper '")}]"
CELL_BLOCKS = (
    BLOCKS
    | {"div", "blockquote", "ul", "ol", "dl", "pre", "table", "hr"}
    | {f"h{level}" for level in range(1, DEEPEST + 1)}
)
HOLDS_BLOCKS = (
    f"count(.//p) > 1 or p[../node()[not(self::p)][{SHOWS}]] or .//br"
    " or .//*[self::code or self::tt][contains(., '|')]"
    f" or .//*[{' or '.join(f'self::{tag}' for tag in CELL_BLOCKS)}]"
)


class LinkTargets(Record):
    """What a body can point to in the mirror, by the key or id that the site's links give.

    ``documents`` maps it to the document's ref, ``titles`` to its title; ``files`` maps
    (it, attachment id) and ``names`` (it, file name) to an asset's path relative to
    ``docs/``, or to None when its file was not downloaded.
    """

    site: str | None
    documents: Mapping[str, str]
    titles: Mapping[str, str]
    files: Mapping[tuple[str, str], PurePosixPath | None]
    names: Mapping[tuple[str, str], PurePosixPath | None]


class RenderContext(Record):
    """The document whose HTML is normalised: its key or id, its file, and the mirror.

    ``shift`` moves every heading down by that many levels, for a comment under its own
    heading. ``unsupported`` counts the constructs shown as placeholders, by name.
    """

    owner: str
    here: PurePosixPath
    link_targets: LinkTargets
    shift: int = 0
    unsupported: InstanceOf[Counter[str]] = Field(default_factory=Counter[str])

    def relative(self, target: PurePosixPath) -> str:
        """Link a file of the mirror from this document's file."""
        return posixpath.relpath(target, self.here.parent)

    def on_site(self, address: str) -> str | None:
        """Return the path and query of an address on the site, or None elsewhere."""
        try:
            parts, site = urlsplit(address), urlsplit(self.link_targets.site or "")
        except ValueError:
            return None
        own = site.hostname is not None and (parts.scheme, parts.hostname) == (
            site.scheme,
            site.hostname,
        )
        local = not parts.scheme and not parts.netloc and parts.path.startswith("/")
        return parts.path + (f"?{parts.query}" if parts.query else "") if own or local else None

    def absolute(self, address: str) -> str | None:
        """Return an address readers can follow, or None for one they cannot.

        A site path takes the site's address when it is set; http, https and mailto
        addresses elsewhere stay; anything else, such as an in-page anchor or a
        ``javascript:`` address, is None.
        """
        path = self.on_site(address)
        if path is not None:
            return path if self.link_targets.site is None else self.link_targets.site + path
        try:
            scheme = urlsplit(address).scheme
        except ValueError:
            return None
        return address if scheme in KEPT_SCHEMES else None


class Construct(Protocol):
    """One kind of markup, and how it is rewritten in place."""

    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Rewrite this element, which the construct's pass found."""


def replace(element: HtmlElement, new: HtmlElement) -> None:
    """Put a new element where one was, keeping the text that followed it."""
    new.tail = element.tail
    element.getparent().replace(element, new)


def part(element: HtmlElement, name: str) -> HtmlElement | None:
    """Return the macro's own first element, in document order, that has this class.

    An element inside a macro that this one holds is that macro's, not this one's; the
    element itself is never its own part.
    """
    depth = len(element.xpath(f"ancestor-or-self::*[@{MACRO}]"))
    found = element.xpath(
        f"descendant::*[{HAS_CLASS}][count(ancestor::*[@{MACRO}]) = $depth][1]",
        name=f" {name} ",
        depth=depth,
    )
    return found[0] if found else None


def new(tag: str, text: str | None = None, *children: HtmlElement | None) -> HtmlElement:
    """Return a new element with this text, then these children, those that exist."""
    created = Element(tag)
    created.text = text
    created.extend(child for child in children if child is not None)
    return created


def placeholder(context: RenderContext, name: str, note: str = "unsupported") -> HtmlElement:
    """Return a visible, bracketed mark standing for a construct not shown, and count it."""
    context.unsupported[name] += 1
    return new("em", f"[{note} {name}]")


def unescaped(text: str) -> str:
    """Return the text with each escaped surrogate pair as the character that it encodes."""
    return ESCAPED_PAIR.sub(lambda pair: bytes.fromhex(pair[1] + pair[2]).decode("utf-16-be"), text)


class Visible(Construct):
    """Every node: its text, the text that follows it and its attributes made visible.

    It runs first, so that what every other construct reads is clean. An escaped emoji
    becomes its character before the cleaning, so that it hides nothing; in code it stays.
    """

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Remove the characters that show nothing, or reorder what is shown."""
        code = any(ancestor.tag in VERBATIM for ancestor in element.iterancestors())
        if element.tail:
            element.tail = visible(element.tail if code else unescaped(element.tail))
        if not isinstance(element.tag, str):  # a comment or a processing instruction
            return
        code = code or element.tag in VERBATIM
        if element.text:
            element.text = visible(element.text if code else unescaped(element.text))
        for name, value in element.attrib.items():
            element.set(name, visible(value if code else unescaped(value)))


class Removed(Construct):
    """Interface, code and comments: removed with what they hold."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Remove the element, keeping the text that followed it."""
        element.drop_tree()


class Unsupported(Construct):
    """A macro that no construct knows: its name shown, its rendered content kept."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Put a placeholder naming the macro, else saying a panel, before its content."""
        name = element.get(MACRO)
        mark = placeholder(context, f"macro: {name}" if name else "panel")
        mark.tail, element.text = element.text, None
        element.insert(0, mark)
        element.drop_tag()


UNSUPPORTED = Unsupported()


class AsRendered(Construct):
    """A macro whose output reads well as the site renders it: its wrapper goes."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Keep what the macro rendered."""
        element.drop_tag()


AS_RENDERED = AsRendered()


class HtmlPart(Record):
    """A macro shown by one part of its output, such as an excerpt include's content."""

    name: str  # the class of the part kept

    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Keep the part alone, or show the macro as unsupported when it has none."""
        kept = part(element, self.name)
        if kept is None:
            UNSUPPORTED.rewrite(element, context)
            return
        replace(element, kept)
        kept.drop_tag()


class Panel(Record):
    """A panel: a blockquote whose first line is its label in bold.

    The label is the panel's kind and its title, such as "Note: Heads up"; a custom
    panel is named by its title alone, or "Panel".
    """

    kind: str  # empty for a custom panel
    body: str  # the class of the part that holds its content
    header: str  # the class of the part that holds its title, when it has one

    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Make the panel a labelled blockquote."""
        body = part(element, self.body)
        if body is None:
            UNSUPPORTED.rewrite(element, context)
            return
        header = part(element, self.header)
        # A title is the panel's own, never one within its content.
        own = header is not None and body not in header.iterancestors()
        title = header.text_content().strip() if own else ""
        label = new("strong", ": ".join(filter(None, (self.kind, title))) or "Panel")
        replace(element, new("blockquote", None, new("p", None, label), body))


class Code(Construct):
    """A code macro or panel: its title in bold if it has one, then its code, in its language."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Make it a ``pre`` holding its code alone, its language as a class.

        The language is the brush's, else the ``pre``'s class's, else the renderer's message's.
        """
        source = next(element.iter("pre"), None)
        if source is None:
            UNSUPPORTED.rewrite(element, context)
            return
        error = part(element, RENDERER_ERROR)
        named = (
            BRUSH.search(source.get(CODE_PARAMETERS, ""))
            or CODE_CLASS.search(source.get("class", ""))
            or FORMATTER.search("" if error is None else error.text_content())
        )
        language = named.group(1).lower() if named else ""
        code = new("code", source.text_content())
        if language and language not in PLAIN_BRUSHES:
            code.set("class", f"language-{language}")
        header = part(element, CODE_HEADER)
        title = None if header is None else new("p", None, new("strong", header.text_content()))
        replace(element, new("div", None, title, new("pre", None, code)))


class Status(Construct):
    """A status lozenge: its text in brackets."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Make the lozenge ``[TEXT]``."""
        text = element.text_content().strip()
        element.clear(keep_tail=True)
        element.text = f"[{text}]"
        element.drop_tag()


class Expand(Construct):
    """An expand: a heading with its title, then its content, always shown."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Make the expand a heading one level below the heading before it."""
        content = part(element, EXPAND_CONTENT)
        if content is None:
            UNSUPPORTED.rewrite(element, context)
            return
        title = part(element, EXPAND_TITLE)
        before = element.xpath(
            "preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6][1]"
        )
        level = int(before[0].tag[1]) + 1 if before else 2  # the title is the first level
        text = "" if title is None else title.text_content().strip()
        heading = new(f"h{min(level, DEEPEST)}", text)
        replace(element, new("div", None, heading, content))


class Computed(Record):
    """A report that the site computes in the browser: named, with its query."""

    name: str
    query: str  # the attribute that holds the query

    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Replace the report with a placeholder naming it, and its query."""
        query = next((node.get(self.query) for node in element.iter() if node.get(self.query)), "")
        mark = placeholder(context, self.name, "not mirrored:")
        mark.tail = " " if query else None
        replace(element, new("p", None, mark, new("code", query) if query else None))


class IssueMacro(Construct):
    """An issue macro: a link to the issue by its key, or a placeholder for a query's issues."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Make the macro a link to its issue, by its own link if on another site, for links."""
        key = element.get(JIRA_KEY, "")
        if ISSUE_KEY.fullmatch(key):
            given = next((link.get("href", "") for link in element.iter("a")), "")
            foreign = given.lower().startswith(WEB_PREFIXES) and context.on_site(given) is None
            shown = new("a", key)
            shown.set("href", given if foreign else f"/browse/{key}")
        else:
            shown = placeholder(context, "Jira issues", "not mirrored:")
        replace(element, shown)


# What each macro of the site becomes; a macro absent from this table is unsupported.
MACROS: dict[str, Construct] = {
    "info": Panel(kind="Info", body=INFORMATION_BODY, header=INFORMATION_TITLE),
    "note": Panel(kind="Note", body=INFORMATION_BODY, header=INFORMATION_TITLE),
    "warning": Panel(kind="Warning", body=INFORMATION_BODY, header=INFORMATION_TITLE),
    "tip": Panel(kind="Tip", body=INFORMATION_BODY, header=INFORMATION_TITLE),
    "panel": Panel(kind="", body=PANEL_CONTENT, header=PANEL_HEADER),
    "code": Code(),
    "status": Status(),
    "expand": Expand(),
    "include": AS_RENDERED,
    "excerpt": AS_RENDERED,
    "excerpt-include": HtmlPart(name=PANEL_CONTENT),
    "children": AS_RENDERED,
    "details": AS_RENDERED,
    "jira": AS_RENDERED,
    "blog-posts": AS_RENDERED,
    "detailssummary": Computed(name="page properties report", query=REPORT_QUERY),
    # Marks that carry nothing that the text, or the attachments' section, lacks.
    **dict.fromkeys(("anchor", "toc", "view-file"), Removed()),
}


class Macro(Construct):
    """Any macro's wrapper: rewritten as the table of macros says."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Rewrite the macro by its name."""
        MACROS.get(element.get(MACRO, ""), UNSUPPORTED).rewrite(element, context)


class HtmlTask(Construct):
    """A task of an inline task list: ``[x]`` when done, ``[ ]`` otherwise."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Mark the task's state before its text."""
        done = TASK_DONE in element.get("class", "").split()
        element.text = ("[x] " if done else "[ ] ") + (element.text or "")


class Image(Construct):
    """An image: its local asset, its plain text, or a link to where it is, never fetched."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Show the image's asset, or its plain text, or link it with its alt text.

        An attachment is named by its data attributes (its page and id, else its page
        and file name) or by its address (an id, or a page and a file name); one without
        a file says so. An emoticon, whatever its host, is its fallback's emoji, else its
        alt text; an icon or an avatar of the site, its alt text. Any other image is a link
        alone.
        """
        source = element.get("src", "")
        path = (context.on_site(source) or "").partition("?")[0]
        confluence = CONFLUENCE_FILE.fullmatch(path)
        jira = JIRA_FILE.match(path)
        linked = element.get(LINKED_ID) if element.get(LINKED_TYPE) == LINKED_ATTACHMENT else None
        by_id: tuple[str, str] | None = None
        by_name: tuple[str, str] | None = None
        if linked:
            # What the attributes leave out, the address may give.
            address_owner = confluence["owner"] if confluence else context.owner
            owner = element.get(LINKED_CONTAINER) or address_owner
            address_name = unquote(confluence["name"]) if confluence else ""
            by_id = (owner, ATTACHMENT_PREFIX + linked)
            by_name = (owner, element.get(LINKED_NAME) or address_name)
        elif confluence:
            by_name = (confluence["owner"], unquote(confluence["name"]))
        elif jira:
            by_id = (context.owner, jira["id"])
        if (
            EMOJI_FALLBACK in element.attrib
            or EMOTICON in element.get("class", "").split()
            or SITE_ICON.search(path)
        ):
            text = SHORT_NAME.sub("", element.get(EMOJI_FALLBACK, "")) or element.get("alt", "")
            replace(element, new("span", one_line(text)))
            return
        files, names = context.link_targets.files, context.link_targets.names
        asset = (files.get(by_id) if by_id else None) or (
            names.get(by_name) if by_name and by_name[1] else None
        )
        # A name decoded from an address was not in the tree when it was cleaned.
        alt = one_line(element.get("alt") or (by_name[1] if by_name else "")) or "image"
        if asset is not None:
            image = new("img")
            image.set("src", context.relative(asset))
            image.set("alt", alt)
            replace(element, image)
            return
        address = context.absolute(source) or ""
        link = new("a", alt)
        if address.lower().startswith(WEB_PREFIXES):
            link.set("href", address)
        link.tail = " (image not downloaded)" if by_id or by_name else None
        replace(element, new("span", None, link))


class HtmlLink(Construct):
    """A link: a mirrored document's by its ref, a person's as text, else as readers follow it."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Point the link at a document's ref, at the site, or nowhere, keeping its text.

        A document is named by its data attributes, or by its address on the site; a link
        whose text is a web address takes the document's title. A person's link, by its
        data attribute, its address or its class, is ``@`` and its text, unlinked.
        """
        href = element.get("href", "")
        path = context.on_site(href) or ""
        page, _, query = path.partition("?")
        if (
            element.get(LINKED_TYPE) == LINKED_PERSON
            or PROFILE.fullmatch(page)
            or PERSON_CLASS in element.get("class", "").split()
        ):
            name = element.text_content().strip()
            replace(element, new("span", "@" + name.removeprefix("@") if name else ""))
            return
        found = [
            match["id"] for pattern in DOCUMENT_ADDRESSES if (match := pattern.fullmatch(path))
        ]
        if page == VIEW_PAGE:
            found += parse_qs(query).get(VIEW_PAGE_ID, [])
        issue = ISSUE_ADDRESS.fullmatch(path)
        linked = element.get(LINKED_ID) if element.get(LINKED_TYPE) in LINKED_DOCUMENTS else None
        key = linked or (found[0] if found else issue["key"] if issue else "")
        ref = context.link_targets.documents.get(key)
        address = context.absolute(href)
        if ref is not None:
            title = one_line(context.link_targets.titles[key])
            if title.strip() and element.text_content().strip().lower().startswith(WEB_PREFIXES):
                del element[:]
                element.text = title
            element.set("href", ref)
        elif address is not None:
            element.set("href", address)
        else:
            element.drop_tag()


class HtmlEmbed(Construct):
    """Embedded content, such as a video or a frame: a placeholder names it."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Replace the element with a placeholder naming its tag."""
        replace(element, placeholder(context, f"element: {element.tag}"))


class TableHead(Construct):
    """A table whose first row is all header cells: that row becomes its head."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Move a first row of header cells into a ``thead``, where it was: after a caption."""
        rows = element.xpath("./tr|./tbody/tr")
        if (
            element.find("thead") is not None
            or not rows
            or {cell.tag for cell in rows[0]} != {"th"}
        ):
            return
        holder = rows[0].getparent()
        at = element.index(rows[0] if holder is element else holder)
        element.insert(at, new("thead", None, rows[0]))


class HtmlTable(Construct):
    """A table: a pipe table, or a list of its rows where a cell holds blocks."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Spread its merged cells, then leave it to pandoc or make it a list of its rows.

        A merged cell of inline content is copied into each position that it covers, one that
        holds blocks kept in its first; the list leaves out a row or a cell that shows nothing.
        A head row of inline cells labels the other rows' cells when one shows, else is a row.
        """
        for empty in element.xpath(f".//p[not({SHOWS})]"):
            empty.drop_tree()
        below: dict[int, tuple[int, HtmlElement]] = {}  # by column: rows covered, and by what
        for row in element.xpath(ROWS):
            given, placed = list(row), []
            while given or below.keys() - range(len(placed)):
                column = len(placed)
                if column in below:
                    placed.append(deepcopy(below[column][1]))
                    continue
                cell = given.pop(0) if given else new("td")  # a short row's missing cell
                width, height = (
                    int(value) if SPAN.fullmatch(value := cell.get(name, "").strip()) else 1
                    for name in ("colspan", "rowspan")
                )
                filler = new(cell.tag) if cell.xpath(f"boolean({HOLDS_BLOCKS})") else cell
                placed += [cell, *(deepcopy(filler) for _ in range(width - 1))]
                below |= dict.fromkeys(range(column, column + width), (height, filler))
            row[:] = placed
            below = {at: (rows - 1, filler) for at, (rows, filler) in below.items() if rows > 1}
        if not element.xpath(f"boolean(({ROWS})/*[{HOLDS_BLOCKS}])"):
            return
        shown = element.xpath(f"({ROWS})[{SHOWS}]")
        labels = element.xpath(f"./thead/tr[1][not(*[{HOLDS_BLOCKS}])]") if len(shown) > 1 else []
        heads = {at: one_line(cell.text_content()) for row in labels for at, cell in enumerate(row)}
        for paragraph in element.xpath(f"({ROWS})/*[not({HOLDS_BLOCKS})]/p"):
            paragraph.drop_tag()  # an inline cell's one paragraph, so that its header joins it
        items = []
        for row in (row for row in shown if row not in labels):
            item = E.li()
            for cell in row.xpath(f"*[{SHOWS}]"):
                head = heads.get(row.index(cell), "")
                tag = "div" if cell.xpath(f"boolean({HOLDS_BLOCKS})") else "p"
                item.append(
                    E(tag, *([E.strong(head), " "] if head else []), cell.text or "", *cell)
                )
            items.append(item)
        captions = (E.p(caption.text or "", *caption) for caption in element.findall("caption"))
        replace(element, E.div(*captions, E.ul(*items)))


class Plain(Construct):
    """Any other element: kept if pandoc writes it as Markdown, else its content alone."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Make a container of blocks a division, monospace code, and unwrap other unknown tags."""
        if element.tag in BLOCKS:
            element.tag = "div"
        elif element.tag == "tt":
            element.tag = "code"
        elif element.tag not in ATTRIBUTES:
            element.drop_tag()


class Attributes(Construct):
    """Every element: only its allowed attributes, and its heading level shifted."""

    @override
    def rewrite(self, element: HtmlElement, context: RenderContext) -> None:
        """Keep the allowed attributes, and shift a heading by the context's shift."""
        allowed = ATTRIBUTES.get(element.tag, frozenset())
        kept = {name: value for name, value in element.attrib.items() if name in allowed}
        if "class" in kept and not LANGUAGE.fullmatch(kept["class"]):
            del kept["class"]
        element.attrib.clear()
        element.attrib.update(kept)
        heading = HEADING.fullmatch(element.tag)
        if heading and context.shift:
            element.tag = f"h{min(int(heading[1]) + context.shift, DEEPEST)}"


# Each pass: what it finds, by XPath from the body's root, and the construct that
# rewrites each element found, in document order. Outer elements come first, so a
# construct finds its own parts before the constructs it holds rewrite theirs.
PASSES: tuple[tuple[str, Construct], ...] = (
    ("descendant-or-self::*|//comment()|//processing-instruction()", Visible()),
    (REMOVED, Removed()),
    (f"//*[@{JIRA_KEY}]", IssueMacro()),
    (f"//*[@{MACRO}]", Macro()),
    (f"{JIRA_PANEL}[{JIRA_CODE}]", MACROS["code"]),
    (f"{JIRA_PANEL}[not({JIRA_CODE})]", MACROS["panel"]),
    (f"//ul[contains(concat(' ', normalize-space(@class), ' '), ' {TASK_LIST} ')]/li", HtmlTask()),
    ("//img", Image()),
    ("//a", HtmlLink()),
    (EMBEDDED, HtmlEmbed()),
    (CELL_WRAPPER, AS_RENDERED),
    ("//table", TableHead()),
    ("//table", HtmlTable()),
    ("descendant::*", Plain()),
    ("descendant-or-self::*", Attributes()),
)


class MarkupError(ValueError):
    """A body that the parser could not read whole; the message holds no content."""


def normalise(html: str, context: RenderContext) -> str:
    """Return the site's HTML of one body as plain HTML for pandoc.

    Characters that no file could hold, such as lone surrogates, go before parsing; the
    rest of the invisible ones go once parsed, entities included. The body is parsed as a
    document's, so that lxml never sets a text it has not cleaned. Raises
    ``MarkupError`` for a body the parser cannot read whole, such as one nested deeper
    than its limit, rather than writing part of it.
    """
    parser = HTMLParser(huge_tree=True)
    try:
        root = document_fromstring(f"<html><body>{visible(html)}</body></html>", parser=parser).body
        root.tag = "div"
        for path, construct in PASSES:
            for element in root.xpath(path):
                # An element that an outer construct dropped, such as a macro in a status,
                # is no longer in the body.
                if element is root or root in element.iterancestors():
                    construct.rewrite(element, context)
    except LxmlError as error:
        message = f"markup: {type(error).__name__}"
        raise MarkupError(message) from None
    if any(error.type == ErrorTypes.ERR_RESOURCE_LIMIT for error in parser.error_log):
        message = "markup: nested beyond the parser's limit"
        raise MarkupError(message)
    return tostring(root, encoding="unicode")
