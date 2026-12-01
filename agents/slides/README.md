# Slides (`slides`)

Builds a 16:9 PowerPoint file from structured slide content, and reads an existing `.pptx` back as text.

**The assistant writes the deck; this agent designs it.** The call says what each slide says and how it is laid
out. Where things sit, how large the letters are, the colours, the styling of charts and tables are all decided
in code, the same way every time. There is no service, no key and no network.

## Functions

| Function | Level | What it does |
|---|---|---|
| `slides_make` | 0 | A deck built from its slides, handed to the chat as a 16:9 `.pptx` |
| `slides_read` | 0 | A `.pptx` of the chat read back: each slide's title, text, tables, charts and notes |

## A deck

```json
{"title": "The year in review", "subtitle": "What we shipped and where we go next",
 "author": "Layla Haddad", "date": "December 2026", "theme": "paper", "footer": "Qamar Robotics",
 "slides": [
   {"layout": "numbers", "title": "A year in three numbers",
    "numbers": [{"value": "$2.13M", "label": "Revenue, up 62%"}, {"value": "48", "label": "Warehouses"},
                {"value": "99.2%", "label": "Uptime"}]},
   {"layout": "chart", "title": "Revenue grew every quarter",
    "chart": {"kind": "bar", "categories": ["Q1", "Q2", "Q3", "Q4"], "unit_prefix": "$", "unit_suffix": "k",
              "series": [{"name": "Hardware", "values": [420, 480, 455, 610]}]},
    "bullets": ["Q4 was our first $1M quarter"], "notes": "Pause on Q3: explain the dip."},
   {"layout": "closing", "title": "Thank you", "lines": ["layla@qamar.example"]}]}
```

The cover is made from the deck's `title`, `subtitle`, `author` and `date` (`cover: false` leaves it out). Every
slide has a `layout` and a `title`, may have a `subtitle` and `notes` for the speaker, and holds what its layout
needs:

| Layout | Holds | For |
|---|---|---|
| `section` | | A divider that opens a part of the deck; numbered 01, 02, ... |
| `bullets` | `bullets`, one to eight | Points |
| `text` | `text`, lines apart for paragraphs | A short passage to be read as written |
| `two_columns` | `left`, `right`: each a `heading` and `bullets` or `text` | A comparison |
| `numbers` | `numbers`, one to four: `value`, `label` | Headline figures |
| `steps` | `steps`, two to five: `title`, `text` | A process |
| `quote` | `quote`, `by` | Someone's words |
| `table` | `columns` (up to six), `rows` (up to ten) of text cells | A small grid of facts |
| `chart` | `chart`, and `bullets` or `text` to stand beside it | Figures to compare |
| `image` | `image`, a picture file of the chat; `caption`; `bullets` or `text` | A picture or a diagram |
| `closing` | `lines`, up to four | The end: thanks, contact details |

A chart's `kind` is `bar`, `horizontal_bar`, `stacked_bar`, `line`, `pie` or `donut`, with up to 20 categories
and six series (a pie: eight slices, one series). `unit_prefix` and `unit_suffix` go round its numbers.

Themes: `paper` (white, blue), `midnight` (dark), `forest` (cream, green), `sunset` (warm white, coral), `royal`
(white, purple), `mono` (black and white). `accent` replaces a theme's accent with a brand colour. Up to 40
slides.

## What the agent decides

- **Sizes that fit.** Every text is set at the largest size from a short ladder at which it fits its box, worked
  out from the widths of Arial's letters and its line height. A value on a `numbers` slide never wraps. Nothing
  relies on the program that opens the file to shrink text.
- **Warnings, not silence.** When bullets have to drop under 14 pt, or a text under 15 pt, or something still
  does not fit, the result's `warnings` name the slide and say what to do. The assistant is told to shorten or
  split that slide and make the deck again.
- **Real charts and tables.** A chart is a PowerPoint chart with its data, coloured from the theme, its scale
  written plainly, values labelled where there are few enough to read. A pie's slices carry their shares, in
  white on a dark slice and black on a light one. A table's columns are as wide as their longest cells ask, a
  column of figures is set to the right, and a tall table is set smaller until it fits.
- **Real titles.** Every slide's title is the slide's title placeholder, so the outline view, a screen reader and
  `slides_read` all find it.
- **Pictures placed by their shape.** A wide picture goes across the page with its text under it; any other
  stands beside its text. WebP is converted; anything over 40 megapixels is refused.
- **Any script.** Text is the opening program's to draw, so any language works. A paragraph mostly in a
  right-to-left script is marked right-to-left and set from the right.
- **One typeface, Arial.** It is on every machine, so a deck looks the same wherever it is opened.

## Reading a deck

`slides_read` takes a `.pptx` of the chat and returns, for each slide: its number, its title, the text of its
boxes in order, each table row as `cell | cell`, each chart series as `Chart series Name: Q1 420, Q2 480`, how
many pictures it holds, and its notes. It is how the assistant summarises a deck or remakes one: read it, then
call `slides_make` with new slides. The agent does not edit a file in place.

A file is checked before it is opened: it must be a zip holding a presentation, of no more than 6,000 parts and
300 MB unpacked. Up to 300 slides and about 80,000 letters are returned; past that the result says `truncated`.

## What it does not do

- It does not write the content: no outline is generated here, no model is asked.
- It does not edit an existing file, apply a company template, or keep a deck's original design when remaking it.
- No animations, transitions, video or embedded fonts.
- It does not render slides as pictures or PDF.

## Tests

```
AGENTS_UNDER_TEST=slides python -m pytest tests/test_slides.py -q
```

They start the program, make decks, and open them again with python-pptx: every layout says what it was given,
a chart holds its numbers, everything sits on the page in all six themes, right-to-left text is marked, too much
text is warned about by slide, and a slide missing what its layout needs is refused by number and layout.

The layouts were also checked by eye: decks were converted to PDF with LibreOffice and looked at page by page,
including a stress deck of over-long titles, eight long bullets, a ten-row table and paragraphs of text. They
have not been opened in PowerPoint, Keynote or Google Slides as part of that check.
