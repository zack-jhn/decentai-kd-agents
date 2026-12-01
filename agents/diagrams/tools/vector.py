"""The painter: an SVG drawing read and painted with Pillow, in the program.

Every diagram this agent makes is first written as SVG, by the agent's own code, and then painted from that SVG:
so the PNG and the SVG are one drawing. It reads the plain part of SVG the diagrams use: ``path`` (every command,
arcs too), ``rect``, ``circle``, ``ellipse``, ``line``, ``polyline``, ``polygon`` and ``g``; ``fill`` and
``stroke`` as a colour, ``none`` or a gradient; ``stroke-dasharray``; opacity; ``transform``; and ``text`` in the
built-in font, upright. Nothing in a drawing is executed or fetched.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import Any

from PIL import Image, ImageChops, ImageDraw

from .faces import NotDrawn, face, family

#: Painted this many times larger, then brought down: what makes the edges smooth.
OVERSAMPLE = 2
ELEMENTS_MOST = 6000
POINTS_MOST = 400_000
SHAPES = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text"}
LEFT_OUT = {"filter", "mask", "clipPath", "pattern", "image", "style", "script", "foreignObject", "use", "symbol",
            "marker", "animate", "animateTransform", "set", "a", "switch", "textPath", "tspan"}
NAMED = {
    "black": "#000000", "white": "#FFFFFF", "red": "#FF0000", "green": "#008000", "blue": "#0000FF",
    "yellow": "#FFFF00", "orange": "#FFA500", "purple": "#800080", "gray": "#808080", "grey": "#808080",
    "navy": "#000080", "teal": "#008080", "gold": "#FFD700", "silver": "#C0C0C0", "pink": "#FFC0CB",
    "brown": "#A52A2A", "cyan": "#00FFFF", "aqua": "#00FFFF", "magenta": "#FF00FF", "fuchsia": "#FF00FF",
    "lime": "#00FF00", "maroon": "#800000", "olive": "#808000", "indigo": "#4B0082", "violet": "#EE82EE",
    "coral": "#FF7F50", "crimson": "#DC143C", "turquoise": "#40E0D0", "beige": "#F5F5DC", "ivory": "#FFFFF0",
    "salmon": "#FA8072", "khaki": "#F0E68C", "lavender": "#E6E6FA", "tomato": "#FF6347", "orchid": "#DA70D6",
    "plum": "#DDA0DD", "tan": "#D2B48C", "skyblue": "#87CEEB", "steelblue": "#4682B4", "slategray": "#708090",
    "darkblue": "#00008B", "darkgreen": "#006400", "darkred": "#8B0000", "lightgray": "#D3D3D3",
    "lightgrey": "#D3D3D3", "darkgray": "#A9A9A9", "whitesmoke": "#F5F5F5", "midnightblue": "#191970",
}
NUMBER = r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
TOKENS = re.compile(rf"[MmLlHhVvCcSsQqTtAaZz]|{NUMBER}")
NUMBERS = re.compile(NUMBER)
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


# -- small things ------------------------------------------------------------------------------------------------------

def local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def number(value: Any, default: float = 0.0, of: float = 0.0) -> float:
    """A length as a number; a percentage is that share of ``of``."""
    text = str(value if value is not None else "").strip()
    found = NUMBERS.match(text)
    if not found:
        return default
    amount = float(found.group())
    return amount * of / 100 if text[found.end():].strip().startswith("%") else amount


def colour(value: Any) -> tuple[int, int, int, int] | None | str:
    """A paint: (red, green, blue, alpha), None for none, or the id of a gradient."""
    text = str(value or "").strip()
    lowered = text.lower()
    if not text or lowered in ("none", "transparent"):
        return None
    if lowered.startswith("url("):
        found = re.search(r"#([^)\s'\"]+)", text)
        return found.group(1) if found else None
    if lowered == "currentcolor":
        return 0, 0, 0, 255
    text = NAMED.get(lowered, text)
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) in (3, 4):
            digits = "".join(d * 2 for d in digits)
        if len(digits) in (6, 8) and re.fullmatch(r"[0-9A-Fa-f]+", digits):
            return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16),
                    int(digits[6:8], 16) if len(digits) == 8 else 255)
    found = re.fullmatch(r"rgba?\(([^)]*)\)", lowered)
    if found:
        parts = [p for p in re.split(r"[,\s/]+", found.group(1).strip()) if p]
        if len(parts) >= 3:
            def channel(part: str) -> int:
                return max(0, min(255, round(float(part[:-1]) * 2.55 if part.endswith("%") else float(part))))
            try:
                alpha = 255
                if len(parts) > 3:
                    alpha = max(0, min(255, round(float(parts[3][:-1]) * 2.55 if parts[3].endswith("%")
                                               else float(parts[3]) * 255)))
                return channel(parts[0]), channel(parts[1]), channel(parts[2]), alpha
            except ValueError:
                pass
    raise NotDrawn(f"'{text[:40]}' is not a colour this reads: use #RRGGBB, rgb(), a common colour name, none, or "
                   f"url(#id) for a gradient.")


def times(m: tuple, n: tuple) -> tuple:
    """Two transforms as one: ``n`` first, then ``m``."""
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1], m[0] * n[2] + m[2] * n[3],
            m[1] * n[2] + m[3] * n[3], m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5])


def moved(m: tuple, point: tuple[float, float]) -> tuple[float, float]:
    return m[0] * point[0] + m[2] * point[1] + m[4], m[1] * point[0] + m[3] * point[1] + m[5]


def transform(text: Any) -> tuple:
    found = IDENTITY
    for name, inside in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", str(text or "")):
        n = [float(v) for v in NUMBERS.findall(inside)]
        if name == "matrix" and len(n) == 6:
            one = tuple(n)
        elif name == "translate" and n:
            one = (1, 0, 0, 1, n[0], n[1] if len(n) > 1 else 0)
        elif name == "scale" and n:
            one = (n[0], 0, 0, n[1] if len(n) > 1 else n[0], 0, 0)
        elif name == "rotate" and n:
            c, s = math.cos(math.radians(n[0])), math.sin(math.radians(n[0]))
            one = (c, s, -s, c, 0, 0)
            if len(n) == 3:
                one = times(times((1, 0, 0, 1, n[1], n[2]), one), (1, 0, 0, 1, -n[1], -n[2]))
        elif name == "skewX" and n:
            one = (1, 0, math.tan(math.radians(n[0])), 1, 0, 0)
        elif name == "skewY" and n:
            one = (1, math.tan(math.radians(n[0])), 0, 1, 0, 0)
        else:
            continue
        found = times(found, one)
    return found


# -- shapes as runs of points ----------------------------------------------------------------------------------------

def steps(length: float, k: float, least: int = 6, most: int = 200) -> int:
    return max(least, min(most, int(length * k / 3) + 2))


def arc(start, rx, ry, turn, large, sweep, end, k) -> list[tuple[float, float]]:
    """An elliptical arc as points, by the SVG rules for finding its centre."""
    (x1, y1), (x2, y2) = start, end
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [end]
    phi = math.radians(turn)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cp * dx + sp * dy, -sp * dx + cp * dy
    grow = xp * xp / (rx * rx) + yp * yp / (ry * ry)
    if grow > 1:
        rx, ry = rx * math.sqrt(grow), ry * math.sqrt(grow)
    top = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    under = rx * rx * yp * yp + ry * ry * xp * xp
    factor = math.sqrt(max(0.0, top / under)) if under else 0.0
    if bool(large) == bool(sweep):
        factor = -factor
    cxp, cyp = factor * rx * yp / ry, -factor * ry * xp / rx
    cx, cy = cp * cxp - sp * cyp + (x1 + x2) / 2, sp * cxp + cp * cyp + (y1 + y2) / 2

    def angle(ux, uy, vx, vy):
        value = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return value
    first = angle(1, 0, (xp - cxp) / rx, (yp - cyp) / ry)
    span = angle((xp - cxp) / rx, (yp - cyp) / ry, (-xp - cxp) / rx, (-yp - cyp) / ry)
    if not sweep and span > 0:
        span -= 2 * math.pi
    elif sweep and span < 0:
        span += 2 * math.pi
    count = steps(abs(span) * max(rx, ry), k)
    found = []
    for step in range(1, count + 1):
        a = first + span * step / count
        found.append((cx + rx * math.cos(a) * cp - ry * math.sin(a) * sp, cy + rx * math.cos(a) * sp + ry * math.sin(a) * cp))
    found[-1] = end
    return found


def path(data: str, k: float) -> list[tuple[list[tuple[float, float]], bool]]:
    """A path's data as runs of points, each run closed or not."""
    tokens = TOKENS.findall(data or "")
    runs: list[tuple[list[tuple[float, float]], bool]] = []
    current: list[tuple[float, float]] = []
    place = start = (0.0, 0.0)
    last_control: tuple[float, float] | None = None
    last_kind = ""
    index, command = 0, ""

    def take(count: int) -> list[float]:
        nonlocal index
        if index + count > len(tokens):
            raise NotDrawn("A path's data ends in the middle of a command.")
        values = tokens[index:index + count]
        index += count
        try:
            return [float(v) for v in values]
        except ValueError:
            raise NotDrawn("A path's data has a letter where a number belongs.") from None

    def close(closed: bool) -> None:
        nonlocal current
        if len(current) > 1:
            runs.append((current, closed))
        current = []

    while index < len(tokens):
        if tokens[index].isalpha():
            command = tokens[index]
            index += 1
        elif not command:
            raise NotDrawn("A path's data must begin with a move (M).")
        relative, kind = command.islower(), command.upper()
        ox, oy = place if relative else (0.0, 0.0)
        if kind == "Z":
            close(True)
            place, last_kind = start, "Z"
            continue
        if kind == "M":
            x, y = take(2)
            close(False)
            place = start = (ox + x, oy + y)
            current = [place]
            command = "l" if relative else "L"       # further pairs are lines
        elif kind == "L":
            x, y = take(2)
            place = (ox + x, oy + y)
            current.append(place)
        elif kind == "H":
            place = (ox + take(1)[0], place[1])
            current.append(place)
        elif kind == "V":
            place = (place[0], oy + take(1)[0])
            current.append(place)
        elif kind in ("C", "S"):
            if kind == "C":
                x1, y1, x2, y2, x, y = take(6)
                one = (ox + x1, oy + y1)
            else:
                x2, y2, x, y = take(4)
                one = (2 * place[0] - last_control[0], 2 * place[1] - last_control[1]) \
                    if last_kind in ("C", "S") and last_control else place
            two, end = (ox + x2, oy + y2), (ox + x, oy + y)
            length = math.dist(place, one) + math.dist(one, two) + math.dist(two, end)
            count = steps(length, k)
            for step in range(1, count + 1):
                t = step / count
                a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                current.append((a * place[0] + b * one[0] + c * two[0] + d * end[0],
                                a * place[1] + b * one[1] + c * two[1] + d * end[1]))
            place, last_control = end, two
        elif kind in ("Q", "T"):
            if kind == "Q":
                x1, y1, x, y = take(4)
                one = (ox + x1, oy + y1)
            else:
                x, y = take(2)
                one = (2 * place[0] - last_control[0], 2 * place[1] - last_control[1]) \
                    if last_kind in ("Q", "T") and last_control else place
            end = (ox + x, oy + y)
            count = steps(math.dist(place, one) + math.dist(one, end), k)
            for step in range(1, count + 1):
                t = step / count
                a, b, c = (1 - t) ** 2, 2 * (1 - t) * t, t * t
                current.append((a * place[0] + b * one[0] + c * end[0], a * place[1] + b * one[1] + c * end[1]))
            place, last_control = end, one
        elif kind == "A":
            rx, ry, turn, large, sweep, x, y = take(7)
            end = (ox + x, oy + y)
            current += arc(place, rx, ry, turn, large, sweep, end, k)
            place = end
        else:
            raise NotDrawn(f"A path has a command this does not read: {command}.")
        if not current:
            current = [place]
        last_kind = kind
    close(False)
    return runs


def ellipse(cx: float, cy: float, rx: float, ry: float, k: float) -> list[tuple[float, float]]:
    count = steps(2 * math.pi * max(rx, ry), k, least=24, most=360)
    return [(cx + rx * math.cos(2 * math.pi * n / count), cy + ry * math.sin(2 * math.pi * n / count))
            for n in range(count)]


def runs_of(element: ET.Element, kind: str, k: float, width: float, height: float) -> list:
    get = element.get
    if kind == "path":
        return path(get("d") or "", k)
    if kind == "circle":
        r = number(get("r"), of=min(width, height))
        return [(ellipse(number(get("cx"), of=width), number(get("cy"), of=height), r, r, k), True)] if r > 0 else []
    if kind == "ellipse":
        rx, ry = number(get("rx"), of=width), number(get("ry"), of=height)
        return [(ellipse(number(get("cx"), of=width), number(get("cy"), of=height), rx, ry, k), True)] \
            if rx > 0 and ry > 0 else []
    if kind == "rect":
        x, y = number(get("x"), of=width), number(get("y"), of=height)
        w, h = number(get("width"), of=width), number(get("height"), of=height)
        if w <= 0 or h <= 0:
            return []
        rx = number(get("rx"), default=-1, of=width)
        ry = number(get("ry"), default=-1, of=height)
        rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
        rx, ry = max(0.0, min(rx, w / 2)), max(0.0, min(ry, h / 2))
        if rx == 0 or ry == 0:
            return [([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)]
        d = (f"M{x + rx},{y} H{x + w - rx} A{rx},{ry} 0 0 1 {x + w},{y + ry} V{y + h - ry} "
             f"A{rx},{ry} 0 0 1 {x + w - rx},{y + h} H{x + rx} A{rx},{ry} 0 0 1 {x},{y + h - ry} V{y + ry} "
             f"A{rx},{ry} 0 0 1 {x + rx},{y} Z")
        return path(d, k)
    if kind == "line":
        return [([(number(get("x1"), of=width), number(get("y1"), of=height)),
                  (number(get("x2"), of=width), number(get("y2"), of=height))], False)]
    values = [float(v) for v in NUMBERS.findall(get("points") or "")]
    points = list(zip(values[0::2], values[1::2]))
    return [(points, kind == "polygon")] if len(points) > 1 else []


# -- paint -------------------------------------------------------------------------------------------------------------

def area(points: list[tuple[float, float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1])) / 2


def filled(runs: list[list[tuple[float, float]]], size: tuple[int, int], rule: str) -> Image.Image:
    """Where a shape of several runs is filled: holes and overlaps by the rule it names."""
    mask = Image.new("1", size, 0)
    first = 0.0
    for points in runs:
        if len(points) < 3:
            continue
        one = Image.new("1", size, 0)
        ImageDraw.Draw(one).polygon(points, fill=1)
        if rule == "evenodd":
            mask = ImageChops.logical_xor(mask, one)
        else:
            turn = area(points)
            first = first or turn
            # A run that turns the other way from the first cuts a hole; one that turns the same way adds.
            mask = ImageChops.logical_or(mask, one) if turn * first >= 0 else \
                ImageChops.logical_and(mask, ImageChops.invert(one))
    return mask.convert("L")


def stroked(runs: list[tuple[list[tuple[float, float]], bool]], size: tuple[int, int], width: float, cap: str,
            join: str) -> Image.Image:
    """Where a line of some width is: each piece of it a four-cornered shape, each corner between two pieces filled
    as the join says (a point, a flat cut or a round), each open end finished as the cap says. Drawn as filled
    shapes so that a wide line round a curve has no gaps in it."""
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    half = max(width, 1.0) / 2

    def dot(point: tuple[float, float]) -> None:
        draw.ellipse((point[0] - half, point[1] - half, point[0] + half, point[1] + half), fill=255)

    for points, closed in runs:
        points = [p for n, p in enumerate(points) if n == 0 or math.dist(p, points[n - 1]) > 1e-6]
        if closed and len(points) > 2 and math.dist(points[0], points[-1]) <= 1e-6:
            points = points[:-1]
        if len(points) < 2:
            if points and cap == "round":
                dot(points[0])
            continue
        pieces = list(zip(points, points[1:])) + ([(points[-1], points[0])] if closed and len(points) > 2 else [])
        sides = []
        for a, b in pieces:
            length = math.dist(a, b)
            ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            sides.append((ux, uy, -uy * half, ux * half))
            nx, ny = -uy * half, ux * half
            draw.polygon([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny),
                          (a[0] - nx, a[1] - ny)], fill=255)
        corners = range(len(pieces)) if closed and len(points) > 2 else range(len(pieces) - 1)
        for index in corners:
            at = pieces[index][1]
            one, two = sides[index], sides[(index + 1) % len(pieces)]
            if join == "round":
                dot(at)
                continue
            for side in (1, -1):
                a = (at[0] + side * one[2], at[1] + side * one[3])
                b = (at[0] + side * two[2], at[1] + side * two[3])
                along = one[0] * two[0] + one[1] * two[1]
                # A point, unless it would reach more than four times the line's half width: then a flat cut.
                if join != "bevel" and along > -0.875:
                    tip = (at[0] + side * (one[2] + two[2]) / (1 + along), at[1] + side * (one[3] + two[3]) / (1 + along))
                    draw.polygon([at, a, tip, b], fill=255)
                else:
                    draw.polygon([at, a, b], fill=255)
        if not (closed and len(points) > 2):
            for end, (ux, uy, nx, ny), way in ((points[0], sides[0], -1), (points[-1], sides[-1], 1)):
                if cap == "round":
                    dot(end)
                elif cap == "square":
                    ex, ey = end[0] + way * ux * half, end[1] + way * uy * half
                    draw.polygon([(end[0] + nx, end[1] + ny), (ex + nx, ey + ny), (ex - nx, ey - ny),
                                  (end[0] - nx, end[1] - ny)], fill=255)
    return mask


def dashed(runs: list[tuple[list[tuple[float, float]], bool]], dashes: list[float]) -> list:
    """Each run cut into pieces: so long drawn, so long left out, along its length."""
    on, off = dashes[0], dashes[1]
    found = []
    for points, closed in runs:
        points = points + points[:1] if closed and len(points) > 2 else points
        piece: list[tuple[float, float]] = [points[0]] if points else []
        left, drawing = on, True
        for a, b in zip(points, points[1:]):
            length = math.dist(a, b)
            at = 0.0
            while length - at > 1e-9:
                step = min(left, length - at)
                at += step
                left -= step
                here = (a[0] + (b[0] - a[0]) * at / length, a[1] + (b[1] - a[1]) * at / length)
                if drawing:
                    piece.append(here)
                if left <= 1e-9:
                    if drawing and len(piece) > 1:
                        found.append((piece, False))
                    drawing = not drawing
                    left = on if drawing else off
                    piece = [here] if drawing else []
        if drawing and len(piece) > 1:
            found.append((piece, False))
    return found


class Gradient:
    def __init__(self, element: ET.Element, radial: bool):
        self.radial = radial
        self.get = element.get
        self.user = element.get("gradientUnits") == "userSpaceOnUse"
        self.stops: list[tuple[float, tuple[int, int, int, int]]] = []
        for stop in element:
            if local(stop.tag) != "stop":
                continue
            style = dict(part.split(":", 1) for part in (stop.get("style") or "").split(";") if ":" in part)
            style = {key.strip(): value.strip() for key, value in style.items()}
            paint = colour(stop.get("stop-color") or style.get("stop-color") or "#000000")
            if not isinstance(paint, tuple):
                paint = (0, 0, 0, 0)
            shown = number(stop.get("stop-opacity") or style.get("stop-opacity"), 1.0)
            offset = number(stop.get("offset"), 0.0, of=1.0)
            offset = offset if "%" in str(stop.get("offset") or "") else offset
            self.stops.append((max(0.0, min(1.0, offset)), (*paint[:3], round(paint[3] * max(0.0, min(1.0, shown))))))
        self.stops.sort(key=lambda s: s[0])

    def table(self) -> list[tuple[int, int, int, int]]:
        """The colour at each of 256 steps along the gradient."""
        stops = self.stops or [(0.0, (0, 0, 0, 255))]
        found = []
        for step in range(256):
            t = step / 255
            before = max((s for s in stops if s[0] <= t), key=lambda s: s[0], default=stops[0])
            after = min((s for s in stops if s[0] >= t), key=lambda s: s[0], default=stops[-1])
            share = 0.0 if after[0] == before[0] else (t - before[0]) / (after[0] - before[0])
            found.append(tuple(round(before[1][c] + (after[1][c] - before[1][c]) * share) for c in range(4)))
        return found

    def painted(self, size: tuple[int, int], box: tuple[float, float, float, float], m: tuple,
                origin: tuple[float, float]) -> Image.Image:
        """The gradient over a patch of the canvas ``size`` wide and tall whose corner is at ``origin``; ``box`` is
        the shape's own bounds in its own units, and ``m`` takes those units to the canvas."""
        left, top, right, bottom = box
        wide, tall = max(right - left, 1e-9), max(bottom - top, 1e-9)

        def at(name: str, default: float, along: bool) -> tuple[float, float] | float:
            return number(self.get(name), default, of=1.0)

        def placed(x: float, y: float) -> tuple[float, float]:
            point = (x, y) if self.user else (left + x * wide, top + y * tall)
            px, py = moved(m, point)
            return px - origin[0], py - origin[1]

        if self.radial:
            cx, cy, r = at("cx", 0.5, True), at("cy", 0.5, False), at("r", 0.5, True)
            centre = placed(cx, cy)
            edge = placed(cx + r, cy)
            radius = max(math.dist(centre, edge), 1e-6)
            ramp = Image.radial_gradient("L")
            scale = 128 / radius
            steps_ = ramp.transform(size, Image.AFFINE, (scale, 0, 128 - centre[0] * scale, 0, scale,
                                                         128 - centre[1] * scale), Image.BILINEAR, fillcolor=255)
        else:
            one, two = placed(at("x1", 0.0, True), at("y1", 0.0, False)), placed(at("x2", 1.0, True),
                                                                                at("y2", 0.0, False))
            dx, dy = two[0] - one[0], two[1] - one[1]
            length = dx * dx + dy * dy or 1e-9
            pad = 8192
            ramp = Image.new("L", (pad * 2 + 256, 1))
            ramp.putdata([0] * pad + list(range(256)) + [255] * pad)
            a, b = 255 * dx / length, 255 * dy / length
            steps_ = ramp.transform(size, Image.AFFINE, (a, b, pad - (one[0] * a + one[1] * b), 0, 0, 0),
                                    Image.BILINEAR)
        table = self.table()
        return Image.merge("RGBA", [steps_.point([entry[channel] for entry in table]) for channel in range(4)])


# -- the drawing -------------------------------------------------------------------------------------------------------

class Drawing:
    """An SVG read once: its size, its shapes in order, and what in it was left out."""

    def __init__(self, text: str):
        if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
            raise NotDrawn("A drawing may not declare a document type or entities.")
        try:
            self.root = ET.fromstring(text.strip())
        except ET.ParseError as wrong:
            raise NotDrawn(f"The SVG is not well formed: {wrong}.") from None
        if local(self.root.tag) != "svg":
            raise NotDrawn("The drawing must be one <svg> element.")
        box = [float(v) for v in NUMBERS.findall(self.root.get("viewBox") or "")]
        if len(box) == 4 and box[2] > 0 and box[3] > 0:
            self.left, self.top, self.width, self.height = box
        else:
            self.left = self.top = 0.0
            self.width, self.height = number(self.root.get("width"), 512), number(self.root.get("height"), 512)
        if not 0 < self.width <= 100_000 or not 0 < self.height <= 100_000 or \
                not 0.004 <= self.width / self.height <= 250:
            raise NotDrawn("The drawing's size is not one that can be painted.")
        self.gradients: dict[str, Gradient] = {}
        self.left_out: dict[str, None] = {}
        self.count = 0
        for element in self.root.iter():
            kind = local(element.tag)
            if kind in ("linearGradient", "radialGradient") and element.get("id"):
                self.gradients[element.get("id")] = Gradient(element, kind == "radialGradient")
        if sum(1 for _ in self.root.iter()) > ELEMENTS_MOST:
            raise NotDrawn(f"The drawing has more than {ELEMENTS_MOST} elements: a logo is simpler than that.")

    def styled(self, element: ET.Element, inherited: dict[str, str]) -> dict[str, str]:
        own = dict(inherited)
        own.pop("opacity", None)
        own.pop("transform", None)
        for name in ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "fill-rule",
                     "fill-opacity", "stroke-opacity", "opacity", "font-size", "font-weight", "text-anchor",
                     "letter-spacing", "stroke-dasharray"):
            if element.get(name) is not None:
                own[name] = element.get(name)
        for part in (element.get("style") or "").split(";"):
            if ":" in part:
                name, value = part.split(":", 1)
                own[name.strip()] = value.strip()
        return own

    def painted(self, width: int, background: tuple[int, int, int, int] | None = None) -> Image.Image:
        scale = width / self.width * OVERSAMPLE
        size = (max(1, round(self.width * scale)), max(1, round(self.height * scale)))
        canvas = Image.new("RGBA", size, background or (0, 0, 0, 0))
        base = (scale, 0, 0, scale, -self.left * scale, -self.top * scale)
        self.points = 0
        self.walk(self.root, canvas, base, {}, 1.0)
        return canvas.resize((max(1, round(size[0] / OVERSAMPLE)), max(1, round(size[1] / OVERSAMPLE))),
                             Image.LANCZOS)

    def walk(self, element: ET.Element, canvas: Image.Image, m: tuple, inherited: dict, shown: float) -> None:
        for child in element:
            kind = local(child.tag)
            if kind in ("defs", "title", "desc", "metadata", "linearGradient", "radialGradient", "stop"):
                continue
            if kind in LEFT_OUT or (kind not in SHAPES and kind not in ("g", "svg")):
                if kind:
                    self.left_out.setdefault(kind)
                continue
            style = self.styled(child, inherited)
            own = times(m, transform(child.get("transform")))
            opacity = shown * max(0.0, min(1.0, number(style.get("opacity"), 1.0)))
            if child.get("display") == "none" or style.get("display") == "none":
                continue
            if kind in ("g", "svg"):
                self.walk(child, canvas, own, style, opacity)
            elif kind == "text":
                self.text(child, canvas, own, style, opacity)
            else:
                self.shape(child, kind, canvas, own, style, opacity)

    def paint(self, value: Any, patch: tuple[int, int], box, m: tuple, origin, opacity: float):
        """A paint for a patch: a solid colour, or a gradient's picture; None when there is none."""
        found = colour(value)
        if found is None:
            return None
        if isinstance(found, str):
            gradient = self.gradients.get(found)
            if gradient is None:
                raise NotDrawn(f"A shape is painted with url(#{found[:40]}), and no gradient has that id.")
            picture = gradient.painted(patch, box, m, origin)
            if opacity < 1:
                picture.putalpha(picture.getchannel("A").point(lambda v: round(v * opacity)))
            return picture
        return (*found[:3], round(found[3] * opacity))

    @staticmethod
    def laid(canvas: Image.Image, paint: Any, mask: Image.Image, corner: tuple[int, int]) -> None:
        if isinstance(paint, tuple):
            layer = Image.new("RGBA", mask.size, paint[:3] + (0,))
            layer.putalpha(mask if paint[3] == 255 else mask.point(lambda v: v * paint[3] // 255))
        else:
            layer = paint
            layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
        patch = canvas.crop((corner[0], corner[1], corner[0] + mask.size[0], corner[1] + mask.size[1]))
        patch.alpha_composite(layer)
        canvas.paste(patch, corner)

    def shape(self, element: ET.Element, kind: str, canvas: Image.Image, m: tuple, style: dict, shown: float) -> None:
        k = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0
        runs = runs_of(element, kind, k, self.width, self.height)
        self.points += sum(len(points) for points, _ in runs)
        if self.points > POINTS_MOST:
            raise NotDrawn("The drawing has too many curves and corners to paint: make it simpler.")
        if not runs:
            return
        xs = [p[0] for points, _ in runs for p in points]
        ys = [p[1] for points, _ in runs for p in points]
        box = (min(xs), min(ys), max(xs), max(ys))
        placed = [([moved(m, p) for p in points], closed) for points, closed in runs]
        line = number(style.get("stroke-width"), 1.0) * k if colour_or_none(style.get("stroke")) else 0.0
        px = [p[0] for points, _ in placed for p in points]
        py = [p[1] for points, _ in placed for p in points]
        left, top = max(0, int(min(px) - line - 2)), max(0, int(min(py) - line - 2))
        right, bottom = min(canvas.width, int(max(px) + line + 3)), min(canvas.height, int(max(py) + line + 3))
        if right <= left or bottom <= top:
            return
        patch, corner = (right - left, bottom - top), (left, top)
        here = [([(x - left, y - top) for x, y in points], closed) for points, closed in placed]
        fill = self.paint(style.get("fill", "#000000"), patch, box, m, corner,
                          shown * max(0.0, min(1.0, number(style.get("fill-opacity"), 1.0))))
        if fill is not None and kind != "line":
            self.laid(canvas, fill, filled([points for points, _ in here], patch,
                                           str(style.get("fill-rule") or "nonzero")), corner)
        if line > 0:
            stroke = self.paint(style.get("stroke"), patch, box, m, corner,
                                shown * max(0.0, min(1.0, number(style.get("stroke-opacity"), 1.0))))
            if stroke is not None:
                dashes = [float(v) * k for v in NUMBERS.findall(str(style.get("stroke-dasharray") or ""))]
                lines = dashed(here, dashes) if len(dashes) >= 2 and min(dashes[:2]) > 0 else here
                self.laid(canvas, stroke, stroked(lines, patch, line, str(style.get("stroke-linecap") or "butt"),
                                                  str(style.get("stroke-linejoin") or "miter")), corner)

    def text(self, element: ET.Element, canvas: Image.Image, m: tuple, style: dict, shown: float) -> None:
        words = " ".join("".join(element.itertext()).split())
        if not words:
            return
        found = colour(style.get("fill", "#000000"))
        if found is None or isinstance(found, str):
            found = (0, 0, 0, 255) if isinstance(found, str) else None
        if found is None:
            return
        k = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0
        size = number(style.get("font-size"), 16.0) * k
        gap = number(style.get("letter-spacing"), 0.0) * k
        bold = str(style.get("font-weight") or "").strip().lower() in ("bold", "bolder", "600", "700", "800", "900")
        named = family(words)
        letters = face(named, bold, max(4, int(round(size))))
        # Letters set apart are drawn one by one; otherwise the text is drawn whole, so its letters sit as the
        # font means them to and, in Arabic, join.
        apart = gap != 0 and named == "lato"
        widths = [letters.getlength(letter) for letter in words] if apart else [letters.getlength(words)]
        total = sum(widths) + (gap * max(0, len(widths) - 1) if apart else 0.0)
        x, y = moved(m, (number(element.get("x"), of=self.width), number(element.get("y"), of=self.height)))
        anchor = str(style.get("text-anchor") or "start")
        x -= total / 2 if anchor == "middle" else total if anchor == "end" else 0
        paint = (*found[:3], round(found[3] * shown * max(0.0, min(1.0, number(style.get("fill-opacity"), 1.0)))))
        left, top = int(x - size * 0.3), int(y - size * 1.25)
        right, bottom = int(x + total + size * 0.3) + 1, int(y + size * 0.5) + 1
        left, top, right, bottom = max(0, left), max(0, top), min(canvas.width, right), min(canvas.height, bottom)
        if right <= left or bottom <= top:
            return
        layer = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        at = x - left
        for piece, wide in zip(words if apart else [words], widths):
            draw.text((at, y - top), piece, font=letters, fill=paint, anchor="ls")
            at += wide + gap
        patch = canvas.crop((left, top, right, bottom))
        patch.alpha_composite(layer)
        canvas.paste(patch, (left, top))

    # -- the same drawing, written out with nothing in it but what is painted --------------------------------------

    KEPT = {"viewBox", "width", "height", "d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
            "points", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "fill-rule",
            "fill-opacity", "stroke-opacity", "opacity", "transform", "id", "offset", "stop-color", "stop-opacity",
            "gradientUnits", "font-size", "font-weight", "text-anchor", "letter-spacing", "font-family",
            "stroke-dasharray"}
    WRITTEN = SHAPES | {"svg", "g", "defs", "linearGradient", "radialGradient", "stop", "title"}

    def written(self) -> str:
        """The drawing as SVG holding only the elements and attributes this reads: no script, no link, no style
        sheet, nothing fetched by whoever opens it."""
        def copy(element: ET.Element) -> ET.Element | None:
            kind = local(element.tag)
            if kind not in self.WRITTEN:
                return None
            made = ET.Element(kind, {name: value for name, value in element.attrib.items()
                                     if name in self.KEPT and "url(" not in value.replace("url(#", "")
                                     and "javascript" not in value.lower()})
            if kind in ("text", "title"):
                made.text = " ".join("".join(element.itertext()).split())
                return made
            for child in element:
                kept = copy(child)
                if kept is not None:
                    made.append(kept)
            return made
        root = copy(self.root)
        root.set("xmlns", "http://www.w3.org/2000/svg")
        if "viewBox" not in root.attrib:
            root.set("viewBox", f"0 0 {self.width:g} {self.height:g}")
        for element in root.iter("text"):
            element.set("font-family", "Lato, Helvetica, Arial, sans-serif")
        return ET.tostring(root, encoding="unicode") + "\n"


def colour_or_none(value: Any):
    try:
        return colour(value)
    except NotDrawn:
        return None
