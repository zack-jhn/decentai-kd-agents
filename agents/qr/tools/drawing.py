"""A QR code drawn: as pixels (PNG) and as shapes (SVG), plain or styled.

A code is a square grid of dark and light modules, with a light margin four modules wide round it, and three
large "eyes" in its corners that a camera finds it by. A scanner needs three things of a drawing: that dark is
clearly darker than light, that the eyes still look like eyes, and that each module's middle is the colour it
should be. Everything here keeps to those: modules may be rounded or dots, the dark may be any colour or a blend
of two, a logo may sit in the middle (the code is then made with the most error correction, which lets a scanner
rebuild what the logo covers), and a caption or a frame may go round the outside, where they cannot be in the way.
"""

from __future__ import annotations

import io
from html import escape
from typing import Any

import segno
from PIL import Image, ImageDraw

from .faces import face, family, measured
from .payload import NotMade

STYLES = ("classic", "rounded", "dots")
QUIET = 4
OVER = 3                      # each pixel is painted from this many each way, so curves come out smooth
LOGO_SHARE = 0.22             # of the code's width: within what the highest error correction rebuilds
PICTURE_PIXELS_MOST = 40_000_000


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[at:at + 2], 16) for at in (1, 3, 5))      # type: ignore[return-value]


def light_of(colour: str) -> float:
    parts = [part / 255 for part in rgb(colour)]
    red, green, blue = (part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, two: str) -> float:
    lighter, darker = sorted((light_of(one), light_of(two)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Code:
    """What is to be drawn: the grid, and how it should look."""

    def __init__(self, text: str, style: str, color: str, color2: str, background: str, with_logo: bool):
        self.dark, self.dark2 = color.upper(), (color2 or color).upper()
        self.ground = None if background == "transparent" else background.upper()
        against = self.ground or "#FFFFFF"
        for tint in {self.dark, self.dark2}:
            if light_of(tint) >= light_of(against):
                raise NotMade("The code must be darker than its background: a light code on a dark ground is one "
                              "many phones do not read. Swap the colours.")
            if contrast(tint, against) < 3.5:
                raise NotMade(f"{tint} on {against} has too little contrast to scan reliably. Use a darker colour "
                              f"for the code or a lighter background.")
        # A styled code or one with a logo is made sturdier, so what the style takes away a scanner can rebuild.
        level = "h" if with_logo else "q" if style != "classic" else "m"
        try:
            made = segno.make(text, error=level, micro=False, boost_error=True)
        except segno.DataOverflowError:
            raise NotMade(f"That is more than a QR code holds ({len(text.encode('utf-8')):,} bytes"
                          + (" with room kept for the logo" if with_logo else "") + "). Shorten it: a link to the "
                          "full text is the usual way.") from None
        self.grid = [list(row) for row in made.matrix]
        self.size = len(self.grid)
        self.version, self.level = int(made.version), str(made.error)
        self.style = style
        eyes = [(0, 0), (self.size - 7, 0), (0, self.size - 7)]
        self.eyes = eyes
        self.in_eye = {(x + dx, y + dy) for x, y in eyes for dx in range(7) for dy in range(7)}

    def on(self, x: int, y: int) -> bool:
        return 0 <= x < self.size and 0 <= y < self.size and bool(self.grid[y][x])

    def cleared(self, share: float) -> tuple[int, int] | None:
        """Makes room in the middle for a logo: the first and last module of the square cleared."""
        side = max(3, round(self.size * share))
        side += (self.size - side) % 2
        first = (self.size - side) // 2
        for y in range(first, first + side):
            for x in range(first, first + side):
                self.grid[y][x] = 0
        return first, first + side - 1


def corners(code: Code, x: int, y: int) -> tuple[bool, bool, bool, bool]:
    """Which corners of a module are rounded in the rounded style: those with no dark module beside them, so
    neighbours run together into one shape with soft ends."""
    up, down, left, right = code.on(x, y - 1), code.on(x, y + 1), code.on(x - 1, y), code.on(x + 1, y)
    return (not up and not left, not up and not right, not down and not right, not down and not left)


def laid(code: Code, width: int, caption: str, frame: bool) -> dict[str, float]:
    """Where everything goes, in pixels: the code's corner and module size, the caption, the frame, the whole.
    The code sits in a square as wide as the picture; a caption adds a band under it."""
    pad = round(width * 0.045) if frame else 0
    inner = width - 2 * pad
    cell = inner / (code.size + 2 * QUIET)
    if code.style == "classic":
        cell = max(1, int(cell))                       # whole pixels, so every square has sharp edges
    side = cell * (code.size + 2 * QUIET)
    size = max(12.0, width * 0.058)
    if caption:
        while measured(caption, size, True) > inner - size and size > 9:
            size -= 1
    band = size * 1.9 if caption else 0.0
    height = pad + inner + band + (pad if frame else size * 0.3 if caption else 0)
    return {"cell": cell, "left": (width - side) / 2, "top": pad + (inner - side) / 2, "side": side, "pad": pad,
            "size": size, "text_y": pad + inner + band * 0.42, "height": round(height), "width": width}


def painted(code: Code, width: int, caption: str, frame: bool, logo: bytes | None) -> tuple[bytes, int, int]:
    at = laid(code, width, caption, frame)
    over = 1 if code.style == "classic" and not frame else OVER
    wide, tall = int(at["width"] * over), int(at["height"] * over)
    cell, left, top = at["cell"] * over, at["left"] * over, at["top"] * over
    mask = Image.new("L", (wide, tall), 0)
    draw = ImageDraw.Draw(mask)

    def spot(x: int, y: int) -> tuple[float, float]:
        return left + (x + QUIET) * cell, top + (y + QUIET) * cell

    hole = code.cleared(LOGO_SHARE) if logo else None
    for y in range(code.size):
        for x in range(code.size):
            if not code.grid[y][x] or (x, y) in code.in_eye:
                continue
            px, py = spot(x, y)
            if code.style == "classic":
                draw.rectangle((px, py, px + cell - 1, py + cell - 1), fill=255)
            elif code.style == "dots":
                inset = cell * 0.06
                draw.ellipse((px + inset, py + inset, px + cell - inset, py + cell - inset), fill=255)
            else:
                # Whole pixels, and a radius a little under half the side: neighbours then meet without a seam.
                x0, y0, x1, y1 = round(px), round(py), round(px + cell), round(py + cell)
                draw.rounded_rectangle((x0, y0, x1, y1), radius=max(0, min(x1 - x0, y1 - y0) // 2 - 1), fill=255,
                                       corners=corners(code, x, y))
    for x, y in code.eyes:
        px, py = spot(x, y)
        if code.style == "classic":
            draw.rectangle((px, py, px + 7 * cell - 1, py + 7 * cell - 1), fill=255)
            draw.rectangle((px + cell, py + cell, px + 6 * cell - 1, py + 6 * cell - 1), fill=0)
            draw.rectangle((px + 2 * cell, py + 2 * cell, px + 5 * cell - 1, py + 5 * cell - 1), fill=255)
        else:
            # Rounded no further than leaves the middle of every corner module dark: a scanner checks those.
            draw.rounded_rectangle((px, py, px + 7 * cell, py + 7 * cell), radius=cell * 1.6, fill=255)
            draw.rounded_rectangle((px + cell, py + cell, px + 6 * cell, py + 6 * cell), radius=cell * 0.8, fill=0)
            if code.style == "dots":
                draw.ellipse((px + 2 * cell, py + 2 * cell, px + 5 * cell, py + 5 * cell), fill=255)
            else:
                draw.rounded_rectangle((px + 2 * cell, py + 2 * cell, px + 5 * cell, py + 5 * cell),
                                       radius=cell * 0.9, fill=255)
    if frame:
        line = max(2.0, at["width"] * 0.012) * over
        half = line / 2
        draw.rounded_rectangle((half, half, wide - half, tall - half), radius=at["width"] * 0.07 * over,
                               outline=255, width=round(line))
    if caption:
        letters = face(family(caption), True, max(4, round(at["size"] * over)))
        draw.text((wide / 2, at["text_y"] * over), caption, font=letters, fill=255, anchor="mm")

    # The dark, one colour or a blend of two from corner to corner, laid through the mask onto the ground.
    if code.dark2 != code.dark:
        down = Image.linear_gradient("L").resize((wide, tall))
        ramp = Image.blend(down.transpose(Image.Transpose.ROTATE_90).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                           .resize((wide, tall)), down, 0.5)          # 0 at the top left, 255 at the bottom right
        ramp = ramp.point(lambda value: min(255, max(0, round((value - 40) * 255 / 175))))
        ink = Image.composite(Image.new("RGB", (wide, tall), rgb(code.dark2)),
                              Image.new("RGB", (wide, tall), rgb(code.dark)), ramp)
    else:
        ink = Image.new("RGB", (wide, tall), rgb(code.dark))
    page = Image.new("RGBA", (wide, tall), (*rgb(code.ground), 255) if code.ground else (0, 0, 0, 0))
    page.paste(ink, (0, 0), mask)
    if over > 1:
        page = page.resize((int(at["width"]), int(at["height"])), Image.LANCZOS)
    if logo and hole:
        placed(page, logo, at, hole, code)
    held = io.BytesIO()
    (page if code.ground is None else page.convert("RGB")).save(held, "PNG", optimize=True)
    return held.getvalue(), page.width, page.height


def placed(page: Image.Image, logo: bytes, at: dict[str, float], hole: tuple[int, int], code: Code) -> None:
    """The logo set in the room cleared for it, with a module of clear ground round it."""
    try:
        with Image.open(io.BytesIO(logo)) as opened:
            if opened.width * opened.height > PICTURE_PIXELS_MOST:
                raise NotMade("The logo is too large a picture; make it smaller first.")
            picture = opened.convert("RGBA")
    except NotMade:
        raise
    except Exception:
        raise NotMade("The logo is not a picture this agent can read (PNG, JPEG, WebP, GIF).") from None
    first, last = hole
    left = at["left"] + (first + QUIET + 1) * at["cell"]
    top = at["top"] + (first + QUIET + 1) * at["cell"]
    room = (last - first - 1) * at["cell"]
    scale = min(room / picture.width, room / picture.height)
    picture = picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))),
                             Image.LANCZOS)
    page.alpha_composite(picture, (round(left + (room - picture.width) / 2), round(top + (room - picture.height) / 2)))


def written(code: Code, width: int, caption: str, frame: bool) -> tuple[bytes, int, int]:
    """The same drawing as SVG: shapes and, for a caption, text."""
    at = laid(code, width, caption, frame)
    cell, left, top = at["cell"], at["left"], at["top"]
    blend = code.dark2 != code.dark
    ink = "url(#ink)" if blend else code.dark
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n(at["width"])} {n(at["height"])}" '
             f'width="{n(at["width"])}" height="{n(at["height"])}">']
    if blend:
        parts.append(f'<defs><linearGradient id="ink" gradientUnits="userSpaceOnUse" x1="0" y1="0" '
                     f'x2="{n(at["width"])}" y2="{n(at["height"])}"><stop offset="0.2" stop-color="{code.dark}"/>'
                     f'<stop offset="0.8" stop-color="{code.dark2}"/></linearGradient></defs>')
    if code.ground:
        parts.append(f'<rect width="{n(at["width"])}" height="{n(at["height"])}" fill="{code.ground}"/>')

    def spot(x: int, y: int) -> tuple[float, float]:
        return left + (x + QUIET) * cell, top + (y + QUIET) * cell

    d = []
    for y in range(code.size):
        for x in range(code.size):
            if not code.grid[y][x] or (x, y) in code.in_eye:
                continue
            px, py = spot(x, y)
            if code.style == "classic":
                d.append(f"M{n(px)},{n(py)}h{n(cell)}v{n(cell)}h{n(-cell)}z")
            elif code.style == "dots":
                r = cell * 0.44
                d.append(f"M{n(px + cell / 2 - r)},{n(py + cell / 2)}a{n(r)},{n(r)} 0 1,0 {n(2 * r)},0"
                         f"a{n(r)},{n(r)} 0 1,0 {n(-2 * r)},0z")
            else:
                tl, tr, br, bl = (cell * 0.48 if rounded else 0 for rounded in corners(code, x, y))
                d.append(f"M{n(px + tl)},{n(py)}H{n(px + cell - tr)}" + (f"a{n(tr)},{n(tr)} 0 0,1 {n(tr)},{n(tr)}" if tr else "")
                         + f"V{n(py + cell - br)}" + (f"a{n(br)},{n(br)} 0 0,1 {n(-br)},{n(br)}" if br else "")
                         + f"H{n(px + bl)}" + (f"a{n(bl)},{n(bl)} 0 0,1 {n(-bl)},{n(-bl)}" if bl else "")
                         + f"V{n(py + tl)}" + (f"a{n(tl)},{n(tl)} 0 0,1 {n(tl)},{n(-tl)}" if tl else "") + "z")
    parts.append(f'<path fill="{ink}" d="{"".join(d)}"/>')
    soft = code.style != "classic"
    for x, y in code.eyes:
        px, py = spot(x, y)
        parts.append(f'<rect x="{n(px + cell / 2)}" y="{n(py + cell / 2)}" width="{n(6 * cell)}" height="{n(6 * cell)}" '
                     f'rx="{n(cell * 1.1 if soft else 0)}" fill="none" stroke="{ink}" stroke-width="{n(cell)}"/>')
        parts.append(f'<rect x="{n(px + 2 * cell)}" y="{n(py + 2 * cell)}" width="{n(3 * cell)}" height="{n(3 * cell)}" '
                     f'rx="{n(cell * 1.5 if code.style == "dots" else cell * 0.9 if soft else 0)}" fill="{ink}"/>')
    if frame:
        line = max(2.0, at["width"] * 0.012)
        parts.append(f'<rect x="{n(line / 2)}" y="{n(line / 2)}" width="{n(at["width"] - line)}" '
                     f'height="{n(at["height"] - line)}" rx="{n(at["width"] * 0.07)}" fill="none" stroke="{ink}" '
                     f'stroke-width="{n(line)}"/>')
    if caption:
        parts.append(f'<text x="{n(at["width"] / 2)}" y="{n(at["text_y"] + at["size"] * 0.36)}" font-size="{n(at["size"])}" '
                     f'font-weight="700" text-anchor="middle" font-family="Lato, Helvetica, Arial, sans-serif" '
                     f'fill="{ink}">{escape(caption)}</text>')
    return ("\n".join(parts) + "\n</svg>\n").encode("utf-8"), int(at["width"]), int(at["height"])
