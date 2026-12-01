"""The Images agent, its program started and spoken to in the standard's messages, its providers loopback stand-ins
(tests/image_stubs.py) that answer with real pictures and refuse what the real services refuse.

The harness holds each call the program makes to what its function declared in ``calls``, and the way out to the
hosts the manifest declares: a provider reached under a name the manifest does not list fails its test.
"""

import io
import json

import pytest
from PIL import Image

from tests.harness import Chat, ChatSinks, Records, probe, run
from tests.image_stubs import KEY, FluxStub, FreeStub, GeminiStub, OpenAIStub, picture

AGENT = "images"


@pytest.fixture
def openai():
    stub = OpenAIStub().start()
    yield stub
    stub.stop()


@pytest.fixture
def google():
    stub = GeminiStub().start()
    yield stub
    stub.stop()


@pytest.fixture
def flux():
    stub = FluxStub().start()
    yield stub
    stub.stop()


@pytest.fixture
def free(monkeypatch):
    stub = FreeStub().start()
    # Where the keyless stand-in is: read by the agent's program, which starts at a test's first call.
    monkeypatch.setenv("IMAGES_TEST_BASES", json.dumps({"free": stub.base}))
    yield stub
    stub.stop()


def chat(sinks=None, **stubs):
    """A chat whose person keeps a key for each stub named: chat(openai=openai, flux=flux)."""
    return Chat(Records(secrets={name: stub.secret() for name, stub in stubs.items()}), sinks)


def invoke(agents, ex, name, inputs=None, chat_level=1):
    return run(ex.invoke(agents[AGENT], f"image_{name}", inputs or {}, chat_level=chat_level))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found):
    result, status = found
    assert status == "error", result
    return result


def seen(ex, image) -> Image.Image:
    """A picture a call handed to the chat, opened."""
    return Image.open(io.BytesIO(ex.files[image["file"]]["content"]))


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_levels_and_hosts(self, agents):
        manifest = agents[AGENT].manifest
        levels = {f["id"]: f["level"] for f in manifest["functions"]}
        assert levels == {"image_status": 0, "image_inspect": 0, "image_convert": 0, "image_connect": 1,
                          "image_generate": 1, "image_edit": 1}
        assert manifest["network"]["hosts"] == ["image.pollinations.ai", "api.openai.com",
                                                "generativelanguage.googleapis.com", "api.bfl.ai", "*.bfl.ai"]

    def test_no_function_asks_a_model_and_the_local_ones_call_nothing(self, agents):
        functions = {f["id"]: f for f in agents[AGENT].manifest["functions"]}
        assert not any("model" in (f.get("calls") or []) for f in functions.values())
        assert not functions["image_inspect"].get("calls") and not functions["image_convert"].get("calls")

    def test_every_key_is_a_secret_value_and_no_schema_points_elsewhere(self, agents):
        manifest = agents[AGENT].manifest
        for secret in manifest["resources"]["secrets"]:
            fields = {f["name"]: f for f in secret["fields"]}
            assert fields["api_key"]["type"] == "secret" and fields["api_key"]["storage"] == "values"
        assert "$ref" not in json.dumps(manifest)


class TestKeys:
    def test_status_with_no_key_makes_with_the_free_service_and_changes_nothing(self, agents):
        status = ok(invoke(agents, chat(), "status", chat_level=0))
        assert [(p["provider"], p["key_kept"]) for p in status["providers"]] == [
            ("google", False), ("openai", False), ("flux", False), ("free", False)]
        ready = {f["function"]: (f["ready"], f["with"]) for f in status["functions"]}
        assert ready["image_generate"] == (True, ["free"]) and ready["image_edit"] == (False, [])
        assert ready["image_inspect"] == (True, ["own"])

    def test_status_names_the_keys_kept_without_reading_one(self, agents, openai, flux):
        status = ok(invoke(agents, chat(openai=openai, flux=flux), "status", chat_level=0))
        ready = {f["function"]: f["with"] for f in status["functions"]}
        assert ready["image_generate"] == ["openai", "flux", "free"] and ready["image_edit"] == ["openai", "flux"]
        assert openai.requests == [] and flux.requests == []

    def test_connect_puts_the_form_before_the_person_and_never_sees_a_key_in_the_chat(self, agents, google):
        asked = []

        def form(resource, what):
            asked.append((resource, what["fields"]))
            return google.secret()

        ex = Chat(Records(), ChatSinks(form=form))
        added = ok(invoke(agents, ex, "connect", {"provider": "google"}))
        assert added == {"provider": "google", "key_kept": True, "added": True} and asked == [("google", ["api_key"])]
        again = ok(invoke(agents, ex, "connect", {"provider": "google"}))
        assert again["added"] is False and "kept already" in again["note"] and len(asked) == 1

    def test_connect_declined_says_so(self, agents):
        ex = Chat(Records(), ChatSinks(form=lambda resource, what: None))
        declined = ok(invoke(agents, ex, "connect", {"provider": "flux"}))
        assert declined["added"] is False and declined["key_kept"] is False and "No FLUX key" in declined["note"]


class TestMakingWithoutAKey:
    def test_the_free_service_makes_one_picture_in_the_format_asked(self, agents, free):
        ex = chat()
        made = ok(invoke(agents, ex, "generate", {"prompt": "A lighthouse on a rocky coast at dawn, in watercolour",
                                                  "shape": "wide", "seed": 7}))
        assert made["provider"] == "free" and made["model"] == "flux" and made["seed"] == 7 and made["count"] == 1
        image = made["images"][0]
        assert image["filename"] == "a-lighthouse-on-a-rocky-coast.png" and image["format"] == "png"
        # The service answered JPEG; the person asked for PNG, and gets a real one.
        assert seen(ex, image).format == "PNG" and (image["width"], image["height"]) == (170, 96)
        sent = free.requests[0]
        assert sent["path"] == "/prompt/A%20lighthouse%20on%20a%20rocky%20coast%20at%20dawn%2C%20in%20watercolour"
        assert sent["query"] == {"width": "1360", "height": "768", "seed": "7", "model": "flux", "nologo": "true"}
        assert sent["key"] == "" and len(free.requests) == 1

    def test_with_no_seed_given_one_is_chosen_and_returned(self, agents, free):
        made = ok(invoke(agents, chat(), "generate", {"prompt": "A red kite", "quality": "draft"}))
        assert 1 <= made["seed"] <= 2147483647 and str(made["seed"]) == free.requests[0]["query"]["seed"]
        assert made["model"] == "turbo"

    def test_more_than_one_is_one_and_the_note_says_why(self, agents, free):
        made = ok(invoke(agents, chat(), "generate", {"prompt": "A red kite", "count": 3, "provider": "free"}))
        assert made["count"] == 1 and "one picture to a request" in made["note"] and len(free.requests) == 1

    def test_busy_is_said_once_and_not_hammered(self, agents, free):
        free.exhausted = 5
        busy = failed(invoke(agents, chat(), "generate", {"prompt": "A red kite"}))
        # An error carries its kind and its words: those passed over are in the words.
        assert busy["kind"] == "rate" and len(free.requests) == 1 and '"provider": "free"' in busy["error"]

    def test_an_answer_that_is_not_a_picture_is_not_handed_over(self, agents, free):
        free.silent = True
        ex = chat()
        wrong = failed(invoke(agents, ex, "generate", {"prompt": "A red kite"}))
        assert wrong["kind"] == "http" and "not a picture" in wrong["error"] and ex.files == {}

    def test_a_prompt_too_long_for_an_address_is_refused_before_it_is_sent(self, agents, free):
        long = failed(invoke(agents, chat(), "generate", {"prompt": "kite " * 400}))
        assert long["kind"] == "invalid" and "1500 characters" in long["error"] and free.requests == []

    def test_a_model_without_its_provider_and_transparent_jpeg_are_refused(self, agents, free):
        assert failed(invoke(agents, chat(), "generate", {"prompt": "x", "model": "flux-2-pro"}))["kind"] == "invalid"
        assert failed(invoke(agents, chat(), "generate", {"prompt": "x", "transparent": True,
                                                         "format": "jpeg"}))["kind"] == "invalid"
        assert free.requests == []


class TestOpenAI:
    def test_what_is_sent_and_what_comes_back(self, agents, openai):
        ex = chat(openai=openai)
        made = ok(invoke(agents, ex, "generate", {"prompt": "A flat illustration of people around a table",
                                                  "provider": "openai", "shape": "landscape", "quality": "high",
                                                  "count": 2, "format": "webp"}))
        assert openai.sent("/images/generations") == [{
            "model": "gpt-image-2", "prompt": "A flat illustration of people around a table", "n": 2,
            "size": "1536x1024", "quality": "high", "output_format": "webp"}]
        assert openai.requests[0]["key"] == KEY
        assert made["provider"] == "openai" and made["model"] == "gpt-image-2" and made["count"] == 2
        assert [i["filename"] for i in made["images"]] == ["a-flat-illustration-of-people-around-1.webp",
                                                           "a-flat-illustration-of-people-around-2.webp"]
        assert all(seen(ex, i).format == "WEBP" and (i["width"], i["height"]) == (192, 128) for i in made["images"])
        assert "seed" not in made and "note" not in made

    def test_wide_is_its_own_size_on_a_model_that_takes_any_and_the_nearest_on_one_that_does_not(self, agents, openai):
        ex = chat(openai=openai)
        ok(invoke(agents, ex, "generate", {"prompt": "A banner", "provider": "openai", "shape": "wide"}))
        fell = ok(invoke(agents, ex, "generate", {"prompt": "A banner", "provider": "openai", "shape": "wide",
                                                  "model": "gpt-image-2.6-flare"}))
        sizes = [body["size"] for body in openai.sent("/images/generations")]
        assert sizes == ["1536x864", "1536x1024"] and "landscape was made in place of wide" in fell["note"]
        assert fell["model"] == "gpt-image-2.6-flare"

    def test_the_model_kept_with_the_key_is_used_and_a_seed_is_said_to_do_nothing(self, agents, openai):
        ex = Chat(Records(secrets={"openai": openai.secret(model="gpt-image-2.5-flare")}))
        made = ok(invoke(agents, ex, "generate", {"prompt": "A logo, transparent", "provider": "openai",
                                                  "transparent": True, "seed": 5, "quality": "draft"}))
        body = openai.sent("/images/generations")[0]
        assert body["model"] == "gpt-image-2.5-flare" and body["background"] == "transparent"
        assert body["quality"] == "low" and "seed" not in body
        assert "takes no seed" in made["note"] and seen(ex, made["images"][0]).mode == "RGBA"

    def test_a_refusal_by_its_content_rules_is_not_put_to_another_provider(self, agents, openai, flux, free):
        openai.refuse_content = True
        refused = failed(invoke(agents, chat(openai=openai, flux=flux), "generate", {"prompt": "Something refused"}))
        assert refused["kind"] == "refused" and "content rules" in refused["error"]
        assert '"provider": "openai"' in refused["error"] and flux.requests == [] and free.requests == []

    def test_a_model_it_does_not_have_is_said_plainly(self, agents, openai):
        missing = failed(invoke(agents, chat(openai=openai), "generate", {
            "prompt": "x", "provider": "openai", "model": "gpt-image-9"}))
        assert missing["kind"] == "not_found" and "gpt-image-9" in missing["error"]

    def test_asked_for_by_name_with_no_key_kept(self, agents, free):
        none = failed(invoke(agents, chat(), "generate", {"prompt": "x", "provider": "openai"}))
        assert none["kind"] == "auth" and "needs an API key for OpenAI" in none["error"]
        assert "image_connect" in none["error"]
        assert free.requests == []


class TestGoogle:
    def test_what_is_sent_one_picture_to_a_request_and_the_thinking_picture_is_skipped(self, agents, google):
        ex = chat(google=google)
        made = ok(invoke(agents, ex, "generate", {"prompt": "A tall poster of a mountain", "provider": "google",
                                                  "shape": "tall", "quality": "high", "count": 2}))
        sent = google.sent("/models/gemini-3.1-flash-image:generateContent")
        assert sent == [{"contents": [{"parts": [{"text": "A tall poster of a mountain"}]}],
                         "generationConfig": {"responseModalities": ["Image"], "responseFormat": {
                             "image": {"aspectRatio": "9:16", "imageSize": "2K"}}}}] * 2
        assert google.requests[0]["key"] == KEY and made["count"] == 2 and made["model"] == "gemini-3.1-flash-image"
        # 72x128 doubled for 2K: the picture it thought with was 8x8, and is not the answer.
        assert all((i["width"], i["height"]) == (144, 256) for i in made["images"])

    def test_draft_uses_the_lite_model_which_takes_no_size(self, agents, google):
        made = ok(invoke(agents, chat(google=google), "generate", {"prompt": "A kite", "provider": "google",
                                                                   "quality": "draft"}))
        body = google.sent("/models/gemini-3.1-flash-lite-image:generateContent")[0]
        assert body["generationConfig"]["responseFormat"] == {"image": {"aspectRatio": "1:1"}}
        assert made["model"] == "gemini-3.1-flash-lite-image"

    def test_a_refusal_and_an_answer_in_words_alone(self, agents, google):
        google.refuse_content = True
        refused = failed(invoke(agents, chat(google=google), "generate", {"prompt": "x", "provider": "google"}))
        assert refused["kind"] == "refused" and "IMAGE_SAFETY" in refused["error"]
        google.refuse_content, google.silent = False, True
        words = failed(invoke(agents, chat(google=google), "generate", {"prompt": "x", "provider": "google"}))
        assert words["kind"] == "http" and "describe that scene" in words["error"]

    def test_a_key_it_refuses_is_an_auth_failure_and_the_next_provider_is_asked(self, agents, google, openai):
        ex = Chat(Records(secrets={"google": google.secret(api_key="wrong"), "openai": openai.secret()}))
        made = ok(invoke(agents, ex, "generate", {"prompt": "A kite"}))
        assert made["provider"] == "openai"
        assert [(t["provider"], t["kind"]) for t in made["tried"]] == [("google", "auth")]


class TestFlux:
    def test_a_picture_is_asked_for_waited_for_and_fetched_from_its_own_address(self, agents, flux):
        ex = chat(flux=flux)
        made = ok(invoke(agents, ex, "generate", {"prompt": "A portrait of a fox in oils", "provider": "flux",
                                                  "shape": "portrait", "seed": 11, "format": "jpeg"}))
        assert flux.sent("/flux-2-pro") == [{"prompt": "A portrait of a fox in oils", "width": 832, "height": 1248,
                                             "output_format": "jpeg", "seed": 11}]
        asked = [r for r in flux.requests if r["path"] == "/v1/get_result"]
        fetched = [r for r in flux.requests if r["path"].startswith("/sample/")]
        assert len(asked) == 2 and all(r["key"] == KEY for r in asked)
        assert len(fetched) == 1 and fetched[0]["key"] == ""          # the picture's address takes no key
        assert made["seed"] == 11 and made["model"] == "flux-2-pro"
        assert made["images"][0]["format"] == "jpeg" and made["images"][0]["filename"].endswith(".jpg")
        assert (made["images"][0]["width"], made["images"][0]["height"]) == (104, 156)

    def test_draft_uses_the_small_model_and_each_of_several_has_its_own_seed(self, agents, flux):
        flux.pending = 0
        made = ok(invoke(agents, chat(flux=flux), "generate", {"prompt": "A kite", "provider": "flux",
                                                               "quality": "draft", "count": 2, "seed": 3}))
        assert [body["seed"] for body in flux.sent("/flux-2-klein-9b")] == [3, 4] and made["count"] == 2

    def test_moderated_is_a_refusal_and_out_of_credits_passes_to_the_next(self, agents, flux, free):
        flux.refuse_content = True
        refused = failed(invoke(agents, chat(flux=flux), "generate", {"prompt": "x", "provider": "flux"}))
        assert refused["kind"] == "refused" and "Content Moderated" in refused["error"]
        flux.refuse_content, flux.failing, flux.out_of_credits = False, "", True
        made = ok(invoke(agents, chat(flux=flux), "generate", {"prompt": "A kite"}))
        assert made["provider"] == "free" and [(t["provider"], t["kind"]) for t in made["tried"]] == [
            ("flux", "quota")]

    def test_a_wrong_key_is_an_auth_failure(self, agents, flux):
        ex = Chat(Records(secrets={"flux": flux.secret(api_key="wrong")}))
        wrong = failed(invoke(agents, ex, "generate", {"prompt": "x", "provider": "flux"}))
        assert wrong["kind"] == "auth" and "FLUX" in wrong["error"]


class TestTheOrder:
    def test_auto_asks_the_keyed_providers_in_turn_and_never_the_free_one_when_one_answers(
            self, agents, google, openai, flux, free):
        made = ok(invoke(agents, chat(google=google, openai=openai, flux=flux), "generate", {"prompt": "A kite"}))
        assert made["provider"] == "google" and "tried" not in made
        assert openai.requests == [] and flux.requests == [] and free.requests == []

    def test_a_busy_provider_is_passed_over_and_the_result_says_so(self, agents, google, openai):
        google.exhausted = 10
        made = ok(invoke(agents, chat(google=google, openai=openai), "generate", {"prompt": "A kite"}))
        assert made["provider"] == "openai" and made["tried"][0]["provider"] == "google"
        assert made["tried"][0]["kind"] == "rate"


class TestChanging:
    def test_it_needs_a_key(self, agents, free):
        ex = chat()
        room = ex.file("room.png", picture(400, 300))
        none = failed(invoke(agents, ex, "edit", {"prompt": "Make the walls green", "images": [room]}))
        assert none["kind"] == "auth" and "an API key for Google, OpenAI or FLUX" in none["error"]
        assert free.requests == []

    def test_openai_is_sent_the_picture_as_a_data_address(self, agents, openai):
        ex = chat(openai=openai)
        room = ex.file("room.jpg", picture(400, 300, "jpeg", exif=True))
        made = ok(invoke(agents, ex, "edit", {"prompt": "Make the walls light green", "images": [room],
                                              "provider": "openai"}))
        body = openai.sent("/images/edits")[0]
        assert set(body) == {"model", "prompt", "n", "quality", "output_format", "images"} and body["n"] == 1
        address = body["images"][0]["image_url"]
        assert address.startswith("data:image/jpeg;base64,")
        assert made["provider"] == "openai" and made["images"][0]["filename"] == "make-the-walls-light-green-edit.png"

    def test_what_is_sent_carries_no_metadata_and_is_no_larger_than_2048(self, agents, google):
        import base64
        ex = chat(google=google)
        big = ex.file("photo.jpg", picture(3000, 1500, "jpeg", exif=True))
        logo = ex.file("logo.png", picture(100, 100, "png", alpha=0))
        ok(invoke(agents, ex, "edit", {"prompt": "Put the logo on the wall", "images": [big, logo],
                                       "provider": "google"}))
        parts = google.sent("/models/gemini-3.1-flash-image:generateContent")[0]["contents"][0]["parts"]
        assert parts[0] == {"text": "Put the logo on the wall"} and len(parts) == 3
        first = Image.open(io.BytesIO(base64.b64decode(parts[1]["inline_data"]["data"])))
        assert first.size == (2048, 1024) and not first.getexif() and parts[1]["inline_data"]["mime_type"] == "image/jpeg"
        assert parts[2]["inline_data"]["mime_type"] == "image/png"      # see-through, so kept as PNG
        assert "responseFormat" not in google.sent("/models/gemini-3.1-flash-image:generateContent")[0][
            "generationConfig"]

    def test_flux_is_sent_each_picture_under_its_own_name(self, agents, flux):
        ex = chat(flux=flux)
        one, two = ex.file("a.png", picture(200, 200)), ex.file("b.png", picture(200, 200))
        made = ok(invoke(agents, ex, "edit", {"prompt": "Combine them", "images": [one, two], "provider": "flux",
                                              "format": "webp"}))
        body = flux.sent("/flux-2-pro")[0]
        assert set(body) == {"prompt", "output_format", "input_image", "input_image_2"} and made["seed"] == 4242

    def test_a_file_that_is_no_picture_is_refused_before_any_provider_is_asked(self, agents, openai):
        ex = chat(openai=openai)
        notes = ex.file("notes.png", b"these are words, not a picture")
        wrong = failed(invoke(agents, ex, "edit", {"prompt": "x", "images": [notes]}))
        assert wrong["kind"] == "invalid" and openai.requests == []
        gone = failed(invoke(agents, ex, "edit", {"prompt": "x", "images": ["in/none/missing.png"]}))
        assert gone["kind"] == "not_found" and openai.requests == []


class TestInTheProgramItself:
    def test_inspect_says_what_a_picture_is(self, agents):
        ex = chat()
        logo = ex.file("logo.png", picture(320, 200, "png", alpha=0))
        assert ok(invoke(agents, ex, "inspect", {"image": logo}, chat_level=0)) == {
            "format": "png", "width": 320, "height": 200, "bytes": len(ex.files[logo]["content"]),
            "megapixels": 0.06, "transparent": True, "animated": False}

    def test_convert_makes_it_smaller_in_another_format_without_its_metadata(self, agents):
        ex = chat()
        photo = ex.file("holiday photo.jpg", picture(2400, 1600, "jpeg", exif=True))
        assert Image.open(io.BytesIO(ex.files[photo]["content"])).getexif()
        out = ok(invoke(agents, ex, "convert", {"image": photo, "format": "webp", "max_width": 1200},
                        chat_level=0))
        assert (out["format"], out["width"], out["height"]) == ("webp", 1200, 800)
        assert out["was"] == {"format": "jpeg", "width": 2400, "height": 1600,
                              "bytes": len(ex.files[photo]["content"])}
        made = Image.open(io.BytesIO(ex.files[out["file"]]["content"]))
        assert made.format == "WEBP" and made.size == (1200, 800) and not made.getexif()
        assert out["filename"] == "holiday photo-1200x800.webp"

    def test_convert_never_enlarges_and_keeps_the_format_when_none_is_given(self, agents):
        ex = chat()
        small = ex.file("icon.png", picture(100, 50))
        out = ok(invoke(agents, ex, "convert", {"image": small, "max_width": 4000, "max_height": 4000},
                        chat_level=0))
        assert (out["format"], out["width"], out["height"]) == ("png", 100, 50)

    def test_see_through_put_on_white_when_made_a_jpeg(self, agents):
        ex = chat()
        logo = ex.file("logo.png", picture(40, 40, "png", colour=(0, 0, 0), alpha=0))
        out = ok(invoke(agents, ex, "convert", {"image": logo, "format": "jpeg"}, chat_level=0))
        pixel = Image.open(io.BytesIO(ex.files[out["file"]]["content"])).convert("RGB").getpixel((20, 20))
        assert all(value > 240 for value in pixel)

    def test_what_is_not_a_picture_is_said_to_be_none(self, agents):
        ex = chat()
        words = ex.file("notes.txt", "not a picture")
        for name in ("inspect", "convert"):
            assert failed(invoke(agents, ex, name, {"image": words}, chat_level=0))["kind"] == "invalid"
