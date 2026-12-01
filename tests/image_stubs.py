"""Loopback OpenAI, Gemini, Black Forest Labs and Pollinations: the part of each API the Images agent calls, over
real HTTP, answering with real (small, plain-coloured) pictures.

Each behaves the way its reference documents it (read 30 November 2026), in the ways that catch a client out:

- a missing or wrong key is refused as each provider refuses it, in its own error shape and its own header
  (OpenAI ``Authorization: Bearer``, Gemini ``x-goog-api-key``, Black Forest Labs ``x-key``);
- a request field the API does not have is refused, so a misspelt or invented field fails its test instead of
  being quietly ignored;
- values are held to what the reference allows: OpenAI ``size``, ``quality``, ``output_format`` and ``n``; Gemini
  ``aspectRatio`` and ``imageSize`` (case as written), and a lite model that takes ``1K`` only; a FLUX width and
  height of at least 64 and an ``output_format`` it knows;
- Black Forest Labs is a job: the first answer is an address to ask, ``Pending`` for ``pending`` asks, then
  ``Ready`` with a picture served from another host of its own, without a key;
- ``refuse_content`` makes each refuse the picture the way its content rules do;
- ``exhausted`` answers that many requests 429; ``out_of_credits`` answers as each says "no credits".

Every request is recorded (``requests``: method, path, body, key, query) so a test can hold the agent to exactly
what it sent.
"""

from __future__ import annotations

import base64
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image

from tests.conftest import stands_for

KEY = "test-key"


def picture(width: int = 64, height: int = 64, fmt: str = "png", colour=(200, 30, 30), alpha: Optional[int] = None,
            exif: bool = False) -> bytes:
    """A real picture of one colour: enough for a program to open, measure and convert."""
    image = Image.new("RGBA" if alpha is not None else "RGB", (width, height),
                      (*colour, alpha) if alpha is not None else colour)
    held = io.BytesIO()
    extra = {}
    if exif:
        made = Image.Exif()
        made[0x010F] = "Qamar Cameras"   # the maker
        extra["exif"] = made
    image.save(held, {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP", "gif": "GIF"}[fmt], **extra)
    return held.getvalue()


def sized(text: str) -> tuple[int, int]:
    width, height = text.split("x")
    return int(width), int(height)


class Stub:
    HOST = ""
    PREFIX = ""

    def __init__(self):
        self.requests: list[dict[str, Any]] = []
        self.exhausted = 0
        self.out_of_credits = False
        self.refuse_content = False
        self.silent = False
        self._server: Optional[ThreadingHTTPServer] = None
        self.base = self.origin = ""
        self.port = 0

    def key_of(self, headers) -> str:
        value = headers.get("Authorization") or ""
        return value[7:] if value.startswith("Bearer ") else ""

    def answer(self, method: str, path: str, body: Any, key: str, query: dict) -> tuple:
        raise NotImplementedError

    def start(self):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def handle_one(self, method: str):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError:
                    body = None
                split = urlsplit(self.path)
                query = {k: v[0] for k, v in parse_qs(split.query).items()}
                key = stub.key_of(self.headers)
                stub.requests.append({"method": method, "path": split.path, "body": body, "key": key, "query": query})
                status, content, kind = stub.answer(method, split.path, body, key, query)
                data = content if isinstance(content, bytes) else json.dumps(content).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                if status == 429:
                    self.send_header("Retry-After", "30")
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):  # noqa: N802
                self.handle_one("POST")

            def do_GET(self):  # noqa: N802
                self.handle_one("GET")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.origin = stands_for(self.HOST, self._server)
        self.port = self._server.server_address[1]
        self.base = self.origin + self.PREFIX
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def secret(self, api_key: str = KEY, **more: str) -> dict[str, str]:
        return {"api_key": api_key, "api_base_url": self.base, **more}

    def sent(self, path: str, method: str = "POST") -> list[Any]:
        return [r["body"] for r in self.requests if r["path"] == self.PREFIX + path and r["method"] == method]


JSON = "application/json"


# -- OpenAI ----------------------------------------------------------------------------------------------------------

class OpenAIStub(Stub):
    HOST, PREFIX = "api.openai.com", "/v1"
    MODELS = {"gpt-image-1.5", "gpt-image-2", "gpt-image-2-2026-04-21", "gpt-image-2.5-sunburst",
              "gpt-image-2.5-flare", "gpt-image-2.6-sunburst", "gpt-image-2.6-flare", "gpt-image-1-mini",
              "chatgpt-image-latest"}
    ANY_SIZE = {"gpt-image-2", "gpt-image-2-2026-04-21", "gpt-image-2.5-sunburst", "gpt-image-2.5-flare"}
    GENERATE = {"model", "prompt", "background", "complexity", "frame_count", "frame_duration_ms", "moderation", "n",
                "output_compression", "output_format", "partial_images", "quality", "safety_identifier", "size",
                "stream", "svg", "user"}
    EDIT = (GENERATE | {"images", "mask", "markup", "input_fidelity"})

    @staticmethod
    def said(status: int, words: str, code: str, kind: str = "invalid_request_error") -> tuple:
        return status, {"error": {"message": words, "type": kind, "param": None, "code": code}}, JSON

    def held(self, body: dict, allowed: set) -> Optional[tuple]:
        unknown = sorted(set(body) - allowed)
        if unknown:
            return self.said(400, f"Unknown parameter: '{unknown[0]}'.", "unknown_parameter")
        if body.get("model") not in self.MODELS:
            return self.said(404, f"The model '{body.get('model')}' does not exist or you do not have access to it.",
                             "model_not_found")
        if not isinstance(body.get("prompt"), str) or not 1 <= len(body["prompt"]) <= 32000:
            return self.said(400, "Invalid 'prompt'.", "invalid_value")
        if body.get("quality", "auto") not in ("low", "medium", "high", "auto"):
            return self.said(400, f"Invalid value: '{body.get('quality')}' for 'quality'.", "invalid_value")
        if body.get("output_format", "png") not in ("png", "webp", "jpeg"):
            return self.said(400, "Invalid 'output_format'.", "invalid_value")
        if not isinstance(body.get("n", 1), int) or not 1 <= body.get("n", 1) <= 10:
            return self.said(400, "Invalid 'n'.", "invalid_value")
        size = body.get("size", "auto")
        if size not in ("auto", "1024x1024", "1536x1024", "1024x1536"):
            try:
                width, height = sized(size)
            except ValueError:
                return self.said(400, f"Invalid size '{size}'.", "invalid_value")
            if body["model"] not in self.ANY_SIZE or width % 16 or height % 16 or not 1 / 3 <= width / height <= 3:
                return self.said(400, f"Invalid size '{size}' for {body['model']}.", "invalid_value")
        if body.get("background") == "transparent" and body.get("output_format", "png") == "jpeg":
            return self.said(400, "Transparent background requires png or webp.", "invalid_value")
        return None

    def answer(self, method, path, body, key, query):
        if key != KEY:
            return self.said(401, "Incorrect API key provided.", "invalid_api_key")
        if self.exhausted > 0:
            self.exhausted -= 1
            return self.said(429, "Rate limit reached for images per minute.", "rate_limit_exceeded")
        if self.out_of_credits:
            return self.said(429, "You exceeded your current quota, please check your plan and billing details.",
                             "insufficient_quota", "insufficient_quota")
        if not isinstance(body, dict):
            return self.said(400, "The body is not a JSON object.", "invalid_json")
        if method == "POST" and path == "/v1/images/generations":
            wrong = self.held(body, self.GENERATE)
        elif method == "POST" and path == "/v1/images/edits":
            wrong = self.held(body, self.EDIT)
            images = body.get("images")
            if not wrong and (not isinstance(images, list) or not 1 <= len(images) <= 16 or not all(
                    isinstance(i, dict) and set(i) <= {"image_url", "file_id"} and
                    str(i.get("image_url", "")).startswith(("data:image/", "https://")) for i in images)):
                wrong = self.said(400, "Invalid 'images'.", "invalid_value")
        else:
            return self.said(404, "Unknown request URL.", "unknown_url")
        if wrong:
            return wrong
        if self.refuse_content:
            return self.said(400, "Your request was rejected by the safety system.", "moderation_blocked")
        fmt = body.get("output_format", "png")
        width, height = sized(body["size"]) if body.get("size", "auto") != "auto" else (1024, 1024)
        alpha = 0 if body.get("background") == "transparent" else None
        made = [{"b64_json": base64.b64encode(picture(width // 8, height // 8, fmt, (30, 30, 200 - n), alpha)).decode()}
                for n in range(body.get("n", 1))]
        return 200, {"created": 1796000000, "data": made, "output_format": fmt,
                     "usage": {"input_tokens": 10, "output_tokens": 100, "total_tokens": 110}}, JSON


# -- Gemini ----------------------------------------------------------------------------------------------------------

class GeminiStub(Stub):
    HOST, PREFIX = "generativelanguage.googleapis.com", "/v1"
    MODELS = {"gemini-3.1-flash-image", "gemini-3.1-flash-lite-image", "gemini-3-pro-image", "gemini-2.5-flash-image"}
    RATIOS = {"1:1", "1:4", "1:8", "2:3", "3:2", "3:4", "4:1", "4:3", "4:5", "5:4", "8:1", "9:16", "16:9", "21:9"}
    SHAPE = {"1:1": (64, 64), "3:2": (96, 64), "2:3": (64, 96), "16:9": (128, 72), "9:16": (72, 128)}

    def key_of(self, headers) -> str:
        return headers.get("x-goog-api-key") or ""

    @staticmethod
    def said(status: int, words: str, code: str) -> tuple:
        return status, {"error": {"code": status, "message": words, "status": code}}, JSON

    def answer(self, method, path, body, key, query):
        if key != KEY:
            return self.said(400, "API key not valid. Please pass a valid API key.", "INVALID_ARGUMENT")
        if self.exhausted > 0:
            self.exhausted -= 1
            return self.said(429, "Resource has been exhausted (e.g. check rate limits).", "RESOURCE_EXHAUSTED")
        if self.out_of_credits:
            return self.said(429, "You exceeded your current quota, please check your plan and billing details.",
                             "RESOURCE_EXHAUSTED")
        if method != "POST" or not path.startswith("/v1/models/") or not path.endswith(":generateContent"):
            return self.said(404, "Requested entity was not found.", "NOT_FOUND")
        model = unquote(path[len("/v1/models/"):-len(":generateContent")])
        if model not in self.MODELS:
            return self.said(404, f"models/{model} is not found for API version v1.", "NOT_FOUND")
        if not isinstance(body, dict) or set(body) - {"contents", "generationConfig", "safetySettings",
                                                       "systemInstruction"}:
            return self.said(400, "Invalid JSON payload received. Unknown name.", "INVALID_ARGUMENT")
        config = body.get("generationConfig") or {}
        if set(config) - {"responseModalities", "responseFormat", "temperature", "seed"}:
            return self.said(400, f"Invalid JSON payload received. Unknown name "
                                  f"\"{sorted(set(config) - {'responseModalities', 'responseFormat'})[0]}\" at "
                                  f"'generation_config': Cannot find field.", "INVALID_ARGUMENT")
        image = ((config.get("responseFormat") or {}).get("image")) or {}
        if set(image) - {"aspectRatio", "imageSize"} or image.get("aspectRatio", "1:1") not in self.RATIOS:
            return self.said(400, "Invalid value at 'generation_config.response_format.image'.", "INVALID_ARGUMENT")
        size = image.get("imageSize")
        if size is not None and (size not in ("512", "1K", "2K", "4K") or (
                model in ("gemini-3.1-flash-lite-image", "gemini-2.5-flash-image") and size != "1K")):
            return self.said(400, f"Image size {size} is not supported by {model}.", "INVALID_ARGUMENT")
        try:
            parts = body["contents"][0]["parts"]
            assert parts and all(set(p) <= {"text", "inline_data", "inlineData"} for p in parts)
            for part in parts:
                held = part.get("inline_data")
                if held is not None:
                    assert set(held) == {"mime_type", "data"} and held["mime_type"].startswith("image/")
                    Image.open(io.BytesIO(base64.b64decode(held["data"]))).load()
        except (KeyError, IndexError, TypeError, AssertionError, OSError):
            return self.said(400, "Invalid value at 'contents'.", "INVALID_ARGUMENT")
        if self.refuse_content:
            return 200, {"candidates": [{"finishReason": "IMAGE_SAFETY", "content": {"parts": []}}]}, JSON
        if self.silent:
            return 200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"text": "I can describe that scene for you instead."}]}}]}, JSON
        width, height = self.SHAPE.get(image.get("aspectRatio", "1:1"), (64, 64))
        scale = 2 if size == "2K" else 1
        made = base64.b64encode(picture(width * scale, height * scale, "png", (30, 160, 60))).decode()
        thought = base64.b64encode(picture(8, 8, "png", (0, 0, 0))).decode()
        return 200, {"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [
            {"thought": True, "inlineData": {"mimeType": "image/png", "data": thought}},
            {"inlineData": {"mimeType": "image/png", "data": made}}]}}]}, JSON


# -- Black Forest Labs -----------------------------------------------------------------------------------------------

class FluxStub(Stub):
    HOST, PREFIX = "api.bfl.ai", "/v1"
    MODELS = {"flux-2-pro", "flux-2-flex", "flux-2-klein-9b"}
    FIELDS = {"prompt", "user", "disable_pup", "width", "height", "seed", "safety_tolerance", "output_format",
              "webhook_url", "webhook_secret", "input_image", *[f"input_image_{n}" for n in range(2, 9)]}

    def __init__(self):
        super().__init__()
        self.pending = 1
        self.jobs: dict[str, dict[str, Any]] = {}
        self.failing = ""

    def key_of(self, headers) -> str:
        return headers.get("x-key") or ""

    @staticmethod
    def invalid(field: str, words: str) -> tuple:
        return 422, {"detail": [{"loc": ["body", field], "msg": words, "type": "value_error"}]}, JSON

    def answer(self, method, path, body, key, query):
        if path.startswith("/sample/"):
            # The picture itself: another host of the service's own, and no key.
            job = self.jobs.get(path.rsplit("/", 1)[-1].split(".")[0])
            if job is None or key:
                return 403, {"detail": "Forbidden"}, JSON
            return 200, job["picture"], f"image/{job['format']}"
        if key != KEY:
            return 403, {"detail": "Not authenticated - Invalid Authentication"}, JSON
        if self.exhausted > 0:
            self.exhausted -= 1
            return 429, {"detail": "Rate limit exceeded: too many active tasks."}, JSON
        if self.out_of_credits:
            return 402, {"detail": "Insufficient credits."}, JSON
        if method == "GET" and path == "/v1/get_result":
            job = self.jobs.get(query.get("id", ""))
            if job is None:
                return 200, {"id": query.get("id", ""), "status": "Task not found", "result": None}, JSON
            if self.failing:
                return 200, {"id": job["id"], "status": self.failing, "result": None}, JSON
            if job["asked"] < self.pending:
                job["asked"] += 1
                return 200, {"id": job["id"], "status": "Pending", "result": None, "progress": 0.4}, JSON
            sample = f"http://delivery-eu1.bfl.ai:{self.port}/sample/{job['id']}.{job['format']}"
            return 200, {"id": job["id"], "status": "Ready",
                         "result": {"sample": sample, "seed": job["seed"], "prompt": job["prompt"]}}, JSON
        model = path[len("/v1/"):]
        if method != "POST" or model not in self.MODELS:
            return 404, {"detail": "Not Found"}, JSON
        if not isinstance(body, dict) or not isinstance(body.get("prompt"), str) or not body["prompt"]:
            return self.invalid("prompt", "Field required")
        unknown = sorted(set(body) - self.FIELDS)
        if unknown:
            return self.invalid(unknown[0], "Extra inputs are not permitted")
        if body.get("output_format", "jpeg") not in ("jpeg", "png", "webp"):
            return self.invalid("output_format", "Input should be 'jpeg', 'png' or 'webp'")
        for side in ("width", "height"):
            if side in body and (not isinstance(body[side], int) or body[side] < 64):
                return self.invalid(side, "Input should be greater than or equal to 64")
        for name in [n for n in body if n.startswith("input_image")]:
            try:
                Image.open(io.BytesIO(base64.b64decode(body[name], validate=True))).load()
            except (ValueError, OSError):
                return self.invalid(name, "Input is not a valid image")
        number = f"job{len(self.jobs) + 1}"
        fmt = body.get("output_format", "jpeg")
        width, height = body.get("width", 1024), body.get("height", 1024)
        self.jobs[number] = {"id": number, "asked": 0, "format": fmt, "prompt": body["prompt"],
                             "seed": body.get("seed", 4242),
                             "picture": picture(width // 8, height // 8, fmt, (120, 40, 160))}
        if self.refuse_content:
            self.failing = "Content Moderated"
        return 200, {"id": number, "polling_url": f"{self.base}/get_result?id={number}", "cost": 3.0}, JSON


# -- Pollinations ----------------------------------------------------------------------------------------------------

class FreeStub(Stub):
    HOST, PREFIX = "image.pollinations.ai", ""
    PARAMS = {"width", "height", "seed", "model", "nologo", "referrer"}

    def answer(self, method, path, body, key, query):
        if key:
            return 400, {"error": "This address takes no key."}, JSON
        if self.exhausted > 0:
            self.exhausted -= 1
            return 429, {"error": "Rate limit exceeded. Anonymous tier: 1 request per 15 seconds."}, JSON
        if self.silent:
            return 200, b"<html><body>Service temporarily unavailable</body></html>", "text/html"
        if method != "GET" or not path.startswith("/prompt/") or not unquote(path[len("/prompt/"):]):
            return 404, {"error": "Not found"}, JSON
        if set(query) - self.PARAMS or query.get("model", "flux") not in ("flux", "turbo"):
            return 400, {"error": "Unknown parameter or model."}, JSON
        return 200, picture(int(query.get("width", 1024)) // 8, int(query.get("height", 1024)) // 8, "jpeg",
                            (220, 150, 20)), "image/jpeg"
