"""The functions: a design the chat's model wrote, painted; several such designs on one sheet to choose from; and
the two that need no design at all, a ready-made logo and a sheet of ready-made ones.

Everything is drawn in the program. Nothing is fetched, nothing is sent, no model is asked, and the same inputs
always give the same file.
"""

from __future__ import annotations

import asyncio
import io
import re
import unicodedata
from typing import Any

from PIL import Image, ImageDraw
from standard import ToolBase

from .drawing import (BACKGROUNDS, HEX, PALETTES, NotDrawn, font, initials_of, planned, png, svg)
from .vector import Drawing
from .vector import NotDrawn as NotPainted

#: The choices a sheet shows, in order: each a style, a shape and a palette that suit one another.
OPTIONS = [("monogram", "circle", "ocean"), ("badge", "hexagon", "royal"), ("lockup", "rounded", "forest"),
           ("stacked", "shield", "sunset"), ("wordmark", "rounded", "slate"), ("monogram", "diamond", "coral"),
           ("badge", "circle", "gold"), ("lockup", "square", "mono")]
CELL, GAP, LABEL = 360, 28, 34


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return "-".join(re.findall(r"[a-z0-9]+", plain))[:40] or "logo"


def asked(given: dict[str, Any]) -> tuple[str, str, str]:
    """The name, the letters of its mark and its tagline, each with its spaces tidied."""
    name = " ".join(str(given["name"]).split())
    if not name:
        raise NotDrawn("There is no name to make a logo for.")
    initials = "".join(str(given.get("initials") or "").split()).upper() or initials_of(name)
    return name, initials, " ".join(str(given.get("tagline") or "").split())


class LogoTool(ToolBase):
    id = "logo"

    async def make(self, call):
        given = call.inputs
        style, shape = str(given.get("style") or "lockup"), str(given.get("shape") or "rounded")
        palette = str(given.get("palette") or "ocean")
        primary, accent = PALETTES[palette]
        primary, accent = str(given.get("color") or primary).upper(), str(given.get("accent") or accent).upper()
        ground = str(given.get("background") or "transparent")
        background = BACKGROUNDS[ground] if ground in BACKGROUNDS else ground.upper()
        size, fmt = int(given.get("size") or 1024), str(given.get("format") or "png")
        try:
            name, initials, tagline = asked(given)
            plan = await asyncio.to_thread(planned, name, initials, tagline, style, shape, primary, accent,
                                           background, size)
            data = await asyncio.to_thread(png, plan) if fmt == "png" else svg(plan).encode("utf-8")
        except NotDrawn as refused:
            return {"error": str(refused), "kind": "invalid"}, "error"
        filename = f"{slug(name)}-{style}.{fmt}"
        result = {"file": call.give(filename, data), "filename": filename, "format": fmt, "width": plan.width,
                  "height": plan.height, "bytes": len(data), "style": style, "shape": shape, "initials": initials,
                  "color": primary, "accent": accent, "background": ground if ground in BACKGROUNDS else background}
        if not given.get("color"):
            result["palette"] = palette
        if fmt == "svg":
            result["note"] = ("An SVG is drawn with the sans-serif font of whatever opens it, so its letters can "
                              "differ a little from the PNG's: the layout and the colours are the same.")
        if style in ("monogram", "badge") and tagline:
            result["note"] = (result.get("note", "") + " " if result.get("note") else "") + \
                "This style shows the mark alone: the tagline is not drawn. lockup, stacked and wordmark show it."
        return result, "success"

    async def options(self, call):
        given = call.inputs
        count = int(given.get("count") or 6)
        try:
            name, initials, tagline = asked(given)
            sheet, listed = await asyncio.to_thread(self.sheet, name, initials, tagline, count)
        except NotDrawn as refused:
            return {"error": str(refused), "kind": "invalid"}, "error"
        filename = f"{slug(name)}-options.png"
        return {"file": call.give(filename, sheet), "filename": filename, "options": listed, "count": len(listed),
                "note": "To make one, call logo_make with that option's style, shape and palette."}, "success"

    @staticmethod
    def sheet(name: str, initials: str, tagline: str, count: int) -> tuple[bytes, list[dict[str, Any]]]:
        """Several logos on one page, each numbered: the page, and what each number is."""
        columns = 2 if count <= 4 else 3 if count <= 6 else 4
        rows = -(-count // columns)
        width = columns * CELL + (columns + 1) * GAP
        height = rows * (CELL + LABEL) + (rows + 1) * GAP
        page = Image.new("RGB", (width, height), "#F1F5F9")
        draw = ImageDraw.Draw(page)
        listed = []
        for number, (style, shape, palette) in enumerate(OPTIONS[:count], 1):
            primary, accent = PALETTES[palette]
            plan = planned(name, initials, tagline, style, shape, primary, accent, None, CELL)
            logo = Image.open(io.BytesIO(png(plan)))
            column, row = (number - 1) % columns, (number - 1) // columns
            left, top = GAP + column * (CELL + GAP), GAP + row * (CELL + LABEL + GAP)
            draw.rounded_rectangle((left, top, left + CELL, top + CELL + LABEL), radius=18, fill="#FFFFFF")
            page.paste(logo, (left + (CELL - logo.width) // 2, top + (CELL - logo.height) // 2), logo)
            draw.text((left + 16, top + CELL + LABEL / 2 - 4), f"{number}   {style} · {shape} · {palette}",
                      font=font(17), fill="#475569", anchor="lm")
            listed.append({"option": number, "style": style, "shape": shape, "palette": palette})
        held = io.BytesIO()
        page.save(held, "PNG", optimize=True)
        return held.getvalue(), listed

    # -- a design of the model's own ---------------------------------------------------------------------------------

    @staticmethod
    def ground(given: dict[str, Any]) -> tuple[str, tuple[int, int, int, int] | None]:
        named = str(given.get("background") or "transparent")
        colour = BACKGROUNDS[named] if named in BACKGROUNDS else named.upper()
        if colour is None:
            return named, None
        return (named if named in BACKGROUNDS else colour), (*(int(colour[i:i + 2], 16) for i in (1, 3, 5)), 255)

    @staticmethod
    def said(drawing: Drawing) -> str:
        return ("Left out, because this agent does not paint them: " + ", ".join(drawing.left_out) + ". Draw the "
                "same idea with shapes, paths and gradients.") if drawing.left_out else ""

    async def draw(self, call):
        given = call.inputs
        name = " ".join(str(given.get("name") or "").split()) or "logo"
        size, fmt = int(given.get("size") or 1024), str(given.get("format") or "png")
        ground, colour = self.ground(given)
        try:
            drawing = Drawing(str(given["svg"]))
            picture = await asyncio.to_thread(drawing.painted, size, colour)
        except NotPainted as refused:
            return {"error": f"The design was not drawn: {refused}", "kind": "invalid"}, "error"
        if fmt == "png":
            held = io.BytesIO()
            picture.save(held, "PNG", optimize=True)
            data = held.getvalue()
        else:
            data = drawing.written().encode("utf-8")
        filename = f"{slug(name)}-design.{fmt}"
        result = {"file": call.give(filename, data), "filename": filename, "format": fmt, "width": picture.width,
                  "height": picture.height, "bytes": len(data), "background": ground}
        notes = [self.said(drawing)]
        if fmt == "svg":
            notes.append("The SVG holds only what this agent paints: any text in it is drawn with the font of "
                         "whatever opens it.")
            if colour:
                notes.append("An SVG carries no background of its own: the one asked for is in the PNG only.")
        if any(notes):
            result["note"] = " ".join(n for n in notes if n)
        return result, "success"

    async def concepts(self, call):
        given = call.inputs
        name = " ".join(str(given.get("name") or "").split()) or "logo"
        try:
            sheet, listed = await asyncio.to_thread(self.board, list(given["designs"]))
        except NotPainted as refused:
            return {"error": f"A design was not drawn: {refused}", "kind": "invalid"}, "error"
        filename = f"{slug(name)}-concepts.png"
        result = {"file": call.give(filename, sheet), "filename": filename, "concepts": listed, "count": len(listed),
                  "note": "To make one at full size, call logo_draw with that concept's svg."}
        return result, "success"

    @staticmethod
    def board(designs: list[dict[str, Any]]) -> tuple[bytes, list[dict[str, Any]]]:
        """Several designs on one page, each numbered and titled: the page, and what each number is."""
        count = len(designs)
        columns = 2 if count <= 4 else 3 if count <= 6 else 4
        rows = -(-count // columns)
        page = Image.new("RGB", (columns * CELL + (columns + 1) * GAP, rows * (CELL + LABEL) + (rows + 1) * GAP),
                         "#F1F5F9")
        draw = ImageDraw.Draw(page)
        listed = []
        for number, design in enumerate(designs, 1):
            try:
                drawing = Drawing(str(design["svg"]))
                wide = CELL - 40 if drawing.width >= drawing.height else round((CELL - 40) * drawing.width /
                                                                               drawing.height)
                logo = drawing.painted(max(16, wide))
            except NotPainted as refused:
                raise NotPainted(f"concept {number}: {refused}") from None
            title = " ".join(str(design.get("title") or f"Concept {number}").split())[:34]
            column, row = (number - 1) % columns, (number - 1) // columns
            left, top = GAP + column * (CELL + GAP), GAP + row * (CELL + LABEL + GAP)
            draw.rounded_rectangle((left, top, left + CELL, top + CELL + LABEL), radius=18, fill="#FFFFFF")
            page.paste(logo, (left + (CELL - logo.width) // 2, top + (CELL - logo.height) // 2), logo)
            shown = title if all(ord(c) < 0x250 for c in title) else f"Concept {number}"
            draw.text((left + 16, top + CELL + LABEL / 2 - 4), f"{number}   {shown}", font=font(17), fill="#475569",
                      anchor="lm")
            entry = {"concept": number, "title": title}
            if drawing.left_out:
                entry["left_out"] = list(drawing.left_out)
            listed.append(entry)
        held = io.BytesIO()
        page.save(held, "PNG", optimize=True)
        return held.getvalue(), listed
