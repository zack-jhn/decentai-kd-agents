"""The functions: each takes what a diagram holds, has it laid out and drawn, and hands the picture to the chat
as a PNG or an SVG file, or, animated, as a GIF or a WebP: the same diagram drawn again and again, a little
further along each time.

Everything is drawn in the program. Nothing is fetched, nothing is sent, no model is asked, and the same inputs
always give the same file.
"""

from __future__ import annotations

import asyncio
import io
import re
import unicodedata
from typing import Any, Callable

from PIL import Image
from standard import ToolBase

from . import chart, flow, sequence, timeline
from .kit import NotDrawn
from .vector import Drawing
from .vector import NotDrawn as NotPainted

#: A PNG is no larger than this many pixels, and no longer on a side: a diagram past it is painted smaller.
PIXELS_MOST, SIDE_MOST = 6_000_000, 6000
#: An animation's frames are smaller, there being many of them; so many a second, so many at most, and the
#: finished diagram held at the end long enough to be read.
MOVING_PIXELS_MOST, MOVING_SIDE_MOST = 900_000, 1600
FRAMES_A_SECOND, FRAMES_MOST, HELD = 12, 96, 2600
FILE_MOST = 8 * 1024 * 1024 - 64 * 1024


def slug(name: str, otherwise: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return "-".join(re.findall(r"[a-z0-9]+", plain))[:48].strip("-") or otherwise


def painted(svg: str, width: float, height: float, scale: float) -> tuple[bytes, int, int, float]:
    """The drawing as a PNG: its bytes, its size in pixels, and the scale it was painted at."""
    scale = min(scale, SIDE_MOST / max(width, height), (PIXELS_MOST / (width * height)) ** 0.5)
    drawing = Drawing(svg)
    picture = drawing.painted(max(16, int(width * scale))).convert("RGB")
    held = io.BytesIO()
    picture.save(held, "PNG", optimize=True)
    return held.getvalue(), picture.width, picture.height, scale


def length(kind: str, info: dict[str, Any]) -> float:
    """How many seconds an animation takes when none are asked for: longer the more there is to bring in."""
    if kind == "chart":
        return 2.4
    parts = {"flow": 0.35 * info.get("nodes", 0) + 1, "timeline": 0.6 * info.get("events", 0) + 0.5,
             "sequence": 0.5 * info.get("messages", 0) + 0.5}[kind]
    return min(9.0, max(2.5, parts))


def moving(draw: Callable[..., tuple], given: dict[str, Any], width: float, height: float, fmt: str,
           seconds: float) -> tuple[bytes, int, int, int]:
    """The diagram animated: its bytes, its size in pixels, and how many frames it has."""
    scale = min(1.0, MOVING_SIDE_MOST / max(width, height), (MOVING_PIXELS_MOST / (width * height)) ** 0.5)
    count = min(FRAMES_MOST, max(8, round(seconds * FRAMES_A_SECOND)))
    frames = []
    for number in range(count):
        svg = draw(given, number / (count - 1))[0]
        frames.append(Drawing(svg).painted(max(16, int(width * scale))).convert("RGB"))
    each = max(20, round(seconds * 1000 / count / 10) * 10)
    times = [each] * (count - 1) + [HELD]
    held = io.BytesIO()
    if fmt == "gif":
        # One set of colours for every frame, taken from four moments of the animation, so nothing flickers.
        sampled = [frames[count * share // 4 - 1] for share in (1, 2, 3, 4)]
        strip = Image.new("RGB", (sampled[0].width * 4, sampled[0].height))
        for place, frame in enumerate(sampled):
            strip.paste(frame, (place * frame.width, 0))
        colours = strip.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        indexed = [frame.quantize(palette=colours, dither=Image.Dither.NONE) for frame in frames]
        indexed[0].save(held, "GIF", save_all=True, append_images=indexed[1:], duration=times, loop=0)
    else:
        frames[0].save(held, "WEBP", save_all=True, append_images=frames[1:], duration=times, loop=0, quality=84,
                       method=4)
    # Frames alike are kept once, with their times added together: the count is of those the file holds.
    with Image.open(io.BytesIO(held.getvalue())) as made:
        count = getattr(made, "n_frames", count)
    return held.getvalue(), frames[0].width, frames[0].height, count


class DiagramTool(ToolBase):
    id = "diagram"

    async def made(self, call, draw: Callable[[dict[str, Any]], tuple], kind: str):
        """One diagram, drawn by ``draw`` from the call's inputs and handed to the chat."""
        given = call.inputs
        fmt, scale = str(given.get("format") or "png"), float(given.get("scale") or 2)
        try:
            svg, width, height, info = await asyncio.to_thread(draw, given)
            frames = 0
            if fmt in ("gif", "webp"):
                seconds = float(given.get("seconds") or length(kind, info))
                data, wide, tall, frames = await asyncio.to_thread(moving, draw, given, width, height, fmt, seconds)
                used = scale
            elif fmt == "png":
                data, wide, tall, used = await asyncio.to_thread(painted, svg, width, height, scale)
            else:
                data, wide, tall, used = svg.encode("utf-8"), round(width), round(height), 1.0
        except (NotDrawn, NotPainted) as refused:
            return {"error": str(refused), "kind": "invalid"}, "error"
        if len(data) > FILE_MOST:
            return {"error": f"The animation came to {len(data) // 1024:,} KB, more than a chat's file may be. Ask "
                             f"for fewer seconds, or format webp, which is smaller.", "kind": "too_large"}, "error"
        filename = f"{slug(str(given.get('name') or given.get('title') or ''), kind)}.{fmt}"
        result = {"file": call.give(filename, data), "filename": filename, "format": fmt, "width": wide,
                  "height": tall, "bytes": len(data), **info}
        if frames:
            result["frames"], result["seconds"] = frames, round(seconds, 2)
        notes = []
        if fmt == "svg":
            notes.append("An SVG is drawn with the sans-serif font of whatever opens it, so a label can sit a "
                         "little differently than in the PNG, which is drawn with this agent's own font.")
        elif used < scale - 0.01:
            notes.append(f"The diagram is large, so it was painted at {used:.2f} pixels to the unit, not {scale:g}: "
                         f"ask for format svg to have it sharp at any size.")
        if width > height * 4.5 and kind == "flow" and str(given.get("direction") or "down") == "down":
            notes.append("It came out much wider than tall: direction right may read better.")
        if info.get("loops_left_out"):
            notes.append(f"{info['loops_left_out']} arrow(s) from a node to itself were left out.")
        if notes:
            result["note"] = " ".join(notes)
        return result, "success"

    async def flow(self, call):
        return await self.made(call, flow.drawn, "flow")

    async def chart(self, call):
        return await self.made(call, chart.drawn, "chart")

    async def timeline(self, call):
        return await self.made(call, timeline.drawn, "timeline")

    async def sequence(self, call):
        return await self.made(call, sequence.drawn, "sequence")
