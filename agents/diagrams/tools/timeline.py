"""A timeline: what happened, or is to happen, in order, along one line.

Across the page, events sit on cards above and below the line by turns, so twice as many fit as would in one
row. Down the page, each event has a row of its own, with room for a sentence or two: the way to draw a plan or
a history with more to say.
"""

from __future__ import annotations

from typing import Any

from .kit import THEMES, TINTS, NotDrawn, Svg, arrived, checked, colour, footed, headed, tidy, width, wrapped

MOST_ACROSS, MOST_DOWN = 12, 30
MARGIN = 36
WHEN, TITLE, TEXT = 12.0, 14.5, 12.5
CARD, PAD = 184.0, 13.0


def read(given: dict[str, Any], dark: bool) -> list[dict[str, Any]]:
    events = []
    for turn, raw in enumerate(given.get("events") or []):
        if not isinstance(raw, dict):
            raise NotDrawn("Each event is a date, a title and, if wanted, a text.")
        when, title, text = tidy(raw.get("date"), 40), tidy(raw.get("title"), 90), tidy(raw.get("text"), 260)
        if not title and not when:
            raise NotDrawn(f"Event {turn + 1} has neither a date nor a title.")
        checked(when, title, text)
        asked = str(raw.get("color") or "")
        events.append({"when": when, "title": title or when, "text": text,
                       "dot": colour(asked, 0, dark) if asked else THEMES["dark" if dark else "light"]["accent"],
                       "done": raw.get("done")})
    if not events:
        raise NotDrawn("A timeline needs its events: each a date and a title.")
    return events


def drawn(given: dict[str, Any], progress: float = 1.0) -> tuple[str, float, float, dict[str, Any]]:
    """The timeline as SVG, its size, and what it holds. ``progress`` under 1 is a frame of its animation: the
    events come in one after another."""
    theme_name = str(given.get("theme") or "light")
    theme, dark = THEMES[theme_name], theme_name == "dark"
    events = read(given, dark)
    down = str(given.get("direction") or ("right" if len(events) <= MOST_ACROSS else "down")) == "down"
    most = MOST_DOWN if down else MOST_ACROSS
    if len(events) > most:
        raise NotDrawn(f"A timeline {'down' if down else 'across'} the page holds {most} events at most; this has "
                       f"{len(events)}." + ("" if down else " Draw it with direction 'down', which holds 30."))
    title, subtitle, source = tidy(given.get("title"), 120), tidy(given.get("subtitle"), 200), tidy(given.get("source"), 160)
    checked(title, subtitle, source)
    svg = Svg()
    info = {"events": len(events), "direction": "down" if down else "right"}

    def dot(x: float, y: float, event: dict[str, Any]) -> None:
        # A hollow dot for what is still to come, where the events say which are done.
        hollow = event["done"] is False
        svg.circle(x, y, 7.5, fill=theme["page"], stroke=event["dot"], line=3) if hollow else \
            svg.circle(x, y, 7.5, fill=event["dot"], stroke=theme["page"], line=2.5)

    if down:
        when_room = min(150.0, max(width(event["when"], WHEN, True) for event in events))
        line_x = MARGIN + when_room + 26
        # As wide as its longest line needs, between a column and a comfortable measure for reading.
        text_room = max(220.0, min(470.0, max(max(width(event["title"], TITLE, True), width(event["text"], TEXT))
                                              for event in events)))
        wide_all = line_x + 26 + text_room + MARGIN
        y = headed(svg, theme, title, subtitle, wide_all - 2 * MARGIN, MARGIN, MARGIN - 6) if (title or subtitle) \
            else float(MARGIN)
        y += 6
        rows = []
        for event in events:
            heads = wrapped(event["title"], TITLE, text_room, most=2, bold=True)
            body = wrapped(event["text"], TEXT, text_room, most=4) if event["text"] else []
            tall = len(heads) * TITLE * 1.3 + (len(body) * TEXT * 1.4 + 4 if body else 0)
            rows.append((event, heads, body, tall))
        first_y, last_y = y + 9, y + sum(row[3] + 26 for row in rows[:-1]) + 9
        if len(rows) > 1:
            svg.line(line_x, first_y, line_x, last_y, theme["rule"], 3, cap="round")
        for number, (event, heads, body, tall) in enumerate(rows):
            svg.fade = arrived(progress, number, len(rows))
            dot(line_x, y + 9, event)
            for number, line in enumerate(wrapped(event["when"], WHEN, when_room, most=2, bold=True)):
                svg.text(line_x - 22, y + 9 + number * 15, line, WHEN, theme["soft"], anchor="end", bold=True)
            at = y + 9
            for line in heads:
                svg.text(line_x + 26, at, line, TITLE, theme["ink"], anchor="start", bold=True)
                at += TITLE * 1.3
            at += 3
            for line in body:
                svg.text(line_x + 26, at, line, TEXT, theme["soft"], anchor="start")
                at += TEXT * 1.4
            y += tall + 26
        svg.fade = 1.0
        y = footed(svg, theme, source, MARGIN, y - 4, wide_all - 2 * MARGIN)
        return svg.done(wide_all, y + MARGIN - 14, theme["page"]), wide_all, y + MARGIN - 14, info

    # Across: cards by turns above and below the line, each joined to its dot.
    both = len(events) > 3
    slot = (CARD + 20) / 2 if both else CARD + 24
    cards = []
    for event in events:
        heads = wrapped(event["title"], TITLE, CARD - 2 * PAD, most=3, bold=True)
        body = wrapped(event["text"], TEXT, CARD - 2 * PAD, most=5) if event["text"] else []
        tall = 2 * PAD + (WHEN * 1.5 if event["when"] else 0) + len(heads) * TITLE * 1.3 + \
            (len(body) * TEXT * 1.4 + 5 if body else 0)
        cards.append((event, heads, body, tall))
    above = max([card[3] for number, card in enumerate(cards) if both and number % 2 == 1], default=0.0)
    below = max([card[3] for number, card in enumerate(cards) if not both or number % 2 == 0], default=0.0)
    stem = 26.0
    wide_in = slot * (len(events) - 1) + CARD
    wide_all = max(wide_in, 420.0 if (title or subtitle) else 0.0) + 2 * MARGIN
    y = headed(svg, theme, title, subtitle, wide_all - 2 * MARGIN, MARGIN, MARGIN - 6) if (title or subtitle) \
        else float(MARGIN)
    left = MARGIN + (wide_all - 2 * MARGIN - wide_in) / 2 + CARD / 2
    line_y = y + 6 + (above + stem if above else 12)
    svg.line(left - CARD / 2 + 6, line_y, left + slot * (len(events) - 1) + CARD / 2 - 6, line_y, theme["rule"], 3,
             cap="round")
    for number, (event, heads, body, tall) in enumerate(cards):
        x = left + number * slot
        svg.fade = arrived(progress, number, len(cards))
        up = both and number % 2 == 1
        top = line_y - stem - tall if up else line_y + stem
        svg.line(x, line_y, x, line_y + (-stem if up else stem), theme["faint"], 1.5)
        svg.rect(x - CARD / 2, top, CARD, tall, fill=theme["card"], rx=10, stroke=theme["rule"], line=1.2)
        at = top + PAD + 6
        if event["when"]:
            svg.text(x - CARD / 2 + PAD, at, wrapped(event["when"], WHEN, CARD - 2 * PAD, most=1, bold=True)[0], WHEN,
                     event["dot"] if not dark else theme["accent"] if event["dot"] == THEMES["dark"]["accent"]
                     else event["dot"], anchor="start", bold=True)
            at += WHEN * 1.5 + 1
        for line in heads:
            svg.text(x - CARD / 2 + PAD, at, line, TITLE, theme["ink"], anchor="start", bold=True)
            at += TITLE * 1.3
        at += 4
        for line in body:
            svg.text(x - CARD / 2 + PAD, at, line, TEXT, theme["soft"], anchor="start")
            at += TEXT * 1.4
        dot(x, line_y, event)
    svg.fade = 1.0
    y = line_y + stem + below + 16
    y = footed(svg, theme, source, MARGIN, y, wide_all - 2 * MARGIN)
    return svg.done(wide_all, y + MARGIN - 14, theme["page"]), wide_all, y + MARGIN - 14, info
