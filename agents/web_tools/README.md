# Web Tools (`web_tools`)

This agent searches the public web and reads public pages. **Everything but cited answers works with no key
at all**: the agent fetches pages itself, searches through Exa's free hosted search, and looks things up in five
open sources. A provider key (Tavily, Exa or Firecrawl) adds a search with no small allowance, larger crawls and
cited answers, and the agent works with whichever keys are kept.

## Functions

| Function | Level | What it does | Works with |
|---|---|---|---|
| `web_status` | 0 | Which providers have a key, and what each function can do now. Reads no key, calls no provider | nothing |
| `web_connect` | 1 | Asks the person for one provider's key on the platform's form. Never in the chat | the form |
| `web_search` | 0 | Pages for a query: title, link, snippet, and the page's text when asked | Tavily, Exa, Firecrawl; **no key:** Exa's free hosted search |
| `web_lookup` | 0 | One open source searched: Wikipedia, GitHub, Hacker News, Stack Overflow or arXiv | **no key:** each source's own free API |
| `web_fetch` | 0 | One page or PDF as markdown, text, html or json, read in turns when long | own fetcher; Firecrawl for pages that need a browser |
| `web_extract` | 0 | A page's facts as JSON for a schema, each value checked against the page | the chat's model; Firecrawl |
| `web_map` | 0 | A site's addresses, without reading them | the site's sitemap; Firecrawl; Tavily |
| `web_crawl` | 0 | Several pages of one site as markdown, or as one file | own fetcher; Tavily; Firecrawl (a job) |
| `web_crawl_check` | 0 | Where a Firecrawl crawl stands | Firecrawl |
| `web_answer` | 0 | A short answer with the pages it cites; fits a schema with Exa | Exa, Tavily |

`web_search`, `web_lookup`, `web_fetch` and `web_map` may run on a schedule: none asks a model, and none changes
anything.

## With no key

| Function | How it works without a key | Its limit |
|---|---|---|
| `web_search` | Exa's hosted MCP server (`mcp.exa.ai/mcp`), which Exa documents as working anonymously with rate limits | A free allowance Exa sets and may change; no filters of its own, so `recency` and the domain lists are applied here to what came back |
| `web_lookup` | Each source's own public search API | Each covers only its own content, and limits how often anyone may ask (GitHub: 10 a minute) |
| `web_fetch` | This agent's own fetcher | Pages that need a browser are reported, not read |
| `web_extract` | Own fetcher, then the chat's model fills the schema | The first 60,000 characters of a page |
| `web_map` | The site's sitemap, or the links on the page | Sites with neither give nothing |
| `web_crawl` | Own fetcher, one page after another | 15 pages a call |
| `web_answer` | Not available | Needs an Exa or Tavily key |

The agent does not read search engines' result pages (Google, Bing, DuckDuckGo): their terms do not allow
automated reading.

## Keys

| Provider | Key from | Adds |
|---|---|---|
| Tavily | app.tavily.com | search, map, crawl, plain answers |
| Exa | dashboard.exa.ai | search, answers, answers that fit a schema |
| Firecrawl | firecrawl.dev | search, map, crawl, extraction, pages that need a browser |

A key is a secret the person types on the platform's own form (`web_connect`, or the agent's Credentials tab).
The platform keeps it encrypted and hands it to the agent only when a call is about to use it. The agent never
asks for a key in the chat. Each provider bills its own account per request.

**Which provider a call uses.** With `provider: auto` a function takes the first provider it prefers that has a
key. When that one is out of credits, busy or refuses its key, the next is asked, and the answer lists the ones
passed over in `tried`, each with why. A request a provider refuses as invalid is not put to the next: it would
be asked the same thing. A provider named in `provider` is never swapped for another.

## How a page is read

The fetch and the page reader (`tools/fetch.py`, `tools/page_text.py`) come unchanged from the Web Reader agent
of decentai-official-agents: only public addresses, every redirect checked again, a size cap, a browser's choice of
charset, PDFs page by page. Scripts, styles, navigation and footers are dropped.

A page that builds its text with JavaScript, a bot check or a sign-in comes back with `needs_browser: true` and
why. With a Firecrawl key and `render: auto`, Firecrawl's browser reads it instead, and `via` says so.

`web_fetch` formats:

| `format` | Gives |
|---|---|
| `markdown` | The readable text with headings and lists (the default) |
| `text` | The same without heading marks |
| `html` | The page's markup, as served |
| `json` | The address's own JSON when it answers with JSON; otherwise `{title, sections: [{heading, text}]}` |

A long page is read in turns: `truncated: true` comes with `next`, the character to read on from.

## How a page becomes JSON

`web_extract` takes a JSON Schema, a prompt, or both. Either Firecrawl's extraction or the chat's own model
produces the object. Then code checks it, whoever produced it:

- the object is held to the schema's own properties; a field with no value is `null` and listed in `missing`;
- every value is looked for in the page's text, word for word (case, spacing and the comma in `1,200` aside);
- `verified` lists the fields found there, `unverified` the ones that were not.

A value in `unverified` may be right and reworded, or computed, or invented. The agent does not guess which; it
says so, and the instructions tell the assistant to check before stating it as fact.

## What it will not do

- Fetch anything that is not a public address: nothing on a private network, this machine, or a cloud's metadata
  address.
- Sign in anywhere, fill in a form, or click. A page behind a sign-in is reported as one.
- Keep anything between calls. Every page is fetched afresh.
- Read a provider's key before it is about to use it, or show one in any answer.
- State a search result, a quote or a number it was not given.
- Its own crawl reads at most 15 pages a call, one after another; a provider reads more.

## Mapping and crawling stay where they are pointed

An address with a path names a part of a site. `web_map` and `web_crawl`, working by themselves (`provider: own`),
keep to it: asked for `https://example.com/docs/guide/`, they return and read only addresses under `/docs/guide/`.
The site's sitemap is read first; when it lists nothing under that path, the links on the page given are used,
kept to the path. A page with an extension stands for its folder. A last segment with neither a slash nor an
extension (`/about`) is tried as a part of the site, and when nothing lies under it the whole site is meant. The
result's note says which was done.

## Verification

Each provider and source is called as its published reference documents it (as of November 2026), and the tests
hold the agent to those request and response shapes against stand-ins (`tests/search_stubs.py`,
`tests/keyless_stubs.py`). The free search is spoken to as MCP's streamable HTTP defines, and its results are
read in the format that server's open source produces.

| | Verified against the live service |
|---|---|
| GitHub search (`web_lookup`) | Yes |
| Exa's free hosted search, Wikipedia, Hacker News, Stack Overflow, arXiv | No: tested against stand-ins |
| Tavily, Exa and Firecrawl with a key | No: tested against stand-ins |

Third-party services change. If a provider's API moves, its function reports the provider's own error and the
others keep working.
