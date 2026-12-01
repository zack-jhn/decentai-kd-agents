"""A chart drawn from numbers: bars (side by side, stacked, or lying down), lines, areas, a pie or a ring.

The numbers are given; everything else is worked out here: the scale and its round steps, how wide the bars are,
which labels fit and which are thinned, where the legend goes. Bars always start at zero, because a bar's length
is the number; a line may start elsewhere, because a line shows change.
"""

from __future__ import annotations

import math
from typing import Any

from .kit import (THEMES, NotDrawn, Svg, checked, colour, eased, fitted, footed, headed, light, n, tidy, width,
                  wrapped)

KINDS = ("bar", "horizontal_bar", "line", "area", "pie", "donut")
SERIES_MOST = 8
MOST = {"bar": 40, "horizontal_bar": 40, "line": 240, "area": 240, "pie": 12, "donut": 12}
MARGIN = 36
TICK, LABEL, VALUE = 12.0, 12.5, 11.5


# -- numbers -----------------------------------------------------------------------------------------------------------

def steps(low: float, high: float, most: int = 6) -> list[float]:
    """Round numbers from at or under ``low`` to at or over ``high``: the lines of a scale."""
    if high <= low:
        high = low + (abs(low) or 1.0)
    size = 10 ** math.floor(math.log10((high - low) / 4))
    finer = None
    for times in (1, 2, 2.5, 5, 10, 20, 25, 50):
        step = times * size
        first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
        if last - first <= most:
            break
        finer = (step, first, last)
    # Where the round step leaves a fifth of the scale empty, two more lines of the finer step fit better.
    empty = ((last * step - high) + (low - first * step)) / ((last - first) * step)
    if finer and empty > 0.2 and finer[2] - finer[1] <= most + 2:
        step, first, last = finer
    return [round(number * step, 10) for number in range(first, last + 1)]


def plain(value: float, places: int) -> str:
    text = f"{value:,.{places}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def said(value: float, before: str = "", after: str = "") -> str:
    """A number as a label: 1,250 stays, 12,500 becomes 12.5k, and so on up."""
    size = abs(value)
    for least, letter in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e4, "k")):
        if size >= least:
            scaled = size / (1e3 if letter == "k" else least)
            text = plain(scaled, 1 if scaled >= 100 else 2 if scaled < 10 else 1) + letter
            break
    else:
        text = plain(size, 0 if size >= 1000 else 1 if size >= 100 else 2)
    return ("-" if value < 0 and text != "0" else "") + before + text + after


def scale_said(ticks: list[float], before: str, after: str) -> list[str]:
    """The labels of a scale, all in one unit and to as many places as tell its steps apart."""
    top = max(abs(tick) for tick in ticks)
    unit, letter = next(((least, mark) for least, mark in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k"))
                         if top >= least * (10 if mark == "k" else 1)), (1.0, ""))
    step = (ticks[1] - ticks[0]) / unit if len(ticks) > 1 else 1.0
    places = next((d for d in range(5) if abs(step * 10 ** d - round(step * 10 ** d)) < 1e-6), 4)
    out = []
    for tick in ticks:
        text = f"{abs(tick) / unit:,.{places}f}"
        zero = float(text.replace(",", "")) == 0
        out.append("0" if zero else ("-" if tick < 0 else "") + before + text + letter + after)
    return out


# -- what was given ----------------------------------------------------------------------------------------------------

def read(given: dict[str, Any]) -> tuple[str, list[str], list[dict[str, Any]]]:
    kind = str(given.get("kind") or "bar")
    if kind not in KINDS:
        raise NotDrawn(f"The kinds of chart are: {', '.join(KINDS)}.")
    names = [tidy(name, 60) for name in (given.get("categories") or [])]
    series = list(given.get("series") or [])
    if not series and given.get("values") is not None:
        series = [{"name": "", "values": given.get("values")}]
    if not names:
        raise NotDrawn("A chart needs its categories: the names along the bottom, or of the slices.")
    if not series:
        raise NotDrawn("A chart needs a series: a name and one value for each category.")
    if len(names) > MOST[kind]:
        raise NotDrawn(f"A {kind.replace('_', ' ')} chart holds {MOST[kind]} categories at most; this has "
                       f"{len(names)}. Group the small ones, or draw a line chart.")
    if len(series) > SERIES_MOST:
        raise NotDrawn(f"A chart holds {SERIES_MOST} series at most; this has {len(series)}.")
    if kind in ("pie", "donut") and len(series) != 1:
        raise NotDrawn("A pie shows the parts of one whole: give one series. For several, draw stacked bars.")
    out = []
    for number, one in enumerate(series):
        if not isinstance(one, dict):
            raise NotDrawn("Each series is a name and its values.")
        values = one.get("values")
        if not isinstance(values, list) or len(values) != len(names):
            raise NotDrawn(f"Series {number + 1} has {len(values) if isinstance(values, list) else 'no'} values "
                           f"and there are {len(names)} categories: give one value for each, null where there is "
                           f"none.")
        numbers: list[float | None] = []
        for value in values:
            if value is None:
                numbers.append(None)
            elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                    or abs(value) > 1e15:
                raise NotDrawn(f"'{str(value)[:30]}' in series {number + 1} is not a number that can be drawn.")
            else:
                numbers.append(float(value))
        if all(value is None for value in numbers):
            raise NotDrawn(f"Series {number + 1} has no value at all.")
        name = tidy(one.get("name"), 60)
        checked(name)
        out.append({"name": name, "values": numbers, "color": one.get("color")})
    checked(*names)
    return kind, names, out


# -- drawing -----------------------------------------------------------------------------------------------------------

def legend(svg: Svg, theme: dict, entries: list[tuple[str, str]], left: float, y: float, room: float,
           lined: bool) -> float:
    """The series by name, each with its colour, in rows from the left: how far down they reach."""
    x = left
    for name, colour_ in entries:
        name = fitted(name or "Series", LABEL, 220)
        wide = 20 + width(name, LABEL) + 18
        if x > left and x + wide - 18 > left + room:
            x, y = left, y + 22
        if lined:
            svg.line(x, y + 8, x + 14, y + 8, colour_, 2.6, cap="round")
            svg.circle(x + 7, y + 8, 3.2, fill=colour_)
        else:
            svg.rect(x, y + 2, 12, 12, fill=colour_, rx=3)
        svg.text(x + 20, y + 8, name, LABEL, theme["soft"], anchor="start")
        x += wide
    return y + 26


def grown(series: list[dict[str, Any]], progress: float) -> list[dict[str, Any]]:
    """The series part of the way through an animation: each value as far as it has grown, the later categories a
    little behind the earlier, and written to the places its final value is written to, so a label counts up."""
    count = len(series[0]["values"])

    def at_(place: int, value: float | None) -> float | None:
        if value is None:
            return None
        share = eased(progress * 1.35 - 0.35 * place / max(count - 1, 1))
        return round(value * share, 0 if float(value).is_integer() else 2)

    return [dict(one, values=[at_(place, value) for place, value in enumerate(one["values"])]) for one in series]


def cut(run: list[tuple[float, float]], limit: float) -> list[tuple[float, float]]:
    """A line as far as it has been drawn: its points up to ``limit`` across, and the point on it at the limit."""
    out = []
    for point in run:
        if point[0] <= limit:
            out.append(point)
            continue
        if out and limit > out[-1][0]:
            share = (limit - out[-1][0]) / (point[0] - out[-1][0])
            out.append((limit, out[-1][1] + (point[1] - out[-1][1]) * share))
        break
    return out


def drawn(given: dict[str, Any], progress: float = 1.0) -> tuple[str, float, float, dict[str, Any]]:
    """The chart as SVG, its size, and what it holds. ``progress`` under 1 is a frame of its animation: bars part
    grown, a line part drawn, a pie part swept, on the finished chart's scale."""
    kind, names, series = read(given)
    theme_name = str(given.get("theme") or "light")
    theme, dark = THEMES[theme_name], theme_name == "dark"
    title, subtitle = tidy(given.get("title"), 120), tidy(given.get("subtitle"), 200)
    x_label, y_label = tidy(given.get("x_label"), 60), tidy(given.get("y_label"), 60)
    source = tidy(given.get("source"), 160)
    # A unit may start with a space ("12 h"), so only its length is tidied.
    before = " ".join(str(given.get("unit_prefix") or "").split())[:6]
    after = str(given.get("unit_suffix") or "").replace("\n", " ").replace("\t", " ").rstrip()[:8]
    checked(title, subtitle, x_label, y_label, source, before, after)
    for turn, one in enumerate(series):
        one["colour"] = colour(one["color"], turn, dark)
    info = {"kind": kind, "categories": len(names), "series": len(series)}
    svg = Svg()
    if kind in ("pie", "donut"):
        return (*pie(svg, given, kind, names, series[0], theme, dark, title, subtitle, source, before, after,
                     progress), info)

    stacked = bool(given.get("stacked")) and kind in ("bar", "horizontal_bar") and len(series) > 1
    info["stacked"] = stacked
    lying = kind == "horizontal_bar"
    bars = kind in ("bar", "horizontal_bar")
    count = len(names)

    # The scale: what the values span, with zero in it for bars.
    if stacked:
        ups = [sum(max(one["values"][at] or 0.0, 0.0) for one in series) for at in range(count)]
        downs = [sum(min(one["values"][at] or 0.0, 0.0) for one in series) for at in range(count)]
        low, high = min(downs), max(ups)
    else:
        every = [value for one in series for value in one["values"] if value is not None]
        low, high = min(every), max(every)
    if bars or (low >= 0 and low < high * 0.6) or (high <= 0 and high > low * 0.6):
        low, high = min(low, 0.0), max(high, 0.0)
    ticks = steps(low, high, most=7 if lying else 6)
    bottom_, top_ = ticks[0], ticks[-1]
    tick_said = scale_said(ticks, before, after)

    shown = given.get("values_shown")
    marks = count * (1 if stacked else len(series))
    wide_all = 760.0 if count <= 12 or lying else min(1400.0, 760.0 + (count - 12) * (30 if bars else 8))
    room = wide_all - 2 * MARGIN
    y = headed(svg, theme, title, subtitle, room, MARGIN, MARGIN - 6) if (title or subtitle) else float(MARGIN)
    if len(series) > 1:
        y = legend(svg, theme, [(one["name"], one["colour"]) for one in series], MARGIN, y, room, not bars)

    def span(value: float, start: float, length: float) -> float:
        return start + (value - bottom_) / (top_ - bottom_) * length

    if lying:
        label_room = min(210.0, max(width(name, LABEL) for name in names))
        left = MARGIN + label_room + 12
        per = 1 if stacked else len(series)
        thick = 20.0 if per == 1 else max(10.0, min(16.0, 60.0 / per))
        band = per * thick + (per - 1) * 3 + 16
        plot_top = y + (20 if y_label else 4)
        plot_h = band * count
        if shown is None:
            shown = marks <= 40
        ends = [said(v, before, after) for one in series for v in one["values"] if v is not None] if shown else []
        if stacked and shown:
            ends = [said(v, before, after) for v in ups]
        end_room = max([width(text, VALUE) for text in ends], default=0.0) + 10 if shown else 0.0
        plot_w = wide_all - left - MARGIN - end_room
        if y_label:
            svg.text(MARGIN, plot_top - 14, y_label, TICK, theme["soft"], anchor="start")
        for tick, text in zip(ticks, tick_said):
            x = span(tick, left, plot_w)
            svg.line(x, plot_top, x, plot_top + plot_h, theme["faint"] if tick == 0 else theme["rule"],
                     1.2 if tick == 0 else 1)
            svg.text(x, plot_top + plot_h + 14, text, TICK, theme["soft"])
        zero = span(0.0, left, plot_w)
        if progress < 1:
            series = grown(series, progress)
        for at, name in enumerate(names):
            top = plot_top + at * band + 8
            svg.text(left - 12, plot_top + at * band + band / 2, fitted(name, LABEL, label_room), LABEL,
                     theme["ink"], anchor="end")
            up = down = 0.0
            for turn, one in enumerate(series):
                value = one["values"][at]
                if value is None:
                    continue
                if stacked:
                    start = up if value >= 0 else down
                    a, b = span(start, left, plot_w), span(start + value, left, plot_w)
                    up, down = (up + value, down) if value >= 0 else (up, down + value)
                    svg.rect(min(a, b), top, max(abs(b - a) - (1 if abs(b - a) > 3 else 0), 0.5), thick,
                             fill=one["colour"], rx=2)
                else:
                    b = span(value, left, plot_w)
                    row = top + turn * (thick + 3)
                    svg.rect(min(zero, b), row, max(abs(b - zero), 0.8), thick, fill=one["colour"], rx=3)
                    if shown and (value or progress >= 1):       # a bar yet to start carries no figure
                        svg.text(b + (6 if value >= 0 else -6), row + thick / 2, said(value, before, after), VALUE,
                                 theme["soft"], anchor="start" if value >= 0 else "end")
            if stacked and shown and (up or down or progress >= 1):
                svg.text(span(up, left, plot_w) + 6, top + thick / 2, said(up + down, before, after), VALUE,
                         theme["soft"], anchor="start")
        svg.line(zero, plot_top, zero, plot_top + plot_h, theme["faint"], 1.2)
        y = plot_top + plot_h + 26
        if x_label:
            svg.text(left + plot_w / 2, y + 8, x_label, TICK, theme["soft"])
            y += 22
        y = footed(svg, theme, source, MARGIN, y, room)
        return svg.done(wide_all, y + MARGIN - 12, theme["page"]), wide_all, y + MARGIN - 12, info

    # Upright: values up the left, categories along the bottom.
    left = MARGIN + max(width(text, TICK) for text in tick_said) + 10
    plot_w = wide_all - left - MARGIN
    plot_top = y + (22 if y_label else 4) + 14
    plot_h = 320.0
    band = plot_w / count
    if y_label:
        svg.text(MARGIN, plot_top - 24, y_label, TICK, theme["soft"], anchor="start")
    for tick, text in zip(ticks, tick_said):
        at_y = span(tick, plot_top + plot_h, -plot_h)
        svg.line(left, at_y, left + plot_w, at_y, theme["faint"] if tick == 0 and bottom_ < 0 else theme["rule"],
                 1.2 if tick == 0 and bottom_ < 0 else 1)
        svg.text(left - 8, at_y, text, TICK, theme["soft"], anchor="end")
    floor = span(min(max(0.0, bottom_), top_), plot_top + plot_h, -plot_h)

    def up_to(value: float) -> float:
        return span(value, plot_top + plot_h, -plot_h)

    if bars:
        per = 1 if stacked else len(series)
        inner = min(band * 0.74, 64.0 * per + 3 * (per - 1))
        gap = 3.0 if (inner - 3 * (per - 1)) / per >= 7 else 0.0
        bar = (inner - gap * (per - 1)) / per
        texts = [said(v, before, after) for v in (ups if stacked else
                                                   [v for one in series for v in one["values"] if v is not None])]
        if shown is None:
            shown = marks <= 24 and max(width(text, VALUE) for text in texts) <= (band - 4 if per == 1 else bar + gap + 2)
        if progress < 1:
            series = grown(series, progress)
        for at in range(count):
            start = left + at * band + (band - inner) / 2
            up = down = 0.0
            for turn, one in enumerate(series):
                value = one["values"][at]
                if value is None:
                    continue
                if stacked:
                    base = up if value >= 0 else down
                    a, b = up_to(base), up_to(base + value)
                    up, down = (up + value, down) if value >= 0 else (up, down + value)
                    tall = abs(b - a)
                    svg.rect(start, min(a, b), bar, max(tall - (1 if tall > 3 else 0), 0.5), fill=one["colour"], rx=2)
                else:
                    x, b = start + turn * (bar + gap), up_to(value)
                    tall = abs(b - floor)
                    round_ = min(4.0, bar / 2, tall)
                    if tall < 1.5:
                        svg.rect(x, min(b, floor) - (0.8 if tall < 0.8 else 0), bar, max(tall, 0.8), fill=one["colour"])
                    else:
                        turn_ = round_ if value >= 0 else -round_      # the rounded end is the far one
                        svg.path(f"M{n(x)},{n(floor)} V{n(b + turn_)} Q{n(x)},{n(b)} {n(x + round_)},{n(b)} "
                                 f"H{n(x + bar - round_)} Q{n(x + bar)},{n(b)} {n(x + bar)},{n(b + turn_)} "
                                 f"V{n(floor)} Z", fill=one["colour"])
                    if shown and (value or progress >= 1):
                        svg.text(x + bar / 2, b + (-9 if value >= 0 else 10), said(value, before, after), VALUE,
                                 theme["soft"])
            if stacked and shown and (up or down):
                svg.text(start + bar / 2, up_to(up) - 9, said(up + down, before, after), VALUE, theme["soft"])
        if bottom_ < 0:
            svg.line(left, floor, left + plot_w, floor, theme["faint"], 1.2)
    else:
        if shown is None:
            shown = False
        dots = count <= 31
        for one in series:
            runs: list[list[tuple[float, float]]] = [[]]
            for at, value in enumerate(one["values"]):
                if value is None:
                    runs.append([])
                else:
                    runs[-1].append((left + (at + 0.5) * band, up_to(value)))
            reached = left + plot_w * eased(progress) if progress < 1 else math.inf
            one["runs"] = [run for run in (cut(run, reached) for run in runs) if run]
        if kind == "area":
            for one in series:
                for run in one["runs"]:
                    if len(run) > 1:
                        svg.path("M" + " L".join(f"{n(x)},{n(y_)}" for x, y_ in run)
                                 + f" L{n(run[-1][0])},{n(floor)} L{n(run[0][0])},{n(floor)} Z",
                                 fill=one["colour"], opacity=0.16 if len(series) > 1 else 0.2)
        for one in series:
            for run in one["runs"]:
                if len(run) > 1:
                    svg.path("M" + " L".join(f"{n(x)},{n(y_)}" for x, y_ in run), stroke=one["colour"], line=2.6)
            for run in one["runs"]:
                for x, y_ in run:
                    if dots or len(run) == 1:
                        svg.circle(x, y_, 3.8, fill=one["colour"], stroke=theme["page"], line=1.6)
        if shown:
            for turn, one in enumerate(series):
                for at, value in enumerate(one["values"]):
                    if value is not None and left + (at + 0.5) * band <= reached:
                        others = [o["values"][at] for o in series if o is not one and o["values"][at] is not None]
                        under = bool(others) and value < max(others) and value <= min(others)
                        svg.text(left + (at + 0.5) * band, up_to(value) + (14 if under else -12),
                                 said(value, before, after), VALUE, theme["soft"])
    # The names along the bottom: on two lines where they fit so, and every second or third where they do not.
    y = plot_top + plot_h + 8
    if bars and shown and bottom_ < 0:
        y += 18          # a value written under a bar that reaches the bottom of the scale needs the room
    lines = [wrapped(name, LABEL, max(band - 8, 30), most=2) for name in names]
    fits = all(width(line, LABEL) <= band - 4 for group in lines for line in group)
    every_ = 1
    if not fits:
        lines = [[name] for name in names]
        widest = max(width(name, LABEL) for name in names)
        if widest > 110:
            lines = [[fitted(name, LABEL, 110)] for name in names]
            widest = 110
        every_ = max(1, math.ceil((widest + 12) / band))
    for at, group in enumerate(lines):
        if at % every_ and not (at == count - 1 and (count - 1) % every_ == 0):
            continue
        x = left + (at + 0.5) * band
        if every_ > 1:
            svg.line(x, plot_top + plot_h, x, plot_top + plot_h + 4, theme["faint"], 1)
            x = min(max(x, left + width(group[0], LABEL) / 2 - 6), left + plot_w - width(group[0], LABEL) / 2 + 6)
        for row, line in enumerate(group):
            svg.text(x, y + 8 + row * 16, line, LABEL, theme["soft"])
    y += 16 * max(len(group) for group in lines) + 8
    if x_label:
        svg.text(left + plot_w / 2, y + 8, x_label, TICK, theme["soft"])
        y += 22
    y = footed(svg, theme, source, MARGIN, y, room)
    return svg.done(wide_all, y + MARGIN - 12, theme["page"]), wide_all, y + MARGIN - 12, info


def pie(svg: Svg, given: dict, kind: str, names: list[str], one: dict, theme: dict, dark: bool, title: str,
        subtitle: str, source: str, before: str, after: str, progress: float = 1.0) -> tuple[str, float, float]:
    values = [value or 0.0 for value in one["values"]]
    if any(value < 0 for value in values):
        raise NotDrawn("A pie cannot show a negative value: its slices are shares of a whole. Draw bars instead.")
    whole = sum(values)
    if whole <= 0:
        raise NotDrawn("Every value is zero, so there is no pie to slice.")
    colours = given.get("colors") if isinstance(given.get("colors"), list) else []
    tints = [colour(colours[at] if at < len(colours) else "", at, dark) for at in range(len(names))]
    # Whole percents that add up to a hundred: each rounded down, the leftover given to the largest remainders.
    exact = [value / whole * 100 for value in values]
    shares = [math.floor(value) for value in exact]
    for at in sorted(range(len(exact)), key=lambda at: exact[at] - shares[at], reverse=True)[:100 - sum(shares)]:
        shares[at] += 1
    wide_all, radius = 760.0, 132.0
    room = wide_all - 2 * MARGIN
    y = headed(svg, theme, title, subtitle, room, MARGIN, MARGIN - 6) if (title or subtitle) else float(MARGIN)
    rows = len(names)
    tall = max(2 * radius, rows * 28.0)
    cx, cy = MARGIN + radius + 8, y + 6 + tall / 2
    inner = radius * 0.58 if kind == "donut" else 0.0

    def at_angle(angle: float, far: float) -> str:
        return f"{n(cx + far * math.cos(angle))},{n(cy + far * math.sin(angle))}"

    angle = -math.pi / 2
    swept = 2 * math.pi * (eased(progress) if progress < 1 else 1.0)       # how far round the pie has been drawn
    live = [value for value in values if value > 0]
    for value, tint, share in zip(values, tints, shares):
        if value <= 0:
            continue
        turn = value / whole * 2 * math.pi
        part = min(turn, swept - (angle + math.pi / 2))
        if part >= 2 * math.pi - 0.002:
            svg.circle(cx, cy, radius, fill=tint)
            if inner:
                svg.circle(cx, cy, inner, fill=theme["page"])
        elif part > 0.004:
            big = 1 if part > math.pi else 0
            if inner:
                d = (f"M{at_angle(angle, radius)} A{n(radius)},{n(radius)} 0 {big} 1 {at_angle(angle + part, radius)} "
                     f"L{at_angle(angle + part, inner)} A{n(inner)},{n(inner)} 0 {big} 0 {at_angle(angle, inner)} Z")
            else:
                d = (f"M{n(cx)},{n(cy)} L{at_angle(angle, radius)} A{n(radius)},{n(radius)} 0 {big} 1 "
                     f"{at_angle(angle + part, radius)} Z")
            svg.path(d, fill=tint, stroke=theme["page"], line=2)
        if part >= turn - 1e-9 and turn >= 0.4 and share >= 1:
            far = (radius + inner) / 2 if inner else radius * 0.64
            middle = angle + turn / 2
            if len(live) == 1 and not inner:
                far = 0.0
            svg.text(cx + far * math.cos(middle), cy + far * math.sin(middle), f"{share}%", 13,
                     "#0F172A" if light(tint) else "#FFFFFF", bold=True)
        angle += turn
    if inner:
        counted = whole if progress >= 1 else round(whole * eased(progress), 0 if float(whole).is_integer() else 2)
        svg.text(cx, cy - 8, said(counted, before, after), 24, theme["ink"], bold=True)
        svg.text(cx, cy + 16, fitted(one["name"] or "Total", TICK, inner * 1.6), TICK, theme["soft"])
    # The slices by name, beside the pie, with what each is and its share.
    left = cx + radius + 44
    right = wide_all - MARGIN
    top = cy - rows * 28.0 / 2
    figures = [said(value, before, after) for value in values]
    figure_room = max(width(text, LABEL, True) for text in figures)
    name_room = right - left - 22 - figure_room - 16 - 46
    for at, (name, tint, text, share, value) in enumerate(zip(names, tints, figures, shares, values)):
        row = top + at * 28.0 + 14
        svg.rect(left, row - 6, 12, 12, fill=tint, rx=3)
        svg.text(left + 22, row, fitted(name, LABEL, name_room), LABEL, theme["ink"], anchor="start")
        svg.text(right - 46, row, text, LABEL, theme["ink"], anchor="end", bold=True)
        svg.text(right, row, "<1%" if share == 0 and value > 0 else f"{share}%", LABEL, theme["soft"], anchor="end")
        if at < rows - 1:
            svg.line(left, row + 14, right, row + 14, theme["rule"], 1)
    y = y + 6 + tall + 14
    y = footed(svg, theme, source, MARGIN, y, room)
    return svg.done(wide_all, y + MARGIN - 12, theme["page"]), wide_all, y + MARGIN - 12
