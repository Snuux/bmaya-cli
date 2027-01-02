import json
import logging
import os
import re
import secrets
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from bmaya_cli.filelock import locked
from bmaya_cli.identity import agent_session
from bmaya_cli.install import PACKAGED, default_maya_app_dir, installed_version
from bmaya_cli.processes import pid_alive

logger = logging.getLogger(__name__)

HEADLESS = "headless"
GUI = "gui"
OFF = "off"
MODES = (HEADLESS, GUI, OFF)
MODE_ENV = "BMAYA_AUTOSTART"
MAYA_ENV = "BMAYA_MAYA"
# The bridge of a Maya started here writes this into its session file as `launch`;
# bmaya_bridge.registry has the same name.
LAUNCH_ENV = "BMAYA_LAUNCH"
# Tells a Maya with a window which `bmaya start --gui` started it: PID:AGENT:CLIENT, the pid of
# this process. bmaya_bridge.ownership reads it and compares the pid with its parent's.
LAUNCHED_BY_ENV = "BMAYA_LAUNCHED_BY"
# Without it a stray copy.py in the folder `bmaya` is called from replaces the standard module.
SAFE_PATH = {"PYTHONSAFEPATH": "1"}
LOCK_SECONDS = 30.0
SLOW_SECONDS = 180.0
STUCK_SECONDS = 3600.0
LOCK_NAME = "launch.lock"
RECORD_NAME = "launch.json"
LOGS_KEPT = 30
LAUNCH_LOG = re.compile(r"^launch-\d{8}-\d{6}(-[0-9a-f]+)?\.log$")
LAUNCHED_PID = re.compile(r"^bmaya started this Maya as pid (\d+)$", re.MULTILINE)
VERSION = re.compile(r"maya(\d{4}(?:\.\d+)?)$", re.IGNORECASE)


class LaunchError(Exception):
    def __init__(self, message: str, logged: str = "Maya could not be started") -> None:
        super().__init__(message)
        self.logged = logged


@dataclass(frozen=True)
class MayaInstall:
    bin_dir: Path
    version: str

    @property
    def mayapy(self) -> Path:
        return self.bin_dir / executable("mayapy")

    @property
    def maya(self) -> Path:
        return self.bin_dir / executable("maya")


@dataclass(frozen=True)
class Launch:
    pid: int
    mode: str
    log: Path
    token: str

    def alive(self) -> bool:
        return pid_alive(self.pid)

    def describe(self) -> str:
        return f"{self.mode}, pid {self.pid}"


def executable(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def autostart_mode() -> str:
    raw = os.environ.get(MODE_ENV, "").strip().lower()
    if not raw:
        return HEADLESS
    if raw in MODES:
        return raw
    logger.warning("%s=%r is not one of %s; autostart is off", MODE_ENV, raw, ", ".join(MODES))
    return OFF


def default_search_roots() -> list[Path]:
    if sys.platform == "win32":
        program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
        return [Path(program_files) / "Autodesk"]
    if sys.platform == "darwin":
        return [Path("/Applications/Autodesk")]
    return [Path("/usr/autodesk")]


def bin_dir_of(path: Path) -> Path | None:
    if path.is_file():
        path = path.parent
    for candidate in (path / "bin", path, path / "Maya.app" / "Contents" / "bin"):
        if (candidate / executable("mayapy")).is_file():
            return candidate
    return None


def version_of(bin_dir: Path) -> str:
    for part in reversed(bin_dir.parts):
        match = VERSION.match(part)
        if match:
            return match.group(1)
    return ""


def find_maya(search_roots: Iterable[Path] | None = None, override: str = "") -> MayaInstall | None:
    override = override or os.environ.get(MAYA_ENV, "").strip()
    if override:
        bin_dir = bin_dir_of(Path(override).expanduser())
        if bin_dir is None:
            return None
        return MayaInstall(bin_dir, version_of(bin_dir))
    found: list[MayaInstall] = []
    for root in search_roots if search_roots is not None else default_search_roots():
        if not root.is_dir():
            continue
        for folder in root.iterdir():
            match = VERSION.match(folder.name)
            bin_dir = bin_dir_of(folder) if match else None
            if match and bin_dir is not None:
                found.append(MayaInstall(bin_dir, match.group(1)))
    if not found:
        return None
    return max(found, key=lambda install: float(install.version))


class Launcher:
    def __init__(
        self,
        home: Path,
        mode: str = HEADLESS,
        search_roots: Iterable[Path] | None = None,
        maya_app_dir: Path | None = None,
        scene: str = "",
    ) -> None:
        self.home = home
        self.mode = mode
        self.scene = scene
        self._search_roots = None if search_roots is None else list(search_roots)
        self._maya_app_dir = maya_app_dir

    @property
    def record_path(self) -> Path:
        return self.home / RECORD_NAME

    @contextmanager
    def alone(self) -> Iterator[None]:
        """One command at a time decides whether a Maya has to be started, and writes the record
        of a launch or drops it."""
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            with locked(self.home / LOCK_NAME, LOCK_SECONDS):
                yield
        except TimeoutError as exc:
            raise LaunchError(
                f"Another bmaya command has been starting Maya for {LOCK_SECONDS:g} seconds and "
                "is not done. Run the command again in about 15 seconds.",
                logged="another command is starting Maya",
            ) from exc

    def start(self) -> Launch:
        """A Maya for commands that found none: a launch under way is joined, not doubled.
        Call it inside `alone()`, after a look at the running ones made in there too."""
        pending = self.pending()
        if pending is not None:
            return pending
        launch = self.spawn(self.command())
        record = {
            "pid": launch.pid,
            "mode": launch.mode,
            "log": str(launch.log),
            "token": launch.token,
        }
        self.record_path.write_text(json.dumps(record), encoding="utf-8")
        return launch

    def start_own(self, client: str) -> Launch:
        """One more Maya, for `bmaya start` of this client. It joins no launch and leaves no
        record, so two calls at once start two."""
        with self.alone():
            # Called only for its refusal next to a Maya that hangs while starting.
            self.pending()
        launched_by = f"{os.getpid()}:{agent_session()}:{client}" if self.mode == GUI else ""
        return self.spawn(self.command(), launched_by)

    def release(self, launch: Launch) -> None:
        """Drops the record once `launch` is over, unless it is another launch's."""
        # A record left behind is dropped by the next `pending`.
        with suppress(LaunchError), self.alone():
            recorded = self.recorded()
            if recorded is not None and recorded.token == launch.token:
                self.clear()

    def recorded(self) -> Launch | None:
        try:
            data = json.loads(self.record_path.read_text(encoding="utf-8"))
            log = Path(str(data["log"]))
            return Launch(int(data["pid"]), str(data["mode"]), log, str(data["token"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def pending(self) -> Launch | None:
        launch = self.recorded()
        if launch is None:
            return None
        age = time.time() - self.record_path.stat().st_mtime
        # A Maya that came up has its record still when the command that started it gave up
        # waiting.
        if not launch.alive() or age > STUCK_SECONDS or self.came_up(launch):
            self.clear()
            return None
        if age > SLOW_SECONDS:
            # Starting another Maya next to one that hangs, say on a license dialog, helps nobody.
            raise LaunchError(
                f"Maya ({launch.describe()}) was started {int(age // 60)} minutes ago and is "
                f"still running, but its bridge has not come up. Its output is in {launch.log}. "
                "Ask the user to check or close that Maya, then run the command again.",
                logged="the started Maya has no bridge",
            )
        return launch

    def came_up(self, launch: Launch) -> bool:
        """By the token: where `maya` is a wrapper script, the session belongs to another pid."""
        for entry in (self.home / "sessions").glob("*.json"):
            try:
                session = json.loads(entry.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if session.get("launch") == launch.token:
                return True
        return False

    def clear(self) -> None:
        try:
            self.record_path.unlink()
        except OSError:
            pass

    def command(self) -> list[str]:
        install = find_maya(self._search_roots)
        if install is None:
            raise LaunchError(
                "No Maya installation was found to start. "
                f"Set {MAYA_ENV} to the Maya install folder, or open Maya yourself.",
                logged="no Maya installation found",
            )
        if self.mode == GUI:
            app_dir = self._maya_app_dir or default_maya_app_dir()
            if installed_version(app_dir) is None:
                raise LaunchError(
                    "Maya with a window cannot be started with the bridge because the module is "
                    "not installed. Run `bmaya install` once, or start one without a window "
                    "(`bmaya start`).",
                    logged="the Maya module is not installed",
                )
            command = [str(install.maya)]
            if self.scene:
                command += ["-file", self.scene]
            return command
        return headless_command(install, self.scene)

    def spawn(self, command: list[str], launched_by: str = "") -> Launch:
        logs = self.home / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(8)
        # The token keeps two launches of one second out of one file.
        log = logs / f"launch-{time.strftime('%Y%m%d-%H%M%S')}-{token}.log"
        with open(log, "w", encoding="utf-8") as output:
            try:
                process = spawn_detached(command, output, bridge_env(token, launched_by))
            except OSError as exc:
                raise LaunchError(
                    f"Could not start Maya ({command[0]}): {exc}",
                    logged="Maya could not be started",
                ) from exc
            output.write(f"bmaya started this Maya as pid {process.pid}\n")
        prune_logs(logs)
        launch = Launch(process.pid, self.mode, log, token)
        logger.info("started Maya (%s): %s", launch.describe(), " ".join(command))
        return launch


def prune_logs(directory: Path, keep: int = LOGS_KEPT) -> None:
    """Keeps the newest `keep` launch logs and those of a Maya that still runs."""
    logs = sorted(path for path in directory.iterdir() if LAUNCH_LOG.match(path.name))
    for path in logs[:-keep]:
        launched = LAUNCHED_PID.search(path.read_text(encoding="utf-8", errors="replace"))
        if launched and pid_alive(int(launched.group(1))):
            continue
        try:
            path.unlink()
        except OSError:
            logger.info("could not delete %s", path)


def headless_command(install: MayaInstall, scene: str = "") -> list[str]:
    command = [str(install.mayapy), "-m", "bmaya_bridge.headless"]
    if scene:
        command += ["--scene", scene]
    return command


def bridge_env(token: str, launched_by: str = "") -> dict[str, str]:
    env = os.environ | SAFE_PATH
    bridge = str(PACKAGED / "python")
    inherited = env.get("PYTHONPATH")
    env["PYTHONPATH"] = bridge + os.pathsep + inherited if inherited else bridge
    env[LAUNCH_ENV] = token
    env.pop(LAUNCHED_BY_ENV, None)
    if launched_by:
        env[LAUNCHED_BY_ENV] = launched_by
    return env


def spawn_detached(
    command: list[str], output: IO[str], env: dict[str, str]
) -> "subprocess.Popen[bytes]":
    # Maya outlives this command. An inherited stdout or stderr would keep the caller's pipe
    # open, and the shell that ran `bmaya` would wait for Maya to exit.
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": output,
        "stderr": subprocess.STDOUT,
        "env": env,
    }
    if sys.platform != "win32":
        return subprocess.Popen(command, start_new_session=True, **options)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        # Outlive the calling process tree when its job object allows it.
        return subprocess.Popen(
            command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options
        )
    except OSError:
        return subprocess.Popen(command, creationflags=flags, **options)
