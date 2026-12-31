# Troubleshooting

## Common messages

- `bmaya` is not found by the agent. Its shell does not have the uv tool folder on PATH. `uv tool dir --bin` prints that folder; add it to PATH or give the agent the full path.
- "No Maya with the bmaya bridge is running." The command is one that never starts Maya (`sessions`, `use`, `stop`), or `BMAYA_AUTOSTART` is `off`. Run `bmaya start`. For a Maya you opened yourself, run `bmaya doctor`; if the module is missing, run `bmaya install` and restart Maya. Bridge startup errors show up in the Script Editor.
- "No Maya installation was found to start." Maya is not in the standard install folder. Set `BMAYA_MAYA` to your Maya folder.
- "Maya is starting ... and is not ready yet", again and again. Look at the newest `~/.bmaya/logs/launch-*.log`: it holds the output of the Maya that was started. After three minutes the message changes to say that Maya is still running but its bridge has not come up, for example because it waits on a license dialog. Close that Maya and run the command again.
- "Nothing was undone." The latest change in that Maya is not the caller's. The message names it. Maya's own startup scripts can leave such an entry while Maya is still loading; repeat with `--force`. See [Sharing one Maya](sessions.md#sharing-one-maya).
- Undo is blocked by a label that looks like your own agent. The label changed between two calls. `bmaya sessions` shows the current one as `client`; set `BMAYA_CLIENT` to keep it fixed.
- "Several Maya sessions are running." Run `bmaya sessions`, then `bmaya use ID`, or pass `--session ID`.
- Exit code 3 with "did not reply in time" or "still running". Maya runs one command at a time on its main thread, and a call waits for it `--wait` seconds (default 100; `--wait 0` starts the command and returns at once). Usually a modal dialog is open (save prompt, plug-in warning, file dialog) or the operation is long. On Windows the message names the dialog that blocks a Maya with a window, and `bmaya sessions` shows it as `dialog`. Close the dialog or wait; `bmaya sessions` shows `busy: true` meanwhile. The command keeps running and is not cancelled: do not send it again, run `bmaya wait`, which prints its result when it ends; repeat it while it exits with 3. "Still waiting for Maya's main thread, behind ..." means yours has not started yet, and names the command that holds Maya and whose it is. A Maya without a window whose command hangs is ended with `bmaya stop --kill`. Keep `bmaya exec` calls short.
- "The viewport has not been drawn yet." Maya is still starting or its window is minimized. Wait a few seconds or restore the window and retry.
- "Maya session ... exited or crashed." See [Crash journal](#crash-journal). Unsaved work in that Maya is gone; the message names its last scene and the command that opens it.
- "Maya session ... was ended by client ...". That client ran `bmaya stop --kill` on it. Unsaved work in that Maya is gone.
- `bmaya shot` fails. In a Maya with a window it needs a visible 3D viewport. Without a window it needs a GPU that Maya's hardware renderer can use. `bmaya` must run on the same machine as Maya, because it moves the PNG out of Maya's temp folder.
- Other tools that drive the same Maya. The bridge uses a free port and its own folder under `~/.bmaya`, so it shouldn't collide with other Maya plug-ins. Two plug-ins that run commands in one Maya still share one undo queue; `bmaya undo` treats the other tool's steps like edits made in the Maya window.

## Crash journal

State lives in `~/.bmaya/` (set `BMAYA_HOME` to move it):

```
~/.bmaya/
  sessions/<pid>.json                  running Mayas: port and token
  clients/<label>.json                 each client's chosen Maya and last command
  shots/                               screenshots taken without -o
  logs/<YYYYMMDD-HHMMSS>-<pid>.log     command journal, one JSON object per line
  logs/<same-name>.crash.log           faulthandler output
  logs/launch-<time>-<id>.log          output of a Maya that bmaya started (the 30 newest)
  logs/refused.log                     calls refused before they reached a Maya
  logs/usage.json                      counts per day from deleted journals
```

One journal per Maya session. Each command writes a `start` line, flushed to disk before it runs, and an `end` line with duration and result. The 30 newest sessions are kept; parameters over 20 KB are truncated. The journal uses the bridge's internal command names: `execute_maya_code` is `bmaya exec`, `get_scene_info` is `bmaya scene`, and so on.

In a crashed session the last `start` has no `end` and the file has no `bridge_stop` and no `killed` (`bmaya stop --kill`). That `start` is what Maya was doing. The `.crash.log` holds the native stack if Python could capture it.

List sessions that look crashed:

```bash
bmaya logs --crashes
```

Show the last 50 records of one session:

```bash
bmaya logs --session 1234 --tail 50
```

## What agents ran

`bmaya logs --stats` shows what gets in the agents' way over the last 14 days, today included (`--days N` for another period):

```bash
bmaya logs --stats
bmaya logs --stats --days 3
```

It starts with what is worth a look, and leaves out what has nothing to say:

- commands that failed at least 3 times and in at least 10% of their runs, with the message that came back most;
- failures repeated right after the same failure: the same client ran the same command again and it failed again;
- kinds of work done with `exec` scripts for which there is a bmaya command;
- commands that took 10 seconds or more;
- commands nobody used, and options nobody used of the commands used at least 5 times. Commands that never send a Maya anything to journal (`guide`, `sessions`, `status`, `inspect`, `logs` and the like) and `stop --kill` cannot be counted and are not listed.

Then come the counts per command (runs, failures, median time) and per day, the kinds of `exec` work, the clients and errors, and the refusals. Crashes are the sessions that ended without being stopped or killed.

Which command and options were typed, and what kind of work a script did (uv, materials, skin, keys and so on), are tags the command line takes from its own tables and writes into the `start` line as `uses`. No value, path, name or code is in a tag. Journals written by an older bmaya have none, and the report then says since when uses are counted.

The newest 30 journals that ran a command are kept. Before an older one is deleted, its counts go into `logs/usage.json`, per day, up to 365 days: command names, tags, numbers and times, nothing a caller typed. A journal of a Maya that ran none is deleted after a day; if that Maya crashed, the crash is counted first. Which clients sent the commands and the errors that came back are from the kept journals only.

A call that fails before any Maya gets it (an unknown command or option, flags that do not go together, no usable session, a Maya still starting) is in no journal. It gets a line in `logs/refused.log`: time, client, command, kind and a fixed message. Code, paths, node and scene names and option values are not written; a mistyped option name and a plain word taken for a command are. `bmaya logs --refused` lists the latest, `--stats` counts them by command and kind, and the file keeps about the newest 2000.

`bmaya guide TOPIC` and `bmaya COMMAND --help` never reach a Maya either. Each time a page is opened, `logs/pages.log` gets the time, the client and the name of the page, nothing else that was typed; the newest 2000 or so are kept. `--stats` counts the clients that opened each page. For the clients in the kept journals it also says in which areas they worked, by their commands and by the kinds of `exec` work, and how many of them opened the page of that area (`guide model  7 of 32`). Work from before the first record in `pages.log` is left out.
