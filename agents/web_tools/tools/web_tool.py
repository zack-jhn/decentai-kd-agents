"""The web tool: ten functions over the public web, every one a read but web_connect.

    web_status       which providers have a key, and what each function can do now
    web_connect      ask the person for one provider's key, on the platform's form
    web_search       pages for a query (Tavily, Exa, Firecrawl; with no key, Exa's free hosted search)
    web_lookup       one open source searched with no key: Wikipedia, GitHub, Hacker News, Stack Overflow, arXiv
    web_fetch        one page as markdown, text, html or json (this agent's own fetcher; Firecrawl for a browser)
    web_extract      a page's facts as JSON for a schema, each value checked against the page
    web_map          a site's addresses (its sitemap; Firecrawl; Tavily)
    web_crawl        several pages of a site (own; Tavily; Firecrawl as a job)
    web_crawl_check  where a Firecrawl crawl stands
    web_answer       a short cited answer (Exa, Tavily)

Nothing is kept between calls and nothing is written anywhere: every page is fetched afresh, so what is quoted is
what the page says now. A provider is used only when its key is kept, each in the order a function prefers, the
next one asked when one is out of credits, busy or refuses its key, and the answer says which were passed over.
What leaves here always fits a message: text is clipped by its size as sent, and says so.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import urllib.parse
from typing import Any

from standard import ResourceDenied, ToolBase
from standard.http import FILE_MOST, HttpError, human_size

from .extracting import ANSWER_TOKENS, PAGE_CHARS, SYSTEM, checked, fitted, parsed, question
from .keyless import LANGUAGE, ExaFree, source
from .keys import PASSED_ON, first_to_answer, client, kept, no_key
from .providers import NAMES
from .reading import LINKS_SHOWN, NotRead, load, notes, now_utc, shaped
from .sitemap import addresses

#: The providers, in the order each function prefers them.
ALL = ("tavily", "exa", "firecrawl")
SEARCHERS = ("tavily", "exa", "firecrawl")
MAPPERS = ("firecrawl", "tavily")
CRAWLERS = ("firecrawl", "tavily")
ANSWERERS = ("exa", "tavily")
#: What each function works with: whether it works with no key, how that is named, and the providers that add to it.
CAN = (("web_search", "free", SEARCHERS), ("web_lookup", "open", ()), ("web_fetch", "own", ("firecrawl",)),
       ("web_extract", "model", ("firecrawl",)), ("web_map", "own", MAPPERS), ("web_crawl", "own", CRAWLERS),
       ("web_answer", "", ANSWERERS))
#: How long a page found by the free search is given to be read, when its text was asked for.
READ_SECONDS = 25.0

#: The most a call's text may be as it is sent: a message is one line of at most 1 MiB, and its text is sent with
#: every character outside ASCII written out, six bytes each.
TEXT_BYTES = 600_000
#: What this agent's own crawl reads in one call, how long it may take, and its pause between pages.
OWN_PAGES = 15
#: How long after the call began its own crawl stops reading: inside web_crawl's timeout, whatever came before.
OWN_SECONDS = 330.0
OWN_PAUSE = 0.3
DONE = ("completed", "failed", "cancelled")


def sent_size(text: str) -> int:
    """The bytes a text takes in a message, as the program writes it."""
    return len(json.dumps(text))


def fit(text: str, most: int) -> str:
    """As much of ``text``, from its start, as takes at most ``most`` bytes in a message."""
    size = sent_size(text)
    while size > most and text:
        text = text[:max(0, int(len(text) * most / size * 0.97))]
        size = sent_size(text)
    return text


def hosts(given: Any) -> list[str]:
    """Domains as the providers take them: a host name, with no scheme, path, port or leading www."""
    found = []
    for one in given or []:
        one = str(one).strip().lower()
        host = urllib.parse.urlsplit(one if "//" in one else f"//{one}").hostname or ""
        host = host[4:] if host.startswith("www.") else host
        if host and host not in found:
            found.append(host)
    return found


def passed_over(tried: list[dict[str, str]]) -> list[str]:
    return [f"{one['provider']}: {one['kind']}" for one in tried]


def filename_for(url: str) -> str:
    host = urllib.parse.urlsplit(url).hostname or "site"
    return re.sub(r"[^\w.\-]", "_", host)[:80] + "-pages.md"


class WebTool(ToolBase):
    id = "web"

    # -- keys ------------------------------------------------------------------------------------------------------
    async def status(self, call):
        have = set(await kept(call, ALL))
        functions = []
        for function, own, providers in CAN:
            ways = ([own] if own else []) + [p for p in providers if p in have]
            functions.append({"function": function, "ready": bool(ways), "with": ways})
        providers = [{"provider": p, "key_kept": p in have, "needs_key": True} for p in ALL]
        providers.append({"provider": "free", "key_kept": False, "needs_key": False})
        result = {"providers": providers, "functions": functions}
        if not have:
            result["note"] = ("No provider key is kept. Everything but web_answer works without one: web_search uses "
                              "Exa's free hosted search, which has a limited allowance and no filters of its own, and "
                              "web_lookup searches Wikipedia, GitHub, Hacker News, Stack Overflow and arXiv. A key, "
                              "which a person adds with web_connect, adds web_answer and a search with no such limit.")
        return result, "success"

    async def connect(self, call):
        provider = str(call.inputs["provider"])
        if await call.records.list(provider):
            return {"provider": provider, "key_kept": True, "added": False,
                    "note": f"A {NAMES[provider]} key is kept already. To change it, a person edits it on the "
                            f"agent's Credentials tab."}, "success"
        try:
            # No field given: the platform puts the declared form before the person, who types the key there.
            await call.records.create(provider, {})
        except ResourceDenied as refused:
            return {"provider": provider, "key_kept": False, "added": False,
                    "note": f"No {NAMES[provider]} key was added: {refused}"}, "success"
        return {"provider": provider, "key_kept": True, "added": True}, "success"

    # -- search ----------------------------------------------------------------------------------------------------
    async def search(self, call):
        given = call.inputs
        query = " ".join(str(given["query"]).split())
        include, exclude = hosts(given.get("include_domains")), hosts(given.get("exclude_domains"))
        if include and exclude:
            return {"error": "Give include_domains or exclude_domains, not both: a search keeps to some sites or "
                             "leaves some out.", "kind": "invalid"}, "error"
        most = int(given.get("max_results") or 5)
        recency = str(given.get("recency") or "")
        with_content = given.get("with_content") is True
        content_chars = int(given.get("content_chars") or 3000)
        wanted = str(given.get("provider") or "auto")
        tried: list[dict[str, str]] = []
        if wanted != "free":
            asked = SEARCHERS if wanted == "auto" else (wanted,)
            order = await kept(call, asked)
            if not order and wanted != "auto":
                return no_key("web_search", asked)
            if order:
                await call.progress(f"Searching with {NAMES[order[0]]}")
                provider, found, tried = await first_to_answer(
                    call, order,
                    lambda api: api.search(query, most, recency, include, exclude, with_content, content_chars))
                if provider:
                    return self._searched(provider, query, found["results"][:most], with_content, tried), "success"
                if wanted != "auto" or found.get("kind") not in PASSED_ON:
                    return {**found, "tried": passed_over(tried)}, "error"
        # No key, or none that answered: the search that needs none.
        await call.progress("Searching with Exa's free search")
        api = ExaFree()
        try:
            found = await api.search(query, most, recency, include, exclude)
        except HttpError as failed:
            return {"error": failed.message, "kind": failed.kind,
                    "tried": passed_over([*tried, {"provider": "free", "kind": failed.kind}])}, "error"
        finally:
            api.close()
        rows = found["results"]
        if with_content and rows:
            await call.progress(f"Reading {len(rows)} pages")
            await asyncio.gather(*(self._read_into(row, content_chars) for row in rows))
        result = self._searched("free", query, rows, with_content, tried)
        result["note"] = ("Searched with Exa's free hosted search, which takes no key and has a limited allowance."
                          + (" It has no filters of its own: recency and the domain lists were applied here to what "
                             "it returned, so fewer results may have come back." if found["filtered_here"] else ""))
        return result, "success"

    def _searched(self, provider: str, query: str, rows: list[dict[str, Any]], with_content: bool,
                  tried: list[dict[str, str]]) -> dict[str, Any]:
        if with_content:
            self._within(rows, "content", "content_truncated")
        result = {"provider": provider, "query": query, "results": rows, "count": len(rows), "searched_at": now_utc()}
        if tried:
            result["tried"] = tried
        return result

    @staticmethod
    async def _read_into(row: dict[str, Any], content_chars: int) -> None:
        """A result's page, read by this agent's own fetcher, put beside it; left out when it cannot be read."""
        try:
            _, page = await asyncio.wait_for(load(row["url"]), READ_SECONDS)
        except (NotRead, asyncio.TimeoutError):
            return
        text = page.markdown()
        if text.strip() and not page.needs_browser:
            row["content"] = text[:content_chars]
            if len(text) > content_chars:
                row["content_truncated"] = True

    async def lookup(self, call):
        given = call.inputs
        name, query = str(given["source"]), " ".join(str(given["query"]).split())
        language = str(given.get("language") or "en").lower()
        if not LANGUAGE.match(language):
            return {"error": "language is a language code as Wikipedia writes it, such as en, ar or pt-br.",
                    "kind": "invalid"}, "error"
        most = int(given.get("max_results") or 5)
        api = source(name, language)
        await call.progress(f"Searching {api.NAME}")
        try:
            rows = (await api.search(query, most))[:most]
        except HttpError as failed:
            return failed.answer()
        finally:
            api.close()
        return {"source": name, "query": query, "results": rows, "count": len(rows), "searched_at": now_utc()}, "success"

    # -- one page --------------------------------------------------------------------------------------------------
    async def fetch(self, call):
        given = call.inputs
        url = str(given["url"]).strip()
        form = str(given.get("format") or "markdown")
        most, start = int(given.get("max_chars") or 20000), int(given.get("from") or 0)
        browser = str(given.get("render") or "auto") == "auto" and form in ("markdown", "text")
        await call.progress(f"Fetching {url}")
        try:
            fetched, page = await load(url)
        except NotRead as failed:
            # A sign-in or a bot check is what a browser may get past: Firecrawl's, when its key is kept.
            if failed.result.get("needs_browser") and browser:
                rendered = await self._rendered(call, url, form, start, most)
                if rendered is not None:
                    return rendered, "success"
            return failed.result, "error"
        if page.needs_browser and browser:
            rendered = await self._rendered(call, url, form, start, most)
            if rendered is not None:
                return rendered, "success"
        try:
            out = shaped(fetched, page, form, start, most)
        except NotRead as failed:
            return failed.result, "error"
        self._fitted(out)
        result = {"url": url, "final_url": fetched.final_url, "title": page.title,
                  "content_type": fetched.content_type, "format": form, "via": "own", **out,
                  "links": page.links[:LINKS_SHOWN], "total_links": len(page.links),
                  "needs_browser": page.needs_browser, "fetched_at": now_utc()}
        if page.browser_reason:
            result["browser_reason"] = page.browser_reason
        said = notes(fetched, page)
        if form == "json" and out.get("truncated"):
            said = (said + " " if said else "") + ("The page is longer than max_chars: its later sections are left "
                                                   "out. Raise max_chars, or read it as markdown in turns.")
        if said:
            result["note"] = said
        return result, "success"

    async def _rendered(self, call, url: str, form: str, start: int, most: int) -> dict[str, Any] | None:
        """The page as Firecrawl's browser reads it; None when no key is kept or Firecrawl could not read it."""
        if not await call.records.list("firecrawl"):
            return None
        try:
            api = await client(call, "firecrawl")
        except ResourceDenied:
            return None
        await call.progress("The page needs a browser: reading it with Firecrawl")
        try:
            data = await api.scrape(url, [{"type": "markdown"}])
        except HttpError:
            return None
        finally:
            api.close()
        text = str(data.get("markdown") or "")
        if not text.strip():
            return None
        about = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        title = about.get("title")
        title = title[0] if isinstance(title, list) and title else title
        if form == "text":
            text = "\n".join(re.sub(r"^#{1,6}\s+", "", line) for line in text.split("\n"))
        piece = text[start:start + most]
        out = {"content": piece, "total_chars": len(text), "from": start, "truncated": start + len(piece) < len(text)}
        if out["truncated"]:
            out["next"] = start + len(piece)
        self._fitted(out)
        return {"url": url, "final_url": str(about.get("url") or about.get("sourceURL") or url),
                "title": " ".join(str(title or "").split())[:300], "kind": "html", "format": form,
                "via": "firecrawl", **out, "needs_browser": False, "fetched_at": now_utc(),
                "note": "This agent's own fetch could not see the page's content, so Firecrawl's browser read it "
                        "(billed by Firecrawl)."}

    @staticmethod
    def _fitted(out: dict[str, Any]) -> None:
        """A window's text held to what a message carries, its ``truncated`` and ``next`` moved to match."""
        if "content" not in out:
            return
        held = fit(out["content"], TEXT_BYTES)
        if len(held) < len(out["content"]):
            out["content"], out["truncated"], out["next"] = held, True, out["from"] + len(held)

    @staticmethod
    def _within(rows: list[dict[str, Any]], field: str, flag: str) -> None:
        """Every row's text held, together, to what a message carries: an even share each, the flag set where cut."""
        share = TEXT_BYTES // max(1, len(rows))
        for row in rows:
            if field in row:
                held = fit(row[field], share)
                if len(held) < len(row[field]):
                    row[field], row[flag] = held, True

    # -- a page as JSON --------------------------------------------------------------------------------------------
    async def extract(self, call):
        given = call.inputs
        url = str(given["url"]).strip()
        schema = given.get("schema") if isinstance(given.get("schema"), dict) and given.get("schema") else None
        prompt = " ".join(str(given.get("prompt") or "").split())
        if not schema and not prompt:
            return {"error": "Give a schema, a prompt, or both: what to pull out of the page.",
                    "kind": "invalid"}, "error"
        if schema and schema.get("type") not in (None, "object"):
            return {"error": "schema is a JSON Schema of type object, with the fields wanted as its properties.",
                    "kind": "invalid"}, "error"
        wanted = str(given.get("provider") or "auto")
        note, found = "", None
        if wanted in ("auto", "firecrawl"):
            has_key = bool(await call.records.list("firecrawl"))
            if wanted == "firecrawl" and not has_key:
                return no_key("web_extract with provider firecrawl", ("firecrawl",))
            if has_key:
                found = await self._extracted_by_firecrawl(call, url, schema, prompt)
                if isinstance(found, tuple):
                    if wanted == "firecrawl":
                        return found
                    note, found = f"Firecrawl did not extract it ({found[0]['kind']}): the chat's model did.", None
        if found is None:
            found = await self._extracted_by_model(call, url, schema, prompt)
            if isinstance(found, tuple):
                return found
        data, missing = fitted(found["object"], schema)
        verified, unverified = checked(data, found["text"])
        result = {"url": url, "final_url": found["final_url"], "title": found["title"],
                  "provider": found["provider"], "data": data, "verified": verified, "unverified": unverified,
                  "missing": missing, "fetched_at": now_utc()}
        if found.get("page_truncated"):
            result["page_truncated"] = True
            note = (note + " " if note else "") + (f"Only the first {PAGE_CHARS:,} characters of the page were read: "
                                                   f"a value further down is missing, not absent.")
        if unverified:
            note = (note + " " if note else "") + ("The values in unverified were not found on the page word for "
                                                   "word: check them before stating them as fact.")
        if note:
            result["note"] = note
        return result, "success"

    async def _extracted_by_firecrawl(self, call, url, schema, prompt):
        """{object, text, final_url, title, provider}, or an error result."""
        asked: dict[str, Any] = {"type": "json"}
        if schema:
            asked["schema"] = schema
        if prompt:
            asked["prompt"] = prompt
        try:
            api = await client(call, "firecrawl")
        except ResourceDenied as refused:
            return {"error": f"The Firecrawl key could not be read: {refused}", "kind": refused.code or "refused"}, "error"
        await call.progress(f"Extracting from {url} with Firecrawl")
        try:
            data = await api.scrape(url, [{"type": "markdown"}, asked])
        except HttpError as failed:
            return failed.answer()
        finally:
            api.close()
        if not isinstance(data.get("json"), dict):
            return {"error": "Firecrawl answered without the JSON asked for.", "kind": "http"}, "error"
        about = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        title = about.get("title")
        title = title[0] if isinstance(title, list) and title else title
        return {"object": data["json"], "text": str(data.get("markdown") or ""), "provider": "firecrawl",
                "final_url": str(about.get("url") or about.get("sourceURL") or url),
                "title": " ".join(str(title or "").split())[:300]}

    async def _extracted_by_model(self, call, url, schema, prompt):
        """{object, text, final_url, title, provider, page_truncated}, or an error result."""
        await call.progress(f"Fetching {url}")
        try:
            fetched, page = await load(url)
        except NotRead as failed:
            return failed.result, "error"
        text = page.markdown()
        if page.needs_browser or not text.strip():
            return {"error": f"{fetched.final_url} shows no readable text to a plain fetch"
                             f"{f' ({page.browser_reason})' if page.browser_reason else ''}: nothing was extracted. "
                             f"A Firecrawl key reads such pages (provider firecrawl).",
                    "kind": page.browser_reason or "unsupported", "needs_browser": True}, "error"
        await call.progress("Reading the page for the fields asked")
        try:
            said = await call.model(question(prompt, schema, fetched.final_url, page.title, text[:PAGE_CHARS]),
                                    system=SYSTEM, max_tokens=ANSWER_TOKENS)
        except ResourceDenied as refused:
            return {"error": f"The chat's model could not be asked: {refused}", "kind": refused.code or "failed"}, "error"
        if said.refused:
            return {"error": "The chat's model refused to read this page.", "kind": "refused"}, "error"
        found = parsed(said)
        if found is None:
            why = "its answer was cut short: ask for fewer fields" if said.cut else "its answer was not one JSON object"
            return {"error": f"The chat's model did not return the object: {why}.", "kind": "model"}, "error"
        return {"object": found, "text": text[:PAGE_CHARS], "provider": "model", "final_url": fetched.final_url,
                "title": page.title, "page_truncated": len(text) > PAGE_CHARS}

    # -- a site ----------------------------------------------------------------------------------------------------
    async def _providers(self, call, wanted: str, preferred: tuple[str, ...], what: str):
        """The providers to ask, in order, for a function that also works with none: ([..], None), or an error
        result when one was named and has no key."""
        if wanted == "own":
            return [], None
        asked = preferred if wanted == "auto" else (wanted,)
        order = await kept(call, asked)
        if not order and wanted != "auto":
            return [], no_key(f"{what} with provider {wanted}", asked)
        return order, None

    async def map(self, call):
        given = call.inputs
        url = str(given["url"]).strip()
        search = " ".join(str(given.get("search") or "").split())
        limit = int(given.get("limit") or 100)
        wanted = str(given.get("provider") or "auto")
        order, refused = await self._providers(call, wanted, MAPPERS, "web_map")
        if refused:
            return refused
        tried: list[dict[str, str]] = []
        if order:
            await call.progress(f"Mapping {url} with {NAMES[order[0]]}")
            provider, found, tried = await first_to_answer(call, order, lambda api: api.map(url, limit, search))
            if provider:
                links = found[:limit]
                result = {"url": url, "provider": provider, "links": links, "count": len(links),
                          "truncated": len(found) > limit}
                if tried:
                    result["tried"] = tried
                return result, "success"
            if wanted != "auto":
                return {**found, "tried": passed_over(tried)}, "error"
        await call.progress(f"Reading the sitemap of {url}")
        found = await addresses(url, limit, search)
        if not found["links"] and found.get("problem"):
            return {"error": f"{url} has no sitemap, and the page itself could not be read: {found['problem']}",
                    "kind": "http"}, "error"
        result = {"url": url, "provider": "own", "source": found["source"], "links": found["links"],
                  "count": len(found["links"]), "truncated": found["truncated"]}
        if tried:
            result["tried"] = tried
        scope, elsewhere = found.get("scope") or "", int(found.get("elsewhere") or 0)
        under = f" under {scope}" if scope else ""
        if not found["links"]:
            result["note"] = (f"No address was found{under}: "
                              + (f"the site's sitemap lists {elsewhere} addresses, none of them there, " if elsewhere
                                 else "the site publishes no sitemap, ")
                              + f"and the page links to nothing{under or ' on its own host'}"
                              + (f" matching '{search}'." if search else ".")
                              + (" Map the site's front page to see the rest." if scope and elsewhere else ""))
        elif found["source"] == "page_links":
            result["note"] = (f"The site's sitemap lists nothing{under}: these are the links on the page given, "
                              f"kept to that path." if elsewhere else
                              f"The site publishes no sitemap: these are the links on the page given, "
                              f"{'kept to ' + scope if scope else 'on its own host'}.")
        elif scope:
            result["note"] = f"Kept to addresses{under}: map the site's front page for the whole site."
        return result, "success"

    async def crawl(self, call):
        given = call.inputs
        url = str(given["url"]).strip()
        limit = int(given.get("limit") or 10)
        search = " ".join(str(given.get("search") or "").split())
        page_chars, as_file = int(given.get("page_chars") or 3000), given.get("as_file") is True
        wanted = str(given.get("provider") or "auto")
        began = time.monotonic()
        order, refused = await self._providers(call, wanted, CRAWLERS, "web_crawl")
        if refused:
            return refused
        tried: list[dict[str, str]] = []
        if order:
            await call.progress(f"Crawling {url} with {NAMES[order[0]]}")
            provider, found, tried = await first_to_answer(
                call, order, lambda api: api.crawl_start(url, limit) if api.ID == "firecrawl" else api.crawl(url, limit))
            if provider == "firecrawl":
                result = {"url": url, "provider": provider, "done": False, "job": f"firecrawl:{found}",
                          "status": "scraping", "pages": [], "count": 0,
                          "note": "Firecrawl is crawling: call web_crawl_check with this job until done is true."}
                if tried:
                    result["tried"] = tried
                return result, "success"
            if provider:
                return self._crawled(call, url, provider, found[:limit], page_chars, as_file, tried=tried), "success"
            if wanted != "auto":
                return {**found, "tried": passed_over(tried)}, "error"
        # This agent's own crawl: the site's addresses as web_map finds them, read one after another.
        most = min(limit, OWN_PAGES)
        found = await addresses(url, most, search)
        queue = [url] + [link["url"] for link in found["links"] if link["url"].rstrip("/") != url.rstrip("/")]
        queue, pages, failed = queue[:most], [], []
        for number, address in enumerate(queue, 1):
            if time.monotonic() - began > OWN_SECONDS:
                failed += [{"url": left, "problem": "Not read: the call ran out of time."} for left in queue[number - 1:]]
                break
            await call.progress(f"Reading page {number} of {len(queue)}")
            try:
                # The page given may have been read already, for its links: it is not fetched a second time.
                fetched, page = found["read"] if address == url and found.get("read") else await load(address)
            except NotRead as unread:
                failed.append({"url": address, "problem": str(unread.result.get("error"))[:300]})
                continue
            if page.needs_browser:
                failed.append({"url": address, "problem": page.browser_note[:300]})
            else:
                pages.append({"url": fetched.final_url, "title": page.title, "content": page.markdown()})
            await asyncio.sleep(OWN_PAUSE)
        if not pages and failed:
            return {"error": f"No page of {url} could be read: {failed[0]['problem']}", "kind": "http"}, "error"
        note = ""
        if limit > OWN_PAGES:
            note = (f"This agent's own crawl reads at most {OWN_PAGES} pages a call: a Firecrawl or Tavily key reads "
                    f"more.")
        return self._crawled(call, url, "own", pages, page_chars, as_file, failed=failed, tried=tried,
                             note=note), "success"

    async def crawl_check(self, call):
        given = call.inputs
        provider, _, job = str(given["job"]).strip().partition(":")
        if provider != "firecrawl" or not job:
            return {"error": "job is what web_crawl gave back, such as firecrawl:1234.", "kind": "invalid"}, "error"
        if not await call.records.list("firecrawl"):
            return no_key("web_crawl_check", ("firecrawl",))
        try:
            api = await client(call, "firecrawl")
        except ResourceDenied as refused:
            return {"error": f"The Firecrawl key could not be read: {refused}", "kind": refused.code or "refused"}, "error"
        try:
            found = await api.crawl_status(job)
        except HttpError as failed:
            return failed.answer()
        finally:
            api.close()
        if found["status"] not in DONE:
            return {"provider": "firecrawl", "done": False, "job": f"firecrawl:{job}",
                    "status": found["status"] or "scraping", "pages": [], "count": 0, "total": found["total"],
                    "note": f"{found['completed']} of {found['total']} pages read so far: check again shortly."}, "success"
        note = ""
        if found["more"]:
            note = "The crawl is larger than one answer carries: these are its first pages."
        if found["status"] != "completed":
            note = (note + " " if note else "") + f"The crawl ended as {found['status']}: these are the pages it read."
        result = self._crawled(call, "", "firecrawl", found["pages"], int(given.get("page_chars") or 3000),
                               given.get("as_file") is True, note=note)
        return {**result, "job": f"firecrawl:{job}", "status": found["status"], "total": found["total"]}, "success"

    def _crawled(self, call, url: str, provider: str, pages: list[dict[str, Any]], page_chars: int, as_file: bool,
                 failed: list[dict[str, str]] | None = None, tried: list[dict[str, str]] | None = None,
                 note: str = "") -> dict[str, Any]:
        """A crawl's pages as they are answered: each clipped to ``page_chars``, all within what a message
        carries; and, asked for, the whole text as one markdown file of the chat's."""
        result: dict[str, Any] = {**({"url": url} if url else {}), "provider": provider, "done": True}
        if as_file and pages:
            text, kept_pages = "", 0
            for page in pages:
                block = (f"# {page.get('title') or page['url']}\n\nSource: {page['url']}\n\n{page['content']}"
                         f"\n\n---\n\n")
                if len((text + block).encode("utf-8")) > FILE_MOST:
                    break
                text, kept_pages = text + block, kept_pages + 1
            if kept_pages:
                name = filename_for(url or pages[0]["url"])
                result["file_ref"], result["filename"] = call.give(name, text), name
                if kept_pages < len(pages):
                    note = (note + " " if note else "") + (f"The file holds the first {kept_pages} of {len(pages)} "
                                                           f"pages: a chat file is at most {human_size(FILE_MOST)}.")
        rows = []
        for page in pages:
            content = str(page["content"])
            row = {"url": page["url"], "content": content[:page_chars], "chars": len(content),
                   "truncated": len(content) > page_chars}
            if page.get("title"):
                row["title"] = page["title"]
            rows.append(row)
        self._within(rows, "content", "truncated")
        result.update({"pages": rows, "count": len(rows)})
        if failed:
            result["failed"] = failed
        if tried:
            result["tried"] = tried
        if note:
            result["note"] = note
        return result

    # -- an answer -------------------------------------------------------------------------------------------------
    async def answer(self, call):
        given = call.inputs
        asked = " ".join(str(given["question"]).split())
        schema = given.get("schema") if isinstance(given.get("schema"), dict) and given.get("schema") else None
        wanted = str(given.get("provider") or "auto")
        if schema and wanted == "tavily":
            return {"error": "Tavily answers in words only: an answer that fits a schema needs provider exa.",
                    "kind": "invalid"}, "error"
        preferred = ("exa",) if schema else (ANSWERERS if wanted == "auto" else (wanted,))
        order = await kept(call, preferred)
        if not order:
            return no_key("web_answer with a schema" if schema else "web_answer", preferred)
        await call.progress(f"Asking {NAMES[order[0]]}")

        async def put(api):
            if api.ID == "exa":
                return await api.answer(asked, schema)
            found = await api.search(asked, 5, answer=True)
            return {"answer": found["answer"],
                    "citations": [{"title": r["title"], "url": r["url"]} for r in found["results"]]}

        provider, found, tried = await first_to_answer(call, order, put)
        if not provider:
            return {**found, "tried": passed_over(tried)}, "error"
        result: dict[str, Any] = {"provider": provider, "question": asked, "citations": found["citations"],
                                  "answered_at": now_utc()}
        if isinstance(found["answer"], dict):
            result["data"] = found["answer"]
        elif str(found["answer"] or "").strip():
            result["answer"] = fit(str(found["answer"]).strip(), TEXT_BYTES)
        if tried:
            result["tried"] = tried
        return result, "success"
