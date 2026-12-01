"""A deck, built slide by slide into a PowerPoint file.

The caller says what each slide says and which layout it is; everything a designer would decide is decided here:
where things sit on a 16:9 page, how large the letters are so the text fits its box, the colours of a theme, the
styling of a table and of a chart. Charts and tables are real ones, which can be edited in PowerPoint, Keynote or
Google Slides, and every slide's title is a real title, so the outline and a screen reader find it.
"""

from __future__ import annotations

import io
import math
import unicodedata
import zipfile
from typing import Any

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_MARKER_STYLE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

WIDE, TALL = 13.333, 7.5
EDGE = 0.75                      # the margin at either side, in inches
FACE = "Arial"                   # on every machine, so a deck looks the same wherever it is opened
SLIDES_MOST = 40
LAYOUTS = ("section", "bullets", "text", "two_columns", "numbers", "steps", "quote", "table", "chart", "image",
           "closing")
CHARTS = ("bar", "horizontal_bar", "stacked_bar", "line", "pie", "donut")
THEMES: dict[str, dict[str, Any]] = {
    "paper": dict(bg="FFFFFF", ink="0F172A", soft="475569", faint="94A3B8", rule="E2E8F0", card="F1F5F9",
                  accent="2563EB", cover="0F172A", on_cover="FFFFFF", cover_soft="CBD5E1"),
    "midnight": dict(bg="0B1220", ink="F8FAFC", soft="CBD5E1", faint="64748B", rule="1E293B", card="14203A",
                     accent="38BDF8", cover="020617", on_cover="FFFFFF", cover_soft="94A3B8"),
    "forest": dict(bg="FBFAF5", ink="1C2B24", soft="4B5F55", faint="93A39A", rule="E3E6DC", card="EEF2E6",
                   accent="1B7F5C", cover="14342B", on_cover="F6F4EA", cover_soft="B7CBBE"),
    "sunset": dict(bg="FFFBF7", ink="2B1B2E", soft="6B5560", faint="B3A3A8", rule="F1E4DC", card="FBEEE6",
                   accent="E4572E", cover="3B1F3F", on_cover="FFF4EC", cover_soft="E6C7C0"),
    "royal": dict(bg="FFFFFF", ink="1E1B4B", soft="4C4A73", faint="A5A3C2", rule="E4E2F5", card="F2F0FD",
                  accent="6D28D9", cover="2E1065", on_cover="FFFFFF", cover_soft="C4B5FD"),
    "mono": dict(bg="FFFFFF", ink="111111", soft="555555", faint="9A9A9A", rule="E5E5E5", card="F4F4F4",
                 accent="111111", cover="111111", on_cover="FFFFFF", cover_soft="BDBDBD"),
}
#: A chart's series after the first, which takes the theme's accent: those too like the accent are passed over.
SERIES = ["F59E0B", "10B981", "EF4444", "8B5CF6", "06B6D4", "EC4899", "3B82F6", "84CC16", "64748B", "F97316",
          "14B8A6", "A16207"]
GREYS = ["111111", "9CA3AF", "4B5563", "D1D5DB", "6B7280", "374151", "BDBDBD", "1F2937"]
PICTURE_PIXELS_MOST = 40_000_000
FIXED_TIME = (2020, 1, 1, 0, 0, 0)


class NotMade(Exception):
    """A deck that cannot be made as asked; its words say why."""


def tidy(text: Any, most: int = 2000) -> str:
    return " ".join(str(text if text is not None else "").split())[:most]


def rgb(colour: str) -> RGBColor:
    return RGBColor.from_string(colour.lstrip("#").upper())


def mixed(one: str, two: str, share: float) -> str:
    """A colour between two: ``share`` of the way from the first to the second."""
    a, b = (int(one[i:i + 2], 16) for i in (0, 2, 4)), (int(two[i:i + 2], 16) for i in (0, 2, 4))
    return "".join(f"{round(x + (y - x) * share):02X}" for x, y in zip(a, b))


def apart(one: str, two: str) -> float:
    """How unlike two colours are, as the distance between them."""
    return math.dist([int(one[i:i + 2], 16) for i in (0, 2, 4)], [int(two[i:i + 2], 16) for i in (0, 2, 4)])


def light_of(colour: str) -> float:
    """How light a colour is, from 0 to 1, as the eye weighs red, green and blue."""
    parts = [int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    red, green, blue = (part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, two: str) -> float:
    lighter, darker = sorted((light_of(one), light_of(two)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def dark(colour: str) -> bool:
    red, green, blue = (int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue < 0.55


def right_to_left(text: str) -> bool:
    """Whether a text is mostly in a script written right to left."""
    ways = [unicodedata.bidirectional(letter) for letter in text if letter.isalpha()]
    return bool(ways) and sum(1 for way in ways if way in ("R", "AL")) * 2 > len(ways)


#: Arial's own line, in ems: what "single spacing" is a multiple of.
LINE = 1.15
NARROW, SLIM, BROAD = set("ijl.,:;'!|` "), set("ftrI()[]-/\\\"*"), set("mwMW%@")


def ems(text: str, bold: bool = False) -> float:
    """About how wide a text is in Arial, in ems: near enough to say how many lines it takes."""
    total = 0.0
    for letter in text:
        if letter in NARROW:
            total += 0.27
        elif letter in SLIM:
            total += 0.34
        elif letter in BROAD:
            total += 0.88
        elif letter.isdigit() or letter in "$\u00a3\u20ac+=<>~#":
            total += 0.56
        elif unicodedata.east_asian_width(letter) in ("W", "F"):
            total += 1.0
        elif letter.isupper():
            total += 0.7
        else:
            total += 0.54
    return total * (1.06 if bold else 1.0)


def lines_of(text: str, size: float, room: float, bold: bool = False) -> int:
    """About how many lines a text takes at a size, in points, in a box so many inches wide."""
    wide, across = ems(text, bold) * size, room * 72
    if wide <= across * 0.97:
        return 1
    # A wrapped line ends where a word does, so on average it is half a word short of the box.
    return max(2, math.ceil(wide / max(across - 1.7 * size, size * 3)))


def tall_of(text: str, size: float, room: float, bold: bool = False, leading: float = 1.2) -> float:
    """About how tall a text is, in inches."""
    return lines_of(text, size, room, bold) * size * LINE * leading / 72


def fitted(texts: list[str], room: float, tall: float, sizes: tuple[float, ...], bold: bool = False,
           leading: float = 1.2, between: float = 0.5) -> float:
    """The largest of the sizes at which the paragraphs fit a box ``room`` by ``tall`` inches; the smallest if
    none does."""
    for size in sizes:
        if overflow(texts, room, tall, size, bold, leading, between) <= 1.0:
            return size
    return sizes[-1]


def overflow(texts: list[str], room: float, tall: float, size: float, bold: bool = False, leading: float = 1.2,
             between: float = 0.5) -> float:
    """How full a box is with the paragraphs at a size: over 1 is more than it holds."""
    height = sum(lines_of(text, size, room, bold) * size * LINE * leading for text in texts) + \
        max(0, len(texts) - 1) * size * between
    return height / (tall * 72)


def one_line(text: str, room: float, sizes: tuple[float, ...], bold: bool = False) -> float:
    """The largest of the sizes at which a text stays on one line of a box ``room`` inches wide."""
    return next((size for size in sizes if ems(text, bold) * size <= room * 72 * 0.94), sizes[-1])


def given_accent(accent: str) -> bool:
    return accent != THEMES["mono"]["accent"]


class Deck:
    def __init__(self, title: str, theme: str = "paper", accent: str = "", footer: str = ""):
        self.theme = dict(THEMES[theme])
        if accent:
            self.theme["accent"] = accent.lstrip("#").upper()
        self.on_accent = "FFFFFF" if dark(self.theme["accent"]) else "111111"
        accent = self.theme["accent"]
        # On the cover's dark ground an accent as dark as the ground would not be seen.
        cover, paler = self.theme["cover"], mixed(accent, "FFFFFF", 0.5)
        self.theme["cover_accent"] = accent if contrast(accent, cover) >= 3 else \
            paler if contrast(paler, cover) >= 3 else self.theme["on_cover"]
        self.series = GREYS if theme == "mono" and not given_accent(accent) else \
            [accent] + [colour for colour in SERIES if apart(colour, accent) > 100]
        self.footer = footer
        self.made = Presentation()
        self.made.slide_width, self.made.slide_height = Inches(WIDE), Inches(TALL)
        self.made.core_properties.title = title
        self.count = 0
        self.warnings: list[str] = []

    # -- the pieces every layout is made of --------------------------------------------------------------------------

    def page(self, ground: str, title: str) -> Any:
        """A new slide with its ground and its title set; where the title goes is each layout's to say."""
        slide = self.made.slides.add_slide(self.made.slide_layouts[5])
        self.count += 1
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = rgb(ground)
        for shape in list(slide.placeholders):
            if shape.placeholder_format.type is not None and shape != slide.shapes.title:
                shape._element.getparent().remove(shape._element)
        slide.shapes.title.text_frame.text = title
        return slide

    def words(self, frame: Any, paragraphs: list[str], size: float, colour: str, bold: bool = False,
              align: Any = PP_ALIGN.LEFT, anchor: Any = MSO_ANCHOR.TOP, leading: float = 1.2, after: float = 0.0,
              italic: bool = False, bullet: str = "", wrap: bool = True) -> None:
        frame.word_wrap = wrap
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = anchor
        body = frame._txBody.find(qn("a:bodyPr"))
        for child in list(body):
            body.remove(child)                      # no shrinking by the program that opens it: the size is set here
        for number, text in enumerate(paragraphs):
            paragraph = frame.paragraphs[0] if number == 0 else frame.add_paragraph()
            for run in list(paragraph.runs):
                run._r.getparent().remove(run._r)
            run = paragraph.add_run()
            run.text = text
            font = run.font
            font.name, font.size, font.bold, font.italic = FACE, Pt(size), bold, italic
            font.color.rgb = rgb(colour)
            rtl = right_to_left(text)
            paragraph.alignment = PP_ALIGN.RIGHT if rtl and align == PP_ALIGN.LEFT else align
            paragraph.line_spacing = leading
            paragraph.space_after = Pt(size * after) if number < len(paragraphs) - 1 else Pt(0)
            paragraph.space_before = Pt(0)
            properties = paragraph._p.get_or_add_pPr()
            if rtl:
                properties.set("rtl", "1")
            if bullet:
                hang = Pt(size * 1.25).emu
                properties.set("marL", str(hang))
                properties.set("indent", str(-hang))
                tint = etree.SubElement(properties, qn("a:buClr"))
                etree.SubElement(tint, qn("a:srgbClr")).set("val", bullet)
                etree.SubElement(properties, qn("a:buFont")).set("typeface", FACE)
                etree.SubElement(properties, qn("a:buChar")).set("char", "•")
            else:
                etree.SubElement(properties, qn("a:buNone"))

    def text(self, slide: Any, x: float, y: float, w: float, h: float, paragraphs: list[str] | str, size: float,
             colour: str, **how: Any) -> Any:
        made = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        self.words(made.text_frame, [paragraphs] if isinstance(paragraphs, str) else paragraphs, size, colour, **how)
        return made

    def block(self, slide: Any, x: float, y: float, w: float, h: float, colour: str, round_: float = 0.0,
              shape: Any = None) -> Any:
        made = slide.shapes.add_shape(shape or (MSO_SHAPE.ROUNDED_RECTANGLE if round_ else MSO_SHAPE.RECTANGLE),
                                      Inches(x), Inches(y), Inches(w), Inches(h))
        made.fill.solid()
        made.fill.fore_color.rgb = rgb(colour)
        made.line.fill.background()
        style = made._element.find(qn("p:style"))
        if style is not None:
            made._element.remove(style)       # the theme's shadow and outline go with it: flat is the design
        if round_ and shape is None:
            made.adjustments[0] = min(0.5, round_ / min(w, h))
        return made

    def titled(self, slide: Any, title: str, subtitle: str = "") -> float:
        """A content slide's head: a short bar, the title, a line under it if given. Where the content starts."""
        t = self.theme
        self.block(slide, EDGE, 0.62, 0.55, 0.07, t["accent"])
        size = fitted([title], WIDE - 2 * EDGE, 1.0, (32, 28, 24, 21), bold=True, leading=1.08)
        if size == 21 and lines_of(title, 21, WIDE - 2 * EDGE, True) > 2:
            self.warnings.append(f"Slide {self.count}: its title is long for a slide; a shorter one reads better.")
        holder = slide.shapes.title
        holder.left, holder.top, holder.width, holder.height = Inches(EDGE), Inches(0.82), Inches(WIDE - 2 * EDGE), Inches(1.0)
        self.words(holder.text_frame, [title], size, t["ink"], bold=True, leading=1.08, anchor=MSO_ANCHOR.TOP)
        down = 0.82 + tall_of(title, size, WIDE - 2 * EDGE, True, 1.08) + 0.08
        if subtitle:
            self.text(slide, EDGE, down, WIDE - 2 * EDGE, 0.4, subtitle, 16, t["soft"])
            down += 0.42
        self.foot(slide)
        return max(down + 0.22, 1.85)

    def foot(self, slide: Any, colour: str = "") -> None:
        tint = colour or self.theme["faint"]
        if self.footer:
            self.text(slide, EDGE, TALL - 0.52, WIDE - 2 * EDGE - 1, 0.25, self.footer, 10.5, tint)
        self.text(slide, WIDE - EDGE - 1, TALL - 0.52, 1, 0.25, str(self.count), 10.5, tint, align=PP_ALIGN.RIGHT)

    def bullets(self, slide: Any, x: float, y: float, w: float, h: float, items: list[str], most: float = 24) -> None:
        sizes = tuple(size for size in (24, 22, 20, 18, 16, 15, 14, 13, 12) if size <= most)
        size = fitted(items, w - 0.35, h, sizes, leading=1.22, between=0.55)
        if overflow(items, w - 0.35, h, size, leading=1.22, between=0.55) > 1.03:
            self.warnings.append(f"Slide {self.count}: there is more text than the slide holds at a readable size; "
                                 f"split it over two slides.")
        elif size < 14 and most >= 18:
            self.warnings.append(f"Slide {self.count}: its bullets had to be set at {size:g} pt to fit, small for a "
                                 f"room; fewer or shorter bullets read better.")
        self.text(slide, x, y, w, h, items, size, self.theme["ink"], leading=1.22, after=0.55,
                  bullet=self.theme["accent"])

    def noted(self, slide: Any, notes: str) -> None:
        if notes:
            slide.notes_slide.notes_text_frame.text = notes

    # -- the layouts ---------------------------------------------------------------------------------------------------

    def cover(self, title: str, subtitle: str, by: str) -> Any:
        t = self.theme
        slide = self.page(t["cover"], title)
        self.block(slide, 0, 0, 0.28, TALL, t["cover_accent"])
        size = fitted([title], 10.6, 3.2, (54, 48, 42, 36, 32, 28), bold=True, leading=1.02)
        holder = slide.shapes.title
        holder.left, holder.top, holder.width, holder.height = Inches(1.0), Inches(1.2), Inches(10.6), Inches(3.3)
        self.words(holder.text_frame, [title], size, t["on_cover"], bold=True, leading=1.02, anchor=MSO_ANCHOR.BOTTOM)
        self.block(slide, 1.0, 4.78, 1.1, 0.08, t["cover_accent"])
        if subtitle:
            self.text(slide, 1.0, 5.12, 10.6, 0.9, subtitle, fitted([subtitle], 10.6, 0.9, (22, 20, 18, 16)), t["cover_soft"])
        if by:
            self.text(slide, 1.0, TALL - 0.95, 10.6, 0.3, by, 13, t["cover_soft"])
        return slide

    def section(self, given: dict[str, Any], number: int) -> Any:
        t = self.theme
        title = given["title"]
        slide = self.page(t["cover"], title)
        self.text(slide, 1.0, 1.9, 4, 1.2, f"{number:02d}", 80, t["cover_accent"], bold=True, leading=1.0)
        size = fitted([title], 10.8, 1.9, (44, 40, 36, 30), bold=True, leading=1.08)
        holder = slide.shapes.title
        holder.left, holder.top, holder.width, holder.height = Inches(1.0), Inches(3.35), Inches(10.8), Inches(1.9)
        self.words(holder.text_frame, [title], size, t["on_cover"], bold=True, leading=1.08)
        if given.get("subtitle"):
            down = 3.35 + tall_of(title, size, 10.8, True, 1.08) + 0.15
            self.text(slide, 1.0, down, 10.8, 0.8, given["subtitle"], 20, t["cover_soft"])
        self.foot(slide, t["cover_soft"])
        return slide

    def bullets_slide(self, given: dict[str, Any]) -> Any:
        slide = self.page(self.theme["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        self.bullets(slide, EDGE, top, WIDE - 2 * EDGE - 0.6, TALL - top - 0.85, given["bullets"])
        return slide

    def text_slide(self, given: dict[str, Any]) -> Any:
        slide = self.page(self.theme["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        paragraphs = given["paragraphs"]
        room, tall = WIDE - 2 * EDGE - 1.6, TALL - top - 0.85
        size = fitted(paragraphs, room, tall, (22, 20, 18, 16, 15, 14, 13), leading=1.32, between=0.7)
        if overflow(paragraphs, room, tall, size, leading=1.32, between=0.7) > 1.03:
            self.warnings.append(f"Slide {self.count}: there is more text than the slide holds at a readable size; "
                                 f"split it over two slides.")
        elif size < 15:
            self.warnings.append(f"Slide {self.count}: its text had to be set at {size:g} pt to fit, small for a "
                                 f"room; a slide carries a few sentences, not a page.")
        self.text(slide, EDGE, top, room, tall, paragraphs, size, self.theme["ink"], leading=1.32, after=0.7)
        return slide

    def two_columns(self, given: dict[str, Any]) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        gap = 0.5
        each = (WIDE - 2 * EDGE - gap) / 2
        tall = TALL - top - 0.85
        for number, side in enumerate((given["left"], given["right"])):
            x = EDGE + number * (each + gap)
            self.block(slide, x, top, each, tall, t["card"], round_=0.14)
            inner = top + 0.32
            if side.get("heading"):
                self.text(slide, x + 0.35, inner, each - 0.7, 0.4, side["heading"], 18,
                          t["accent"] if number == 0 or t["accent"] != t["ink"] else t["ink"], bold=True)
                inner += 0.55
            if side.get("bullets"):
                self.bullets(slide, x + 0.35, inner, each - 0.7, top + tall - inner - 0.3, side["bullets"], most=20)
            elif side.get("text"):
                size = fitted([side["text"]], each - 0.7, top + tall - inner - 0.3, (18, 16, 15, 14, 13, 12), leading=1.3)
                self.text(slide, x + 0.35, inner, each - 0.7, top + tall - inner - 0.3, side["text"], size, t["ink"],
                          leading=1.3)
        return slide

    def numbers(self, given: dict[str, Any]) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        items = given["numbers"]
        gap = 0.4
        each = (WIDE - 2 * EDGE - gap * (len(items) - 1)) / len(items)
        tall = min(3.4, TALL - top - 1.0)
        y = top + (TALL - top - 0.85 - tall) / 2
        most = 66 if len(items) <= 2 else 56 if len(items) == 3 else 46
        size = min(one_line(item["value"], each - 0.7, tuple(s for s in (66, 56, 46, 40, 34, 28, 24, 20) if s <= most),
                            bold=True) for item in items)
        for number, item in enumerate(items):
            x = EDGE + number * (each + gap)
            self.block(slide, x, y, each, tall, t["card"], round_=0.16)
            self.block(slide, x + 0.35, y + 0.4, 0.5, 0.07, t["accent"])
            self.text(slide, x + 0.35, y + 0.65, each - 0.6, 1.3, item["value"], size,
                      t["accent"] if t["accent"] != "111111" else t["ink"], bold=True, leading=1.0,
                      anchor=MSO_ANCHOR.MIDDLE, wrap=False)
            label_size = fitted([item["label"]], each - 0.7, tall - 2.3, (17, 16, 15, 14, 13, 12), leading=1.25)
            self.text(slide, x + 0.35, y + 2.05, each - 0.7, tall - 2.3, item["label"], label_size, t["soft"],
                      leading=1.25)
        return slide

    def steps(self, given: dict[str, Any]) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        items = given["steps"]
        gap = 0.3
        each = (WIDE - 2 * EDGE - gap * (len(items) - 1)) / len(items)
        longest = max((word for item in items for word in item["title"].split()), key=lambda word: ems(word, True))
        head = min([one_line(longest, each - 0.6, (20, 18, 16, 15, 14, 13, 12), bold=True)] +
                   [fitted([item["title"]], each - 0.6, 0.95, (20, 18, 16, 15, 14, 13, 12), bold=True, leading=1.12)
                    for item in items])
        head_tall = max(tall_of(item["title"], head, each - 0.6, True, 1.12) for item in items)
        most = TALL - top - 0.95
        body = next((size for size in (15, 14, 13, 12, 11) if all(
            1.15 + head_tall + 0.12 + tall_of(item.get("text") or " ", size, each - 0.6, False, 1.28) + 0.3 <= most
            for item in items)), 11)
        needed = max(1.15 + head_tall + 0.12 + (tall_of(item["text"], body, each - 0.6, False, 1.28) if item.get("text")
                                                else 0) + 0.3 for item in items)
        if needed > most + 0.05:
            self.warnings.append(f"Slide {self.count}: its steps hold more text than fits; a step is a few words "
                                 f"and a short sentence.")
        tall = min(max(needed, 2.5), most)
        y = top + (TALL - top - 0.85 - tall) / 2
        for number, item in enumerate(items):
            x = EDGE + number * (each + gap)
            self.block(slide, x, y, each, tall, t["card"], round_=0.16)
            disc = self.block(slide, x + 0.3, y + 0.32, 0.58, 0.58, t["accent"], shape=MSO_SHAPE.OVAL)
            self.words(disc.text_frame, [str(number + 1)], 17, self.on_accent, bold=True, align=PP_ALIGN.CENTER,
                       anchor=MSO_ANCHOR.MIDDLE)
            if number < len(items) - 1:
                self.block(slide, x + 1.02, y + 0.595, each + gap - 0.86, 0.03, t["rule"] if gap > 0.25 else t["card"])
            self.text(slide, x + 0.3, y + 1.15, each - 0.6, 0.85, item["title"], head, t["ink"], bold=True, leading=1.12)
            if item.get("text"):
                down = y + 1.15 + max(tall_of(one["title"], head, each - 0.6, True, 1.12) for one in items) + 0.12
                self.text(slide, x + 0.3, down, each - 0.6, y + tall - down - 0.25, item["text"], body, t["soft"],
                          leading=1.28)
        return slide

    def quote(self, given: dict[str, Any]) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given.get("title") or given["quote"][:80])
        holder = slide.shapes.title
        holder.left, holder.top, holder.width, holder.height = Inches(0), Inches(TALL + 0.3), Inches(4), Inches(0.4)
        self.words(holder.text_frame, [given.get("title") or given["quote"][:80]], 12, t["bg"])   # for the outline only
        self.block(slide, EDGE + 0.55, 1.55, 0.09, TALL - 3.4, t["accent"])
        room, tall = WIDE - 2 * EDGE - 2.2, TALL - 3.9
        size = fitted([given["quote"]], room, tall, (40, 36, 32, 28, 24, 21, 18), leading=1.25)
        self.text(slide, EDGE + 1.0, 1.55, room, tall, given["quote"], size, t["ink"], leading=1.25,
                  anchor=MSO_ANCHOR.MIDDLE)
        if given.get("by"):
            self.text(slide, EDGE + 1.0, TALL - 2.05, room, 0.4, given["by"], 16, t["soft"], bold=True)
        self.foot(slide)
        return slide

    def table(self, given: dict[str, Any]) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        columns, rows = given["columns"], given["rows"]
        room = WIDE - 2 * EDGE
        # Each column as wide as its longest cell asks, within the page; a column of figures is set to the right.
        asks = [max([ems(columns[c], True)] + [ems(row[c]) for row in rows]) + 2 for c in range(len(columns))]
        asks = [min(max(ask, 4), 24) for ask in asks]
        widths = [room * ask / sum(asks) for ask in asks]
        figures = [all(self.figure(row[c]) for row in rows if row[c]) and any(row[c] for row in rows)
                   for c in range(len(columns))]
        for size in (16, 15, 14, 13, 12, 11, 10):
            pad = 0.3 if size >= 13 else 0.2
            heights = [pad + 0.28] + [pad + max(lines_of(row[c] or " ", size, widths[c] - 0.34)
                                                 for c in range(len(columns))) * size * LINE / 72 for row in rows]
            if sum(heights) <= TALL - top - 0.8:
                break
        if sum(heights) > TALL - top - 0.8:
            self.warnings.append(f"Slide {self.count}: the table is taller than the slide; give it fewer rows or "
                                 f"shorter cells.")
        made = slide.shapes.add_table(len(rows) + 1, len(columns), Inches(EDGE), Inches(top), Inches(room),
                                      Inches(sum(heights)))
        style = made._element.graphic.graphicData.tbl.tblPr
        for flag in ("firstRow", "bandRow"):
            style.set(flag, "0")
        for child in list(style):
            style.remove(child)
        etree.SubElement(style, qn("a:tableStyleId")).text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"   # no grid
        grid = made.table
        for c, width in enumerate(widths):
            grid.columns[c].width = Inches(width)
        for r, height in enumerate(heights):
            grid.rows[r].height = Inches(height)
        for r in range(len(rows) + 1):
            for c in range(len(columns)):
                cell = grid.cell(r, c)
                cell.fill.solid()
                cell.fill.fore_color.rgb = rgb(t["accent"] if r == 0 else t["card"] if r % 2 == 0 else t["bg"])
                cell.margin_left = cell.margin_right = Inches(0.17)
                cell.margin_top = cell.margin_bottom = Inches(0.06)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                text = columns[c] if r == 0 else rows[r - 1][c]
                self.cell_words(cell.text_frame, text, size if r else size - 0.5, self.on_accent if r == 0 else t["ink"],
                                bold=r == 0 or (c == 0 and not figures[0]),
                                align=PP_ALIGN.RIGHT if figures[c] else PP_ALIGN.LEFT)
        return slide

    def cell_words(self, frame: Any, text: str, size: float, colour: str, bold: bool, align: Any) -> None:
        frame.word_wrap = True
        paragraph = frame.paragraphs[0]
        run = paragraph.add_run()
        run.text = text
        run.font.name, run.font.size, run.font.bold = FACE, Pt(size), bold
        run.font.color.rgb = rgb(colour)
        rtl = right_to_left(text)
        paragraph.alignment = PP_ALIGN.RIGHT if rtl else align
        if rtl:
            paragraph._p.get_or_add_pPr().set("rtl", "1")

    @staticmethod
    def figure(text: str) -> bool:
        stripped = text.strip().lstrip("+-−$€£(").rstrip("%)kKmMbB °")
        return bool(stripped) and stripped.replace(",", "").replace(".", "", 1).replace(" ", "").isdigit()

    def chart(self, given: dict[str, Any]) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        chart = given["chart"]
        kind, names, series = chart["kind"], chart["categories"], chart["series"]
        aside = given.get("bullets") or ([given["text"]] if given.get("text") else [])
        room = WIDE - 2 * EDGE
        round_ = kind in ("pie", "donut")
        wide = room * 0.63 if aside else min(room, 8.6) if round_ else room
        left = EDGE if aside or not round_ else EDGE + (room - wide) / 2
        tall = TALL - top - 0.8
        data = CategoryChartData()
        # Lying bars are drawn from the bottom up, so they are given last first: the first is then at the top.
        turned = kind == "horizontal_bar"
        data.categories = list(reversed(names)) if turned else names
        for one in series:
            data.add_series(one["name"] or "Series", list(reversed(one["values"])) if turned else one["values"])
        sort = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "stacked_bar": XL_CHART_TYPE.COLUMN_STACKED,
                "horizontal_bar": XL_CHART_TYPE.BAR_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS,
                "pie": XL_CHART_TYPE.PIE, "donut": XL_CHART_TYPE.DOUGHNUT}[kind]
        made = slide.shapes.add_chart(sort, Inches(left), Inches(top), Inches(wide), Inches(tall), data).chart
        made.has_title = False
        made.font.name, made.font.size = FACE, Pt(13)
        made.font.color.rgb = rgb(t["soft"])
        every = [value for one in series for value in one["values"]]
        places = 0 if all(float(value).is_integer() for value in every) else \
            1 if all(float(value * 10).is_integer() for value in every) else 2
        before, after = (str(chart.get(key) or "").replace('"', "") for key in ("unit_prefix", "unit_suffix"))
        form = (f'"{before}"' if before else "") + "#,##0" + ("." + "0" * places if places else "") + \
            (f'"{after}"' if after else "")
        # The scale's own figures are round ones, so they are written plainly, with no places kept for show.
        scale_form = (f'"{before}"' if before else "") + ("#,##0" if max(abs(v) for v in every) >= 1000 else
                                                          "General") + (f'"{after}"' if after else "")
        colours = self.series
        plot = made.plots[0]
        shown = chart.get("values_shown")
        if kind in ("pie", "donut"):
            for at, point in enumerate(names):
                slice_ = plot.series[0].points[at]
                slice_.format.fill.solid()
                slice_.format.fill.fore_color.rgb = rgb(colours[at % len(colours)])
                slice_.format.line.color.rgb = rgb(t["bg"])
                slice_.format.line.width = Pt(1.5)
            made.has_legend = True
            made.legend.position, made.legend.include_in_layout = XL_LEGEND_POSITION.RIGHT, False
            made.legend.font.size = Pt(15)
            made.legend.font.color.rgb = rgb(t["ink"])
            if shown is not False:
                # Each slice's share is written on it, in white on a dark slice and in black on a light one.
                for at in range(len(names)):
                    label = plot.series[0].points[at].data_label
                    label.font.size, label.font.bold = Pt(14), True
                    label.font.color.rgb = rgb("FFFFFF" if dark(colours[at % len(colours)]) else "111111")
                    if kind == "pie":
                        label.position = XL_LABEL_POSITION.INSIDE_END
                    own = label._dLbl
                    own.find(qn("c:showVal")).set("val", "0")
                    own.find(qn("c:showPercent")).set("val", "1")
                    form_ = etree.Element(qn("c:numFmt"))
                    form_.set("formatCode", "0%")
                    form_.set("sourceLinked", "0")
                    own.insert(1, form_)
                whole = plot.series[0]._element.find(qn("c:dLbls"))
                for name, value in (("c:showVal", "0"), ("c:showPercent", "1")):
                    if whole is not None and whole.find(qn(name)) is not None:
                        whole.find(qn(name)).set("val", value)
        else:
            made.has_legend = len(series) > 1
            if made.has_legend:
                made.legend.position, made.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
                made.legend.font.size = Pt(13)
                made.legend.font.color.rgb = rgb(t["soft"])
            for at, one in enumerate(plot.series):
                tint = rgb(colours[at % len(colours)])
                if kind == "line":
                    one.smooth = False
                    one.format.line.color.rgb = tint
                    one.format.line.width = Pt(2.75)
                    one.marker.style, one.marker.size = XL_MARKER_STYLE.CIRCLE, 7
                    one.marker.format.fill.solid()
                    one.marker.format.fill.fore_color.rgb = tint
                    one.marker.format.line.color.rgb = rgb(t["bg"])
                else:
                    one.format.fill.solid()
                    one.format.fill.fore_color.rgb = tint
                    one.invert_if_negative = False
            if kind != "line":
                plot.gap_width = 70 if len(series) == 1 else 90
                plot.overlap = 100 if kind == "stacked_bar" else -8
            values, groups = made.value_axis, made.category_axis
            values.has_major_gridlines = True
            values.major_gridlines.format.line.color.rgb = rgb(t["rule"])
            values.major_gridlines.format.line.width = Pt(0.75)
            values.format.line.fill.background()
            values.tick_labels.font.size = groups.tick_labels.font.size = Pt(13)
            values.tick_labels.font.color.rgb = groups.tick_labels.font.color.rgb = rgb(t["soft"])
            values.tick_labels.number_format, values.tick_labels.number_format_is_linked = scale_form, False
            groups.format.line.color.rgb = rgb(t["faint"])
            groups.has_major_gridlines = False
            marks = len(names) * (1 if kind == "stacked_bar" else len(series))
            if shown or (shown is None and kind != "stacked_bar" and marks <= (12 if kind == "line" else 16)):
                plot.has_data_labels = True
                labels = plot.data_labels
                labels.number_format, labels.number_format_is_linked = form, False
                labels.font.size = Pt(12)
                labels.font.color.rgb = rgb(t["soft"] if kind != "stacked_bar" else "FFFFFF")
                labels.position = XL_LABEL_POSITION.ABOVE if kind == "line" else \
                    XL_LABEL_POSITION.CENTER if kind == "stacked_bar" else XL_LABEL_POSITION.OUTSIDE_END
        if aside:
            x = EDGE + wide + 0.45
            self.block(slide, x - 0.2, top + 0.15, 0.03, tall - 0.5, t["rule"])
            if given.get("bullets"):
                self.bullets(slide, x, top + 0.2, room - wide - 0.45, tall - 0.5, aside, most=18)
            else:
                size = fitted(aside, room - wide - 0.45, tall - 0.5, (18, 16, 15, 14, 13, 12), leading=1.3)
                self.text(slide, x, top + 0.2, room - wide - 0.45, tall - 0.5, aside, size, t["ink"], leading=1.3)
        return slide

    def image(self, given: dict[str, Any], picture: bytes) -> Any:
        t = self.theme
        slide = self.page(t["bg"], given["title"])
        top = self.titled(slide, given["title"], given.get("subtitle", ""))
        aside = given.get("bullets") or ([given["text"]] if given.get("text") else [])
        room = WIDE - 2 * EDGE
        wide = room * 0.6 if aside else room
        caption = given.get("caption", "")
        tall = TALL - top - 0.8 - (0.4 if caption else 0)
        try:
            with Image.open(io.BytesIO(picture)) as opened:
                opened.load()
                if opened.width * opened.height > PICTURE_PIXELS_MOST:
                    raise NotMade(f"Slide {self.count}: the picture is {opened.width} by {opened.height} pixels, "
                                  f"more than a slide can carry. Make it smaller first.")
                size = opened.size
                if opened.format not in ("PNG", "JPEG", "GIF", "BMP", "TIFF"):
                    held = io.BytesIO()
                    opened.convert("RGBA").save(held, "PNG")
                    picture = held.getvalue()
        except NotMade:
            raise
        except Exception:
            raise NotMade(f"Slide {self.count}: its image is not a picture this agent can read (PNG, JPEG, WebP, "
                          f"GIF).") from None
        # A wide picture goes across the page with its text under it; any other stands beside its text.
        across = bool(aside) and size[0] / size[1] > 2.0
        if across:
            wide, tall = room, (TALL - top - 0.8) * 0.56 - (0.4 if caption else 0)
        scale = min(wide / size[0], tall / size[1])
        w, h = size[0] * scale, size[1] * scale
        x = EDGE if aside and not across else EDGE + (wide - w) / 2
        y = top if across else top + (tall - h) / 2
        slide.shapes.add_picture(io.BytesIO(picture), Inches(x), Inches(y), Inches(w), Inches(h))
        if caption:
            self.text(slide, x, y + h + 0.1, w, 0.3, caption, 12, t["soft"],
                      align=PP_ALIGN.LEFT if aside and not across else PP_ALIGN.CENTER)
        if aside:
            if across:
                ax, ay, aw = EDGE, y + h + (0.55 if caption else 0.3), room
                ah = TALL - 0.8 - ay
            else:
                ax, ay, aw, ah = EDGE + wide + 0.45, top + 0.1, room - wide - 0.45, tall - 0.2
            if given.get("bullets"):
                self.bullets(slide, ax, ay, aw, ah, aside, most=18)
            else:
                size_ = fitted(aside, aw, ah, (18, 16, 15, 14, 13, 12), leading=1.3)
                self.text(slide, ax, ay, aw, ah, aside, size_, t["ink"], leading=1.3)
        return slide

    def closing(self, given: dict[str, Any]) -> Any:
        t = self.theme
        title = given["title"]
        slide = self.page(t["cover"], title)
        self.block(slide, 0, 0, 0.28, TALL, t["cover_accent"])
        size = fitted([title], 10.6, 2.4, (54, 48, 42, 36), bold=True, leading=1.02)
        tall = tall_of(title, size, 10.6, True, 1.02)
        lines = given.get("lines") or []
        top = (TALL - tall - (0.55 + len(lines) * 0.42 if lines else 0)) / 2
        holder = slide.shapes.title
        holder.left, holder.top, holder.width, holder.height = Inches(1.0), Inches(top), Inches(10.6), Inches(tall)
        self.words(holder.text_frame, [title], size, t["on_cover"], bold=True, leading=1.02)
        if lines:
            self.block(slide, 1.0, top + tall + 0.2, 1.1, 0.08, t["cover_accent"])
            self.text(slide, 1.0, top + tall + 0.5, 10.6, len(lines) * 0.42 + 0.2, lines, 18, t["cover_soft"],
                      leading=1.3)
        return slide

    # -- the file ------------------------------------------------------------------------------------------------------

    def saved(self) -> bytes:
        """The deck as a .pptx: the same parts in the same order at one fixed time, whenever it is made."""
        first = io.BytesIO()
        self.made.save(first)
        again = io.BytesIO()
        with zipfile.ZipFile(first) as read, zipfile.ZipFile(again, "w", zipfile.ZIP_DEFLATED) as written:
            for item in read.infolist():
                info = zipfile.ZipInfo(item.filename, FIXED_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                written.writestr(info, read.read(item))
        return again.getvalue()
