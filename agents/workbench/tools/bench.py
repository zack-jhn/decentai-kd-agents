"""The workspaces of one chat: a folder each in the program's home, kept between calls, and saved to the person's
records so that it outlives the process.

**Where it lives.** A workspace is ``work/<name>/`` in the home. The platform ends a process that has had no call
for 12 minutes, and the standard promises nothing about the home after that (STANDARD.md §1, §2), so the folder is
treated as lost with the process. What lasts is the snapshot.

**The snapshot.** After every call that changed the folder, it is zipped and kept as file records, with a data
record naming it. A file record is at most 8 MiB less 64 KiB, so a zip larger than one part is cut into parts of
``PART_BYTES`` each, kept in order, with the whole zip's SHA-256 beside them. Opening a workspace whose folder is
not there puts the parts back together, checks the hash, and unpacks. A zip that does not match its hash is not
unpacked: a workspace half restored is worse than one that says it could not be.

**What a snapshot leaves out.** What is rebuilt, not written: ``__pycache__``, ``node_modules``, virtual
environments and tool caches; the workspace's own ``.workbench/`` (logs, a home and a temp folder for commands);
and links, which could point anywhere. Each is named in ``left_out`` when it is there.

**Paths.** Every path a function is given is relative to the workspace and must stay in it, links followed: no
``..``, nothing absolute, nothing that resolves outside.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import stat
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from standard import ResourceDenied
from standard.http import human_size

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
INTERNAL = ".workbench"
#: Folders a snapshot leaves out: rebuilt by a command, never written by hand.
REBUILT = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", "node_modules", ".venv", "venv"}
#: One part of a snapshot: under what a file record may be. The tests cut smaller, to split without megabytes.
PART_BYTES = max(1024, int(os.environ.get("WORKBENCH_PART_BYTES") or 7 * 1024 * 1024))
#: The most a snapshot's zip may be, and the most a folder may be for it to be saved after every change.
SNAPSHOT_MOST = int(os.environ.get("WORKBENCH_SNAPSHOT_BYTES") or 512 * 1024 * 1024)
AUTOSAVE_MOST = int(os.environ.get("WORKBENCH_AUTOSAVE_BYTES") or 64 * 1024 * 1024)
#: From this many parts of earlier snapshots still kept, a save says so.
STALE_SAID = 40
FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Refused(Exception):
    """What a function answers instead of doing what was asked: its words, and a kind the assistant reads."""

    def __init__(self, message: str, kind: str = "invalid", **more: Any):
        super().__init__(message)
        self.kind, self.more = kind, more

    def answer(self) -> tuple[dict[str, Any], str]:
        return {"error": str(self), "kind": self.kind, **self.more}, "error"


def inside(root: Path, given: Any, writing: bool = False) -> Path:
    """The path ``given`` names in the workspace at ``root``; refused when it would be anywhere else."""
    text = str(given or "").replace("\\", "/").strip()
    pure = PurePosixPath(text)
    if text.startswith(("/", "~")) or pure.is_absolute() or ".." in pure.parts:
        raise Refused(f"'{given}' is not a path in the workspace: paths are relative to it, with no '..'.")
    if writing and pure.parts[:1] == (INTERNAL,):
        raise Refused(f"{INTERNAL}/ is the workbench's own: its logs can be read, and nothing is written there.")
    path = root / pure
    if not path.resolve().is_relative_to(root.resolve()):
        raise Refused(f"'{given}' leads out of the workspace through a link.")
    return path


def relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() or "."


class Tree:
    """What a folder holds, as a snapshot sees it."""

    def __init__(self, root: Path):
        self.files: list[tuple[str, Path, os.stat_result]] = []
        self.folders: list[str] = []
        self.left_out: list[str] = []
        self.bytes = 0
        for current, folders, names in os.walk(root):
            here = Path(current)
            kept = []
            for folder in sorted(folders):
                path = here / folder
                if path.is_symlink() or folder in REBUILT or (here == root and folder == INTERNAL):
                    if folder != INTERNAL:
                        self.left_out.append(relative(root, path) + "/")
                    continue
                kept.append(folder)
                self.folders.append(relative(root, path))
            folders[:] = kept
            for name in sorted(names):
                path = here / name
                try:
                    found = path.lstat()
                except OSError:
                    continue
                if not stat.S_ISREG(found.st_mode):
                    self.left_out.append(relative(root, path))
                    continue
                self.files.append((relative(root, path), path, found))
                self.bytes += found.st_size

    @property
    def mark(self) -> str:
        """One value that changes when anything a snapshot holds changes."""
        seen = hashlib.sha256()
        for folder in self.folders:
            seen.update(f"d {folder}\n".encode())
        for name, _, found in self.files:
            seen.update(f"f {name} {found.st_size} {found.st_mtime_ns} {found.st_mode & 0o777}\n".encode())
        return seen.hexdigest()

    def listing(self) -> dict[str, tuple[int, int]]:
        return {name: (found.st_size, found.st_mtime_ns) for name, _, found in self.files}


def changed(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]], most: int = 40) -> dict[str, Any]:
    """What a command made, changed and removed, by path; the first ``most`` of each, with the count when more."""
    made = sorted(set(after) - set(before))
    gone = sorted(set(before) - set(after))
    edited = sorted(name for name in set(after) & set(before) if after[name] != before[name])
    out: dict[str, Any] = {"created": made[:most], "modified": edited[:most], "deleted": gone[:most]}
    more = max(0, len(made) - most) + max(0, len(edited) - most) + max(0, len(gone) - most)
    if more:
        out["more"] = more
    return out


def packed(root: Path, into: Path) -> Tree:
    """The folder zipped into ``into``: the same files make the same zip, whenever it is made."""
    tree = Tree(root)
    into.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(into, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for folder in tree.folders:
            info = zipfile.ZipInfo(folder + "/", FIXED_TIME)
            info.external_attr = (0o40755 << 16) | 0x10
            archive.writestr(info, b"")
        for name, path, found in tree.files:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.create_system = 3
            info.external_attr = (0o100000 | (found.st_mode & 0o777)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(path, "rb") as source, archive.open(info, "w", force_zip64=True) as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
    return tree


def unpacked(archive_path: Path, root: Path) -> int:
    """The zip unpacked into ``root``, each entry held to the folder; how many files it wrote."""
    count = 0
    with zipfile.ZipFile(archive_path) as archive:
        for info in archive.infolist():
            pure = PurePosixPath(info.filename)
            if pure.is_absolute() or ".." in pure.parts or not pure.parts:
                raise Refused(f"The snapshot holds a path that is not in the workspace: {info.filename}", "failed")
            target = root / pure
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, open(target, "wb") as written:
                shutil.copyfileobj(source, written, 1024 * 1024)
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                os.chmod(target, mode)
            count += 1
    return count


class Loaded:
    """One workspace this process holds: its folder, its record, and what was last saved of it."""

    def __init__(self, name: str, folder: Path):
        self.name, self.folder = name, folder
        self.ref = ""
        self.parts: list[str] = []
        #: Parts of earlier snapshots that could not be deleted when they were replaced.
        self.stale: list[str] = []
        self.saved_mark = ""
        self.saved_at = ""
        #: The checksum of the snapshot this process last saw kept: its own last save, or what it opened.
        self.seen = ""
        self.restored = False
        self.created = False
        #: One command or one write at a time in a workspace; reading goes on beside it.
        self.busy = asyncio.Lock()
        self.runs = 0

    @property
    def internal(self) -> Path:
        return self.folder / INTERNAL


class Bench:
    """Every workspace this process holds, by name."""

    def __init__(self):
        self.root = Path.cwd() / "work"
        self.loaded: dict[str, Loaded] = {}
        self.opening: dict[str, asyncio.Lock] = {}

    @staticmethod
    def named(given: Any) -> str:
        name = str(given or "main").strip().lower()
        if not NAME.match(name):
            raise Refused("A workspace's name is 1 to 40 lowercase letters, digits, '-' or '_', starting with a "
                          "letter or digit, such as 'orders-report'.")
        return name

    async def open(self, call, given: Any) -> Loaded:
        """The workspace, its folder there: as this process left it, or unpacked from its snapshot, or new."""
        name = self.named(given)
        async with self.opening.setdefault(name, asyncio.Lock()):
            if name in self.loaded:
                return self.loaded[name]
            space = Loaded(name, self.root / name)
            records = await call.records.list("workspace", {"name": name})
            snapshot: dict[str, Any] = {}
            if records:
                space.ref = records[0]["ref"]
                kept = (await call.records.read("workspace", space.ref))["fields"]
                snapshot = kept.get("snapshot") if isinstance(kept.get("snapshot"), dict) else {}
                space.parts = [str(ref) for ref in snapshot.get("parts") or []]
                space.stale = [str(ref) for ref in snapshot.get("stale") or []]
                space.saved_at = str(kept.get("saved_at") or "")
                space.seen = str(snapshot.get("sha256") or "")
            there = space.folder.is_dir() and any(p.name != INTERNAL for p in space.folder.iterdir())
            if not there and space.parts:
                await call.progress(f"Restoring workspace '{name}' from its snapshot")
                await self._restore(call, space, snapshot)
                space.restored = True
                space.saved_mark = await asyncio.to_thread(lambda: Tree(space.folder).mark)
            space.created = not records and not there
            space.folder.mkdir(parents=True, exist_ok=True)
            for folder in ("logs", "home", "tmp"):
                (space.internal / folder).mkdir(parents=True, exist_ok=True)
            self.loaded[name] = space
            return space

    async def _restore(self, call, space: Loaded, snapshot: dict[str, Any]) -> None:
        joined = self.root / ".snapshots" / f"{space.name}.restore.zip"
        joined.parent.mkdir(parents=True, exist_ok=True)
        seen, home = hashlib.sha256(), Path.cwd()
        try:
            with open(joined, "wb") as whole:
                for ref in space.parts:
                    try:
                        part = await call.records.read("snapshot_part", ref)
                    except ResourceDenied as missing:
                        raise Refused(f"A part of the snapshot of '{space.name}' could not be read ({missing}): the "
                                      f"workspace was not restored.", "failed") from None
                    path = home / str(part["path"])
                    data = await asyncio.to_thread(path.read_bytes)
                    seen.update(data)
                    whole.write(data)
                    shutil.rmtree(path.parent, ignore_errors=True)
            if snapshot.get("sha256") and seen.hexdigest() != snapshot["sha256"]:
                raise Refused(f"The snapshot of '{space.name}' does not match its checksum: it was not unpacked, and "
                              f"nothing was changed.", "failed")
            shutil.rmtree(space.folder, ignore_errors=True)
            space.folder.mkdir(parents=True)
            await asyncio.to_thread(unpacked, joined, space.folder)
        finally:
            joined.unlink(missing_ok=True)

    async def save(self, call, space: Loaded, force: bool = False) -> dict[str, Any]:
        """The folder kept as a snapshot when it changed since the last one: what was saved, or why it was not.
        Never raises: a call's own work is done, and says here whether it is also saved. ``force`` is
        workspace_save's: saved whatever its size and whoever saved last, and the parts of earlier snapshots
        deleted."""
        try:
            return await self._save(call, space, force, clear=force)
        except ResourceDenied as refused:
            return {"saved": False, "unsaved_changes": True,
                    "save_note": f"The workspace was not saved to the person's records: {refused}"}
        except Refused as refused:
            return {"saved": False, "unsaved_changes": True, "save_note": str(refused)}

    async def _save(self, call, space: Loaded, force: bool, clear: bool = False) -> dict[str, Any]:
        tree = await asyncio.to_thread(Tree, space.folder)
        mark = tree.mark
        if mark == space.saved_mark and space.ref and not force:
            return {"saved": True, "unsaved_changes": False}
        if tree.bytes > AUTOSAVE_MOST and not force:
            return {"saved": False, "unsaved_changes": True,
                    "save_note": f"The workspace holds {human_size(tree.bytes)}: past {human_size(AUTOSAVE_MOST)} it "
                                 f"is saved only when workspace_save is called, not after every change."}
        if space.ref:
            # A workspace has one snapshot, and another chat may have this workspace open too, in a process of its
            # own. What is kept now is read first: if it is not what this process last saw, another chat saved
            # since, and saving here would silently replace its work.
            kept = (await call.records.read("workspace", space.ref))["fields"].get("snapshot")
            kept = kept if isinstance(kept, dict) else {}
            if str(kept.get("sha256") or "") != space.seen and not force:
                raise Refused(f"The workspace '{space.name}' was saved from another chat since it was opened here, "
                              f"so it was not saved from this one: the two would overwrite each other. "
                              f"workspace_save keeps this chat's files, replacing what the other saved.")
            space.parts = [str(ref) for ref in kept.get("parts") or []]
            space.stale = [str(ref) for ref in kept.get("stale") or []]
        archive = self.root / ".snapshots" / f"{space.name}.zip"
        try:
            tree = await asyncio.to_thread(packed, space.folder, archive)
            size = archive.stat().st_size
            if size > SNAPSHOT_MOST:
                raise Refused(f"The workspace zips to {human_size(size)}, more than the {human_size(SNAPSHOT_MOST)} "
                              f"a snapshot may be: it was not saved. Remove what need not be kept, or give the "
                              f"large files to the chat.")
            parts, seen = [], hashlib.sha256()
            with open(archive, "rb") as whole:
                number = 0
                while piece := whole.read(PART_BYTES):
                    number += 1
                    seen.update(piece)
                    path = call.written(f"{space.name}.{number:03d}.part", piece)
                    try:
                        made = await call.runtime("record.create", {"resource": "snapshot_part", "path": path,
                                                                    "name": PurePosixPath(path).name}, [path])
                    finally:
                        shutil.rmtree((Path.cwd() / path).parent, ignore_errors=True)
                    parts.append(str(made["ref"]))
        finally:
            archive.unlink(missing_ok=True)
        replaced, saved_at = space.parts + space.stale, now_utc()
        # The parts of the snapshots before this one stay named in the record (``stale``) until they are deleted, so
        # none is ever left where nothing names it. Deleting a record waits for a person on a deployment that asks,
        # and a chat that stopped to ask after every change would be no workbench: so a save made after a change
        # deletes nothing. Only workspace_save, asked for by name, clears them.
        snapshot = {"parts": parts, "sha256": seen.hexdigest(), "zip_bytes": size, "stale": replaced}
        fields = {"name": space.name, "saved_at": saved_at, "files": len(tree.files), "bytes": tree.bytes,
                  "snapshot": snapshot}
        if space.ref:
            await call.records.update("workspace", space.ref, fields)
        else:
            space.ref = await call.records.create("workspace", fields)
        space.parts, space.saved_mark, space.saved_at, space.seen = parts, tree.mark, saved_at, snapshot["sha256"]
        space.stale = replaced
        out: dict[str, Any] = {"saved": True, "unsaved_changes": False, "saved_at": saved_at, "parts": len(parts),
                               "snapshot_bytes": size}
        if tree.left_out:
            out["left_out"] = tree.left_out[:30]
        if clear and replaced:
            space.stale = []
            for ref in replaced:
                try:
                    await call.records.delete("snapshot_part", ref)
                except ResourceDenied as refused:
                    # One that is already gone is as good as deleted.
                    if refused.code != "not_found":
                        space.stale.append(ref)
            await call.records.update("workspace", space.ref, {"snapshot": {**snapshot, "stale": space.stale}})
            if space.stale:
                out["save_note"] = (f"{len(space.stale)} parts of earlier snapshots could not be deleted and still "
                                    f"take room in the person's records: workspace_save tries again.")
        elif len(space.stale) >= STALE_SAID:
            out["save_note"] = (f"{len(space.stale)} parts of earlier snapshots are still kept in the person's "
                                f"records: workspace_save removes them (a deployment may ask the person about each).")
        return out

    async def forget(self, call, name: str) -> tuple[int, int]:
        """The workspace gone: its snapshot's parts, then its record and its folder. It is not opened first: one
        whose snapshot cannot be restored can still be deleted. (The parts deleted, those that could not be: with
        any left, the record and the folder stay, so that what is kept is still named somewhere.)"""
        space = self.loaded.get(name)
        records, parts = await call.records.list("workspace", {"name": name}), []
        for record in records:
            kept = (await call.records.read("workspace", record["ref"]))["fields"].get("snapshot")
            if isinstance(kept, dict):
                parts += [*(kept.get("parts") or []), *(kept.get("stale") or [])]
        if space is not None:
            parts += space.parts + space.stale
        deleted, left = 0, 0
        for ref in dict.fromkeys(str(part) for part in parts):
            try:
                await call.records.delete("snapshot_part", ref)
                deleted += 1
            except ResourceDenied as refused:
                # One that is already gone is as good as deleted.
                left += refused.code != "not_found"
        if left:
            return deleted, left
        for record in records:
            await call.records.delete("workspace", record["ref"])
        await asyncio.to_thread(shutil.rmtree, self.root / name, True)
        self.loaded.pop(name, None)
        return deleted, 0
