"""The QR agent, its program started and spoken to in the standard's messages. Every code it makes is read back
with ZXing, the reader behind many phone scanners, and must say exactly what was put in."""

import io
import itertools
import re

import pytest
from PIL import Image

from tests.harness import Chat, Records, probe, run

zxingcpp = pytest.importorskip("zxingcpp", reason="reading the codes back needs zxing-cpp")
np = pytest.importorskip("numpy")

AGENT = "qr"
LINK = "https://thirdwave.example/menu?table=12"


def invoke(agents, ex, name, inputs=None):
    return run(ex.invoke(agents[AGENT], f"qr_{name}", inputs or {}, chat_level=0))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found, kind="invalid"):
    result, status = found
    assert status == "error", result
    assert result["kind"] == kind, result
    return result["error"]


def seen(ex, result) -> Image.Image:
    return Image.open(io.BytesIO(ex.files[result["file"]]["content"]))


def scanned(ex, result) -> str:
    """What a scanner reads from the picture, shown on white as a phone's camera would meet it."""
    picture = seen(ex, result).convert("RGBA")
    page = Image.new("RGBA", picture.size, "white")
    page.alpha_composite(picture)
    found = zxingcpp.read_barcodes(np.array(page.convert("L")))
    assert len(found) == 1, f"{len(found)} codes found"
    return found[0].text


def logo() -> bytes:
    held = io.BytesIO()
    Image.new("RGBA", (300, 200), "#E4572E").save(held, "PNG")
    return held.getvalue()


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_it_reads_only_calls_nothing_and_reaches_no_host(self, agents):
        manifest = agents[AGENT].manifest
        assert manifest["network"] == {"hosts": []} and "resources" not in manifest
        assert all(f["level"] == 0 and not f.get("calls") for f in manifest["functions"])
        assert len(manifest["agent"]["instructions"]) <= 4000 and 3 <= len(manifest["agent"]["examples"]) <= 6


class TestWhatACodeSays:
    def test_a_link_scans_to_exactly_the_link(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", {"text": LINK, "name": "Menu"}))
        assert made["filename"] == "menu-qr.png" and (made["width"], made["height"]) == (1024, 1024)
        assert made["kind"] == "text" and made["style"] == "classic" and made["holds"] == len(LINK)
        assert made["modules"] in (25, 29, 33) and made["error_correction"] in "MQH" and "note" not in made
        assert scanned(ex, made) == LINK
        picture = seen(ex, made)
        assert picture.mode == "RGB" and picture.getpixel((5, 5)) == (255, 255, 255)
        assert made["bytes"] == len(ex.files[made["file"]]["content"])

    def test_the_same_request_gives_the_same_bytes(self, agents):
        ex = Chat(Records())
        asked = {"text": LINK, "style": "rounded", "color": "#1E3A8A", "color2": "#7C3AED", "caption": "Scan me"}
        one, two = ok(invoke(agents, ex, "make", asked)), ok(invoke(agents, ex, "make", asked))
        assert ex.files[one["file"]]["content"] == ex.files[two["file"]]["content"]

    def test_a_wifi_code_keeps_the_marks_in_a_name_and_a_password(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "wifi", {"ssid": "Qamar Guest; 5G", "password": 'moon:light,"2026"'}))
        assert scanned(ex, made) == 'WIFI:T:WPA;S:Qamar Guest\\; 5G;P:moon\\:light\\,\\"2026\\";;'
        assert made["kind"] == "wifi" and made["filename"] == "qamar-guest-5g-qr.png"
        assert "password" in made["note"]
        open_one = ok(invoke(agents, ex, "wifi", {"ssid": "Cafe", "hidden": True}))
        assert scanned(ex, open_one) == "WIFI:T:nopass;S:Cafe;H:true;;" and "note" not in open_one
        assert "8 to 63" in failed(invoke(agents, ex, "wifi", {"ssid": "Home", "password": "short"}))
        assert "needs its password" in failed(invoke(agents, ex, "wifi", {"ssid": "Home", "security": "WPA"}))

    def test_a_contact_code_is_a_card_a_phone_offers_to_save(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "contact", {"name": "Layla  Haddad", "organization": "Qamar Robotics, LLC",
                                                 "title": "CEO", "phone": "+1 202 555 0143",
                                                 "email": "layla@qamar.example", "address": "12 Harbour Road; Portside"}))
        assert scanned(ex, made).split("\n") == [
            "BEGIN:VCARD", "VERSION:3.0", "N:Haddad;Layla", "FN:Layla Haddad", "ORG:Qamar Robotics\\, LLC",
            "TITLE:CEO", "TEL;TYPE=CELL:+1 202 555 0143", "EMAIL:layla@qamar.example",
            "ADR:;;12 Harbour Road\\; Portside;;;;", "END:VCARD"]
        assert made["filename"] == "layla-haddad-qr.png"
        assert "besides the name" in failed(invoke(agents, ex, "contact", {"name": "Layla"}))

    def test_an_email_code_opens_a_draft_and_an_event_code_a_calendar_entry(self, agents):
        ex = Chat(Records())
        mail = ok(invoke(agents, ex, "email", {"to": "hello@qamar.example", "subject": "Table for two?",
                                               "body": "Hi & hello"}))
        assert scanned(ex, mail) == "mailto:hello@qamar.example?subject=Table%20for%20two%3F&body=Hi%20%26%20hello"
        assert "the address" in failed(invoke(agents, ex, "email", {"to": "not an address"}))
        party = ok(invoke(agents, ex, "event", {"title": "Launch night", "start": "2026-12-05T18:00",
                                                "end": "2026-12-05T21:00", "location": "Head office, level 2"}))
        assert scanned(ex, party).split("\n") == [
            "BEGIN:VEVENT", "SUMMARY:Launch night", "DTSTART:20261205T180000", "DTEND:20261205T210000",
            "LOCATION:Head office\\, level 2", "END:VEVENT"]
        day = ok(invoke(agents, ex, "event", {"title": "National Day", "start": "2026-12-02"}))
        assert "DTSTART;VALUE=DATE:20261202" in scanned(ex, day)
        assert "is not" in failed(invoke(agents, ex, "event", {"title": "x", "start": "next Friday"}))
        assert "not before" in failed(invoke(agents, ex, "event", {"title": "x", "start": "2026-12-05T18:00",
                                                                  "end": "2026-12-05T17:00"}))

    def test_arabic_and_other_scripts_are_held_as_written(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", {"text": "مرحبا بكم في قمر", "caption": "امسح الرمز", "style": "dots"}))
        assert scanned(ex, made) == "مرحبا بكم في قمر" and made["height"] > made["width"]


class TestHowACodeLooks:
    def test_every_style_colour_logo_and_frame_still_scans_at_every_size(self, agents):
        ex = Chat(Records())
        mark = ex.file("mark.png", logo())
        looks = [{}, {"color": "#1E3A8A", "color2": "#7C3AED", "logo": mark, "caption": "Scan me", "frame": True},
                 {"color": "#14342B", "background": "#FBFAF5", "caption": "Join our Wi-Fi"},
                 {"background": "transparent", "frame": True}]
        for style, look, size in itertools.product(("classic", "rounded", "dots"), looks, (256, 640, 2048)):
            made = ok(invoke(agents, ex, "make", {"text": LINK, "style": style, "size": size, **look}))
            assert scanned(ex, made) == LINK, (style, look, size)
            assert made["width"] == size and made["style"] == style
            if "logo" in look:
                assert made["error_correction"] == "H"
                middle = seen(ex, made).convert("RGB").getpixel((size // 2, size // 2))
                assert max(abs(a - b) for a, b in zip(middle, (0xE4, 0x57, 0x2E))) <= 3      # the logo itself

    def test_a_colour_a_blend_and_a_clear_ground_are_what_was_asked(self, agents):
        ex = Chat(Records())
        plain = seen(ex, ok(invoke(agents, ex, "make", {"text": LINK, "color": "#14342B", "background": "#FBFAF5"})))
        assert {colour for _, colour in plain.getcolors(1 << 24)} == {(0x14, 0x34, 0x2B), (0xFB, 0xFA, 0xF5)}
        blended = seen(ex, ok(invoke(agents, ex, "make", {"text": LINK, "color": "#1E3A8A", "color2": "#7C3AED",
                                                          "style": "classic"}))).convert("RGB")
        darks = [colour for _, colour in blended.getcolors(1 << 24) if sum(colour) < 600]
        assert (0x1E, 0x3A, 0x8A) in darks and (0x7C, 0x3A, 0xED) in darks and len(darks) > 20
        clear = seen(ex, ok(invoke(agents, ex, "make", {"text": LINK, "background": "transparent"})))
        assert clear.mode == "RGBA" and clear.getpixel((3, 3))[3] == 0

    def test_as_svg_it_is_shapes_that_scan_once_painted(self, agents):
        ex = Chat(Records())
        made = ok(invoke(agents, ex, "make", {"text": LINK, "format": "svg", "style": "rounded", "caption": "A & B",
                                              "frame": True, "color": "#1E3A8A", "color2": "#7C3AED"}))
        svg = ex.files[made["file"]]["content"].decode("utf-8")
        assert made["filename"] == "code-qr.svg" and svg.startswith("<svg ") and "A &amp; B" in svg
        assert "linearGradient" in svg and "<image" not in svg and "font" in made["note"]
        assert len(re.findall(r"<rect [^>]*stroke-width", svg)) == 4          # three eyes and the frame
        mark = ex.file("mark.png", logo())
        assert "SVG holds shapes only" in failed(invoke(agents, ex, "make", {"text": LINK, "format": "svg",
                                                                            "logo": mark}))

    def test_what_would_not_scan_or_fit_is_refused_in_words(self, agents):
        ex = Chat(Records())
        assert "too little contrast" in failed(invoke(agents, ex, "make", {"text": LINK, "color": "#9CA3AF"}))
        assert "darker than its background" in failed(invoke(agents, ex, "make", {
            "text": LINK, "color": "#FFFFFF", "background": "#000000"}))
        assert "more than a QR code holds" in failed(invoke(agents, ex, "make", {"text": "x" * 2000,
                                                                                "logo": ex.file("m.png", logo())}))
        assert "not a picture" in failed(invoke(agents, ex, "make", {"text": LINK, "logo": ex.file("n.txt", "hi")}))
        failed(invoke(agents, ex, "make", {"text": LINK, "logo": "chatfile_404"}), "not_found")
        assert "fonts cannot draw" in failed(invoke(agents, ex, "make", {"text": LINK, "caption": "スキャン"}))
        dense = ok(invoke(agents, ex, "make", {"text": "word " * 150}))
        assert "dense code" in dense["note"] and scanned(ex, dense) == ("word " * 150).strip()
        assert [entry for entry in ex.files.values() if entry["name"].endswith("-qr.png")][-1] is not None
