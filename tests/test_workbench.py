"""The Workbench agent, its program started and spoken to in the standard's messages, its records kept in memory by
the harness. Commands here are real: they run in the program's own home, in a workspace's folder.

A workspace outliving its process is tested the way it happens: a second program is started, in a home of its
own, for the same person's records, and finds the first one's files.
"""

import hashlib
import io
import json
import time
import zipfile

import pytest

from tests.conftest import resource, stands_for
from tests.harness import Chat, ChatSinks, Installed, Records, probe, run
from tests.web_stub import WebStub

AGENT = "workbench"
#: Whether the process whose id is in child.pid is still running. One that was ended and not yet collected by
#: whatever adopted it (state Z) is gone: it runs nothing.
ALIVE = ("s=$(cut -d' ' -f3 /proc/$(cat child.pid)/stat 2>/dev/null); "
         "case \"$s\" in ''|Z|X) echo gone;; *) echo alive;; esac")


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


def sh(agents, ex, command, **more):
    return ok(invoke(agents, ex, "shell_run", {"command": command, **more}))


def again(agents):
    """A second program for the same agent, in a home of its own: what a chat gets after its process was ended."""
    return Installed(agents[AGENT].folder)


def folder(agent, workspace="main"):
    return agent.home / "work" / workspace


def parts_kept(ex):
    return ex.provider.files.get("snapshot_part", {})


class TestThePackage:
    def test_its_ready_names_every_declared_function(self, agents):
        assert probe(agents[AGENT]) == []

    def test_levels_say_what_each_function_does(self, agents):
        levels = {f["id"]: f["level"] for f in agents[AGENT].manifest["functions"]}
        assert {name for name, level in levels.items() if level == 0} == {
            "workspace_list", "files_read", "files_list", "files_find", "files_give"}
        assert {name for name, level in levels.items() if level == 2} == {
            "shell_run", "shell_start", "workspace_delete"}
        assert max(levels.values()) == 2

    def test_no_function_asks_a_model_and_the_manifest_declares_no_host(self, agents):
        manifest = agents[AGENT].manifest
        assert manifest["network"] == {"hosts": []}
        assert not any("model" in f["calls"] for f in manifest["functions"])
        assert [f["id"] for f in manifest["functions"] if "network.open" in f["calls"]] == ["shell_run"]
        assert not any(f.get("schedulable") for f in manifest["functions"])

    def test_a_snapshot_part_fits_a_file_record(self, agents):
        part = resource(agents[AGENT].manifest, "files", "snapshot_part")
        assert part["constraints"] == {"max_size_mb": 8}


class TestFiles:
    def test_a_file_is_written_exactly_as_given(self, agents):
        ex = Chat(Records())
        text = "def main():\r\n\tprint('مرحبا')  # tabs, CRLF and Arabic, as given\r\n\r\n\r\n"
        result = ok(invoke(agents, ex, "files_write", {"path": "src/app/main.py", "content": text}))
        assert result["created"] is True and result["path"] == "src/app/main.py" and result["lines"] == 4
        written = folder(agents[AGENT]) / "src" / "app" / "main.py"
        assert written.read_bytes() == text.encode("utf-8") and result["bytes"] == len(text.encode("utf-8"))
        more = ok(invoke(agents, ex, "files_write", {"path": "src/app/main.py", "content": "main()\n", "append": True}))
        assert more["created"] is False and more["appended"] is True
        assert written.read_bytes() == (text + "main()\n").encode("utf-8")

    def test_executable_marks_a_program(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "run.sh", "content": "#!/bin/sh\necho ran\n", "executable": True}))
        assert sh(agents, ex, "./run.sh")["output"] == "ran"

    def test_a_path_stays_in_the_workspace(self, agents):
        ex = Chat(Records())
        for path in ("../outside.txt", "/etc/passwd", "a/../../b", "~/x"):
            refused = failed(invoke(agents, ex, "files_write", {"path": path, "content": "x"}))
            assert refused["kind"] == "invalid", path
        sh(agents, ex, "ln -s /tmp way-out")
        through = failed(invoke(agents, ex, "files_write", {"path": "way-out/escaped.txt", "content": "x"}))
        assert "link" in through["error"]
        own = failed(invoke(agents, ex, "files_write", {"path": ".workbench/logs/x.log", "content": "x"}))
        assert "workbench's own" in own["error"]

    def test_an_edit_replaces_exactly_the_text_named_and_nothing_else(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "a.py", "content": "x = 1\ny = 2\nx = 1\n"}))
        result = ok(invoke(agents, ex, "files_edit", {"path": "a.py", "old": "y = 2", "new": "y = 20"}))
        assert result["replacements"] == 1 and result["at_lines"] == [2]
        assert (folder(agents[AGENT]) / "a.py").read_text() == "x = 1\ny = 20\nx = 1\n"

    def test_an_edit_that_could_mean_two_places_changes_neither(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "a.py", "content": "x = 1\ny = 2\nx = 1\n"}))
        twice = failed(invoke(agents, ex, "files_edit", {"path": "a.py", "old": "x = 1", "new": "x = 9"}))
        assert twice["kind"] == "invalid" and "2 times" in twice["error"] and "lines 1, 3" in twice["error"]
        assert (folder(agents[AGENT]) / "a.py").read_text() == "x = 1\ny = 2\nx = 1\n"
        every = ok(invoke(agents, ex, "files_edit", {"path": "a.py", "old": "x = 1", "new": "x = 9", "replace_all": True}))
        assert every["replacements"] == 2 and every["at_lines"] == [1, 3]
        missing = failed(invoke(agents, ex, "files_edit", {"path": "a.py", "old": "z = 0", "new": "z = 1"}))
        assert missing["kind"] == "not_found" and "nothing was changed" in missing["error"]
        absent = failed(invoke(agents, ex, "files_edit", {"path": "nope.py", "old": "a", "new": "b"}))
        assert absent["kind"] == "not_found"

    def test_a_file_is_read_in_turns_by_line(self, agents):
        ex = Chat(Records())
        text = "".join(f"line {n}\n" for n in range(1, 1001))
        ok(invoke(agents, ex, "files_write", {"path": "big.txt", "content": text}))
        first = ok(invoke(agents, ex, "files_read", {"path": "big.txt", "max_lines": 300}))
        assert first["lines"] == 300 and first["total_lines"] == 1000 and first["truncated"] is True
        assert first["next_line"] == 301 and first["content"].endswith("line 300\n")
        last = ok(invoke(agents, ex, "files_read", {"path": "big.txt", "from_line": 901}))
        assert last["content"].startswith("line 901\n") and last["truncated"] is False and "next_line" not in last
        past = failed(invoke(agents, ex, "files_read", {"path": "big.txt", "from_line": 2000}))
        assert past["kind"] == "invalid" and "1000 lines" in past["error"]

    def test_text_outside_ascii_is_clipped_at_a_lines_end(self, agents):
        ex = Chat(Records())
        text = "".join(f"{'روبوت المستودع جاهز ' * 30}{n}\n" for n in range(400))
        ok(invoke(agents, ex, "files_write", {"path": "ar.txt", "content": text}))
        result = ok(invoke(agents, ex, "files_read", {"path": "ar.txt", "max_lines": 2000}))
        assert result["truncated"] is True and result["content"].endswith("\n")
        assert result["next_line"] == result["lines"] + 1 and len(json.dumps(result["content"])) <= 400_000
        rest = ok(invoke(agents, ex, "files_read", {"path": "ar.txt", "from_line": result["next_line"]}))
        assert rest["content"].split("\n")[0].endswith(str(result["lines"]))

    def test_a_file_that_is_not_text_is_not_read_as_text(self, agents):
        ex = Chat(Records())
        sh(agents, ex, "head -c 4000 /dev/urandom > blob.bin")
        result = failed(invoke(agents, ex, "files_read", {"path": "blob.bin"}))
        assert result["kind"] == "binary" and "files_give" in result["error"]

    def test_list_names_what_is_there_and_counts_everything_under_it(self, agents):
        ex = Chat(Records())
        for path in ("README.md", "src/a.py", "src/pkg/b.py", "src/pkg/deep/c.py"):
            ok(invoke(agents, ex, "files_write", {"path": path, "content": "12345"}))
        result = ok(invoke(agents, ex, "files_list", {"depth": 2}))
        assert [e["path"] for e in result["entries"]] == ["README.md", "src/", "src/a.py", "src/pkg/"]
        assert result["files"] == 4 and result["folders"] == 3 and result["bytes"] == 20
        assert result["entries"][0] == {"path": "README.md", "type": "file", "bytes": 5}
        inner = ok(invoke(agents, ex, "files_list", {"path": "src/pkg", "depth": 5, "limit": 1}))
        assert inner["truncated"] is True and len(inner["entries"]) == 1 and inner["files"] == 2

    def test_find_matches_lines_and_names(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "src/a.py", "content": "import os\nTOTAL = 3\n"}))
        ok(invoke(agents, ex, "files_write", {"path": "src/b.txt", "content": "total (so far)\n"}))
        ok(invoke(agents, ex, "files_write", {"path": "node_modules/x/index.js", "content": "TOTAL = 9\n"}))
        result = ok(invoke(agents, ex, "files_find", {"pattern": r"TOTAL\s*=\s*\d"}))
        assert result["matches"] == [{"path": "src/a.py", "line": 2, "text": "TOTAL = 3"}]
        loose = ok(invoke(agents, ex, "files_find", {"pattern": "total (so", "literal": True, "ignore_case": True}))
        assert [m["path"] for m in loose["matches"]] == ["src/b.txt"]
        python_only = ok(invoke(agents, ex, "files_find", {"pattern": "total", "ignore_case": True, "glob": "*.py"}))
        assert [m["path"] for m in python_only["matches"]] == ["src/a.py"]
        names = ok(invoke(agents, ex, "files_find", {"pattern": r"\.py$", "names_only": True}))
        assert names["matches"] == [{"path": "src/a.py"}]
        wrong = failed(invoke(agents, ex, "files_find", {"pattern": "total (so"}))
        assert wrong["kind"] == "invalid" and "literal" in wrong["error"]

    def test_files_come_in_from_the_chat_and_go_back_to_it(self, agents):
        ex = Chat(Records())
        orders = ex.file("orders.csv", "month,total\nJan,10\nFeb,20\n")
        taken = ok(invoke(agents, ex, "files_take", {"files": [orders], "into": "data"}))
        assert taken["taken"] == [{"path": "data/orders.csv", "bytes": 26}]
        assert sh(agents, ex, "tail -n +2 data/orders.csv | cut -d, -f2 | paste -sd+ | bc")["output"] == "30"
        twice = failed(invoke(agents, ex, "files_take", {"files": [orders], "into": "data"}))
        assert twice["kind"] == "conflict"
        ok(invoke(agents, ex, "files_take", {"files": [orders], "into": "data", "overwrite": True}))
        sh(agents, ex, "mkdir -p out && echo 'total,30' > out/summary.csv && cp data/orders.csv out/")
        given = ok(invoke(agents, ex, "files_give", {"paths": ["out/summary.csv", "out"]}))
        assert [f["filename"] for f in given["files"]] == ["summary.csv", "out.zip"]
        assert ex.files[given["files"][0]["file_ref"]]["content"] == b"total,30\n"
        zipped = zipfile.ZipFile(io.BytesIO(ex.files[given["files"][1]["file_ref"]]["content"]))
        assert sorted(zipped.namelist()) == ["orders.csv", "summary.csv"]
        absent = failed(invoke(agents, ex, "files_give", {"paths": ["nope.txt"]}))
        assert absent["kind"] == "not_found"

    def test_a_file_too_large_for_the_chat_is_named_not_dropped(self, agents):
        ex = Chat(Records())
        sh(agents, ex, "head -c 9000000 /dev/urandom > big.bin && echo small > small.txt")
        given = ok(invoke(agents, ex, "files_give", {"paths": ["big.bin", "small.txt"]}))
        assert [f["path"] for f in given["files"]] == ["small.txt"]
        assert given["not_returned"][0]["path"] == "big.bin" and "8.6 MB" in given["not_returned"][0]["why"]


class TestCommands:
    def test_a_command_runs_exactly_as_given_in_the_workspace(self, agents):
        ex = Chat(Records())
        command = """printf '%s\\n' "it's \\"quoted\\"" 'a|b' && echo two words | tr a-z A-Z; pwd | sed 's|.*/work/|work/|'"""
        result = sh(agents, ex, command)
        assert result["exit_code"] == 0 and result["timed_out"] is False and result["output_truncated"] is False
        assert result["output"] == 'it\'s "quoted"\na|b\nTWO WORDS\nwork/main'
        assert result["changed"] == {"created": [], "modified": [], "deleted": []}

    def test_a_failure_is_its_own_exit_code_and_words(self, agents):
        ex = Chat(Records())
        result = sh(agents, ex, "echo before; python3 -c 'import sys; print(1/0)'; echo after; exit 7")
        assert result["exit_code"] == 7 and "ZeroDivisionError" in result["output"]
        assert result["output"].startswith("before") and result["output"].endswith("after")

    def test_what_a_command_changed_is_named(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "keep.txt", "content": "1"}))
        ok(invoke(agents, ex, "files_write", {"path": "old.txt", "content": "1"}))
        result = sh(agents, ex, "echo 22 > keep.txt && rm old.txt && mkdir -p ledger/2026 && echo x > ledger/2026/jan.csv")
        assert result["changed"] == {"created": ["ledger/2026/jan.csv"], "modified": ["keep.txt"],
                                     "deleted": ["old.txt"]}
        assert result["saved"] is True and result["unsaved_changes"] is False

    def test_a_command_gets_a_clean_environment(self, agents, monkeypatch):
        monkeypatch.setenv("AGENT_ONLY_VALUE", "must-not-reach-a-command")
        ex = Chat(Records())
        result = sh(agents, ex, 'echo "${AGENT_ONLY_VALUE:-unset}"; echo "$HOME" | sed "s|.*/work/|work/|"; echo "$LANG"')
        assert result["output"] == "unset\nwork/main/.workbench/home\nC.UTF-8"

    def test_stdin_is_fed_to_the_command(self, agents):
        ex = Chat(Records())
        assert sh(agents, ex, "sort -n | head -2", stdin="3\n1\n2\n")["output"] == "1\n2"

    def test_a_command_past_its_time_is_ended_with_everything_it_started(self, agents):
        ex = Chat(Records())
        result = sh(agents, ex, "sleep 300 & echo $! > child.pid; echo started; sleep 300", timeout_seconds=1)
        assert result["timed_out"] is True and result["exit_code"] != 0 and "started" in result["output"]
        assert "shell_start" in result["note"] and result["seconds"] < 10
        after = sh(agents, ex, ALIVE)
        assert after["output"] == "gone"

    def test_what_a_finished_command_left_running_ends_with_it(self, agents):
        ex = Chat(Records())
        sh(agents, ex, "sleep 300 & echo $! > child.pid")
        assert sh(agents, ex, ALIVE)["output"] == "gone"

    def test_long_output_is_its_beginning_and_end_with_the_whole_in_a_log(self, agents):
        ex = Chat(Records())
        result = sh(agents, ex, "for i in $(seq 1 5000); do echo \"row $i of the report\"; done")
        assert result["output_truncated"] is True and result["output_bytes"] > 100_000
        assert result["output"].startswith("row 1 of the report") and result["output"].endswith("row 5000 of the report")
        assert "left out" in result["output"] and len(result["output"]) < 9000
        log = ok(invoke(agents, ex, "files_read", {"path": result["log"], "from_line": 2500, "max_lines": 1}))
        assert log["content"] == "row 2500 of the report\n" and log["total_lines"] == 5000

    def test_a_command_past_its_memory_fails_alone(self, agents, monkeypatch):
        monkeypatch.setenv("WORKBENCH_MEMORY_MIB", "96")
        ex = Chat(Records())
        result = sh(agents, ex, "python3 -c 'x = bytearray(400 * 1024 * 1024); print(len(x))'")
        assert result["exit_code"] != 0 and "MemoryError" in result["output"]
        assert sh(agents, ex, "echo still here")["output"] == "still here"

    def test_two_commands_in_one_workspace_take_turns(self, agents):
        import asyncio
        ex = Chat(Records())

        async def both():
            first = ex.invoke(agents[AGENT], "shell_run", {"command": "echo a >> log.txt; sleep 0.4; echo b >> log.txt"},
                              chat_level=2)
            second = ex.invoke(agents[AGENT], "shell_run", {"command": "echo c >> log.txt"}, chat_level=2)
            return await asyncio.gather(first, second)

        results = run(both())
        assert all(status == "success" and result["exit_code"] == 0 for result, status in results)
        assert (folder(agents[AGENT]) / "log.txt").read_text() in ("a\nb\nc\n", "c\na\nb\n")

    def test_running_a_command_waits_for_approval_in_a_chat_that_only_writes(self, agents):
        result = failed(invoke(agents, Chat(Records()), "shell_run", {"command": "echo hi"}, chat_level=1))
        assert result["kind"] == "refused"


class TestTheNetwork:
    @pytest.fixture
    def site(self):
        stub = WebStub().start()
        stub.page("/pkg", "the package", "text/plain")
        address = stands_for("pkg.example", stub._server)
        yield f"{address}/pkg"
        stub.stop()

    FETCH = "python3 -c \"import urllib.request; print(urllib.request.urlopen('{url}', timeout=10).read().decode())\""

    def test_a_command_has_no_network_of_its_own(self, agents, site):
        ex = Chat(Records())
        result = sh(agents, ex, self.FETCH.format(url=site))
        assert result["exit_code"] != 0 and "403" in result["output"] and "the package" not in result["output"]
        assert "hosts_opened" not in result

    def test_hosts_the_person_allowed_are_open_for_that_command(self, agents, site):
        shown = []

        def allow(hosts, purpose, code):
            shown.append((hosts, purpose, code))
            return True

        ex = Chat(Records(), ChatSinks(open=allow))
        command = self.FETCH.format(url=site)
        result = sh(agents, ex, command, hosts=["PKG.example"], purpose="Fetch the package list")
        assert result["exit_code"] == 0 and result["output"] == "the package" and result["hosts_opened"] == ["pkg.example"]
        # The person saw the very command that ran, and why.
        assert shown == [(["pkg.example"], "Fetch the package list", {"language": "bash", "text": command})]
        # Opened for that call alone: the next command, asking for nothing, reaches nothing.
        assert sh(agents, ex, command)["exit_code"] != 0

    def test_a_no_means_the_command_is_not_run(self, agents, site):
        ex = Chat(Records(), ChatSinks(open=lambda *_: False))
        result = failed(invoke(agents, ex, "shell_run", {"command": "touch ran.txt", "hosts": ["pkg.example"]}))
        assert result["kind"] == "refused" and "was not run" in result["error"]
        assert not (folder(agents[AGENT]) / "ran.txt").exists()
        wrong = failed(invoke(agents, ex, "shell_run", {"command": "true", "hosts": ["http://pkg.example/x"]}))
        assert wrong["kind"] == "invalid"

    def test_the_way_outs_address_never_leaves_in_what_a_command_printed(self, agents):
        ex = Chat(Records())
        result = sh(agents, ex, 'echo "proxy=$HTTPS_PROXY"; env | grep -ci proxy')
        assert result["output"].startswith("proxy=[hidden]") and "127.0.0.1" not in result["output"]
        log = ok(invoke(agents, ex, "files_read", {"path": result["log"]}))
        assert "127.0.0.1" not in log["content"] and "[hidden]" in log["content"]


class TestJobs:
    def test_a_job_is_started_checked_and_its_work_saved(self, agents):
        ex = Chat(Records())
        started = ok(invoke(agents, ex, "shell_start", {"command": "echo working; sleep 1.5; echo 42 > answer.txt; echo done"}))
        assert started["job"] == "job-1" and started["running"] is True
        time.sleep(0.4)
        early = ok(invoke(agents, ex, "shell_check", {"job": "job-1"}))
        assert early["running"] is True and "exit_code" not in early and "working" in early["output"]
        done = ok(invoke(agents, ex, "shell_check", {"job": "job-1", "wait_seconds": 20}))
        assert done["running"] is False and done["exit_code"] == 0 and done["stopped"] is False
        assert done["output"] == "working\ndone" and done["changed"]["created"] == ["answer.txt"]
        assert done["saved"] is True
        # Saved: a new process finds what the job made.
        assert ok(invoke(agents, ex, "files_read", {"path": "answer.txt"}, agent=again(agents)))["content"] == "42\n"

    def test_a_job_is_stopped_with_everything_it_started(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "shell_start", {"command": "sleep 300 & echo $! > child.pid; echo up; sleep 300"}))
        ok(invoke(agents, ex, "shell_check", {"job": "job-1", "wait_seconds": 1}))
        stopped = ok(invoke(agents, ex, "shell_stop", {"job": "job-1"}))
        assert stopped["running"] is False and stopped["stopped"] is True and "up" in stopped["output"]
        assert sh(agents, ex, ALIVE)["output"] == "gone"
        again_stopped = ok(invoke(agents, ex, "shell_stop", {"job": "job-1"}))
        assert again_stopped["running"] is False

    def test_an_unknown_job_and_too_many_jobs_are_refused(self, agents):
        ex = Chat(Records())
        unknown = failed(invoke(agents, ex, "shell_check", {"job": "job-9"}))
        assert unknown["kind"] == "not_found" and ".workbench/logs/" in unknown["error"]
        for _ in range(4):
            ok(invoke(agents, ex, "shell_start", {"command": "sleep 60"}))
        fifth = failed(invoke(agents, ex, "shell_start", {"command": "sleep 60"}))
        assert fifth["kind"] == "invalid" and "4 jobs are running" in fifth["error"]


class TestAWorkspaceOutlivesItsProcess:
    def test_open_says_what_is_there_and_what_the_sandbox_has(self, agents):
        ex = Chat(Records())
        opened = ok(invoke(agents, ex, "workspace_open", {"workspace": "Sales-2026"}))
        assert opened["workspace"] == "sales-2026" and opened["created"] is True and opened["restored"] is False
        assert opened["files"] == 0 and "python3" in opened["tools"] and opened["shell"] in ("bash", "sh")
        assert set(opened["tools"]).isdisjoint(opened["missing_tools"])
        listed = ok(invoke(agents, ex, "workspace_list", chat_level=0))
        assert listed["workspaces"] == [{"workspace": "sales-2026", "open": True, "files": 0, "bytes": 0}]
        wrong = failed(invoke(agents, ex, "workspace_open", {"workspace": "has spaces"}))
        assert wrong["kind"] == "invalid"

    def test_a_new_process_finds_the_files_the_last_one_left(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"workspace": "ledger", "path": "src/total.py",
                                              "content": "print(sum([1200, 34.5]))\n"}))
        ran = sh(agents, ex, "mkdir -p out && python3 src/total.py > out/total.txt && chmod +x src/total.py",
                 workspace="ledger")
        # Two saves, one after the write and one after the command: the first one's part is kept until
        # workspace_save clears it.
        assert ran["saved"] is True and ran["parts"] == 1 and len(parts_kept(ex)) == 2
        fresh = again(agents)
        assert not folder(fresh, "ledger").exists()
        opened = ok(invoke(agents, ex, "workspace_open", {"workspace": "ledger"}, agent=fresh))
        assert opened["restored"] is True and opened["created"] is False and opened["files"] == 2
        assert opened["top"] == ["out/", "src/"] and opened["saved_at"]
        assert (folder(fresh, "ledger") / "out" / "total.txt").read_text() == "1234.5\n"
        assert sh(agents, ex, "test -x src/total.py && echo executable", workspace="ledger")["output"] == "executable"

    def test_any_function_restores_the_workspace_it_names(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "note.txt", "content": "kept\n"}))
        read = ok(invoke(agents, ex, "files_read", {"path": "note.txt"}, chat_level=0, agent=again(agents)))
        assert read["content"] == "kept\n"

    def test_a_large_snapshot_is_cut_into_parts_and_put_back_whole(self, agents, monkeypatch):
        monkeypatch.setenv("WORKBENCH_PART_BYTES", "4096")
        ex = Chat(Records())
        made = sh(agents, ex, "head -c 30000 /dev/urandom > blob.bin && sha256sum blob.bin | cut -d' ' -f1")
        assert made["saved"] is True and made["parts"] >= 7 and made["snapshot_bytes"] > 30000
        parts = parts_kept(ex)
        assert len(parts) == made["parts"] and all(p["size"] <= 4096 for p in parts.values())
        assert sorted(p["name"] for p in parts.values())[:2] == ["main.001.part", "main.002.part"]
        record = next(iter(ex.provider.data["workspace"].values()))
        whole = b"".join(parts[ref]["content"] for ref in record["values"]["snapshot"]["parts"])
        assert hashlib.sha256(whole).hexdigest() == record["values"]["snapshot"]["sha256"]
        restored = ok(invoke(agents, ex, "shell_run", {"command": "sha256sum blob.bin | cut -d' ' -f1"},
                             agent=again(agents)))
        assert restored["output"] == made["output"]

    def test_a_save_after_a_change_deletes_nothing_and_workspace_save_clears_what_was_replaced(
            self, agents, monkeypatch):
        monkeypatch.setenv("WORKBENCH_PART_BYTES", "4096")
        ex = Chat(Records())
        sh(agents, ex, "head -c 20000 /dev/urandom > blob.bin")
        first = set(parts_kept(ex))
        second = sh(agents, ex, "head -c 9000 /dev/urandom > blob.bin")
        # The snapshot before is still there, and still named: nothing was deleted, so nobody was asked.
        assert second["saved"] is True and "save_note" not in second
        assert first <= set(parts_kept(ex)) and len(parts_kept(ex)) == len(first) + second["parts"]
        record = next(iter(ex.provider.data["workspace"].values()))
        assert sorted(record["values"]["snapshot"]["stale"]) == sorted(first)
        assert set(record["values"]["snapshot"]["parts"]) == set(parts_kept(ex)) - first
        # Nothing changed, nothing saved again.
        before = set(parts_kept(ex))
        ok(invoke(agents, ex, "files_read", {"path": ".workbench/logs/run-0001.log"}))
        assert sh(agents, ex, "true")["saved"] is True and set(parts_kept(ex)) == before
        # Asked for by name, a save clears every part of the snapshots before it.
        kept = ok(invoke(agents, ex, "workspace_save"))
        assert kept["saved"] is True and len(parts_kept(ex)) == kept["parts"] and "save_note" not in kept
        record = next(iter(ex.provider.data["workspace"].values()))
        assert record["values"]["snapshot"]["stale"] == []
        assert set(record["values"]["snapshot"]["parts"]) == set(parts_kept(ex))

    def test_only_the_two_functions_that_delete_declare_it(self, agents):
        deleting = {f["id"] for f in agents[AGENT].manifest["functions"]
                    if "record.delete:snapshot_part" in (f.get("calls") or [])}
        assert deleting == {"workspace_save", "workspace_delete"}

    def test_a_workspace_restores_from_its_newest_snapshot_whatever_older_parts_are_still_kept(self, agents):
        ex = Chat(Records())
        sh(agents, ex, "echo one > a.txt")
        sh(agents, ex, "echo two > a.txt")
        sh(agents, ex, "echo three > a.txt")
        assert len(parts_kept(ex)) == 3
        later = again(agents)
        read = ok(invoke(agents, ex, "files_read", {"path": "a.txt"}, agent=later))
        assert "three" in json.dumps(read) and "two" not in json.dumps(read)

    def test_many_old_parts_are_said_so(self, agents):
        ex = Chat(Records())
        notes = [sh(agents, ex, f"echo {number} > n.txt").get("save_note", "") for number in range(42)]
        assert notes[39] == "" and "40 parts of earlier snapshots" in notes[40] and "workspace_save" in notes[40]

    def test_a_snapshot_that_does_not_match_its_checksum_is_not_unpacked(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"path": "note.txt", "content": "kept\n"}))
        part = next(iter(parts_kept(ex).values()))
        part["content"] = part["content"][:-20] + bytes(20)
        fresh = again(agents)
        result = failed(invoke(agents, ex, "files_read", {"path": "note.txt"}, agent=fresh))
        assert result["kind"] == "failed" and "checksum" in result["error"]
        assert not (folder(fresh) / "note.txt").exists()

    def test_what_is_rebuilt_is_left_out_of_a_snapshot_and_said(self, agents):
        ex = Chat(Records())
        result = sh(agents, ex, "mkdir -p node_modules/x src/__pycache__ && echo big > node_modules/x/i.js "
                                "&& echo c > src/__pycache__/a.pyc && echo code > src/a.py && ln -s /tmp link")
        assert result["left_out"] == ["link/", "node_modules/", "src/__pycache__/"]
        fresh = again(agents)
        listed = ok(invoke(agents, ex, "files_list", {"depth": 3}, agent=fresh))
        assert [e["path"] for e in listed["entries"]] == ["src/", "src/a.py"]

    def test_a_large_workspace_is_saved_when_asked_not_after_every_change(self, agents, monkeypatch):
        monkeypatch.setenv("WORKBENCH_AUTOSAVE_BYTES", "1000")
        ex = Chat(Records())
        written = ok(invoke(agents, ex, "files_write", {"path": "data.txt", "content": "x" * 5000}))
        assert written["saved"] is False and written["unsaved_changes"] is True and "workspace_save" in written["save_note"]
        assert parts_kept(ex) == {}
        saved = ok(invoke(agents, ex, "workspace_save"))
        assert saved["saved"] is True and saved["files"] == 1 and saved["bytes"] == 5000 and len(parts_kept(ex)) == 1

    def test_a_workspace_too_large_to_keep_says_so_and_keeps_working(self, agents, monkeypatch):
        monkeypatch.setenv("WORKBENCH_SNAPSHOT_BYTES", "2000")
        ex = Chat(Records())
        result = sh(agents, ex, "head -c 20000 /dev/urandom > blob.bin; echo made")
        assert result["output"] == "made" and result["saved"] is False and result["unsaved_changes"] is True
        assert "was not saved" in result["save_note"] and parts_kept(ex) == {}

    def test_two_chats_in_one_workspace_do_not_silently_overwrite_each_other(self, agents):
        ex, other = Chat(Records()), again(agents)
        ok(invoke(agents, ex, "files_write", {"path": "a.txt", "content": "from the first chat\n"}))
        theirs = ok(invoke(agents, ex, "files_write", {"path": "b.txt", "content": "from the second\n"}, agent=other))
        assert theirs["saved"] is True
        mine = ok(invoke(agents, ex, "files_write", {"path": "c.txt", "content": "from the first again\n"}))
        assert mine["saved"] is False and mine["unsaved_changes"] is True and "another chat" in mine["save_note"]
        # What the second chat saved is still what is kept.
        assert ok(invoke(agents, ex, "files_list", agent=again(agents)))["files"] == 2
        # Said on purpose, this chat's files replace it, and the replaced snapshot's parts go.
        kept = ok(invoke(agents, ex, "workspace_save"))
        assert kept["saved"] is True and len(parts_kept(ex)) == kept["parts"]
        found = ok(invoke(agents, ex, "files_list", agent=again(agents)))
        assert [e["path"] for e in found["entries"]] == ["a.txt", "c.txt"]

    def test_a_mistyped_workspace_says_it_is_new(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"workspace": "ledger", "path": "a.txt", "content": "a"}))
        result = failed(invoke(agents, ex, "files_read", {"workspace": "legder", "path": "a.txt"}))
        assert result["kind"] == "not_found" and "new and empty" in result["error"] and "workspace_list" in result["error"]
        there = failed(invoke(agents, ex, "files_read", {"workspace": "ledger", "path": "b.txt"}))
        assert "new and empty" not in there["error"]

    def test_workspaces_are_apart_and_listed(self, agents):
        ex = Chat(Records())
        ok(invoke(agents, ex, "files_write", {"workspace": "a", "path": "only-a.txt", "content": "a"}))
        ok(invoke(agents, ex, "files_write", {"workspace": "b", "path": "only-b.txt", "content": "bb"}))
        assert [e["path"] for e in ok(invoke(agents, ex, "files_list", {"workspace": "a"}))["entries"]] == ["only-a.txt"]
        listed = ok(invoke(agents, ex, "workspace_list"))
        assert [(w["workspace"], w["files"], w["bytes"]) for w in listed["workspaces"]] == [("a", 1, 1), ("b", 1, 2)]
        assert all(w["saved_at"] for w in listed["workspaces"])

    def test_a_workspace_is_deleted_only_on_the_persons_word(self, agents):
        asked = []

        def kept(text, choices, expects):
            asked.append((text, choices))
            return None

        ex = Chat(Records(), ChatSinks(ask=kept))
        ok(invoke(agents, ex, "files_write", {"workspace": "scratch", "path": "a.txt", "content": "a"}))
        result = ok(invoke(agents, ex, "workspace_delete", {"workspace": "scratch"}))
        assert result["deleted"] is False and asked[0][1] == ["Delete it", "Keep it"] and "for good" in asked[0][0]
        assert (folder(agents[AGENT], "scratch") / "a.txt").exists() and len(parts_kept(ex)) == 1
        ex.sinks.ask = lambda *_: "Delete it"
        gone = ok(invoke(agents, ex, "workspace_delete", {"workspace": "scratch"}))
        assert gone == {"workspace": "scratch", "deleted": True, "parts_deleted": 1}
        assert not folder(agents[AGENT], "scratch").exists() and parts_kept(ex) == {}
        assert ex.provider.data["workspace"] == {}
        absent = failed(invoke(agents, ex, "workspace_delete", {"workspace": "scratch"}))
        assert absent["kind"] == "not_found"


class TestAJobInSeveralSteps:
    def test_a_ledger_is_built_run_fixed_and_carried_into_a_new_process(self, agents):
        """A task end to end: files that stay between calls, a program run as written, a failure fixed in place,
        and the work still there in a new process."""
        ex = Chat(Records())
        seed = ("import csv, random\nrandom.seed(7)\nrows = []\n"
                "for n in range(1, 31):\n"
                "    rows.append([f'INV-{n:03d}', random.choice(['paid', 'void', 'paid']), f'{random.randint(100, 99999) / 100:.2f}'])\n"
                "rows += rows[:5]\n"
                "with open('invoices.csv', 'w', newline='') as out:\n"
                "    csv.writer(out).writerows([['id', 'status', 'amount'], *rows])\n")
        ok(invoke(agents, ex, "files_write", {"workspace": "vault", "path": "seed.py", "content": seed}))
        assert sh(agents, ex, "python3 seed.py && wc -l < invoices.csv", workspace="vault")["output"] == "36"
        pipeline = ("import csv, pathlib\nfrom decimal import Decimal\n"
                    "seen, total = set(), Decimal('0')\n"
                    "for row in csv.DictReader(open('invoices.csv')):\n"
                    "    if row['id'] in seen or row['status'] != 'paid':\n        continue\n"
                    "    seen.add(row['id'])\n    total += Decimal(row['amount'])\n"
                    "pathlib.Path('ledger').mkdir()\n"
                    "pathlib.Path('ledger/summary.txt').write_text(f'{len(seen)} invoices, total {totl}\\n')\n")
        ok(invoke(agents, ex, "files_write", {"workspace": "vault", "path": "pipeline.py", "content": pipeline}))
        broken = sh(agents, ex, "python3 pipeline.py", workspace="vault")
        assert broken["exit_code"] == 1 and "NameError" in broken["output"] and "totl" in broken["output"]
        ok(invoke(agents, ex, "files_edit", {"workspace": "vault", "path": "pipeline.py", "old": "{totl}", "new": "{total}"}))
        fixed = sh(agents, ex, "rm -rf ledger && python3 pipeline.py && cat ledger/summary.txt", workspace="vault")
        assert fixed["exit_code"] == 0 and fixed["changed"]["created"] == ["ledger/summary.txt"]
        # The same answer, worked out here from the file the seed made.
        import csv
        from decimal import Decimal
        rows = list(csv.DictReader((folder(agents[AGENT], "vault") / "invoices.csv").open()))
        paid = {row["id"]: Decimal(row["amount"]) for row in rows if row["status"] == "paid"}
        assert fixed["output"] == f"{len(paid)} invoices, total {sum(paid.values())}"
        carried = ok(invoke(agents, ex, "files_read", {"workspace": "vault", "path": "ledger/summary.txt"},
                            agent=again(agents)))
        assert carried["content"].strip() == fixed["output"]
