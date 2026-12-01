"""The Slides agent, its program started and spoken to in the standard's messages; the decks it makes are opened
again with python-pptx and looked at: what each slide says, that everything sits on the page, that a chart holds
the numbers it was given."""

import io
import zipfile

from PIL import Image
from pptx import Presentation
from pptx.util import Emu

from tests.harness import Chat, Records, probe, run

AGENT = "slides"
NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def invoke(agents, ex, name, inputs=None):
    return run(ex.invoke(agents[AGENT], f"slides_{name}", inputs or {}, chat_level=0))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found, kind="invalid"):
    result, status = found
    assert status == "error", result
    assert result["kind"] == kind, result
    return result["error"]


def opened(ex, result):
    return Presentation(io.BytesIO(ex.files[result["file"]]["content"]))


def picture(width=800, height=450, fmt="PNG") -> bytes:
    held = io.BytesIO()
    Image.new("RGB", (width, height), "#2563EB").save(held, fmt)
    return held.getvalue()


def texts(slide) -> list[str]:
    return [p.text for shape in slide.shapes if shape.has_text_frame for p in shape.text_frame.paragraphs if p.text]


def fills(slide) -> set[str]:
    return {str(shape.fill.fore_color.rgb) for shape in slide.shapes
            if shape.shape_type is not None and "AUTO_SHAPE" in str(shape.shape_type) and shape.fill.type == 1}


REVENUE = {"kind": "bar", "categories": ["Q1", "Q2", "Q3", "Q4"], "unit_prefix": "$", "unit_suffix": "k",
           "series": [{"name": "Hardware", "values": [420, 480, 455, 610]},
                      {"name": "Services", "values": [180, 240, 310, 390]}]}


def deck(image: str) -> dict:
    return {"title": "Qamar Robotics: the year in review", "subtitle": "What we shipped and where we go next",
            "author": "Layla Haddad", "date": "December 2026", "footer": "Qamar Robotics", "slides": [
                {"layout": "section", "title": "Where we stand"},
                {"layout": "numbers", "title": "A year in three numbers", "numbers": [
                    {"value": "$2.13M", "label": "Revenue"}, {"value": "48", "label": "Warehouses"},
                    {"value": "99.2%", "label": "Uptime"}]},
                {"layout": "bullets", "title": "What we shipped", "notes": "Dwell on route planning.",
                 "bullets": ["Atlas 9 in production", "A fleet dashboard", "Faster route planning"]},
                {"layout": "chart", "title": "Revenue grew every quarter", "chart": REVENUE,
                 "bullets": ["Services doubled"]},
                {"layout": "two_columns", "title": "What worked and what did not",
                 "left": {"heading": "Worked", "bullets": ["Selling the dashboard with the robot"]},
                 "right": {"heading": "Did not", "text": "Building our own battery pack."}},
                {"layout": "steps", "title": "How a site goes live", "steps": [
                    {"title": "Survey", "text": "One visit."}, {"title": "Install"}, {"title": "Train"}]},
                {"layout": "table", "title": "Plans", "columns": ["Plan", "Robots", "Price"],
                 "rows": [["Starter", "2", "$1,900"], ["Growth", "10", "$7,500"]]},
                {"layout": "quote", "quote": "We stopped thinking about the robots a week after they arrived.",
                 "by": "An operations director"},
                {"layout": "image", "title": "The warehouse flow", "image": image, "caption": "Order to delivery"},
                {"layout": "text", "title": "Why this matters", "text": "First paragraph.\nSecond paragraph."},
                {"layout": "closing", "title": "Thank you", "lines": ["layla@qamar.example"]}]}


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_it_reads_only_calls_nothing_and_reaches_no_host(self, agents):
        manifest = agents[AGENT].manifest
        assert manifest["network"] == {"hosts": []} and "resources" not in manifest
        assert all(f["level"] == 0 and not f.get("calls") for f in manifest["functions"])
        assert len(manifest["agent"]["instructions"]) <= 4000 and 3 <= len(manifest["agent"]["examples"]) <= 6


class TestMaking:
    def test_a_deck_holds_a_cover_and_every_slide_asked_for_each_with_its_title(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", deck(ex.file("flow.png", picture()))))
        assert made["filename"] == "qamar-robotics-the-year-in-review.pptx" and made["format"] == "pptx"
        assert made["slides"] == 12 and made["theme"] == "paper" and "warnings" not in made
        assert made["layouts"][:3] == ["section", "numbers", "bullets"]
        assert made["bytes"] == len(ex.files[made["file"]]["content"])
        slides = opened(ex, made)
        assert abs(Emu(slides.slide_width).inches / Emu(slides.slide_height).inches - 16 / 9) < 0.01
        titles = [slide.shapes.title.text_frame.text for slide in slides.slides]
        assert titles[0] == "Qamar Robotics: the year in review" and titles[1] == "Where we stand"
        assert titles[3] == "What we shipped" and titles[-1] == "Thank you" and all(titles)
        cover = texts(slides.slides[0])
        assert "What we shipped and where we go next" in cover and "Layla Haddad · December 2026" in cover
        assert slides.core_properties.title == "Qamar Robotics: the year in review"

    def test_each_layout_says_what_it_was_given(self, agents):
        ex = Chat(Records())
        slides = list(opened(ex, ok(invoke(agents, ex, "make", deck(ex.file("flow.png", picture()))))).slides)
        assert "01" in texts(slides[1])
        assert {"$2.13M", "48", "99.2%", "Revenue", "Uptime"} <= set(texts(slides[2]))
        said = texts(slides[3])
        assert [text for text in said if text in ("Atlas 9 in production", "A fleet dashboard", "Faster route planning")] \
            == ["Atlas 9 in production", "A fleet dashboard", "Faster route planning"]
        assert slides[3].notes_slide.notes_text_frame.text == "Dwell on route planning."
        assert not slides[2].has_notes_slide
        assert {"Worked", "Did not", "Building our own battery pack."} <= set(texts(slides[5]))
        assert {"1", "2", "3", "Survey", "One visit.", "Train"} <= set(texts(slides[6]))
        table = next(shape.table for shape in slides[7].shapes if shape.has_table)
        assert [[cell.text for cell in row.cells] for row in table.rows] == [
            ["Plan", "Robots", "Price"], ["Starter", "2", "$1,900"], ["Growth", "10", "$7,500"]]
        assert "An operations director" in texts(slides[8])
        assert any("PICTURE" in str(shape.shape_type) for shape in slides[9].shapes)
        assert "Order to delivery" in texts(slides[9])
        assert {"First paragraph.", "Second paragraph."} <= set(texts(slides[10]))
        assert "layla@qamar.example" in texts(slides[11])
        assert all("Qamar Robotics" in texts(slide) for slide in slides[2:8])       # the footer
        assert all(str(number) in texts(slide) for number, slide in enumerate(slides[2:8], 3))   # the page numbers

    def test_a_chart_is_a_real_chart_holding_the_numbers(self, agents):
        ex = Chat(Records())
        lying = {"kind": "horizontal_bar", "categories": ["Email", "Meetings", "Planning"], "unit_suffix": " h",
                 "series": [{"name": "Hours", "values": [14.5, 9, 3]}]}
        share = {"kind": "donut", "categories": ["A", "B"], "series": [{"values": [3, 1]}]}
        slides = list(opened(ex, ok(invoke(agents, ex, "make", {"title": "Charts", "slides": [
            {"layout": "chart", "title": "Bars", "chart": REVENUE},
            {"layout": "chart", "title": "Lying", "chart": lying},
            {"layout": "chart", "title": "Shares", "chart": share}]}))).slides)
        charts = [next(shape.chart for shape in slide.shapes if shape.has_chart) for slide in slides[1:]]
        plot = charts[0].plots[0]
        assert list(plot.categories) == ["Q1", "Q2", "Q3", "Q4"]
        assert [(series.name, list(series.values)) for series in plot.series] == [
            ("Hardware", [420, 480, 455, 610]), ("Services", [180, 240, 310, 390])]
        assert charts[0].value_axis.tick_labels.number_format == '"$"General"k"' and charts[0].has_legend
        assert plot.data_labels.number_format == '"$"#,##0"k"'
        # Lying bars are drawn from the bottom up, so the first category is given last to stand at the top.
        assert list(charts[1].plots[0].categories) == ["Planning", "Meetings", "Email"]
        assert list(charts[1].plots[0].series[0].values) == [3, 9, 14.5] and not charts[1].has_legend
        assert charts[1].plots[0].data_labels.number_format == '#,##0.0" h"'
        assert "doughnutChart" in charts[2]._chartSpace.xml and 'showPercent val="1"' in charts[2]._chartSpace.xml

    def test_everything_sits_on_the_page_in_every_theme(self, agents):
        ex = Chat(Records())
        image = ex.file("tall.jpg", picture(600, 1400, "JPEG"))
        grounds = {"paper": "FFFFFF", "midnight": "0B1220", "forest": "FBFAF5", "sunset": "FFFBF7",
                   "royal": "FFFFFF", "mono": "FFFFFF"}
        for theme, ground in grounds.items():
            slides = opened(ex, ok(invoke(agents, ex, "make", {**deck(image), "theme": theme})))
            for number, slide in enumerate(slides.slides, 1):
                for shape in slide.shapes:
                    if shape == slide.shapes.title and number == 9:
                        continue                  # the quote's title is kept off the page, for the outline alone
                    assert shape.left >= 0 and shape.top >= 0, (theme, number, shape.name)
                    assert shape.left + shape.width <= slides.slide_width + 10, (theme, number, shape.name)
                    assert shape.top + shape.height <= slides.slide_height + 10, (theme, number, shape.name)
            assert str(list(slides.slides)[3].background.fill.fore_color.rgb) == ground

    def test_an_accent_of_ones_own_colours_the_deck(self, agents):
        ex = Chat(Records())
        asked = {"title": "Brand", "accent": "#0f766e", "slides": [{"layout": "bullets", "title": "One", "bullets": ["a"]},
                                                                   {"layout": "chart", "title": "Two", "chart": REVENUE}]}
        slides = list(opened(ex, ok(invoke(agents, ex, "make", asked))).slides)
        assert "0F766E" in fills(slides[0]) and "0F766E" in fills(slides[1])
        first = next(shape.chart for shape in slides[2].shapes if shape.has_chart).plots[0].series[0]
        assert str(first.format.fill.fore_color.rgb) == "0F766E"

    def test_right_to_left_text_is_set_right_to_left(self, agents):
        ex = Chat(Records())
        slides = list(opened(ex, ok(invoke(agents, ex, "make", {"title": "Mixed", "slides": [
            {"layout": "bullets", "title": "Two scripts", "bullets": ["روبوتات المستودعات تعمل ليلا", "In English"]}]}))).slides)
        marks = {p.text: p._p.find(f"{NS}pPr").get("rtl") for shape in slides[1].shapes if shape.has_text_frame
                 for p in shape.text_frame.paragraphs}
        assert marks["روبوتات المستودعات تعمل ليلا"] == "1" and marks["In English"] is None

    def test_a_deck_without_charts_is_the_same_bytes_every_time(self, agents):
        ex = Chat(Records())
        asked = {"title": "Twice", "slides": [{"layout": "bullets", "title": "One", "bullets": ["a", "b"]},
                                              {"layout": "quote", "quote": "Again."}]}
        one, two = ok(invoke(agents, ex, "make", asked)), ok(invoke(agents, ex, "make", asked))
        assert ex.files[one["file"]]["content"] == ex.files[two["file"]]["content"]

    def test_too_much_text_is_made_to_fit_and_the_slide_is_named(self, agents):
        ex = Chat(Records())
        long = "A long line of text, longer than a slide holds comfortably, used to see how the layout sizes it"
        made = ok(invoke(agents, ex, "make", {"title": "Wordy", "slides": [
            {"layout": "bullets", "title": "Fine", "bullets": ["Short", "Also short"]},
            {"layout": "bullets", "title": "Too much", "bullets": [long + " " + long] * 8},
            {"layout": "table", "title": "Tall", "columns": ["Name", "Value"],
             "rows": [[f"Row {i}", str(i * 1000)] for i in range(10)]}]}))
        assert len(made["warnings"]) == 1 and made["warnings"][0].startswith("Slide 3:")     # the cover is slide 1
        slides = list(opened(ex, made).slides)
        table = next(shape for shape in slides[3].shapes if shape.has_table)
        assert table.top + table.height <= opened(ex, made).slide_height

    def test_a_slide_missing_what_its_layout_needs_is_refused_by_name(self, agents):
        ex = Chat(Records())

        def refused(slide, kind="invalid"):
            return failed(invoke(agents, ex, "make", {"title": "T", "slides": [
                {"layout": "bullets", "title": "Fine", "bullets": ["a"]}, slide]}), kind)

        assert refused({"layout": "bullets", "title": "No bullets"}).startswith("Slide 2 (bullets): needs bullets")
        assert "every slide needs a title" in refused({"layout": "bullets", "bullets": ["a"]})
        assert "right column needs" in refused({"layout": "two_columns", "title": "x", "left": {"text": "a"}})
        assert "one to four numbers" in refused({"layout": "numbers", "title": "x", "numbers": []})
        assert "two to five steps" in refused({"layout": "steps", "title": "x", "steps": [{"title": "only"}]})
        assert "row 2 has 1 cells and there are 2 columns" in refused({
            "layout": "table", "title": "x", "columns": ["a", "b"], "rows": [["1", "2"], ["3"]]})
        assert "series 1 has 2 values and there are 3 categories" in refused({
            "layout": "chart", "title": "x", "chart": {"categories": ["a", "b", "c"], "series": [{"values": [1, 2]}]}})
        assert "not negative" in refused({"layout": "chart", "title": "x", "chart": {
            "kind": "pie", "categories": ["a", "b"], "series": [{"values": [1, -2]}]}})
        assert "Slide 2" in refused({"layout": "image", "title": "x", "image": "chatfile_99"}, "not_found")
        assert "not a picture" in refused({"layout": "image", "title": "x", "image": ex.file("notes.txt", "hello")})
        assert [name for name in ex.files.values() if name["name"].endswith(".pptx")] == []


class TestReading:
    def test_a_deck_is_read_back_as_its_titles_text_and_notes(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", deck(ex.file("flow.png", picture()))))
        read = ok(invoke(agents, ex, "read", {"file": made["file"]}))
        assert read["count"] == 12 and read["shape"] == "16:9" and read["bytes"] == made["bytes"]
        assert read["filename"].endswith(".pptx") and "truncated" not in read
        by_number = {slide["slide"]: slide for slide in read["slides"]}
        assert by_number[1]["title"] == "Qamar Robotics: the year in review"
        assert "Atlas 9 in production" in by_number[4]["text"] and by_number[4]["notes"] == "Dwell on route planning."
        assert by_number[5]["charts"] == 1
        assert "Chart series Hardware: Q1 420, Q2 480, Q3 455, Q4 610" in by_number[5]["text"]
        assert by_number[8]["tables"] == 1 and "Starter | 2 | $1,900" in by_number[8]["text"]
        assert by_number[10]["pictures"] == 1 and "notes" not in by_number[2]

    def test_what_is_not_a_deck_is_refused_in_words(self, agents):
        ex = Chat(Records())
        assert "not a PowerPoint deck" in failed(invoke(agents, ex, "read", {"file": ex.file("a.pptx", picture())}))
        held = io.BytesIO()
        with zipfile.ZipFile(held, "w") as other:
            other.writestr("[Content_Types].xml", "<Types/>")
            other.writestr("word/document.xml", "<w/>")
        assert "not a PowerPoint deck" in failed(invoke(agents, ex, "read", {"file": ex.file("a.docx", held.getvalue())}))
        failed(invoke(agents, ex, "read", {"file": "chatfile_404"}), "not_found")
