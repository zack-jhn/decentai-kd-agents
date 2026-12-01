"""A logo as a plan, and the plan drawn twice: as pixels (PNG, with Pillow) and as shapes (SVG, as text).

A plan is a canvas and a list of things on it: filled shapes and lines of letters, each with its place, size and
colour. Both drawings read the same plan, so the SVG is the PNG's layout exactly; only the letters differ, since
an SVG is drawn with whatever sans-serif font its viewer has.

The letters are drawn with the two fonts the agent carries (see ``faces.py``): Lato for Latin, Greek and Cyrillic,
DejaVu Sans for a name with Arabic or Hebrew in it. A name with a letter neither has is refused before anything
is drawn, rather than drawn as empty boxes.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from html import escape
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from . import faces
from .faces import NotDrawn

STYLES = ("monogram", "badge", "lockup", "stacked", "wordmark")
SHAPES = ("circle", "rounded", "square", "hexagon", "shield", "diamond")
#: Each palette: the main colour, and an accent beside it.
PALETTES = {
    "ocean": ("#0B5FFF", "#00C2D1"), "sunset": ("#F0532D", "#FFB703"), "forest": ("#1B7F5C", "#9BD770"),
    "royal": ("#5B2EFF", "#C9B6FF"), "coral": ("#E8505B", "#F9D56E"), "slate": ("#334155", "#94A3B8"),
    "gold": ("#9A6B00", "#F2D27A"), "mono": ("#111111", "#8A8A8A"),
}
BACKGROUNDS = {"transparent": None, "white": "#FFFFFF", "dark": "#0F172A"}
INK_DARK, INK_LIGHT = "#0F172A", "#FFFFFF"
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
#: Drawn this many times larger, then brought down: what makes the edges smooth.
OVERSAMPLE = 3


@dataclass
class Shape:
    kind: str                 # circle, rounded, square, hexagon, shield, diamond, bar
    box: tuple[float, float, float, float]
    fill: str


@dataclass
class Words:
    text: str
    centre: tuple[float, float]
    size: float               # the height of its capital letters' font, in canvas units
    fill: str
    bold: bool = True
    spacing: float = 0.0      # extra room between letters, as a share of the size


@dataclass
class Plan:
    width: int
    height: int
    background: str | None
    things: list[Any] = field(default_factory=list)


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def ink_on(colour: str) -> str:
    """Dark or light letters, whichever reads better on a colour."""
    def channel(value: int) -> float:
        value = value / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    red, green, blue = (channel(v) for v in rgb(colour))
    return INK_DARK if 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.36 else INK_LIGHT


def initials_of(name: str) -> str:
    words = re.findall(r"[^\W\d_]+|\d+", name, re.UNICODE)
    if not words:
        return name.strip()[:1].upper()
    if len(words) == 1:
        return words[0][:1].upper()
    return "".join(word[0] for word in words[:3]).upper()


def font(size: float, text: str = "", bold: bool = False) -> ImageFont.FreeTypeFont:
    """The font that draws a text, at a size."""
    return faces.face(faces.family(text), bold, max(4, int(round(size))))


def apart(text: str, spacing: float) -> bool:
    """Whether a text's letters are set one by one: only where space is asked between them, and never in a script
    whose letters join."""
    return spacing != 0 and faces.family(text) == "lato"


def measured(text: str, size: float, spacing: float = 0.0, bold: bool = True) -> float:
    """How wide a line of letters is at a size, in the same units as the size."""
    face = font(size * 4, text, bold)
    if apart(text, spacing):
        return sum(face.getlength(letter) for letter in text) / 4 + spacing * size * max(0, len(text) - 1)
    return face.getlength(text) / 4


def fitted(text: str, size: float, room: float, spacing: float = 0.0) -> float:
    """The size, made smaller until the line fits the room."""
    width = measured(text, size, spacing)
    return size if width <= room else max(4.0, size * room / width)


def corners(kind: str, box: tuple[float, float, float, float]) -> list[tuple[float, float]]:
    left, top, right, bottom = box
    cx, cy, w, h = (left + right) / 2, (top + bottom) / 2, right - left, bottom - top
    if kind == "hexagon":
        return [(cx + w / 2 * math.cos(math.radians(60 * n - 90)), cy + h / 2 * math.sin(math.radians(60 * n - 90)))
                for n in range(6)]
    if kind == "diamond":
        return [(cx, top), (right, cy), (cx, bottom), (left, cy)]
    if kind == "shield":
        return [(left, top), (right, top), (right, top + h * 0.55), (cx + w * 0.30, top + h * 0.84), (cx, bottom),
                (cx - w * 0.30, top + h * 0.84), (left, top + h * 0.55)]
    return [(left, top), (right, top), (right, bottom), (left, bottom)]


# -- the plan ----------------------------------------------------------------------------------------------------------

def planned(name: str, initials: str, tagline: str, style: str, shape: str, primary: str, accent: str,
            background: str | None, size: int) -> Plan:
    for text in (name, initials, tagline):
        faces.family(text)                # refuses, in words, a letter no font here has
    on_mark = ink_on(primary)
    on_page = ink_on(background) if background else INK_DARK
    words_colour = primary if (background is None or ink_on(background) == INK_DARK) and ink_on(primary) == INK_LIGHT \
        else on_page

    def mark(plan: Plan, box: tuple[float, float, float, float], ringed: bool) -> None:
        left, top, right, bottom = box
        side = right - left
        plan.things.append(Shape(shape, box, primary))
        if ringed:
            inset = side * 0.075
            plan.things.append(Shape(shape, (left + inset, top + inset, right - inset, bottom - inset), accent))
            inset = side * 0.105
            plan.things.append(Shape(shape, (left + inset, top + inset, right - inset, bottom - inset), primary))
        room = side * {"circle": 0.60, "hexagon": 0.58, "diamond": 0.42, "shield": 0.56}.get(shape, 0.66)
        if ringed:
            room *= 0.86
        height = fitted(initials, side * (0.46 if len(initials) < 3 else 0.36), room)
        lift = side * (0.04 if shape == "shield" else 0.0)
        plan.things.append(Words(initials, ((left + right) / 2, (top + bottom) / 2 - lift), height, on_mark))

    if style in ("monogram", "badge"):
        plan = Plan(size, size, background)
        pad = size * 0.08
        mark(plan, (pad, pad, size - pad, size - pad), ringed=style == "badge")
        return plan
    if style == "stacked":
        plan = Plan(size, size, background)
        side = size * (0.50 if tagline else 0.56)
        top = size * 0.09
        mark(plan, ((size - side) / 2, top, (size + side) / 2, top + side), ringed=False)
        height = fitted(name, size * 0.125, size * 0.86, 0.04)
        y = top + side + size * 0.135
        plan.things.append(Words(name, (size / 2, y), height, words_colour, spacing=0.04))
        if tagline:
            plan.things.append(Words(tagline, (size / 2, y + size * 0.115), fitted(tagline, size * 0.052, size * 0.86),
                                     on_page if background else "#475569", bold=False))
        return plan
    # The two wide ones: twice as wide as they are tall.
    width, height_ = size, size // 2
    plan = Plan(width, height_, background)
    if style == "lockup":
        side = height_ * 0.64
        left = width * 0.055
        mark(plan, (left, (height_ - side) / 2, left + side, (height_ + side) / 2), ringed=False)
        start = left + side + width * 0.045
        room = width - start - width * 0.055
        height = fitted(name, height_ * 0.235, room, 0.03)
        line = measured(name, height, 0.03)
        y = height_ / 2 - (height_ * 0.075 if tagline else 0)
        plan.things.append(Words(name, (start + line / 2, y), height, words_colour, spacing=0.03))
        if tagline:
            small = fitted(tagline, height_ * 0.095, room)
            plan.things.append(Words(tagline, (start + measured(tagline, small, bold=False) / 2, y + height_ * 0.19),
                                     small, on_page if background else "#475569", bold=False))
        return plan
    # wordmark: the name alone, with a bar of the accent under it.
    height = fitted(name, height_ * 0.30, width * 0.86, 0.06)
    y = height_ * (0.40 if tagline else 0.46)
    plan.things.append(Words(name, (width / 2, y), height, words_colour, spacing=0.06))
    bar = min(measured(name, height, 0.06) * 0.30, width * 0.30)
    plan.things.append(Shape("bar", ((width - bar) / 2, y + height * 0.78, (width + bar) / 2,
                                     y + height * 0.78 + height_ * 0.028), accent))
    if tagline:
        plan.things.append(Words(tagline, (width / 2, y + height * 0.78 + height_ * 0.16),
                                 fitted(tagline, height_ * 0.095, width * 0.86),
                                 on_page if background else "#475569", bold=False))
    return plan


# -- the two drawings --------------------------------------------------------------------------------------------------

def png(plan: Plan) -> bytes:
    scale = OVERSAMPLE
    canvas = Image.new("RGBA", (plan.width * scale, plan.height * scale),
                       (*rgb(plan.background), 255) if plan.background else (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    for thing in plan.things:
        if isinstance(thing, Shape):
            box = tuple(value * scale for value in thing.box)
            fill = (*rgb(thing.fill), 255)
            if thing.kind == "circle":
                draw.ellipse(box, fill=fill)
            elif thing.kind == "rounded":
                draw.rounded_rectangle(box, radius=(box[2] - box[0]) * 0.22, fill=fill)
            elif thing.kind == "bar":
                draw.rounded_rectangle(box, radius=(box[3] - box[1]) / 2, fill=fill)
            elif thing.kind == "square":
                draw.rectangle(box, fill=fill)
            else:
                draw.polygon([(x * scale, y * scale) for x, y in corners(thing.kind, thing.box)], fill=fill)
        else:
            face = font(thing.size * scale, thing.text, thing.bold)
            fill = (*rgb(thing.fill), 255)
            gap = thing.spacing * thing.size * scale
            # Letters set apart are drawn one by one; otherwise the text is drawn whole, so its letters sit as
            # the font means them to and, in Arabic, join.
            pieces = list(thing.text) if apart(thing.text, thing.spacing) else [thing.text]
            widths = [face.getlength(piece) for piece in pieces]
            x = thing.centre[0] * scale - (sum(widths) + gap * max(0, len(widths) - 1)) / 2
            y = thing.centre[1] * scale
            for piece, width in zip(pieces, widths):
                draw.text((x, y), piece, font=face, fill=fill, anchor="lm")
                x += width + gap
    out = canvas.resize((plan.width, plan.height), Image.LANCZOS)
    held = io.BytesIO()
    out.save(held, "PNG", optimize=True)
    return held.getvalue()


def svg(plan: Plan) -> str:
    def n(value: float) -> str:
        return f"{value:.2f}".rstrip("0").rstrip(".")

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {plan.width} {plan.height}" '
             f'width="{plan.width}" height="{plan.height}">']
    if plan.background:
        parts.append(f'<rect width="{plan.width}" height="{plan.height}" fill="{plan.background}"/>')
    for thing in plan.things:
        if isinstance(thing, Shape):
            left, top, right, bottom = thing.box
            if thing.kind == "circle":
                parts.append(f'<ellipse cx="{n((left + right) / 2)}" cy="{n((top + bottom) / 2)}" '
                             f'rx="{n((right - left) / 2)}" ry="{n((bottom - top) / 2)}" fill="{thing.fill}"/>')
            elif thing.kind in ("rounded", "bar", "square"):
                radius = {"rounded": (right - left) * 0.22, "bar": (bottom - top) / 2, "square": 0}[thing.kind]
                parts.append(f'<rect x="{n(left)}" y="{n(top)}" width="{n(right - left)}" height="{n(bottom - top)}" '
                             f'rx="{n(radius)}" fill="{thing.fill}"/>')
            else:
                points = " ".join(f"{n(x)},{n(y)}" for x, y in corners(thing.kind, thing.box))
                parts.append(f'<polygon points="{points}" fill="{thing.fill}"/>')
        else:
            parts.append(
                f'<text x="{n(thing.centre[0])}" y="{n(thing.centre[1])}" font-family="Lato, Helvetica, Arial, sans-serif" '
                f'font-size="{n(thing.size)}" font-weight="{700 if thing.bold else 400}" text-anchor="middle" '
                f'dominant-baseline="central" letter-spacing="{n(thing.spacing * thing.size)}" '
                f'fill="{thing.fill}">{escape(thing.text)}</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
