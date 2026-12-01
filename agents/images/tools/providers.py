"""The image services, each on the shared HTTP client (``standard.http``), each spoken to as its own reference
documents it (read 30 November 2026):

- OpenAI   https://api.openai.com/v1                       POST /images/generations, /images/edits
- Google   https://generativelanguage.googleapis.com/v1    POST /models/{model}:generateContent
- FLUX     https://api.bfl.ai/v1                           POST /{model}; GET the polling address it returns
- Free     https://image.pollinations.ai                   GET /prompt/{prompt}  (no key)

What they share here:

- A key goes in a header, never in an address.
- **Making a picture is a write.** It costs the person money, so a request that went out and got no answer is not
  sent again: whether it was made is unknown, and the result says so. A busy service (429, 503) did nothing, and
  is asked once more.
- One set of failures, so the caller can pass on to the next provider: ``auth`` (the key is refused), ``quota``
  (out of credits), ``rate`` (busy: later), ``refused`` (the service's content rules refused the picture: no other
  provider is asked the same thing), ``invalid`` (it refused what was asked), ``not_found`` (the model named does
  not exist for this key), ``http`` (anything else), ``unknown``.
- Each answer is brought to one shape before it leaves this file: the pictures' bytes, the model that made them,
  and the seed when the service takes one.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import random
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlsplit

import requests

from standard.http import Http, HttpError
from standard.net import BaseAddress

OPENAI_BASE_URL = "https://api.openai.com/v1"
GOOGLE_BASE_URL = "https://generativelanguage.googleapis.com/v1"
FLUX_BASE_URL = "https://api.bfl.ai/v1"
FREE_BASE_URL = "https://image.pollinations.ai"

SHAPES = ("square", "landscape", "portrait", "wide", "tall")
RATIO = {"square": "1:1", "landscape": "3:2", "portrait": "2:3", "wide": "16:9", "tall": "9:16"}
#: Pixels for the services that take a width and a height: each side a multiple of 16, about one megapixel.
PIXELS = {"square": (1024, 1024), "landscape": (1248, 832), "portrait": (832, 1248), "wide": (1360, 768),
          "tall": (768, 1360)}
PICTURES_MOST = 4


@dataclass
class Made:
    """What a provider made: the pictures' bytes as it gave them, and how."""
    pictures: list[bytes]
    model: str
    seed: int | None = None
    notes: list[str] = field(default_factory=list)


def base_for(name: str, real: str) -> str:
    """A keyless service's address; in the agents' own tests, the stand-in's (a deployment never sets these)."""
    if os.environ.get(BaseAddress.UNDER_TEST):
        try:
            given = json.loads(os.environ.get("IMAGES_TEST_BASES") or "{}").get(name)
        except ValueError:
            given = None
        return BaseAddress.given(given) or real
    return real


def decoded(value: Any, service: str) -> bytes:
    try:
        return base64.b64decode(str(value), validate=False)
    except (ValueError, TypeError):
        raise HttpError("http", f"{service} answered with a picture that is not base64.") from None


class Provider(Http):
    """What the services share: the key, a short wait, and failures by kind."""

    ID = ""
    NAME = ""
    MODEL = ""
    EDITS = True
    #: A provider that is busy is left for the next one after a few seconds, not waited out.
    WAIT_MOST = 8.0
    ATTEMPTS = 2
    READ_TIMEOUT = 40
    #: A picture can take minutes at the highest quality.
    WRITE_TIMEOUT = 240

    def __init__(self, secret: dict[str, Any]):
        super().__init__(str(secret.get("api_key") or "").strip(), self.BASE, secret.get("api_base_url"))
        self.model = str(secret.get("model") or "").strip()

    def missing_key(self) -> HttpError:
        return HttpError("auth", f"The {self.NAME} credential has no API key: add one with image_connect, or on the "
                                 f"agent's Credentials tab.")

    def auth(self) -> dict[str, str]:
        if not self.token:
            raise self.missing_key()
        return {"Authorization": f"Bearer {self.token}"}

    def refusal(self, response: requests.Response, method: str, said: str, words: str) -> HttpError:
        status = response.status_code
        if status == 401:
            return HttpError("auth", f"{self.NAME} refused the API key as missing or invalid: check the key kept "
                                     f"for {self.NAME} on the agent's Credentials tab. ({words})", status)
        if status == 402:
            return HttpError("quota", f"The {self.NAME} account is out of credits: top it up, or use another "
                                      f"provider. ({words})", status)
        if status == 404:
            return HttpError("not_found", f"{self.NAME} has no such model or address for this key: check the model "
                                          f"named. ({words})", status)
        kind = {403: "denied", 400: "invalid", 422: "invalid", 413: "invalid", 408: "http"}.get(status, "http")
        return HttpError(kind, f"{self.NAME} refused the request ({status}): {words}", status)

    def chosen(self, model: str, quality: str) -> str:
        """The model asked for in the call, else the one the person kept with the key, else this provider's own."""
        return model or self.model or self.MODEL

    async def generate(self, prompt: str, shape: str, quality: str, count: int, seed: int | None, fmt: str,
                       transparent: bool, model: str) -> Made:
        raise NotImplementedError

    async def edit(self, prompt: str, pictures: list[tuple[bytes, str]], quality: str, fmt: str,
                   model: str) -> Made:
        raise NotImplementedError


# -- OpenAI ----------------------------------------------------------------------------------------------------------

class OpenAI(Provider):
    ID, NAME, SERVICE, BASE = "openai", "OpenAI", "OpenAI", OPENAI_BASE_URL
    MODEL = "gpt-image-2"
    QUALITY = {"draft": "low", "standard": "medium", "high": "high"}
    SIZES = {"square": "1024x1024", "landscape": "1536x1024", "portrait": "1024x1536"}
    #: The models that take any WIDTHxHEIGHT whose sides divide by 16, by the reference's own list.
    ANY_SIZE = ("gpt-image-2", "gpt-image-2-", "gpt-image-2.5-")
    WIDE = {"wide": "1536x864", "tall": "864x1536"}

    def detail(self, response: requests.Response) -> str:
        try:
            error = (response.json() or {}).get("error") or {}
        except (ValueError, AttributeError):
            return (response.text or "").strip()[:300] or str(response.status_code)
        if isinstance(error, dict):
            return f"{error.get('message') or error.get('code') or error}"[:400]
        return str(error)[:400]

    def refusal(self, response: requests.Response, method: str, said: str, words: str) -> HttpError:
        try:
            error = (response.json() or {}).get("error") or {}
        except (ValueError, AttributeError):
            error = {}
        code = str(error.get("code") or "") if isinstance(error, dict) else ""
        if code in ("moderation_blocked", "content_policy_violation"):
            return HttpError("refused", f"OpenAI's content rules refused this picture: {words}", response.status_code)
        if code == "insufficient_quota" or (response.status_code == 429 and "quota" in words.lower()):
            return HttpError("quota", f"The OpenAI account is out of credits or over its limit: top it up, or use "
                                      f"another provider. ({words})", response.status_code)
        return super().refusal(response, method, said, words)

    def busy(self, response: requests.Response) -> bool:
        # 429 with insufficient_quota is not "later": it is "no credits", told apart in refusal().
        if response.status_code == 429:
            return "quota" not in self.detail(response).lower()
        return response.status_code == 503

    def size(self, shape: str, model: str, notes: list[str]) -> str:
        if shape in self.SIZES:
            return self.SIZES[shape]
        if model == self.ANY_SIZE[0] or model.startswith(self.ANY_SIZE[1:]):
            return self.WIDE[shape]
        near = "landscape" if shape == "wide" else "portrait"
        notes.append(f"{model} makes three shapes only: {near} was made in place of {shape}.")
        return self.SIZES[near]

    def read(self, answer: Any) -> list[bytes]:
        found = [decoded(one["b64_json"], self.NAME) for one in (answer or {}).get("data") or []
                 if isinstance(one, dict) and one.get("b64_json")]
        if not found:
            raise HttpError("http", "OpenAI answered without a picture.")
        return found

    async def generate(self, prompt, shape, quality, count, seed, fmt, transparent, model) -> Made:
        model, notes = self.chosen(model, quality), []
        body = {"model": model, "prompt": prompt, "n": count, "size": self.size(shape, model, notes),
                "quality": self.QUALITY[quality], "output_format": fmt}
        if transparent:
            body["background"] = "transparent"
        if seed is not None:
            notes.append("OpenAI takes no seed: the same prompt gives a different picture each time.")
        answer = await self.request("POST", "/images/generations", json=body, write=True)
        return Made(self.read(answer), model, None, notes)

    async def edit(self, prompt, pictures, quality, fmt, model) -> Made:
        model = self.chosen(model, quality)
        body = {"model": model, "prompt": prompt, "n": 1, "quality": self.QUALITY[quality], "output_format": fmt,
                "images": [{"image_url": f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}"}
                           for data, kind in pictures]}
        answer = await self.request("POST", "/images/edits", json=body, write=True)
        return Made(self.read(answer), model)


# -- Google ----------------------------------------------------------------------------------------------------------

class Google(Provider):
    ID, NAME, SERVICE, BASE = "google", "Google", "the Gemini API", GOOGLE_BASE_URL
    MODEL = "gemini-3.1-flash-image"
    DRAFT = "gemini-3.1-flash-lite-image"
    #: The lite model makes 1K only; the others go to 2K when the best is asked for.
    ONE_SIZE = ("gemini-3.1-flash-lite-image", "gemini-2.5-flash-image")

    def auth(self) -> dict[str, str]:
        if not self.token:
            raise self.missing_key()
        return {"x-goog-api-key": self.token}

    def detail(self, response: requests.Response) -> str:
        try:
            error = (response.json() or {}).get("error") or {}
        except (ValueError, AttributeError):
            return (response.text or "").strip()[:300] or str(response.status_code)
        return str(error.get("message") or error.get("status") or error)[:400] if isinstance(error, dict) \
            else str(error)[:400]

    def refusal(self, response: requests.Response, method: str, said: str, words: str) -> HttpError:
        lowered = words.lower()
        if response.status_code in (400, 403) and ("api key" in lowered or "api_key" in lowered):
            return HttpError("auth", f"Google refused the API key as missing or invalid: check the key kept for "
                                     f"Google on the agent's Credentials tab. ({words})", response.status_code)
        if response.status_code == 429 and ("quota" in lowered or "billing" in lowered):
            return HttpError("quota", f"The Google account is over its quota: wait, raise it, or use another "
                                      f"provider. ({words})", response.status_code)
        return super().refusal(response, method, said, words)

    def busy(self, response: requests.Response) -> bool:
        if response.status_code == 429:
            said = self.detail(response).lower()
            return "quota" not in said and "billing" not in said
        return response.status_code == 503

    def chosen(self, model: str, quality: str) -> str:
        return model or self.model or (self.DRAFT if quality == "draft" else self.MODEL)

    def read(self, answer: Any) -> bytes:
        answer = answer if isinstance(answer, dict) else {}
        candidates = answer.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        for part in parts:
            if not isinstance(part, dict) or part.get("thought"):
                continue  # a picture it drew while thinking is not the answer
            held = part.get("inlineData") or part.get("inline_data")
            if isinstance(held, dict) and held.get("data"):
                return decoded(held["data"], "Google")
        blocked = (answer.get("promptFeedback") or {}).get("blockReason")
        reason = str((candidates[0].get("finishReason") if candidates else "") or "")
        said = " ".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought")).strip()
        if blocked or reason in ("SAFETY", "IMAGE_SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "RECITATION",
                                 "IMAGE_PROHIBITED_CONTENT", "IMAGE_RECITATION", "SPII"):
            raise HttpError("refused", f"Google's content rules refused this picture ({blocked or reason})."
                                       f"{' It said: ' + said[:300] if said else ''}")
        raise HttpError("http", f"Google answered without a picture{f' ({reason})' if reason else ''}."
                                f"{' It said: ' + said[:300] if said else ''}")

    async def made(self, model: str, parts: list[dict], shape: str | None, quality: str) -> bytes:
        # A picture being changed keeps its own shape and size: only a new one is given them.
        image: dict[str, Any] = {}
        if shape:
            image["aspectRatio"] = RATIO[shape]
            if model not in self.ONE_SIZE:
                image["imageSize"] = "2K" if quality == "high" else "1K"
        config: dict[str, Any] = {"responseModalities": ["Image"]}
        if image:
            config["responseFormat"] = {"image": image}
        answer = await self.request("POST", f"/models/{quote(model, safe='')}:generateContent", write=True,
                                    json={"contents": [{"parts": parts}], "generationConfig": config})
        return self.read(answer)

    async def generate(self, prompt, shape, quality, count, seed, fmt, transparent, model) -> Made:
        model, notes = self.chosen(model, quality), []
        if seed is not None:
            notes.append("Google takes no seed here: the same prompt gives a different picture each time.")
        if transparent:
            notes.append("Google makes no transparent background: the picture is opaque.")
        # One picture to a request.
        found = [await self.made(model, [{"text": prompt}], shape, quality) for _ in range(count)]
        return Made(found, model, None, notes)

    async def edit(self, prompt, pictures, quality, fmt, model) -> Made:
        model = model or self.model or self.MODEL
        parts = [{"text": prompt}, *[{"inline_data": {"mime_type": kind,
                                                      "data": base64.b64encode(data).decode("ascii")}}
                                     for data, kind in pictures]]
        return Made([await self.made(model, parts, None, quality)], model)


# -- FLUX ------------------------------------------------------------------------------------------------------------

class Flux(Provider):
    ID, NAME, SERVICE, BASE = "flux", "FLUX", "Black Forest Labs", FLUX_BASE_URL
    MODEL = "flux-2-pro"
    DRAFT = "flux-2-klein-9b"
    #: How long a picture is waited for once it is asked, and how often it is asked after.
    WAIT_FOR, EVERY = 200.0, 1.5
    WAITING = {"Pending", "Reasoning", "Generating"}
    MODERATED = {"Request Moderated", "Content Moderated"}
    OWN = ".bfl.ai"

    def auth(self) -> dict[str, str]:
        if not self.token:
            raise self.missing_key()
        return {"x-key": self.token}

    def detail(self, response: requests.Response) -> str:
        try:
            said = (response.json() or {}).get("detail")
        except (ValueError, AttributeError):
            return (response.text or "").strip()[:300] or str(response.status_code)
        if isinstance(said, list):
            return "; ".join(f"{'.'.join(str(p) for p in (one.get('loc') or [])[1:])}: {one.get('msg')}"
                             for one in said if isinstance(one, dict))[:400]
        return str(said or response.status_code)[:400]

    def refusal(self, response: requests.Response, method: str, said: str, words: str) -> HttpError:
        if response.status_code == 403:
            # Black Forest Labs answers a key it does not know with 403.
            return HttpError("auth", f"Black Forest Labs refused the API key as missing or invalid: check the key "
                                     f"kept for FLUX on the agent's Credentials tab. ({words})", 403)
        return super().refusal(response, method, said, words)

    def chosen(self, model: str, quality: str) -> str:
        return model or self.model or (self.DRAFT if quality == "draft" else self.MODEL)

    def ours(self, address: str) -> bool:
        """Whether an address the service handed back is the service's own: the key is sent nowhere else."""
        host = (urlsplit(address).hostname or "").lower()
        return host == (urlsplit(self.base).hostname or "").lower() or host.endswith(self.OWN)

    async def made(self, model: str, body: dict[str, Any]) -> tuple[bytes, int | None]:
        started = await self.request("POST", f"/{quote(model, safe='')}", json=body, write=True)
        where = str((started or {}).get("polling_url") or "")
        if not where or not self.ours(where):
            raise HttpError("http", "Black Forest Labs answered without an address of its own to ask for the "
                                    "picture.")
        until = time.monotonic() + self.WAIT_FOR
        while True:
            told = await self.request("GET", where, write=False)
            status = str((told or {}).get("status") or "")
            if status == "Ready":
                break
            if status in self.MODERATED:
                raise HttpError("refused", f"Black Forest Labs' content rules refused this picture ({status}).")
            if status not in self.WAITING:
                raise HttpError("http", f"Black Forest Labs could not make the picture ({status or 'no status'}).")
            if time.monotonic() > until:
                raise HttpError("unknown", "Black Forest Labs was still making the picture after "
                                           f"{int(self.WAIT_FOR)} seconds: it was asked and may be charged, and "
                                           "was not waited for longer.")
            await asyncio.sleep(self.EVERY)
        result = told.get("result") if isinstance(told.get("result"), dict) else {}
        sample = str(result.get("sample") or "")
        if not sample or not self.ours(sample):
            raise HttpError("http", "Black Forest Labs said the picture was ready without saying where it is.")
        seed = result.get("seed") if isinstance(result.get("seed"), int) else None
        # The picture's address is good for ten minutes, and takes no key.
        return await self.download(absolute=sample, authorized=False, what="The picture"), seed

    async def generate(self, prompt, shape, quality, count, seed, fmt, transparent, model) -> Made:
        model, notes = self.chosen(model, quality), []
        width, height = PIXELS[shape]
        if transparent:
            notes.append("FLUX makes no transparent background: the picture is opaque.")
        found, seeds = [], []
        for number in range(count):
            body = {"prompt": prompt, "width": width, "height": height, "output_format": fmt,
                    **({"seed": seed + number} if seed is not None else {})}
            picture, used = await self.made(model, body)
            found.append(picture)
            seeds.append(used if used is not None else (seed + number if seed is not None else None))
        return Made(found, model, seeds[0], notes)

    async def edit(self, prompt, pictures, quality, fmt, model) -> Made:
        model = model or self.model or self.MODEL
        body: dict[str, Any] = {"prompt": prompt, "output_format": fmt}
        for number, (data, _) in enumerate(pictures, 1):
            body["input_image" if number == 1 else f"input_image_{number}"] = base64.b64encode(data).decode("ascii")
        picture, seed = await self.made(model, body)
        return Made([picture], model, seed)


# -- the free service ------------------------------------------------------------------------------------------------

class Free(Provider):
    """Pollinations' open picture address: no key, one picture to a request, and a small allowance for a caller it
    does not know (about one request in fifteen seconds). It is the service's older address, kept open by its
    makers' choice: it may be slow, may mark a picture with its logo, and may stop."""

    ID, NAME, SERVICE, BASE = "free", "the free service", "Pollinations", FREE_BASE_URL
    MODEL = "flux"
    DRAFT = "turbo"
    EDITS = False
    #: The prompt travels in the address: longer than this, and addresses stop being carried whole.
    PROMPT_MOST = 1500
    READ_TIMEOUT = 120
    SEEDS = 2_147_483_647

    def __init__(self, secret: dict[str, Any] | None = None):
        Http.__init__(self, "", base_for("free", self.BASE))
        self.model = ""

    def auth(self) -> dict[str, str]:
        return {}

    def chosen(self, model: str, quality: str) -> str:
        return model or (self.DRAFT if quality == "draft" else self.MODEL)

    async def generate(self, prompt, shape, quality, count, seed, fmt, transparent, model) -> Made:
        if len(prompt) > self.PROMPT_MOST:
            raise HttpError("invalid", f"The free service takes a prompt of at most {self.PROMPT_MOST} characters; "
                                       f"this one has {len(prompt)}. Shorten it, or use a provider with a key.")
        model, notes = self.chosen(model, quality), []
        width, height = PIXELS[shape]
        seed = random.randint(1, self.SEEDS) if seed is None else seed
        if count > 1:
            notes.append("The free service makes one picture to a request: ask again for another.")
        if transparent:
            notes.append("The free service makes no transparent background: the picture is opaque.")
        # A read, and asked once: the service counts every request against the caller's allowance.
        attempts, self.ATTEMPTS = self.ATTEMPTS, 1
        try:
            response = await self.request(
                "GET", f"/prompt/{quote(prompt, safe='')}", raw=True, authorized=False, write=False,
                params={"width": width, "height": height, "seed": seed, "model": model, "nologo": "true"})
        finally:
            self.ATTEMPTS = attempts
        kind = str(response.headers.get("Content-Type") or "").lower()
        if not kind.startswith("image/") or not response.content:
            raise HttpError("http", "The free service answered with something that is not a picture: it may be "
                                    "busy or closed. Try again in a minute, or use a provider with a key.")
        return Made([response.content], model, seed, notes)


CLIENTS = {"openai": OpenAI, "google": Google, "flux": Flux}
KEYED = ("google", "openai", "flux")
NAMES = {"openai": "OpenAI", "google": "Google", "flux": "FLUX", "free": "the free service"}
