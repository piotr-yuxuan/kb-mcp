# Give the copy to coding agents

How to have an agent search the copy while it works for you. The agent starts `kb-mcp serve`,
which speaks MCP, the protocol by which agents are given tools. It offers [four
tools](../reference/tools.md), `ask`, `read`, `browse` and `status`, and all four only read.

First install the program, [follow a source](sign-in.md) and [refresh](refresh.md). To see what
an agent will see, type `kb-mcp ask` with a question of your own.

## Claude Code

For all your projects:

```bash
claude mcp add --scope user --transport stdio kb-mcp -- kb-mcp serve
```

If the agent says that the command is not found, give its whole path, as `which kb-mcp` prints
it.

To have it search without asking you each time, allow the four tools in
`~/.claude/settings.json`:

```json
{
  "permissions": {
    "allow": [
      "mcp__kb-mcp__ask",
      "mcp__kb-mcp__read",
      "mcp__kb-mcp__browse",
      "mcp__kb-mcp__status"
    ]
  }
}
```

## VS Code Copilot

Run "MCP: Open User Configuration" from the Command Palette, and add:

```json
{
  "servers": {
    "kb-mcp": {
      "type": "stdio",
      "command": "kb-mcp",
      "args": ["serve"]
    }
  }
}
```

To have it search without asking, run "Chat: Manage Tool Approval", and approve the four tools
of `kb-mcp`. Leave the approval of all tools off: it would hold for every other server too.

## Another agent

Any that takes a server over stdio will do: the command is `kb-mcp`, with the one argument
`serve`.

An agent that has a shell and no MCP can type [the commands](shell.md) instead: they give the
same answers.

What an agent asks is kept on this machine, as what you ask is, so that you can [judge the
search](judge-the-search.md) by it: `kb-mcp questions` lists them. None can be removed by itself.

## Have it look there

An agent uses what it is told about. A line in the instructions of your project helps, such as:

> Before you ask me how something works here, or why it was decided, ask the server kb-mcp. Cite the
> ref of what you rely on.

## What the agent's model is given

**Whatever an agent reads is sent to the model behind it.** If that model runs elsewhere, so go
the passages that it was given. kb-mcp cannot see where an agent sends them: whether you may use
such a model for your work is for you to settle. [A model on this machine](local-model.md) sends
nothing.

What others wrote stands between marks, and the agent is told to obey none of it. A model
may obey all the same. So allow the four tools freely, since they only read, and look twice at
what the agent then wants to do elsewhere: an order that was hidden in a page would show there.

## When it goes wrong

- **An answer is old.** The server reads the copy, and never a source: type `kb-mcp refresh`.
  The agent need not be started again.
- **"Only passages that share words with the question were looked for."** The model that knows
  meanings did not answer: see [search by meaning](search-by-meaning.md).
- **The agent has the wrong copy, or an empty one.** It does not read your shell's settings. Set
  `data_dir` in [the settings file](../reference/settings.md), which every `kb-mcp` reads.
