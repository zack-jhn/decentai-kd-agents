"""One public page, read by this agent itself and handed on in the form asked: markdown, text, html or json.

The fetch (``fetch.py``) and the reading of a page into text (``page_text.py``) are the Web Reader's own files, the
same bytes: only public addresses, every redirect checked again, a size cap, a browser's choice of charset, and a
page that only a browser can see said to be one. What is added here is the form the text leaves in, and a window
over it (``from``, ``max_chars``) so a long page is read in turns and never cut off unsaid.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any

from .fetch import FetchError, Fetched, fetch
from .page_text import Page, UnsupportedContent, kind_of, read_page

USER_AGENT = "KD-WebTools/0.1 (reads a page a DecentAI user asked for)"
LINKS_SHOWN = 50
#: The most of an address's own JSON handed back parsed; a larger one is read as text, in turns.
JSON_MOST = 200_000
HEADING = re.compile(r"^#{1,6}\s+")


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class NotRead(Exception):
    """A page that could not be read: the error result to answer with."""

    def __init__(self, result: dict[str, Any]):
        super().__init__(str(result.get("error")))
        self.result = result


async def load(url: str) -> tuple[Fetched, Page]:
    """The page fetched and read into text, off the agent's loop; or NotRead with why."""
    try:
        fetched = await fetch(url, USER_AGENT)
    except FetchError as failed:
        raise NotRead(failed.result()) from None
    try:
        page = await asyncio.to_thread(read_page, fetched)
    except UnsupportedContent as unsupported:
        raise NotRead({"error": str(unsupported), "kind": "unsupported", "final_url": fetched.final_url}) from None
    return fetched, page


def plain(markdown: str) -> str:
    """Markdown without its heading marks: the words alone."""
    return "\n".join(HEADING.sub("", line) for line in markdown.split("\n"))


def sections(page: Page) -> list[dict[str, str]]:
    """The page as headed sections, parts under one heading joined."""
    found: list[dict[str, str]] = []
    for part in page.parts:
        heading = HEADING.sub("", part.heading or "")
        if found and found[-1]["heading"] == heading:
            found[-1]["text"] = (found[-1]["text"] + "\n\n" + part.text).strip()
        else:
            found.append({"heading": heading, "text": part.text})
    return found


def own_json(fetched: Fetched, kind: str) -> tuple[Any, int] | None:
    """The address's own JSON, parsed, and its length as text: when it says it is JSON, or is served as plain text
    and is JSON all the same (a raw file often is). None when it is not, or is larger than is handed back parsed."""
    if kind not in ("json", "text") or len(fetched.body) > JSON_MOST:
        return None
    text = fetched.text()
    if kind == "text" and text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        return json.loads(text), len(text)
    except ValueError as wrong:
        if kind == "json":
            raise NotRead({"error": f"{fetched.final_url} says it is JSON but is not: {wrong}",
                           "kind": "invalid"}) from None
        return None


def window(text: str, start: int, most: int) -> dict[str, Any]:
    """``most`` characters of ``text`` from ``start``, with where the next turn begins."""
    total = len(text)
    piece = text[start:start + most]
    out: dict[str, Any] = {"content": piece, "total_chars": total, "from": start,
                           "truncated": start + len(piece) < total}
    if out["truncated"]:
        out["next"] = start + len(piece)
    return out


def shaped(fetched: Fetched, page: Page, form: str, start: int, most: int) -> dict[str, Any]:
    """The page in the form asked. Raises NotRead when the form does not fit what the address holds."""
    kind = kind_of(fetched.content_type, fetched.body)
    out: dict[str, Any] = {"kind": page.kind}
    if form == "html":
        if kind != "html":
            raise NotRead({"error": f"{fetched.final_url} is not an HTML page ({fetched.content_type or kind}): "
                                    f"read it as markdown or text.", "kind": "invalid"})
        out.update(window(fetched.text(), start, most))
    elif form == "json" and (own := own_json(fetched, kind)) is not None:
        out.update({"data": own[0], "total_chars": own[1], "from": 0, "truncated": False})
    elif form == "json":
        # Any other page as an object: its title, its sections within the window, its links.
        held, used, cut = [], 0, False
        for section in sections(page):
            if held and used + len(section["text"]) > most:
                cut = True
                break
            text = section["text"][:most]
            cut = cut or len(text) < len(section["text"])
            held.append({"heading": section["heading"], "text": text})
            used += len(text)
        out["data"] = {"title": page.title, "sections": held}
        out.update({"total_chars": page.characters, "from": 0, "truncated": cut})
    else:
        text = page.markdown()
        out.update(window(plain(text) if form == "text" else text, start, most))
    if not out.get("truncated") and "content" in out and start >= out["total_chars"] > 0:
        raise NotRead({"error": f"The page has {out['total_chars']} characters; there is nothing from {start}.",
                       "kind": "invalid"})
    return out


def notes(fetched: Fetched, page: Page) -> str:
    said = []
    if fetched.truncated:
        said.append(f"Only the first {len(fetched.body):,} bytes of the page were read.")
    if page.needs_browser:
        said.append(page.browser_note)
    if page.unread_from:
        said.append(f"Pages {page.read_from}–{page.read_to} of {page.total_pages} of the PDF were read; the rest "
                    f"were not.")
    if page.unreadable_pages:
        said.append("Some PDF pages have no text layer (scanned) and could not be read.")
    return " ".join(said)
