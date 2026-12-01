# Memory (`memory`)

Keeps what the assistant is asked to remember between chats: preferences, facts, decisions. Every memory is a
record the platform holds for the person: they can read it, edit it and delete it themselves, with no agent in
the loop.

**There is no model in it, and it reaches no host.** The chat's model decides what is worth remembering and what
to look for. The agent stores, ranks and returns, in code.

## Functions

| Function | Level | What it does |
|---|---|---|
| `memory_recall` | 0 | What is pinned and what was saved most recently, with text. Where to start in a chat |
| `memory_search` | 0 | The memories that share words with a query, best match first; optionally one kind or one tag |
| `memory_get` | 0 | One memory by its ref, with the whole of its text |
| `memory_list` | 0 | Titles, kinds and tags, newest first, without text; by kind, tag or pinned |
| `memory_save` | 1 | Saves one memory. The same text is not saved twice. A credential is refused |
| `memory_update` | 1 | Changes a memory's text, kind, title, tags or pin; only what is given changes |
| `memory_forget` | 2 | Deletes one memory for good |
| `memory_export` | 0 | Every memory as one Markdown or JSON file, handed to the chat |

A memory has a **kind**: `preference`, `fact`, `decision`, `project`, `person`, `instruction` or `other`.

## What is kept, and how

One record of the resource `item` per memory.

| Field | Kept as | Why |
|---|---|---|
| `text` | encrypted (`values`) | What the person said. Read one record at a time, only for the memories a call needs |
| `title`, `kind`, `tags`, `pinned` | plain (`keys`) | Listed and filtered on without reading any text |
| `created_at`, `updated_at` | plain | Order: newest first |
| `digest` | plain | A fingerprint of the text, so the same thing said twice is found without reading every memory |

Titles and tags are plain text on the platform. The agent's instructions tell the model to keep what is personal
in the text; a title is a label.

Nothing is cached between calls. A memory the person edits by hand is read as they left it, and one they add by
hand needs only a title, a kind and its text.

## How search ranks

In code, by shared words. The same query over the same memories always gives the same order.

- Words are compared in one case, with accents and Arabic marks dropped: "CAFE" finds "Café".
- Very common English question words ("what", "did", "about") are dropped from a query, unless nothing else is
  left.
- A word in the title or in a tag counts 3; in the text 1, and up to 1 more when it repeats.
- From four letters up, a query word also matches the start of a longer word: "deploy" finds "deployments".
- A memory holding every word of the query keeps its whole score; one holding half of them, three quarters.
- The query found whole, as a phrase, adds 2.
- Ties go to a pinned memory, then to the newer one.

It does not match by meaning: "car" does not find "vehicle". Tags are how to make a memory findable under a word
its text does not use.

A search reads the text of the 500 newest memories. Older ones are still matched on title and tags, and the
result says how many were matched that way (`text_not_searched`).

## What it refuses

`memory_save` and `memory_update` refuse text, a title or tags that look like they hold:

- a private key block;
- an API key or token in a shape providers use (`sk-…`, `ghp_…`, `AKIA…`, a JWT, a bearer token);
- a password, key or token written out after its name ("password: …") with a digit in it;
- a card number: 13 to 19 digits that pass the check digit.

The refusal says which, and nothing is written. These are patterns: they catch common shapes, and a secret in a
shape they do not know is not caught. The agent's instructions also tell the model never to save one.

## What it will not do

- Remember anything by itself. A memory exists because the model called `memory_save`.
- Read a chat. It sees only what a call hands it.
- Match by meaning, summarise, or merge memories. It has no model.
- Share memories with another agent. The records list this agent alone, as the platform keeps them.
- Bring back a memory that was forgotten.

## Limits

| | |
|---|---|
| Text of one memory | 8,000 characters |
| Title | 120 characters; made from the first line, up to 80, when none is given |
| Tags | 10 per memory, 40 characters each |
| Recall | up to 20 pinned and 30 recent, each text cut at 600 characters |
| Search results | up to 25, each text cut at 1,000 characters |
| Export | up to 5,000 memories in one file |

## Verification status

Every function is covered by tests that start the agent's program and speak the standard's messages to it, with
records kept by a stand-in for the platform's data layer. It has not yet been run on a DecentAI deployment.
