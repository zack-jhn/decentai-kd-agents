"""The three search providers, each on the shared HTTP client (``standard.http``), each spoken to as its own
reference documents it (read 29 November 2026):

- Tavily   https://api.tavily.com         POST /search, /map, /crawl
- Exa      https://api.exa.ai             POST /search, /answer
- Firecrawl https://api.firecrawl.dev/v2  POST /search, /scrape, /map, /crawl; GET /crawl/{id}

What they share here:

- The key goes in ``Authorization: Bearer``, never in an address.
- Every call is a read, though most are sent as POST: none changes anything, so each may be tried again like a
  read. A busy provider (429, 503) is waited out for a few seconds only: another provider may be free now.
- One set of failures, so the caller can pass on to the next provider: ``auth`` (the key is refused: a person
  fixes it), ``quota`` (out of credits or over the plan), ``rate`` (busy: later), ``invalid`` (it refused what was
  asked, its words say why), ``denied``, ``not_found``, ``http`` (anything else).
- Each answer is brought to one shape before it leaves this file, so nothing above it knows a provider's field
  names.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from standard.http import Http, HttpError, segment

TAVILY_BASE_URL = "https://api.tavily.com"
EXA_BASE_URL = "https://api.exa.ai"
FIRECRAWL_BASE_URL = "https://api.firecrawl.dev/v2"

RECENCY_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366}


def clipped(text: Any, most: int) -> tuple[str, bool]:
    text = str(text or "")
    return (text[:most], True) if len(text) > most else (text, False)


def row(title: Any, url: Any, snippet: Any = "", published: Any = "", content: Any = None,
        content_chars: int = 0) -> dict[str, Any]:
    """One search result, as every provider's is handed on. A field the provider did not give is left out."""
    found: dict[str, Any] = {"title": " ".join(str(title or "").split())[:300], "url": str(url or "")}
    snippet = " ".join(str(snippet or "").split())
    if snippet:
        found["snippet"] = snippet[:600]
    if published:
        found["published"] = str(published)[:40]
    if content:
        found["content"], cut = clipped(content, content_chars or 3000)
        if cut:
            found["content_truncated"] = True
    return found


class Provider(Http):
    """What the three share: the key, a short wait, and failures by kind."""

    ID = ""
    NAME = ""
    #: A provider that is busy is left for the next one after a few seconds, not waited out.
    WAIT_MOST = 6.0
    ATTEMPTS = 2
    #: A search answers in seconds or not at all. The slower calls name their own time, and are asked once.
    READ_TIMEOUT = 20
    #: The statuses that mean "no credits left", beside 402.
    QUOTA: tuple[int, ...] = (402,)

    def __init__(self, secret: dict[str, Any]):
        super().__init__(str(secret.get("api_key") or "").strip(), self.BASE, secret.get("api_base_url"))

    def auth(self) -> dict[str, str]:
        if not self.token:
            raise HttpError("auth", f"The {self.NAME} credential has no API key: add one with web_connect, or on "
                                    f"the agent's Credentials tab.")
        return {"Authorization": f"Bearer {self.token}"}

    def refusal(self, response: requests.Response, method: str, said: str, words: str) -> HttpError:
        status = response.status_code
        if status == 401:
            return HttpError("auth", f"{self.NAME} refused the API key as missing or invalid: check the key kept "
                                     f"for {self.NAME} on the agent's Credentials tab. ({words})", status)
        if status in self.QUOTA:
            return HttpError("quota", f"The {self.NAME} account is out of credits or over its plan's limit: top it "
                                      f"up, or use another provider. ({words})", status)
        kind = {403: "denied", 404: "not_found", 400: "invalid", 422: "invalid", 408: "http"}.get(status, "http")
        return HttpError(kind, f"{self.NAME} refused the request ({status}): {words}", status)

    async def ask(self, method: str, path: str, body: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        """One request. Given its own ``timeout`` it is a slow call, asked once: tried again, it could outlast the
        function that asked, and a provider that is busy or slow is better left for the next one."""
        attempts = self.ATTEMPTS
        self.ATTEMPTS = 1 if timeout else attempts
        try:
            return await self.request(method, path, json=body, write=False, timeout=timeout)
        finally:
            self.ATTEMPTS = attempts


class Tavily(Provider):
    ID, NAME, SERVICE, BASE = "tavily", "Tavily", "Tavily", TAVILY_BASE_URL
    #: 432: the key or the plan is over its limit; 433: pay-as-you-go is over its limit.
    QUOTA = (402, 432, 433)

    def busy(self, response: requests.Response) -> bool:
        # 434: the tier is at capacity and nothing was fetched: the same as busy.
        return response.status_code in (429, 503, 434)

    def detail(self, response: requests.Response) -> str:
        try:
            said = response.json().get("detail")
        except (ValueError, AttributeError):
            return (response.text or "").strip()[:300] or str(response.status_code)
        if isinstance(said, dict):
            return str(said.get("error") or said)[:300]
        if isinstance(said, list):
            # A validation failure: each names the field it is about.
            return "; ".join(f"{'.'.join(str(p) for p in (one.get('loc') or [])[1:])}: {one.get('msg')}"
                             for one in said if isinstance(one, dict))[:300]
        return str(said or response.status_code)[:300]

    async def search(self, query: str, most: int, recency: str = "", include: list[str] | None = None,
                     exclude: list[str] | None = None, with_content: bool = False, content_chars: int = 3000,
                     answer: bool = False) -> dict[str, Any]:
        body: dict[str, Any] = {"query": query, "max_results": most, "search_depth": "basic"}
        if recency:
            body["time_range"] = recency
        if include:
            body["include_domains"] = include
        if exclude:
            body["exclude_domains"] = exclude
        if with_content:
            body["include_raw_content"] = "markdown"
        if answer:
            body["include_answer"] = "basic"
        found = await self.ask("POST", "search", body, timeout=60 if answer else None)
        rows = [row(r.get("title"), r.get("url"), r.get("content"), r.get("published_date"),
                    r.get("raw_content") if with_content else None, content_chars)
                for r in found.get("results") or [] if isinstance(r, dict) and r.get("url")]
        return {"results": rows, "answer": str(found.get("answer") or "")}

    async def map(self, url: str, limit: int, search: str = "") -> list[dict[str, Any]]:
        """Tavily's map takes no search of its own: the addresses it found are narrowed here."""
        found = await self.ask("POST", "map", {"url": url, "limit": limit, "allow_external": False}, timeout=90)
        wanted = search.lower().strip()
        return [{"url": str(link)} for link in found.get("results") or []
                if link and (not wanted or wanted in str(link).lower())]

    async def crawl(self, url: str, limit: int) -> list[dict[str, Any]]:
        body = {"url": url, "limit": limit, "format": "markdown", "allow_external": False}
        found = await self.ask("POST", "crawl", body, timeout=150)
        return [{"url": str(r.get("url")), "content": str(r.get("raw_content") or "")}
                for r in found.get("results") or [] if isinstance(r, dict) and r.get("url")]


class Exa(Provider):
    ID, NAME, SERVICE, BASE = "exa", "Exa", "Exa", EXA_BASE_URL

    def detail(self, response: requests.Response) -> str:
        try:
            said = response.json()
        except ValueError:
            return (response.text or "").strip()[:300] or str(response.status_code)
        if isinstance(said, dict) and said.get("error"):
            tag = str(said.get("tag") or "")
            return f"{str(said['error'])[:300]}{f' ({tag})' if tag else ''}"
        return str(said)[:300]

    async def search(self, query: str, most: int, recency: str = "", include: list[str] | None = None,
                     exclude: list[str] | None = None, with_content: bool = False,
                     content_chars: int = 3000) -> dict[str, Any]:
        contents: dict[str, Any] = {"highlights": True}
        if with_content:
            contents["text"] = {"maxCharacters": content_chars}
        body: dict[str, Any] = {"query": query, "numResults": most, "type": "auto", "contents": contents}
        if recency:
            since = datetime.now(timezone.utc) - timedelta(days=RECENCY_DAYS[recency])
            body["startPublishedDate"] = since.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        if include:
            body["includeDomains"] = include
        if exclude:
            body["excludeDomains"] = exclude
        found = await self.ask("POST", "search", body)
        rows = [row(r.get("title"), r.get("url"), " … ".join(str(h) for h in r.get("highlights") or [] if h),
                    r.get("publishedDate"), r.get("text") if with_content else None, content_chars)
                for r in found.get("results") or [] if isinstance(r, dict) and r.get("url")]
        return {"results": rows, "answer": ""}

    async def answer(self, question: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"query": question, "text": False}
        if schema:
            body["outputSchema"] = schema
        found = await self.ask("POST", "answer", body, timeout=75)
        cited = [{"title": " ".join(str(c.get("title") or "").split())[:300], "url": str(c.get("url"))}
                 for c in found.get("citations") or [] if isinstance(c, dict) and c.get("url")]
        return {"answer": found.get("answer"), "citations": cited}


class Firecrawl(Provider):
    ID, NAME, SERVICE, BASE = "firecrawl", "Firecrawl", "Firecrawl", FIRECRAWL_BASE_URL
    #: Google's own names for "the last day, week, month, year", which Firecrawl's search takes in ``tbs``.
    TBS = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}

    def detail(self, response: requests.Response) -> str:
        try:
            said = response.json()
        except ValueError:
            return (response.text or "").strip()[:300] or str(response.status_code)
        if isinstance(said, dict) and said.get("error"):
            code = str(said.get("code") or "")
            return f"{str(said['error'])[:300]}{f' ({code})' if code else ''}"
        return str(said)[:300]

    async def search(self, query: str, most: int, recency: str = "", include: list[str] | None = None,
                     exclude: list[str] | None = None, with_content: bool = False,
                     content_chars: int = 3000) -> dict[str, Any]:
        body: dict[str, Any] = {"query": query, "limit": most, "sources": [{"type": "web"}]}
        if recency:
            body["tbs"] = self.TBS[recency]
        if include:
            body["includeDomains"] = include
        if exclude:
            body["excludeDomains"] = exclude
        if with_content:
            body["scrapeOptions"] = {"formats": [{"type": "markdown"}], "onlyMainContent": True}
        found = await self.ask("POST", "search", body, timeout=60 if with_content else None)
        # Web results are under data.web; Firecrawl's own guide also shows them as data itself, a list.
        data = found.get("data")
        web = data.get("web") if isinstance(data, dict) else data if isinstance(data, list) else []
        rows = [row(r.get("title"), r.get("url"), r.get("description"), "",
                    r.get("markdown") if with_content else None, content_chars)
                for r in web or [] if isinstance(r, dict) and r.get("url")]
        return {"results": rows, "answer": ""}

    async def scrape(self, url: str, formats: list[dict[str, Any]]) -> dict[str, Any]:
        """One page, read by Firecrawl's browser: its ``data``, with ``markdown``, ``json`` and ``metadata`` as
        asked."""
        found = await self.ask("POST", "scrape", {"url": url, "formats": formats, "onlyMainContent": True},
                               timeout=100)
        return found.get("data") if isinstance(found.get("data"), dict) else {}

    async def map(self, url: str, limit: int, search: str = "") -> list[dict[str, Any]]:
        body: dict[str, Any] = {"url": url, "limit": limit, "includeSubdomains": False}
        if search:
            body["search"] = search
        found = await self.ask("POST", "map", body, timeout=90)
        links = []
        for link in found.get("links") or []:
            # Objects with url and title in v2; a bare address is taken too.
            if isinstance(link, dict) and link.get("url"):
                title = " ".join(str(link.get("title") or "").split())[:300]
                links.append({"url": str(link["url"]), **({"title": title} if title else {})})
            elif isinstance(link, str) and link:
                links.append({"url": link})
        return links

    async def crawl_start(self, url: str, limit: int) -> str:
        body = {"url": url, "limit": limit, "scrapeOptions": {"formats": [{"type": "markdown"}],
                                                            "onlyMainContent": True}}
        found = await self.ask("POST", "crawl", body, timeout=30)
        if not found.get("id"):
            raise HttpError("http", "Firecrawl started no crawl: its answer names no job.")
        return str(found["id"])

    async def crawl_status(self, job: str) -> dict[str, Any]:
        found = await self.ask("GET", f"crawl/{segment(job)}", timeout=30)
        pages = []
        for page in found.get("data") or []:
            if not isinstance(page, dict):
                continue
            about = page.get("metadata") if isinstance(page.get("metadata"), dict) else {}
            title = about.get("title")
            title = title[0] if isinstance(title, list) and title else title
            pages.append({"url": str(about.get("url") or about.get("sourceURL") or ""),
                          "title": " ".join(str(title or "").split())[:300],
                          "content": str(page.get("markdown") or "")})
        return {"status": str(found.get("status") or ""), "total": int(found.get("total") or 0),
                "completed": int(found.get("completed") or 0), "pages": pages, "more": bool(found.get("next"))}


CLIENTS: dict[str, type[Provider]] = {"tavily": Tavily, "exa": Exa, "firecrawl": Firecrawl}
NAMES = {provider: kind.NAME for provider, kind in CLIENTS.items()}
