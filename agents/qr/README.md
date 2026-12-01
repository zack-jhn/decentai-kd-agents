# QR Codes (`qr`)

Generates QR codes for links, Wi-Fi networks, contacts, emails and calendar events, as PNG or SVG, plain or
styled.

**A code that does something, drawn here.** Each function writes what a phone acts on, a link, a network, a
contact, an email, an event, in exactly the form phones expect, and draws the code itself. There is no service
and no key. The code holds what it was given and nothing else: no redirect through anyone's server, no tracking,
no expiry.

## Functions

| Function | Level | Scanning it |
|---|---|---|
| `qr_make` | 0 | Opens a link, or shows any text. `tel:`, `smsto:` and `geo:` texts call, write a message, show a place |
| `qr_wifi` | 0 | Joins a Wi-Fi network |
| `qr_contact` | 0 | Offers to save a contact (a vCard) |
| `qr_email` | 0 | Opens a new email, addressed, with a subject and a body if given |
| `qr_event` | 0 | Offers to add an event to a calendar |

Each returns the file, its size in pixels and bytes, how many modules a side the code has, its error correction
and how many bytes it holds.

## How a code can look

Every function takes the same options:

| Option | |
|---|---|
| `style` | `classic` squares; `rounded`, where neighbouring modules run together with soft ends; `dots` |
| `color`, `color2` | The code's colour, and a second one to blend into from corner to corner |
| `background` | A colour, or `transparent` |
| `logo` | A picture file of the chat, set in the middle |
| `caption` | A line under the code, up to 60 characters |
| `frame` | A border round the code and its caption |
| `size` | Width in pixels, 256 to 2048 |
| `format` | `png` or `svg` |

```json
{"text": "https://thirdwave.example/menu", "style": "rounded", "color": "#14342B", "color2": "#1B7F5C",
 "caption": "Scan for the menu", "frame": true}
```

## What keeps a designed code scannable

A scanner needs dark to be clearly darker than light, the three corner "eyes" to look like eyes, and the middle
of each module to be the colour it should be. The drawing keeps to those:

- **Contrast is checked.** A colour with less than 3.5 to 1 contrast against the background is refused, and so is
  a light code on a dark ground, which many phones do not read. With a blend, both colours are checked.
- **Eyes are rounded only so far.** The middle of every corner module of an eye stays dark.
- **A styled code is sturdier.** `rounded` and `dots` are made with more error correction than `classic`, and a
  code with a logo with the most there is, which lets a scanner rebuild what the logo covers. The logo takes
  under a quarter of the width and has a module of clear ground round it.
- **Captions and frames stay outside** the four-module margin a code needs.
- **Marks are escaped.** A Wi-Fi name with a semicolon, a company with a comma, a subject with a question mark
  are each written the way their format requires; this is where a code that scans but does nothing usually comes
  from.

The tests read every code back with ZXing, the reader behind many phone scanners: all three styles, with and
without colour, blend, logo, caption and frame, at 256, 640 and 2048 pixels, and each must say exactly what was
put in. A phone's camera on a printed page is still the test that counts: scan one before printing many.

## Limits

- A QR code holds at most a few thousand characters, fewer with a logo. More is refused; a link to the full text
  is the usual way. A dense code is flagged with the smallest width to print it at.
- What is in a printed code cannot be changed. There are no "dynamic" codes here: that needs a server.
- A Wi-Fi code shows the network's password to anyone who scans it. The result says so.
- A caption is drawn with the agent's own fonts (Latin, Greek, Cyrillic, Arabic, Hebrew); a code itself can hold
  any text.
- An SVG holds shapes only, so it cannot carry a logo.
- It does not read codes, and does not make other barcodes.

## Tests

```
AGENTS_UNDER_TEST=qr python -m pytest tests/test_qr.py -q
```

They need `zxing-cpp` and `numpy` (in `tests/requirements.txt`) and are skipped without them.
