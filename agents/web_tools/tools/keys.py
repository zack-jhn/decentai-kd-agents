"""Which provider a call works with: the ones whose key is kept, in the order a function prefers them, each tried
until one answers.

A key is a secret the person typed on the platform's form; this agent never sees it typed, and reads it only when
it is about to use it (``record.read`` of a secret is the platform's to gate). Whether a key is kept is told from
``record.list``, which names records without their secret values and costs nothing.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from standard import ResourceDenied
from standard.http import HttpError

from .providers import CLIENTS, NAMES, Provider

#: Failures after which another provider is worth asking: this one's key, credits or moment, not the request.
PASSED_ON = {"auth", "quota", "rate", "http", "denied", "unknown", "refused", "failed"}


def named(providers: list[str] | tuple[str, ...]) -> str:
    names = [NAMES[p] for p in providers]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


async def kept(call, providers: list[str] | tuple[str, ...]) -> list[str]:
    """Those of ``providers`` that have a key kept, in the order given."""
    return [provider for provider in providers if await call.records.list(provider)]


def no_key(what: str, providers: list[str] | tuple[str, ...]) -> tuple[dict[str, Any], str]:
    """The answer when nothing can do the work: which key would, and how a person adds one."""
    return {"error": f"{what} needs a {named(providers)} API key, and none is kept. A person adds one with "
                     f"web_connect (it is typed on the platform's form, never in the chat) or on the agent's "
                     f"Credentials tab.",
            "kind": "auth", "providers": list(providers)}, "error"


async def client(call, provider: str) -> Provider:
    """A client over the provider's kept key."""
    secret = (await call.records.read(provider))["fields"]
    return CLIENTS[provider](secret)


async def first_to_answer(call, order: list[str], ask: Callable[[Provider], Awaitable[Any]]):
    """``ask`` put to each provider of ``order`` until one answers: (its id, its answer, those passed over and
    why). With none answering: (``""``, the last failure as an error result, those passed over)."""
    tried: list[dict[str, str]] = []
    failure: dict[str, Any] = {"error": "No provider was asked.", "kind": "http"}
    for provider in order:
        try:
            api = await client(call, provider)
        except ResourceDenied as refused:
            kind = refused.code or "refused"
            failure = {"error": f"The {NAMES[provider]} key could not be read: {refused}", "kind": kind}
            tried.append({"provider": provider, "kind": kind, "problem": failure["error"][:300]})
            continue
        try:
            return provider, await ask(api), tried
        except HttpError as failed:
            failure = {"error": failed.message, "kind": failed.kind}
            tried.append({"provider": provider, "kind": failed.kind, "problem": failed.message[:300]})
            if failed.kind not in PASSED_ON:
                # The request itself was refused: another provider would be asked the same thing.
                break
        finally:
            api.close()
    return "", failure, tried
