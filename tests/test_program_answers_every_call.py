"""Every call gets its answer, however fast its function returns.

``standard/program.py`` records a call as running, and removes that record when the call is answered, under one
lock, so an answer cannot arrive before its call has been recorded. This test sends many calls that return at
once and checks that each one is answered.
"""

import json
import os
import subprocess
import sys
import threading
import time

from tests.harness import REPOSITORY, ROOT

CALLS = 1500
START = ("import sys, yaml; sys.path.insert(0, {repository!r}); from standard import Program; "
         "Program(yaml.safe_load(open({manifest!r}, encoding='utf-8'))).run()")


def test_calls_that_return_at_once_are_all_answered(tmp_path):
    start = START.format(repository=str(REPOSITORY), manifest=str(ROOT / "web_tools" / "manifest.yaml"))
    program = subprocess.Popen([sys.executable, "-I", "-c", start], cwd=tmp_path, text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        # One processor is where the two threads trade places most: pin the program to one where that can be done.
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(program.pid, {sorted(os.sched_getaffinity(program.pid))[0]})
        assert json.loads(program.stdout.readline())["body"]["type"] == "ready"
        answered: set[str] = set()

        def read():
            for line in program.stdout:
                body = json.loads(line)["body"]
                if body["type"] in ("result", "error") and body["data"].get("call"):
                    answered.add(body["data"]["call"])

        threading.Thread(target=read, daemon=True).start()
        for number in range(CALLS):
            # web_extract with neither a schema nor a prompt refuses at once, having awaited nothing.
            call = {"function": "web_extract", "inputs": {"url": "https://example.com"}}
            program.stdin.write(json.dumps({"_id": f"c{number}", "body": {"type": "call", "data": call}}) + "\n")
        program.stdin.flush()
        deadline = time.time() + 30
        while len(answered) < CALLS and time.time() < deadline:
            time.sleep(0.05)
        assert len(answered) == CALLS, f"{CALLS - len(answered)} of {CALLS} calls were never answered"
    finally:
        program.kill()
        program.wait()
