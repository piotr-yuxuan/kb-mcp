"""The one reader of the site's JSON, pure: Confluence's REST v2 and Jira's REST v3.

With the few v1 GETs that v2 lacks, and, per document class, what its API gives.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.kernel.names import IDENTIFIER, require
from kb_mcp.kernel.records import Record
from kb_mcp.sources.atlassian import PROJECT, SPACE
from kb_mcp.sources.atlassian.fetch import (
    CONFLUENCE_CLASSES,
    SITE_PATH,
    Attachment,
    BlogPost,
    Comment,
    FetchedDocument,
    Folder,
    Issue,
    IssueParent,
    Listed,
    Page,
    ReadPage,
    Request,
    SiteUser,
    Snapshot,
    Space,
    time_revision,
    version_revision,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date


def site_user(fields: Fields) -> SiteUser:
    """Read a site user; the email address, when there is one, is left behind."""
    with fields.refusals():
        return SiteUser(
            account_id=fields.text("accountId"), display_name=fields.optional_text("displayName")
        )


def entry_ids(entries: object) -> set[str]:
    """Read only the ids of a listing's entries, whatever else each entry holds."""
    ids: set[str] = set()
    for entry in entries if type(entries) is list else []:
        identifier = entry.get("id") if type(entry) is dict else None
        if type(identifier) is str and IDENTIFIER.fullmatch(identifier):
            ids.add(identifier)
    return ids


def is_signed_in(response: Fields) -> bool:
    """Say whether the site user answered is someone; an expired session reads as anonymous."""
    return response.optional_text("accountId", absent=True) is not None


# The responses that a snapshot of a page or a blog post keeps, by file name.
DOCUMENT = "document.json"
VIEW = "view.json"
ATTACHMENTS = "attachments.json"

# The prefix under which the site serves Confluence; v2 links are relative to it.
WIKI = "/wiki"


def space(fields: Fields) -> Space:
    """Read a space from GET /wiki/api/v2/spaces."""
    with fields.refusals():
        return Space(id=fields.text("id"), key=fields.text("key"), name=fields.text("name"))


def folder(fields: Fields) -> Folder:
    """Read a folder from GET /wiki/api/v2/folders/{id}: a page's fields, but its body's."""
    version = fields.optional_object("version", absent=True)
    created = fields.time("createdAt") if fields.optional_text("createdAt", absent=True) else None
    with fields.refusals():
        return Folder(
            id=fields.text("id"),
            title=fields.text("title"),
            status=fields.optional_text("status", absent=True),
            created=created,
            updated=None if version is None else version.time("createdAt"),
            version=None if version is None else version.integer("number"),
            parent_id=fields.optional_text("parentId"),
            parent_type=fields.optional_text("parentType"),
        )


def document(fields: Fields, document_class: type[Page | BlogPost]) -> Page | BlogPost:
    """Read a page or a blog post, as ``document_class`` says, from a listing or a GET.

    A listing carries no labels; a GET with ``include-labels=true`` carries the first
    page of them, which ``snapshot`` requires.
    """
    version = fields.object("version")
    labels = fields.optional_object("labels", absent=True)
    author = fields.optional_text("authorId")
    links = fields.object("_links")
    place = {}
    if document_class is Page:
        place = {
            "parent_id": fields.optional_text("parentId"),
            "parent_type": fields.optional_text("parentType"),
        }
    with fields.refusals():
        require(SITE_PATH, links.text("webui"), "_links.webui")
        return document_class(
            id=fields.text("id"),
            title=fields.text("title"),
            author=None if author is None else SiteUser(account_id=author),
            created=fields.time("createdAt"),
            updated=version.time("createdAt"),
            site_path=WIKI + links.text("webui"),
            labels=tuple(label.text("name") for label in labels.objects("results"))
            if labels
            else (),
            space_id=fields.text("spaceId"),
            version=version.integer("number"),
            status=fields.text("status"),
            **place,
        )


def attachment(fields: Fields) -> Attachment:
    """Read an attachment from a v2 listing; its file comes through its download link."""
    link = fields.text("downloadLink")
    with fields.refusals():
        require(SITE_PATH, link, "downloadLink")
        return Attachment(
            id=fields.text("id"),
            filename=fields.text("title"),
            media_type=fields.text("mediaType"),
            size=fields.integer("fileSize"),
            download=WIKI + link,
        )


def id_and_revision(responses: Mapping[str, object]) -> tuple[str, str]:
    """Read only what names a snapshot's folder: its id and its revision.

    Raise RepresentationError when the view is of another page or version than the document.
    """
    stored = Fields(responses.get(DOCUMENT), DOCUMENT)
    shown = Fields(responses.get(VIEW), VIEW)
    number = stored.object("version").integer("number")
    if shown.text("id") != stored.text("id"):
        message = f"{VIEW}.id: does not match {DOCUMENT}.id"
        raise RepresentationError(message)
    if shown.object("version").integer("number") != number:
        message = f"{VIEW}.version.number: does not match {DOCUMENT}.version.number"
        raise RepresentationError(message)
    return stored.text("id"), version_revision(number)


def snapshot(document_class: type[Page | BlogPost], responses: Mapping[str, object]) -> Snapshot:
    """Read a page or a blog post from the responses that its snapshot keeps."""
    id_and_revision(responses)
    stored = Fields(responses.get(DOCUMENT), DOCUMENT)
    stored.object("labels")  # asked for with include-labels, so never absent here
    return Snapshot(
        document=document(stored, document_class),
        html=Fields(responses.get(VIEW), VIEW).object("body").object("view").text("value"),
        attachments=tuple(
            attachment(item) for item in Fields.each(responses.get(ATTACHMENTS), ATTACHMENTS)
        ),
    )


# What to GET, and how a listing goes on.
LISTING_LIMIT = "250"
LISTED_STATUSES = {Page: "current,archived", BlogPost: "current"}
# How many account ids one GET of site users names.
USERS_PER_REQUEST = 50


def space_request(key: str) -> Request:
    """GET the space with this key."""
    return Request(path=f"{WIKI}/api/v2/spaces", params={"keys": key})


def listing_request(space_id: str, document_class: type[Page | BlogPost]) -> Request:
    """GET the first page of a space's pages, or blog posts, without bodies."""
    return Request(
        path=f"{WIKI}/api/v2/spaces/{space_id}/{document_class.document_type.plural}",
        params={"limit": LISTING_LIMIT, "status": LISTED_STATUSES[document_class]},
    )


def folder_request(folder_id: str) -> Request:
    """GET a folder, for its title and parent."""
    return Request(path=f"{WIKI}/api/v2/folders/{folder_id}")


def listed(fields: Fields, document_class: type[Page | BlogPost]) -> Listed:
    """Read of a listing's entry only what decides a fetch: id, version, time."""
    version = fields.object("version")
    number = version.integer("number")
    with fields.refusals():
        return Listed(
            document_class=document_class,
            id=fields.text("id"),
            revision=version_revision(number),
            updated=version.time("createdAt"),
            version=number,
        )


def snapshot_requests(document: Listed) -> dict[str, tuple[Request, ReadPage | None]]:
    """Name the GETs whose responses make a snapshot, with the paging of a listing."""
    return {
        DOCUMENT: (document_request(document, "storage"), None),
        VIEW: (document_request(document, "view"), None),
        ATTACHMENTS: (attachments_request(document), listing_page),
    }


def probe_request(plural: str, document_id: str) -> Request:
    """GET a page or a blog post without its body, to learn where it is, if anywhere."""
    return Request(path=f"{WIKI}/api/v2/{plural}/{document_id}")


def whereabouts(fields: Fields) -> tuple[str, str | None]:
    """Read where a probed page or blog post is: its space's id, and its status."""
    return fields.text("spaceId"), fields.text("status")


def document_request(document: Listed, body: str) -> Request:
    """GET a page or a blog post at its version, with its body as ``storage`` or ``view``."""
    params = {"body-format": body, "version": str(document.version)}
    if body == "storage":
        params["include-labels"] = "true"
    return Request(
        path=f"{WIKI}/api/v2/{document.document_type.plural}/{document.id}", params=params
    )


def attachments_request(document: Listed) -> Request:
    """GET the first page of a page's, or a blog post's, attachments."""
    return Request(
        path=f"{WIKI}/api/v2/{document.document_type.plural}/{document.id}/attachments",
        params={"limit": LISTING_LIMIT},
    )


def users_request(account_ids: Sequence[str]) -> Request:
    """GET the site users with these account ids, at most ``USERS_PER_REQUEST``."""
    return Request(
        path=f"{WIKI}/rest/api/user/bulk",
        params={"accountId": list(account_ids), "limit": str(USERS_PER_REQUEST)},
    )


def current_user_request() -> Request:
    """GET the site user whom the session signs in."""
    return Request(path=f"{WIKI}/rest/api/user/current")


def listing_page(response: Fields, _: Request) -> tuple[list[Fields], Request | None]:
    """Read one page of a v2 listing: its results, and the request for the next page."""
    links = response.optional_object("_links", absent=True)
    following = links.optional_text("next", absent=True) if links else None
    return response.objects("results"), None if following is None else Request(path=following)


def users_page(response: Fields, _: Request) -> tuple[list[Fields], Request | None]:
    """Read the site users of a bulk GET, which names them all on one page."""
    return response.objects("results"), None


# The fields that ``issue`` reads: a search that asks for them lists issues fully
# enough to decide which to fetch, but holds no rendered body.
ISSUE_FIELDS = (
    "summary,status,issuetype,project,labels,created,updated,"
    "reporter,creator,assignee,parent,attachment"
)

# The responses that a snapshot of an issue keeps, by file name.
ISSUE = "issue.json"
COMMENTS = "comments.json"

# Where an attachment's file is on the site, as the path of its content address.
CONTENT_PATH = "/rest/api/"


def issue_attachment(fields: Fields) -> Attachment:
    """Read an attachment; its file is at the path of its ``content`` address."""
    try:
        content = urlsplit(fields.text("content"))
    except ValueError:
        content = None
    if content is None or content.scheme != "https" or not content.path.startswith(CONTENT_PATH):
        message = f"{fields.path}.content: expected an https address under {CONTENT_PATH}"
        raise RepresentationError(message)
    with fields.refusals():
        return Attachment(
            id=fields.text("id"),
            filename=fields.text("filename"),
            media_type=fields.text("mimeType"),
            size=fields.integer("size"),
            download=content.path,
        )


def issue(fields: Fields) -> Issue:
    """Read an issue from a search that asked for ``ISSUE_FIELDS``, or from a GET."""
    values = fields.object("fields")
    reporter = values.optional_object("reporter")
    creator = values.optional_object("creator")
    assignee = values.optional_object("assignee")
    parent = values.optional_object("parent", absent=True)
    key = fields.text("key")
    with fields.refusals():
        return Issue(
            id=fields.text("id"),
            title=values.text("summary"),
            author=None if reporter is None else site_user(reporter),
            created=values.time("created"),
            updated=values.time("updated"),
            site_path=f"/browse/{key}",
            labels=values.texts("labels"),
            key=key,
            project=values.object("project").text("key"),
            issue_type=values.object("issuetype").text("name"),
            status=values.object("status").text("name"),
            creator=None if creator is None else site_user(creator),
            assignee=None if assignee is None else site_user(assignee),
            parent=None
            if parent is None
            else IssueParent(id=parent.text("id"), title=parent.object("fields").text("summary")),
        )


def comment(fields: Fields) -> Comment:
    """Read a comment fetched with ``expand=renderedBody``."""
    author = fields.optional_object("author", absent=True)
    with fields.refusals():
        return Comment(
            id=fields.text("id"),
            author=None if author is None else site_user(author),
            created=fields.time("created"),
            html=fields.text("renderedBody"),
        )


def issue_id_and_revision(responses: Mapping[str, object]) -> tuple[str, str]:
    """Read only what names a snapshot's folder: its id and its revision."""
    fields = Fields(responses.get(ISSUE), ISSUE)
    return fields.text("id"), time_revision(fields.object("fields").time("updated"))


def issue_snapshot(responses: Mapping[str, object]) -> Snapshot:
    """Read an issue from the responses that its snapshot keeps."""
    fields = Fields(responses.get(ISSUE), ISSUE)
    return Snapshot(
        document=issue(fields),
        html=fields.object("renderedFields").optional_text("description") or "",
        attachments=tuple(
            issue_attachment(item) for item in fields.object("fields").objects("attachment")
        ),
        comments=tuple(comment(item) for item in Fields.each(responses.get(COMMENTS), COMMENTS)),
    )


# What to GET, and how a search and a list of comments go on.
PAGE_SIZE = "100"
# A project read whole asks for its issues' keys alone, of which a search gives the most
# to a page, up to this many.
LISTING_FIELDS = "key"
LISTING_SIZE = "5000"


def search_request(project: str, start: date, end: date) -> Request:
    """GET the issues of a project updated from ``start`` until before ``end``, by date.

    Jira reads these dates in the signed-in site user's time zone, so a caller widens them
    and decides on each issue's ``updated`` time.
    """
    jql = (
        f'project = "{project}" AND updated >= "{start.isoformat()}"'
        f' AND updated < "{end.isoformat()}" ORDER BY updated DESC'
    )
    return Request(
        path="/rest/api/3/search/jql",
        params={"jql": jql, "fields": ISSUE_FIELDS, "maxResults": PAGE_SIZE},
    )


def project_listing_request(project: str) -> Request:
    """GET the first page of every issue of a project, by id and key, whatever its update time."""
    return Request(
        path="/rest/api/3/search/jql",
        params={
            "jql": f'project = "{project}" ORDER BY key',
            "fields": LISTING_FIELDS,
            "maxResults": LISTING_SIZE,
        },
    )


def search_page(response: Fields, request: Request) -> tuple[list[Fields], Request | None]:
    """Read one page of a search: its issues, and the request for the next page."""
    token = response.optional_text("nextPageToken", absent=True)
    following = None
    if token is not None and not response.flag("isLast"):
        following = Request(path=request.path, params={**request.params, "nextPageToken": token})
    return response.objects("issues"), following


def issue_listed(fields: Fields) -> Listed:
    """Read of a search's entry only what decides a fetch: id and update time."""
    updated = fields.object("fields").time("updated")
    with fields.refusals():
        return Listed(
            document_class=Issue,
            id=fields.text("id"),
            revision=time_revision(updated),
            updated=updated,
        )


def listed_attachments(fields: Fields) -> tuple[Attachment, ...]:
    """Read the attachments that a search's entry names, as ``ISSUE_FIELDS`` asks."""
    return tuple(issue_attachment(item) for item in fields.object("fields").objects("attachment"))


def issue_snapshot_requests(issue: Listed) -> dict[str, tuple[Request, ReadPage | None]]:
    """Name the GETs whose responses make a snapshot, with the paging of comments."""
    return {
        ISSUE: (issue_request(issue.id), None),
        COMMENTS: (comments_request(issue.id), comments_page),
    }


def issue_request(issue_id: str) -> Request:
    """GET an issue with its rendered fields."""
    return Request(path=f"/rest/api/3/issue/{issue_id}", params={"expand": "renderedFields"})


def comments_request(issue_id: str) -> Request:
    """GET the first page of an issue's comments, with their rendered bodies."""
    return Request(
        path=f"/rest/api/3/issue/{issue_id}/comment",
        params={"expand": "renderedBody", "maxResults": PAGE_SIZE, "startAt": "0"},
    )


def comments_page(response: Fields, request: Request) -> tuple[list[Fields], Request | None]:
    """Read one page of comments, and the request for the next page, by ``startAt``."""
    comments = response.objects("comments")
    start = response.integer("startAt") + len(comments)
    following = None
    if comments and start < response.integer("total"):
        following = Request(path=request.path, params={**request.params, "startAt": str(start)})
    return comments, following


def issue_probe_request(issue_id: str) -> Request:
    """GET an issue's project alone, to learn where the issue is, if anywhere."""
    return Request(path=f"/rest/api/3/issue/{issue_id}", params={"fields": "project"})


def issue_whereabouts(fields: Fields) -> tuple[str, str | None]:
    """Read where a probed issue is: its project's key; an issue has no status of its content.

    Its status is its workflow's, which says nothing of whether it is gone.
    """
    return fields.object("fields").object("project").text("key"), None


def myself_request() -> Request:
    """GET the site user whom the session signs in; Jira answers 401 to an expired session."""
    return Request(path="/rest/api/3/myself")


class Representation(Record):
    """What the site's API gives of one document class: its listing's entry, snapshot and probe.

    ``files`` names the responses that a snapshot must have; ``id_and_revision`` reads
    only its id and revision, so that a response whose other fields changed is still
    kept; ``whereabouts`` reads a probe's answer: the scope as its listings are kept, and
    the document's own status if it has one.
    """

    files: tuple[str, ...]
    listed: Callable[[Fields], Listed]
    snapshot_requests: Callable[[Listed], dict[str, tuple[Request, ReadPage | None]]]
    probe: Callable[[str], Request]
    whereabouts: Callable[[Fields], tuple[str, str | None]]
    id_and_revision: Callable[[Mapping[str, object]], tuple[str, str]]
    snapshot: Callable[[Mapping[str, object]], Snapshot]


REPRESENTATIONS: dict[type[FetchedDocument], Representation] = {
    **{
        each: Representation(
            files=(DOCUMENT, VIEW, ATTACHMENTS),
            listed=partial(listed, document_class=each),
            snapshot_requests=snapshot_requests,
            probe=partial(probe_request, each.document_type.plural),
            whereabouts=whereabouts,
            id_and_revision=id_and_revision,
            snapshot=partial(snapshot, each),
        )
        for each in CONFLUENCE_CLASSES
    },
    Issue: Representation(
        files=(ISSUE, COMMENTS),
        listed=issue_listed,
        snapshot_requests=issue_snapshot_requests,
        probe=issue_probe_request,
        whereabouts=issue_whereabouts,
        id_and_revision=issue_id_and_revision,
        snapshot=issue_snapshot,
    ),
}
# Of each scope type by name, the request of the signed-in site user, which
# ``is_signed_in`` reads.
SIGNED_IN: dict[str, Callable[[], Request]] = {
    SPACE.name: current_user_request,
    PROJECT.name: myself_request,
}
