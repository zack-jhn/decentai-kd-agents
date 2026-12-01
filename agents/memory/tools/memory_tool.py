"""The memories themselves: saved, found, read, changed, forgotten and exported.

Each memory is one record of the resource ``item``. What is listed and filtered on is plain, in its keys: title,
kind, tags, pinned, the two dates and a fingerprint of the text. The text is in its values, encrypted, and is read
one record at a time, only for the memories a call needs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Any

from standard import ResourceDenied, ToolBase

from .guard import secret_like
from .ranking import asked, plain, score, words

RESOURCE = "item"
KINDS = ("preference", "fact", "decision", "project", "person", "instruction", "other")
TITLE_MOST, TITLE_MADE, TAGS_MOST, TAG_MOST = 120, 80, 10, 40
#: How much of a memory's text a recall and a search return; memory_get returns all of it.
RECALL_TEXT, SEARCH_TEXT = 600, 1000
PINNED_MOST = 20
#: A search reads the text of this many memories at most, the newest; older ones are matched on title and tags.
SEARCH_READS = int(os.environ.get("MEMORY_SEARCH_READS") or 500)
EXPORT_READS = 5000
#: Records read at once: enough to be quick, few enough not to crowd the runtime.
TOGETHER = 8


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tidy(text: Any) -> str:
    """Text as it is kept: its ends trimmed, the line breaks inside it left alone."""
    return str(text or "").replace("\r\n", "\n").strip()


def digest(text: str) -> str:
    """A fingerprint of a text that case and spacing don't change: the same thing said twice has the same one."""
    return hashlib.sha256(" ".join(plain(text).split()).encode()).hexdigest()[:32]


def titled(text: str) -> str:
    """A title from a text's first line, cut at a word."""
    line = " ".join(text.split("\n", 1)[0].split()) or " ".join(text.split())
    if len(line) <= TITLE_MADE:
        return line.rstrip(".") or line
    cut = line[:TITLE_MADE].rsplit(" ", 1)[0] or line[:TITLE_MADE]
    return cut.rstrip(" ,;:.") + "…"


def tagged(tags: Any) -> list[str]:
    """Tags as they are kept: lowercase, no '#', spaces inside one made hyphens, each once."""
    found: list[str] = []
    for tag in tags or []:
        tag = "-".join(plain(tag).lstrip("#").split())[:TAG_MOST].strip("-")
        if tag and tag not in found:
            found.append(tag)
    return found[:TAGS_MOST]


def shown(record: dict[str, Any], text: str | None = None, most: int = 0) -> dict[str, Any]:
    """One memory as a result gives it; its text too when it was read, cut at ``most`` when that is given."""
    fields = record.get("fields") or {}
    kind = str(fields.get("kind") or "other")
    item: dict[str, Any] = {"ref": str(record["ref"]), "kind": kind if kind in KINDS else "other",
                            "title": str(fields.get("title") or "").strip() or "(untitled)",
                            "tags": str(fields.get("tags") or "").split(), "pinned": fields.get("pinned") == "yes"}
    for name in ("created_at", "updated_at"):
        if fields.get(name):
            item[name] = str(fields[name])
    if text is not None:
        if most and len(text) > most:
            item["text"], item["truncated"] = text[:most].rstrip() + "…", True
        else:
            item["text"] = text
    return item


def newest_first(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """By when each was last written, the newest first; those written in the same second, the later made first.
    A record made by hand has no dates, and comes after those that have."""
    order = {record["ref"]: place for place, record in enumerate(records)}

    def when(record: dict[str, Any]) -> tuple[str, int]:
        fields = record.get("fields") or {}
        return str(fields.get("updated_at") or fields.get("created_at") or ""), order[record["ref"]]

    return sorted(records, key=when, reverse=True)


def has_tag(record: dict[str, Any], tag: str) -> bool:
    return tag in str((record.get("fields") or {}).get("tags") or "").split()


class MemoryTool(ToolBase):
    id = "memory"

    # -- reading ---------------------------------------------------------------------------------------------------

    @staticmethod
    async def texts(call, records: list[dict[str, Any]]) -> dict[str, str]:
        """The text of each of these memories, by ref. One deleted since it was listed is simply not there."""
        gate, found = asyncio.Semaphore(TOGETHER), {}

        async def read(record: dict[str, Any]) -> None:
            async with gate:
                try:
                    whole = await call.records.read(RESOURCE, record["ref"])
                except ResourceDenied as refused:
                    if refused.code != "not_found":
                        raise
                    return
            found[record["ref"]] = tidy((whole.get("fields") or {}).get("text"))

        await asyncio.gather(*(read(record) for record in records))
        return found

    @staticmethod
    async def one(call, ref: str) -> dict[str, Any] | None:
        try:
            return await call.records.read(RESOURCE, ref)
        except ResourceDenied as refused:
            if refused.code not in ("not_found", "invalid"):
                raise
            return None

    @staticmethod
    def missing(ref: str) -> tuple[dict[str, Any], str]:
        return {"error": f"There is no memory '{ref}'. memory_search or memory_list gives the refs of those kept.",
                "kind": "not_found"}, "error"

    async def recall(self, call):
        limit = int(call.inputs.get("limit") or 10)
        records = newest_first(await call.records.list(RESOURCE))
        pinned = [r for r in records if (r.get("fields") or {}).get("pinned") == "yes"]
        recent = [r for r in records if (r.get("fields") or {}).get("pinned") != "yes"][:limit]
        text = await self.texts(call, pinned[:PINNED_MOST] + recent)
        kinds: dict[str, int] = {}
        for record in records:
            kind = shown(record)["kind"]
            kinds[kind] = kinds.get(kind, 0) + 1
        result = {"total": len(records),
                  "pinned": [shown(r, text[r["ref"]], RECALL_TEXT) for r in pinned[:PINNED_MOST] if r["ref"] in text],
                  "recent": [shown(r, text[r["ref"]], RECALL_TEXT) for r in recent if r["ref"] in text],
                  "kinds": dict(sorted(kinds.items()))}
        if len(pinned) > PINNED_MOST:
            result["pinned_not_shown"] = len(pinned) - PINNED_MOST
        return result, "success"

    async def search(self, call):
        given = call.inputs
        query, phrase = asked(str(given["query"])), " ".join(words(str(given["query"])))
        if not query:
            return {"error": "The query holds no word to search for.", "kind": "invalid"}, "error"
        limit = int(given.get("limit") or 8)
        records = newest_first(await call.records.list(RESOURCE, {"kind": given["kind"]} if given.get("kind") else None))
        if given.get("tag"):
            wanted = (tagged([given["tag"]]) or [""])[0]
            records = [r for r in records if has_tag(r, wanted)]
        read, unread = records[:SEARCH_READS], records[SEARCH_READS:]
        text = await self.texts(call, read)
        ranked = []
        for place, record in enumerate(records):
            if place < len(read) and record["ref"] not in text:
                continue  # deleted while this search ran
            item = shown(record)
            points, matched = score(query, phrase, item["title"], item["tags"], text.get(record["ref"], ""))
            if points:
                ranked.append((-points, not item["pinned"], place, record, matched))
        ranked.sort(key=lambda row: row[:3])
        results = []
        for points, _, _, record, matched in ranked[:limit]:
            item = shown(record, text.get(record["ref"]), SEARCH_TEXT)
            results.append({**item, "score": -points, "matched": matched})
        result = {"query": str(given["query"]), "results": results, "count": len(ranked), "considered": len(records)}
        if unread:
            result["text_not_searched"] = len(unread)
            result["note"] = (f"The text of the {len(read)} newest memories was searched; the {len(unread)} older "
                              f"ones were matched on title and tags alone.")
        elif not ranked:
            result["note"] = ("Nothing remembered shares a word with this." if records
                              else "Nothing is remembered yet." if not given.get("kind") and not given.get("tag")
                              else "No memory is of that kind or has that tag.")
        return result, "success"

    async def get(self, call):
        ref = str(call.inputs["ref"])
        record = await self.one(call, ref)
        if record is None:
            return self.missing(ref)
        return shown(record, tidy((record.get("fields") or {}).get("text"))), "success"

    async def list(self, call):
        given = call.inputs
        filters = {**({"kind": given["kind"]} if given.get("kind") else {}),
                   **({"pinned": "yes"} if given.get("pinned") is True else {})}
        records = newest_first(await call.records.list(RESOURCE, filters or None))
        if given.get("pinned") is False:
            records = [r for r in records if (r.get("fields") or {}).get("pinned") != "yes"]
        if given.get("tag"):
            wanted = (tagged([given["tag"]]) or [""])[0]
            records = [r for r in records if has_tag(r, wanted)]
        offset, limit = int(given.get("offset") or 0), int(given.get("limit") or 50)
        page = records[offset:offset + limit]
        result = {"items": [shown(r) for r in page], "count": len(page), "total": len(records)}
        if offset + limit < len(records):
            result["next_offset"] = offset + limit
        return result, "success"

    # -- writing ---------------------------------------------------------------------------------------------------

    @staticmethod
    def refused(found: str) -> tuple[dict[str, Any], str]:
        return {"error": f"Not saved: this looks like it holds {found}. Memory does not keep passwords, keys, tokens "
                         f"or card numbers. Nothing was written.", "kind": "refused"}, "error"

    async def save(self, call):
        given = call.inputs
        text = tidy(given["text"])
        if not text:
            return {"error": "There is no text to remember.", "kind": "invalid"}, "error"
        title = " ".join(str(given.get("title") or "").split())[:TITLE_MOST] or titled(text)
        tags = tagged(given.get("tags"))
        found = secret_like(text, title, " ".join(str(t) for t in given.get("tags") or []))
        if found:
            return self.refused(found)
        mark = digest(text)
        same = await call.records.list(RESOURCE, {"digest": mark})
        if same:
            # Said before, word for word: the memory kept is the answer, and nothing is written.
            return {**{k: v for k, v in shown(same[0]).items() if k in ("ref", "kind", "title", "tags", "pinned")},
                    "created": False, "note": "This is already remembered, word for word: nothing new was saved."}, \
                "success"
        kind = str(given.get("kind") or "fact")
        pinned = given.get("pinned") is True
        at = now()
        fields = {"title": title, "kind": kind, "pinned": "yes" if pinned else "no", "created_at": at,
                  "updated_at": at, "digest": mark, "text": text, **({"tags": " ".join(tags)} if tags else {})}
        ref = await call.records.create(RESOURCE, fields)
        return {"ref": ref, "created": True, "kind": kind, "title": title, "tags": tags, "pinned": pinned}, "success"

    async def update(self, call):
        given = call.inputs
        ref = str(given["ref"])
        record = await self.one(call, ref)
        if record is None:
            return self.missing(ref)
        kept = record.get("fields") or {}
        fields: dict[str, Any] = {}
        if given.get("text") is not None:
            text = tidy(given["text"])
            if not text:
                return {"error": "A memory's text can't be emptied: memory_forget deletes it.", "kind": "invalid"}, \
                    "error"
            if text != tidy(kept.get("text")):
                fields.update(text=text, digest=digest(text))
        if given.get("title") is not None:
            title = " ".join(str(given["title"]).split())[:TITLE_MOST]
            if title and title != str(kept.get("title") or ""):
                fields["title"] = title
        if given.get("kind") is not None and given["kind"] != kept.get("kind"):
            fields["kind"] = str(given["kind"])
        if given.get("tags") is not None:
            tags = " ".join(tagged(given["tags"]))
            if tags != " ".join(str(kept.get("tags") or "").split()):
                fields["tags"] = tags
        if given.get("pinned") is not None and (given["pinned"] is True) != (kept.get("pinned") == "yes"):
            fields["pinned"] = "yes" if given["pinned"] is True else "no"
        found = secret_like(fields.get("text", ""), fields.get("title", ""), fields.get("tags", ""))
        if found:
            return self.refused(found)
        changed = sorted(name for name in fields if name != "digest")
        if fields:
            fields["updated_at"] = now()
            await call.records.update(RESOURCE, ref, fields)
        item = shown({"ref": ref, "fields": {**kept, **fields}})
        return {"ref": ref, "changed": changed, "kind": item["kind"], "title": item["title"], "tags": item["tags"],
                "pinned": item["pinned"]}, "success"

    async def forget(self, call):
        ref = str(call.inputs["ref"])
        record = await self.one(call, ref)
        if record is None:
            return self.missing(ref)
        title = shown(record)["title"]
        if not await call.records.delete(RESOURCE, ref):
            return {"error": f"'{title}' could not be deleted, and is still remembered.", "kind": "failed"}, "error"
        return {"ref": ref, "forgotten": True, "title": title}, "success"

    # -- taking it away --------------------------------------------------------------------------------------------

    async def export(self, call):
        kind = str(call.inputs.get("format") or "markdown")
        records = newest_first(await call.records.list(RESOURCE))
        read = records[:EXPORT_READS]
        text = await self.texts(call, read)
        items = [shown(r, text[r["ref"]]) for r in read if r["ref"] in text]
        day = now()[:10]
        if kind == "json":
            name = f"memory-{day}.json"
            body = json.dumps({"exported_at": now(), "count": len(items), "memories": items}, ensure_ascii=False,
                              indent=2) + "\n"
        else:
            name = f"memory-{day}.md"
            lines = [f"# Memory, exported {day}", "", f"{len(items)} memories, newest first.", ""]
            for item in items:
                about = [item["kind"], *(["pinned"] if item["pinned"] else []),
                         *([" ".join(f"#{t}" for t in item["tags"])] if item["tags"] else []),
                         *([f"updated {item['updated_at']}"] if item.get("updated_at") else []), f"ref {item['ref']}"]
                heading = re.sub(r"\s+", " ", item["title"])
                lines += [f"## {heading}", "", " · ".join(about), "", item["text"], ""]
            body = "\n".join(lines)
        data = body.encode("utf-8")
        result = {"file": call.give(name, data), "filename": name, "items": len(items), "bytes": len(data)}
        if len(records) > len(items):
            result["not_read"] = len(records) - len(items)
        return result, "success"
