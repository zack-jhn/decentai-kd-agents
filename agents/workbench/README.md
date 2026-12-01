# Workbench (`workbench`)

A persistent workspace for code and files: a folder that stays between calls, files written and edited exactly
as given, and commands run exactly as given, with their real output. A workspace is saved to the person's
records after each change and restored in a later chat.

**There is no model in it.** The chat's model decides what to write and what to run. The agent does exactly
that and says what happened. A program that runs here is the program that was written, character for character.

## Functions

| Function | Level | What it does |
|---|---|---|
| `workspace_open` | 1 | Opens a workspace by name, new or restored; says what it holds and which commands the sandbox has |
| `workspace_save` | 1 | Saves the workspace's snapshot now, and deletes the parts of earlier snapshots |
| `workspace_list` | 0 | The person's workspaces |
| `workspace_delete` | 2 | Deletes one for good, after asking the person |
| `files_write` | 1 | Creates or replaces a file with exactly the text given; `append` adds to it |
| `files_edit` | 1 | Replaces one exact piece of text with another |
| `files_take` | 1 | Brings files of the chat into the workspace |
| `files_read` | 0 | A text file's lines, in turns |
| `files_list` | 0 | What a folder holds, with sizes |
| `files_find` | 0 | Lines or file names that match a pattern |
| `files_give` | 0 | Hands files to the person; a folder as one zip |
| `shell_run` | 2 | Runs one command and waits: exit code, output, what it changed |
| `shell_start` | 2 | Starts a long command and answers at once with a job |
| `shell_check` | 1 | Where a job stands |
| `shell_stop` | 1 | Ends a job |

Every function takes `workspace` (default `main`) and opens or restores it by itself.

## Where the files are

**While a chat is using it:** a workspace is the folder `work/<name>/` in the agent's home, inside the
platform's sandbox. Files are written there and commands run there. It belongs to one chat's process.

**Between chats:** the platform ends an agent's process after 12 minutes with no call, and the standard
promises nothing about its home after that. So after every call that changed the folder, the agent zips it and
keeps it in the person's own records:

- `snapshot_part` (files): the zip, cut into parts of 7 MB when it is larger than one file record may be;
- `workspace` (data): the name, when it was saved, how much it holds, the parts in order, and the SHA-256 of
  the whole zip.

Opening a workspace whose folder is not there reads the parts, puts them together, checks the hash, and
unpacks. A zip that does not match its hash is not unpacked.

**What a snapshot leaves out:** `__pycache__`, `node_modules`, virtual environments and tool caches, which
a command rebuilds; the workspace's own `.workbench/` folder (logs, and a home and temp folder for commands);
and links. Each is named in `left_out` when it is there. Packages installed with pip are in that home, so they
are gone when the process ends, and are installed again when needed.

**Limits on saving:**

| | |
|---|---|
| A workspace up to 64 MB | Saved after every change |
| Larger than 64 MB | Saved when `workspace_save` is called; results say `unsaved_changes: true` until then |
| A snapshot zip over 512 MB | Not saved; the result says so |

**Two chats, one workspace.** Each chat has a process and a folder of its own, and a workspace has one
snapshot. Before saving, the agent reads what is kept; if another chat saved since this one opened the
workspace, it does not save, and says so. `workspace_save` then keeps this chat's files on purpose.

## How a command runs

A command is handed to the shell (`bash -c`, or `sh -c` where there is no bash) with nothing added. It runs in
the workspace's folder as a process of its own:

- **A clean environment:** `PATH`, a home and temp folder under `.workbench/`, the packages the agent
  carries, and the sandbox's way out. Nothing else of the agent's environment.
- **Limits:** about 640 MB of memory, 256 MB for one file, and a time limit (`timeout_seconds`, 120 unless
  said, 900 at most). A command past its memory fails alone.
- **Ended whole:** the command and everything it started are ended when it finishes, times out or is
  cancelled. A command that should keep running is started with `shell_start`.
- **No network** unless `hosts` names the sites. The platform then shows the person the command and the
  sites (`network.open`), and the command runs only on a yes, with those sites open for that call alone.

What it printed is kept whole in `.workbench/logs/`. The answer carries its beginning and its end, and the
path of the log. The address of the sandbox's way out is taken out of everything answered.

**Carried packages:** pandas, numpy, matplotlib, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, Pillow,
requests, lxml, tabulate, python-dateutil and tzdata, so most data work installs nothing and needs no network.

**Jobs:** up to four at a time, an hour each, with no network. A job lives in the agent's process and ends
with it: check on one within 12 minutes.

## What it will not do

- Rewrite, wrap or "improve" a command or a file. What is given is what is written and run.
- Reach a path outside the workspace through any file function, links followed.
- Open a network host the person did not allow for that call.
- Delete a workspace without the person choosing "Delete it".
- Keep a program running between chats, or keep installed packages across a restart.
- Give a command a terminal: nothing here can answer a prompt. A command that asks a question gets no answer.

## Depends on the deployment

Some behaviour is decided by the platform's sandbox and is reported at run time:

- **Available commands.** Beyond Python and a shell, what the base image carries varies. `workspace_open`
  reports the commands it found (`tools`) and those it did not (`missing_tools`).
- **Deleting replaced snapshot parts.** A deployment asks the person before an agent deletes one of its own file
  records, once for each record. So a save made after a change deletes nothing: the parts of the snapshot it
  replaced stay in the person's records, named in the workspace's record, until `workspace_save` is called. That
  call deletes them, and the person may be asked about each. A workspace changed many times between two
  `workspace_save` calls therefore holds as many old snapshots; from 40 old parts on, each save says so.
- **Largest single write.** The manifest allows 500,000 characters per `files_write`; a deployment may accept
  less. `append` writes a longer file in several calls.

## Verification

The tests run real commands in the program's own home and play the platform's side with the repository's test
harness. A second program, started in a fresh home against the same records, stands in for a restarted process:
workspaces are restored from their snapshots, including snapshots split into parts, and a snapshot that fails
its checksum is refused.
