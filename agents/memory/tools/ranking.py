"""How a memory is ranked against a query: by the words they share, counted in code.

No model reads the memories and nothing leaves the program. A word found in a title or a tag counts most, a word
in the text less; a memory holding more of the query's words ranks above one holding fewer; the query found whole,
as a phrase, adds to that. The same query over the same memories always gives the same order.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

WORD = re.compile(r"\w+", re.UNICODE)
#: Words so common in a question that sharing them says nothing. Short on purpose: a word left out here can never
#: be searched for.
COMMON = frozenset("""a an and are as at be but by did do does for from had has have how i in is it me my of on or our
so that the their them they this to was we were what when where which who why will with you your about""".split())
TITLE, TAG, TEXT, AGAIN, START, PHRASE = 3.0, 3.0, 1.0, 0.5, 0.5, 2.0
#: A word of the query matches the start of a longer word ("deploy" finds "deployment") from this length up.
START_FROM = 4


def plain(text: str) -> str:
    """Text as it is compared: one case, accents and Arabic marks dropped, so "café" finds "cafe"."""
    decomposed = unicodedata.normalize("NFKD", str(text).casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def words(text: str) -> list[str]:
    return [w for w in WORD.findall(plain(text)) if len(w) > 1 or not w.isascii()]


def asked(query: str) -> list[str]:
    """The query's words, each once, in the order given; the common ones dropped unless nothing else is left."""
    found = list(dict.fromkeys(words(query)))
    kept = [w for w in found if w not in COMMON]
    return kept or found


def score(query: list[str], phrase: str, title: str, tags: list[str], text: str) -> tuple[float, list[str]]:
    """How well one memory answers the query's words, and which of them it holds."""
    in_title, in_text = set(words(title)), Counter(words(text))
    in_tags = {w for tag in tags for w in words(tag)}
    total, matched = 0.0, []
    for word in query:
        found = 0.0
        if word in in_title:
            found += TITLE
        elif len(word) >= START_FROM and any(w.startswith(word) for w in in_title):
            found += TITLE / 2
        if word in in_tags:
            found += TAG
        count = in_text.get(word, 0)
        if count:
            found += TEXT + min(count - 1, 2) * AGAIN
        elif len(word) >= START_FROM and any(w.startswith(word) for w in in_text):
            found += START
        if found:
            total += found
            matched.append(word)
    if not matched:
        return 0.0, []
    # A memory holding every word of the query keeps its whole score; one holding half of them, three quarters.
    total *= 0.5 + 0.5 * len(matched) / len(query)
    if len(query) > 1 and phrase and phrase in " ".join(words(f"{title}\n{text}")):
        total += PHRASE
    return round(total, 2), matched
