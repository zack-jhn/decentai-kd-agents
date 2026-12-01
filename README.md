# KD Agents

Eight agents for [DecentAI](https://github.com/decentai-io), written to the platform's agents standard (schema 3)
and published as a catalog any deployment can install from: diagrams, slides, logos, QR codes, images, web
tools, a coding workbench and memory.

## Agents

### Make things

| Agent | Version | What it does |
|---|---|---|
| [`diagrams`](agents/diagrams/) | 0.2.1 | Flowcharts, charts, timelines and sequence diagrams, as PNG or SVG, or animated as GIF or WebP. The assistant says what a diagram holds; the layout is worked out in code, so nothing overlaps and chains are straight |
| [`slides`](agents/slides/) | 0.1.2 | Builds a presentation as a PowerPoint file: eleven layouts, six themes, real editable charts and tables, speaker notes, text sized to fit. Also reads a deck brought into the chat |
| [`logo`](agents/logo/) | 0.2.3 | Paints logos the assistant designs as vector drawings: several concepts on one sheet, then the chosen one as PNG or SVG. Ready-made monograms and wordmarks too |
| [`qr`](agents/qr/) | 0.1.1 | QR codes that open a link, join Wi-Fi, save a contact, start an email or add an event; plain or designed, with colours, a logo, a caption and a frame |
| [`images`](agents/images/) | 0.1.0 | Makes a picture from a description, changes one by description, and resizes or converts pictures. Works without an API key through a free service; an OpenAI, Google or FLUX key adds better pictures and editing |

### Do work

| Agent | Version | What it does |
|---|---|---|
| [`web_tools`](agents/web_tools/) | 0.2.2 | Searches the web, looks things up in open sources, reads a page as markdown, text, HTML or JSON, extracts a page's facts, maps and crawls a site. Works without an API key; provider keys are optional |
| [`workbench`](agents/workbench/) | 0.1.1 | A persistent workspace for code and files: writes and edits files exactly as given, runs commands exactly as given, runs jobs in the background, and keeps the workspace between chats |

### Remember

| Agent | Version | What it does |
|---|---|---|
| [`memory`](agents/memory/) | 0.1.0 | What the assistant remembers about a person between chats: saved, searched, changed and forgotten, each memory a record the person can read and edit. Refuses to keep passwords and keys |

Each agent's folder has its own README with its functions, levels, limits and what it will not do.

### How they are built

- **The model decides what; code decides how.** A diagram's layout, a slide's type sizes, a QR code's error
  correction are computed, not guessed, and the same input gives the same file.
- **Nothing leaves that does not have to.** `diagrams`, `slides`, `logo`, `qr`, `memory` and `workbench` declare
  no network host at all. `images` reaches only the four services its manifest lists. `web_tools` reads the open
  web, so it declares any host, and says so where an administrator reviews it.
- **No key needed to start.** Every agent works as installed. Keys, where an agent can use one, are optional,
  entered by the person in a form, and kept as encrypted secret values the model never sees.
- **Refusals in words.** When something cannot be done as asked (a letter no font has, a colour too faint to
  scan, a slide with too much text) the result says what to change.
- **Tested from the outside.** The tests start each agent's real program, speak the standard's messages to it,
  and open the files it makes.

## Install

1. In DecentAI, an administrator adds the catalog's address as an agent source. No credential is needed:

   ```
   https://raw.githubusercontent.com/<owner>/<repository>/main/catalog/catalog.json
   ```

2. Review an agent (its functions, levels, calls, secrets and hosts) and install it.
3. Every agent works as installed. To use a search or image provider's own API, add its key with `web_connect`
   or `image_connect`, or on the agent's Credentials tab.

The catalog's id is `kd_agents`.

## Repository layout

| Path | Contents |
|---|---|
| `agents/` | One folder per agent: `manifest.yaml`, code, pinned `requirements.txt`, README, and the fonts it draws with |
| `standard/` | The small Python library for the agents standard that every program carries |
| `publish/` | The catalog builder |
| `catalog/` | The built catalog: `catalog.json` and each version's program zips. Generated, never edited by hand |
| `tests/` | Tests that start each agent's real program and play the platform's side |

## Development

### Tests

Python 3.10 or newer (the agents' pins are for the platform's Python 3.12; where one will not install on yours,
a nearby version of the same package serves the tests):

```bash
pip install -r tests/requirements.txt -r agents/web_tools/requirements.txt -r agents/slides/requirements.txt -r agents/qr/requirements.txt
python -m pytest tests -q -n 4 --timeout=120
```

The tests run every agent's program as a process and speak the standard's messages to it. Inputs and outputs are
held to their schemas, and every call a program makes is held to what its function declares in `calls`. External
services are loopback stand-ins under `tests/` that reject any request field the real API does not document.
`workbench` tests run real shell commands in a temporary home.

One test needs a checkout of
[decentai-official-agents](https://github.com/decentai-io/decentai-official-agents), either beside this
repository or at the path in `DECENTAI_OFFICIAL_AGENTS`. Without one it is skipped.

### Build

```bash
publish/build.sh              # every agent, in Docker, on the sandbox's base image
publish/build.sh web_tools    # or name some
```

Without Docker, `python -m publish.build --out catalog [agent ...]` does the same with Python 3.11 or newer.

Each agent becomes one zip per machine (`x86_64`, `aarch64`) with `start` at its root, holding the manifest, the
`standard` library, the agent's code and its pinned dependencies. `catalog.json` lists each file with its SHA-256
digest and size. The same inputs produce the same bytes.

### Versions

A published version never changes: the platform refuses a different manifest or program under a version it has
seen, and the builder refuses to overwrite one. Any change to an agent's code, manifest or requirements needs a
new `agent.version`. Earlier versions' folders stay in `catalog/` so that deployments that installed them can
still read them.

## Credits

Built on the standard library, build script and test harness of
[decentai-official-agents](https://github.com/decentai-io/decentai-official-agents), used under the Apache
License 2.0. [`NOTICE`](NOTICE) lists the files that come from it.

## Verification status

| Area | Status |
|---|---|
| Message protocol, manifests, schemas, declared calls | Covered by the test suite |
| `workbench` commands, snapshots, restore, split snapshots | Covered by the test suite, with real commands |
| `memory` saving, ranking, credential refusal, export | Covered by the test suite, with records kept by a stand-in for the data layer |
| `images` providers, picture handling, refusals | Covered by the test suite, against stand-ins built from the providers' published references. Not yet called live |
| `logo` drawing, PNG and SVG | Covered by the test suite, which opens the files it makes |
| `diagrams` layout, charts, fonts, stills and animations | Covered by the test suite, which opens the files it makes and checks the layout on random graphs |
| `slides` decks, charts, tables, reading | Covered by the test suite, which opens the files with python-pptx. Layouts checked by eye through LibreOffice; not yet opened in PowerPoint, Keynote or Google Slides |
| `qr` contents, styles, colours, logo, frame | Covered by the test suite, which reads every code back with ZXing. Not yet scanned from print with a phone |
| `web_tools` own fetcher | Covered by the test suite |
| `web_tools` against live services | GitHub search verified live. Other services are tested against stand-ins built from their published references |
| On a DecentAI deployment | `web_tools` 0.2.1 and `workbench` 0.1.0 were installed and used on a deployment. The other agents and versions have been run by this repository's tests only |

## Licence

Apache License 2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).

The fonts in `agents/*/fonts/` are carried unchanged under their own licences, which sit beside them: Lato under
the SIL Open Font License 1.1, DejaVu Sans under the Bitstream Vera licence. Each program zip in `catalog/` also
holds its agent's pinned dependencies, each under its own licence.
