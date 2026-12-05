# Sessions and sharing a Maya

## Several Mayas

- `bmaya status` is `bmaya sessions` plus `file status` of the Maya you work in, and never starts one.
- `bmaya sessions` lists the running Mayas. With one, every command uses it. With several, pick one with `bmaya use ID`; the choice is remembered for your client name. `--session ID` picks one for a single command.
- `bmaya start` starts one more Maya without a window (`--scene FILE` opens a file, `--gui` shows the window) and makes it your current session.
- A Maya without a window has `headless: true`. It has no timer and runs until `bmaya stop`. When you are done with one you started: `bmaya file save PATH`, then `bmaya stop`. Leave a Maya you did not start alone. `bmaya stop` never closes a Maya that has a window.
- If a session you used is gone, the next command says so once and names its journal. Tell the user; unsaved work in it is lost. `bmaya logs --crashes` shows what it died on, `bmaya doctor` checks the install.
- Exit code 3 with "still running" means Maya is still working or blocked by a dialog. Do not resend; `bmaya wait` prints the result when it ends (repeat it while it exits with 3), `bmaya sessions` shows `busy`. A long build in one call: `bmaya exec --wait 580 -f build.py`, with a tool timeout above that. If it stays busy in a Maya with a window, ask the user to look for an open dialog.

## Sharing one Maya

- You act under a client name, shown as `client` by `bmaya sessions`, the same for all your commands. Subagents of one agent session usually inherit it: when several work in one Maya, tell each to pass its own `--client NAME` (before or after the command name) on every command so their undo steps stay apart.
- `clients` above 1 on a session means another agent works there: use your own names and groups, and do not delete or rename what you did not create.
- `bmaya undo` never reverts someone else's work. If the result has `blocked_by`, or the error says nothing was undone, the latest change belongs to another client or to the user (`maya-ui`). Stop and ask the user; do not work around it with `cmds.undo()`. If the user agrees to lose their own change made in the Maya window, repeat with `--force`; it never touches another client's steps.
- To open another file over the user's unsaved work: ask whether to save it first (`bmaya file save`) or lose it; only on the user's word pass `--force` to `file open`.
- `file new` and `file open` refuse to discard unsaved work, or to replace the scene while another client works in that Maya. In a Maya without a window, a scene that is only flagged modified, with nothing `bmaya file status` compares changed (you only read it, or set a value back), is not refused: the result's `note` says so, and `stop` does the same. No need to save a scene you only looked at.
- `bmaya file status` says what changed since the scene was last opened, created or saved, by you or by the user in the Maya window: nodes `added`, `deleted`, `renamed`, and `changed` with what changed in each (points, uvs, materials, translate, keys, weights, path...), changed `settings`, and the bmaya `commands` that edited since, with their client. `same: true` with `modified` set means nothing it compares differs: a value set back, a selection, an export, or an edit it does not compare (constraints, blend shape weights, render settings).
