"""The functions: a deck made from its slides and handed to the chat as a .pptx, and a deck of the chat's read
back as its titles, text and notes.

Nothing is fetched, nothing is sent, no model is asked. What a slide says is the caller's; how it looks is
``deck.py``'s.
"""

from __future__ import annotations

import asyncio
import io
import math
import re
import unicodedata
import zipfile
from typing import Any

from standard import ResourceDenied, ToolBase

from .deck import CHARTS, LAYOUTS, SLIDES_MOST, Deck, NotMade, tidy

FILE_MOST = 8 * 1024 * 1024 - 64 * 1024
UNPACKED_MOST, PARTS_MOST = 300 * 1024 * 1024, 6000
READ_SLIDES_MOST, READ_LETTERS_MOST = 300, 80_000


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return "-".join(re.findall(r"[a-z0-9]+", plain))[:48].strip("-") or "slides"


def listed(given: Any, most: int, letters: int) -> list[str]:
    return [text for text in (tidy(item, letters) for item in (given if isinstance(given, list) else [])) if text][:most]


def ready(raw: dict[str, Any], number: int) -> dict[str, Any]:
    """One slide as the deck wants it: its texts tidied, and what its layout needs checked to be there."""
    layout = str(raw.get("layout") or "")
    where = f"Slide {number} ({layout or 'no layout'})"
    if layout not in LAYOUTS:
        raise NotMade(f"{where}: the layouts are {', '.join(LAYOUTS)}.")
    slide: dict[str, Any] = {"layout": layout, "title": tidy(raw.get("title"), 140),
                             "subtitle": tidy(raw.get("subtitle"), 200),
                             "notes": str(raw.get("notes") or "").strip()[:3000]}
    if not slide["title"] and layout != "quote":
        raise NotMade(f"{where}: every slide needs a title, a short line that says its point.")
    bullets = listed(raw.get("bullets"), 8, 260)
    paragraphs = [tidy(part, 900) for part in str(raw.get("text") or "").splitlines() if part.strip()][:6]
    if layout == "bullets":
        if not bullets:
            raise NotMade(f"{where}: needs bullets, one to eight short lines.")
        slide["bullets"] = bullets
    elif layout == "text":
        if not paragraphs:
            raise NotMade(f"{where}: needs text.")
        slide["paragraphs"] = paragraphs
    elif layout == "two_columns":
        for side in ("left", "right"):
            given = raw.get(side) if isinstance(raw.get(side), dict) else {}
            column = {"heading": tidy(given.get("heading"), 70), "bullets": listed(given.get("bullets"), 6, 220),
                      "text": tidy(given.get("text"), 700)}
            if not column["bullets"] and not column["text"]:
                raise NotMade(f"{where}: its {side} column needs bullets or text.")
            slide[side] = column
    elif layout == "numbers":
        items = [{"value": tidy(item.get("value"), 16), "label": tidy(item.get("label"), 110)}
                 for item in (raw.get("numbers") or []) if isinstance(item, dict)]
        items = [item for item in items if item["value"]]
        if not 1 <= len(items) <= 4:
            raise NotMade(f"{where}: needs one to four numbers, each a value such as '42%' and a label.")
        slide["numbers"] = items
    elif layout == "steps":
        items = [{"title": tidy(item.get("title"), 70), "text": tidy(item.get("text"), 220)}
                 for item in (raw.get("steps") or []) if isinstance(item, dict)]
        items = [item for item in items if item["title"]]
        if not 2 <= len(items) <= 5:
            raise NotMade(f"{where}: needs two to five steps, each a title and, if wanted, a text.")
        slide["steps"] = items
    elif layout == "quote":
        slide["quote"], slide["by"] = tidy(raw.get("quote"), 500), tidy(raw.get("by"), 120)
        if not slide["quote"]:
            raise NotMade(f"{where}: needs the quote.")
    elif layout == "table":
        columns = listed(raw.get("columns"), 6, 50)
        rows = [[tidy(cell, 160) for cell in row] for row in (raw.get("rows") or []) if isinstance(row, list)]
        if not columns or not rows:
            raise NotMade(f"{where}: needs columns, one to six names, and rows.")
        if len(rows) > 10:
            raise NotMade(f"{where}: a slide's table holds ten rows at most; this has {len(rows)}. Show the rows "
                          f"that matter, or split it.")
        for at, row in enumerate(rows, 1):
            if len(row) != len(columns):
                raise NotMade(f"{where}: row {at} has {len(row)} cells and there are {len(columns)} columns.")
        slide["columns"], slide["rows"] = columns, rows
    elif layout == "chart":
        slide["chart"] = charted(raw.get("chart"), where)
        slide["bullets"], slide["text"] = bullets[:5], " ".join(paragraphs)[:500]
    elif layout == "image":
        slide["image"] = str(raw.get("image") or "").strip()
        if not slide["image"]:
            raise NotMade(f"{where}: needs image, a picture file of the chat.")
        slide["caption"] = tidy(raw.get("caption"), 160)
        slide["bullets"], slide["text"] = bullets[:5], " ".join(paragraphs)[:500]
    elif layout == "closing":
        slide["lines"] = listed(raw.get("lines"), 4, 120)
    return slide


def charted(raw: Any, where: str) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    kind = str(raw.get("kind") or "bar")
    if kind not in CHARTS:
        raise NotMade(f"{where}: the kinds of chart are {', '.join(CHARTS)}.")
    names = [tidy(name, 50) for name in (raw.get("categories") or [])]
    series = [one for one in (raw.get("series") or []) if isinstance(one, dict)]
    pie = kind in ("pie", "donut")
    if not names or not series:
        raise NotMade(f"{where}: its chart needs categories and at least one series of values.")
    if len(names) > (8 if pie else 20):
        raise NotMade(f"{where}: a {kind.replace('_', ' ')} chart on a slide holds {8 if pie else 20} categories at "
                      f"most; this has {len(names)}.")
    if len(series) > (1 if pie else 6):
        raise NotMade(f"{where}: " + ("a pie shows one series." if pie else "a chart on a slide holds six series at "
                                                                            "most."))
    out = []
    for at, one in enumerate(series, 1):
        values = one.get("values")
        if not isinstance(values, list) or len(values) != len(names):
            raise NotMade(f"{where}: series {at} has {len(values) if isinstance(values, list) else 'no'} values and "
                          f"there are {len(names)} categories.")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise NotMade(f"{where}: series {at} holds something that is not a number.")
        out.append({"name": tidy(one.get("name"), 50), "values": [float(v) for v in values]})
    if pie and (any(v < 0 for v in out[0]["values"]) or sum(out[0]["values"]) <= 0):
        raise NotMade(f"{where}: a pie needs values that are not negative and do not all come to nothing.")
    return {"kind": kind, "categories": names, "series": out, "unit_prefix": tidy(raw.get("unit_prefix"), 6),
            "unit_suffix": str(raw.get("unit_suffix") or "").rstrip()[:8], "values_shown": raw.get("values_shown")}


def built(given: dict[str, Any], slides: list[dict[str, Any]], pictures: dict[int, bytes]) -> tuple[bytes, Deck]:
    title = tidy(given.get("title"), 140)
    deck = Deck(title, str(given.get("theme") or "paper"), str(given.get("accent") or ""),
                tidy(given.get("footer"), 80))
    if given.get("cover", True):
        by = " · ".join(part for part in (tidy(given.get("author"), 80), tidy(given.get("date"), 40)) if part)
        deck.noted(deck.cover(title, tidy(given.get("subtitle"), 200), by), "")
    sections = 0
    for number, slide in enumerate(slides, 1):
        layout = slide["layout"]
        if layout == "section":
            sections += 1
            made = deck.section(slide, sections)
        elif layout == "image":
            made = deck.image(slide, pictures[number])
        else:
            made = {"bullets": deck.bullets_slide, "text": deck.text_slide, "two_columns": deck.two_columns,
                    "numbers": deck.numbers, "steps": deck.steps, "quote": deck.quote, "table": deck.table,
                    "chart": deck.chart, "closing": deck.closing}[layout](slide)
        deck.noted(made, slide["notes"])
    return deck.saved(), deck


def outline(data: bytes) -> dict[str, Any]:
    """A deck's slides as text: each one's title, what its boxes and tables say, what else it holds, its notes."""
    from pptx import Presentation
    from pptx.util import Emu

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            parts = packed.infolist()
            if len(parts) > PARTS_MOST or sum(part.file_size for part in parts) > UNPACKED_MOST:
                raise NotMade("The file unpacks to more than this agent will open.")
            if "[Content_Types].xml" not in packed.namelist() or not any(
                    part.filename.startswith("ppt/") for part in parts):
                raise NotMade("The file is not a PowerPoint deck (.pptx). A Word or Excel file is for another agent; "
                              "an older .ppt or a Keynote file must be saved as .pptx first.")
        deck = Presentation(io.BytesIO(data))
    except NotMade:
        raise
    except Exception:
        raise NotMade("The file is not a PowerPoint deck (.pptx) that can be opened. An older .ppt or a Keynote "
                      "file must be saved as .pptx first.") from None

    def said(shapes: Any, title: Any, into: list[str], holds: dict[str, int]) -> None:
        for shape in shapes:
            if title is not None and shape.shape_id == title.shape_id:
                continue
            if shape.shape_type is not None and "GROUP" in str(shape.shape_type):
                said(shape.shapes, title, into, holds)
            elif getattr(shape, "has_table", False) and shape.has_table:
                holds["tables"] = holds.get("tables", 0) + 1
                for row in shape.table.rows:
                    cells = [tidy(cell.text, 200) for cell in row.cells]
                    if any(cells):
                        into.append(" | ".join(cells))
            elif getattr(shape, "has_chart", False) and shape.has_chart:
                holds["charts"] = holds.get("charts", 0) + 1
                try:
                    plot = shape.chart.plots[0]
                    names = [tidy(name, 60) for name in plot.categories]
                    for series in plot.series:
                        into.append(f"Chart series {tidy(series.name, 60)}: " + ", ".join(
                            f"{name} {value:g}" for name, value in zip(names, series.values) if value is not None))
                except Exception:
                    into.append("A chart.")
            elif "PICTURE" in str(shape.shape_type):
                holds["pictures"] = holds.get("pictures", 0) + 1
            elif shape.has_text_frame:
                into.extend(text for text in (tidy(p.text, 1200) for p in shape.text_frame.paragraphs) if text)

    slides, letters, cut = [], 0, False
    for number, slide in enumerate(deck.slides, 1):
        if number > READ_SLIDES_MOST or letters > READ_LETTERS_MOST:
            cut = True
            break
        title = slide.shapes.title
        texts: list[str] = []
        holds: dict[str, int] = {}
        said(slide.shapes, title, texts, holds)
        notes = tidy(slide.notes_slide.notes_text_frame.text, 3000) if slide.has_notes_slide and \
            slide.notes_slide.notes_text_frame is not None else ""
        entry: dict[str, Any] = {"slide": number, "title": tidy(title.text_frame.text, 300) if title is not None and
                                 title.has_text_frame else "", "text": texts[:80]}
        if notes:
            entry["notes"] = notes
        entry.update(holds)
        letters += len(entry["title"]) + sum(len(text) for text in entry["text"]) + len(notes)
        slides.append(entry)
    wide, tall = Emu(deck.slide_width).inches, Emu(deck.slide_height).inches
    out = {"slides": slides, "count": len(deck.slides), "shape": "16:9" if abs(wide / tall - 16 / 9) < 0.02 else
           "4:3" if abs(wide / tall - 4 / 3) < 0.02 else f"{wide:.1f} x {tall:.1f} in"}
    if cut:
        out["truncated"] = True
    return out


class SlidesTool(ToolBase):
    id = "slides"

    async def make(self, call):
        given = call.inputs
        if not tidy(given.get("title")):
            return {"error": "The deck needs a title.", "kind": "invalid"}, "error"
        raw = [one for one in (given.get("slides") or []) if isinstance(one, dict)]
        if not raw:
            return {"error": "The deck needs at least one slide.", "kind": "invalid"}, "error"
        if len(raw) > SLIDES_MOST:
            return {"error": f"A deck holds {SLIDES_MOST} slides at most; this has {len(raw)}.",
                    "kind": "invalid"}, "error"
        try:
            slides = [ready(one, number) for number, one in enumerate(raw, 1)]
            pictures: dict[int, bytes] = {}
            for number, slide in enumerate(slides, 1):
                if slide["layout"] == "image":
                    try:
                        path = await call.file(slide["image"])
                    except ResourceDenied as refused:
                        return {"error": f"Slide {number}: {refused} Hand the picture to this call as a file of the "
                                         f"chat.", "kind": "not_found"}, "error"
                    pictures[number] = await asyncio.to_thread(path.read_bytes)
            data, deck = await asyncio.to_thread(built, given, slides, pictures)
        except NotMade as refused:
            return {"error": str(refused), "kind": "invalid"}, "error"
        if len(data) > FILE_MOST:
            return {"error": f"The deck came to {len(data) // 1024:,} KB, more than a chat's file may be. Use "
                             f"smaller pictures, or fewer.", "kind": "too_large"}, "error"
        filename = f"{slug(str(given.get('name') or given.get('title') or ''))}.pptx"
        result = {"file": call.give(filename, data), "filename": filename, "format": "pptx", "slides": deck.count,
                  "theme": str(given.get("theme") or "paper"), "layouts": [slide["layout"] for slide in slides],
                  "bytes": len(data)}
        if deck.warnings:
            result["warnings"] = deck.warnings
        return result, "success"

    async def read(self, call):
        try:
            path = await call.file(str(call.inputs["file"]))
        except ResourceDenied as refused:
            return {"error": f"{refused} Hand the deck to this call as a file of the chat.",
                    "kind": "not_found"}, "error"
        data = await asyncio.to_thread(path.read_bytes)
        try:
            found = await asyncio.to_thread(outline, data)
        except NotMade as refused:
            return {"error": str(refused), "kind": "invalid"}, "error"
        return {"filename": path.name, "bytes": len(data), **found}, "success"
