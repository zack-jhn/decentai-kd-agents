# Logo (`logo`)

**The assistant designs; this agent paints.** A design is written as SVG by the chat's model, and drawn here, in
the agent itself: there is no image service, no key and no network, and the same design always gives the same
file. For a plain monogram or wordmark there are ready-made styles that need no design at all.

## Functions

| Function | Level | What it does |
|---|---|---|
| `logo_concepts` | 0 | Two to eight designs of the assistant's own on one numbered sheet |
| `logo_draw` | 0 | One design painted as PNG, or handed back as a clean SVG |
| `logo_options` | 0 | Ready-made: one sheet of 4, 6 or 8 numbered logos for a name |
| `logo_make` | 0 | Ready-made: one logo, as PNG or SVG |

## What a design may hold

| | |
|---|---|
| Shapes | `path` (every command, arcs included), `rect`, `circle`, `ellipse`, `line`, `polyline`, `polygon`, grouped with `g` |
| Paint | `fill` and `stroke` as a colour, `none`, or a gradient; `fill-rule`; `opacity`, `fill-opacity`, `stroke-opacity` |
| Lines | `stroke-width`, `stroke-linecap` (butt, round, square), `stroke-linejoin` (miter, bevel, round) |
| Gradients | `linearGradient` and `radialGradient` with their stops |
| Transforms | translate, scale, rotate, skewX, skewY, matrix, on any shape or group |
| Text | `text` in the agent's own fonts, upright: Latin with its accents, Greek, Cyrillic, Arabic, Hebrew |

Left out, and named in the result so the design can be redrawn without them: filters, masks, clip paths,
patterns, images, `use`, style sheets, `tspan`, animation, links. A design is data: nothing in it is run or
followed, a document type or entity declaration is refused, and the SVG handed back holds only the elements and
attributes above.

A design may be up to 20,000 characters and 600 elements. Its viewBox may be up to five times as wide as tall.

## The ready-made styles

| `style` | What it is | Canvas |
|---|---|---|
| `monogram` | The name's initials in a shape | square |
| `badge` | The same, with a ring inside the shape | square |
| `lockup` | The mark with the name beside it, and a tagline under the name | twice as wide as tall |
| `stacked` | The mark with the name under it, and a tagline | square |
| `wordmark` | The name alone, with a short bar of the accent colour, and a tagline | twice as wide as tall |

- **Shapes:** `circle`, `rounded`, `square`, `hexagon`, `shield`, `diamond`.
- **Palettes:** `ocean`, `sunset`, `forest`, `royal`, `coral`, `slate`, `gold`, `mono`. Or a `color` and an
  `accent` as six-digit hex colours.
- **Background:** `transparent`, `white`, `dark`, or a hex colour.
- **Initials:** the first letters of the name's words, up to three; or one to three letters you give.
- **Size:** 128 to 2048 pixels wide.

Letters on a colour are drawn light or dark, whichever reads better on it.

## PNG and SVG

Both are drawn from the same plan, so the layout and the colours are the same. A PNG's letters are drawn with
the fonts the agent carries in `fonts/`: Lato, and DejaVu Sans for a name with Arabic or Hebrew in it, whose
letters are joined and set right to left. An SVG names a sans-serif font and is drawn with whatever font the
program that opens it has, so its letters can differ a little. Use the SVG to scale or edit the logo; use the PNG
where it must look the same everywhere.

## What it will not do

- Design. The ideas are the assistant's; how good a concept is depends on the model in the chat.
- Paint photographs, textures or soft effects. It draws flat vector shapes and gradients.
- Draw names in Chinese, Japanese, Korean or emoji. Its fonts have Latin, Greek, Cyrillic, Arabic and Hebrew
  letters; a name with a letter they lack is refused with a message naming the letter, not drawn as empty boxes.
- Check whether a name or a design is already someone's trademark. That is for the person to do before using a
  logo commercially.
- Keep logos. Each is a file of the chat it was made in.

## Verification status

All four functions are covered by tests that start the agent's program, speak the standard's messages to it and
open the files it makes. It has not yet been run on a DecentAI deployment.
