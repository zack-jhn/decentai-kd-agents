"""What every diagram is made with: letters measured and wrapped, colours by theme, and SVG written a piece at a
time. The SVG holds only what the painter (``vector.py``) reads, so what is written is what is painted."""

from __future__ import annotations

import re
from html import escape
from typing import Any

from .faces import NotDrawn, family, measured

#: One colour to a series, in turn: told apart by people who see colour differently too.
SERIES = ["#2563EB", "#F59E0B", "#10B981", "#EF4444", "#8B5CF6", "#06B6D4", "#EC4899", "#84CC16", "#F97316",
          "#64748B"]
#: The same, lighter, for a dark page.
SERIES_DARK = ["#60A5FA", "#FBBF24", "#34D399", "#F87171", "#A78BFA", "#22D3EE", "#F472B6", "#A3E635", "#FB923C",
               "#94A3B8"]
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
THEMES = {
    "light": {"page": "#FFFFFF", "ink": "#0F172A", "soft": "#475569", "faint": "#94A3B8", "rule": "#E2E8F0",
              "card": "#F8FAFC", "edge": "#64748B", "accent": "#2563EB"},
    "dark": {"page": "#0F172A", "ink": "#F8FAFC", "soft": "#CBD5E1", "faint": "#64748B", "rule": "#1E293B",
             "card": "#1E293B", "edge": "#94A3B8", "accent": "#60A5FA"},
}
#: A node's colour by name: (fill, outline, letters) on a light page, then on a dark one.
TINTS = {
    "blue": (("#DBEAFE", "#2563EB", "#1E3A8A"), ("#1E3A8A", "#60A5FA", "#DBEAFE")),
    "green": (("#D1FAE5", "#059669", "#064E3B"), ("#064E3B", "#34D399", "#D1FAE5")),
    "orange": (("#FFEDD5", "#EA580C", "#7C2D12"), ("#7C2D12", "#FB923C", "#FFEDD5")),
    "red": (("#FEE2E2", "#DC2626", "#7F1D1D"), ("#7F1D1D", "#F87171", "#FEE2E2")),
    "purple": (("#EDE9FE", "#7C3AED", "#4C1D95"), ("#4C1D95", "#A78BFA", "#EDE9FE")),
    "teal": (("#CCFBF1", "#0D9488", "#134E4A"), ("#134E4A", "#2DD4BF", "#CCFBF1")),
    "yellow": (("#FEF9C3", "#CA8A04", "#713F12"), ("#713F12", "#FACC15", "#FEF9C3")),
    "gray": (("#F1F5F9", "#64748B", "#1E293B"), ("#1E293B", "#94A3B8", "#F1F5F9")),
}


def tidy(text: Any, most: int = 400) -> str:
    return " ".join(str(text if text is not None else "").split())[:most]


def checked(*texts: str) -> None:
    """Refuses, in words, a text that holds a letter no font here has."""
    for text in texts:
        if text:
            family(text)


def width(text: str, size: float, bold: bool = False) -> float:
    """How wide a line of letters is at a size."""
    return measured(text, size, bold)


def wrapped(text: str, size: float, room: float, most: int = 6, bold: bool = False) -> list[str]:
    """A text as lines no wider than the room; a word wider than the room is cut; past ``most`` lines, the last
    ends in an ellipsis."""
    lines: list[str] = []
    line = ""
    for word in text.split():
        while width(word, size, bold) > room and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and width(word[:cut] + "-", size, bold) > room:
                cut -= 1
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut] + "-")
            word = word[cut:]
        trial = f"{line} {word}".strip()
        if line and width(trial, size, bold) > room:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    if len(lines) > most:
        last = lines[most - 1]
        while last and width(last + "…", size, bold) > room:
            last = last[:-1]
        lines = lines[:most - 1] + [last.rstrip() + "…"]
    return lines or [""]


def fitted(text: str, size: float, room: float, bold: bool = False) -> str:
    """One line, cut to the room with an ellipsis when it is too long."""
    if width(text, size, bold) <= room:
        return text
    while text and width(text + "…", size, bold) > room:
        text = text[:-1]
    return text.rstrip() + "…"


def n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Svg:
    """A drawing being written: each call adds one thing, in the order they are to be painted."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        #: How much of what is added next is seen, from 0 to 1: an animation's way of bringing a thing in.
        self.fade = 1.0

    def rect(self, x, y, w, h, fill="none", rx=0.0, stroke="none", line=1.0, opacity=1.0, dash="") -> None:
        self.parts.append(f'<rect x="{n(x)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" rx="{n(rx)}" fill="{fill}"'
                          + self._line(stroke, line, dash) + self._seen(opacity) + "/>")

    def circle(self, cx, cy, r, fill="none", stroke="none", line=1.0, opacity=1.0) -> None:
        self.parts.append(f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{n(r)}" fill="{fill}"'
                          + self._line(stroke, line, "") + self._seen(opacity) + "/>")

    def polygon(self, points, fill="none", stroke="none", line=1.0, opacity=1.0, join="round") -> None:
        self.parts.append(f'<polygon points="{" ".join(f"{n(x)},{n(y)}" for x, y in points)}" fill="{fill}"'
                          + self._line(stroke, line, "") + f' stroke-linejoin="{join}"' + self._seen(opacity)
                          + "/>")

    def path(self, d, fill="none", stroke="none", line=1.0, opacity=1.0, dash="", cap="round", rule="") -> None:
        self.parts.append(f'<path d="{d}" fill="{fill}"' + self._line(stroke, line, dash)
                          + f' stroke-linecap="{cap}" stroke-linejoin="round"'
                          + (f' fill-rule="{rule}"' if rule else "") + self._seen(opacity) + "/>")

    def line(self, x1, y1, x2, y2, stroke, line=1.0, dash="", opacity=1.0, cap="butt") -> None:
        self.parts.append(f'<line x1="{n(x1)}" y1="{n(y1)}" x2="{n(x2)}" y2="{n(y2)}"'
                          + self._line(stroke, line, dash) + f' stroke-linecap="{cap}"' + self._seen(opacity)
                          + "/>")

    def text(self, x, y, text, size, fill, anchor="middle", bold=False, opacity=1.0) -> None:
        """One line of letters: ``y`` is the middle of its capitals, which is how a label is placed in a box."""
        self.parts.append(f'<text x="{n(x)}" y="{n(y + size * 0.36)}" font-size="{n(size)}" fill="{fill}" '
                          f'text-anchor="{anchor}" font-family="Lato, Helvetica, Arial, sans-serif"'
                          + (' font-weight="700"' if bold else "") + self._seen(opacity)
                          + f">{escape(text)}</text>")

    def lines(self, x, y, lines, size, fill, anchor="middle", bold=False, leading=1.32) -> None:
        """Several lines, centred on ``y`` together."""
        top = y - (len(lines) - 1) * size * leading / 2
        for number, line in enumerate(lines):
            self.text(x, top + number * size * leading, line, size, fill, anchor, bold)

    @staticmethod
    def _line(stroke: str, line: float, dash: str) -> str:
        if stroke == "none":
            return ""
        return f' stroke="{stroke}" stroke-width="{n(line)}"' + (f' stroke-dasharray="{dash}"' if dash else "")

    def _seen(self, opacity: float) -> str:
        opacity *= self.fade
        return f' opacity="{n(max(opacity, 0.0))}"' if opacity < 1 else ""

    def done(self, width: float, height: float, page: str | None) -> str:
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n(width)} {n(height)}" '
                f'width="{n(width)}" height="{n(height)}">')
        ground = f'<rect x="0" y="0" width="{n(width)}" height="{n(height)}" fill="{page}"/>' if page else ""
        return head + "\n" + ground + "\n" + "\n".join(self.parts) + "\n</svg>\n"


def headed(svg: Svg, theme: dict, title: str, subtitle: str, room: float, left: float, top: float) -> float:
    """A title and a line under it, at the top left: how far down they reach."""
    y = top
    if title:
        for line in wrapped(title, 22, room, most=2, bold=True):
            svg.text(left, y + 11, line, 22, theme["ink"], anchor="start", bold=True)
            y += 30
    if subtitle:
        for line in wrapped(subtitle, 14, room, most=2):
            svg.text(left, y + 7, line, 14, theme["soft"], anchor="start")
            y += 21
    return y + (14 if y > top else 0)


def colour(asked: Any, turn: int, dark: bool) -> str:
    """The colour of a series or a slice: the one asked for by name or as #RRGGBB, or else the next in turn."""
    asked = str(asked or "").strip()
    if HEX.match(asked):
        return asked.upper()
    if asked in TINTS:
        return TINTS[asked][1 if dark else 0][1]
    return (SERIES_DARK if dark else SERIES)[turn % len(SERIES)]


def light(colour_: str) -> bool:
    """Whether dark letters read better than white ones on a colour."""
    red, green, blue = (int(colour_[at:at + 2], 16) / 255 for at in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.62


def footed(svg: Svg, theme: dict, source: str, left: float, y: float, room: float) -> float:
    """A line of small print under a diagram, saying where its figures are from: how far down it reaches."""
    if not source:
        return y
    svg.text(left, y + 12, fitted(source, 11.5, room), 11.5, theme["faint"], anchor="start")
    return y + 22


def eased(share: float) -> float:
    """A movement that starts fast and settles: where it has got to, a share of the way through its time."""
    share = min(1.0, max(0.0, share))
    return 1 - (1 - share) ** 3


def arrived(progress: float, turn: int, of: int) -> float:
    """How much of the ``turn``-th of ``of`` things is seen, when they come in one after another: the first is
    there from the start and the last is whole at the end."""
    return min(1.0, max(0.0, progress * (of - 1) - turn + 1)) if of > 1 else 1.0
