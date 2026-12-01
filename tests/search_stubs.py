"""Loopback Tavily, Exa and Firecrawl: the part of each API the Web Tools agent calls, over real HTTP, holding a few
fictional pages about a fictional company, Qamar Robotics.

Each behaves the way its reference documents it (read 29 November 2026), in the ways that catch a client out:

- a missing or wrong key is refused as each provider refuses it (401, in its own error shape);
- a request field the API does not have is refused (Tavily 422, Exa 400 INVALID_REQUEST_BODY, Firecrawl 400), so a
  misspelt or invented field fails its test instead of being quietly ignored;
- limits are held: Tavily ``max_results`` 0..20, Exa ``numResults`` 1..100, Firecrawl ``limit`` 1..100 and a query
  of at most 500 characters, and Firecrawl's ``includeDomains`` with ``excludeDomains`` together is refused;
- Firecrawl formats are objects with a ``type``, as its v2 schema defines them, and a ``json`` format with neither
  a schema nor a prompt is refused;
- a result carries only what was asked for: Tavily ``raw_content`` with ``include_raw_content``, Exa ``highlights``
  and ``text`` only when ``contents`` names them, Firecrawl ``markdown`` only with ``scrapeOptions``;
- ``exhausted`` answers that many requests 429 with ``Retry-After``; ``out_of_credits`` answers every request as
  each provider says "no credits" (Tavily 432, Exa 402, Firecrawl 402); ``refusing`` answers with a status and
  body a test names;
- a Firecrawl crawl is a job: ``scraping`` for ``pending`` checks, then ``completed`` with its pages.

Every request is recorded (``requests``: path, body, key) so a test can hold the agent to exactly what it sent.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import urlsplit

from tests.conftest import stands_for

KEY = "test-key"


def days_ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


#: What the three "have indexed": fictional, and consistent with one another.
PAGES = [
    {"url": "https://qamar-robotics.example/about", "title": "About Qamar Robotics",
     "snippet": "Qamar Robotics builds warehouse robots in Lisbon. Founded in 2019.",
     "text": "# About Qamar Robotics\n\nQamar Robotics builds warehouse robots in Lisbon. The company was founded "
             "in 2019 by Layla Haddad and employs 1,200 people.",
     "published": days_ago(400)},
    {"url": "https://qamar-robotics.example/news/atlas-9", "title": "Qamar Robotics launches the Atlas 9",
     "snippet": "The Atlas 9 lifts 900 kg and ships in January.",
     "text": "# Qamar Robotics launches the Atlas 9\n\nThe Atlas 9 lifts 900 kg and ships in January.",
     "published": days_ago(2)},
    {"url": "https://tech-ledger.example/reviews/atlas-9", "title": "Review: the Atlas 9 warehouse robot",
     "snippet": "We tested the Atlas 9 from Qamar Robotics for a week.",
     "text": "# Review: the Atlas 9 warehouse robot\n\nWe tested the Atlas 9 from Qamar Robotics for a week. "
             + "It is quiet. " * 600,
     "published": days_ago(20)},
]
RECENCY_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366, "d": 1, "w": 7, "m": 31, "y": 366}


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def matching(query: str, include=None, exclude=None, within_days: Optional[int] = None) -> list[dict]:
    words = [w for w in query.lower().split() if len(w) > 2]
    found = []
    for page in PAGES:
        held = (page["title"] + " " + page["text"]).lower()
        if words and not any(w in held for w in words):
            continue
        if include and host_of(page["url"]) not in include:
            continue
        if exclude and host_of(page["url"]) in exclude:
            continue
        if within_days is not None and page["published"] < days_ago(within_days):
            continue
        found.append(page)
    return found


class Stub:
    HOST = ""
    PREFIX = ""

    def __init__(self):
        self.requests: list[dict[str, Any]] = []
        self.exhausted = 0
        self.retry_after = "30"
        self.out_of_credits = False
        self.refusing: Optional[tuple[int, dict]] = None
        self._server: Optional[ThreadingHTTPServer] = None
        self.base = ""

    # -- what a provider overrides ---------------------------------------------------------------------------------
    def key_of(self, headers) -> str:
        value = headers.get("Authorization") or ""
        return value[7:] if value.startswith("Bearer ") else ""

    def unauthorized(self) -> tuple[int, dict]:
        raise NotImplementedError

    def busy(self) -> tuple[int, dict]:
        raise NotImplementedError

    def no_credits(self) -> tuple[int, dict]:
        raise NotImplementedError

    def answer(self, method: str, path: str, body: dict) -> tuple[int, dict]:
        raise NotImplementedError

    # -- the server ------------------------------------------------------------------------------------------------
    def start(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status: int, body: dict, headers: Optional[dict] = None):
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            def handle_one(self, method: str):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError:
                    body = None
                path = self.path.split("?", 1)[0]
                key = stub.key_of(self.headers)
                stub.requests.append({"method": method, "path": path, "body": body, "key": key})
                if not path.startswith(stub.PREFIX + "/"):
                    return self.reply(404, {"error": "no such path"})
                path = path[len(stub.PREFIX):]
                if key != KEY:
                    return self.reply(*stub.unauthorized())
                if stub.exhausted > 0:
                    stub.exhausted -= 1
                    return self.reply(*stub.busy(), headers={"Retry-After": stub.retry_after})
                if stub.out_of_credits:
                    return self.reply(*stub.no_credits())
                if stub.refusing:
                    return self.reply(*stub.refusing)
                if not isinstance(body, dict):
                    return self.reply(400, {"error": "The body is not a JSON object."})
                self.reply(*stub.answer(method, path, body))

            def do_POST(self):  # noqa: N802
                self.handle_one("POST")

            def do_GET(self):  # noqa: N802
                self.handle_one("GET")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.base = stands_for(self.HOST, self._server) + self.PREFIX
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def secret(self, api_key: str = KEY) -> dict[str, str]:
        return {"api_key": api_key, "api_base_url": self.base}

    def sent(self, path: str) -> list[dict]:
        """The bodies of the requests that reached ``path``, oldest first."""
        return [r["body"] for r in self.requests if r["path"] == self.PREFIX + path]


# -- Tavily ----------------------------------------------------------------------------------------------------------

class TavilyStub(Stub):
    HOST = "api.tavily.com"
    SEARCH = {"query", "search_depth", "chunks_per_source", "max_results", "topic", "time_range", "start_date",
              "end_date", "include_published_date", "filter_by_published_date", "max_age_hours", "include_answer",
              "include_raw_content", "include_images", "include_image_descriptions", "include_favicon",
              "include_domains", "exclude_domains", "include_domains_mode", "country", "language",
              "filter_by_language", "auto_parameters", "exact_match", "include_usage", "safe_search"}
    MAP = {"url", "instructions", "max_depth", "max_breadth", "limit", "select_paths", "select_domains",
           "exclude_paths", "exclude_domains", "allow_external", "timeout", "include_usage"}
    CRAWL = MAP | {"chunks_per_source", "include_images", "extract_depth", "format", "include_favicon"}

    @staticmethod
    def said(status: int, words: str) -> tuple[int, dict]:
        return status, {"detail": {"error": words}}

    def unauthorized(self):
        return self.said(401, "Unauthorized: missing or invalid API key.")

    def busy(self):
        return self.said(429, "Your request has been blocked due to excessive requests.")

    def no_credits(self):
        return self.said(432, "This request exceeds your plan's set usage limit.")

    @staticmethod
    def unknown(fields: set[str]) -> tuple[int, dict]:
        return 422, {"detail": [{"type": "extra_forbidden", "loc": ["body", name], "msg": "Extra inputs are not "
                                 "permitted", "input": None} for name in sorted(fields)]}

    def answer(self, method, path, body):
        if method != "POST":
            return self.said(405, "Method not allowed")
        if path == "/search":
            if set(body) - self.SEARCH:
                return self.unknown(set(body) - self.SEARCH)
            if not isinstance(body.get("query"), str) or not body["query"]:
                return 422, {"detail": [{"type": "missing", "loc": ["body", "query"], "msg": "Field required"}]}
            most = body.get("max_results", 10)
            if not isinstance(most, int) or not 0 <= most <= 20:
                return 422, {"detail": [{"type": "less_than_equal", "loc": ["body", "max_results"],
                                         "msg": "Input should be less than or equal to 20"}]}
            if body.get("time_range") not in (None, "day", "week", "month", "year", "d", "w", "m", "y"):
                return self.said(400, "Invalid time range.")
            if body.get("include_raw_content") not in (None, False, True, "markdown", "text"):
                return self.said(400, "Invalid include_raw_content.")
            within = RECENCY_DAYS.get(body.get("time_range"))
            found = matching(body["query"], body.get("include_domains"), body.get("exclude_domains"), within)
            results = []
            for score, page in enumerate(found[:most]):
                result = {"title": page["title"], "url": page["url"], "content": page["snippet"],
                          "score": round(0.9 - score / 10, 2)}
                if body.get("include_raw_content"):
                    result["raw_content"] = page["text"]
                if body.get("include_published_date") or body.get("topic") == "news":
                    result["published_date"] = page["published"]
                results.append(result)
            answered = {"query": body["query"], "results": results, "response_time": 0.42, "request_id": "tvly-req-1"}
            if body.get("include_answer"):
                answered["answer"] = found[0]["snippet"] if found else ""
            return 200, answered
        if path in ("/map", "/crawl"):
            allowed = self.MAP if path == "/map" else self.CRAWL
            if set(body) - allowed:
                return self.unknown(set(body) - allowed)
            if not body.get("url"):
                return self.said(400, "[400] No starting url provided")
            host = host_of(body["url"])
            found = [p for p in PAGES if host_of(p["url"]) == host][:body.get("limit", 50)]
            if path == "/map":
                return 200, {"base_url": host, "results": [p["url"] for p in found], "response_time": 1.1,
                             "request_id": "tvly-req-2"}
            return 200, {"base_url": host, "results": [{"url": p["url"], "raw_content": p["text"]} for p in found],
                         "response_time": 2.2, "request_id": "tvly-req-3"}
        return self.said(404, "Not found")


# -- Exa -------------------------------------------------------------------------------------------------------------

class ExaStub(Stub):
    HOST = "api.exa.ai"
    SEARCH = {"query", "type", "numResults", "contents", "includeDomains", "excludeDomains", "startPublishedDate",
              "endPublishedDate", "userLocation", "outputSchema", "systemPrompt", "moderation", "objective",
              "userIdentifier", "compliance", "additionalQueries", "stream", "category"}
    CONTENTS = {"highlights", "text", "summary", "maxAgeHours", "livecrawl", "livecrawlTimeout", "subpages",
                "subpageTarget", "extras", "snapshotAsOf"}
    ANSWER = {"query", "stream", "text", "model", "systemPrompt", "userLocation", "outputSchema", "userIdentifier"}

    def key_of(self, headers) -> str:
        return headers.get("x-api-key") or super().key_of(headers)

    @staticmethod
    def said(status: int, words: str, tag: str) -> tuple[int, dict]:
        return status, {"requestId": "exa-req-1", "error": words, "tag": tag}

    def unauthorized(self):
        return self.said(401, "Invalid API key", "INVALID_API_KEY")

    def busy(self):
        return self.said(429, "Rate limit exceeded", "RATE_LIMIT_EXCEEDED")

    def no_credits(self):
        return self.said(402, "You have run out of credits", "NO_MORE_CREDITS")

    def answer(self, method, path, body):
        if method != "POST":
            return self.said(405, "Method not allowed", "METHOD_NOT_ALLOWED")
        if path == "/search":
            contents = body.get("contents") or {}
            if set(body) - self.SEARCH or not isinstance(contents, dict) or set(contents) - self.CONTENTS:
                return self.said(400, "Unrecognized request body field", "INVALID_REQUEST_BODY")
            if not isinstance(body.get("query"), str) or not body["query"]:
                return self.said(400, "query is required", "INVALID_REQUEST_BODY")
            most = body.get("numResults", 10)
            if not isinstance(most, int) or not 1 <= most <= 100:
                return self.said(400, "numResults must be between 1 and 100", "INVALID_REQUEST_BODY")
            since = body.get("startPublishedDate")
            found = [p for p in matching(body["query"], body.get("includeDomains"), body.get("excludeDomains"))
                     if not since or p["published"] >= since]
            results = []
            for number, page in enumerate(found[:most]):
                result = {"id": page["url"], "title": page["title"], "url": page["url"],
                          "publishedDate": page["published"], "author": None}
                if contents.get("highlights"):
                    result["highlights"] = [page["snippet"]]
                text = contents.get("text")
                if text:
                    most_chars = text.get("maxCharacters") if isinstance(text, dict) else None
                    result["text"] = page["text"][:most_chars] if most_chars else page["text"]
                results.append(result)
            return 200, {"requestId": "exa-req-2", "results": results, "searchTime": 312.5,
                         "costDollars": {"total": 0.007}}
        if path == "/answer":
            if set(body) - self.ANSWER:
                return self.said(400, "Unrecognized request body field", "INVALID_REQUEST_BODY")
            if not isinstance(body.get("query"), str) or not body["query"]:
                return self.said(400, "query is required", "INVALID_REQUEST_BODY")
            found = matching(body["query"])
            cited = [{"id": p["url"], "title": p["title"], "url": p["url"], "author": None,
                      "publishedDate": p["published"][:10]} for p in found[:3]]
            schema = body.get("outputSchema")
            if schema:
                if not isinstance(schema, dict) or schema.get("type") != "object":
                    return self.said(400, "outputSchema must be an object schema", "INVALID_REQUEST_BODY")
                # The answer as an object matching the schema: what the pages state, for the fields this stub knows.
                known = {"founded": 2019, "city": "Lisbon", "founder": "Layla Haddad", "employees": 1200}
                answered: Any = {name: known.get(name) for name in (schema.get("properties") or {})}
            else:
                answered = found[0]["snippet"] if found else "I could not find an answer."
            return 200, {"requestId": "exa-req-3", "answer": answered, "citations": cited,
                         "costDollars": {"total": 0.005}}
        return self.said(404, "Not found", "NOT_FOUND")


# -- Firecrawl -------------------------------------------------------------------------------------------------------

class FirecrawlStub(Stub):
    HOST = "api.firecrawl.dev"
    PREFIX = "/v2"
    SEARCH = {"query", "limit", "sources", "domainTools", "toolDetail", "categories", "includeDomains",
              "excludeDomains", "tbs", "location", "country", "safe", "timeout", "ignoreInvalidURLs", "highlights",
              "enterprise", "scrapeOptions", "threatProtection"}
    SCRAPE = {"url", "formats", "onlyMainContent", "onlyCleanContent", "includeTags", "excludeTags", "waitFor",
              "maxAge", "minAge", "timeout", "checkPromptInjection", "parsers", "actions", "mobile", "location",
              "headers", "zeroDataRetention", "proxy", "blockAds", "storeInCache", "removeBase64Images"}
    MAP = {"url", "search", "sitemap", "includeSubdomains", "ignoreQueryParameters", "ignoreCache", "limit",
           "timeout", "location"}
    CRAWL = {"url", "limit", "maxDiscoveryDepth", "includePaths", "excludePaths", "regexOnFullURL",
             "crawlEntireDomain", "allowExternalLinks", "allowSubdomains", "delay", "sitemap",
             "deduplicateSimilarURLs", "ignoreQueryParameters", "scrapeOptions", "webhook", "maxConcurrency"}
    FORMATS = {"markdown", "summary", "html", "rawHtml", "rawBase64", "links", "images", "attributes", "screenshot",
               "json", "changeTracking", "branding", "product"}

    def __init__(self):
        super().__init__()
        #: What a scrape of an address answers: {url: {"markdown", "title", "json"}}; the indexed pages by default.
        self.scrapes: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        #: How many checks of a new crawl answer "scraping" before it is "completed".
        self.pending = 1

    @staticmethod
    def said(status: int, words: str, code: str = "") -> tuple[int, dict]:
        return status, {"success": False, "error": words, **({"code": code} if code else {})}

    def unauthorized(self):
        return self.said(401, "Unauthorized: Invalid token")

    def busy(self):
        return 429, {"error": "Rate limit exceeded. Consumed (req/min): 11, Remaining (req/min): 0."}

    def no_credits(self):
        return self.said(402, "Insufficient credits to perform this request.", "insufficient_credits")

    def formats_refused(self, formats) -> Optional[tuple[int, dict]]:
        if not isinstance(formats, list) or not formats:
            return self.said(400, "formats must be a non-empty array", "BAD_REQUEST")
        for one in formats:
            if not isinstance(one, dict) or one.get("type") not in self.FORMATS:
                return self.said(400, "Each format is an object with a type", "BAD_REQUEST")
            if one["type"] == "json" and not (one.get("schema") or one.get("prompt")):
                return self.said(400, "The json format needs a schema or a prompt", "BAD_REQUEST")
            if one["type"] == "json" and set(one) - {"type", "schema", "prompt", "checkPromptInjection"}:
                return self.said(400, "Unrecognized key in the json format", "BAD_REQUEST")
        return None

    def page(self, url: str) -> Optional[dict[str, Any]]:
        if url in self.scrapes:
            return self.scrapes[url]
        found = next((p for p in PAGES if p["url"] == url), None)
        return {"markdown": found["text"], "title": found["title"]} if found else None

    def answer(self, method, path, body):
        if method == "GET" and path.startswith("/crawl/"):
            job = self.jobs.get(path[len("/crawl/"):])
            if job is None:
                return self.said(404, "Job not found", "NOT_FOUND")
            if job["checks_left"] > 0:
                job["checks_left"] -= 1
                return 200, {"status": "scraping", "total": len(job["pages"]), "completed": 1, "creditsUsed": 1,
                             "expiresAt": days_ago(-1), "next": None, "data": []}
            return 200, {"status": "completed", "total": len(job["pages"]), "completed": len(job["pages"]),
                         "creditsUsed": len(job["pages"]), "expiresAt": days_ago(-1), "next": None,
                         "data": [{"markdown": p["text"], "metadata": {"title": p["title"], "sourceURL": p["url"],
                                                                      "url": p["url"], "statusCode": 200}}
                                  for p in job["pages"]]}
        if method != "POST":
            return self.said(405, "Method not allowed")
        if path == "/search":
            if set(body) - self.SEARCH:
                return self.said(400, f"Unrecognized key(s) in object: {sorted(set(body) - self.SEARCH)}", "BAD_REQUEST")
            query = body.get("query")
            if not isinstance(query, str) or not query or len(query) > 500:
                return self.said(400, "query is required, at most 500 characters", "BAD_REQUEST")
            most = body.get("limit", 10)
            if not isinstance(most, int) or not 1 <= most <= 100:
                return self.said(400, "limit must be between 1 and 100", "BAD_REQUEST")
            if body.get("includeDomains") and body.get("excludeDomains"):
                return self.said(400, "includeDomains and excludeDomains are mutually exclusive", "BAD_REQUEST")
            for source in body.get("sources") or []:
                kind = source.get("type") if isinstance(source, dict) else source
                if kind not in ("web", "images", "news", "alexandria"):
                    return self.said(400, "Unknown source", "BAD_REQUEST")
            options = body.get("scrapeOptions") or {}
            if "formats" in options and self.formats_refused(options["formats"]):
                return self.formats_refused(options["formats"])
            within = None
            if body.get("tbs"):
                if not str(body["tbs"]).startswith("qdr:") or body["tbs"][4:] not in ("h", "d", "w", "m", "y"):
                    return self.said(400, "Invalid tbs", "BAD_REQUEST")
                within = RECENCY_DAYS.get(body["tbs"][4:], 1)
            found = matching(query, body.get("includeDomains"), body.get("excludeDomains"), within)
            web = []
            for position, page in enumerate(found[:most], 1):
                result = {"url": page["url"], "title": page["title"], "description": page["snippet"],
                          "position": position}
                if options.get("formats"):
                    result["markdown"] = page["text"]
                    result["metadata"] = {"title": page["title"], "sourceURL": page["url"], "url": page["url"],
                                          "statusCode": 200}
                web.append(result)
            return 200, {"success": True, "data": {"web": web}, "id": "fc-search-1", "creditsUsed": len(web)}
        if path == "/scrape":
            if set(body) - self.SCRAPE:
                return self.said(400, f"Unrecognized key(s) in object: {sorted(set(body) - self.SCRAPE)}", "BAD_REQUEST")
            if not body.get("url"):
                return self.said(400, "url is required", "BAD_REQUEST")
            refused = self.formats_refused(body.get("formats", [{"type": "markdown"}]))
            if refused:
                return refused
            page = self.page(body["url"])
            if page is None:
                return self.said(404, "The page could not be found", "SCRAPE_NOT_FOUND")
            kinds = {one["type"] for one in body.get("formats", [{"type": "markdown"}])}
            data: dict[str, Any] = {"metadata": {"title": page.get("title", ""), "sourceURL": body["url"],
                                                 "url": body["url"], "statusCode": 200}}
            if "markdown" in kinds:
                data["markdown"] = page.get("markdown", "")
            if "json" in kinds:
                data["json"] = page.get("json", {})
            return 200, {"success": True, "data": data}
        if path == "/map":
            if set(body) - self.MAP:
                return self.said(400, f"Unrecognized key(s) in object: {sorted(set(body) - self.MAP)}", "BAD_REQUEST")
            if not body.get("url"):
                return self.said(400, "url is required", "BAD_REQUEST")
            host, wanted = host_of(body["url"]), str(body.get("search") or "").lower()
            links = [{"url": p["url"], "title": p["title"], "description": p["snippet"]} for p in PAGES
                     if host_of(p["url"]) == host and (not wanted or wanted in p["url"].lower())]
            return 200, {"success": True, "links": links[:body.get("limit", 5000)]}
        if path == "/crawl":
            if set(body) - self.CRAWL:
                return self.said(400, f"Unrecognized key(s) in object: {sorted(set(body) - self.CRAWL)}", "BAD_REQUEST")
            if not body.get("url"):
                return self.said(400, "url is required", "BAD_REQUEST")
            options = body.get("scrapeOptions") or {}
            if "formats" in options and self.formats_refused(options["formats"]):
                return self.formats_refused(options["formats"])
            host = host_of(body["url"])
            job = f"job-{len(self.jobs) + 1}"
            self.jobs[job] = {"pages": [p for p in PAGES if host_of(p["url"]) == host][:body.get("limit", 10000)],
                              "checks_left": self.pending}
            return 200, {"success": True, "id": job, "url": f"{self.base}/crawl/{job}"}
        return self.said(404, "Not found")
