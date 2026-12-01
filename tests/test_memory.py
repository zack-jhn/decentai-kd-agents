"""The Memory agent, its program started and spoken to in the standard's messages, its records kept in memory by
the harness.

A memory outliving its chat is tested the way it happens: a second program is started, in a home of its own, for
the same person's records, and finds what the first one saved.
"""

import json

import pytest

from tests.harness import Chat, ChatSinks, Installed, Records, probe, run

AGENT = "memory"


@pytest.fixture
def ex():
    return Chat(Records())


def invoke(agents, ex, name, inputs=None, chat_level=2, agent=None):
    return run(ex.invoke(agent or agents[AGENT], name, inputs or {}, chat_level=chat_level))


def ok(found):
    result, status = found
    assert status == "success", result
    return result


def failed(found):
    result, status = found
    assert status == "error", result
    return result


def save(agents, ex, text, **more):
    return ok(invoke(agents, ex, "memory_save", {"text": text, **more}))


def kept(ex):
    return ex.provider.data.get("item", {})


def titles(results):
    return [item["title"] for item in results]


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_levels_say_what_each_function_does(self, agents):
        levels = {f["id"]: f["level"] for f in agents[AGENT].manifest["functions"]}
        assert levels == {"memory_recall": 0, "memory_search": 0, "memory_get": 0, "memory_list": 0,
                          "memory_export": 0, "memory_save": 1, "memory_update": 1, "memory_forget": 2}

    def test_it_asks_no_model_reaches_no_host_and_asks_the_person_nothing(self, agents):
        manifest = agents[AGENT].manifest
        assert manifest["network"] == {"hosts": []}
        for function in manifest["functions"]:
            assert all(call.startswith("record.") and call.endswith(":item") for call in function["calls"]), function

    def test_the_text_is_declared_encrypted_and_what_is_filtered_on_is_plain(self, agents):
        fields = {f["name"]: f for f in agents[AGENT].manifest["resources"]["data"][0]["fields"]}
        assert fields["text"]["storage"] == "values"
        assert all(fields[name]["storage"] == "keys" for name in fields if name != "text")

    def test_no_schema_points_elsewhere(self, agents):
        # A schema handed to a model is read on its own: every one is written out whole.
        assert "$ref" not in json.dumps(agents[AGENT].manifest)


class TestSaving:
    def test_a_memory_is_one_record_its_text_in_values(self, agents, ex):
        saved = save(agents, ex, "I prefer short answers with the conclusion first.", kind="preference",
                     tags=["Style", "#answers"], pinned=True)
        assert saved["created"] is True and saved["kind"] == "preference" and saved["pinned"] is True
        assert saved["title"] == "I prefer short answers with the conclusion first"
        assert saved["tags"] == ["style", "answers"]
        record = kept(ex)[saved["ref"]]
        assert record["values"] == {"text": "I prefer short answers with the conclusion first."}
        assert record["keys"]["title"] == saved["title"] and record["keys"]["kind"] == "preference"
        assert record["keys"]["tags"] == "style answers" and record["keys"]["pinned"] == "yes"
        assert record["keys"]["created_at"] == record["keys"]["updated_at"]
        assert record["keys"]["created_at"].endswith("Z") and len(record["keys"]["digest"]) == 32

    def test_the_kind_is_fact_when_none_is_given_and_a_title_given_is_kept(self, agents, ex):
        saved = save(agents, ex, "The quarterly review is on the first Sunday of the quarter.", title="Review day")
        assert saved["kind"] == "fact" and saved["title"] == "Review day" and saved["pinned"] is False
        assert "tags" not in kept(ex)[saved["ref"]]["keys"]

    def test_a_long_first_line_makes_a_title_cut_at_a_word(self, agents, ex):
        text = ("The supplier for the new office chairs is Northlight Seating and the order is to be placed before "
                "the end of the month by Dana")
        title = save(agents, ex, text)["title"]
        assert title.endswith("…") and len(title) <= 81 and text.startswith(title[:-1])
        assert not text[len(title) - 1].isalnum() or text[len(title) - 2] == " " or text[len(title) - 1] == " "

    def test_the_same_thing_said_twice_is_kept_once(self, agents, ex):
        first = save(agents, ex, "My manager is Layla Haddad.", kind="person")
        again = save(agents, ex, "  my manager is   LAYLA haddad. ")
        assert again["created"] is False and again["ref"] == first["ref"] and again["kind"] == "person"
        assert "already remembered" in again["note"] and len(kept(ex)) == 1

    @pytest.mark.parametrize("text, what", [
        ("My router password: hunter2go", "a password"),
        ("the api key is 9f8e7d6c5b4a", "a password"),
        ("use sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2", "an API key or token"),
        ("deploy token ghp_" + "A" * 36, "an API key or token"),
        ("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----", "a private key"),
        ("my card is 4111 1111 1111 1111 exp 12/29", "a card number"),
    ])
    def test_what_looks_like_a_credential_is_refused_and_nothing_is_written(self, agents, ex, text, what):
        refused = failed(invoke(agents, ex, "memory_save", {"text": text}))
        assert refused["kind"] == "refused" and what in refused["error"] and "Nothing was written" in refused["error"]
        assert kept(ex) == {}

    def test_a_credential_in_the_title_or_a_tag_is_refused_too(self, agents, ex):
        assert failed(invoke(agents, ex, "memory_save", {"text": "The wifi at the office.",
                                                         "title": "password: hunter2go"}))["kind"] == "refused"
        assert kept(ex) == {}

    @pytest.mark.parametrize("text", [
        "My password is terrible and I should change it.",
        "I lost my access token of appreciation at the 2019 conference.",
        "My phone is +1 202 555 0143 and the office line is 202 555 0199.",
        "Invoice 2026-000123 was for 9,125.57 dollars.",
        "Our build number is 20261130 and the ticket is OPS-4411.",
    ])
    def test_ordinary_sentences_that_mention_such_things_are_kept(self, agents, ex, text):
        assert save(agents, ex, text)["created"] is True

    def test_text_that_is_only_space_is_refused(self, agents, ex):
        assert failed(invoke(agents, ex, "memory_save", {"text": "  \n "}))["kind"] == "invalid"

    def test_a_kind_it_does_not_know_never_reaches_the_program(self, agents, ex):
        assert failed(invoke(agents, ex, "memory_save", {"text": "x y z", "kind": "secret"}))["kind"] == "invalid"


class TestFinding:
    @pytest.fixture
    def filled(self, agents, ex):
        return {
            "move": save(agents, ex, "We agreed to move to the new office in November. Dana leads the furniture "
                                     "order.", kind="decision", title="Office move", tags=["office"]),
            "chairs": save(agents, ex, "The office chairs come from Northlight Seating.", kind="fact",
                           tags=["suppliers"]),
            "style": save(agents, ex, "I prefer short answers with the conclusion first.", kind="preference",
                          tags=["style"], pinned=True),
            "team": save(agents, ex, "I work on the platform team; my manager is Layla Haddad.", kind="person"),
            "deploy": save(agents, ex, "Deployments are frozen on Thursdays.", kind="instruction", tags=["deploy"]),
        }

    def test_a_word_in_the_title_outranks_the_same_word_in_the_text(self, agents, ex, filled):
        found = ok(invoke(agents, ex, "memory_search", {"query": "office"}))
        assert titles(found["results"])[0] == "Office move" and found["count"] == 2 and found["considered"] == 5
        assert found["results"][0]["matched"] == ["office"]
        assert found["results"][0]["score"] > found["results"][1]["score"]

    def test_a_question_is_searched_by_its_words_that_carry_meaning(self, agents, ex, filled):
        found = ok(invoke(agents, ex, "memory_search", {"query": "What did we decide about the office move?"}))
        assert titles(found["results"])[0] == "Office move"
        assert found["results"][0]["text"].startswith("We agreed to move")

    def test_the_start_of_a_longer_word_is_found(self, agents, ex, filled):
        found = ok(invoke(agents, ex, "memory_search", {"query": "deploy freeze"}))
        assert titles(found["results"]) == ["Deployments are frozen on Thursdays"]

    def test_case_and_accents_do_not_matter(self, agents, ex):
        save(agents, ex, "Our favourite place for team lunch is Café Noura.")
        assert ok(invoke(agents, ex, "memory_search", {"query": "CAFE noura"}))["count"] == 1

    def test_arabic_is_found_with_or_without_its_marks(self, agents, ex):
        save(agents, ex, "اسم مديري ليلى حداد وهي تفضّل التقارير القصيرة.", kind="person")
        found = ok(invoke(agents, ex, "memory_search", {"query": "تفضل التقارير"}))
        assert found["count"] == 1 and found["results"][0]["kind"] == "person"

    def test_the_same_query_gives_the_same_order_every_time(self, agents, ex, filled):
        first = ok(invoke(agents, ex, "memory_search", {"query": "office team answers"}))
        for _ in range(3):
            assert ok(invoke(agents, ex, "memory_search", {"query": "office team answers"})) == first
        assert first["count"] == 4

    def test_narrowed_to_a_kind_or_a_tag(self, agents, ex, filled):
        assert titles(ok(invoke(agents, ex, "memory_search", {"query": "office", "kind": "fact"}))["results"]) == [
            "The office chairs come from Northlight Seating"]
        assert titles(ok(invoke(agents, ex, "memory_search", {"query": "office", "tag": "#Office"}))["results"]) == [
            "Office move"]

    def test_nothing_found_says_so_and_invents_nothing(self, agents, ex, filled):
        found = ok(invoke(agents, ex, "memory_search", {"query": "passport renewal"}))
        assert found["results"] == [] and found["count"] == 0 and "shares a word" in found["note"]

    def test_with_nothing_remembered_it_says_that(self, agents, ex):
        assert "Nothing is remembered yet" in ok(invoke(agents, ex, "memory_search", {"query": "anything"}))["note"]

    def test_a_long_text_is_cut_in_a_search_and_whole_in_a_get(self, agents, ex):
        text = "The migration plan has many steps. " + "Step after step is written here in full. " * 60
        ref = save(agents, ex, text, title="Migration plan")["ref"]
        found = ok(invoke(agents, ex, "memory_search", {"query": "migration"}))["results"][0]
        assert found["truncated"] is True and len(found["text"]) <= 1001
        whole = ok(invoke(agents, ex, "memory_get", {"ref": ref}))
        assert whole["text"] == text.strip() and "truncated" not in whole

    def test_a_ref_that_is_not_there_is_not_found(self, agents, ex):
        for name in ("memory_get", "memory_forget"):
            assert failed(invoke(agents, ex, name, {"ref": "data_999"}))["kind"] == "not_found"
        assert failed(invoke(agents, ex, "memory_update", {"ref": "data_999", "pinned": True}))["kind"] == "not_found"

    def test_only_the_newest_have_their_text_searched_and_the_result_says_so(self, agents, ex, monkeypatch):
        monkeypatch.setenv("MEMORY_SEARCH_READS", "2")
        for number in range(4):
            ex.provider.create_data("item", {"title": f"Note {number}", "kind": "fact",
                                             "updated_at": f"2026-01-0{number + 1}T00:00:00Z"},
                                    {"text": f"The harbour office opens at {number + 7}."})
        found = ok(invoke(agents, ex, "memory_search", {"query": "harbour"}))
        assert titles(found["results"]) == ["Note 3", "Note 2"]
        assert found["text_not_searched"] == 2 and "2 older" in found["note"]
        # An older one is still found by its title.
        assert titles(ok(invoke(agents, ex, "memory_search", {"query": "note"}))["results"]) == [
            "Note 3", "Note 2", "Note 1", "Note 0"]


class TestListingAndRecalling:
    def test_the_list_is_newest_first_and_carries_no_text(self, agents, ex):
        for number in range(3):
            ex.provider.create_data("item", {"title": f"T{number}", "kind": "fact", "pinned": "no",
                                             "updated_at": f"2026-02-0{number + 1}T00:00:00Z"}, {"text": "x"})
        listed = ok(invoke(agents, ex, "memory_list"))
        assert titles(listed["items"]) == ["T2", "T1", "T0"] and listed["total"] == 3
        assert all("text" not in item for item in listed["items"]) and "next_offset" not in listed

    def test_more_than_a_page_of_records_is_all_listed_in_turns(self, agents, ex):
        for number in range(230):
            ex.provider.create_data("item", {"title": f"T{number:03d}", "kind": "fact" if number % 2 else "project",
                                             "tags": "even" if number % 2 == 0 else "odd",
                                             "updated_at": f"2026-03-01T00:{number // 60:02d}:{number % 60:02d}Z"},
                                    {"text": f"text {number}"})
        first = ok(invoke(agents, ex, "memory_list", {"limit": 200}))
        assert first["total"] == 230 and first["count"] == 200 and first["next_offset"] == 200
        assert first["items"][0]["title"] == "T229"
        rest = ok(invoke(agents, ex, "memory_list", {"limit": 200, "offset": 200}))
        assert rest["count"] == 30 and rest["items"][-1]["title"] == "T000" and "next_offset" not in rest
        assert ok(invoke(agents, ex, "memory_list", {"kind": "project", "limit": 1}))["total"] == 115
        assert ok(invoke(agents, ex, "memory_list", {"tag": "odd", "limit": 1}))["total"] == 115
        # And a search reads through every page of them.
        assert ok(invoke(agents, ex, "memory_search", {"query": "text 117"}))["considered"] == 230

    def test_pinned_alone_and_unpinned_alone(self, agents, ex):
        save(agents, ex, "Always answer in English.", kind="instruction", pinned=True)
        save(agents, ex, "The office is on the fourth floor.")
        assert titles(ok(invoke(agents, ex, "memory_list", {"pinned": True}))["items"]) == ["Always answer in English"]
        assert titles(ok(invoke(agents, ex, "memory_list", {"pinned": False}))["items"]) == [
            "The office is on the fourth floor"]

    def test_recall_gives_the_pinned_and_the_most_recent_with_their_text(self, agents, ex):
        ex.provider.create_data("item", {"title": "Old", "kind": "fact", "updated_at": "2026-01-01T00:00:00Z"},
                                {"text": "An old fact."})
        ex.provider.create_data("item", {"title": "Rule", "kind": "instruction", "pinned": "yes",
                                         "updated_at": "2025-06-01T00:00:00Z"}, {"text": "Always answer in English."})
        ex.provider.create_data("item", {"title": "New", "kind": "decision", "updated_at": "2026-05-01T00:00:00Z"},
                                {"text": "A new decision. " + "More of it. " * 80})
        recalled = ok(invoke(agents, ex, "memory_recall", {"limit": 1}))
        assert recalled["total"] == 3 and recalled["kinds"] == {"decision": 1, "fact": 1, "instruction": 1}
        assert [(i["title"], i["text"]) for i in recalled["pinned"]] == [("Rule", "Always answer in English.")]
        assert titles(recalled["recent"]) == ["New"] and recalled["recent"][0]["truncated"] is True
        assert len(recalled["recent"][0]["text"]) <= 601

    def test_recall_with_nothing_remembered(self, agents, ex):
        assert ok(invoke(agents, ex, "memory_recall")) == {"total": 0, "pinned": [], "recent": [], "kinds": {}}

    def test_a_memory_the_person_wrote_by_hand_is_read_as_they_left_it(self, agents, ex):
        # Only what the record's form requires: a title, a kind, a text. A kind the form no longer offers too.
        ref = ex.provider.create_data("item", {"title": "Allergy", "kind": "health"}, {"text": "No peanuts."})
        item = ok(invoke(agents, ex, "memory_get", {"ref": ref}))
        assert item == {"ref": ref, "kind": "other", "title": "Allergy", "tags": [], "pinned": False,
                        "text": "No peanuts."}
        assert titles(ok(invoke(agents, ex, "memory_search", {"query": "peanuts"}))["results"]) == ["Allergy"]


class TestChangingAndForgetting:
    def test_only_what_is_given_changes(self, agents, ex):
        ref = save(agents, ex, "I am on the operations team.", kind="fact", tags=["work"])["ref"]
        before = dict(kept(ex)[ref]["keys"])
        kept(ex)[ref]["keys"]["updated_at"] = "2020-01-01T00:00:00Z"
        changed = ok(invoke(agents, ex, "memory_update", {"ref": ref, "text": "I am on the platform team now."}))
        assert changed["changed"] == ["text"] and changed["title"] == before["title"] and changed["tags"] == ["work"]
        after = kept(ex)[ref]
        assert after["values"]["text"] == "I am on the platform team now."
        assert after["keys"]["digest"] != before["digest"] and after["keys"]["updated_at"] > "2020-01-01T00:00:00Z"
        assert after["keys"]["created_at"] == before["created_at"] and after["keys"]["kind"] == "fact"

    def test_tags_kind_title_and_pin_change_together(self, agents, ex):
        ref = save(agents, ex, "Standup is at ten.")["ref"]
        changed = ok(invoke(agents, ex, "memory_update", {"ref": ref, "kind": "instruction", "title": "Standup time",
                                                          "tags": ["Team Rituals"], "pinned": True}))
        assert changed == {"ref": ref, "changed": ["kind", "pinned", "tags", "title"], "kind": "instruction",
                           "title": "Standup time", "tags": ["team-rituals"], "pinned": True}
        assert kept(ex)[ref]["values"]["text"] == "Standup is at ten."

    def test_a_change_that_changes_nothing_writes_nothing(self, agents, ex):
        ref = save(agents, ex, "Standup is at ten.", pinned=True)["ref"]
        before = json.dumps(kept(ex)[ref], sort_keys=True)
        assert ok(invoke(agents, ex, "memory_update", {"ref": ref, "text": "Standup is at ten.", "pinned": True}))[
            "changed"] == []
        assert json.dumps(kept(ex)[ref], sort_keys=True) == before

    def test_a_credential_cannot_be_put_in_by_a_change(self, agents, ex):
        ref = save(agents, ex, "The staging server is called harbour.")["ref"]
        before = json.dumps(kept(ex)[ref], sort_keys=True)
        refused = failed(invoke(agents, ex, "memory_update", {"ref": ref, "text": "harbour password: hunter2go"}))
        assert refused["kind"] == "refused" and json.dumps(kept(ex)[ref], sort_keys=True) == before

    def test_forgetting_deletes_the_record(self, agents, ex):
        ref = save(agents, ex, "My old phone number ended in 4411.")["ref"]
        keep = save(agents, ex, "My desk is by the window.")["ref"]
        gone = ok(invoke(agents, ex, "memory_forget", {"ref": ref}))
        assert gone == {"ref": ref, "forgotten": True, "title": "My old phone number ended in 4411"}
        assert list(kept(ex)) == [keep]
        assert ok(invoke(agents, ex, "memory_search", {"query": "phone number"}))["count"] == 0

    def test_forgetting_waits_for_the_person_where_the_chat_does_not_trust_that_far(self, agents):
        asked = []
        ex = Chat(Records(), ChatSinks(approve=lambda request: asked.append(request["function"]) or False))
        ref = save(agents, ex, "Something to keep.")["ref"]
        refused = failed(invoke(agents, ex, "memory_forget", {"ref": ref}, chat_level=1))
        assert refused["kind"] == "refused" and asked == ["memory_forget"] and ref in kept(ex)

    def test_saving_and_changing_need_no_approval_at_level_one(self, agents):
        ex = Chat(Records(), ChatSinks(approve=lambda request: False))
        ref = ok(invoke(agents, ex, "memory_save", {"text": "Kept at level one."}, chat_level=1))["ref"]
        assert ok(invoke(agents, ex, "memory_update", {"ref": ref, "pinned": True}, chat_level=1))["pinned"] is True
        # And reading needs none at all.
        assert ok(invoke(agents, ex, "memory_recall", chat_level=0))["total"] == 1


class TestOutlivingTheChat:
    def test_a_second_program_finds_what_the_first_one_saved(self, agents, ex):
        saved = save(agents, ex, "We ship the quarterly report on the fifth working day.", kind="decision",
                     tags=["reporting"])
        later = Installed(agents[AGENT].folder)
        found = ok(invoke(agents, ex, "memory_search", {"query": "quarterly report"}, agent=later))
        assert [item["ref"] for item in found["results"]] == [saved["ref"]]
        assert ok(invoke(agents, ex, "memory_recall", agent=later))["recent"][0]["text"].startswith("We ship")

    def test_one_persons_memories_are_not_anothers(self, agents, ex):
        save(agents, ex, "Mine alone.")
        other = Chat(Records())
        assert ok(invoke(agents, other, "memory_recall", agent=Installed(agents[AGENT].folder)))["total"] == 0


class TestExporting:
    def test_markdown_holds_every_memory_newest_first(self, agents, ex):
        ex.provider.create_data("item", {"title": "First", "kind": "fact", "updated_at": "2026-01-01T00:00:00Z"},
                                {"text": "The first one."})
        ex.provider.create_data("item", {"title": "Second", "kind": "decision", "tags": "a b", "pinned": "yes",
                                         "updated_at": "2026-02-01T00:00:00Z"}, {"text": "The second\none."})
        out = ok(invoke(agents, ex, "memory_export"))
        assert out["items"] == 2 and out["filename"].startswith("memory-") and out["filename"].endswith(".md")
        body = ex.files[out["file"]]["content"].decode("utf-8")
        assert out["bytes"] == len(body.encode("utf-8")) and body.index("## Second") < body.index("## First")
        assert "decision · pinned · #a #b · updated 2026-02-01T00:00:00Z" in body and "The second\none." in body

    def test_json_can_be_read_back(self, agents, ex):
        save(agents, ex, "اللغة المفضلة هي العربية.", kind="preference", tags=["language"])
        out = ok(invoke(agents, ex, "memory_export", {"format": "json"}))
        data = json.loads(ex.files[out["file"]]["content"].decode("utf-8"))
        assert data["count"] == 1 and data["memories"][0]["text"] == "اللغة المفضلة هي العربية."
        assert data["memories"][0]["tags"] == ["language"] and data["memories"][0]["kind"] == "preference"

    def test_an_export_of_nothing_is_still_a_file(self, agents, ex):
        out = ok(invoke(agents, ex, "memory_export"))
        assert out["items"] == 0 and b"0 memories" in ex.files[out["file"]]["content"]
