import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import IO

import pytest
from bmaya_bridge import registry
from conftest import BridgeFactory
from fake_bridge import FakeBridge

from bmaya_cli import launch, sessions
from bmaya_cli.install import install
from bmaya_cli.launch import Launch, Launcher, LaunchError, MayaInstall, find_maya
from bmaya_cli.sessions import MayaStarting, Session, SessionError, SessionManager
from bmaya_cli.state import StateStore


class FakeProcess:
    def __init__(self, pid: int) -> None:
        self.pid = pid


def make_install(root: Path, name: str) -> Path:
    bin_dir = root / name / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / launch.executable("mayapy")).write_text("", encoding="utf-8")
    (bin_dir / launch.executable("maya")).write_text("", encoding="utf-8")
    return bin_dir


@pytest.fixture
def no_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(launch.MAYA_ENV, raising=False)
    monkeypatch.delenv(launch.MODE_ENV, raising=False)


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    commands: list[list[str]] = []

    def fake_spawn(command: list[str], output: IO[str], env: dict[str, str]) -> FakeProcess:
        commands.append(command)
        return FakeProcess(os.getpid())

    monkeypatch.setattr(launch, "spawn_detached", fake_spawn)
    return commands


def test_newest_install_with_mayapy_wins(tmp_path: Path, no_override: None) -> None:
    make_install(tmp_path, "Maya2025")
    newest = make_install(tmp_path, "Maya2027")
    (tmp_path / "Maya2028").mkdir()
    make_install(tmp_path, "MayaUSD")
    found = find_maya([tmp_path, tmp_path / "missing"])
    assert found == MayaInstall(newest, "2027")
    assert found.mayapy.name == launch.executable("mayapy")


def test_no_install_found(tmp_path: Path, no_override: None) -> None:
    assert find_maya([tmp_path]) is None


def test_environment_points_at_an_install_or_its_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_install(tmp_path / "default", "Maya2027")
    custom = make_install(tmp_path / "custom", "maya2026")
    monkeypatch.setenv(launch.MAYA_ENV, str(custom.parent))
    assert find_maya([tmp_path / "default"]) == MayaInstall(custom, "2026")
    monkeypatch.setenv(launch.MAYA_ENV, str(custom / launch.executable("mayapy")))
    assert find_maya([tmp_path / "default"]) == MayaInstall(custom, "2026")
    monkeypatch.setenv(launch.MAYA_ENV, str(tmp_path / "nowhere"))
    assert find_maya([tmp_path / "default"]) is None


@pytest.mark.parametrize(
    ("raw", "mode"),
    [("", "headless"), ("GUI", "gui"), (" off ", "off"), ("headless", "headless"), ("yes", "off")],
)
def test_autostart_mode_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, raw: str, mode: str
) -> None:
    monkeypatch.setenv(launch.MODE_ENV, raw)
    assert launch.autostart_mode() == mode


def test_headless_launch_runs_the_bridge_in_mayapy(
    tmp_path: Path, no_override: None, spawned: list[list[str]]
) -> None:
    bin_dir = make_install(tmp_path / "apps", "Maya2027")
    launcher = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    started = launcher.start()
    assert started.pid == os.getpid()
    assert started.mode == "headless"
    assert spawned == [
        [
            str(bin_dir / launch.executable("mayapy")),
            "-m",
            "bmaya_bridge.headless",
        ]
    ]
    assert json.loads(launcher.record_path.read_text(encoding="utf-8"))["pid"] == os.getpid()


def test_second_launch_waits_for_the_first(
    tmp_path: Path, no_override: None, spawned: list[list[str]]
) -> None:
    make_install(tmp_path / "apps", "Maya2027")
    first = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    second = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    started = first.start()
    assert started.token
    assert second.start() == started
    assert len(spawned) == 1


def test_record_of_a_dead_launch_is_ignored(
    tmp_path: Path,
    no_override: None,
    spawned: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_install(tmp_path / "apps", "Maya2027")
    launcher = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    launcher.start()
    monkeypatch.setattr(launch, "pid_alive", lambda pid: False)
    assert launcher.pending() is None
    launcher.start()
    assert len(spawned) == 2


def test_maya_that_hangs_while_starting_is_not_started_twice(
    tmp_path: Path, no_override: None, spawned: list[list[str]]
) -> None:
    make_install(tmp_path / "apps", "Maya2027")
    launcher = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    launcher.start()
    old = time.time() - launch.SLOW_SECONDS - 120
    os.utime(launcher.record_path, (old, old))
    with pytest.raises(LaunchError, match="started 5 minutes ago .* has not come up"):
        launcher.start()
    assert len(spawned) == 1
    older = time.time() - launch.STUCK_SECONDS - 1
    os.utime(launcher.record_path, (older, older))
    launcher.start()
    assert len(spawned) == 2


def test_launch_token_has_one_name_on_both_sides() -> None:
    assert launch.LAUNCH_ENV == registry.LAUNCH_ENV


def test_bridge_path_is_first_on_the_child_python_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONPATH", "elsewhere")
    env = launch.bridge_env("t0ken")
    first, rest = env["PYTHONPATH"].split(os.pathsep, 1)
    assert (Path(first) / "bmaya_bridge" / "headless.py").is_file()
    assert rest == "elsewhere"
    assert env[launch.LAUNCH_ENV] == "t0ken"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="PYTHONSAFEPATH came with Python 3.11")
def test_modules_in_the_callers_folder_are_not_imported(tmp_path: Path) -> None:
    (tmp_path / "stray_module.py").write_text("", encoding="utf-8")
    command = [sys.executable, "-c", "import stray_module"]
    assert subprocess.run(command, cwd=tmp_path, check=False).returncode == 0
    done = subprocess.run(
        command, cwd=tmp_path, env=launch.bridge_env("t0ken"), capture_output=True, check=False
    )
    assert b"ModuleNotFoundError" in done.stderr


def test_only_start_with_a_window_says_who_started_it(
    tmp_path: Path, no_override: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    environments: list[dict[str, str]] = []

    def fake_spawn(command: list[str], output: IO[str], env: dict[str, str]) -> FakeProcess:
        environments.append(env)
        return FakeProcess(os.getpid())

    monkeypatch.setattr(launch, "spawn_detached", fake_spawn)
    monkeypatch.setenv(launch.LAUNCHED_BY_ENV, "1::inherited")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "48d81738")
    make_install(tmp_path / "apps", "Maya2027")
    install(tmp_path / "maya")
    roots = [tmp_path / "apps"]
    Launcher(tmp_path / "one", "gui", roots, tmp_path / "maya").start_own("claude-1")
    Launcher(tmp_path / "two", "gui", roots, tmp_path / "maya").start()
    Launcher(tmp_path / "three", "headless", roots).start_own("claude-1")

    starters = [env.get(launch.LAUNCHED_BY_ENV) for env in environments]
    assert starters == [f"{os.getpid()}:{launch.agent_session()}:claude-1", None, None]


def test_launch_without_an_install_explains(tmp_path: Path, no_override: None) -> None:
    launcher = Launcher(tmp_path / "home", search_roots=[tmp_path])
    with pytest.raises(LaunchError, match=launch.MAYA_ENV):
        launcher.start()
    assert not launcher.record_path.exists()


def test_gui_launch_needs_the_installed_module(
    tmp_path: Path, no_override: None, spawned: list[list[str]]
) -> None:
    bin_dir = make_install(tmp_path / "apps", "Maya2027")
    app_dir = tmp_path / "maya"
    launcher = Launcher(
        tmp_path / "home", "gui", search_roots=[tmp_path / "apps"], maya_app_dir=app_dir
    )
    with pytest.raises(LaunchError, match="bmaya install"):
        launcher.start()
    assert spawned == []
    install(app_dir)
    assert launcher.start().mode == "gui"
    assert spawned == [[str(bin_dir / launch.executable("maya"))]]


def test_start_can_open_a_scene(
    tmp_path: Path, no_override: None, spawned: list[list[str]]
) -> None:
    bin_dir = make_install(tmp_path / "apps", "Maya2027")
    app_dir = tmp_path / "maya"
    install(app_dir)
    roots = [tmp_path / "apps"]
    Launcher(tmp_path / "one", search_roots=roots, scene="C:/a.ma").start()
    Launcher(tmp_path / "two", "gui", roots, app_dir, scene="C:/a.ma").start()
    assert spawned[0][-2:] == ["--scene", "C:/a.ma"]
    assert spawned[1] == [str(bin_dir / launch.executable("maya")), "-file", "C:/a.ma"]


def test_record_is_dropped_once_the_started_maya_registered(
    tmp_path: Path, no_override: None, spawned: list[list[str]], make_bridge: BridgeFactory
) -> None:
    make_install(tmp_path / "apps", "Maya2027")
    launcher = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    started = launcher.start()
    make_bridge().write_registry(tmp_path / "home", 555, launch=started.token)
    old = time.time() - launch.SLOW_SECONDS - 120
    os.utime(launcher.record_path, (old, old))
    assert launcher.pending() is None
    assert not launcher.record_path.exists()
    launcher.start()
    assert len(spawned) == 2


def test_one_command_at_a_time_decides_about_a_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launch, "LOCK_SECONDS", 0.0)
    first = Launcher(tmp_path / "home")
    second = Launcher(tmp_path / "home")
    with first.alone(), pytest.raises(LaunchError, match="Another bmaya command"), second.alone():
        pass
    with second.alone():
        pass


def test_launch_under_way_is_not_taken_for_another_maya_that_came_up(
    tmp_path: Path, no_override: None, spawned: list[list[str]], make_bridge: BridgeFactory
) -> None:
    make_install(tmp_path / "apps", "Maya2027")
    launcher = Launcher(tmp_path / "home", search_roots=[tmp_path / "apps"])
    started = launcher.start()
    make_bridge().write_registry(tmp_path / "home", 999, launch="an0ther")
    assert launcher.pending() == started


class FakeLauncher:
    def __init__(self, pid: int = 0, error: str = "") -> None:
        self.pid = pid or os.getpid()
        self.mode = "headless"
        self.error = error
        self.token = "5hared"
        self.starts = 0
        self.released = 0
        self.bridge: FakeBridge | None = None
        self.home: Path | None = None

    def alone(self) -> AbstractContextManager[None]:
        return nullcontext()

    def start(self) -> Launch:
        return self.launched(self.token)

    def start_own(self, client: str) -> Launch:
        return self.launched("0wn")

    def launched(self, token: str) -> Launch:
        self.starts += 1
        if self.error:
            raise LaunchError(self.error)
        if self.bridge is not None and self.home is not None:
            self.bridge.write_registry(self.home, 555, launch=token)
        return Launch(self.pid, "headless", Path("launch.log"), token)

    def release(self, launch: Launch) -> None:
        self.released += 1


def manager_with(home: Path, launcher: FakeLauncher, wait: float = 0.6) -> SessionManager:
    return SessionManager(home, label="test-1", launcher=launcher, launch_wait=wait)  # type: ignore[arg-type]


def test_command_starts_maya_when_none_runs(home: Path, make_bridge: BridgeFactory) -> None:
    launcher = FakeLauncher()
    launcher.bridge = make_bridge({"get_scene_info": lambda params: {"total": 0}})
    launcher.home = home
    manager = manager_with(home, launcher)
    assert manager.call("get_scene_info", {}) == {"total": 0}
    assert manager.call("get_scene_info", {}) == {"total": 0}
    assert launcher.starts == 1
    assert launcher.released == 1


def test_slow_start_asks_to_call_again(home: Path) -> None:
    launcher = FakeLauncher()
    with pytest.raises(MayaStarting, match="starting .headless, pid .*Run the command again"):
        manager_with(home, launcher).resolve()


def test_maya_that_dies_while_starting_is_reported(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launch, "pid_alive", lambda pid: False)
    launcher = FakeLauncher(pid=4242)
    with pytest.raises(SessionError, match="exited before the bridge came up") as info:
        manager_with(home, launcher).resolve()
    assert "launch.log" in str(info.value)


def test_launch_error_reaches_the_agent(home: Path) -> None:
    launcher = FakeLauncher(error="No Maya installation was found.")
    with pytest.raises(SessionError, match="No Maya installation was found"):
        manager_with(home, launcher).resolve()


def test_listing_sessions_does_not_start_maya(home: Path) -> None:
    launcher = FakeLauncher()
    assert manager_with(home, launcher).list_sessions() == {"sessions": [], "current": None}
    assert launcher.starts == 0


def test_lost_session_is_reported_before_a_new_maya_starts(
    home: Path, make_bridge: BridgeFactory
) -> None:
    launcher = FakeLauncher()
    manager = manager_with(home, launcher, wait=0.1)
    bridge = make_bridge({"get_scene_info": lambda params: {"total": 0}})
    bridge.write_registry(home, 111)
    manager.call("get_scene_info", {})
    bridge.stop()
    with pytest.raises(SessionError, match="exited or crashed") as lost:
        manager.resolve()
    assert "starts a new empty one (headless)" in str(lost.value)
    assert launcher.starts == 0
    with pytest.raises(SessionError, match="starting"):
        manager.resolve()
    assert launcher.starts == 1


def test_start_adds_a_maya_next_to_a_running_one_and_makes_it_current(
    home: Path, make_bridge: BridgeFactory
) -> None:
    make_bridge().write_registry(home, 111)
    launcher = FakeLauncher()
    launcher.bridge = make_bridge({"get_scene_info": lambda params: {"who": "new"}})
    launcher.home = home
    store = StateStore(home, "test-1")
    manager = SessionManager(home, label="test-1", launcher=launcher, store=store)  # type: ignore[arg-type]
    assert manager.start(wait=2.0).id == "555"
    assert launcher.released == 1
    later = SessionManager(home, label="test-1", store=store)
    assert later.call("get_scene_info", {}) == {"who": "new"}


class FakeMayas:
    """Stands in for `spawn_detached`: every launch brings a bridge up, the first one last."""

    def __init__(self, home: Path, make_bridge: BridgeFactory, apps: Path) -> None:
        self.home = home
        self.make_bridge = make_bridge
        self.apps = apps
        self.commands: list[list[str]] = []
        self._lock = threading.Lock()

    def spawn(self, command: list[str], output: IO[str], env: dict[str, str]) -> FakeProcess:
        with self._lock:
            self.commands.append(command)
            order = len(self.commands)
        scene = command[-1] if "--scene" in command else ""
        bridge = self.make_bridge(scene=scene)
        pid = 7000 + order
        delay = 0.3 - 0.1 * order
        registered = {"launch": env[launch.LAUNCH_ENV]}
        threading.Timer(delay, bridge.write_registry, (self.home, pid), registered).start()
        return FakeProcess(pid)

    def manager(self, scene: str = "") -> SessionManager:
        launcher = Launcher(self.home, search_roots=[self.apps], scene=scene)
        return SessionManager(self.home, label="test-1", launcher=launcher, launch_wait=5.0)

    def start(self, scene: str) -> Session:
        return self.manager(scene).start(wait=5.0)

    def command(self) -> Session:
        return self.manager().resolve()


@pytest.fixture
def mayas(
    home: Path,
    tmp_path: Path,
    no_override: None,
    make_bridge: BridgeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> FakeMayas:
    make_install(tmp_path / "apps", "Maya2027")
    fake = FakeMayas(home, make_bridge, tmp_path / "apps")
    monkeypatch.setattr(launch, "spawn_detached", fake.spawn)
    monkeypatch.setattr(launch, "pid_alive", lambda pid: True)
    monkeypatch.setattr(sessions, "LAUNCH_POLL", 0.02)
    return fake


def test_two_starts_at_once_each_get_a_maya_of_their_own(mayas: FakeMayas) -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(mayas.start, ["C:/a.ma", "C:/b.ma"])

    assert len(mayas.commands) == 2
    assert first.id != second.id
    assert (first.scene, second.scene) == ("C:/a.ma", "C:/b.ma")


def test_two_commands_at_once_share_the_maya_one_of_them_started(mayas: FakeMayas) -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(mayas.command)
        second = pool.submit(mayas.command)

    assert len(mayas.commands) == 1
    assert first.result().id == second.result().id
    assert not Launcher(mayas.home).record_path.exists()


@pytest.mark.parametrize("released", [True, False])
def test_command_that_looked_too_early_takes_the_maya_that_came_up_since(
    mayas: FakeMayas, monkeypatch: pytest.MonkeyPatch, released: bool
) -> None:
    late = mayas.manager()
    look = late.discover
    first: list[Session] = []

    def look_then_fall_behind() -> list[Session]:
        seen = look()
        if not first:
            first.append(mayas.command())
        return seen

    monkeypatch.setattr(late, "discover", look_then_fall_behind)
    if not released:
        monkeypatch.setattr(Launcher, "release", lambda self, launch: None)

    assert late.resolve().id == first[0].id
    assert len(mayas.commands) == 1


def test_command_leaves_alone_the_maya_that_a_start_brings_up_first(mayas: FakeMayas) -> None:
    with ThreadPoolExecutor(max_workers=1) as pool:
        resolved = pool.submit(mayas.command)
        while not mayas.commands and not resolved.done():
            time.sleep(0.005)
        started = mayas.start("C:/a.ma")

    assert len(mayas.commands) == 2
    assert started.scene == "C:/a.ma"
    assert resolved.result().scene == ""
    assert not Launcher(mayas.home).record_path.exists()


def test_start_that_takes_too_long_asks_to_check_later(home: Path) -> None:
    manager = manager_with(home, FakeLauncher())
    with pytest.raises(MayaStarting, match="bmaya sessions"):
        manager.start(wait=0.2)


def test_sessions_report_clients_and_headless(home: Path, make_bridge: BridgeFactory) -> None:
    bridge = make_bridge()
    bridge.clients = 2
    bridge.write_registry(home, 111)
    manager = SessionManager(home, label="test-1")
    session = manager.list_sessions()["sessions"][0]
    assert session["clients"] == 2
    assert session["headless"] is False


def test_launch_keeps_the_newest_logs_and_those_of_a_running_maya(
    tmp_path: Path, no_override: None, spawned: list[list[str]]
) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    old = [logs / f"launch-20261101-1000{second:02}.log" for second in range(40)]
    for path in old:
        path.write_text("bmaya started this Maya as pid 0\n", encoding="utf-8")
    running = old[0]
    running.write_text(f"output\nbmaya started this Maya as pid {os.getpid()}\n", encoding="utf-8")
    foreign = [
        logs / name for name in ("20261101-090000-7.log", "launch-notes.log", "bootstrap-error.log")
    ]
    for path in foreign:
        path.write_text("", encoding="utf-8")

    make_install(tmp_path / "apps", "Maya2027")
    started = Launcher(tmp_path, search_roots=[tmp_path / "apps"]).start()

    assert started.log is not None
    kept = {running, *old[-(launch.LOGS_KEPT - 1) :], started.log, *foreign}
    assert set(logs.iterdir()) == kept
