"""The Web Tools agent with no key at all: its search through Exa's hosted MCP server, and its lookups in five
open sources, each against a loopback stand-in (tests/keyless_stubs.py)."""

import json

import pytest

from tests.harness import Chat, Records, run
from tests.keyless_stubs import McpStub, OpenStub
from tests.search_stubs import PAGES, TavilyStub
from tests.web_stub import web  # noqa: F401

AGENT = "web_tools"


@pytest.fixture
def free(monkeypatch):
    mcp, sources = McpStub().start(), OpenStub().start()
    # Where the stand-ins are: read by the agent's program, which starts at a test's first call.
    monkeypatch.setenv("WEB_TOOLS_TEST_BASES", json.dumps({"exa_mcp": mcp.url, **sources.bases}))
    yield mcp, sources
    mcp.stop()
    sources.stop()


def invoke(agents, ex, name, inputs=None):
    return run(ex.invoke(agents[AGENT], f"web_{name}", inputs or {}, chat_level=0))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found):
    result, status = found
    assert status == "error", result
    return result


class TestSearchWithNoKey:
    def test_with_no_key_kept_search_uses_the_free_one_and_says_so(self, agents, free):
        mcp, _ = free
        result = ok(invoke(agents, Chat(Records()), "search", {"query": "Atlas 9", "max_results": 2}))
        assert result["provider"] == "free" and result["count"] == 2 and "takes no key" in result["note"]
        assert result["results"][0] == {"title": "Qamar Robotics launches the Atlas 9",
                                        "url": "https://qamar-robotics.example/news/atlas-9",
                                        "snippet": "The Atlas 9 lifts 900 kg and ships in January. It was widely reported.",
                                        "published": PAGES[1]["published"]}
        # Spoken to as MCP asks: the handshake, the word that it is done, then the tool, with only what it takes.
        assert mcp.methods == ["initialize", "notifications/initialized", "tools/call"]
        assert mcp.calls == [{"name": "web_search_exa", "arguments": {"query": "Atlas 9", "numResults": 2}}]

    def test_filters_it_does_not_have_are_applied_here_and_said(self, agents, free):
        mcp, _ = free
        result = ok(invoke(agents, Chat(Records()), "search", {
            "query": "Atlas 9", "provider": "free", "recency": "week", "exclude_domains": ["tech-ledger.example"]}))
        assert [r["url"] for r in result["results"]] == ["https://qamar-robotics.example/news/atlas-9"]
        assert "applied here" in result["note"] and mcp.calls[0]["arguments"]["numResults"] == 15
        kept = ok(invoke(agents, Chat(Records()), "search", {
            "query": "Atlas 9", "provider": "free", "include_domains": ["https://www.tech-ledger.example/reviews"]}))
        assert [r["url"] for r in kept["results"]] == ["https://tech-ledger.example/reviews/atlas-9"]

    def test_a_spent_allowance_is_rate_and_says_what_to_do(self, agents, free):
        mcp, _ = free
        mcp.used_up = True
        result = failed(invoke(agents, Chat(Records()), "search", {"query": "Atlas 9"}))
        assert result["kind"] == "rate" and "free allowance" in result["error"] and "web_connect" in result["error"]

    def test_a_key_is_used_first_and_the_free_search_when_it_fails(self, agents, free):
        mcp, _ = free
        tavily = TavilyStub().start()
        try:
            ex = Chat(Records(secrets={"tavily": tavily.secret()}))
            assert ok(invoke(agents, ex, "search", {"query": "Atlas 9"}))["provider"] == "tavily"
            assert mcp.calls == []
            tavily.out_of_credits = True
            fallen = ok(invoke(agents, ex, "search", {"query": "Atlas 9"}))
            assert fallen["provider"] == "free" and [t["kind"] for t in fallen["tried"]] == ["quota"]
            # A provider named is never swapped, not even for the free one.
            named = failed(invoke(agents, ex, "search", {"query": "Atlas 9", "provider": "tavily"}))
            assert named["kind"] == "quota"
        finally:
            tavily.stop()

    def test_page_text_is_read_by_the_agent_itself(self, agents, free, web, monkeypatch):
        mcp, _ = free
        page = web.page("/atlas", "<html><head><title>Atlas 9</title></head><body><main><h1>Atlas 9</h1>"
                                  + "<p>The Atlas 9 lifts 900 kg.</p>" * 40 + "</main></body></html>")
        monkeypatch.setattr(mcp, "text_for", lambda query, count: f"Title: Atlas 9\nURL: {page}\nPublished: N/A\n"
                                                                  f"Author: N/A\nText: The Atlas 9 lifts 900 kg.")
        result = ok(invoke(agents, Chat(Records()), "search", {"query": "Atlas 9", "with_content": True,
                                                              "content_chars": 500}))
        found = result["results"][0]
        assert found["snippet"] == "The Atlas 9 lifts 900 kg." and "published" not in found
        assert found["content"].startswith("# Atlas 9") and len(found["content"]) == 500
        assert found["content_truncated"] is True

    def test_status_says_search_is_ready_without_a_key(self, agents, free):
        result = ok(invoke(agents, Chat(Records()), "status"))
        ready = {f["function"]: (f["ready"], f["with"]) for f in result["functions"]}
        assert ready["web_search"] == (True, ["free"]) and ready["web_lookup"] == (True, ["open"])
        assert ready["web_answer"] == (False, [])
        assert {"provider": "free", "key_kept": False, "needs_key": False} in result["providers"]


class TestOpenSources:
    def test_wikipedia_in_the_language_asked(self, agents, free):
        _, sources = free
        result = ok(invoke(agents, Chat(Records()), "lookup", {"source": "wikipedia", "query": "warehouse  robot",
                                                              "max_results": 3}))
        assert sources.sent("wikipedia") == [{"action": "query", "list": "search", "srsearch": "warehouse robot",
                                              "srlimit": "3", "format": "json", "utf8": "1"}]
        assert result["results"] == [{"title": "Warehouse robot", "url": "https://en.wikipedia.org/wiki/Warehouse_robot",
                                      "snippet": "A warehouse robot moves pallets & parcels.", "published": "2026-10-02"}]
        assert sources.requests[0]["user_agent"].startswith("KD-WebTools/")
        wrong = failed(invoke(agents, Chat(Records()), "lookup", {"source": "wikipedia", "query": "robot",
                                                                 "language": "en/../x"}))
        assert wrong["kind"] == "invalid"

    def test_github_repositories_with_stars_and_language(self, agents, free):
        _, sources = free
        result = ok(invoke(agents, Chat(Records()), "lookup", {"source": "github", "query": "atlas robot"}))
        assert sources.sent("github") == [{"q": "atlas robot", "per_page": "5"}]
        assert result["results"] == [{"title": "qamar-robotics/atlas", "url": "https://github.com/qamar-robotics/atlas",
                                      "snippet": "12,345 stars · Rust — Firmware for the Atlas robots",
                                      "published": "2026-11-20"}]

    def test_hacker_news_stories_and_a_story_with_no_link_of_its_own(self, agents, free):
        result = ok(invoke(agents, Chat(Records()), "lookup", {"source": "hackernews", "query": "warehouse robot"}))
        show, ask = result["results"]
        assert show["url"] == "https://qamar-robotics.example/news/atlas-9"
        assert show["snippet"] == "311 points · 87 comments · discussion: https://news.ycombinator.com/item?id=4242"
        assert ask["url"] == "https://news.ycombinator.com/item?id=4243" and ask["snippet"] == "12 points · 5 comments"

    def test_stack_overflow_titles_are_read_as_text(self, agents, free):
        result = ok(invoke(agents, Chat(Records()), "lookup", {"source": "stackoverflow", "query": "robot arm drift"}))
        found = result["results"][0]
        assert found["title"] == 'How do I stop a robot\'s arm "drifting"?'
        assert found["snippet"] == "answered · 3 answers · score 14 · robotics, pid" and found["published"] == "2026-11-18"

    def test_arxiv_papers_from_its_feed(self, agents, free):
        _, sources = free
        result = ok(invoke(agents, Chat(Records()), "lookup", {"source": "arxiv", "query": "warehouse robot grasp"}))
        assert sources.sent("arxiv") == [{"search_query": "all:warehouse robot grasp", "start": "0", "max_results": "5"}]
        assert result["results"] == [{"title": "Grasp Planning for Warehouse Robots",
                                      "url": "http://arxiv.org/abs/2611.01234v1", "published": "2026-11-03",
                                      "snippet": "Layla Haddad, Omar Saleh — We study how a warehouse robot picks "
                                                 "mixed parcels & pallets."}]

    def test_a_source_that_says_to_wait_is_rate(self, agents, free):
        _, sources = free
        sources.limited = {"github", "wikipedia"}
        for name in ("github", "wikipedia"):
            result = failed(invoke(agents, Chat(Records()), "lookup", {"source": name, "query": "robot"}))
            assert result["kind"] == "rate", result
