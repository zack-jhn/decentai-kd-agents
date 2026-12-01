"""The functions: which providers have a key, a key asked for, a picture made, a picture changed, and a picture
looked at, resized or converted in the program itself.

A provider is chosen the way a person would choose: the one asked for; with none asked for, the ones whose key is
kept, in turn, and the free service when no key is kept at all. A provider that fails for a reason of its own
(its key, its credits, its being busy) is passed over for the next one, and the result says so. A picture a
provider's content rules refused is not put to another provider.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Any

from standard import ResourceDenied, ToolBase
from standard.http import HttpError

from .pictures import FORMATS, NotAPicture, described, finished, prepared, resized
from .providers import CLIENTS, KEYED, NAMES, PICTURES_MOST, Free, Made, Provider

#: Failures after which another provider is worth asking: this one's key, credits, model or moment.
PASSED_ON = {"auth", "quota", "rate", "http", "denied", "not_found"}
EXTENSION = {"png": "png", "jpeg": "jpg", "webp": "webp"}


def slug(prompt: str) -> str:
    """A file name's stem from a prompt's first words."""
    plain = unicodedata.normalize("NFKD", prompt).encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", plain)[:6]
    return "-".join(words)[:48].strip("-") or "picture"


def named(providers) -> str:
    names = [NAMES[p] for p in providers]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


class ImageTool(ToolBase):
    id = "image"

    # -- keys ------------------------------------------------------------------------------------------------------

    @staticmethod
    async def kept(call, providers=KEYED) -> list[str]:
        return [provider for provider in providers if await call.records.list(provider)]

    async def status(self, call):
        kept = await self.kept(call)
        providers = [{"provider": p, "key_kept": p in kept, "needs_key": True, "makes": True, "changes": True}
                     for p in KEYED]
        providers.append({"provider": "free", "key_kept": False, "needs_key": False, "makes": True, "changes": False})
        return {"providers": providers,
                "functions": [
                    {"function": "image_generate", "ready": True, "with": [*kept, "free"]},
                    {"function": "image_edit", "ready": bool(kept), "with": kept},
                    {"function": "image_inspect", "ready": True, "with": ["own"]},
                    {"function": "image_convert", "ready": True, "with": ["own"]}]}, "success"

    async def connect(self, call):
        provider = str(call.inputs["provider"])
        if await call.records.list(provider):
            return {"provider": provider, "key_kept": True, "added": False,
                    "note": f"A {NAMES[provider]} key is kept already. To change it, a person edits it on the "
                            f"agent's Credentials tab."}, "success"
        try:
            # No field given: the platform puts the declared form before the person, who types the key there.
            await call.records.create(provider, {})
        except ResourceDenied as refused:
            return {"provider": provider, "key_kept": False, "added": False,
                    "note": f"No {NAMES[provider]} key was added: {refused}"}, "success"
        return {"provider": provider, "key_kept": True, "added": True}, "success"

    # -- one provider after another --------------------------------------------------------------------------------

    @staticmethod
    async def client(call, provider: str) -> Provider:
        if provider == "free":
            return Free()
        return CLIENTS[provider]((await call.records.read(provider))["fields"])

    async def first_to_make(self, call, order: list[str], ask) -> tuple[str, Any, list[dict[str, str]]]:
        """``ask`` put to each provider of ``order`` until one makes the picture: (its id, what it made, those
        passed over and why). With none: ("", the last failure as an error result, those passed over)."""
        tried: list[dict[str, str]] = []
        failure: dict[str, Any] = {"error": "No provider was asked.", "kind": "http"}
        for provider in order:
            try:
                api = await self.client(call, provider)
            except ResourceDenied as refused:
                kind = refused.code or "refused"
                failure = {"error": f"The {NAMES[provider]} key could not be read: {refused}", "kind": kind}
                tried.append({"provider": provider, "kind": kind, "problem": failure["error"][:300]})
                continue
            try:
                await call.progress(f"Asking {NAMES[provider]} for the picture")
                return provider, await ask(api), tried
            except HttpError as failed:
                failure = {"error": failed.message, "kind": failed.kind}
                tried.append({"provider": provider, "kind": failed.kind, "problem": failed.message[:300]})
                if failed.kind not in PASSED_ON:
                    # Refused for what was asked, or asked and unanswered: the next provider is not put to it.
                    break
            finally:
                api.close()
        return "", failure, tried

    @staticmethod
    def handed(call, made: Made, fmt: str, stem: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Each picture as a file of the chat, and what had to be said about any of them."""
        images, notes = [], list(made.notes)
        for number, data in enumerate(made.pictures[:PICTURES_MOST], 1):
            out, what, note = finished(data, fmt)
            name = f"{stem}{f'-{number}' if len(made.pictures) > 1 else ''}.{EXTENSION.get(what['format'], fmt)}"
            images.append({"file": call.give(name, out), "filename": name, "format": what["format"],
                           "width": what["width"], "height": what["height"], "bytes": what["bytes"]})
            if note and note not in notes:
                notes.append(note)
        return images, notes

    def answered(self, call, provider: str, made: Any, tried: list, fmt: str, stem: str):
        if not provider:
            return {**made, **({"tried": tried} if tried else {})}, "error"
        try:
            images, notes = self.handed(call, made, fmt, stem)
        except NotAPicture as wrong:
            return {"error": f"{NAMES[provider]} answered with something that is not a picture: {wrong}",
                    "kind": "http"}, "error"
        result = {"images": images, "count": len(images), "provider": provider, "model": made.model}
        if made.seed is not None:
            result["seed"] = made.seed
        if tried:
            result["tried"] = tried
        if notes:
            result["note"] = " ".join(notes)
        return result, "success"

    # -- making ----------------------------------------------------------------------------------------------------

    async def generate(self, call):
        given = call.inputs
        prompt = " ".join(str(given["prompt"]).split())
        if not prompt:
            return {"error": "There is no prompt to make a picture from.", "kind": "invalid"}, "error"
        shape, quality = str(given.get("shape") or "square"), str(given.get("quality") or "standard")
        count, fmt = int(given.get("count") or 1), str(given.get("format") or "png")
        seed = given.get("seed") if isinstance(given.get("seed"), int) else None
        transparent, model = given.get("transparent") is True, str(given.get("model") or "").strip()
        wanted = str(given.get("provider") or "auto")
        if transparent and fmt == "jpeg":
            return {"error": "A transparent background needs png or webp: jpeg has none.", "kind": "invalid"}, "error"
        if wanted == "auto":
            order = [*(await self.kept(call)), "free"]
            if model:
                return {"error": "A model is named for one provider: name the provider too.",
                        "kind": "invalid"}, "error"
        elif wanted == "free":
            order = ["free"]
        else:
            order = await self.kept(call, (wanted,))
            if not order:
                return self.no_key("image_generate", (wanted,))
        provider, made, tried = await self.first_to_make(
            call, order, lambda api: api.generate(prompt, shape, quality, count, seed, fmt, transparent, model))
        return self.answered(call, provider, made, tried, fmt, slug(prompt))

    @staticmethod
    def no_key(what: str, providers) -> tuple[dict[str, Any], str]:
        return {"error": f"{what} needs an API key for {named(providers)}, and none is kept. A person adds one with "
                         f"image_connect (it is typed on the platform's form, never in the chat) or on the agent's "
                         f"Credentials tab.", "kind": "auth", "providers": list(providers)}, "error"

    # -- changing --------------------------------------------------------------------------------------------------

    @staticmethod
    async def read(call, given: str) -> bytes:
        path = await call.file(str(given))
        return await asyncio.to_thread(path.read_bytes)

    async def edit(self, call):
        given = call.inputs
        prompt = " ".join(str(given["prompt"]).split())
        if not prompt:
            return {"error": "There is no prompt saying what to change.", "kind": "invalid"}, "error"
        quality, fmt = str(given.get("quality") or "standard"), str(given.get("format") or "png")
        model, wanted = str(given.get("model") or "").strip(), str(given.get("provider") or "auto")
        if wanted == "auto" and model:
            return {"error": "A model is named for one provider: name the provider too.", "kind": "invalid"}, "error"
        order = await self.kept(call, KEYED if wanted == "auto" else (wanted,))
        if not order:
            return self.no_key("image_edit", KEYED if wanted == "auto" else (wanted,))
        try:
            pictures = [await asyncio.to_thread(prepared, await self.read(call, one)) for one in given["images"]]
        except ResourceDenied as refused:
            return {"error": f"{refused} Hand the picture to this call as a file of the chat.",
                    "kind": "not_found"}, "error"
        except NotAPicture as wrong:
            return {"error": str(wrong), "kind": "invalid"}, "error"
        provider, made, tried = await self.first_to_make(
            call, order, lambda api: api.edit(prompt, pictures, quality, fmt, model))
        return self.answered(call, provider, made, tried, fmt, slug(prompt) + "-edit")

    # -- in the program itself -------------------------------------------------------------------------------------

    async def inspect(self, call):
        try:
            return await asyncio.to_thread(described, await self.read(call, call.inputs["image"])), "success"
        except ResourceDenied as refused:
            return {"error": f"{refused} Hand the picture to this call as a file of the chat.",
                    "kind": "not_found"}, "error"
        except NotAPicture as wrong:
            return {"error": str(wrong), "kind": "invalid"}, "error"

    async def convert(self, call):
        given = call.inputs
        fmt = str(given["format"]) if given.get("format") else None
        try:
            data = await self.read(call, given["image"])
            before = await asyncio.to_thread(described, data)
            out = await asyncio.to_thread(resized, data, fmt, given.get("max_width"), given.get("max_height"),
                                          int(given.get("quality") or 90))
            after = await asyncio.to_thread(described, out)
        except ResourceDenied as refused:
            return {"error": f"{refused} Hand the picture to this call as a file of the chat.",
                    "kind": "not_found"}, "error"
        except NotAPicture as wrong:
            return {"error": str(wrong), "kind": "invalid"}, "error"
        stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", str(given["image"]).rsplit("/", 1)[-1]) or "picture"
        name = f"{stem}-{after['width']}x{after['height']}.{EXTENSION.get(after['format'], after['format'])}"
        result = {"file": call.give(name, out), "filename": name, "format": after["format"], "width": after["width"],
                  "height": after["height"], "bytes": after["bytes"],
                  "was": {k: before[k] for k in ("format", "width", "height", "bytes")}}
        if before["animated"]:
            result["note"] = "The picture was animated: only its first frame is kept."
        return result, "success"
