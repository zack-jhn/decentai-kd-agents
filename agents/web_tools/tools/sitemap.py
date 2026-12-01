"""A site's addresses, found by this agent itself, with no key: what the site publishes for exactly this.

In order: the sitemaps ``robots.txt`` names, then ``/sitemap.xml``; a sitemap that lists other sitemaps is followed
one level, a few of them; and where a site publishes none, the links on the page given that stay on its host.

**An address with a path names a part of a site, and the answer stays inside it.** Asked for
``https://example.com/docs/guide/``, only addresses under ``/docs/guide/`` are returned: a sitemap's entries
elsewhere on the host are left out, and when the sitemap lists nothing under that path the page's own links are
read instead. An address with no path is the whole site.
Every fetch is the same checked fetch as any page's (``fetch.py``): public addresses only, a size cap, a slow
server given up on. A sitemap is read as text for its ``<loc>`` entries and never handed to an XML parser, so
nothing in it can make the parser fetch or expand anything.
"""

from __future__ import annotations

import asyncio
import gzip
import html
import io
import re
import urllib.parse
from typing import Any

from .fetch import FetchError, fetch
from .page_text import UnsupportedContent, read_page
from .reading import USER_AGENT

LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)\s*(?:\]\]>)?\s*</loc>", re.I)
SITEMAP_LINE = re.compile(r"^\s*sitemap\s*:\s*(\S+)", re.I | re.M)
#: How many sitemaps one call reads: those robots.txt names, and those a sitemap of sitemaps lists.
SITEMAPS_MOST = 6
UNPACKED_MOST = 20 * 1024 * 1024
#: How many of a sitemap's addresses are held while the ones under a path are picked out.
LISTED_MOST = 50_000


def origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def same_site(url: str, origin: str) -> bool:
    return urllib.parse.urlsplit(url).netloc.lower() == urllib.parse.urlsplit(origin).netloc.lower()


def scope_of(url: str) -> tuple[str, bool]:
    """The part of its site an address names, as the start of a path ("" for the whole site), and whether the
    address says so plainly. A folder is itself (``/docs/guide/``), and a page with an extension is its folder
    (``/docs/a.html`` is ``/docs/``): both plain. A last segment without either (``/docs``, ``/about``) may be a
    part of the site or a single page: it is tried as a part, and is not plain."""
    path = urllib.parse.urlsplit(url).path
    if path in ("", "/"):
        return "", True
    if path.endswith("/"):
        return path, True
    folder, _, last = path.rpartition("/")
    if "." in last:
        return ("" if not folder else folder + "/"), True
    return path + "/", False


def within(url: str, scope: str) -> bool:
    path = urllib.parse.urlsplit(url).path or "/"
    return not scope or path.startswith(scope) or path == scope.rstrip("/")


async def text_of(url: str) -> str:
    """An address's text, a gzipped sitemap unpacked; "" when it is not there or cannot be read."""
    try:
        fetched = await fetch(url, USER_AGENT)
    except FetchError:
        return ""
    body = fetched.body
    if body[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as packed:
                body = packed.read(UNPACKED_MOST + 1)
        except (OSError, EOFError):
            return ""
        if len(body) > UNPACKED_MOST:
            return ""
    return body.decode("utf-8", "replace")


def locations(text: str) -> list[str]:
    return [html.unescape(found) for found in LOC.findall(text)]


def on_site(address: str, origin: str) -> bool:
    return address.lower().startswith(("http://", "https://")) and same_site(address, origin)


async def listed_by(origin: str) -> list[str]:
    """Every address the site's sitemaps list on its own host, in their order, each once."""
    robots = await text_of(f"{origin}/robots.txt")
    queue = [s for s in SITEMAP_LINE.findall(robots) if same_site(s, origin)] or [f"{origin}/sitemap.xml"]
    found: dict[str, None] = {}
    read = 0
    while queue and read < SITEMAPS_MOST and len(found) < LISTED_MOST:
        sitemap = queue.pop(0)
        read += 1
        text = await text_of(sitemap)
        if not text:
            continue
        if re.search(r"<sitemapindex[\s>]", text, re.I):
            queue += [s for s in locations(text) if same_site(s, origin)]
            continue
        for address in locations(text):
            address = address.strip()
            if address and on_site(address, origin):
                found.setdefault(address)
        await asyncio.sleep(0)
    return list(found)[:LISTED_MOST]


async def linked_from(url: str, origin: str) -> tuple[list[str], dict[str, str], str, Any]:
    """The addresses the page links to on its own host, the words of each link, why the page could not be read
    when it could not, and the page as it was read (so a crawl that starts there need not fetch it again)."""
    try:
        fetched = await fetch(url, USER_AGENT)
        page = await asyncio.to_thread(read_page, fetched)
    except (FetchError, UnsupportedContent) as failed:
        return [], {}, str(failed), None
    found: dict[str, None] = {}
    titles: dict[str, str] = {}
    for link in page.links:
        address = str(link["url"]).strip()
        if address and on_site(address, origin) and address not in found:
            found[address] = None
            if link.get("text"):
                titles[address] = link["text"]
    return list(found), titles, "", (fetched, page)


async def addresses(url: str, limit: int, search: str = "") -> dict[str, Any]:
    """Up to ``limit`` addresses of the part of its site ``url`` names: ``links``, where they came from
    (``source``), whether more were found than returned, the path they are held to (``scope``, "" for the whole
    site), and how many the site's sitemap lists outside it (``elsewhere``)."""
    origin = origin_of(url)
    scope, plain = scope_of(url)
    wanted = search.lower().strip()
    itself = url.rstrip("/")

    def chosen(pool: list[str], held_to: str) -> list[str]:
        return [a for a in pool if within(a, held_to) and (not wanted or wanted in a.lower())]

    def others(pool: list[str]) -> bool:
        return any(a.rstrip("/") != itself for a in pool)

    listed = await listed_by(origin)
    linked: list[str] | None = None
    titles: dict[str, str] = {}
    problem, read = "", None
    found, source = chosen(listed, scope), "sitemap"
    if not others(found) if scope else not found:
        # No sitemap, or none with a matching address under this path: the links the page itself carries.
        linked, titles, problem, read = await linked_from(url, origin)
        found, source = chosen(linked, scope), "page_links"
        if scope and not plain and not others(found):
            # Nothing lies under it: the address is one page of the site, not a part of it, and the site is meant.
            scope = ""
            found, source = chosen(listed, ""), "sitemap"
            if not found:
                found, source = chosen(linked, ""), "page_links"
    result: dict[str, Any] = {
        "links": [{"url": a, **({"title": titles[a]} if source == "page_links" and a in titles else {})}
                  for a in found[:limit]],
        "source": source, "truncated": len(found) > limit, "scope": scope,
        "elsewhere": sum(1 for a in listed if not within(a, scope)) if scope else 0}
    if not found and problem:
        result["problem"] = problem
    if read is not None:
        result["read"] = read
    return result
