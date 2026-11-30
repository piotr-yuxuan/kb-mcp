"""Reading Confluence v2 and Jira v3 responses, shaped as the REST documentation shows."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.sources.atlassian.fetch import BlogPost, Folder, IssueParent, Page, SiteUser, apis
from tests.samples import (
    ATTACHMENT_SIZE,
    PAGE_VERSION,
    v2_attachment,
    v2_folder,
    v2_page,
    v2_view,
    v3_comment,
    v3_issue,
)


def test_a_page_is_read_with_its_version_labels_and_place() -> None:
    """Every field the mirror needs comes from where the v2 documentation puts it."""
    page = apis.document(Fields(v2_page(), "page"), Page)
    assert isinstance(page, Page)
    assert (page.id, page.title, page.space_id, page.parent_id) == (
        "196845",
        "Probe complex",
        "196613",
        "196725",
    )
    assert page.version == PAGE_VERSION
    assert page.updated == datetime(2026, 10, 20, 21, 52, 41, 371000, tzinfo=UTC)
    assert page.labels == ("probe",)
    assert page.author == SiteUser(account_id="account-1")
    assert page.site_path == "/wiki/spaces/MFS/pages/196845/Probe+complex"


def test_a_page_revision_is_its_version_padded_to_six_digits() -> None:
    """Version 3 is stored as 000003, as the data layout says."""
    assert apis.document(Fields(v2_page(), "page"), Page).revision == "000003"


def test_a_listed_page_without_labels_has_none() -> None:
    """A listing does not include labels; that is no labels, not an error."""
    page = apis.document(Fields(v2_page(labels=None), "page"), Page)
    assert page.labels == ()


def test_a_blog_post_is_its_own_kind() -> None:
    """A blog post is stored and prepared apart from pages."""
    post = apis.document(Fields(v2_page(parentId=None), "post"), BlogPost)
    assert isinstance(post, BlogPost)
    assert not isinstance(post, Page)


@pytest.mark.parametrize(
    ("changes", "path"),
    [
        ({"version": {"createdAt": "2026-10-20T21:52:41Z"}}, "page.version.number"),
        ({"version": {"number": True, "createdAt": "2026-10-20T21:52:41Z"}}, "page.version.number"),
        ({"title": None}, "page.title"),
        ({"createdAt": "2026-10-20T21:27:34"}, "page.createdAt"),
        ({"labels": {"results": "probe"}}, "page.labels.results"),
        ({"labels": {}}, "page.labels.results"),
    ],
)
def test_a_changed_response_is_refused_naming_the_field(
    changes: dict[str, object], path: str
) -> None:
    """A missing field, a wrong type or a time without offset fails at its path."""
    with pytest.raises(RepresentationError, match=f"^{path}: "):
        apis.document(Fields(v2_page(**changes), "page"), Page)


@pytest.mark.parametrize(
    ("changes", "field"), [({"id": "../196845"}, "id"), ({"spaceId": "1/2"}, "space_id")]
)
def test_a_page_id_that_could_leave_its_folder_is_refused_without_its_value(
    changes: dict[str, str], field: str
) -> None:
    """An id from the site names a folder; the refusal names the field, not the value."""
    with pytest.raises(RepresentationError, match=f"^page: {field}: does not match") as refused:
        apis.document(Fields(v2_page(**changes), "page"), Page)
    assert next(iter(changes.values())) not in str(refused.value)


@pytest.mark.parametrize(
    ("changes", "field"),
    [({"id": "../10000"}, "id"), ({"key": "../PRB-1"}, "key"), ({"key": "prb-1"}, "key")],
)
def test_an_issue_id_or_key_that_could_leave_its_folder_is_refused(
    changes: dict[str, str], field: str
) -> None:
    """An issue's id names its folder and its key its file in the mirror."""
    with pytest.raises(RepresentationError, match=f"^issue: {field}: does not match"):
        apis.issue(Fields(v3_issue(**changes), "issue"))


def test_a_space_key_that_is_a_path_is_refused() -> None:
    """A space key names a folder of the mirror."""
    space = {"id": "196613", "key": "../MFS", "name": "A space"}
    with pytest.raises(RepresentationError, match=r"^space: key: does not match"):
        apis.space(Fields(space, "space"))


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"id": "att/1"}, "id"),
        ({"downloadLink": "//elsewhere.example/file"}, "downloadLink"),
        ({"downloadLink": "https://elsewhere.example/file"}, "downloadLink"),
        ({"downloadLink": "/rest\\file"}, "downloadLink"),
    ],
)
def test_an_attachment_that_could_leave_the_site_or_its_folder_is_refused(
    changes: dict[str, str], field: str
) -> None:
    """An attachment's id names a file, and its download stays on the site."""
    with pytest.raises(RepresentationError, match=f"^attachment: {field}: does not match"):
        apis.attachment(Fields(v2_attachment(**changes), "attachment"))


def test_an_attachment_downloads_from_under_the_wiki() -> None:
    """The v2 download link is relative to /wiki, and the file keeps its name and type."""
    attachment = apis.attachment(Fields(v2_attachment(), "attachment"))
    download = "/wiki/rest/api/content/196845/child/attachment/att196895/download"
    assert attachment.download == download
    assert (attachment.filename, attachment.media_type, attachment.size) == (
        "probe-complex.png",
        "image/png",
        ATTACHMENT_SIZE,
    )


def test_a_page_snapshot_joins_its_view_and_attachments() -> None:
    """The mirror shows the view body, with the attachments listed beside it."""
    snapshot = apis.snapshot(
        Page,
        {
            apis.DOCUMENT: v2_page(),
            apis.VIEW: v2_view(),
            apis.ATTACHMENTS: [v2_attachment()],
        },
    )
    assert snapshot.html == "<p>Hello, rendered</p>"
    assert [attachment.id for attachment in snapshot.attachments] == ["att196895"]


@pytest.mark.parametrize("missing", [apis.VIEW, apis.ATTACHMENTS])
def test_a_page_snapshot_missing_a_response_is_refused(missing: str) -> None:
    """A snapshot missing a response fails naming that response's file."""
    responses = {
        apis.DOCUMENT: v2_page(),
        apis.VIEW: v2_view(),
        apis.ATTACHMENTS: [],
    }
    del responses[missing]
    with pytest.raises(RepresentationError, match=f"^{missing}: "):
        apis.snapshot(Page, responses)


def test_an_issue_is_read_with_its_offset_times_and_people() -> None:
    """Jira times keep their offset; people keep their id and name, not their email."""
    issue = apis.issue(Fields(v3_issue(), "issue"))
    assert (issue.id, issue.key, issue.project) == ("10000", "PRB-1", "PRB")
    assert issue.parent == IssueParent(id="10002", title="Ideas")
    assert (issue.issue_type, issue.status, issue.labels) == ("Idea", "Parking lot", ("probe",))
    assert issue.updated == datetime(
        2026, 10, 20, 22, 37, 58, 27000, tzinfo=timezone(timedelta(hours=1))
    )
    assert issue.author == SiteUser(account_id="account-1", display_name="A Person")
    assert issue.assignee is None
    assert issue.site_path == "/browse/PRB-1"


def test_an_issue_filed_for_its_reporter_reads_its_creator_apart() -> None:
    """The reporter is the author; who created the issue for them is its creator."""
    issue = apis.issue(Fields(v3_issue(), "issue"))
    assert issue.author == SiteUser(account_id="account-1", display_name="A Person")
    assert issue.creator == SiteUser(account_id="account-2", display_name="Another Person")


def test_an_issue_with_a_null_creator_has_none() -> None:
    """Jira sends the creator even when null, as it does the reporter."""
    issue = v3_issue()
    issue["fields"]["creator"] = None  # type: ignore[index]
    assert apis.issue(Fields(issue, "issue")).creator is None


def test_an_issue_is_read_from_a_search_entry_of_the_fields_it_asked_for() -> None:
    """A search lists issues with ``ISSUE_FIELDS`` alone, which ``issue`` reads in full."""
    fields = v3_issue()["fields"]
    assert isinstance(fields, dict)
    asked = {name: fields[name] for name in apis.ISSUE_FIELDS.split(",")}
    entry = {"id": "10000", "key": "PRB-1", "fields": asked}
    assert apis.issue(Fields(entry, "issues")).creator == SiteUser(
        account_id="account-2", display_name="Another Person"
    )


def test_an_issue_revision_is_its_update_time_in_utc() -> None:
    """An issue's revision is its update time, so a later update sorts later."""
    assert apis.issue(Fields(v3_issue(), "issue")).revision == "20261020T213758.027000Z"


def test_an_issue_snapshot_has_its_rendered_body_attachments_and_comments() -> None:
    """Attachments download by the path of their content address, on the site."""
    snapshot = apis.issue_snapshot({apis.ISSUE: v3_issue(), apis.COMMENTS: [v3_comment()]})
    assert snapshot.html == "<p>An image for the probe.</p>"
    assert [attachment.download for attachment in snapshot.attachments] == [
        "/rest/api/3/attachment/content/10000"
    ]
    assert [(item.id, item.author, item.html) for item in snapshot.comments] == [
        ("10100", SiteUser(account_id="account-2", display_name="Another Person"), "<p>Seen.</p>")
    ]


def test_an_issue_without_a_description_has_an_empty_body() -> None:
    """Jira gives a null description among the rendered fields of an issue without one."""
    issue = v3_issue(renderedFields={"description": None})
    assert apis.issue_snapshot({apis.ISSUE: issue, apis.COMMENTS: []}).html == ""


@pytest.mark.parametrize(
    ("responses", "path"),
    [
        ({apis.ISSUE: v3_issue(renderedFields=None), apis.COMMENTS: []}, "issue.json"),
        ({apis.ISSUE: v3_issue()}, "comments.json"),
        (
            {apis.ISSUE: v3_issue(), apis.COMMENTS: [v3_comment(renderedBody=None)]},
            r"comments\.json\[0\]\.renderedBody",
        ),
    ],
)
def test_an_issue_snapshot_missing_a_rendering_is_refused(
    responses: dict[str, object], path: str
) -> None:
    """A rendering that is not there fails, rather than writing an empty body."""
    with pytest.raises(RepresentationError, match=f"^{path}"):
        apis.issue_snapshot(responses)


@pytest.mark.parametrize(
    ("changes", "path"),
    [
        ({"_links": {"webui": "spaces/MFS/pages/1"}}, r"^page: _links\.webui: does not match"),
        ({"_links": {"webui": "https://elsewhere.example/x"}}, r"^page: _links\.webui: "),
        ({"authorId": ...}, r"^page\.authorId: missing"),
    ],
)
def test_a_changed_link_or_a_dropped_field_of_a_page_is_refused(
    changes: dict[str, object], path: str
) -> None:
    """A web link off the site, or a field the site stopped sending, fails by its path."""
    page = {key: value for key, value in v2_page(**changes).items() if value is not ...}
    with pytest.raises(RepresentationError, match=path):
        apis.document(Fields(page, "page"), Page)


def test_a_page_snapshot_requires_the_labels_it_asked_for() -> None:
    """The GET asks for labels, so their absence is a changed response, not no labels."""
    responses = {
        apis.DOCUMENT: v2_page(labels=...),
        apis.VIEW: v2_view(),
        apis.ATTACHMENTS: [],
    }
    del responses[apis.DOCUMENT]["labels"]  # type: ignore[attr-defined]
    with pytest.raises(RepresentationError, match=r"^document\.json\.labels: missing"):
        apis.snapshot(Page, responses)


def test_a_page_keeps_whether_its_parent_is_a_page_or_a_folder() -> None:
    """A page under a folder has the folder's id as parent, and says it is a folder."""
    page = apis.document(Fields(v2_page(parentType="folder"), "page"), Page)
    assert (page.parent_id, page.parent_type) == ("196725", "folder")


def test_a_folder_is_read_with_its_title_parent_and_version() -> None:
    """A folder is a node of the tree, with no body, versioned as a page is (plan 061)."""
    folder = apis.folder(Fields(v2_folder(), "folder"))
    assert folder == Folder(
        id="197001",
        title="A folder",
        status="current",
        created=datetime(2026, 10, 19, 8, tzinfo=UTC),
        updated=datetime(2026, 10, 20, 8, tzinfo=UTC),
        version=2,
        parent_id="196725",
        parent_type="page",
    )


def test_a_folder_reads_without_its_status_dates_or_version_not_without_its_title() -> None:
    """Review of 061: what main read stays as strict; what 061 added is read when given."""
    bare = {
        key: value
        for key, value in v2_folder().items()
        if key not in {"status", "createdAt", "version"}
    }
    assert apis.folder(Fields(bare, "folder")) == Folder(
        id="197001", title="A folder", parent_id="196725", parent_type="page"
    )
    del bare["title"]
    with pytest.raises(RepresentationError, match=r"^folder\.title: missing$"):
        apis.folder(Fields(bare, "folder"))


def test_a_project_key_that_is_a_path_is_refused() -> None:
    """A project key names a folder of the mirror."""
    issue = v3_issue()
    issue["fields"]["project"] = {"key": "../PRB"}  # type: ignore[index]
    with pytest.raises(RepresentationError, match=r"^issue: project: does not match"):
        apis.issue(Fields(issue, "issue"))


@pytest.mark.parametrize("key", ["reporter", "creator", "assignee"])
def test_an_issue_without_a_person_field_is_refused(key: str) -> None:
    """Jira sends reporter, creator and assignee even when null; a missing one is a change."""
    issue = v3_issue()
    del issue["fields"][key]  # type: ignore[attr-defined]
    with pytest.raises(RepresentationError, match=rf"^issue\.fields\.{key}: missing"):
        apis.issue(Fields(issue, "issue"))


def test_an_issue_without_a_description_among_rendered_fields_is_refused() -> None:
    """An issue with no description has a null one; none at all is a changed response."""
    responses = {apis.ISSUE: v3_issue(renderedFields={}), apis.COMMENTS: []}
    with pytest.raises(RepresentationError, match=r"renderedFields\.description: missing"):
        apis.issue_snapshot(responses)


@pytest.mark.parametrize(
    "content",
    [
        "https://api.media.example/file/abc/binary",
        "http://site.example.invalid/rest/api/3/attachment/content/10000",
        "https://secret-corp" + chr(0xFF03) + ".atlassian.net/rest/api/3/attachment/content/1",
    ],
)
def test_an_attachment_content_off_the_api_is_refused_without_its_value(content: str) -> None:
    """A content address elsewhere fails naming the field, never the address."""
    issue = v3_issue()
    issue["fields"]["attachment"][0]["content"] = content  # type: ignore[index]
    with pytest.raises(RepresentationError, match=r"attachment\[0\]\.content: expected") as error:
        apis.issue_snapshot({apis.ISSUE: issue, apis.COMMENTS: []})
    assert "corp" not in str(error.value)
    assert "media" not in str(error.value)


def test_a_time_off_the_calendar_is_refused_by_its_path() -> None:
    """An offset that carries a time out of range fails as a changed response."""
    page = v2_page(createdAt="0001-01-01T00:00:00+01:00")
    with pytest.raises(RepresentationError, match=r"^page\.createdAt: expected"):
        apis.document(Fields(page, "page"), Page)


def test_id_and_revision_are_read_alone() -> None:
    """A page's id and revision are read even when its other fields have changed."""
    responses = {
        apis.DOCUMENT: {"id": "196845", "version": {"number": 3}},
        apis.VIEW: {"id": "196845", "version": {"number": 3}},
    }
    assert apis.id_and_revision(responses) == ("196845", "000003")
    issue = {apis.ISSUE: {"id": "10000", "fields": {"updated": "2026-10-20T22:37:58.027+0100"}}}
    assert apis.issue_id_and_revision(issue) == ("10000", "20261020T213758.027000Z")


def test_the_sandbox_attachment_listing_reads_as_documented() -> None:
    """The sandbox's own response (scrubbed) downloads through the v1 path under /wiki."""
    path = Path(__file__).parent / "fixtures" / "sandbox" / "attachments.json"
    response = Fields(json.loads(path.read_text("utf-8")), "attachments")
    [attachment] = [apis.attachment(item) for item in response.objects("results")]
    assert attachment.download == (
        "/wiki/rest/api/content/196845/child/attachment/att196895/download"
    )


def test_a_listed_page_carries_no_labels_and_an_issue_may_have_no_parent() -> None:
    """The documented absences: labels in a v2 listing, parent of a top-level issue."""
    listed = {key: value for key, value in v2_page().items() if key not in {"labels", "body"}}
    assert apis.document(Fields(listed, "page"), Page).labels == ()
    issue = v3_issue()
    del issue["fields"]["parent"]  # type: ignore[attr-defined]
    assert apis.issue(Fields(issue, "issue")).parent is None
