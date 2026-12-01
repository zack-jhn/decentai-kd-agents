"""The Logo agent, its program started and spoken to in the standard's messages; the files it makes are opened
and looked at, pixel by pixel where a pixel says something."""

import io
import re

from PIL import Image

from tests.harness import Chat, Records, probe, run

AGENT = "logo"


def invoke(agents, ex, name, inputs=None):
    return run(ex.invoke(agents[AGENT], f"logo_{name}", inputs or {}, chat_level=0))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found):
    result, status = found
    assert status == "error", result
    return result


def seen(ex, result) -> Image.Image:
    return Image.open(io.BytesIO(ex.files[result["file"]]["content"]))


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_it_reads_only_calls_nothing_and_reaches_no_host(self, agents):
        manifest = agents[AGENT].manifest
        assert manifest["network"] == {"hosts": []} and "resources" not in manifest
        assert all(f["level"] == 0 and not f.get("calls") for f in manifest["functions"])


class TestMaking:
    def test_a_lockup_is_twice_as_wide_as_tall_on_a_see_through_ground(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", {"name": "Northlight  Seating", "tagline": "Chairs that last",
                                              "palette": "forest"}))
        assert made["filename"] == "northlight-seating-lockup.png" and made["initials"] == "NS"
        assert (made["width"], made["height"], made["style"], made["shape"]) == (1024, 512, "lockup", "rounded")
        assert made["color"] == "#1B7F5C" and made["palette"] == "forest" and made["background"] == "transparent"
        picture = seen(ex, made)
        assert picture.size == (1024, 512) and picture.mode == "RGBA"
        assert picture.getpixel((2, 2))[3] == 0                            # the corner is see-through
        assert picture.getpixel((100, 256))[:3] == (0x1B, 0x7F, 0x5C)      # inside the mark, its colour
        assert made["bytes"] == len(ex.files[made["file"]]["content"]) and "note" not in made

    def test_the_same_request_gives_the_same_bytes(self, agents):
        ex = Chat(Records())
        asked = {"name": "Qamar Robotics", "style": "badge", "shape": "hexagon", "palette": "royal", "size": 512}
        first, second = ok(invoke(agents, ex, "make", asked)), ok(invoke(agents, ex, "make", asked))
        assert ex.files[first["file"]]["content"] == ex.files[second["file"]]["content"]

    def test_a_colour_given_takes_the_palettes_place_and_letters_read_on_it(self, agents):
        ex = Chat(Records())
        pale = ok(invoke(agents, ex, "make", {"name": "Kite", "style": "monogram", "shape": "square",
                                              "color": "#f2d27a", "background": "white", "size": 400}))
        assert pale["color"] == "#F2D27A" and "palette" not in pale and pale["initials"] == "K"
        picture = seen(ex, pale).convert("RGB")
        assert picture.getpixel((5, 5)) == (255, 255, 255) and picture.getpixel((60, 60)) == (0xF2, 0xD2, 0x7A)
        # Dark letters on a pale colour: somewhere in the middle there is ink close to black.
        assert min(sum(picture.getpixel((x, 200))) for x in range(120, 280)) < 150

    def test_initials_given_are_used_and_a_tagline_a_mark_cannot_show_is_said(self, agents):
        made = ok(invoke(agents, Chat(Records()), "make", {"name": "Knowledge Desk", "initials": "kd", "style":
                                                           "monogram", "tagline": "Ask anything"}))
        assert made["initials"] == "KD" and "tagline is not drawn" in made["note"]
        assert (made["width"], made["height"]) == (1024, 1024)

    def test_every_style_and_shape_draws(self, agents):
        ex = Chat(Records())
        for style in ("monogram", "badge", "lockup", "stacked", "wordmark"):
            for shape in ("circle", "rounded", "square", "hexagon", "shield", "diamond"):
                made = ok(invoke(agents, ex, "make", {"name": "Al Noor Trading Co", "tagline": "Since 1998",
                                                      "style": style, "shape": shape, "size": 256}))
                picture = seen(ex, made)
                assert picture.size == (256, 128 if style in ("lockup", "wordmark") else 256)
                assert picture.getchannel("A").getextrema() == (0, 255), (style, shape)

    def test_an_svg_has_the_same_plan_as_text(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", {"name": "Fish & Chips <Co>", "style": "stacked", "shape": "circle",
                                              "format": "svg", "background": "dark"}))
        text = ex.files[made["file"]]["content"].decode("utf-8")
        assert made["filename"] == "fish-chips-co-stacked.svg" and "font of whatever opens it" in made["note"]
        assert text.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"')
        assert '<rect width="1024" height="1024" fill="#0F172A"/>' in text and "<ellipse" in text
        assert "Fish &amp; Chips &lt;Co&gt;" in text and len(re.findall(r"<text ", text)) == 2
        assert "<script" not in text and "href" not in text

    def test_accented_and_arabic_names_are_drawn_as_letters_not_as_boxes(self, agents):
        ex = Chat(Records())
        for name in ("Café Zoë", "قمر للروبوتات", "Привет"):
            made = ok(invoke(agents, ex, "make", {"name": name, "style": "wordmark", "background": "white",
                                                  "color": "#000000", "size": 512}))
            picture = seen(ex, made).convert("L")
            # Letters leave ink of many shapes; a row of empty boxes would be the same few columns again and again.
            columns = {bytes(picture.crop((x, 0, x + 1, picture.height)).tobytes()) for x in range(picture.width)}
            assert len(columns) > 60, (name, len(columns))

    def test_a_name_in_another_script_is_refused_and_nothing_is_made(self, agents):
        ex = Chat(Records())
        refused = failed(invoke(agents, ex, "make", {"name": "月のロボット"}))
        assert refused["kind"] == "invalid" and "holds '月'" in refused["error"] and ex.files == {}
        assert failed(invoke(agents, ex, "make", {"name": "   "}))["kind"] == "invalid"

    def test_what_the_schema_does_not_allow_never_reaches_the_program(self, agents):
        ex = Chat(Records())
        for wrong in ({"name": "A", "color": "blue"}, {"name": "A", "size": 5000}, {"name": "A", "style": "3d"},
                      {"name": "A", "initials": "ABCD"}, {"name": "A", "background": "url(x)"}):
            assert failed(invoke(agents, ex, "make", wrong))["kind"] == "invalid", wrong


class TestOptions:
    def test_a_sheet_of_numbered_choices_each_of_which_can_be_made(self, agents):
        ex = Chat(Records())
        sheet = ok(invoke(agents, ex, "options", {"name": "Qamar Robotics", "tagline": "Warehouse robots"}))
        assert sheet["count"] == 6 and [o["option"] for o in sheet["options"]] == [1, 2, 3, 4, 5, 6]
        assert sheet["filename"] == "qamar-robotics-options.png" and "logo_make" in sheet["note"]
        picture = seen(ex, sheet)
        assert picture.size == (3 * 360 + 4 * 28, 2 * (360 + 34) + 3 * 28) and picture.mode == "RGB"
        assert len({(o["style"], o["shape"], o["palette"]) for o in sheet["options"]}) == 6
        chosen = sheet["options"][2]
        made = ok(invoke(agents, ex, "make", {"name": "Qamar Robotics", "style": chosen["style"],
                                              "shape": chosen["shape"], "palette": chosen["palette"]}))
        assert made["style"] == "lockup" and made["palette"] == "forest"

    def test_four_and_eight(self, agents):
        ex = Chat(Records())
        assert seen(ex, ok(invoke(agents, ex, "options", {"name": "Kite", "count": 4}))).size == (804, 872)
        eight = ok(invoke(agents, ex, "options", {"name": "Kite", "count": 8}))
        assert eight["count"] == 8 and seen(ex, eight).size == (4 * 360 + 5 * 28, 872)
        assert failed(invoke(agents, ex, "options", {"name": "Kite", "count": 5}))["kind"] == "invalid"


SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
       '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#FF0000"/>'
       '<stop offset="1" stop-color="#0000FF"/></linearGradient></defs>'
       '<rect x="0" y="0" width="100" height="20" fill="url(#g)"/>'
       '<path fill="#00AA00" fill-rule="evenodd" d="M10 30H90V90H10Z M30 50H70V70H30Z"/>'
       '<g transform="translate(50 60) rotate(45)"><rect x="-4" y="-4" width="8" height="8" fill="#FFCC00"/></g>'
       '<circle cx="80" cy="10" r="6" fill="none" stroke="#000000" stroke-width="2"/>'
       '</svg>')


class TestADesignOfTheModelsOwn:
    def test_shapes_holes_gradients_and_transforms_are_painted_where_the_svg_says(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "draw", {"svg": SVG, "name": "Test Mark", "size": 400}))
        assert made["filename"] == "test-mark-design.png" and (made["width"], made["height"]) == (400, 400)
        assert made["background"] == "transparent" and "note" not in made
        picture = seen(ex, made)
        left, right = picture.getpixel((8, 40)), picture.getpixel((392, 40))
        assert left[0] > 230 and left[2] < 25 and right[2] > 230 and right[0] < 25      # the gradient, end to end
        def near(pixel, colour):
            return all(abs(a - b) <= 3 for a, b in zip(pixel[:3], colour)) and pixel[3] > 250

        assert near(picture.getpixel((60, 240)), (0, 170, 0))                            # the green frame
        assert picture.getpixel((140, 240))[3] == 0                                      # its hole is see-through
        assert near(picture.getpixel((200, 240)), (255, 204, 0))                         # the turned square in it
        assert picture.getpixel((200, 270))[3] == 0                                      # and nothing just past it
        assert near(picture.getpixel((320, 16)), (0, 0, 0)) and picture.getpixel((320, 40))[2] > 150  # a ring
        assert picture.getpixel((4, 396))[3] == 0

    def test_the_same_design_gives_the_same_bytes_and_a_background_when_asked(self, agents):
        ex = Chat(Records())
        one, two = ok(invoke(agents, ex, "draw", {"svg": SVG})), ok(invoke(agents, ex, "draw", {"svg": SVG}))
        assert ex.files[one["file"]]["content"] == ex.files[two["file"]]["content"]
        dark = ok(invoke(agents, ex, "draw", {"svg": SVG, "size": 200, "background": "dark"}))
        assert seen(ex, dark).convert("RGB").getpixel((2, 198)) == (0x0F, 0x17, 0x2A) and dark["background"] == "dark"

    def test_what_it_does_not_paint_is_left_out_and_named(self, agents):
        ex = Chat(Records())
        svg = SVG.replace("</svg>", '<filter id="blur"/><image href="https://example.com/x.png"/>'
                                    '<script>alert(1)</script><rect width="10" height="10" onclick="x()"/></svg>')
        made = ok(invoke(agents, ex, "draw", {"svg": svg, "format": "svg"}))
        assert "filter" in made["note"] and "image" in made["note"] and "script" in made["note"]
        text = ex.files[made["file"]]["content"].decode("utf-8")
        assert all(word not in text for word in ("script", "onclick", "href", "filter", "<image", "example.com"))
        assert "linearGradient" in text and "fill-rule" in text and made["filename"] == "logo-design.svg"

    def test_a_drawing_that_cannot_be_read_is_refused_in_words(self, agents):
        ex = Chat(Records())
        for bad, why in (("<svg><rect width='10' height='10'</svg>      ", "not well formed"),
                         ('<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg viewBox="0 0 10 10"></svg>', "document type"),
                         ('<html><body>not an svg at all</body></html>', "one <svg> element"),
                         ('<svg viewBox="0 0 10 10"><path d="M0 0 L5" fill="#000"/></svg>', "middle of a command"),
                         ('<svg viewBox="0 0 10 10"><rect width="5" height="5" fill="url(#none)"/></svg>',
                          "no gradient has that id"),
                         ('<svg viewBox="0 0 10 10"><rect width="5" height="5" fill="notacolour"/></svg>',
                          "not a colour"),
                         ('<svg viewBox="0 0 100 100"><text x="5" y="50" font-size="20">月</text></svg>',
                          "fonts cannot draw")):
            refused = failed(invoke(agents, ex, "draw", {"svg": bad}))
            assert refused["kind"] == "invalid" and why in refused["error"], (bad, refused)
        assert ex.files == {}

    def test_several_concepts_on_one_numbered_sheet(self, agents):
        ex = Chat(Records())
        wide = SVG.replace('viewBox="0 0 100 100"', 'viewBox="0 0 200 100"')
        sheet = ok(invoke(agents, ex, "concepts", {"name": "Qamar Robotics", "designs": [
            {"title": "A frame", "svg": SVG}, {"title": "Wider", "svg": wide},
            {"svg": SVG.replace("</svg>", "<mask id='m'/></svg>")}]}))
        assert sheet["count"] == 3 and sheet["filename"] == "qamar-robotics-concepts.png"
        assert sheet["concepts"] == [{"concept": 1, "title": "A frame"}, {"concept": 2, "title": "Wider"},
                                     {"concept": 3, "title": "Concept 3", "left_out": ["mask"]}]
        assert seen(ex, sheet).size == (2 * 360 + 3 * 28, 2 * (360 + 34) + 3 * 28) and "logo_draw" in sheet["note"]
        bad = failed(invoke(agents, ex, "concepts", {"designs": [{"svg": SVG}, {"svg": "<svg><g></svg>" + " " * 20}]}))
        assert bad["kind"] == "invalid" and "concept 2" in bad["error"]

    def test_a_drawing_too_heavy_to_be_a_logo_is_refused(self, agents):
        refused = failed(invoke(agents, Chat(Records()), "draw", {"svg": '<svg viewBox="0 0 30 30">' + "<g/>" * 700
                                                                  + "</svg>"}))
        assert refused["kind"] == "invalid" and "600 elements" in refused["error"]
