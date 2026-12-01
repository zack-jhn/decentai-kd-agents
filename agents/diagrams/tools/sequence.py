"""A sequence diagram: who says what to whom, in order, read from the top down.

Each party has a column and a line down the page; each message is an arrow from one line to another, with what
is said written over it. The columns are set as far apart as the longest message between them needs.
"""

from __future__ import annotations

from typing import Any

from .kit import THEMES, TINTS, NotDrawn, Svg, arrived, checked, footed, headed, n, tidy, width, wrapped

ACTORS_MOST, MESSAGES_MOST = 8, 40
MARGIN = 36
NAME, SAID = 14.0, 12.5
ROW, LOOP = 46.0, 58.0


def drawn(given: dict[str, Any], progress: float = 1.0) -> tuple[str, float, float, dict[str, Any]]:
    """The diagram as SVG, its size, and what it holds. ``progress`` under 1 is a frame of its animation: the
    messages come in one after another."""
    theme_name = str(given.get("theme") or "light")
    theme, dark = THEMES[theme_name], theme_name == "dark"
    title, subtitle, source = tidy(given.get("title"), 120), tidy(given.get("subtitle"), 200), tidy(given.get("source"), 160)
    checked(title, subtitle, source)
    actors: list[dict[str, Any]] = []
    column: dict[str, int] = {}
    for raw in given.get("actors") or []:
        ident = tidy(raw.get("id"), 60)
        if not ident:
            raise NotDrawn("Every actor needs an id.")
        if ident in column:
            raise NotDrawn(f"Two actors have the id '{ident}': each id names one.")
        label = tidy(raw.get("label"), 60) or ident
        checked(label)
        lines = wrapped(label, NAME, 132, most=2, bold=True)
        column[ident] = len(actors)
        actors.append({"id": ident, "lines": lines, "color": str(raw.get("color") or ""),
                       "w": max(92.0, max(width(line, NAME, True) for line in lines) + 30),
                       "h": 40.0 + (len(lines) - 1) * NAME * 1.3})
    if len(actors) < 2:
        raise NotDrawn("A sequence diagram needs at least two actors.")
    if len(actors) > ACTORS_MOST:
        raise NotDrawn(f"A sequence diagram holds {ACTORS_MOST} actors at most; this has {len(actors)}.")
    numbered = bool(given.get("numbered"))
    messages = []
    for turn, raw in enumerate(given.get("messages") or [], 1):
        a, b = tidy(raw.get("from"), 60), tidy(raw.get("to"), 60)
        for end in (a, b):
            if end not in column:
                raise NotDrawn(f"A message names '{end}', and no actor has that id. The ids are: "
                               f"{', '.join(column)}.")
        label = tidy(raw.get("label"), 90)
        checked(label)
        label = f"{turn}. {label}".strip() if numbered else label
        messages.append({"a": column[a], "b": column[b], "label": label,
                         "dashed": str(raw.get("style") or "solid") == "dashed"})
    if not messages:
        raise NotDrawn("A sequence diagram needs at least one message.")
    if len(messages) > MESSAGES_MOST:
        raise NotDrawn(f"A sequence diagram holds {MESSAGES_MOST} messages at most; this has {len(messages)}. "
                       f"Split it into parts.")

    # How far apart the columns are: each pair wide enough for its boxes, then for what is said across it.
    gaps = [max(150.0, (one["w"] + two["w"]) / 2 + 28) for one, two in zip(actors, actors[1:])]
    after_last = actors[-1]["w"] / 2
    for message in sorted(messages, key=lambda m: abs(m["a"] - m["b"])):
        need = width(message["label"], SAID) + 40
        a, b = sorted((message["a"], message["b"]))
        if a == b:
            need += 26
            if a < len(gaps):
                gaps[a] = max(gaps[a], need)
            else:
                after_last = max(after_last, need)
            continue
        short = need - sum(gaps[a:b])
        if short > 0:
            for at in range(a, b):
                gaps[at] += short / (b - a)

    before_first = actors[0]["w"] / 2
    wide_in = before_first + sum(gaps) + after_last
    wide_all = max(wide_in, 420.0 if (title or subtitle) else 0.0) + 2 * MARGIN
    svg = Svg()
    y = headed(svg, theme, title, subtitle, wide_all - 2 * MARGIN, MARGIN, MARGIN - 6) if (title or subtitle) \
        else float(MARGIN)
    left = MARGIN + (wide_all - 2 * MARGIN - wide_in) / 2 + before_first
    xs = [left + sum(gaps[:at]) for at in range(len(actors))]
    head_h = max(actor["h"] for actor in actors)
    lines_top = y + 4 + head_h
    lines_end = lines_top + 22 + sum(LOOP if m["a"] == m["b"] else ROW for m in messages) + 6
    for x, actor in zip(xs, actors):
        svg.line(x, lines_top, x, lines_end, theme["faint"], 1.4, dash="5 5")
    for x, actor in zip(xs, actors):
        fill, stroke, ink = TINTS[actor["color"]][1 if dark else 0] if actor["color"] in TINTS else \
            (theme["card"], theme["edge"], theme["ink"])
        svg.rect(x - actor["w"] / 2, y + 4 + head_h - actor["h"], actor["w"], actor["h"], fill=fill, rx=8,
                 stroke=stroke, line=1.8)
        svg.lines(x, y + 4 + head_h - actor["h"] / 2, actor["lines"], NAME, ink, bold=True, leading=1.3)
    at_y = lines_top + 22
    for number, message in enumerate(messages):
        svg.fade = arrived(progress, number, len(messages))
        a, b = xs[message["a"]], xs[message["b"]]
        dash = "6 5" if message["dashed"] else ""
        if message["a"] == message["b"]:
            top, out = at_y + 16, 34.0
            svg.path(f"M{n(a)},{n(top)} H{n(a + out - 8)} Q{n(a + out)},{n(top)} {n(a + out)},{n(top + 8)} "
                     f"V{n(top + 16)} Q{n(a + out)},{n(top + 24)} {n(a + out - 8)},{n(top + 24)} H{n(a + 8)}",
                     stroke=theme["edge"], line=1.8, dash=dash)
            svg.polygon([(a + 1, top + 24), (a + 11, top + 18.5), (a + 11, top + 29.5)], fill=theme["edge"],
                        stroke=theme["edge"], line=1)
            svg.text(a + out + 10, top + 12, message["label"], SAID, theme["ink"], anchor="start")
            at_y += LOOP
            continue
        way = 1 if b > a else -1
        line_y = at_y + 30
        svg.line(a, line_y, b - way * 8, line_y, theme["edge"], 1.8, dash=dash, cap="round")
        svg.polygon([(b - way, line_y), (b - way * 11, line_y - 5.5), (b - way * 11, line_y + 5.5)],
                    fill=theme["edge"], stroke=theme["edge"], line=1)
        # The words stand on the page's own colour, so a line they cross does not run through them.
        said_w = width(message["label"], SAID) + 10
        svg.rect((a + b) / 2 - said_w / 2, line_y - 20, said_w, 17, fill=theme["page"])
        svg.text((a + b) / 2, line_y - 11, message["label"], SAID, theme["ink"])
        at_y += ROW
    svg.fade = 1.0
    y = footed(svg, theme, source, MARGIN, lines_end + 12, wide_all - 2 * MARGIN)
    return svg.done(wide_all, y + MARGIN - 14, theme["page"]), wide_all, y + MARGIN - 14, {
        "actors": len(actors), "messages": len(messages)}
