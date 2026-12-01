# Diagrams (`diagrams`)

Draws flowcharts, charts, timelines and sequence diagrams from structured input and returns them as PNG or SVG,
or animated as GIF or WebP.

**The assistant says what a diagram holds; this agent decides where everything goes.** Layout is code, not a
model's guess at coordinates: boxes never overlap, a chain of steps is a straight line, a long arrow gets a lane
of its own, a scale has round steps. There is no drawing service, no key and no network, and the same input
always gives the same file.

## Functions

| Function | Level | What it does |
|---|---|---|
| `diagram_flow` | 0 | Boxes and arrows, laid out: a flowchart, a decision tree, an organisation chart, a system's parts |
| `diagram_chart` | 0 | A chart from numbers: bars (grouped, stacked, lying down), line, area, pie, donut |
| `diagram_timeline` | 0 | Events in order: across the page on cards, or down it with room for a sentence each |
| `diagram_sequence` | 0 | Who says what to whom, in order: actors in columns, messages as arrows |

Every function takes `title`, `subtitle`, `theme` (`light` or `dark`), `format` (`png`, `svg`, or animated: `gif`,
`webp`), `scale` (1 to 3 pixels to the unit, 2 by default) and `name` (the file's name; otherwise the title's).
Each returns the file, its name, format, size in pixels and bytes, and what the diagram holds.

## Animated

`format: gif` (or `webp`, the same in a smaller file) animates any of the four:

| Diagram | How it moves |
|---|---|
| Bars | Grow from zero, the later categories a little behind the earlier; the figure on each counts up |
| Line, area | Drawn from left to right, a dot at the pen's tip |
| Pie, donut | Swept round from twelve o'clock; each share is written when its slice is whole; a donut's total counts up |
| Flow | Arrives rank by rank, each box with the arrows that reach it |
| Timeline | Event by event |
| Sequence | Message by message |

An animation is the still diagram drawn again and again, a little further along each time, on the finished
diagram's layout and scale: nothing moves that should stay put, the axis does not rescale, a box does not shift
when its neighbour appears. The last frame is the finished picture, held for 2.6 seconds so it can be read, and
the file loops. `seconds` (1 to 12) sets how long the movement takes; left out it is 2.4 for a chart and longer
for a diagram with more to bring in. Twelve frames a second, 96 at most, one pixel to the unit and never more
than 900,000 pixels a frame. A GIF's 255 colours are chosen once, from four moments of the animation, so flat
areas do not flicker. The result carries `frames` and `seconds`.

## A flow

```json
{"title": "Refunds",
 "nodes": [{"id": "ask", "label": "Customer asks", "shape": "pill", "color": "blue"},
           {"id": "age", "label": "Under 30 days?", "shape": "diamond"},
           {"id": "refund", "label": "Refund the card", "color": "green"},
           {"id": "credit", "label": "Offer store credit", "note": "Valid for a year"}],
 "edges": [{"from": "ask", "to": "age"},
           {"from": "age", "to": "refund", "label": "yes"},
           {"from": "age", "to": "credit", "label": "no"}]}
```

| | |
|---|---|
| Shapes | `box`, `round`, `pill`, `diamond`, `circle`, `note` |
| Colours | `blue`, `green`, `orange`, `red`, `purple`, `teal`, `yellow`, `gray`; none is a plain card |
| Arrows | `solid`, `dashed`, `dotted`, each with a short label if wanted |
| Direction | `down` or `right` |
| Limits | 60 nodes, 120 edges |

How it is laid out, in the order the code does it (`tools/flow.py`):

1. **Loops are found** and turned round for the layout alone; a turned arrow is still drawn pointing the way it
   was given, and two arrows between the same pair are set side by side.
2. **Each box gets a rank**: as far from a start as its longest way in.
3. **An arrow that skips ranks** gets a stepping stone in each rank it passes, so it runs beside the boxes between
   and never through one.
4. **Each rank is ordered** to cross as few arrows as it can, sweeping down and up.
5. **Boxes are placed** by the method of Brandes and Köpf: each is lined up with the middle one of those it joins,
   four ways, and the middle of the four is taken. What is lined up first is what stays straight: the inside of a
   long arrow, then box under box, then an arrow's end.
6. **Arrows leave and arrive spread along a side**, in the order of where they go; one to a box straight ahead
   keeps the middle. Labels sit on their arrows where they cover no box and no other label.

Parts that nothing joins are laid out one by one and packed in rows. An arrow from a node to itself is left out,
and the result says so.

## A chart

```json
{"kind": "bar", "title": "Revenue by quarter",
 "categories": ["Q1", "Q2", "Q3", "Q4"],
 "series": [{"name": "Hardware", "values": [420, 480, 455, 610]},
            {"name": "Services", "values": [180, 240, 310, 390]}],
 "unit_prefix": "$", "unit_suffix": "k", "source": "Source: finance team"}
```

| Kind | For | Most categories |
|---|---|---|
| `bar` | Comparing things; `stacked: true` for parts that add up | 40 |
| `horizontal_bar` | The same, when the names are long | 40 |
| `line` | Change over time | 240 |
| `area` | One quantity over time | 240 |
| `pie`, `donut` | Shares of one whole | 12 |

Up to eight series. One unnamed series can be given as `values` alone. A series may name its `color`, and a pie's
slices theirs in `colors`: one of the colour names above, or `#RRGGBB`.

What the agent decides: the scale and its steps (1, 2, 2.5 or 5 times a power of ten, with a finer step where a
round one would leave a fifth of the chart empty); bars from zero, always; a line from zero unless its values sit
far from it; numbers written short (`12,500` as `12.5k`, `1,240,000` as `1.24M`) with the unit round them; values
written on their marks where they fit, or as `values_shown` says; names along the bottom on two lines, or thinned
to every second or third when there are many; a pie's whole percents made to add up to a hundred, and its legend
with each slice's value and share.

**The numbers are the caller's.** The agent draws what it is given and computes nothing but totals and shares.
The assistant is told to chart only figures the person gave, a file or record holds, or another agent returned.

## A timeline

```json
{"title": "First year",
 "events": [{"date": "Jan 2026", "title": "Idea", "text": "First sketch of the product."},
            {"date": "Aug 2026", "title": "Public launch"},
            {"date": "Mar 2027", "title": "Series A", "done": false}]}
```

`direction: right` sets the events on cards above and below a line, up to twelve; `direction: down` gives each a
row of its own, up to thirty. Left out, twelve or fewer go across and more go down. An event may have a `color`
for its dot; `done: false` draws a hollow dot for what is still to come.

## A sequence

```json
{"title": "Signing in", "numbered": true,
 "actors": [{"id": "u", "label": "Person"}, {"id": "app", "label": "Web app"}, {"id": "auth", "label": "Sign-in service"}],
 "messages": [{"from": "u", "to": "app", "label": "Enter email"},
              {"from": "app", "to": "auth", "label": "Ask for a code"},
              {"from": "auth", "to": "auth", "label": "Make the code"},
              {"from": "auth", "to": "u", "label": "Email the code", "style": "dashed"}]}
```

Two to eight actors, left to right in the order given; up to forty messages, top to bottom. The columns are set
as far apart as the longest message between them needs. A message from an actor to itself is a step it takes
alone.

## Letters

Two fonts are carried in `fonts/`, so a picture is the same wherever the agent runs:

| Font | Draws |
|---|---|
| Lato | Latin with its accents, Greek, Cyrillic, common marks and arrows |
| DejaVu Sans | A text holding anything Lato has not: Arabic and Hebrew, ticks and stars. The whole text is drawn in it and laid out by Pillow's shaping engine, so Arabic letters join and run right to left |

A text with a letter neither font has (Chinese, Japanese, Korean, emoji) is refused with a message naming the
letter; nothing is ever drawn as an empty box. A diagram's layout runs left to right or top to bottom whatever
the script of its labels.

## Files

A PNG is painted at `scale` pixels to the unit and never past 6,000 pixels on a side or six million in all; a
diagram too large for that is painted smaller and the result says so. An SVG holds the same drawing as shapes and
text: sharp at any size and editable, but drawn with the fonts of whatever opens it, so a label can sit a little
differently than in the PNG.

The PNG is painted by the agent's own small SVG painter (`tools/vector.py`), which reads exactly what the drawing
code writes; the tests paint every kind of diagram and check that nothing was left out.

## What it does not do

- It does not place anything where the caller says: there are no coordinates in its inputs.
- It does not fetch data, read spreadsheets or compute statistics. Numbers come in the call.
- No swimlanes, groups or nested boxes yet; no scatter plots or two-axis charts.
- No video file (MP4) and no sound: an animation is a GIF or a WebP.
- No right-to-left layout of the diagram itself.

## Tests

```
AGENTS_UNDER_TEST=diagrams python -m pytest tests/test_diagrams.py -q
```

They start the program and speak the standard to it, open the files it makes, and check the layout for what a
reader would notice: sixty random graphs in both directions with no two boxes overlapping, a chain that is
straight, a parent over the middle of its children, a long arrow that passes no box, scales that hold every value
on round steps, bars as tall as their numbers. For animations: frames that only ever add ink, a last frame that
matches the still picture, labels that count up on a scale that stays put, a flow whose boxes are in the same
places in the first frame as in the last.
