"""Pictures as bytes: what one is, and the same picture in another format or size.

Everything here runs in the program, with Pillow: nothing is sent anywhere. A picture written out by this file
carries no metadata of the one it was read from (no camera, place or author fields).
"""

from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

#: What a chat file may be at most: 8 MiB less 64 KiB.
FILE_MOST = 8 * 1024 * 1024 - 64 * 1024
FORMATS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}
MIME = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
#: A picture decoded larger than this is refused: 64 megapixels is past anything a provider returns.
PIXELS_MOST = 64_000_000
Image.MAX_IMAGE_PIXELS = PIXELS_MOST


class NotAPicture(Exception):
    """Bytes that are not a picture this program reads; its words say why."""


def opened(data: bytes) -> Image.Image:
    try:
        picture = Image.open(io.BytesIO(data))
        picture.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as wrong:
        raise NotAPicture(f"These bytes are not a picture that can be read ({type(wrong).__name__}).") from None
    return picture


def kind(picture: Image.Image) -> str:
    return {"JPEG": "jpeg", "MPO": "jpeg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}.get(
        str(picture.format or "").upper(), str(picture.format or "unknown").lower())


def transparent(picture: Image.Image) -> bool:
    if picture.mode in ("RGBA", "LA"):
        return picture.getchannel("A").getextrema()[0] < 255
    return picture.mode == "P" and "transparency" in picture.info


def described(data: bytes) -> dict[str, Any]:
    """What a picture is: its format, its size in pixels and in bytes, and whether any of it is see-through."""
    picture = opened(data)
    return {"format": kind(picture), "width": picture.width, "height": picture.height, "bytes": len(data),
            "megapixels": round(picture.width * picture.height / 1_000_000, 2), "transparent": transparent(picture),
            "animated": bool(getattr(picture, "is_animated", False))}


def written(picture: Image.Image, fmt: str, quality: int = 90) -> bytes:
    """The picture's bytes in a format, with nothing carried over but its pixels."""
    picture = ImageOps.exif_transpose(picture) or picture
    if fmt == "jpeg":
        if picture.mode in ("RGBA", "LA", "P"):
            # JPEG has no transparency: what is see-through is put on white.
            rgba = picture.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.getchannel("A"))
            picture = flat
        elif picture.mode != "RGB":
            picture = picture.convert("RGB")
    elif picture.mode not in ("RGB", "RGBA", "L", "LA"):
        picture = picture.convert("RGBA" if transparent(picture) else "RGB")
    held = io.BytesIO()
    if fmt == "png":
        picture.save(held, "PNG", optimize=True)
    elif fmt == "webp":
        picture.save(held, "WEBP", quality=quality, method=4)
    else:
        picture.save(held, "JPEG", quality=quality, optimize=True)
    return held.getvalue()


def finished(data: bytes, fmt: str) -> tuple[bytes, dict[str, Any], str]:
    """A provider's picture as it is handed to the chat: in the format asked for, and small enough to be a chat
    file. (Its bytes, what it is, and a note when it had to be made smaller to fit.)"""
    picture = opened(data)
    note = ""
    out = data if kind(picture) == fmt else written(picture, fmt)
    if len(out) > FILE_MOST:
        # Too large to be a chat file as it is: the same pixels as JPEG, then fewer of them.
        for quality in (90, 80):
            out = written(picture, "jpeg", quality)
            if len(out) <= FILE_MOST:
                break
        while len(out) > FILE_MOST:
            picture = picture.resize((max(1, picture.width * 3 // 4), max(1, picture.height * 3 // 4)), Image.LANCZOS)
            out = written(picture, "jpeg", 85)
        note = (f"The picture was too large to be a chat file as {fmt}, so it is handed over as JPEG"
                f"{'' if fmt == 'jpeg' else ' instead'}.")
    return out, described(out), note


def prepared(data: bytes, longest: int = 2048) -> tuple[bytes, str]:
    """A picture as it is sent to a provider to be changed: no larger than ``longest`` on its longer side, PNG where
    it has transparency and JPEG where it has none. (Its bytes, and their type.)"""
    picture = opened(data)
    picture = ImageOps.exif_transpose(picture) or picture
    if max(picture.size) > longest:
        picture.thumbnail((longest, longest), Image.LANCZOS)
    fmt = "png" if transparent(picture) else "jpeg"
    return written(picture, fmt, 92), MIME[fmt]


def resized(data: bytes, fmt: str | None, max_width: int | None, max_height: int | None, quality: int) -> bytes:
    """The picture no wider than ``max_width`` and no taller than ``max_height``, its shape kept, never enlarged;
    in ``fmt``, or in its own format when none is given (a GIF becomes PNG: only its first frame is kept)."""
    picture = opened(data)
    own = kind(picture)
    fmt = fmt or (own if own in FORMATS else "png")
    picture = ImageOps.exif_transpose(picture) or picture
    if max_width or max_height:
        picture.thumbnail((max_width or picture.width, max_height or picture.height), Image.LANCZOS)
    return written(picture, fmt, quality)
