"""The letters: which font draws a text, how wide the text is, and whether it can be drawn at all.

Two fonts are carried in the agent's own ``fonts`` folder, so the same text is the same shape wherever the agent
runs. Lato draws Latin, Greek and Cyrillic. A text with a letter Lato does not have (Arabic, Hebrew, a tick, a
star) is drawn whole in DejaVu Sans, which has those and Latin too, and is laid out by Pillow's shaping engine,
so Arabic letters join and a right-to-left text runs right to left. A text with a letter neither font has is
refused in words, not drawn as empty boxes.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont, features

FOLDER = Path(__file__).resolve().parent.parent / "fonts"
FILES = {("lato", False): "Lato-Regular.ttf", ("lato", True): "Lato-Bold.ttf",
         ("dejavu", False): "DejaVuSans.ttf", ("dejavu", True): "DejaVuSans-Bold.ttf"}
#: Whether this Pillow can join Arabic letters and order right-to-left text.
SHAPED = bool(features.check("raqm"))


class NotDrawn(Exception):
    """Something that cannot be drawn as asked; its words say why."""


@lru_cache(maxsize=512)
def face(family: str, bold: bool, size: int, shaped: bool = True) -> ImageFont.FreeTypeFont:
    engine = ImageFont.Layout.RAQM if family == "dejavu" and SHAPED and shaped else ImageFont.Layout.BASIC
    return ImageFont.truetype(str(FOLDER / FILES[(family, bold)]), max(4, size), layout_engine=engine)


@lru_cache(maxsize=4)
def nothing(family: str) -> tuple[bytes, float]:
    """What the font draws for a letter it does not have."""
    probe = face(family, False, 24, False)
    return bytes(probe.getmask("￾")), probe.getlength("￾")


@lru_cache(maxsize=16384)
def held(family: str, letter: str) -> bool:
    """Whether a font has a letter of its own, and not its empty box, for a character."""
    if unicodedata.category(letter) == "Cf":           # joiners and direction marks: nothing to draw
        return True
    if unicodedata.category(letter) in ("Cc", "Cs", "Co", "Cn"):
        return False
    probe = face(family, False, 24, False)
    return (bytes(probe.getmask(letter)), probe.getlength(letter)) != nothing(family)


@lru_cache(maxsize=8192)
def family(text: str) -> str:
    """The font that draws a text: Lato where it has every letter, or else DejaVu Sans for the whole text."""
    if all(held("lato", letter) for letter in text):
        return "lato"
    missing = next((letter for letter in text if not held("dejavu", letter)), "")
    if missing:
        raise NotDrawn(f"'{text[:40]}' holds '{missing}', which this agent's fonts cannot draw: they have Latin, "
                       f"Greek, Cyrillic, Arabic and Hebrew letters and common marks. Write that label without it.")
    if not SHAPED and any(unicodedata.bidirectional(letter) in ("R", "AL") for letter in text):
        raise NotDrawn(f"'{text[:40]}' is written right to left, and this installation cannot lay such a text "
                       f"out. Write the label in another script.")
    return "dejavu"


def measured(text: str, size: float, bold: bool = False) -> float:
    """How wide a line of letters is at a size."""
    return face(family(text), bold, int(round(size * 4))).getlength(text) / 4 if text else 0.0
