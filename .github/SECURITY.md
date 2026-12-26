# Security policy

## Existing tooling

GitHub Actions runs [the checks](workflows/ci.yml) on every push and pull request, on
Linux and macOS: Ruff, the import contracts and the test suite. The suite holds that no
run tells or leaves a secret, that no request writes to a source, that no text goes to a
model's server elsewhere without a yes typed for that run, that what comes from a source
shows on a terminal and does nothing there, and that every answer marks it as the words
of others. No vulnerability scanner runs on this repository, and its dependencies,
pinned in `uv.lock`, are updated by hand.

[What leaves this machine](../docs/explanation/what-leaves-this-machine.md) is the
security model: who is asked for what, where each secret stands, and what none of it
guards against.

## Supported versions

Only the latest
[release](https://github.com/piotr-yuxuan/atlassian-offline-mcp/releases) is supported.
This package is pre-release, so a fix reaches no earlier version.

## Reporting a vulnerability

Open an issue, or contact the [code owners](./CODEOWNERS) on social media. Never put a
token, a cookie or a site's content in an issue.
