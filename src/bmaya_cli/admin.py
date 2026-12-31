import argparse
import sys
import time
from http.client import HTTPException
from pathlib import Path

from bmaya_cli import __version__, agents, gltflib, scipylib
from bmaya_cli.install import (
    InstallError,
    default_maya_app_dir,
    install,
    installed_version,
    module_paths,
    uninstall,
)
from bmaya_cli.journal import (
    describe_pending,
    find_crashes,
    find_session_log,
    format_record,
    read_records,
    session_logs,
)
from bmaya_cli.launch import MAYA_ENV, MODE_ENV, OFF, autostart_mode, find_maya
from bmaya_cli.refusals import REFUSED_LOG
from bmaya_cli.sessions import SessionManager, bmaya_home
from bmaya_cli.stats import print_stats

DOCTOR_LABEL = "bmaya-doctor"
# Every command opens its own short connections; in a tail they bury the commands.
CONNECTION_EVENTS = ("client_connect", "client_disconnect")


def resolve_app_dir(app_dir: Path | None) -> Path:
    return (app_dir or default_maya_app_dir()).expanduser().resolve()


def refused_agents(args: argparse.Namespace) -> bool:
    """Prints what is wrong with the arguments of --agents, if something is."""
    if args.maya_app_dir or args.gltf or getattr(args, "draco", False):
        print("error: --agents has nothing to do with a Maya; it goes alone.", file=sys.stderr)
        print("hint: Two calls: one with --agents, one without.", file=sys.stderr)
        return True
    wrong = [folder for folder in args.agents if folder.name != "skills"]
    if wrong:
        print(f"error: --agents takes skills folders, not '{wrong[0]}'.", file=sys.stderr)
        print(
            "hint: `--agents` alone finds the agents on this machine; a folder of your own ends "
            "in skills, like .claude/skills.",
            file=sys.stderr,
        )
        return True
    return False


def install_skill(folders: list[Path]) -> int:
    places = agents.places_of(folders)
    failed = False
    print(f"The skills {' and '.join(agents.NAMES)} for your agents:")
    for place in places:
        for file in place.files():
            try:
                kept = agents.put(file)
            except OSError as exc:
                print(f"Install failed: {exc}", file=sys.stderr)
                failed = True
                continue
            print(f"  {file}" + (f"  ({place.agents})" if place.agents else ""))
            if kept:
                print(f"    it was changed by hand; that text is now in {kept.name}")
    print()
    print("An agent sees them in its next session.")
    if folders:
        print("Run this again after an update of bmaya.")
    else:
        print("`bmaya install` keeps these copies up to date.")
        print("An agent with another skills folder: `bmaya install --agents FOLDER/skills`.")
    return 1 if failed else 0


def refresh_skill() -> None:
    """Brings the copies that bmaya wrote up to date and adds a skill that came with a newer
    bmaya beside them; copies changed by hand are only named."""
    states = [
        (file, agents.state_of(file)) for place in agents.known_places() for file in place.files()
    ]
    if all(state == agents.MISSING for _, state in states):
        print("Tell your agents about bmaya: `bmaya install --agents`.")
        return
    ours = {file.parents[1] for file, state in states if state in (agents.CURRENT, agents.OUTDATED)}
    for file, state in states:
        added = state == agents.MISSING and file.parents[1] in ours
        if state == agents.OUTDATED or added:
            try:
                agents.put(file)
            except OSError as exc:
                print(f"The agent skill was not updated: {exc}", file=sys.stderr)
                continue
            print(f"{'Added' if added else 'Updated'} the agent skill {file}")
        if state == agents.CHANGED:
            print(f"The agent skill {file} was changed by hand and stays as it is.")


def uninstall_skill(folders: list[Path]) -> int:
    found = False
    for file in (file for place in agents.places_of(folders) for file in place.files()):
        state = agents.state_of(file)
        if state == agents.MISSING:
            continue
        found = True
        if state == agents.CHANGED:
            print(f"Left {file}: it was changed by hand. Delete it yourself.")
            continue
        try:
            agents.remove(file)
        except OSError as exc:
            print(f"Uninstall failed: {exc}", file=sys.stderr)
            return 1
        print(f"Removed {file}")
    if not found:
        print("The bmaya skills are not installed for any agent.")
    return 0


def report_skill() -> None:
    says = {
        agents.CURRENT: "up to date",
        agents.OUTDATED: "from another bmaya; `bmaya install` updates it",
        agents.CHANGED: "changed by hand; `bmaya install --agents` replaces it and keeps your text",
        agents.MISSING: "not there; `bmaya install --agents` adds it",
    }
    print("Skills for agents:")
    for place in agents.known_places():
        print(f"  {place.agents}")
        for file in place.files():
            print(f"    {agents.name_of(file)}: {says[agents.state_of(file)]}")
            print(f"      {file}")


def cmd_install(args: argparse.Namespace) -> int:
    if args.agents is not None:
        return 2 if refused_agents(args) else install_skill(args.agents)
    target = resolve_app_dir(args.maya_app_dir)
    if args.gltf or args.draco:
        return install_gltf(target, args.draco)
    try:
        paths = install(target)
    except (InstallError, OSError) as exc:
        print(f"Install failed: {exc}", file=sys.stderr)
        return 1
    print(f"Installed bmaya {__version__} for Maya in {target}")
    print(f"  module folder  {paths.module_dir}")
    print(f"  module file    {paths.mod_file}")
    print()
    print("Next: restart Maya. The Script Editor should then show")
    print("  bmaya bridge listening on 127.0.0.1:<port> (session <pid>)")
    print("and `bmaya sessions` should list it. If it does not, load the fallback plug-in")
    print("once in Maya's Script Editor (Python) and mark it to auto-load:")
    print('  cmds.loadPlugin("bmaya_plugin.py")')
    print('  cmds.pluginInfo("bmaya_plugin.py", edit=True, autoload=True)')
    print()
    refresh_skill()
    print()
    install_wrap(target)
    return 0


def install_wrap(target: Path) -> None:
    """scipy for `wrap` and the `skin` edits. The module is in place: nothing here fails it."""
    try:
        wheel = scipylib.pinned_for(find_maya())
    except InstallError as exc:
        print(f"`wrap`, `skin --bind`, `--fix` and `--fold` stay without scipy: {exc}")
        return
    folder = scipylib.scipy_folder(target, wheel)
    if scipylib.installed_version(folder) == wheel.version:
        print(f"scipy {wheel.version} is already in {folder}")
        return
    print(f"Downloading scipy {wheel.version} (about 35 MB) from {wheel.url}")
    sys.stdout.flush()
    try:
        scipylib.install_scipy(target, wheel)
    except PermissionError as exc:
        print(f"scipy was not installed, a running Maya seems to hold its files ({exc}).")
        print("Run `bmaya install` again when that Maya is closed (`bmaya stop` ends one).")
    except (InstallError, OSError, HTTPException) as exc:
        print(f"scipy was not installed: {exc}")
        print("Run `bmaya install` again when that is fixed.")
    else:
        print(f"Installed scipy {wheel.version} in {folder}")


def install_gltf(target: Path, draco: bool = False) -> int:
    maya = find_maya() if draco else None
    if draco and maya is None:
        print(
            "Install failed: the Draco decoder is installed with Maya's own Python, and no Maya "
            f"installation was found. Set {MAYA_ENV} to the Maya folder.",
            file=sys.stderr,
        )
        return 1
    print(f"Downloading {gltflib.NAME} {gltflib.VERSION} from {gltflib.URL}")
    try:
        paths = gltflib.install_library(target)
        if maya is not None:
            print(f"Installing the Draco decoder (DracoPy) with {maya.mayapy}")
            where = gltflib.install_draco(target, maya.mayapy)
    except (InstallError, OSError) as exc:
        print(f"Install failed: {exc}", file=sys.stderr)
        return 1
    print(f"Installed {gltflib.NAME} {gltflib.VERSION} for Maya in {target}")
    print(f"  module folder  {paths.module_dir}")
    print(f"  module file    {paths.mod_file}")
    print(f"  source         {gltflib.SOURCE}")
    if maya is not None:
        print(f"  Draco decoder  {where} (for Maya {maya.version})")
    print()
    print("bmaya export FILE.glb and bmaya file import FILE.glb use it. Restart a Maya that is")
    print("already running so it finds the module; `bmaya stop` ends one without a window.")
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    if args.agents is not None:
        return 2 if refused_agents(args) else uninstall_skill(args.agents)
    target = resolve_app_dir(args.maya_app_dir)
    if args.gltf:
        return uninstall_gltf(target)
    try:
        removed = uninstall(target)
        for path in removed:
            print(f"Removed {path}")
        scipy_removed = scipylib.uninstall_scipy(target)
    except PermissionError as exc:
        print(f"Uninstall failed: a running Maya seems to hold scipy ({exc}).", file=sys.stderr)
        print("hint: `bmaya stop` or close Maya, then `bmaya uninstall` again.", file=sys.stderr)
        return 1
    except (InstallError, OSError) as exc:
        print(f"Uninstall failed: {exc}", file=sys.stderr)
        return 1
    for path in scipy_removed:
        print(f"Removed {path}")
    if not removed and not scipy_removed:
        print(f"bmaya is not installed in {target}")
        return 0
    print("Restart Maya to stop the bridge.")
    return 0


def uninstall_gltf(target: Path) -> int:
    try:
        removed = gltflib.uninstall_library(target)
    except (InstallError, OSError) as exc:
        print(f"Uninstall failed: {exc}", file=sys.stderr)
        return 1
    if not removed:
        print(f"{gltflib.NAME} is not installed in {target}")
    for path in removed:
        print(f"Removed {path}")
    return 0


def report_wrap(target: Path) -> None:
    try:
        wheel = scipylib.pinned_for(find_maya())
    except InstallError as exc:
        print(f"Wrap: not supported: {exc}")
        return
    folder = scipylib.scipy_folder(target, wheel)
    found = scipylib.installed_version(folder)
    if found is None:
        print("Wrap: scipy is not installed; `bmaya install` adds it.")
    elif found != wheel.version:
        print(f"Wrap: scipy {found} is installed but this bmaya pins {wheel.version}.")
        print("  Run `bmaya install` again.")
    else:
        print(f"Wrap: ready, scipy {found} in {folder}")


def report_gltf(target: Path) -> None:
    found = gltflib.library_version(target)
    if found is None:
        print(f"glTF: {gltflib.NAME} is not installed; .glb and .gltf export and import need it.")
        print("  `bmaya install --gltf` downloads and installs it.")
    elif found != gltflib.VERSION:
        print(f"glTF: {gltflib.NAME} {found} is installed but this bmaya pins {gltflib.VERSION}.")
        print("  Run `bmaya install --gltf`, then restart Maya.")
    else:
        print(f"glTF: {gltflib.NAME} {found} in {gltflib.library_paths(target).module_dir}")
    if found is not None:
        pythons = gltflib.draco_pythons(target)
        if pythons:
            print("  Draco decoder: installed for Python " + ", ".join(pythons))
        else:
            print("  Draco decoder: not installed; files compressed with Draco need it.")
            print("  `bmaya install --draco` adds it.")


def report_autostart() -> bool:
    mode = autostart_mode()
    found = find_maya()
    if found is None:
        where = f"no Maya installation found (set {MAYA_ENV})"
    else:
        where = f"Maya {found.version} in {found.bin_dir}"
    if mode == OFF:
        print(f"Autostart: off ({MODE_ENV}); {where}")
    else:
        print(f"Autostart: {mode} when no Maya is running; {where}")
    return found is not None


def cmd_doctor(args: argparse.Namespace) -> int:
    target = resolve_app_dir(args.maya_app_dir)
    paths = module_paths(target)
    home = bmaya_home()
    logs = home / "logs"

    print(f"bmaya {__version__}")
    print(f"Maya user folder: {target}")
    version = installed_version(target)
    if version is None or not paths.module_dir.is_dir():
        print("Module: not installed. A Maya you open yourself has no bridge until you run")
        print("  `bmaya install` and restart it. `bmaya start` works without it.")
    elif version != __version__:
        print(f"Module: version {version} is installed but this is {__version__}.")
        print("  Run `bmaya install` again, then restart Maya.")
    else:
        print(f"Module: installed, version {version}, in {paths.module_dir}")
    report_wrap(target)
    report_gltf(target)
    report_skill()

    can_start = report_autostart()
    live = report_sessions(home)

    crashes = find_crashes(logs)
    if crashes:
        crash = crashes[-1]
        doing = crash.pending.get("command") if crash.pending else "no command"
        print(
            f"Last crash: session {crash.log.pid}, last record {crash.last_time}, "
            f"while running {doing}. Details: `bmaya logs --crashes`."
        )
    bootstrap_log = logs / "bootstrap-error.log"
    if bootstrap_log.is_file():
        print(f"Bridge startup errors were logged in {bootstrap_log}")
    print(f"Logs: {logs}")
    if live:
        return 0
    if can_start:
        print("No Maya is running. `bmaya start`, or any command, starts one without a window.")
        return 0
    print("No Maya is running and none can be started.")
    return 1


def report_sessions(home: Path) -> int:
    manager = SessionManager(home, DOCTOR_LABEL)
    registry = sorted(manager.sessions_dir.glob("*.json"))
    entries = manager.read_entries()
    live = 0
    print(f"Sessions ({manager.sessions_dir}):")
    if not registry:
        print("  none registered")
    readable = {path for path, _ in entries}
    for path in registry:
        if path not in readable:
            print(f"  {path.name}: unreadable registry file")
    for entry in entries:
        path, data = entry
        started = time.perf_counter()
        session = manager.probe(entry)
        latency = (time.perf_counter() - started) * 1000
        if session is None:
            print(f"  {data['pid']}: stale entry, Maya is gone or refused it; removed {path.name}")
            continue
        live += 1
        scene = session.scene or "untitled"
        state = "busy" if session.busy else "idle"
        kind = "Maya without a window" if session.headless else "Maya"
        print(
            f"  {session.id}: {kind} {session.maya_version}, {scene}, {state}, "
            f"{session.clients} clients, ping {latency:.0f} ms"
        )
    return live


def print_refused(logs: Path, tail: int) -> int:
    records = read_records(logs / REFUSED_LOG)
    if not records:
        print(f"Nothing was refused: {logs / REFUSED_LOG} holds no record.")
        return 0
    shown = records[-tail:] if tail > 0 else records
    print(f"{logs / REFUSED_LOG} ({len(shown)} of {len(records)} records)")
    for record in shown:
        head = f"{record.get('t')} {record.get('client')} {record.get('kind')}"
        print(f"  {head} {record.get('command') or '-'}: {record.get('message')}")
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    logs = bmaya_home() / "logs"
    if args.stats:
        return print_stats(logs, args.days)
    if args.refused:
        return print_refused(logs, args.tail)
    if not str(args.session).isdigit() and args.session != "":
        print(f"error: --session takes a Maya pid, not {args.session!r}", file=sys.stderr)
        return 2
    session = int(args.session) if args.session != "" else None
    if args.crashes:
        found = [crash for crash in find_crashes(logs) if session in (None, crash.log.pid)]
        if not found:
            print(f"No crashed sessions in {logs}")
            return 0
        for crash in found:
            print(f"Session {crash.log.pid} crashed after {crash.last_time}")
            print(f"  journal {crash.log.path}")
            if crash.pending:
                print("  unfinished command:")
                for line in describe_pending(crash.pending):
                    print(f"    {line}")
            else:
                print("  no command was running")
            if crash.crash_tail:
                print(f"  crash log {crash.log.crash_path}:")
                for line in crash.crash_tail:
                    print(f"    {line}")
            print()
        return 0

    if session is None:
        available = session_logs(logs)
        log = available[-1] if available else None
    else:
        log = find_session_log(logs, session)
    if log is None:
        which = f"session {session}" if session is not None else "any session"
        print(f"No journal for {which} in {logs}")
        return 1
    records = [r for r in read_records(log.path) if r.get("event") not in CONNECTION_EVENTS]
    if args.code is not None:
        scripts = [
            r["params"]["code"]
            for r in records
            if r.get("command") == "execute_maya_code"
            and isinstance((r.get("params") or {}).get("code"), str)
        ]
        if not 1 <= args.code <= len(scripts):
            print(f"Session {log.pid} has {len(scripts)} exec scripts; --code 1 is the latest.")
            return 1
        print(scripts[-args.code])
        return 0
    shown = records[-args.tail :] if args.tail > 0 else records
    print(f"Session {log.pid}: {log.path} ({len(shown)} of {len(records)} records)")
    for record in shown:
        print(f"  {format_record(record)}")
    return 0
