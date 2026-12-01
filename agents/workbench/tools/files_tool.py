"""The files of a workspace: written, edited, read, listed, searched, brought in from the chat and handed back.

Nothing here thinks. A file is written with exactly the text given, an edit replaces exactly the text named, and
a read gives back what is on the disk. Every path is relative to the workspace and held inside it. What is read
is clipped by its size as sent, never cut off unsaid: ``truncated`` comes with where to read on.
"""

from __future__ import annotations

import asyncio
import fnmatch
import io
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

from standard import ToolBase
from standard.http import FILE_MOST, human_size

from .bench import INTERNAL, REBUILT, Refused, inside, relative
from .running import TEXT_BYTES, fit, hidden, hide

#: A file larger than this is not searched, and a line is matched on its first characters only.
FIND_FILE_MOST = 2 * 1024 * 1024
FIND_LINE_CHARS = 2000
FIND_SECONDS = 25.0
GIVEN_MOST = 10


def is_text(sample: bytes) -> bool:
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError as wrong:
        # A sample may end in the middle of a character; anything else that is not UTF-8 is not text.
        return wrong.start >= len(sample) - 4
    return True


def walked(root: Path, start: Path):
    """Every file under ``start``, the workbench's own folder and what is rebuilt left out."""
    for current, folders, names in os.walk(start):
        here = Path(current)
        folders[:] = sorted(f for f in folders if f not in REBUILT and not (here == root and f == INTERNAL)
                            and not (here / f).is_symlink())
        for name in sorted(names):
            path = here / name
            if path.is_file() and not path.is_symlink():
                yield path


def absent(space, what: str) -> Refused:
    """There is no such file or folder; and, in a workspace just made and empty, that its name may be the mistake."""
    new = space.created and not space.ref and not any(p.name != INTERNAL for p in space.folder.iterdir())
    return Refused(f"There is no {what} in the workspace '{space.name}'."
                   + (" That workspace is new and empty: workspace_list names the ones there are." if new else ""),
                   "not_found")


class FilesTool(ToolBase):
    id = "files"

    @property
    def bench(self):
        return self.agent.bench

    # -- writing ---------------------------------------------------------------------------------------------------
    async def write(self, call):
        given = call.inputs
        try:
            space = await self.bench.open(call, given.get("workspace"))
            path = inside(space.folder, given["path"], writing=True)
        except Refused as refused:
            return refused.answer()
        if path.is_dir():
            return {"error": f"{given['path']} is a folder.", "kind": "invalid"}, "error"
        content, append = str(given["content"]), given.get("append") is True
        async with space.busy:
            created = not path.exists()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "a" if append else "w", encoding="utf-8", newline="") as written:
                    written.write(content)
                if given.get("executable") is True:
                    os.chmod(path, path.stat().st_mode | 0o111)
            except OSError as failed:
                return {"error": f"{given['path']} could not be written: {failed.strerror or failed}",
                        "kind": "failed"}, "error"
            saved = await self.bench.save(call, space)
        return {"workspace": space.name, "path": relative(space.folder, path), "bytes": path.stat().st_size,
                "lines": content.count("\n") + (1 if content and not content.endswith("\n") else 0),
                "created": created, "appended": append, **saved}, "success"

    async def edit(self, call):
        given = call.inputs
        old, new = str(given["old"]), str(given["new"])
        if old == new:
            return {"error": "old and new are the same text: nothing would change.", "kind": "invalid"}, "error"
        try:
            space = await self.bench.open(call, given.get("workspace"))
            path = inside(space.folder, given["path"], writing=True)
            text = self._text(path, given["path"])
        except Refused as refused:
            return refused.answer()
        count = text.count(old)
        lines = [text.count("\n", 0, at) + 1 for at in self._places(text, old, 5)]
        if count == 0:
            return {"error": f"The text given as old is not in {given['path']}: nothing was changed. It must match "
                             f"the file exactly, spaces and line breaks included; read the file and copy it from "
                             f"there.", "kind": "not_found"}, "error"
        if count > 1 and given.get("replace_all") is not True:
            return {"error": f"The text given as old is in {given['path']} {count} times (first at lines "
                             f"{', '.join(map(str, lines))}): nothing was changed. Give more of the text around the "
                             f"one meant, or set replace_all.", "kind": "invalid", "count": count}, "error"
        async with space.busy:
            try:
                with open(path, "w", encoding="utf-8", newline="") as written:
                    written.write(text.replace(old, new))
            except OSError as failed:
                return {"error": f"{given['path']} could not be written: {failed.strerror or failed}",
                        "kind": "failed"}, "error"
            saved = await self.bench.save(call, space)
        return {"workspace": space.name, "path": relative(space.folder, path), "replacements": count,
                "at_lines": lines, "bytes": path.stat().st_size, **saved}, "success"

    @staticmethod
    def _places(text: str, old: str, most: int) -> list[int]:
        found, at = [], text.find(old)
        while at != -1 and len(found) < most:
            found.append(at)
            at = text.find(old, at + max(1, len(old)))
        return found

    @staticmethod
    def _text(path: Path, named: Any) -> str:
        if not path.is_file():
            raise Refused(f"There is no file {named} in the workspace.", "not_found")
        if path.stat().st_size > 8 * 1024 * 1024:
            raise Refused(f"{named} is {human_size(path.stat().st_size)}: too large to edit this way. Change it "
                          f"with a command.")
        raw = path.read_bytes()
        if not is_text(raw[:65536]):
            raise Refused(f"{named} is not a text file.", "binary")
        try:
            # newline kept as written: an edit changes the text named and nothing else.
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused(f"{named} is not UTF-8 text.", "binary") from None

    async def take(self, call):
        given = call.inputs
        try:
            space = await self.bench.open(call, given.get("workspace"))
            into = str(given.get("into") or "").strip("/")
            taken = []
            async with space.busy:
                for one in given["files"]:
                    source = await call.file(str(one))
                    target = inside(space.folder, f"{into}/{source.name}" if into else source.name, writing=True)
                    if target.exists() and given.get("overwrite") is not True:
                        raise Refused(f"{relative(space.folder, target)} is already in the workspace: nothing more "
                                      f"was brought in. Set overwrite, or give another folder in into.", "conflict")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    await asyncio.to_thread(shutil.copyfile, source, target)
                    taken.append({"path": relative(space.folder, target), "bytes": target.stat().st_size})
                saved = await self.bench.save(call, space)
        except Refused as refused:
            return refused.answer()
        return {"workspace": space.name, "taken": taken, "count": len(taken), **saved}, "success"

    # -- reading ---------------------------------------------------------------------------------------------------
    async def read(self, call):
        given = call.inputs
        start, most = int(given.get("from_line") or 1), int(given.get("max_lines") or 400)
        try:
            space = await self.bench.open(call, given.get("workspace"))
            path = inside(space.folder, given["path"])
            if not path.is_file():
                raise absent(space, f"file {given['path']}")
            found = await asyncio.to_thread(self._window, path, start, most)
        except Refused as refused:
            return refused.answer()
        if found is None:
            return {"error": f"{given['path']} is not a text file ({human_size(path.stat().st_size)}): hand it to "
                             f"the chat with files_give, or read it with a command.", "kind": "binary"}, "error"
        lines, total = found
        if total and start > total:
            return {"error": f"{given['path']} has {total} lines; there is no line {start}.",
                    "kind": "invalid"}, "error"
        text = hide("".join(lines))
        held = fit(text)
        if len(held) < len(text):
            # Cut at a line's end, so the next read starts on a whole line.
            held = held[:held.rfind("\n") + 1] or held
            lines = held.splitlines(keepends=True)
        last = start + len(lines) - 1
        result = {"workspace": space.name, "path": relative(space.folder, path), "content": held, "from_line": start,
                  "lines": len(lines), "total_lines": total, "truncated": last < total, "bytes": path.stat().st_size}
        if result["truncated"]:
            result["next_line"] = last + 1
        return result, "success"

    @staticmethod
    def _window(path: Path, start: int, most: int):
        """(the lines from ``start``, at most ``most``; how many lines the file has), or None when it is not text."""
        with open(path, "rb") as raw:
            if not is_text(raw.read(65536)):
                return None
        lines, total = [], 0
        try:
            with open(path, encoding="utf-8", newline="") as text:
                for total, line in enumerate(text, 1):
                    if start <= total < start + most:
                        lines.append(line)
        except UnicodeDecodeError:
            return None
        return lines, total

    async def list(self, call):
        given = call.inputs
        depth, limit = int(given.get("depth") or 2), int(given.get("limit") or 300)
        try:
            space = await self.bench.open(call, given.get("workspace"))
            start = inside(space.folder, given.get("path") or ".")
            if not start.is_dir():
                raise absent(space, f"folder {given.get('path')}")
        except Refused as refused:
            return refused.answer()
        entries, files, folders, size = await asyncio.to_thread(self._listed, space.folder, start, depth, limit)
        return {"workspace": space.name, "path": relative(space.folder, start), "entries": entries[:limit],
                "truncated": len(entries) > limit, "files": files, "folders": folders, "bytes": size}, "success"

    @staticmethod
    def _listed(root: Path, start: Path, depth: int, limit: int):
        """(entries to ``depth``, one past ``limit`` at most; and of everything under ``start``: files, folders and
        bytes)."""
        entries, files, folders, size = [], 0, 0, 0
        base = len(start.relative_to(root).parts)
        for current, names_of_folders, names in os.walk(start):
            here = Path(current)
            level = len(here.relative_to(root).parts) - base
            names_of_folders[:] = sorted(f for f in names_of_folders if not (here == root and f == INTERNAL)
                                         and not (here / f).is_symlink())
            folders += len(names_of_folders)
            for folder in names_of_folders:
                if level < depth and len(entries) <= limit:
                    entries.append({"path": relative(root, here / folder) + "/", "type": "folder"})
            for name in sorted(names):
                path = here / name
                link = path.is_symlink()
                held = 0 if link else path.stat().st_size if path.is_file() else 0
                files, size = files + 1, size + held
                if level < depth and len(entries) <= limit:
                    entries.append({"path": relative(root, path), "type": "link" if link else "file",
                                    **({} if link else {"bytes": held})})
        return sorted(entries, key=lambda e: e["path"]), files, folders, size

    async def find(self, call):
        given = call.inputs
        most = int(given.get("max_matches") or 100)
        try:
            space = await self.bench.open(call, given.get("workspace"))
            start = inside(space.folder, given.get("path") or ".")
            if not start.exists():
                raise absent(space, str(given.get("path")))
            flags = re.IGNORECASE if given.get("ignore_case") is True else 0
            try:
                pattern = re.compile(re.escape(str(given["pattern"])) if given.get("literal") is True
                                     else str(given["pattern"]), flags)
            except re.error as wrong:
                raise Refused(f"pattern is not a regular expression ({wrong}): set literal to look for the text "
                              f"as it is.") from None
        except Refused as refused:
            return refused.answer()
        found = await asyncio.to_thread(self._found, space.folder, start, pattern, str(given.get("glob") or ""),
                                        given.get("names_only") is True, most)
        matches, searched, skipped, out_of_time = found
        result = {"workspace": space.name, "matches": matches[:most], "count": len(matches[:most]),
                  "truncated": len(matches) > most or out_of_time, "files_searched": searched}
        if skipped:
            result["skipped"] = skipped
        if out_of_time:
            result["note"] = "The search ran out of time before every file was read: narrow it with path or glob."
        return result, "success"

    @staticmethod
    def _found(root: Path, start: Path, pattern, glob: str, names_only: bool, most: int):
        matches, searched, skipped, began = [], 0, 0, time.monotonic()
        paths = [start] if start.is_file() else walked(root, start)
        for path in paths:
            if time.monotonic() - began > FIND_SECONDS:
                return matches, searched, skipped, True
            name = relative(root, path)
            if glob and not (fnmatch.fnmatch(name, glob) or fnmatch.fnmatch(path.name, glob)):
                continue
            if names_only:
                searched += 1
                if pattern.search(name):
                    matches.append({"path": name})
            else:
                try:
                    if path.stat().st_size > FIND_FILE_MOST:
                        skipped += 1
                        continue
                    raw = path.read_bytes()
                except OSError:
                    skipped += 1
                    continue
                if not is_text(raw[:65536]):
                    skipped += 1
                    continue
                searched += 1
                for number, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
                    if pattern.search(line[:FIND_LINE_CHARS]):
                        matches.append({"path": name, "line": number, "text": hide(line.strip()[:300])})
                        if len(matches) > most:
                            return matches, searched, skipped, False
            if len(matches) > most:
                break
        return matches, searched, skipped, False

    async def give(self, call):
        given = call.inputs
        try:
            space = await self.bench.open(call, given.get("workspace"))
            handed, left = [], []
            for named in list(dict.fromkeys(str(p) for p in given["paths"]))[:GIVEN_MOST]:
                path = inside(space.folder, named)
                if not path.exists():
                    raise absent(space, named)
                if path.is_dir():
                    name = (path.name if path != space.folder else space.name) + ".zip"
                    data = await asyncio.to_thread(self._zipped, space.folder, path)
                else:
                    name = path.name
                    if path.stat().st_size > FILE_MOST:
                        left.append({"path": named, "why": f"{human_size(path.stat().st_size)}, more than the "
                                                           f"{human_size(FILE_MOST)} a chat file can be"})
                        continue
                    data = await asyncio.to_thread(path.read_bytes)
                if len(data) > FILE_MOST:
                    left.append({"path": named, "why": f"it zips to {human_size(len(data))}, more than the "
                                                       f"{human_size(FILE_MOST)} a chat file can be"})
                elif any(value.encode() in data for value in hidden()):
                    left.append({"path": named, "why": "it holds the platform's own proxy address, which is not "
                                                       "handed out"})
                else:
                    handed.append({"path": named, "file_ref": call.give(name, data), "filename": name,
                                   "bytes": len(data)})
        except Refused as refused:
            return refused.answer()
        result = {"workspace": space.name, "files": handed, "count": len(handed)}
        if left:
            result["not_returned"] = left
        return result, "success"

    @staticmethod
    def _zipped(root: Path, folder: Path) -> bytes:
        written = io.BytesIO()
        with zipfile.ZipFile(written, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in walked(root, folder):
                archive.write(path, path.relative_to(folder).as_posix())
                if written.tell() > FILE_MOST * 2:
                    break
        return written.getvalue()
