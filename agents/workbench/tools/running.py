"""One command, run exactly as it was given, in a workspace's folder.

The command is the chat's model's, word for word: handed to the shell with ``-c`` and nothing added, changed or
wrapped. It is a process of its own and is given as little as it needs, the way the official Code agent gives a
program (its ``workspace.py``, whose limits and guard these are):

- **A clean environment.** ``PATH``, a home and a temp folder of the workspace's own (under ``.workbench/``), the
  way out (the proxy variables), where the packages this agent carries are, and what Python needs to print UTF-8.
  Nothing else of the agent's own environment reaches it.
- **Limits** (``resource.setrlimit``, set in the child before it starts): its memory, the size of a file it
  writes, its open files and its processes. A command past its memory fails alone.
- **A group of its own**, ended whole when the command ends, times out or is cancelled, so nothing it started is
  left running after a call that waited for it.
- **The agent itself is not dumpable**, so a command cannot read the agent's environment or memory through /proc.
- **No network** unless the person opened hosts for the call: the sandbox's one way out refuses every other host.

What it printed goes to a log in the workspace (``.workbench/logs/``), whole. What is answered is its beginning
and its end, where the answer and the error are, with the way out's address taken out: that address may carry
this worker's pass, which is nobody's to read.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .bench import Loaded, Tree, changed

PROXY_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy",
               "no_proxy")
#: Where the packages this agent carries are: ``site/`` at the program's root (publish/build.py). In the tests,
#: where there is none, the interpreter's own.
SITE = Path(__file__).resolve().parents[3] / "site"
#: What is answered of what a command printed: its beginning and its end.
HEAD_CHARS = 2000
TAIL_CHARS = 6000
#: The most a call's text may be as it is sent: a message is one line of at most 1 MiB, and text outside ASCII is
#: sent six bytes a character.
TEXT_BYTES = 400_000
LOGS_KEPT = 40
#: What a person looks for first in a sandbox; reported when a workspace is opened.
TOOLS = ("python3", "pip", "bash", "git", "node", "npm", "gcc", "make", "curl", "zip", "unzip", "tar", "sqlite3")


def unguarded() -> None:
    """The agent's process made not dumpable, once. Linux only; elsewhere nothing."""
    if unguarded.done or not sys.platform.startswith("linux"):
        return
    unguarded.done = True
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE, 0
    except (OSError, AttributeError):
        pass


unguarded.done = False


class Limits:
    """What a command may use. Each can be changed by the agent's environment: WORKBENCH_MEMORY_MIB,
    WORKBENCH_FILE_MIB."""

    #: The sandbox gives a process 1 GiB by default: the command's share leaves the agent room.
    MEMORY_MIB = 640
    FILE_MIB = 256
    FILES_OPEN = 1024
    PROCESSES = 256

    def __init__(self):
        self.memory = self._mib("WORKBENCH_MEMORY_MIB", self.MEMORY_MIB)
        self.file = self._mib("WORKBENCH_FILE_MIB", self.FILE_MIB)

    @staticmethod
    def _mib(name: str, default: int) -> int:
        try:
            return max(16, int(os.environ.get(name) or default)) * 1024 * 1024
        except ValueError:
            return default * 1024 * 1024

    def apply(self) -> None:
        """In the child, between fork and exec: only system calls, nothing that takes a lock."""
        import resource

        for limit, value in ((resource.RLIMIT_DATA, self.memory), (resource.RLIMIT_FSIZE, self.file),
                             (resource.RLIMIT_NOFILE, self.FILES_OPEN), (resource.RLIMIT_NPROC, self.PROCESSES),
                             (resource.RLIMIT_CORE, 0)):
            try:
                soft, hard = resource.getrlimit(limit)
                value = value if hard == resource.RLIM_INFINITY else min(value, hard)
                resource.setrlimit(limit, (value, value))
            except (ValueError, OSError):
                pass


def shell() -> str:
    return shutil.which("bash") or shutil.which("sh") or "/bin/sh"


def tools() -> dict[str, bool]:
    return {name: shutil.which(name) is not None for name in TOOLS}


def environment(space: Loaded) -> dict[str, str]:
    """All a command is given."""
    home = space.internal / "home"
    return {
        "PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home),
        "TMPDIR": str(space.internal / "tmp"),
        "WORKSPACE": str(space.folder),
        "MPLCONFIGDIR": str(home / ".matplotlib"),
        "MPLBACKEND": "Agg",
        "LANG": "C.UTF-8",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "PIP_NO_INPUT": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        **({"PYTHONPATH": str(SITE)} if SITE.is_dir() else {}),
        **{name: value for name, value in os.environ.items() if name.startswith("PIP_")},
        **{name: os.environ[name] for name in PROXY_NAMES if os.environ.get(name)},
    }


def hidden() -> list[str]:
    """What never leaves in anything a command printed or wrote: the way out's address, which may carry its pass.
    Longest first, so a part never leaves the rest of a whole."""
    found = []
    for name in PROXY_NAMES:
        address = os.environ.get(name) or ""
        if address and "://" in address:
            found += [address, urlsplit(address).password or ""]
    return sorted({value for value in found if value}, key=len, reverse=True)


def hide(text: str) -> str:
    for value in hidden():
        text = text.replace(value, "[hidden]")
    return text


def sent_size(text: str) -> int:
    return len(json.dumps(text))


def fit(text: str, most: int = TEXT_BYTES, keep_end: bool = False) -> str:
    """As much of ``text`` as takes at most ``most`` bytes in a message: its start, or its end."""
    size = sent_size(text)
    while size > most and text:
        keep = max(0, int(len(text) * most / size * 0.97))
        text = text[len(text) - keep:] if keep_end else text[:keep]
        size = sent_size(text)
    return text


def printed(log: Path) -> dict[str, Any]:
    """What a command printed, as it is answered: its beginning and its end, and how much there was."""
    try:
        size = log.stat().st_size
        with open(log, "rb") as said:
            if size > (HEAD_CHARS + TAIL_CHARS) * 6:
                head = said.read(HEAD_CHARS * 4)
                said.seek(max(0, size - TAIL_CHARS * 4))
                tail = said.read()
                raw, split = None, (head, tail)
            else:
                raw, split = said.read(), None
    except OSError:
        return {"output": "", "output_bytes": 0, "output_truncated": False}
    if split is not None:
        head, tail = (hide(part.decode("utf-8", "replace")) for part in split)
        text = (head[:HEAD_CHARS] + f"\n… ({size:,} bytes printed in all; the middle is left out) …\n"
                + tail[-TAIL_CHARS:])
        cut = True
    else:
        text = hide(raw.decode("utf-8", "replace"))
        cut = len(text) > HEAD_CHARS + TAIL_CHARS
        if cut:
            left = len(text) - HEAD_CHARS - TAIL_CHARS
            text = text[:HEAD_CHARS] + f"\n… ({left:,} characters left out) …\n" + text[-TAIL_CHARS:]
    held = fit(text.strip("\n"), keep_end=True)
    return {"output": held, "output_bytes": size, "output_truncated": cut or len(held) < len(text.strip("\n"))}


def end(process) -> None:
    """The command's whole group ended."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError, AttributeError):
        try:
            process.kill()
        except (OSError, ProcessLookupError):
            pass


def log_for(space: Loaded) -> Path:
    """A new log's path, the oldest logs past ``LOGS_KEPT`` removed."""
    logs = space.internal / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    kept = sorted(logs.glob("run-*.log"))
    for old in kept[:max(0, len(kept) - LOGS_KEPT + 1)]:
        old.unlink(missing_ok=True)
    space.runs = max(space.runs, max((int(p.stem[4:]) for p in kept if p.stem[4:].isdigit()), default=0)) + 1
    return logs / f"run-{space.runs:04d}.log"


async def started(space: Loaded, command: str, log: Path, stdin: str | None = None):
    unguarded()
    said = open(log, "wb")
    try:
        process = await asyncio.create_subprocess_exec(
            shell(), "-c", command, cwd=str(space.folder), env=environment(space),
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=said, stderr=asyncio.subprocess.STDOUT,
            **({"start_new_session": True, "preexec_fn": Limits().apply} if os.name != "nt" else {}))
    finally:
        said.close()
    if stdin is not None:
        try:
            process.stdin.write(stdin.encode("utf-8"))
            await process.stdin.drain()
            process.stdin.close()
        except (OSError, ConnectionError):
            pass
    return process


async def run(space: Loaded, command: str, seconds: float, stdin: str | None = None) -> dict[str, Any]:
    """The command run to its end or to ``seconds``: how it ended, what it printed, and what it changed."""
    before = (await asyncio.to_thread(Tree, space.folder)).listing()
    log, began, timed_out = log_for(space), time.monotonic(), False
    process = await started(space, command, log, stdin)
    try:
        await asyncio.wait_for(process.wait(), seconds)
    except asyncio.TimeoutError:
        timed_out = True
    except asyncio.CancelledError:
        end(process)
        raise
    finally:
        # Whatever it started and left behind ends with it: a call that waited leaves nothing running.
        end(process)
    await process.wait()
    after = (await asyncio.to_thread(Tree, space.folder)).listing()
    return {"exit_code": process.returncode if process.returncode is not None else -1, "timed_out": timed_out,
            "seconds": round(time.monotonic() - began, 2), **printed(log),
            "log": f"{space.internal.name}/logs/{log.name}", "changed": changed(before, after)}


class Job:
    """A command left running after the call that started it."""

    def __init__(self, job_id: str, space: Loaded, command: str, process, log: Path, before: dict):
        self.id, self.space, self.command, self.process, self.log, self.before = job_id, space, command, process, log, before
        self.began = time.monotonic()
        self.ended_after: float | None = None
        self.stopped = False
        self.reported = False

    @property
    def running(self) -> bool:
        return self.process.returncode is None

    async def state(self) -> dict[str, Any]:
        if not self.running and self.ended_after is None:
            self.ended_after = time.monotonic() - self.began
            end(self.process)
        out: dict[str, Any] = {"job": self.id, "workspace": self.space.name, "running": self.running,
                               "seconds": round(self.ended_after if self.ended_after is not None
                                                else time.monotonic() - self.began, 2),
                               **printed(self.log), "log": f"{self.space.internal.name}/logs/{self.log.name}"}
        if not self.running:
            after = (await asyncio.to_thread(Tree, self.space.folder)).listing()
            out.update({"exit_code": self.process.returncode, "stopped": self.stopped,
                        "changed": changed(self.before, after)})
        return out
