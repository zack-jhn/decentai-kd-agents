"""What a memory never holds: a password, a key, a token, a card number.

A memory is read back into chats for months, and its title and tags are kept in plain text. A credential does not
belong there, so text that looks like one is refused before anything is written. These are patterns, not proof:
they catch the common shapes and say which one matched, and a secret in a shape they do not know passes.
"""

from __future__ import annotations

import re

PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
#: Keys that say what they are by how they start: the prefixes providers give their own.
PREFIXED = re.compile(
    r"(?<![A-Za-z0-9])(?:sk|pk|rk|dk|fc|tvly|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xoxb|xoxp|xoxa|xoxs)[-_]"
    r"[A-Za-z0-9_\-]{20,}")
AWS = re.compile(r"(?<![A-Z0-9])A[KS]IA[0-9A-Z]{16}(?![A-Z0-9])")
GOOGLE = re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{30,}")
JWT = re.compile(r"(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")
BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-\.=]{20,}")
#: "password: hunter2go", "my api key is 9f8e7d6c": the word, then a value with a digit in it. A value of letters
#: alone is most often a sentence going on ("my password is terrible"), and is let through.
NAMED = re.compile(
    r"(?i)\b(pass ?word|passwd|passcode|pwd|pin code|secret key|secret|api[ _\-]?key|access[ _\-]?key|"
    r"auth[ _\-]?token|token)\b\s*(?:is|was|:|=|->)\s*[\"'`]?(?=[^\s\"'`]*\d)[^\s\"'`]{6,}")
#: Not a number that starts with +: that is a telephone number, however long.
DIGITS = re.compile(r"(?<![\d.+])(?:\d[ \-]?){12,18}\d(?![\d.])")


def luhn(number: str) -> bool:
    total, double = 0, False
    for digit in reversed(number):
        value = int(digit)
        if double:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
        double = not double
    return total % 10 == 0


def card(text: str) -> bool:
    """A run of 13 to 19 digits, spaced or dashed as cards are printed, that passes the check digit."""
    for found in DIGITS.finditer(text):
        number = re.sub(r"[ \-]", "", found.group())
        if 13 <= len(number) <= 19 and len(set(number)) > 1 and luhn(number):
            return True
    return False


def secret_like(*texts: str) -> str:
    """What these texts look like they hold, in words for the person; empty when nothing was recognised."""
    text = "\n".join(str(t) for t in texts if t)
    if PRIVATE_KEY.search(text):
        return "a private key"
    if PREFIXED.search(text) or AWS.search(text) or GOOGLE.search(text) or JWT.search(text) or BEARER.search(text):
        return "an API key or token"
    if NAMED.search(text):
        return "a password, key or token written out"
    if card(text):
        return "a card number"
    return ""
