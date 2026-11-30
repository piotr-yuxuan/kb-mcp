"""The site: its HTTP, the two ways to sign in, the saved session, the browser's sign-in window.

And ``login`` and ``doctor``'s checks. Nothing of an API token is kept, and a run signed in
by one reads and writes nothing of the session.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
import ssl
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlsplit

import certifi
import httpx
import structlog
import truststore
from playwright.sync_api import Error, sync_playwright
from pydantic import Field

from kb_mcp.config.settings import variable
from kb_mcp.kernel.fields import Fields, RepresentationError
from kb_mcp.kernel.records import Record
from kb_mcp.observability.http import ObservedTransport
from kb_mcp.sources.atlassian.fetch import SITE_PATH, Request, apis
from kb_mcp.sources.atlassian.fetch.raw_store import replace_synced
from kb_mcp.sources.stages import Check

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from kb_mcp.config.settings import Settings
    from kb_mcp.sources.atlassian.fetch import ReadPage
    from kb_mcp.sources.declaration import Source


# Atlassian serves attached files from these hosts, after a redirect from the site.
MEDIA_HOSTS = ("media.atlassian.com", "media-cdn.atlassian.com")
HTTP_OK = 200
HTTP_UNAUTHORISED = 401
RETRIED = frozenset({429, 502, 503, 504})
RETRIES = 4
MAX_REDIRECTS = 5
MAX_WAIT_S = 60.0
TIMEOUT_S = 30.0
MAX_JSON_BYTES = 25 * 1024 * 1024
# A listing longer than this many pages is refused rather than followed.
MAX_PAGES = 400
INTERVAL_S = 0.2
# GETs in a row that got no answer, after which a run stops.
MAX_FAILED_IN_A_ROW = 10
# How many causes to follow to find a certificate error within a connection error.
CAUSE_DEPTH = 10


COOKIES = "cookies.json"
# The browser profile of the sign-in window, beside the cookies.
PROFILE = "browser"


SIGN_IN_TIMEOUT_S = 300
POLL_MS = 2_000
# Signed in once one of the given paths answers with an account, from inside the page.
SIGNED_IN_JS = """async (paths) => {
  for (const path of paths) {
    try {
      const reply = await fetch(path, {signal: AbortSignal.timeout(10000)});
      if (reply.ok && (await reply.json()).accountId) return true;
    } catch (error) {}
  }
  return false;
}"""


class TooManyFailuresError(Exception):
    """GETs failed one after another: the site, the network or the session is wrong."""


class SignInNeededError(Exception):
    """The sign-in does not open the site, or there is none: the user must sign in again."""


class SiteError(Exception):
    """A GET that did not succeed; the message holds a status or an error class only.

    ``status`` is the HTTP status of the last answer, when the site answered.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        """Hold the message, and the status when there was one."""
        super().__init__(message)
        self.status = status


class SignInFailedError(Exception):
    """No sign-in completed: the time ran out, or the window was closed."""


def refuse_plain_http(request: httpx.Request) -> None:
    """Refuse a request over plain HTTP, which would carry the sign-in in clear."""
    if request.url.scheme != "https":
        message = "plain HTTP refused"
        raise SiteError(message)


def client(
    site: str,
    cookies: Iterable[Mapping[str, str]],
    hooks: Iterable[Callable[[httpx.Request], None]] = (),
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """Return an httpx client for the site, carrying cookies, verifying TLS with the OS.

    Each of ``hooks`` sees every request before it is sent, once plain HTTP is refused.
    Each request sent is observed, as ``ObservedTransport`` has it, with its query on the site's
    host alone. ``transport`` replaces the network, for tests.
    """
    cookie_jar = httpx.Cookies()
    for cookie in cookies:
        cookie_jar.set(
            cookie["name"], cookie["value"], domain=cookie["domain"], path=cookie["path"]
        )
    network = httpx.Client(
        verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT), transport=transport
    )
    return httpx.Client(
        base_url=site,
        cookies=cookie_jar,
        follow_redirects=False,
        timeout=TIMEOUT_S,
        event_hooks={"request": [refuse_plain_http, *hooks]},
        transport=ObservedTransport(network, httpx.URL(site).host),
    )


def jar(http: httpx.Client) -> list[dict[str, object]]:
    """Return the client's cookies as the session file keeps them, rolled ones included."""
    return [
        {"name": cookie.name, "value": cookie.value, "domain": cookie.domain, "path": cookie.path}
        for cookie in http.cookies.jar
    ]


class SiteClient:
    """GETs on one site: paced, retried within bounds, stopped when sign-in is needed."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Use an httpx client whose base URL is the site."""
        self._http = http
        self._sleep = sleep
        self._clock = clock
        self._last = float("-inf")
        self._failed = 0

    def json(self, request: Request) -> object:
        """GET a JSON response; a body that is not JSON (a proxy's page, say) fails it."""
        body = self.get(request, MAX_JSON_BYTES)
        try:
            return json.loads(body)
        except ValueError:
            message = "not JSON"
            raise SiteError(message) from None

    def file(self, path: str, max_bytes: int) -> bytes:
        """GET an attached file, through its redirect to Atlassian's media hosts.

        A refusal on the way (a 401 from the media host, a redirect to a host that is not
        known) fails this file alone: the session was checked when the run began.
        """
        try:
            return self.get(Request(path=path), max_bytes)
        except SignInNeededError:
            message = "refused, or sent to an unknown host"
            raise SiteError(message) from None

    def collect(
        self, request: Request, read_page: ReadPage, paged: Callable[[], None] = lambda: None
    ) -> list[object]:
        """Follow a paged listing to its end, and return every result as received.

        ``paged`` hears of each page read.
        """
        results: list[object] = []
        for _ in range(MAX_PAGES):
            page, following = read_page(Fields(self.json(request), "response"), request)
            results += [item.value for item in page]
            paged()
            if following is None:
                return results
            request = following
        message = f"a listing of more than {MAX_PAGES} pages"
        raise SiteError(message)

    def get(self, request: Request, max_bytes: int) -> bytes:
        """GET a body, retrying throttling, gateway and transport failures four times.

        Raises SiteError for this GET, and TooManyFailuresError, before trying, once
        ``MAX_FAILED_IN_A_ROW`` GETs in a row got no answer. Only a GET that got no answer
        counts: a transport error, or a throttling or gateway status, once its retries are
        spent; any other answer, even a refusal of one item, starts the count again. Each
        retry is said at DEBUG, ``http.retry``, by the path, without its query, and why.
        """
        if self._failed >= MAX_FAILED_IN_A_ROW:
            raise TooManyFailuresError
        failure, wait, answered, last = "", 0.0, True, None
        for attempt in range(RETRIES + 1):
            if attempt:
                structlog.get_logger().debug(
                    "http.retry",
                    path=request.path.partition("?")[0],
                    attempt=attempt,
                    failure=failure,
                    wait_s=min(wait, MAX_WAIT_S),
                )
                self._sleep(min(wait, MAX_WAIT_S))
            try:
                status, headers, body = self.once(request, max_bytes)
            except httpx.TransportError as error:
                failure, wait, answered = type(error).__name__, 2.0**attempt, False
                continue
            except (httpx.DecodingError, httpx.InvalidURL) as error:
                failure, answered = type(error).__name__, True
                break
            answered = status not in RETRIED
            if status == HTTP_OK:
                self._failed = 0
                return body
            failure, last = f"status {status}", status
            if answered:
                break
            after = headers.get("retry-after", "").strip()
            wait = float(after) if after.isascii() and after.isdigit() else 2.0**attempt
        self._failed = 0 if answered else self._failed + 1
        raise SiteError(failure, last)

    def once(self, request: Request, max_bytes: int) -> tuple[int, httpx.Headers, bytes]:
        """Make one GET, following redirects to the site or its media hosts only."""
        if not SITE_PATH.fullmatch(request.path):
            message = "not a site-relative path"
            raise SiteError(message)
        # httpx would drop the path's own query (a next link's cursor) given parameters.
        url = httpx.URL(request.path)
        if request.params:
            url = url.copy_merge_params(request.params)
        outgoing = self._http.build_request("GET", url)
        for _ in range(MAX_REDIRECTS + 1):
            self._sleep(max(0.0, self._last + INTERVAL_S - self._clock()))
            self._last = self._clock()
            response = self._http.send(outgoing, stream=True)
            try:
                if response.status_code == HTTP_UNAUTHORISED:
                    raise SignInNeededError
                if not response.has_redirect_location:
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            message = f"body over {max_bytes} bytes"
                            raise SiteError(message)
                    return response.status_code, response.headers, bytes(body)
                outgoing = response.next_request
            finally:
                response.close()
            host = outgoing.url.host if outgoing is not None else ""
            if host != self._http.base_url.host and not any(
                host == media or host.endswith(f".{media}") for media in MEDIA_HOSTS
            ):
                raise SignInNeededError
        message = "too many redirects"
        raise SiteError(message)


def verified_by_public_cas(url: str) -> bool | None:
    """Say whether the public CA bundle verifies the site, or None when nothing answers.

    False means TLS is inspected on the way, which the OS trust store, used by every run,
    already allows for.
    """
    context = ssl.create_default_context(cafile=certifi.where())
    transport = ObservedTransport(httpx.Client(verify=context), httpx.URL(url).host)
    with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
        try:
            client.get(url)
        except httpx.HTTPError as error:
            cause: BaseException | None = error
            for _ in range(CAUSE_DEPTH):
                if cause is None or isinstance(cause, ssl.SSLCertVerificationError):
                    break
                cause = cause.__cause__ or cause.__context__
            return False if isinstance(cause, ssl.SSLCertVerificationError) else None
    return True


def folder_of(root: Path, site: str) -> Path:
    """Give the folder that keeps a site's session, under the session's place ``root``."""
    return root / (urlsplit(site).hostname or "")


def kept_why(root: Path, source: str, sites: Mapping[str, str]) -> str | None:
    """Say why the session kept before stays, or None when this source's site takes it.

    ``sites`` gives the site of every source that names one, ``source``'s among them, in
    their order. The session is a site's when every cookie is of its host, as ``login``
    saved them filtered to one host, and of no other site's, and the site has no cookies
    of its own yet. Only the first source of the host that it is of, or of the first host
    when it is of none, says why it stays: an empty reason is another's to say.
    """
    try:
        cookies = read_cookies(root / COOKIES)
    except OSError, ValueError:
        cookies = []
    hosts = {name: urlsplit(site).hostname or "" for name, site in sites.items()}
    host = hosts[source]
    matching = sorted(
        {
            each
            for each in hosts.values()
            if cookies and len(for_site(cookies, each)) == len(cookies)
        }
    )
    speaking = (matching or sorted(hosts.values()))[0]
    if matching == [host] and not (root / host / COOKIES).exists():
        return None
    if source != next(name for name, each in hosts.items() if each == speaking):
        return ""
    if matching == [host]:
        return "this site has a session of its own; remove the former one"
    if not matching:
        return "its cookies are of no site that the settings name; remove it"
    return (
        f"its cookies are of several sites, {', '.join(matching)}: log in to each, then remove it"
    )


def adopt_former_session(root: Path, source: str, sites: Mapping[str, str]) -> None:
    """Move the session kept before sessions were a site's into a source's site's folder, once.

    As ``kept_why`` judges, under a lock of ``root``: a run that finds it held leaves the
    move to the run that holds it. The cookies go last, so that their place says it is done.
    """
    former, folder = root / COOKIES, folder_of(root, sites[source])
    if not former.exists():
        return
    log = structlog.get_logger()
    handle = -1
    try:
        handle = os.open(root / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        why = kept_why(root, source, sites)
        if why is None:
            folder.mkdir(mode=0o700, exist_ok=True)
            if (root / PROFILE).exists() and not (folder / PROFILE).exists():
                (root / PROFILE).rename(folder / PROFILE)
            former.rename(folder / COOKIES)
            log.info("session.moved", host=folder.name, session=str(folder))
        elif why:
            log.warning("session.not_moved", host=folder.name, session=str(former), reason=why)
    except BlockingIOError:
        return
    except OSError as error:
        why = f"not moved: {type(error).__name__}"
        log.warning("session.not_moved", host=folder.name, session=str(former), reason=why)
    finally:
        if handle >= 0:
            os.close(handle)


def read_cookies(path: Path) -> list[dict[str, str]]:
    """Read the saved cookies: name, value, domain and path of each.

    Raises FileNotFoundError when no session was saved, and RepresentationError for a
    file in another shape.
    """
    cookies = Fields.each(json.loads(path.read_text(encoding="utf-8")), path.name)
    return [
        {
            "name": cookie.text("name"),
            "value": cookie.text("value"),
            "domain": cookie.text("domain"),
            "path": cookie.optional_text("path", absent=True) or "/",
        }
        for cookie in cookies
    ]


def write_cookies(path: Path, cookies: Iterable[Mapping[str, object]]) -> None:
    """Replace the saved cookies whole, in a file the user alone can read from the start.

    A failure leaves the cookies saved before as they were.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    replace_synced(path, json.dumps([dict(cookie) for cookie in cookies]).encode())


def for_site(cookies: Iterable[Mapping[str, object]], host: str) -> list[dict[str, str]]:
    """Keep the cookies that the site's host is within, with a value: never a media host's.

    A cookie the site set without a value is left out, since it cannot be sent again.
    """
    kept: list[dict[str, str]] = []
    for cookie in cookies:
        name, value, domain = cookie.get("name"), cookie.get("value"), cookie.get("domain")
        if not (isinstance(name, str) and isinstance(value, str) and isinstance(domain, str)):
            continue
        bare = domain.lstrip(".")
        if host == bare or host.endswith(f".{bare}"):
            path = cookie.get("path")
            kept.append({"name": name, "value": value, "domain": domain, "path": str(path or "/")})
    return kept


class SignIn(Protocol):
    """A way to sign in to a site: what it is, a client for the site, what a run keeps.

    ``site`` is where it signs in, ``name`` says which it is, and ``again`` what the user
    does once the site refuses it.
    """

    site: str
    name: str
    again: str

    def client(self) -> httpx.Client:
        """Return a client for the site, signed in; raise SignInNeededError if none can be."""

    def keep(self, client: httpx.Client) -> None:
        """Keep what a run has left of the sign-in, for the next run."""

    def adopt_former(self) -> None:
        """Take what a run that writes finds of the sign-in kept before it was a site's."""


class SavedSession(Record):
    """The site's cookies, which ``login`` saved under the site's folder of the session.

    ``source`` is the source that signs in, and ``sites`` the site of every source that
    names one, its own among them, as ``kept_why`` takes them for the session kept before
    sessions were a site's.
    """

    site: str
    folder: Path
    again: str
    source: str
    sites: Mapping[str, str]
    name: str = "the session saved by login"

    def cookies(self) -> Path:
        """Give the file of the site's cookies: its own, or the session kept before.

        The session kept before is this site's while ``kept_why`` judges it so and the site
        has no cookies of its own; never another site's.
        """
        own, former = self.folder / COOKIES, self.folder.parent / COOKIES
        if not own.exists() and kept_why(former.parent, self.source, self.sites) is None:
            return former
        return own

    def client(self) -> httpx.Client:
        """Return a client carrying the saved cookies; raise SignInNeededError if none are."""
        try:
            cookies = read_cookies(self.cookies())
        except OSError, ValueError:
            raise SignInNeededError from None
        return client(self.site, cookies)

    def keep(self, client: httpx.Client) -> None:
        """Write back the site's cookies that the client holds, renewed ones included.

        Into the file that signed it in, so that a session kept before and not moved yet,
        as when its move failed, stays whole for the next run to move.
        """
        host = urlsplit(self.site).hostname or ""
        write_cookies(self.cookies(), for_site(jar(client), host))

    def adopt_former(self) -> None:
        """Move the session kept before sessions were a site's into this site's folder."""
        adopt_former_session(self.folder.parent, self.source, self.sites)


class ApiToken(Record):
    """An account's API token, with its email, as the Authorization header of Basic auth."""

    site: str
    authorisation: str = Field(repr=False)
    again: str
    name: str = "an API token"

    def client(self) -> httpx.Client:
        """Return a client that sends the header to the site's host, and to no other."""
        return client(self.site, (), (self.authorise,))

    def authorise(self, request: httpx.Request) -> None:
        """Give a request to the site's host the header; take it from one to another host.

        httpx's own ``auth`` would go with every request that ``send`` makes, such as one
        to a media host after a redirect.
        """
        if request.url.host == urlsplit(self.site).hostname:
            request.headers["Authorization"] = self.authorisation
        else:
            request.headers.pop("Authorization", None)

    def keep(self, client: httpx.Client) -> None:
        """Keep nothing: the environment gives the token to each run."""

    def adopt_former(self) -> None:
        """Take nothing: a token reads and writes nothing of a session."""


def sites_of(settings: Settings) -> dict[str, str]:
    """Give the site of every source whose table holds one, by its name, in name order."""
    return {
        name: str(table.site) for name, table in settings.sources if getattr(table, "site", None)
    }


def choose_sign_in(settings: Settings, source: str) -> SignIn:
    """Sign in by the source's API token when one is set, else by the session that ``login`` saved.

    The token goes with the account's email; the commands refuse a token without one
    before they run, and the site would refuse it.
    """
    table = getattr(settings.sources, source)
    token = table.api_token
    if token is None:
        again = f"run kb-mcp login {source}"
        site = str(table.site)
        folder = folder_of(settings.session, site)
        sites = {**sites_of(settings), source: site}
        return SavedSession(site=site, folder=folder, again=again, source=source, sites=sites)
    pair = f"{table.email or ''}:{token.get_secret_value()}"
    return ApiToken(
        site=str(table.site),
        authorisation=f"Basic {base64.b64encode(pair.encode()).decode()}",
        again=(
            f"check {variable(('sources', source, 'email'))}"
            f" and {variable(('sources', source, 'api_token'))}"
        ),
    )


def disable_password_saving(profile: Path) -> None:
    """Stop Chrome offering to save the password typed at sign-in, in this profile.

    Playwright starts Chrome with a mock keychain, so the profile's key is a fixed,
    public one: a saved password would be readable by anyone who reads the profile.
    """
    preferences = profile / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        settings = json.loads(preferences.read_text(encoding="utf-8"))
    except OSError, ValueError:
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    settings["credentials_enable_service"] = False
    settings["profile"] = {**(settings.get("profile") or {}), "password_manager_enabled": False}
    settings["autofill"] = {**(settings.get("autofill") or {}), "profile_enabled": False}
    preferences.write_text(json.dumps(settings), encoding="utf-8")


def open_sign_in_window(
    site: str, profile: Path, chrome: Path | None, *, extensions: bool = False
) -> list[dict[str, object]]:
    """Open the site in Chrome, wait until the user is signed in, return every cookie.

    What to do in the window goes to stderr first, a line for the user, so that stdout
    holds the command's result alone. No script runs in the identity provider's pages:
    only once back on the site. The caller keeps those of the site. Raises SignInFailedError
    when no sign-in completes within ``SIGN_IN_TIMEOUT_S``, or when the window is closed.
    """
    paths = [apis.current_user_request().path, apis.myself_request().path]
    sys.stderr.write(f"Sign in to {site} in the Chrome window that opens.\n")
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            profile,
            headless=False,
            channel=None if chrome else "chrome",
            executable_path=chrome,
            ignore_default_args=["--disable-extensions"] if extensions else None,
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            deadline = time.monotonic() + SIGN_IN_TIMEOUT_S
            # A slow identity provider times the first page out: the polling goes on.
            with contextlib.suppress(Error):
                page.goto(f"{site}/wiki/home", timeout=SIGN_IN_TIMEOUT_S * 1000)
            while time.monotonic() < deadline:
                # The page may navigate while the check runs, or the window close. The
                # wait is Playwright's own: only its calls bring the page's address and
                # state up to date, so a plain sleep would never see the sign-in end.
                with contextlib.suppress(Error):
                    on_site = urlsplit(page.url).hostname == urlsplit(site).hostname
                    if on_site and page.evaluate(SIGNED_IN_JS, paths):
                        return [dict(cookie) for cookie in context.cookies()]
                with contextlib.suppress(Error):
                    page.wait_for_timeout(POLL_MS)
                if page.is_closed():
                    message = "the sign-in window was closed"
                    raise SignInFailedError(message)
        finally:
            context.close()
    message = f"no sign-in within {SIGN_IN_TIMEOUT_S} s"
    raise SignInFailedError(message)


class SignedIn(Record):
    """The site signed in to, and the folder that keeps its session."""

    site: str
    session: Path


def save_session(settings: Settings, site: str, chrome: Path | None, *, extensions: bool) -> None:
    """Open the sign-in window, wait for the user, and save the site's cookies.

    The browser profile and the cookies stay in the site's folder of ``Settings.session``,
    readable by the user alone, where a session kept before sessions were a site's first
    moves, its profile signed in, as the first source of the site takes it. Raises
    SignInFailedError when the user does not finish in time.
    """
    folder = folder_of(settings.session, site)
    sites = sites_of(settings)
    source = next(name for name, each in sites.items() if each == site)
    adopt_former_session(settings.session, source, sites)
    profile = folder / PROFILE
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    settings.session.chmod(0o700)
    folder.chmod(0o700)
    disable_password_saving(profile)
    cookies = open_sign_in_window(site, profile, chrome, extensions=extensions)
    write_cookies(folder / COOKIES, for_site(cookies, urlsplit(site).hostname or ""))


def login(
    settings: Settings, sources: Sequence[Source], chrome: Path | None, *, extensions: bool
) -> tuple[tuple[SignedIn, ...], bool]:
    """Sign in to the site of each source, once a site, one after another; say if all did.

    Each source has its site, and none is left: a login that names no source leaves one
    that signs in by an API token before (``signs_in_by_token``).
    """
    sites = dict.fromkeys(str(getattr(settings.sources, each.name).site) for each in sources)
    signed: list[SignedIn] = []
    for site in sites:
        try:
            save_session(settings, site, chrome, extensions=extensions)
        except SignInFailedError as error:
            structlog.get_logger().error("login.not_signed_in", site=site, reason=str(error))
            continue
        signed.append(SignedIn(site=site, session=folder_of(settings.session, site)))
        structlog.get_logger().info("login.signed_in", site=site)
    return tuple(signed), len(signed) == len(sites)


def public_trust(site: str) -> Check:
    """Say whether the public CAs verify the site; if not, TLS is inspected on the way."""
    name = f"tls {urlsplit(site).hostname}"
    verified = verified_by_public_cas(site + apis.current_user_request().path)
    if verified is None:
        return Check(name=name, found="no answer from the site", state="failed")
    if verified:
        return Check(name=name, found="verified by public CAs")
    return Check(
        name=name, found="not verified by public CAs: TLS is inspected; the OS trust store is used"
    )


def access(settings: Settings, source: Source) -> list[Check]:
    """Say how a source signs in, and whether that still opens it, by its connector's API.

    Each check is named after the source, and says what the source's user does once its
    sign-in no longer holds.
    """
    signing = choose_sign_in(settings, source.name)
    name = f"sign-in {source.name}"
    try:
        client = signing.client()
    except SignInNeededError:
        return [Check(name=name, found=f"no session saved: {signing.again}", state="sign in again")]
    (scope_type,) = source.connector.scope_types  # an Atlassian connector reads one
    request = apis.SIGNED_IN[scope_type.name]
    with client:
        try:
            user = Fields(SiteClient(client).json(request()), "user")
            check = (
                Check(name=source.name, found="signed in")
                if apis.is_signed_in(user)
                else Check(
                    name=source.name, found=f"anonymous: {signing.again}", state="sign in again"
                )
            )
        except SignInNeededError:
            check = Check(
                name=source.name, found=f"refused: {signing.again}", state="sign in again"
            )
        except (RepresentationError, SiteError) as error:
            check = Check(name=source.name, found=f"no answer ({error})", state="failed")
    return [Check(name=name, found=signing.name), check]


def checks(settings: Settings, sources: Sequence[Source]) -> list[Check]:
    """Say, once a site, whether it answers; then whether each source's sign-in opens it.

    The sources are configured, and each has a site: ``doctor`` checks one without by its
    light check alone.
    """
    by_site: dict[str, list[Source]] = {}
    for each in sources:
        by_site.setdefault(str(getattr(settings.sources, each.name).site), []).append(each)
    return [
        check
        for site, on_site in by_site.items()
        for check in (
            public_trust(site),
            *(found for each in on_site for found in access(settings, each)),
        )
    ]
