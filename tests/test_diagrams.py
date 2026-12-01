"""The Diagrams agent, its program started and spoken to in the standard's messages; the pictures it makes are
opened and looked at, and the layout behind them is checked for what a reader would notice: boxes that overlap,
a chain that is not straight, a scale whose steps are not round."""

import io
import random
import re
import xml.etree.ElementTree as ET

import pytest
from PIL import Image

from agents.diagrams.tools import chart, flow
from agents.diagrams.tools.vector import Drawing
from tests.harness import Chat, Records, probe, run

AGENT = "diagrams"
BLUE, AMBER = (0x25, 0x63, 0xEB), (0xF5, 0x9E, 0x0B)


def invoke(agents, ex, name, inputs=None):
    return run(ex.invoke(agents[AGENT], f"diagram_{name}", inputs or {}, chat_level=0))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found):
    result, status = found
    assert status == "error", result
    assert result["kind"] == "invalid"
    return result["error"]


def seen(ex, result) -> Image.Image:
    return Image.open(io.BytesIO(ex.files[result["file"]]["content"]))


def written(ex, result) -> str:
    return ex.files[result["file"]]["content"].decode("utf-8")


def words(svg: str) -> list[str]:
    return [element.text or "" for element in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]


def count(picture: Image.Image, colour: tuple[int, int, int]) -> int:
    return dict((found, times) for times, found in picture.convert("RGB").getcolors(1 << 24)).get(colour, 0)


ORDER = {
    "title": "Order to delivery",
    "nodes": [{"id": "order", "label": "Order placed", "shape": "pill", "color": "blue"},
              {"id": "pay", "label": "Payment check", "shape": "diamond"},
              {"id": "pick", "label": "Pick the items", "note": "Aisle by aisle"},
              {"id": "ship", "label": "Hand to courier", "shape": "round", "color": "green"},
              {"id": "refund", "label": "Cancel & refund", "color": "red"}],
    "edges": [{"from": "order", "to": "pay"}, {"from": "pay", "to": "pick", "label": "paid"},
              {"from": "pay", "to": "refund", "label": "declined"}, {"from": "pick", "to": "ship"}],
}
QUARTERS = {"kind": "bar", "title": "Revenue by quarter", "categories": ["Q1", "Q2", "Q3", "Q4"],
            "series": [{"name": "Hardware", "values": [420, 480, 455, 610]},
                       {"name": "Services", "values": [180, 240, 310, 390]}],
            "unit_prefix": "$", "unit_suffix": "k"}


def laid(nodes, edges, across=False):
    built = [flow.Node(ident, label, shape) for ident, label, shape in nodes]
    routed, wide, tall = flow.laid_out(built, [{"from": a, "to": b, "label": ""} for a, b in edges], across)
    return {node.id: node for node in built}, routed, wide, tall


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_it_reads_only_calls_nothing_and_reaches_no_host(self, agents):
        manifest = agents[AGENT].manifest
        assert manifest["network"] == {"hosts": []} and "resources" not in manifest
        assert all(f["level"] == 0 and not f.get("calls") for f in manifest["functions"])
        assert len(manifest["agent"]["instructions"]) <= 4000 and 3 <= len(manifest["agent"]["examples"]) <= 6


class TestAFlow:
    def test_a_flow_is_a_picture_of_the_size_it_says_named_for_its_title(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "flow", ORDER))
        assert made["filename"] == "order-to-delivery.png" and made["format"] == "png"
        assert (made["nodes"], made["edges"]) == (5, 4) and "note" not in made
        picture = seen(ex, made)
        assert picture.size == (made["width"], made["height"]) and picture.mode == "RGB"
        assert picture.getpixel((3, 3)) == (255, 255, 255)
        assert made["bytes"] == len(ex.files[made["file"]]["content"])
        assert count(picture, (0xDB, 0xEA, 0xFE)) > 2000         # the blue pill is filled with its tint

    def test_the_same_request_gives_the_same_bytes(self, agents):
        ex = Chat(Records())
        one, two = ok(invoke(agents, ex, "flow", ORDER)), ok(invoke(agents, ex, "flow", ORDER))
        assert ex.files[one["file"]]["content"] == ex.files[two["file"]]["content"]

    def test_scale_says_how_many_pixels_to_the_unit_and_dark_is_dark(self, agents):
        ex = Chat(Records())
        small = ok(invoke(agents, ex, "flow", {**ORDER, "scale": 1, "theme": "dark"}))
        large = ok(invoke(agents, ex, "flow", {**ORDER, "scale": 2, "theme": "dark"}))
        assert abs(large["width"] - 2 * small["width"]) <= 2 and abs(large["height"] - 2 * small["height"]) <= 2
        assert seen(ex, small).getpixel((3, 3)) == (0x0F, 0x17, 0x2A)

    def test_as_svg_it_holds_every_label_and_only_what_the_painter_reads(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "flow", {**ORDER, "format": "svg", "name": "The order flow"}))
        assert made["filename"] == "the-order-flow.svg" and "font" in made["note"]
        svg = written(ex, made)
        said = words(svg)
        for label in ("Order to delivery", "Order placed", "Payment check", "Cancel & refund", "paid", "declined",
                      "Aisle by aisle"):
            assert label in said, label
        assert "Cancel &amp; refund" in svg
        drawing = Drawing(svg)
        drawing.painted(400)
        assert not drawing.left_out

    def test_a_chain_is_straight_and_runs_the_way_asked(self):
        chain = [("a", "Start", "pill"), ("b", "A much longer middle step", "box"), ("c", "End", "diamond")]
        down, _, _, _ = laid(chain, [("a", "b"), ("b", "c")])
        assert down["a"].x == pytest.approx(down["b"].x) == pytest.approx(down["c"].x)
        assert down["a"].y < down["b"].y < down["c"].y
        right, _, _, _ = laid(chain, [("a", "b"), ("b", "c")], across=True)
        assert right["a"].y == pytest.approx(right["b"].y) == pytest.approx(right["c"].y)
        assert right["a"].x < right["b"].x < right["c"].x

    def test_a_parent_sits_over_the_middle_of_its_children_and_they_keep_their_order(self):
        nodes = [("boss", "Boss", "box"), ("x", "First", "box"), ("y", "Second", "box"), ("z", "Third", "box")]
        at, _, _, _ = laid(nodes, [("boss", "x"), ("boss", "y"), ("boss", "z")])
        assert at["x"].x < at["y"].x < at["z"].x and at["x"].y == at["y"].y == at["z"].y
        assert at["boss"].x == pytest.approx(at["y"].x) == pytest.approx((at["x"].x + at["z"].x) / 2)

    def test_a_long_arrow_goes_round_the_boxes_between_not_through_them(self):
        nodes = [(name, name.upper() * 3, "box") for name in "abcd"]
        at, routed, _, _ = laid(nodes, [("a", "b"), ("b", "c"), ("c", "d"), ("a", "d")])
        long = next(edge for edge in routed if (edge["from"], edge["to"]) == ("a", "d"))
        assert len(long["points"]) == 4                       # its two ends and a stepping stone in each rank
        for x, y in long["points"][1:-1]:
            for node in at.values():
                assert not (abs(x - node.x) < node.w / 2 and abs(y - node.y) < node.h / 2)

    def test_a_loop_is_drawn_and_an_arrow_to_itself_is_left_out_and_said(self, agents):
        at, routed, _, _ = laid([("a", "Ask", "box"), ("b", "Check", "diamond")], [("a", "b"), ("b", "a")])
        assert at["a"].y < at["b"].y and [edge["turned"] for edge in routed] == [False, True]
        assert routed[0]["points"][0] != routed[1]["points"][0]          # the two do not lie on one another
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "flow", {"nodes": [{"id": "a"}, {"id": "b"}], "edges": [
            {"from": "a", "to": "b"}, {"from": "b", "to": "a", "label": "again"}, {"from": "a", "to": "a"}]}))
        assert (made["edges"], made["loops_left_out"]) == (2, 1) and "left out" in made["note"]

    def test_loose_boxes_make_a_block_not_one_long_line(self):
        at, _, wide, tall = laid([(f"n{i}", f"Box {i}", "box") for i in range(20)], [])
        assert wide < 8 * 130 and tall > 3 * 46 and 0.4 < wide / tall < 4

    def test_no_two_boxes_ever_overlap_and_all_are_inside_the_picture(self):
        for seed in range(60):
            pick = random.Random(seed)
            size = pick.choice([2, 3, 5, 8, 13, 21, 34, 60])
            nodes = [(f"n{i}", " ".join(pick.choice(["Check", "the", "order", "Send", "invoice"])
                                        for _ in range(pick.randint(1, 6))), pick.choice(flow.SHAPES))
                     for i in range(size)]
            edges = [(f"n{pick.randrange(size)}", f"n{pick.randrange(size)}") for _ in range(pick.randint(0, 2 * size))]
            edges = [(a, b) for a, b in edges if a != b][:120]
            for across in (False, True):
                at, routed, wide, tall = laid(nodes, edges, across)
                boxes = list(at.values())
                assert len(routed) == len(edges)
                for number, a in enumerate(boxes):
                    assert a.x - a.w / 2 >= -0.01 and a.x + a.w / 2 <= wide + 0.01, (seed, a.id)
                    assert a.y - a.h / 2 >= -0.01 and a.y + a.h / 2 <= tall + 0.01, (seed, a.id)
                    for b in boxes[number + 1:]:
                        assert abs(a.x - b.x) >= (a.w + b.w) / 2 + 4 or abs(a.y - b.y) >= (a.h + b.h) / 2 + 4, \
                            (seed, across, a.id, b.id)

    def test_what_cannot_be_drawn_is_refused_in_words_that_say_what_to_change(self, agents):
        ex = Chat(Records())
        assert "'ship'" in failed(invoke(agents, ex, "flow", {"nodes": [{"id": "a"}, {"id": "b"}],
                                                             "edges": [{"from": "a", "to": "ship"}]}))
        assert "Two nodes have the id 'a'" in failed(invoke(agents, ex, "flow", {"nodes": [{"id": "a"}, {"id": "a"}]}))
        refused = failed(invoke(agents, ex, "flow", {"nodes": [{"id": "a", "label": "新しい注文"}]}))
        assert "holds '新'" in refused and "Arabic" in refused
        assert ex.files == {}

    def test_accents_cyrillic_greek_and_arabic_are_drawn_as_letters_not_as_boxes(self, agents):
        from agents.diagrams.tools import faces
        assert faces.family("Café Ünïcödé, Привет, Ελληνικά → £€") == "lato"
        assert faces.family("طلب جديد ✓") == "dejavu" and faces.SHAPED
        # Joined, the Arabic letters of a word take less room than the same letters set down one by one.
        apart = sum(faces.face("dejavu", False, 80).getlength(letter) for letter in "تجهيز")
        assert 0 < faces.measured("تجهيز", 20) < apart / 4 * 0.9
        for label in ("Café déjà vu", "Привет", "طلب جديد"):
            empty = bytes(faces.face(faces.family(label), False, 24, False).getmask("\uFFFE"))
            assert all(bytes(faces.face(faces.family(label), False, 24, False).getmask(letter)) != empty
                       for letter in label if letter != " ")
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "flow", {"title": "مسار الطلب", "nodes": [
            {"id": "a", "label": "طلب جديد", "color": "blue"}, {"id": "b", "label": "Café déjà vu"}],
            "edges": [{"from": "a", "to": "b", "label": "نعم"}]}))
        assert made["nodes"] == 2 and count(seen(ex, made), (0xDB, 0xEA, 0xFE)) > 1000

    def test_a_diagram_too_large_for_the_scale_is_painted_smaller_and_says_so(self, agents):
        ex = Chat(Records())
        nodes = [{"id": f"s{i}", "label": f"Step {i}"} for i in range(60)]
        edges = [{"from": f"s{i}", "to": f"s{i + 1}"} for i in range(59)]
        made = ok(invoke(agents, ex, "flow", {"nodes": nodes, "edges": edges, "scale": 3}))
        assert made["height"] <= 6000 and made["width"] * made["height"] <= 6_000_000
        assert "format svg" in made["note"] and seen(ex, made).size == (made["width"], made["height"])


class TestAChart:
    def test_a_scale_has_round_steps_that_hold_every_value(self):
        assert chart.steps(0, 610) == [0, 100, 200, 300, 400, 500, 600, 700]
        assert chart.steps(0, 14.5, 7) == [0, 2.5, 5, 7.5, 10, 12.5, 15]
        assert chart.steps(-40, 51) == [-40, -20, 0, 20, 40, 60]
        assert chart.steps(0, 0.37) == [0, 0.1, 0.2, 0.3, 0.4]
        assert chart.steps(97, 103) == [97, 98, 99, 100, 101, 102, 103]
        assert chart.steps(5, 5)[0] <= 5 <= chart.steps(5, 5)[-1]
        for seed in range(300):
            pick = random.Random(seed)
            low = pick.choice([0, 0, -1, 1]) * pick.random() * 10 ** pick.randint(-3, 9)
            high = low + pick.random() * 10 ** pick.randint(-3, 9) + 1e-6
            ticks = chart.steps(low, high)
            hair = (high - low) * 1e-6                       # far less than a pixel of any chart
            assert ticks[0] <= low + hair and ticks[-1] >= high - hair, (low, high, ticks)
            assert 2 <= len(ticks) <= 9, (low, high, ticks)

    def test_numbers_are_written_short_and_scales_to_the_places_their_steps_need(self):
        assert [chart.said(v) for v in (0, 0.5, 6.25, 42, 1250, 9999, 12500, 1240000, 2.5e9)] == \
            ["0", "0.5", "6.25", "42", "1,250", "9,999", "12.5k", "1.24M", "2.5B"]
        assert chart.said(-40, "$", "k") == "-$40k" and chart.said(14.5, "", " h") == "14.5 h"
        assert chart.scale_said([0, 2.5, 5, 7.5], "", "") == ["0", "2.5", "5.0", "7.5"]
        assert chart.scale_said([0, 10000, 20000], "$", "") == ["0", "$10k", "$20k"]
        assert chart.scale_said([-20, 0, 20], "", "%") == ["-20%", "0", "20%"]

    def test_bars_are_as_tall_as_their_numbers(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "chart", {"categories": ["Only"], "series": [
            {"name": "One", "values": [10]}, {"name": "Two", "values": [20]}], "values_shown": False}))
        assert (made["kind"], made["categories"], made["series"], made["stacked"]) == ("bar", 1, 2, False)
        picture = seen(ex, made)
        # The legend's two squares are alike, so what differs is the bars: the second twice the first.
        legend = 2 * 12 * 2 * 12
        assert (count(picture, AMBER) - legend) / (count(picture, BLUE) - legend) == pytest.approx(2.0, abs=0.06)

    def test_every_value_and_name_is_written_on_a_bar_chart(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "chart", {**QUARTERS, "format": "svg", "source": "Source: finance"}))
        said = words(written(ex, made))
        for text in ("Revenue by quarter", "Hardware", "Services", "Q1", "Q4", "$420k", "$610k", "$390k", "0",
                     "$700k", "Source: finance"):
            assert text in said, text
        assert made["filename"] == "revenue-by-quarter.svg"

    def test_stacked_bars_carry_their_totals_and_start_at_zero(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "chart", {**QUARTERS, "stacked": True, "format": "svg"}))
        said = words(written(ex, made))
        assert made["stacked"] is True and "$600k" in said and "$1,000k" in said and "$420k" not in said

    def test_one_series_can_be_given_as_values_alone_and_lies_down_when_asked(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "chart", {"kind": "horizontal_bar", "categories": ["Answering email", "Meetings"],
                                               "values": [14.5, 9], "unit_suffix": " h", "format": "svg"}))
        said = words(written(ex, made))
        assert "14.5 h" in said and "9 h" in said and "Answering email" in said and "2.5 h" in said

    def test_a_line_chart_of_many_points_thins_its_names_not_its_points(self, agents):
        ex = Chat(Records())
        days = [f"Day {i}" for i in range(1, 241)]
        made = ok(invoke(agents, ex, "chart", {"kind": "line", "categories": days, "format": "svg",
                                               "values": [100 + (i * 37) % 90 for i in range(240)]}))
        svg = written(ex, made)
        named = [text for text in words(svg) if text.startswith("Day ")]
        assert 5 <= len(named) <= 30 and named[0] == "Day 1"
        assert svg.count(" L") >= 239
        assert ok(invoke(agents, ex, "chart", {"kind": "area", "categories": days[:30], "values": list(range(30))}))

    def test_a_pie_writes_whole_percents_that_add_up_to_a_hundred(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "chart", {"kind": "donut", "categories": ["A", "B", "C"], "format": "svg",
                                               "series": [{"name": "Thirds", "values": [1, 1, 1]}]}))
        said = words(written(ex, made))
        beside = [int(text[:-1]) for text in said if re.fullmatch(r"\d+%", text)]
        assert sorted(beside[-3:]) == [33, 33, 34] and "Thirds" in said and "3" in said
        one = ok(invoke(agents, ex, "chart", {"kind": "pie", "categories": ["All", "None"], "values": [5, 0]}))
        assert count(seen(ex, one), BLUE) > 50_000              # one slice is the whole circle

    def test_a_chart_that_cannot_be_drawn_is_refused_in_words(self, agents):
        ex = Chat(Records())
        assert "3 values and there are 4 categories" in failed(invoke(agents, ex, "chart", {
            "categories": ["a", "b", "c", "d"], "values": [1, 2, 3]}))
        assert "negative" in failed(invoke(agents, ex, "chart", {"kind": "pie", "categories": ["a", "b"],
                                                                "values": [3, -1]}))
        assert "zero" in failed(invoke(agents, ex, "chart", {"kind": "pie", "categories": ["a", "b"],
                                                            "values": [0, 0]}))
        assert "one series" in failed(invoke(agents, ex, "chart", {"kind": "pie", "categories": ["a"], "series": [
            {"values": [1]}, {"values": [2]}]}))
        assert "40 categories at most" in failed(invoke(agents, ex, "chart", {
            "categories": [str(i) for i in range(41)], "values": list(range(41))}))
        assert "needs a series" in failed(invoke(agents, ex, "chart", {"categories": ["a"]}))
        assert ex.files == {}


class TestATimeline:
    EVENTS = [{"date": f"{month} 2026", "title": title, "text": "What happened then."} for month, title in
              zip("Jan Mar May Aug Oct Dec".split(), ["Idea", "Prototype", "Seed round", "Launch", "First customer",
                                                      "Team of twelve"])]

    def test_a_few_events_go_across_and_many_go_down(self, agents):
        ex = Chat(Records())
        across = ok(invoke(agents, ex, "timeline", {"title": "Our first year", "events": self.EVENTS}))
        assert (across["events"], across["direction"], across["filename"]) == (6, "right", "our-first-year.png")
        assert across["width"] > across["height"]
        many = [{"date": f"Week {i}", "title": f"Milestone {i}"} for i in range(1, 14)]
        down = ok(invoke(agents, ex, "timeline", {"events": many}))
        assert (down["events"], down["direction"], down["filename"]) == (13, "down", "timeline.png")
        assert down["height"] > down["width"]
        assert "holds 30" in failed(invoke(agents, ex, "timeline", {"events": many, "direction": "right"}))

    def test_every_event_is_written_and_what_is_to_come_has_a_hollow_dot(self, agents):
        ex = Chat(Records())
        events = [dict(event, done=number < 5) for number, event in enumerate(self.EVENTS)]
        made = ok(invoke(agents, ex, "timeline", {"events": events, "format": "svg"}))
        svg = written(ex, made)
        said = words(svg)
        assert all(event["title"] in said and event["date"] in said for event in events)
        dots = re.findall(r'<circle [^>]*r="7.5" fill="(#[0-9A-F]{6})"', svg)
        assert dots == ["#2563EB"] * 5 + ["#FFFFFF"]
        assert "neither a date nor a title" in failed(invoke(agents, ex, "timeline", {"events": [{"text": "x"}]}))


class TestASequence:
    SIGN_IN = {"title": "Signing in", "numbered": True,
               "actors": [{"id": "u", "label": "Person", "color": "blue"}, {"id": "app", "label": "Web app"},
                          {"id": "auth", "label": "Sign-in service"}],
               "messages": [{"from": "u", "to": "app", "label": "Enter email"},
                            {"from": "app", "to": "auth", "label": "Ask for a code"},
                            {"from": "auth", "to": "auth", "label": "Make the code"},
                            {"from": "auth", "to": "u", "label": "A much longer reply that needs its room to be read",
                             "style": "dashed"}]}

    def test_actors_stand_left_to_right_and_messages_run_top_to_bottom(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "sequence", {**self.SIGN_IN, "format": "svg"}))
        assert (made["actors"], made["messages"]) == (3, 4)
        root = ET.fromstring(written(ex, made))
        at = {element.text: (float(element.get("x")), float(element.get("y")))
              for element in root.iter("{http://www.w3.org/2000/svg}text")}
        assert at["Person"][0] < at["Web app"][0] < at["Sign-in service"][0]
        rows = [at[text][1] for text in ("1. Enter email", "2. Ask for a code", "3. Make the code",
                                         "4. A much longer reply that needs its room to be read")]
        assert rows == sorted(rows) and len(set(rows)) == 4
        # The columns stand far enough apart for the longest message between them.
        assert at["Sign-in service"][0] - at["Person"][0] > chart.width(self.SIGN_IN["messages"][3]["label"], 12.5)
        picture = ok(invoke(agents, ex, "sequence", self.SIGN_IN))
        assert seen(ex, picture).size == (picture["width"], picture["height"])

    def test_a_message_to_no_one_is_refused(self, agents):
        ex = Chat(Records())
        assert "'db'" in failed(invoke(agents, ex, "sequence", {"actors": [{"id": "a"}, {"id": "b"}],
                                                               "messages": [{"from": "a", "to": "db"}]}))


class TestMoving:
    @staticmethod
    def near(picture: Image.Image, colour: tuple[int, int, int]) -> int:
        """How many pixels are the colour, or as near it as a GIF's 255 colours leave them."""
        return sum(times for times, found in picture.convert("RGB").getcolors(1 << 24)
                   if max(abs(a - b) for a, b in zip(found, colour)) <= 10)

    def frames(self, ex, result) -> list[Image.Image]:
        made = Image.open(io.BytesIO(ex.files[result["file"]]["content"]))
        assert made.is_animated and made.n_frames == result["frames"] and made.info.get("loop") == 0
        out = []
        for number in range(made.n_frames):
            made.seek(number)
            out.append(made.convert("RGB").copy())
        assert made.info["duration"] >= 2000              # the finished diagram is held at the end, to be read
        return out

    def test_bars_grow_from_nothing_to_the_still_picture(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "chart", {**QUARTERS, "format": "gif"}))
        assert made["filename"] == "revenue-by-quarter.gif" and made["format"] == "gif" and made["seconds"] == 2.4
        frames = self.frames(ex, made)
        assert len(frames) >= 12 and all(frame.size == (made["width"], made["height"]) for frame in frames)
        blue = [self.near(frame, BLUE) for frame in frames]
        assert blue == sorted(blue) and blue[0] < blue[-1] / 20         # only the legend's square at the start
        still = ok(invoke(agents, ex, "chart", {**QUARTERS, "scale": 1}))
        assert (still["width"], still["height"]) == (made["width"], made["height"])
        assert blue[-1] == pytest.approx(self.near(seen(ex, still), BLUE), rel=0.02)
        assert made["bytes"] < 1_000_000

    def test_a_label_counts_up_and_the_scale_stays_put(self):
        half = words(chart.drawn(QUARTERS, 0.5)[0])
        whole = words(chart.drawn(QUARTERS, 1.0)[0])
        assert "$700k" in half and "$700k" in whole and "$610k" in whole and "$610k" not in half
        counted = [int(text[1:-1]) for text in half if re.fullmatch(r"\$\d+k", text) and text not in whole]
        assert counted and all(0 < value < 610 for value in counted)
        assert not any(text == "$0k" for text in words(chart.drawn(QUARTERS, 0.0)[0]))
        line = {"kind": "line", "categories": list("abcdefgh"), "values": [1, 2, 3, 4, 5, 6, 7, 8]}
        assert chart.drawn(line, 0.3)[0].count("<circle") < chart.drawn(line, 1.0)[0].count("<circle")
        pie = {"kind": "pie", "categories": ["a", "b", "c"], "values": [5, 3, 2]}
        assert words(chart.drawn(pie, 0.2)[0]).count("50%") == 1 and words(chart.drawn(pie, 1.0)[0]).count("50%") == 2

    def test_a_flow_arrives_rank_by_rank_on_the_layout_it_ends_with(self, agents):
        first, last = flow.drawn(ORDER, 0.0)[0], flow.drawn(ORDER, 1.0)[0]
        place = re.compile(r'<text x="([\d.]+)" y="([\d.]+)"[^>]*>(Order placed|Hand to courier)<')
        assert sorted(place.findall(first)) == sorted(place.findall(last))          # nothing moves; things appear
        assert 'opacity="0"' in first and "opacity" not in last
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "flow", {**ORDER, "format": "gif", "seconds": 2}))
        frames = self.frames(ex, made)
        green = (0xD1, 0xFA, 0xE5)                                # the last box's fill: absent at first
        assert self.near(frames[0], green) == 0 and self.near(frames[-1], green) > 500
        assert made["seconds"] == 2 and (made["nodes"], made["edges"]) == (5, 4)

    def test_timelines_and_sequences_move_too_and_webp_is_another_way_to_keep_them(self, agents):
        ex = Chat(Records())
        events = [{"date": f"Week {i}", "title": f"Milestone {i}"} for i in range(1, 7)]
        timeline = ok(invoke(agents, ex, "timeline", {"events": events, "format": "webp"}))
        assert timeline["filename"] == "timeline.webp" and timeline["frames"] >= 10
        moving = Image.open(io.BytesIO(ex.files[timeline["file"]]["content"]))
        assert moving.format == "WEBP" and moving.is_animated
        sequence = ok(invoke(agents, ex, "sequence", {"format": "gif", "actors": [{"id": "a"}, {"id": "b"}],
                                                      "messages": [{"from": "a", "to": "b", "label": f"Step {i}"}
                                                                   for i in range(6)]}))
        frames = self.frames(ex, sequence)
        ink = (0x64, 0x74, 0x8B)                                  # the arrows' colour: more of it as they arrive
        assert self.near(frames[0], ink) < self.near(frames[-1], ink)
