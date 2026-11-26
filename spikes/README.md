# Proof test: Atlassian Cloud REST through a browser session

This folder holds the probe of plan 001. It
answers one question: can a script that uses your own signed-in browser session read,
through Atlassian Cloud's REST APIs, everything you see on a page? That means its
text, nested includes, dynamic tables, and images at full resolution. Run it on the
sandbox first, then on a real site.

## 1. Prepare the sandbox

**Jira.** Add Jira (a Free plan) to the site, with a space of key `PRB` that holds a
few issues. The seed script below gives one of them an image in its description.

**Confluence.** `spikes/seed_sandbox.py` creates these pages through the REST API,
all but the Jira table. Running it again changes nothing. Run it through sops, so the
token reaches that one process:

```bash
sops exec-env <credentials file> 'uv run spikes/seed_sandbox.py --space MFS --issue PRB-1 --project PRB'
```

Insert the Jira table by hand on *Probe complex*, with `/jira` in the editor, then
publish the page. Since April 2026, `/jira` adds a Smart Link table. The classic Jira
issues macro, written in storage format, renders only an error ("Unable to locate Jira
server") unless it points at a Data Center site; the probe compares it word for word.

The pages, to create by hand otherwise, in any space:
1. **Probe innermost**: an Excerpt macro around one sentence, then an uploaded image
   wider than 200 pixels.
2. **Probe middle**: an Include page macro showing *Probe innermost*, then a sentence of
   its own.
3. **Probe complex**, with:
   - an Include page macro showing *Probe middle*, which nests two levels deep;
   - an Excerpt include macro showing *Probe innermost*;
   - a Jira table inserted with `/jira`, with the JQL `project = PRB ORDER BY key`;
   - a Page properties report on the label `probe-props`;
   - a Children display macro;
   - an Info panel, a Code block, an Expand with text inside, and a table of three rows
     and three columns;
   - an uploaded image.
4. **Probe properties 1** and **Probe properties 2**, outside *Probe complex*, each
   with a Page properties macro (a table of two rows) and the label `probe-props`.
5. **Probe child**, a child of *Probe complex*, so that children display lists a page
   that the report does not.
6. **Probe long**: about 3,000 words of public-domain text, with headings.
7. **Probe conversion**, for plan 088's conversion: a mention of you, a classic emoticon
   and an emoji, an Anchor, a Table of contents, a View file of an attached text file,
   a table whose cells hold paragraphs, a list and a line break, merged across rows and
   columns, a Smart Link to *Probe long*, and an address of another host.

With `--project PRB`, the script also creates the issue **Probe conversion** there,
with a description that holds a node of each kind of Jira's editor and a comment that
mentions you; it finds the issue again by its summary, so a second run adds nothing.

A page's id is the number after `/pages/` in its address.

## 2. Level 0, by hand

In your usual Chrome, signed in, open these addresses on the site, with `<id>` the id
of the most complex page:
1. `/wiki/api/v2/spaces?limit=1` and `/rest/api/3/myself` show JSON.
2. `/wiki/api/v2/pages/<id>?body-format=view`: in `body.view.value`, Cmd-F finds a
   sentence from the innermost include, and an issue key of the Jira table, which REST
   renders as a plain table. A page properties report shows only a placeholder there;
   the probe checks it through its query.
3. `/wiki/api/v2/pages/<id>?body-format=storage` holds the Jira table's JQL: in the
   `jql` of a `data-datasource` attribute for a table inserted with `/jira`, or in the
   `jqlQuery` parameter of an older Jira issues macro.
4. `/rest/api/3/search/jql?jql=<that JQL, URL-encoded>&fields=summary` lists the
   issues that the page's table shows.
5. `/wiki/api/v2/pages/<id>/attachments` lists an image. Then
   `/wiki/rest/api/content/<id>/child/attachment/<its id>/download` opens it at its
   original size.

If any step fails, stop and record it: the REST route is then dead whatever the
script does.

## 3. Level 1, the script

On the Mac:

```bash
uv run spikes/session_probe.py --site https://<site>.atlassian.net --page <complex id> --page <long id> --issue PRB-1
```

On NixOS, Playwright cannot find Chrome by itself. Add
`--chrome "$(command -v google-chrome-stable)"`.

A Chrome window opens on a dedicated profile. Sign in; the probe waits up to five
minutes, then continues by itself and opens each page in that window. Add
`--keep-extensions` if your sign-in needs a Chrome extension. Pass up to three
pages; the carriers are probed on the first.

The next day, check that the saved session still works without a browser:

```bash
uv run spikes/session_probe.py --site https://<site>.atlassian.net --page <complex id> --no-sign-in
```

The profile lives in `~/Library/Application Support/kb-mcp/probe-browser`
on macOS and in `~/.local/state/kb-mcp/probe-browser` on Linux. It holds
your session's cookies, and also the titles and addresses of the pages the probe opened
and cached copies of what they loaded, protected by no secret key. The probe turns off
Chrome's offer to save passwords in this profile; if Chrome asks anyway, decline.
Delete the profile when you are done.

The probe's own REST reads are GET requests only. Opening a page in its Chrome window,
though, is an ordinary visit: Confluence records your view, and the app makes its own
requests.

## 4. Reading the report

Each line starts with PASS or FAIL, then the check's name, then numbers. The last line
counts both.

| Check | What it shows |
|---|---|
| `sign-in` | Seconds until REST answered from inside the signed-in page |
| `<carrier>: <read>` | Status, media type, bytes and milliseconds of one read through one carrier: `httpx` (no browser), `request context` (Playwright) or `in-page fetch` |
| `page-N: macro <name>` | How many of the page's own macros of that kind have output in the REST `view` body; a macro inside an include is the included page's and is not counted. A third-party macro shows as `custom-N`, a Smart Link table of Jira issues as `jira-datasource` |
| `page-N: smart-link-list` | Smart Link lists of other kinds (Confluence pages, assets): counted, not compared |
| `page-N: words` | The share of the words shown in the browser that the `view` body holds, outside dynamic tables (the Smart Link table of Jira issues, the page properties report) and excerpt include headers; it passes at 98%. A FAIL says that REST lacks words, not which macro lacks them |
| `page-N: expands` | Expand toggles the probe clicked, and expands still collapsed: an expand left collapsed hides its images and tables |
| `page-N: tables`, `page-N: images` | Tables and images in each. Attachment images outside dynamic tables are compared at full size; external images, inline data and emoji are counted apart or left out |
| `page-N: dynamic tables` | Dynamic tables in the browser against the queries read on this page and the other Smart Link lists. More in the browser means a table that nothing compares: one from an included page, or a list drawn under another selector |
| `page-N: jql N`, `cql N`, `key N` | A query run over REST (a JQL search, a CQL search, or the one issue read), set against its own table: how many results it has, how many its table shows at most (a report's page size, 30 by default), how many the browser shows in that table, and how many the macro's own output in the `view` body holds. No result over REST is a FAIL, since nothing is compared |
| `page-N: timing` | REST reads against the browser's first render, before the probe opens expands and scrolls |
| `issue: …` | The issue over REST, the images of its rendered description, and its first image downloaded |
| `tls: public CA bundle` | A FAIL means a certificate that the public bundle cannot verify, the mark of TLS inspection; no connection is inconclusive. The probe's reads verify with your system's certificates anyway |

A read with status 0 shows an exception class, such as `error ConnectError`, where a
media type would be. It never reached the site, so it says nothing about the session:
only reads that got an HTTP status count for the carrier rows and the next-day row of
plan 001's outcome table. Chrome follows a proxy auto-configuration (PAC) file; httpx
and the request context do not, and an `inconclusive` TLS line is the same signal. If
httpx shows status 0 while the in-page fetch passes, look up Chrome's proxy at
`chrome://net-internals/#proxy`, and run the probe again with `HTTPS_PROXY` set to it.

The report holds no title, text, address, id or cookie, so it can leave the machine.
Read it before copying it anyway. Plan 001's outcome table says what each result
decides.
