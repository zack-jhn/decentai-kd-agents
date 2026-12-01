"""What a code says: the text a phone's camera reads out of it, in the forms phones act on.

A link opens, a WIFI: line joins a network, a vCard offers to save a contact, a mailto: opens a draft, a VEVENT
offers to add an event. Each form has its own way of escaping the marks it uses for itself; getting that wrong is
how a code scans and then does nothing, so it is done here and not left to whoever calls.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote


class NotMade(Exception):
    """A code that cannot be made as asked; its words say why."""


def tidy(text: Any, most: int = 400) -> str:
    return " ".join(str(text if text is not None else "").split())[:most]


def plain(given: dict[str, Any]) -> str:
    text = str(given.get("text") or "").strip()
    if not text:
        raise NotMade("There is nothing to put in the code: give text, a link for instance.")
    return text


def wifi(given: dict[str, Any]) -> str:
    def kept(text: str) -> str:
        return "".join("\\" + letter if letter in '\\;,:"' else letter for letter in text)

    name, password = str(given.get("ssid") or "").strip(), str(given.get("password") or "")
    security = str(given.get("security") or ("WPA" if password else "nopass"))
    if not name:
        raise NotMade("A Wi-Fi code needs the network's name, its ssid.")
    if security != "nopass" and not password:
        raise NotMade("A network with security needs its password; for an open network, say security nopass.")
    if security == "WPA" and not 8 <= len(password) <= 63:
        raise NotMade("A WPA password is 8 to 63 characters long; this one is not, so the code would not join.")
    return (f"WIFI:T:{security};S:{kept(name)};" + (f"P:{kept(password)};" if security != "nopass" else "")
            + ("H:true;" if given.get("hidden") else "") + ";")


def contact(given: dict[str, Any]) -> str:
    def kept(text: str) -> str:
        return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")

    name = tidy(given.get("name"), 120)
    if not name:
        raise NotMade("A contact code needs the person's name.")
    first, _, last = name.rpartition(" ")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{kept(last)};{kept(first)}", f"FN:{kept(name)}"]
    for key, label, most in (("organization", "ORG", 120), ("title", "TITLE", 120), ("phone", "TEL;TYPE=CELL", 40),
                             ("email", "EMAIL", 160), ("url", "URL", 300), ("note", "NOTE", 300)):
        value = tidy(given.get(key), most)
        if value:
            lines.append(f"{label}:{value if key in ('phone', 'email', 'url') else kept(value)}")
    address = tidy(given.get("address"), 240)
    if address:
        lines.append(f"ADR:;;{kept(address)};;;;")
    if len(lines) == 4:
        raise NotMade("A contact code needs something besides the name: a phone, an email, a link.")
    return "\n".join(lines + ["END:VCARD"])


def email(given: dict[str, Any]) -> str:
    to = tidy(given.get("to"), 200)
    if "@" not in to or " " in to:
        raise NotMade("An email code needs the address it writes to.")
    more = [f"{key}={quote(str(given.get(key) or '').strip(), safe='')}" for key in ("subject", "body")
            if str(given.get(key) or "").strip()]
    return f"mailto:{to}" + ("?" + "&".join(more) if more else "")


def event(given: dict[str, Any]) -> str:
    def kept(text: str) -> str:
        return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")

    def moment(key: str) -> tuple[str, bool]:
        raw = str(given.get(key) or "").strip()
        try:
            when = datetime.fromisoformat(raw)
        except ValueError:
            raise NotMade(f"An event's {key} is a date, or a date and a time, written like 2026-12-05 or "
                          f"2026-12-05T18:00; '{raw[:30]}' is not.") from None
        whole_day = len(raw) <= 10
        return (when.strftime("%Y%m%d") if whole_day else when.strftime("%Y%m%dT%H%M%S")), whole_day

    title = tidy(given.get("title"), 160)
    if not title:
        raise NotMade("An event code needs the event's title.")
    start, whole_day = moment("start")
    lines = ["BEGIN:VEVENT", f"SUMMARY:{kept(title)}",
             f"DTSTART{';VALUE=DATE' if whole_day else ''}:{start}"]
    if str(given.get("end") or "").strip():
        end, end_whole = moment("end")
        if end_whole != whole_day or end < start:
            raise NotMade("An event's end is written the same way as its start, and is not before it.")
        lines.append(f"DTEND{';VALUE=DATE' if whole_day else ''}:{end}")
    for key, label in (("location", "LOCATION"), ("description", "DESCRIPTION")):
        value = tidy(given.get(key), 300)
        if value:
            lines.append(f"{label}:{kept(value)}")
    return "\n".join(lines + ["END:VEVENT"])
