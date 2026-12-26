# Sign in to a site

How to have a site of Confluence or Jira answer the program as it answers you. You see the same
pages through it as in your browser, and none that is closed to you.

## Say what to follow

```bash
kb-mcp follow confluence example.atlassian.net ENG OPS --name wiki
```

```bash
kb-mcp follow jira example.atlassian.net PAY --name tickets
```

After the site come the keys of spaces, or of projects. A space's key stands in the address of
its pages, after `/spaces/`; a project's begins the name of its issues, as PAY in PAY-12.
`--name` is what refs and scopes begin with, as `wiki:1234` and `wiki/ENG`. It cannot be changed
later, so choose a short one.

## In your browser

```bash
kb-mcp sign-in example.atlassian.net
```

A window of Google Chrome opens at the site. Sign in as you always do, with your company's page,
your telephone or your key. Once the site knows you, the window closes by itself; you have five
minutes.

The window has an empty profile of its own, which is deleted with it: the program sees no
password. It keeps the site's cookies, for that site alone, in a file that only you can read.

One sign-in serves Confluence and Jira where they are the same site.

**When it ends.** After some days or weeks the site asks for a new sign-in. The refresh then
says so, and the copy stays as it was:

```text
Why, for wiki/ENG: https://example.atlassian.net no longer takes your sign-in: run `kb-mcp sign-in https://example.atlassian.net`.
```

Sign in again, then type the same refresh.

**To end it yourself:**

```bash
kb-mcp sign-out example.atlassian.net
```

This removes the cookies from this machine. If you fear that somebody else had them, also have
the site take them no more: in your Atlassian account, under Security, Recent devices.

## With a token

For a machine without a browser, or where you would rather not keep a sign-in. A token is lent
for one run, by three variables that must all be set, and is written nowhere:

| Variable | What it holds |
|---|---|
| `KB_MCP_SITE` | the site, such as `example.atlassian.net` |
| `KB_MCP_SITE_EMAIL` | the address of your account |
| `KB_MCP_SITE_TOKEN` | the token |

Create it in your [Atlassian
account](https://id.atlassian.com/manage-profile/security/api-tokens), with "Create API token",
without scopes: one with scopes is taken at another address, which this program does not ask.
Give it the shortest life that suits you. You revoke it on the same page.

Never type a token in a command: the shell writes it in its history. Have a password manager put
it in the environment, or a file encrypted with [sops](https://getsops.io), as here:

```bash
sops exec-env ~/credentials/atlassian.sops.json 'kb-mcp refresh --yes'
```

where the file holds the three names above, each with its value. A token that is lent goes
before a sign-in that is kept.

## When it goes wrong

| What is said | What to do |
|---|---|
| `You are not signed in to …` | sign in, or set the three variables |
| `… did not know who you are after 5 minutes` | sign in again, and stay on the site until the window closes |
| `Chrome could not be started` | install Google Chrome, or use a token |
| `… refused the token that was lent for this run` | see whether it was revoked, has ended, or has scopes, and whether the address is its account's |
| `… which would say who you are. Your sign-in may have ended` | sign in again; if that changes nothing, open the site in your browser: your account may not use Confluence, or Jira, there |
| `the site does not show you …`, `the site shows you no space …` | open the space or the project in your browser: if it is closed to you there, ask whoever keeps it |

[What leaves this machine](../explanation/what-leaves-this-machine.md) says where each
credential stands.
