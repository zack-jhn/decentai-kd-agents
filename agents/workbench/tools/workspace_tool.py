"""The workspaces themselves: opened, saved, listed and deleted.

Every other function opens the workspace it names by itself, so ``workspace_open`` is never required. It is where
to start all the same: it says whether the workspace was restored from its snapshot, what it holds, and which
commands the sandbox has.
"""

from __future__ import annotations

import asyncio
import sys

from standard import ToolBase

from .bench import Refused, Tree
from .running import end, shell, tools

DELETE, KEEP = "Delete it", "Keep it"


class WorkspaceTool(ToolBase):
    id = "workspace"

    @property
    def bench(self):
        return self.agent.bench

    async def open(self, call):
        try:
            space = await self.bench.open(call, call.inputs.get("workspace"))
        except Refused as refused:
            return refused.answer()
        if not space.ref:
            # A workspace is the person's from the moment it is opened: listed, though nothing is saved in it yet.
            space.ref = await call.records.create("workspace", {"name": space.name, "files": 0, "bytes": 0})
            space.seen = ""
        tree = await asyncio.to_thread(Tree, space.folder)
        top = sorted({name.split("/", 1)[0] + ("/" if "/" in name else "") for name, _, _ in tree.files}
                     | {folder.split("/", 1)[0] + "/" for folder in tree.folders})
        result = {"workspace": space.name, "created": space.created, "restored": space.restored,
                  "files": len(tree.files), "bytes": tree.bytes, "top": top[:60],
                  "python": ".".join(map(str, sys.version_info[:3])), "shell": shell().rsplit("/", 1)[-1],
                  "tools": [name for name, there in tools().items() if there],
                  "missing_tools": [name for name, there in tools().items() if not there]}
        if space.saved_at:
            result["saved_at"] = space.saved_at
        return result, "success"

    async def save(self, call):
        try:
            space = await self.bench.open(call, call.inputs.get("workspace"))
        except Refused as refused:
            return refused.answer()
        async with space.busy:
            saved = await self.bench.save(call, space, force=True)
        tree = await asyncio.to_thread(Tree, space.folder)
        return {"workspace": space.name, "files": len(tree.files), "bytes": tree.bytes, **saved}, "success"

    async def list(self, call):
        found = []
        for record in await call.records.list("workspace"):
            fields = record["fields"]
            name = str(fields.get("name") or "")
            row = {"workspace": name, "open": name in self.bench.loaded,
                   "files": int(fields.get("files") or 0), "bytes": int(fields.get("bytes") or 0)}
            if fields.get("saved_at"):
                row["saved_at"] = str(fields["saved_at"])
            found.append(row)
        return {"workspaces": sorted(found, key=lambda w: w["workspace"]), "count": len(found)}, "success"

    async def delete(self, call):
        try:
            name = self.bench.named(call.inputs.get("workspace"))
        except Refused as refused:
            return refused.answer()
        if not await call.records.list("workspace", {"name": name}) and name not in self.bench.loaded:
            return {"error": f"There is no workspace '{name}'.", "kind": "not_found"}, "error"
        # A question before anything is removed; no answer keeps it.
        answer = await call.ask(f"Delete the workspace '{name}' for good? Its files and its saved snapshot go, and "
                                f"cannot be brought back.", choices=[DELETE, KEEP])
        if str(answer or "").strip() != DELETE:
            return {"workspace": name, "deleted": False,
                    "note": "Kept: the person did not say to delete it."}, "success"
        for job in list(self.agent.tool("shell").jobs.values()):
            if job.space.name == name and job.running:
                job.stopped = True
                end(job.process)
        deleted, left = await self.bench.forget(call, name)
        if left:
            return {"error": f"{left} parts of the snapshot of '{name}' could not be deleted, so the workspace was "
                             f"kept: {deleted} parts were removed. Try again, or remove it on the agent's records.",
                    "kind": "refused"}, "error"
        return {"workspace": name, "deleted": True, "parts_deleted": deleted}, "success"
