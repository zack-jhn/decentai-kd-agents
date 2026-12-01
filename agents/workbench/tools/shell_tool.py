"""Commands in a workspace: one that is waited for, and ones left running.

    shell_run    a command run to its end, exactly as given: exit code, what it printed, what it changed
    shell_start  a long command started and left running: answers at once with a job
    shell_check  where a job stands, waiting a little for it if asked
    shell_stop   a job ended

A command that needs a site names its hosts. The platform then shows the person the command and the hosts, and
only a yes opens them, for that call alone (``network.open``); a no means the command is not run. A job left
running has no network: the hosts a call opened close when the call ends.

A job lives in this process. The platform ends a process that has had no call for 12 minutes, and a job with it:
check on a job within that time, and what it printed so far is in its log either way.
"""

from __future__ import annotations

import asyncio
import re
import time

from standard import ResourceDenied, ToolBase

from .bench import Refused, Tree
from .running import Job, end, log_for, run, started

HOST = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d{1,5})?$")
JOBS_MOST = 4
#: How long a job may run before it is ended, whatever it is doing.
JOB_SECONDS = 3600.0


class ShellTool(ToolBase):
    id = "shell"

    def __init__(self, agent):
        super().__init__(agent)
        self.jobs: dict[str, Job] = {}
        self.count = 0

    @property
    def bench(self):
        return self.agent.bench

    async def run(self, call):
        given = call.inputs
        command = str(given["command"])
        if not command.strip():
            return {"error": "command is empty.", "kind": "invalid"}, "error"
        seconds = float(given.get("timeout_seconds") or 120)
        hosts = [str(h).strip().lower() for h in given.get("hosts") or [] if str(h).strip()]
        wrong = [h for h in hosts if not HOST.match(h)]
        if wrong:
            return {"error": f"hosts names sites by name, with a port where it is not the web's (pypi.org, "
                             f"db.example.com:5432): not {', '.join(wrong)}.", "kind": "invalid"}, "error"
        try:
            space = await self.bench.open(call, given.get("workspace"))
        except Refused as refused:
            return refused.answer()
        opened: list[str] = []
        if hosts:
            why = str(given.get("purpose") or "").strip() or f"Run a command in the workspace '{space.name}'."
            try:
                opened = await call.open(hosts, why, command, "bash")
            except ResourceDenied as refused:
                return {"error": f"The hosts were not opened, so the command was not run: {refused}",
                        "kind": refused.code or "refused"}, "error"
        async with space.busy:
            await call.progress(f"Running in '{space.name}': {' '.join(command.split())[:120]}")
            ran = await run(space, command, seconds, given.get("stdin"))
            saved = await self.bench.save(call, space)
        result = {"workspace": space.name, **ran, **saved}
        if opened:
            result["hosts_opened"] = opened
        if ran["timed_out"]:
            result["note"] = (f"The command was ended after {int(seconds)} seconds, with everything it started. "
                              f"What it printed until then is in the log. For a long command, use shell_start.")
        return result, "success"

    async def start(self, call):
        given = call.inputs
        command = str(given["command"])
        if not command.strip():
            return {"error": "command is empty.", "kind": "invalid"}, "error"
        running = [job for job in self.jobs.values() if job.running]
        if len(running) >= JOBS_MOST:
            return {"error": f"{JOBS_MOST} jobs are running already ({', '.join(j.id for j in running)}): stop one, "
                             f"or wait for one to end.", "kind": "invalid"}, "error"
        try:
            space = await self.bench.open(call, given.get("workspace"))
        except Refused as refused:
            return refused.answer()
        before = (await asyncio.to_thread(Tree, space.folder)).listing()
        log = log_for(space)
        process = await started(space, command, log)
        self.count += 1
        job = Job(f"job-{self.count}", space, command, process, log, before)
        self.jobs[job.id] = job
        asyncio.get_running_loop().call_later(JOB_SECONDS, self._expire, job)
        return {"job": job.id, "workspace": space.name, "running": True, "log": f"{space.internal.name}/logs/{log.name}",
                "note": "Started. Call shell_check with this job to see how it is doing; it has no network, and it "
                        "ends with this agent's process if nothing calls the agent for 12 minutes."}, "success"

    @staticmethod
    def _expire(job: Job) -> None:
        if job.running:
            job.stopped = True
            end(job.process)

    def _job(self, given) -> Job:
        job = self.jobs.get(str(given))
        if job is None:
            known = ", ".join(self.jobs) or "none"
            raise Refused(f"There is no job {given} in this process (its jobs: {known}). A job ends with the "
                          f"process: its log is still in its workspace, under .workbench/logs/.", "not_found")
        return job

    async def check(self, call):
        given = call.inputs
        try:
            job = self._job(given["job"])
        except Refused as refused:
            return refused.answer()
        wait, began = float(given.get("wait_seconds") or 0), time.monotonic()
        while job.running and time.monotonic() - began < wait:
            try:
                await asyncio.wait_for(asyncio.shield(job.process.wait()), min(1.0, wait))
            except asyncio.TimeoutError:
                pass
        return await self._reported(call, job), "success"

    async def stop(self, call):
        try:
            job = self._job(call.inputs["job"])
        except Refused as refused:
            return refused.answer()
        if job.running:
            job.stopped = True
            end(job.process)
            await job.process.wait()
        return await self._reported(call, job), "success"

    async def _reported(self, call, job: Job) -> dict:
        """Where the job stands; and, the first time it is seen to have ended, the workspace saved with what it
        made."""
        state = await job.state()
        if not job.running and not job.reported:
            job.reported = True
            async with job.space.busy:
                state.update(await self.bench.save(call, job.space))
        return state

    async def close(self) -> None:
        for job in self.jobs.values():
            if job.running:
                end(job.process)
