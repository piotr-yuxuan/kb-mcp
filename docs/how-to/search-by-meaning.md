# Search by meaning

How to have a question find what says the same in other words. A model, on a server of your own
machine, says what each passage means, and what the question means; the nearest passages are
found. Without one the search goes by words alone, and each answer says so.

## With Ollama

Install [Ollama](https://ollama.com) and start it, then:

```bash
ollama pull qwen3-embedding:0.6b
```

```bash
kb-mcp refresh
```

That is all: this model, on this machine, is what the program asks unless you say otherwise. The
first refresh has every passage to learn, and says how far it is; later ones only what is new.
Expect minutes for some thousands of passages on a graphics processor, and hours without one.
You may stop it: what was learnt is kept.

## With another model

Set its name in `~/.config/kb-mcp/settings.toml`:

```toml
model = "embeddinggemma"
```

Then refresh: all passages are learnt again, since the meanings of two models cannot be
compared. Those of the first are kept, so that you can go back to it at once.

Some models were taught to read certain words before a question or a passage. The program knows
them for `qwen3-embedding`, `embeddinggemma`, `nomic-embed-text` and `snowflake-arctic-embed2`;
to any other it gives the plain text.

Which one is better for you? [Evaluate the search](judge-the-search.md) on your own questions.

## With another server on this machine

Any that answers as OpenAI's does at `/v1/embeddings`, such as LM Studio or llama.cpp:

```toml
model = "the-name-it-uses"
model_url = "http://127.0.0.1:8080"
```

Ollama is asked whether it runs the model itself or hands your text on to its cloud. Another
server cannot say so, and is given no text until you agree, for each run, by the address that
the message prints:

```bash
kb-mcp refresh --send-text-to http://127.0.0.1:8080
```

An agent cannot agree in your place, so its questions then go by words alone. With Ollama they
do not.

## With a server elsewhere

The same option holds for a server that is not on this machine, whose address must begin with
`https://`. **It is then sent the words of every passage that is new, and of every question.**
No setting can say this yes for you, and no agent that asks the server can. One that has a shell
can type the option, as it can type anything else.

A key goes in the variable `KB_MCP_MODEL_KEY`, and never in the file.

## When it goes wrong

| What is said | What to do |
|---|---|
| `no answer from 127.0.0.1 …: start the model's server` | start Ollama, or run `ollama serve` |
| `… does not have the model …` | run the `ollama pull` that the message gives |
| `… passages were looked for by their words alone` | refresh: they are new, or were learnt with another model |
| `… passages are found by their words alone: … refuses them` | nothing: the model takes no text of theirs, such as one too long for it |
| `no text was sent to …` | see the two sections above |
