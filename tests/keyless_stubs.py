"""Loopback stand-ins for what the Web Tools agent searches with no key: Exa's hosted MCP server, and the open
search APIs of Wikipedia, GitHub, Hacker News, Stack Overflow and arXiv. Fictional content throughout.

Each behaves as its published reference says, in the ways that catch a client out:

- **The MCP server** speaks streamable HTTP. A request must accept both ``application/json`` and
  ``text/event-stream`` (406 otherwise). ``initialize`` answers as JSON and hands out a session id; every later
  request must carry it (400 otherwise). ``tools/call`` answers as an **event stream**, so a client that only
  reads JSON fails. ``web_search_exa`` takes ``query`` and ``numResults`` and nothing else, and answers in text,
  one block a result, parted by lines of dashes, as the real server's open source formats it. ``used_up`` makes it
  answer as the real one does when its free allowance is spent.
- **The open sources** refuse a request with no ``User-Agent`` (as Wikipedia and GitHub do), require the
  parameters their APIs require, and answer in their own shapes: MediaWiki's JSON with HTML in snippets, GitHub's
  ``items``, Algolia's ``hits`` (a story with no link of its own has a null ``url``), Stack Exchange's ``items``
  with HTML entities in titles and epoch dates, arXiv's Atom feed. ``limited`` names sources that answer
  "rate limit exceeded".
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from tests.conftest import stands_for
from tests.search_stubs import PAGES, matching


class McpStub:
    def __init__(self):
        self.calls: list[dict[str, Any]] = []
        self.methods: list[str] = []
        self.used_up = False
        self._server: Optional[ThreadingHTTPServer] = None
        self.url = ""

    def text_for(self, query: str, count: int) -> str:
        found = matching(query)[:count]
        if not found:
            return "No search results found. Please try a different query."
        blocks = []
        for page in found:
            blocks.append("\n".join([f"Title: {page['title']}", f"URL: {page['url']}",
                                     f"Published: {page['published']}", "Author: N/A",
                                     f"Highlights:\n{page['snippet']}\nIt was widely reported."]))
        return "\n\n---\n\n".join(blocks)

    def start(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status: int, body: Any = None, headers: Optional[dict] = None, stream: bool = False):
                if stream:
                    raw = ("event: message\ndata: " + json.dumps(body) + "\n\n").encode()
                    kind = "text/event-stream"
                else:
                    raw = json.dumps(body).encode() if body is not None else b""
                    kind = "application/json"
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(raw)))
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):  # noqa: N802
                message = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                method = message.get("method")
                stub.methods.append(method)
                accept = self.headers.get("Accept") or ""
                if "application/json" not in accept or "text/event-stream" not in accept:
                    return self.reply(406, {"error": "Not Acceptable: Client must accept both application/json and "
                                                     "text/event-stream"})
                if method == "initialize":
                    return self.reply(200, {"jsonrpc": "2.0", "id": message["id"], "result": {
                        "protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                        "serverInfo": {"name": "exa-stub", "version": "1"}}}, {"Mcp-Session-Id": "session-1"})
                if self.headers.get("Mcp-Session-Id") != "session-1":
                    return self.reply(400, {"jsonrpc": "2.0", "id": message.get("id"),
                                            "error": {"code": -32000, "message": "Bad Request: no valid session id"}})
                if method == "notifications/initialized":
                    return self.reply(202)
                if method != "tools/call":
                    return self.reply(200, {"jsonrpc": "2.0", "id": message.get("id"),
                                            "error": {"code": -32601, "message": "Method not found"}}, stream=True)
                params = message.get("params") or {}
                arguments = params.get("arguments") or {}
                stub.calls.append({"name": params.get("name"), "arguments": arguments})
                if params.get("name") != "web_search_exa" or set(arguments) - {"query", "numResults"}:
                    return self.reply(200, {"jsonrpc": "2.0", "id": message["id"], "error": {
                        "code": -32602, "message": "Invalid arguments for tool"}}, stream=True)
                if stub.used_up:
                    result = {"content": [{"type": "text", "text": "Search error (429): You've hit Exa's free MCP "
                                                                   "rate limit."}], "isError": True}
                else:
                    text = stub.text_for(str(arguments.get("query")), int(arguments.get("numResults") or 10))
                    result = {"content": [{"type": "text", "text": text}]}
                self.reply(200, {"jsonrpc": "2.0", "id": message["id"], "result": result}, stream=True)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = stands_for("mcp.exa.ai", self._server) + "/mcp"
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>ArXiv Query</title>
  <entry>
    <id>http://arxiv.org/abs/2611.01234v1</id>
    <published>2026-11-03T10:00:00Z</published>
    <title>Grasp Planning for
  Warehouse Robots</title>
    <summary>  We study how a warehouse robot picks mixed parcels &amp; pallets.
  </summary>
    <author><name>Layla Haddad</name></author>
    <author><name>Omar Saleh</name></author>
  </entry>
</feed>"""


class OpenStub:
    """One server that is all five open sources, told apart by path."""

    def __init__(self):
        self.requests: list[dict[str, Any]] = []
        self.limited: set[str] = set()
        self._server: Optional[ThreadingHTTPServer] = None
        self.bases: dict[str, str] = {}

    def answer(self, path: str, query: dict[str, str]) -> tuple[int, Any, str]:
        """(status, body, which source)."""
        if path == "/w/api.php":
            if "wikipedia" in self.limited:
                return 429, {"error": {"code": "ratelimited"}}, "wikipedia"
            if query.get("action") != "query" or query.get("list") != "search" or not query.get("srsearch") \
                    or query.get("format") != "json":
                return 400, {"error": {"code": "badvalue", "info": "Unrecognized value"}}, "wikipedia"
            return 200, {"query": {"search": [{"ns": 0, "title": "Warehouse robot", "pageid": 7,
                                               "snippet": 'A <span class="searchmatch">warehouse</span> robot moves '
                                                          "pallets &amp; parcels.",
                                               "timestamp": "2026-10-02T08:00:00Z"}][:int(query.get("srlimit") or 10)]}}, "wikipedia"
        if path == "/search/repositories":
            if "github" in self.limited:
                return 403, {"message": "API rate limit exceeded for 203.0.113.9."}, "github"
            if not query.get("q"):
                return 422, {"message": "Validation Failed"}, "github"
            return 200, {"total_count": 1, "items": [{"full_name": "qamar-robotics/atlas", "stargazers_count": 12345,
                                                      "html_url": "https://github.com/qamar-robotics/atlas",
                                                      "description": "Firmware for the Atlas robots",
                                                      "language": "Rust", "pushed_at": "2026-11-20T09:00:00Z"}]}, "github"
        if path == "/api/v1/search":
            if not query.get("query"):
                return 400, {"message": "query is required"}, "hackernews"
            return 200, {"hits": [
                {"objectID": "4242", "title": "Show HN: Atlas 9, a warehouse robot", "points": 311, "num_comments": 87,
                 "url": "https://qamar-robotics.example/news/atlas-9", "created_at": "2026-11-27T12:00:00Z"},
                {"objectID": "4243", "title": "Ask HN: Who runs warehouse robots?", "points": 12, "num_comments": 5,
                 "url": None, "created_at": "2026-11-28T12:00:00Z"}][:int(query.get("hitsPerPage") or 20)]}, "hackernews"
        if path == "/2.3/search/advanced":
            if query.get("site") != "stackoverflow" or not query.get("q"):
                return 400, {"error_id": 400, "error_message": "site is required", "error_name": "bad_parameter"}, "stackoverflow"
            return 200, {"items": [{"title": "How do I stop a robot&#39;s arm &quot;drifting&quot;?", "score": 14,
                                    "link": "https://stackoverflow.com/questions/777/robot-arm-drifting",
                                    "is_answered": True, "answer_count": 3, "creation_date": 1795000000,
                                    "tags": ["robotics", "pid"]}], "has_more": False}, "stackoverflow"
        if path == "/api/query":
            if not str(query.get("search_query") or "").startswith("all:"):
                return 400, "bad query", "arxiv"
            return 200, ATOM, "arxiv"
        return 404, {"message": "Not Found"}, ""

    def start(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):  # noqa: N802
                parts = urlsplit(self.path)
                query = {name: values[0] for name, values in parse_qs(parts.query).items()}
                agent = self.headers.get("User-Agent") or ""
                if not agent or agent.startswith("python-requests"):
                    status, body, name = 403, {"message": "Request forbidden: set a User-Agent that says who you are."}, ""
                else:
                    status, body, name = stub.answer(parts.path, query)
                stub.requests.append({"path": parts.path, "query": query, "user_agent": agent, "source": name})
                raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/atom+xml" if isinstance(body, str) else "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        for name, host in (("wikipedia", "en.wikipedia.org"), ("github", "api.github.com"),
                           ("hackernews", "hn.algolia.com"), ("stackoverflow", "api.stackexchange.com"),
                           ("arxiv", "export.arxiv.org")):
            self.bases[name] = stands_for(host, self._server)
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def sent(self, source: str) -> list[dict[str, str]]:
        return [r["query"] for r in self.requests if r["source"] == source]


__all__ = ["McpStub", "OpenStub", "PAGES"]
