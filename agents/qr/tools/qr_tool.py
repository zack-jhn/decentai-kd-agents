"""The functions: each says what a code holds in one of the forms phones act on, has it drawn, and hands the
picture to the chat as a PNG or an SVG file."""

from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Any, Callable

from standard import ResourceDenied, ToolBase

from . import payload
from .drawing import Code, painted, written
from .faces import NotDrawn, family
from .payload import NotMade


def slug(name: str, otherwise: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return "-".join(re.findall(r"[a-z0-9]+", plain))[:40].strip("-") or otherwise


class QrTool(ToolBase):
    id = "qr"

    async def code(self, call, said: Callable[[dict[str, Any]], str], kind: str, named: str):
        """One code, saying what ``said`` makes of the call's inputs, drawn as asked and handed to the chat."""
        given = call.inputs
        style, fmt = str(given.get("style") or "classic"), str(given.get("format") or "png")
        size = int(given.get("size") or 1024)
        caption = payload.tidy(given.get("caption"), 60)
        frame = bool(given.get("frame"))
        logo = None
        try:
            text = said(given)
            if caption:
                family(caption)
            if given.get("logo"):
                if fmt == "svg":
                    raise NotMade("A logo is a picture, and the SVG holds shapes only: ask for format png, or for "
                                  "the SVG without the logo.")
                try:
                    path = await call.file(str(given["logo"]))
                except ResourceDenied as refused:
                    return {"error": f"{refused} Hand the logo to this call as a file of the chat.",
                            "kind": "not_found"}, "error"
                logo = await asyncio.to_thread(path.read_bytes)
            made = Code(text, style, str(given.get("color") or "#000000"), str(given.get("color2") or ""),
                        str(given.get("background") or "#FFFFFF"), bool(logo))
            data, wide, tall = await asyncio.to_thread(painted, made, size, caption, frame, logo) if fmt == "png" \
                else written(made, size, caption, frame)
        except (NotMade, NotDrawn) as refused:
            return {"error": str(refused), "kind": "invalid"}, "error"
        filename = f"{slug(str(given.get('name') or named), kind)}-qr.{fmt}"
        result = {"file": call.give(filename, data), "filename": filename, "format": fmt, "width": wide,
                  "height": tall, "bytes": len(data), "kind": kind, "style": style, "modules": made.size,
                  "error_correction": made.level, "holds": len(text.encode("utf-8"))}
        notes = []
        if made.size > 57:
            notes.append(f"This is a dense code ({made.size} modules a side): print it at least "
                         f"{round(made.size * 0.045, 1)} cm wide, or shorten what it holds.")
        if kind == "wifi" and given.get("password"):
            notes.append("Anyone who scans this code can read the network's password.")
        if fmt == "svg" and caption:
            notes.append("The caption in an SVG is drawn with the font of whatever opens it.")
        if notes:
            result["note"] = " ".join(notes)
        return result, "success"

    async def make(self, call):
        return await self.code(call, payload.plain, "text", "code")

    async def wifi(self, call):
        return await self.code(call, payload.wifi, "wifi", str(call.inputs.get("ssid") or "wifi"))

    async def contact(self, call):
        return await self.code(call, payload.contact, "contact", str(call.inputs.get("name") or "contact"))

    async def email(self, call):
        return await self.code(call, payload.email, "email", "email")

    async def event(self, call):
        return await self.code(call, payload.event, "event", str(call.inputs.get("title") or "event"))
