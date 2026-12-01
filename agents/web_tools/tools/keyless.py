"""Searching with no key at all: one general web search, and five open sources that are free by design.

**The general search** is Exa's own hosted MCP server (https://mcp.exa.ai/mcp), which Exa documents as working
"anonymously with rate limits": no account, no key, a free allowance that Exa sets and may change. It is spoken to
as MCP's streamable HTTP defines (a JSON-RPC ``initialize``, then ``tools/call``, each answered as JSON or as one
event stream), and its ``web_search_exa`` tool takes a query and a number of results and answers in text, one block
a result (``Title:``, ``URL:``, ``Published:``, ``Author:``, then ``Highlights:`` or ``Text:``), as that server's
open source formats it. It has no filters of its own: a site or a date asked for is applied here, to what came
back, and the answer says so.

**The open sources** each publish a search API for anyone to call, with no key: Wikipedia (MediaWiki's API),
GitHub (repository search, 10 a minute without a token), Hacker News (Algolia's index), Stack Overflow (the Stack
Exchange API) and arXiv. Each answers only for its own content, which is the point: a definition, a repository, a
discussion, an answered question, a paper.

The request and response shapes are from each service's published reference, and the tests hold the agent to
them against stand-ins.
"""

from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from standard.http import Http, HttpError
from standard.net import BaseAddress

from .providers import RECENCY_DAYS, row

USER_AGENT = "KD-WebTools/0.2 (a DecentAI agent searching for the person using it)"
EXA_MCP_URL = "https://mcp.exa.ai/mcp"
MCP_VERSION = "2025-06-18"
TAGS = re.compile(r"<[^>]+>")
SOURCES = ("wikipedia", "github", "hackernews", "stackoverflow", "arxiv")
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8})?$")


def base_for(name: str, real: str) -> str:
    """A service's address; in the agents' own tests, the stand-in's (a deployment never sets these)."""
    if os.environ.get(BaseAddress.UNDER_TEST):
        try:
            given = json.loads(os.environ.get("WEB_TOOLS_TEST_BASES") or "{}").get(name)
        except ValueError:
            given = None
        return BaseAddress.given(given) or real
    return real


def words(markup: Any, most: int = 400) -> str:
    """A snippet as plain words: tags out, entities read, one space between words."""
    return " ".join(html.unescape(TAGS.sub("", str(markup or ""))).split())[:most]


class Keyless(Http):
    """A service that takes no key: who is asking is all it is told."""

    WAIT_MOST = 6.0
    ATTEMPTS = 2
    READ_TIMEOUT = 25
    NAME = ""

    def auth(self) -> dict[str, str]:
        return {}

    def headers(self, method: str, path: str) -> dict[str, str]:
        return {"User-Agent": USER_AGENT}

    def busy(self, response: requests.Response) -> bool:
        # GitHub says "rate limit exceeded" with 403.
        return response.status_code in (429, 503) or (
            response.status_code == 403 and "rate limit" in (response.text or "").lower())

    def refusal(self, response: requests.Response, method: str, said: str, words_: str) -> HttpError:
        status = response.status_code
        kind = {400: "invalid", 422: "invalid", 404: "not_found", 401: "denied", 403: "denied"}.get(status, "http")
        return HttpError(kind, f"{self.NAME} refused the request ({status}): {words_}", status)


class ExaFree(Keyless):
    """Exa's hosted MCP server, with no key: ``web_search_exa`` and nothing else."""

    ID, NAME, SERVICE = "free", "Exa's free search", "Exa's free search"
    READ_TIMEOUT = 45

    def __init__(self):
        super().__init__("", base_for("exa_mcp", EXA_MCP_URL))
        self.session_id = ""
        self.sent = 0

    async def rpc(self, method: str, params: dict[str, Any] | None = None, notification: bool = False) -> Any:
        """One JSON-RPC message, and its result: read from a JSON answer or from an event stream."""
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})}
        if not notification:
            self.sent += 1
            message["id"] = self.sent
        sent = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                **({"Mcp-Session-Id": self.session_id} if self.session_id else {}),
                **({"MCP-Protocol-Version": MCP_VERSION} if method != "initialize" else {})}
        response = await self.request("POST", self.base, json=message, headers=sent, write=False, raw=True,
                                      authorized=False)
        self.session_id = response.headers.get("Mcp-Session-Id") or self.session_id
        if notification:
            return None
        for answer in self.answers(response):
            if answer.get("id") == message["id"]:
                if answer.get("error"):
                    said = answer["error"]
                    raise HttpError("http", f"{self.NAME} answered with an error: "
                                            f"{str(said.get('message') if isinstance(said, dict) else said)[:300]}")
                return answer.get("result") or {}
        raise HttpError("http", f"{self.NAME} gave no answer to {method}.")

    @staticmethod
    def answers(response: requests.Response) -> list[dict[str, Any]]:
        """The JSON-RPC messages an answer carries: one JSON body, or the ``data:`` lines of an event stream."""
        found = []
        if "text/event-stream" in (response.headers.get("Content-Type") or ""):
            response.encoding = "utf-8"
            data: list[str] = []
            for line in [*response.text.splitlines(), ""]:
                if line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    found.append("\n".join(data))
                    data = []
        elif response.content:
            found.append(response.text)
        messages = []
        for text in found:
            try:
                parsed = json.loads(text)
            except ValueError:
                continue
            messages += [m for m in (parsed if isinstance(parsed, list) else [parsed]) if isinstance(m, dict)]
        return messages

    async def tool(self, name: str, arguments: dict[str, Any]) -> str:
        """A tool's answer, as text."""
        await self.rpc("initialize", {"protocolVersion": MCP_VERSION, "capabilities": {},
                                      "clientInfo": {"name": "kd-web-tools", "version": "0.2"}})
        try:
            await self.rpc("notifications/initialized", notification=True)
        except HttpError:
            pass  # A server that keeps no session needs no word that the handshake is done.
        result = await self.rpc("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(str(part.get("text") or "") for part in result.get("content") or []
                         if isinstance(part, dict) and part.get("type") == "text")
        if result.get("isError"):
            lowered = text.lower()
            kind = "rate" if "rate limit" in lowered or "429" in lowered else "http"
            raise HttpError(kind, f"{self.NAME} could not search: {text.strip()[:300]}" + (
                " Its free allowance is used up for now: try later, or add a provider key with web_connect."
                if kind == "rate" else ""))
        return text

    @staticmethod
    def parsed(text: str) -> list[dict[str, str]]:
        """The results in ``web_search_exa``'s text: blocks parted by a line of dashes, a field a line."""
        found = []
        for block in re.split(r"\n\s*---\s*\n", text):
            fields: dict[str, str] = {}
            body: list[str] = []
            for line in block.strip().splitlines():
                name, colon, value = line.partition(":")
                if colon and name in ("Title", "URL", "Published", "Author") and name not in fields:
                    fields[name] = value.strip()
                elif colon and name in ("Highlights", "Text") and not body:
                    body.append(value.strip())
                elif body:
                    body.append(line.strip())
            if fields.get("URL", "").startswith(("http://", "https://")):
                found.append({"title": "" if fields.get("Title") in (None, "N/A") else fields["Title"],
                              "url": fields["URL"],
                              "published": "" if fields.get("Published") in (None, "N/A") else fields["Published"],
                              "snippet": " ".join(part for part in body if part)})
        return found

    async def search(self, query: str, most: int, recency: str = "", include: list[str] | None = None,
                     exclude: list[str] | None = None, with_content: bool = False,
                     content_chars: int = 3000) -> dict[str, Any]:
        """It has no filters: more are asked for when some will be left out, and the leaving out is done here."""
        narrowed = bool(recency or include or exclude)
        text = await self.tool("web_search_exa", {"query": query, "numResults": min(20, most * 3) if narrowed else most})
        since = (datetime.now(timezone.utc) - timedelta(days=RECENCY_DAYS[recency])).strftime("%Y-%m-%d") \
            if recency else ""
        rows = []
        for found in self.parsed(text):
            host = (urlsplit(found["url"]).hostname or "").lower()
            inside = lambda names: any(host == n or host.endswith("." + n) for n in names)  # noqa: E731
            if (include and not inside(include)) or (exclude and inside(exclude)):
                continue
            if since and found["published"][:10] < since:
                continue
            rows.append(row(found["title"] or found["url"], found["url"], found["snippet"], found["published"]))
        return {"results": rows[:most], "answer": "", "filtered_here": narrowed}


class Wikipedia(Keyless):
    NAME = SERVICE = "Wikipedia"

    def __init__(self, language: str = "en"):
        self.site = f"https://{language}.wikipedia.org"
        super().__init__("", base_for("wikipedia", self.site))

    async def search(self, query: str, most: int) -> list[dict[str, Any]]:
        found = await self.get("w/api.php", params={"action": "query", "list": "search", "srsearch": query,
                                                    "srlimit": most, "format": "json", "utf8": 1}, authorized=False)
        return [row(hit.get("title"), f"{self.site}/wiki/{str(hit.get('title') or '').replace(' ', '_')}",
                    words(hit.get("snippet")), str(hit.get("timestamp") or "")[:10])
                for hit in (found.get("query") or {}).get("search") or [] if hit.get("title")]


class GitHub(Keyless):
    NAME = SERVICE = "GitHub"

    def __init__(self):
        super().__init__("", base_for("github", "https://api.github.com"))

    def headers(self, method: str, path: str) -> dict[str, str]:
        return {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}

    async def search(self, query: str, most: int) -> list[dict[str, Any]]:
        found = await self.get("search/repositories", params={"q": query, "per_page": most}, authorized=False)
        rows = []
        for repo in found.get("items") or []:
            about = [f"{int(repo.get('stargazers_count') or 0):,} stars", str(repo.get("language") or "")]
            said = " · ".join(part for part in about if part) + (f" — {words(repo.get('description'))}"
                                                                 if repo.get("description") else "")
            rows.append(row(repo.get("full_name"), repo.get("html_url"), said, str(repo.get("pushed_at") or "")[:10]))
        return [r for r in rows if r["url"]]


class HackerNews(Keyless):
    NAME = SERVICE = "Hacker News"

    def __init__(self):
        super().__init__("", base_for("hackernews", "https://hn.algolia.com"))

    async def search(self, query: str, most: int) -> list[dict[str, Any]]:
        found = await self.get("api/v1/search", params={"query": query, "tags": "story", "hitsPerPage": most},
                               authorized=False)
        rows = []
        for hit in found.get("hits") or []:
            thread = f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
            said = (f"{int(hit.get('points') or 0)} points · {int(hit.get('num_comments') or 0)} comments"
                    + (f" · discussion: {thread}" if hit.get("url") else ""))
            rows.append(row(hit.get("title"), hit.get("url") or thread, said, str(hit.get("created_at") or "")[:10]))
        return [r for r in rows if r["title"]]


class StackOverflow(Keyless):
    NAME = SERVICE = "Stack Overflow"

    def __init__(self):
        super().__init__("", base_for("stackoverflow", "https://api.stackexchange.com"))

    def detail(self, response: requests.Response) -> str:
        try:
            said = response.json()
            return str(said.get("error_message") or said)[:300]
        except (ValueError, AttributeError):
            return (response.text or "").strip()[:300]

    async def search(self, query: str, most: int) -> list[dict[str, Any]]:
        found = await self.get("2.3/search/advanced", params={"order": "desc", "sort": "relevance", "q": query,
                                                              "site": "stackoverflow", "pagesize": most},
                               authorized=False)
        rows = []
        for item in found.get("items") or []:
            asked = datetime.fromtimestamp(int(item.get("creation_date") or 0), timezone.utc).strftime("%Y-%m-%d") \
                if item.get("creation_date") else ""
            said = (f"{'answered' if item.get('is_answered') else 'not answered'} · "
                    f"{int(item.get('answer_count') or 0)} answers · score {int(item.get('score') or 0)}"
                    + (f" · {', '.join(str(t) for t in (item.get('tags') or [])[:5])}" if item.get("tags") else ""))
            rows.append(row(words(item.get("title")), item.get("link"), said, asked))
        return [r for r in rows if r["url"]]


class Arxiv(Keyless):
    NAME = SERVICE = "arXiv"
    ENTRY = re.compile(r"<entry>(.*?)</entry>", re.S)

    def __init__(self):
        super().__init__("", base_for("arxiv", "https://export.arxiv.org"))

    @staticmethod
    def field(entry: str, name: str) -> str:
        found = re.search(rf"<{name}[^>]*>(.*?)</{name}>", entry, re.S)
        return words(found.group(1), 600) if found else ""

    async def search(self, query: str, most: int) -> list[dict[str, Any]]:
        # Its answer is an Atom feed. It is read as text for its entries and never handed to an XML parser.
        response = await self.request("GET", "api/query", params={"search_query": f"all:{query}", "start": 0,
                                                                  "max_results": most}, raw=True, authorized=False)
        response.encoding = "utf-8"
        rows = []
        for entry in self.ENTRY.findall(response.text):
            authors = [words(a) for a in re.findall(r"<author>\s*<name>(.*?)</name>", entry, re.S)]
            said = (", ".join(authors[:4]) + (" and others" if len(authors) > 4 else "") + " — " if authors else "") \
                + self.field(entry, "summary")
            rows.append(row(self.field(entry, "title"), self.field(entry, "id"), said,
                            self.field(entry, "published")[:10]))
        return [r for r in rows if r["url"].startswith("http")]


def source(name: str, language: str = "en") -> Keyless:
    return {"wikipedia": lambda: Wikipedia(language), "github": GitHub, "hackernews": HackerNews,
            "stackoverflow": StackOverflow, "arxiv": Arxiv}[name]()
