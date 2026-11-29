# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.28,<1", "pillow>=13,<14"]
# ///
"""Create the probe's Confluence pages in the sandbox site (spikes/README.md, section 1).

It reads ``ATLASSIAN_SITE``, ``ATLASSIAN_EMAIL`` and ``ATLASSIAN_API_TOKEN`` from the
environment, so run it through sops, which gives the token to this process alone::

    sops exec-env <credentials file> 'uv run spikes/seed_sandbox.py --space MFS'

A page that already exists, by title, is left as it is. The Jira issues table is not
created here: insert it with /jira in the editor. ``--issue KEY`` gives that issue an
image attachment and a description that shows it. ``--project KEY`` creates there the
issue *Probe conversion*, unless one has that summary, and gives it one comment.
"""

from __future__ import annotations

import argparse
import os
import sys
from io import BytesIO
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageDraw

if TYPE_CHECKING:
    from collections.abc import Sequence

HTTP_TIMEOUT_S = 30
LONG_SECTIONS = 12
LONG_SECTION_WORDS = 250
# Words for the long page: plain English, so that word coverage is easy to read.
VOCABULARY = (
    "deployment", "service", "team", "owner", "runbook", "incident", "review", "release",
    "pipeline", "database", "schema", "migration", "rollback", "dashboard", "alert",
    "metric", "latency", "queue", "worker", "cluster", "region", "backup", "restore",
    "access", "policy", "budget", "roadmap", "quarter", "milestone", "decision",
    "proposal", "customer", "contract", "support", "ticket", "escalation", "handover",
    "onboarding", "guide",
)  # fmt: skip
# About 3,000 words in sections with headings, each section a rotation of the words.
LONG_PAGE = "".join(
    f"<h2>Section {number}</h2>"
    f"<p>{' '.join((VOCABULARY * 7)[number : number + LONG_SECTION_WORDS])}.</p>"
    for number in range(1, LONG_SECTIONS + 1)
)
PROBE = "Probe conversion"
# An address of another host, 80 characters long, as plan 088's conversion keeps it.
OTHER_HOST = "https://www.example.org/guides/conversion/probe/an-address-of-another-host-80-ch"


def png(caption: str, width: int, height: int) -> bytes:
    """Draw a captioned PNG of the given size, wider than the browser shows it."""
    image = Image.new("RGB", (width, height), "white")
    ImageDraw.Draw(image).text((20, 20), caption, fill="black")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def macro(name: str, body: str = "", **parameters: str) -> str:
    """Write a storage-format macro with its parameters and rich-text body."""
    rendered = "".join(
        f'<ac:parameter ac:name="{key}">{value}</ac:parameter>' for key, value in parameters.items()
    )
    inner = f"<ac:rich-text-body>{body}</ac:rich-text-body>" if body else ""
    return f'<ac:structured-macro ac:name="{name}">{rendered}{inner}</ac:structured-macro>'


# Plan 088's probe page, in storage format: what its conversion meets on a site, each kind
# once; format() gives the account to mention and the address of a page to link.
PROBE_PAGE = (
    "<h2>Mentions and icons</h2>"
    + macro("anchor", **{"": "probe-anchor"})
    + macro("toc")
    + '<p>Owner: <ac:link><ri:user ri:account-id="{account_id}" /></ac:link>, approved '
    + '<ac:emoticon ac:name="tick" /> and launched <ac:emoticon ac:name="blue-star" '
    + 'ac:emoji-shortname=":rocket:" ac:emoji-id="1f680" ac:emoji-fallback="\\uD83D\\uDE80" />.</p>'
    + "<h2>A table</h2><table><tbody>"
    + "<tr><th>Item</th><th>Detail</th><th>State</th></tr>"
    + "<tr><td><p>First paragraph.</p><p>Second paragraph.</p></td>"
    + "<td><ul><li>One</li><li>Two</li></ul></td><td>Line one<br />Line two</td></tr>"
    + '<tr><td colspan="2">Inline over two columns</td>'
    + '<td rowspan="2">Inline over two rows</td></tr>'
    + '<tr><td colspan="2"><p>Blocks over two columns,</p><p>in two paragraphs.</p></td></tr>'
    + '<tr><td rowspan="2"><p>Blocks over two rows,</p><ul><li>with a list</li></ul></td>'
    + "<td>Plain B</td><td>Plain C</td></tr><tr><td>Last B</td><td>Last C</td></tr>"
    + "</tbody></table>"
    + '<h2>Links and files</h2><p>See <a href="{page_url}" data-card-appearance="inline">'
    + f'{{page_url}}</a>, and <a href="{OTHER_HOST}">{OTHER_HOST}</a>.</p>'
    # Written out: macro() takes the macro's name as its own parameter "name".
    + '<ac:structured-macro ac:name="view-file"><ac:parameter ac:name="name">'
    + '<ri:attachment ri:filename="probe-notes.txt" /></ac:parameter></ac:structured-macro>'
)


def node(kind: str, *content: dict[str, object], **attrs: object) -> dict[str, object]:
    """Write an ADF node of this kind, with its attributes and children, if any."""
    written: dict[str, object] = {"type": kind}
    if attrs:
        written["attrs"] = attrs
    if content:
        written["content"] = list(content)
    return written


def text(value: str, *marks: str) -> dict[str, object]:
    """Write an ADF text node with these marks, such as ``code``."""
    written: dict[str, object] = {"type": "text", "text": value}
    if marks:
        written["marks"] = [{"type": mark} for mark in marks]
    return written


def page_link(title: str) -> str:
    """Link to a page of the same space by its title, as include macros expect."""
    return f'<ac:link><ri:page ri:content-title="{title}"/></ac:link>'


def image(filename: str) -> str:
    """Show an attachment of the page, narrower than the file itself."""
    return f'<ac:image ac:width="400"><ri:attachment ri:filename="{filename}"/></ac:image>'


def ensure_page(client: httpx.Client, space_id: str, parent_id: str, title: str, body: str) -> str:
    """Return the id of the page with this title, creating it if needed."""
    found = client.get("/wiki/api/v2/pages", params={"space-id": space_id, "title": title})
    found.raise_for_status()
    results = found.json().get("results", [])
    if results:
        return str(results[0]["id"])
    created = client.post(
        "/wiki/api/v2/pages",
        json={
            "spaceId": space_id,
            "status": "current",
            "title": title,
            "parentId": parent_id,
            "body": {"representation": "storage", "value": body},
        },
    )
    created.raise_for_status()
    return str(created.json()["id"])


def attach(
    client: httpx.Client, page_id: str, filename: str, data: bytes, media_type: str = "image/png"
) -> None:
    """Attach a file of this media type to a page, unless one of that name is there already.

    Uploading again would make a new version, and leave a page edited since then with a
    reference to the old one.
    """
    found = client.get(f"/wiki/api/v2/pages/{page_id}/attachments", params={"filename": filename})
    found.raise_for_status()
    if found.json().get("results"):
        return
    response = client.put(
        f"/wiki/rest/api/content/{page_id}/child/attachment",
        files={"file": (filename, data, media_type)},
        headers={"X-Atlassian-Token": "no-check"},
    )
    response.raise_for_status()


def seed_issue(client: httpx.Client, key: str) -> None:
    """Attach an image to an issue, unless it has one, and show it in the description."""
    # Version 2 of the API speaks wiki markup, in which !name! shows an attachment.
    issue = client.get(f"/rest/api/2/issue/{key}", params={"fields": "attachment,description"})
    issue.raise_for_status()
    fields = issue.json()["fields"]
    names = {attachment["filename"] for attachment in fields["attachment"]}
    if "probe-issue.png" not in names:
        uploaded = client.post(
            f"/rest/api/3/issue/{key}/attachments",
            files={"file": ("probe-issue.png", png("issue", 1400, 700), "image/png")},
            headers={"X-Atlassian-Token": "no-check"},
        )
        uploaded.raise_for_status()
    if "!probe-issue.png" in (fields.get("description") or ""):
        return
    described = client.put(
        f"/rest/api/2/issue/{key}",
        json={"fields": {"description": "An image for the probe.\n\n!probe-issue.png!"}},
    )
    described.raise_for_status()


def ensure_issue(client: httpx.Client, project: str, account_id: str, links: Sequence[str]) -> str:
    """Return the key of the project's issue *Probe conversion*, created first if none is found.

    Its ADF description holds each node that plan 088 reads Jira's HTML of, its inline cards
    the addresses of ``links``; a comment mentioning the account is added if it has none.
    """
    found = client.get(
        "/rest/api/3/search/jql",
        params={"jql": f'project = {project} AND summary ~ "\\"{PROBE}\\""', "fields": "summary"},
    )
    found.raise_for_status()
    keys = [each["key"] for each in found.json()["issues"] if each["fields"]["summary"] == PROBE]
    mention = node("mention", id=account_id)
    if keys:
        key = keys[0]
    else:
        listed = client.get(f"/rest/api/3/project/{project}")
        listed.raise_for_status()
        kind = next(each["id"] for each in listed.json()["issueTypes"] if not each["subtask"])
        panels = [
            node("panel", node("paragraph", text(f"A panel of type {each}.")), panelType=each)
            for each in ("info", "note", "tip", "warning", "error", "success")
        ]
        tasks = [
            node("taskItem", text(task), localId=f"probe-task-{state}", state=state)
            for state, task in (("TODO", "Write the probe."), ("DONE", "Seed the sandbox."))
        ]
        content = [
            node("paragraph", text("Owner: "), mention, text(", pleased "),
                 node("emoji", shortName=":grinning:", id="1f600", text="\U0001f600"),
                 text(" and done "),
                 node("emoji", shortName=":check_mark:", id="atlassian-check_mark",
                      text=":check_mark:"),
                 text(".")),
            *panels,
            node("codeBlock", text('print("probe")'), language="python"),
            node("codeBlock", text("plain text in a code block"), language="text"),
            node("table",
                 node("tableRow", node("tableHeader", node("paragraph", text("Item"))),
                      node("tableHeader", node("paragraph", text("Notes")))),
                 node("tableRow", node("tableCell", node("paragraph", text("First"))),
                      node("tableCell", node("bulletList",
                           node("listItem", node("paragraph", text("one"))),
                           node("listItem", node("paragraph", text("two"))))))),
            node("bulletList",
                 node("listItem", node("paragraph", text("Outer")),
                      node("bulletList", node("listItem", node("paragraph", text("Inner")))))),
            node("orderedList",
                 node("listItem", node("paragraph", text("First"))),
                 node("listItem", node("paragraph", text("Second")))),
            node("paragraph", text("See "), node("inlineCard", url=links[0]), text(" and "),
                 node("inlineCard", url=links[1]), text(".")),
            node("paragraph", text("State: "),
                 node("status", text="In progress", color="blue", localId="probe-status"),
                 text(", due "), node("date", timestamp="1798675200000"), text(".")),
            node("expand", node("paragraph", text("Text hidden inside the expand.")),
                 title="More detail"),
            node("taskList", *tasks, localId="probe-tasks"),
            node("decisionList",
                 node("decisionItem", text("Keep the rendered HTML."),
                      localId="probe-decision", state="DECIDED"),
                 localId="probe-decisions"),
            node("paragraph", text("Run "), text("kb-mcp prepare", "code"), text(" again.")),
        ]  # fmt: skip
        created = client.post(
            "/rest/api/3/issue",
            json={
                "fields": {
                    "project": {"key": project},
                    "issuetype": {"id": kind},
                    "summary": PROBE,
                    "description": {"type": "doc", "version": 1, "content": content},
                }
            },
        )
        created.raise_for_status()
        key = str(created.json()["key"])
    comments = client.get(f"/rest/api/3/issue/{key}/comment")
    comments.raise_for_status()
    if not comments.json()["total"]:
        body = node("paragraph", text("Seen by "), mention, text("."))
        commented = client.post(
            f"/rest/api/3/issue/{key}/comment",
            json={"body": {"type": "doc", "version": 1, "content": [body]}},
        )
        commented.raise_for_status()
    return key


def main(argv: Sequence[str] | None = None) -> int:
    """Create the pages under the space's home page, then print their titles and ids."""
    parser = argparse.ArgumentParser(description="Create the probe's pages in the sandbox.")
    parser.add_argument("--space", required=True, help="the key of the space to create them in")
    parser.add_argument("--issue", help="a Jira issue key to give an image in its description")
    parser.add_argument("--project", help=f"a Jira project key to create the issue {PROBE} in")
    arguments = parser.parse_args(argv)
    site = urlsplit(os.environ["ATLASSIAN_SITE"])
    if site.scheme != "https" or not site.netloc.endswith(".atlassian.net"):
        parser.error("ATLASSIAN_SITE must be an https://<name>.atlassian.net address")
    auth = (os.environ["ATLASSIAN_EMAIL"], os.environ["ATLASSIAN_API_TOKEN"])
    with httpx.Client(
        base_url=f"https://{site.netloc}", auth=auth, timeout=HTTP_TIMEOUT_S
    ) as client:
        spaces = client.get("/wiki/api/v2/spaces", params={"keys": arguments.space})
        spaces.raise_for_status()
        space = spaces.json()["results"][0]
        space_id, home_id = str(space["id"]), str(space["homepageId"])
        table = "".join(
            f"<tr><td>Row {row} A</td><td>Row {row} B</td><td>Row {row} C</td></tr>"
            for row in range(1, 4)
        )
        pages = {
            "Probe innermost": (
                home_id,
                macro("excerpt", "<p>The innermost sentence comes from the deepest page.</p>")
                + image("probe-innermost.png"),
            ),
            "Probe middle": (
                home_id,
                macro("include", **{"": page_link("Probe innermost")})
                + "<p>The middle sentence sits between two includes.</p>",
            ),
        }
        ids: dict[str, str] = {}
        for title, (parent, body) in pages.items():
            ids[title] = ensure_page(client, space_id, parent, title, body)
        complex_body = (
            macro("include", **{"": page_link("Probe middle")})
            + macro("excerpt-include", **{"": page_link("Probe innermost")})
            + macro("detailssummary", cql='label = "probe-props" and space = currentSpace()')
            + macro("children")
            + macro("info", "<p>An information panel for the probe.</p>")
            + '<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">python'
            + '</ac:parameter><ac:plain-text-body><![CDATA[print("probe")]]>'
            + "</ac:plain-text-body></ac:structured-macro>"
            + macro("expand", "<p>Text hidden inside the expand.</p>", title="More detail")
            + f"<table><tbody>{table}</tbody></table>"
            + image("probe-complex.png")
        )
        ids["Probe complex"] = ensure_page(client, space_id, home_id, "Probe complex", complex_body)
        for number in (1, 2):
            title = f"Probe properties {number}"
            properties = (
                f"<table><tbody><tr><th>Owner</th><td>Team {number}</td></tr>"
                f"<tr><th>State</th><td>Draft {number}</td></tr></tbody></table>"
            )
            ids[title] = ensure_page(client, space_id, home_id, title, macro("details", properties))
            # Labelled on every run: a label already there is left as it is.
            labelled = client.post(
                f"/wiki/rest/api/content/{ids[title]}/label",
                json=[{"prefix": "global", "name": "probe-props"}],
            )
            labelled.raise_for_status()
        # Children display lists this page alone, apart from the report's pages.
        ids["Probe child"] = ensure_page(
            client, space_id, ids["Probe complex"], "Probe child", "<p>A child page.</p>"
        )
        ids["Probe long"] = ensure_page(client, space_id, home_id, "Probe long", LONG_PAGE)
        account = client.get("/wiki/rest/api/user/current")
        account.raise_for_status()
        account_id = str(account.json()["accountId"])
        page_url = (
            f"https://{site.netloc}/wiki/spaces/{arguments.space}"
            f"/pages/{ids['Probe long']}/Probe+long"
        )
        probe = PROBE_PAGE.format(account_id=account_id, page_url=page_url)
        ids[PROBE] = ensure_page(client, space_id, home_id, PROBE, probe)
        attach(client, ids["Probe innermost"], "probe-innermost.png", png("innermost", 1200, 800))
        attach(client, ids["Probe complex"], "probe-complex.png", png("complex", 1600, 900))
        attach(client, ids[PROBE], "probe-notes.txt", b"Notes for the file view.\n", "text/plain")
        if arguments.issue:
            seed_issue(client, arguments.issue)
        if arguments.project:
            links = (f"https://{site.netloc}/browse/{arguments.project}-1", page_url)
            ids[f"{PROBE} (issue)"] = ensure_issue(client, arguments.project, account_id, links)
    for title, page_id in ids.items():
        sys.stdout.write(f"{page_id}  {title}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
