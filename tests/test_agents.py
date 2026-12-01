"""Every agent of this repository, checked the way an install checks it: its program started by itself says ready,
naming exactly its manifest's functions; and its manifest carries what a person reviewing it reads first.

The platform's own manifest checks are closed source; what the standard states of a manifest (STANDARD.md §5) is
held here in plain code.
"""

import re

import jsonschema
import yaml

from tests.harness import Agents, probe, requirements

ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
VERSION = re.compile(r"^\d+\.\d+\.\d+([-+].+)?$")
RUNTIME = {"model", "chat", "network.open"}
RECORD = {"record.list", "record.read", "record.create", "record.update", "record.delete"}


def manifests():
    return {agent_id: yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8"))
            for agent_id, folder in Agents().folders.items()}


def test_every_agent_says_ready_with_exactly_its_manifests_functions(agents):
    assert len(agents) >= 1
    for agent_id in agents:
        assert probe(agents[agent_id]) == [], agent_id


def test_every_manifest_is_what_the_standard_says_a_manifest_is():
    for agent_id, doc in manifests().items():
        assert set(doc) <= {"schema", "agent", "functions", "authorization", "resources", "network"}, agent_id
        assert doc["schema"] == 3
        agent = doc["agent"]
        assert agent["id"] == agent_id and ID.match(agent["id"]) and VERSION.match(agent["version"])
        assert len(agent["name"]) <= 200 and len(agent.get("instructions") or "") <= 4000
        assert len(agent.get("tags") or []) <= 10 and all(len(t) <= 40 for t in agent.get("tags") or [])
        resources = doc.get("resources") or {}
        declared = [r["id"] for kind in ("secrets", "data", "files") for r in resources.get(kind) or []]
        assert len(declared) == len(set(declared)) and all(ID.match(r) for r in declared), agent_id
        functions = doc["functions"]
        assert 1 <= len(functions) <= 100 and len({f["id"] for f in functions}) == len(functions)
        for function in functions:
            where = f"{agent_id}.{function['id']}"
            assert ID.match(function["id"]) and function["level"] in (0, 1, 2, 3), where
            assert 1 <= function.get("timeout_seconds", 60) <= 3600, where
            jsonschema.Draft202012Validator.check_schema(function["inputs"])
            jsonschema.Draft202012Validator.check_schema(function.get("outputs") or {})
            calls = function.get("calls") or []
            assert len(calls) <= 50 and len(calls) == len(set(calls)), where
            for call in calls:
                name, _, named = call.partition(":")
                assert (name in RUNTIME and not named) or (name in RECORD and named in declared), f"{where}: {call}"
            if function.get("schedulable"):
                assert function["level"] <= 1 and "model" not in calls, where
        hosts = (doc.get("network") or {}).get("hosts") or []
        assert len(hosts) <= 50


def test_every_agent_explains_itself_by_example():
    for agent_id, doc in manifests().items():
        examples = doc["agent"].get("examples") or []
        assert 3 <= len(examples) <= 6, f"{agent_id} offers {len(examples)} examples"
        for example in examples:
            assert example["title"].strip() and example["prompt"].strip(), agent_id
            assert len(example["title"]) <= 80 and len(example["prompt"]) <= 500, agent_id


def test_every_dependency_is_one_exact_version_and_every_agent_has_a_readme():
    for agent_id, folder in Agents().folders.items():
        for pin in requirements(folder):
            assert re.match(r"^[A-Za-z0-9_.\-]+==[A-Za-z0-9_.\-]+$", pin), f"{agent_id}: {pin}"
        assert (folder / "README.md").is_file(), f"{agent_id} has no README.md"
