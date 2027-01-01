import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import BridgeFactory
from fake_bridge import DROP, FakeBridge, free_port

from bmaya_cli import sessions
from bmaya_cli.client import BridgeConnectionError
from bmaya_cli.journal import append_record, ending
from bmaya_cli.processes import pid_alive
from bmaya_cli.sessions import SessionError, SessionManager, bmaya_home
from bmaya_cli.state import StateStore


def test_home_follows_environment(home: Path) -> None:
    assert bmaya_home() == home


def test_a_test_that_does_not_ask_for_a_home_still_gets_its_own() -> None:
    assert bmaya_home() != Path.home() / ".bmaya"


def test_no_sessions_tells_agent_to_start_maya(manager: SessionManager) -> None:
    with pytest.raises(SessionError, match="No Maya") as info:
        manager.resolve()
    assert "bmaya install" in str(info.value)


def test_single_session_is_used_automatically(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    bridge = make_bridge({"get_scene_info": lambda params: {"total": 3}})
    bridge.write_registry(home, 111)
    assert manager.resolve().id == "111"
    assert manager.call("get_scene_info", {}) == {"total": 3}


def test_several_sessions_require_a_choice(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    first = make_bridge(scene="C:/a/hero.ma")
    second = make_bridge(scene="D:\\b\\prop.ma", maya_version="2026")
    first.write_registry(home, 111)
    second.write_registry(home, 222)
    with pytest.raises(SessionError) as info:
        manager.call("get_scene_info", {})
    message = str(info.value)
    assert "111 (hero.ma, Maya 2027)" in message
    assert "222 (prop.ma, Maya 2026)" in message
    assert "bmaya use ID" in message


def test_use_session_wins_over_everything(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    first = make_bridge({"get_scene_info": lambda params: {"who": "a"}})
    second = make_bridge({"get_scene_info": lambda params: {"who": "b"}})
    first.write_registry(home, 111)
    second.write_registry(home, 222)
    manager.use_session("222")
    assert manager.call("get_scene_info", {}) == {"who": "b"}
    listing = manager.list_sessions()
    assert listing["current"] == "222"
    assert [s["current"] for s in listing["sessions"]] == [False, True]


def test_use_session_rejects_unknown_id(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    make_bridge().write_registry(home, 111)
    with pytest.raises(SessionError, match="No live session '999'. Available: 111"):
        manager.use_session("999")


def test_dead_registry_file_is_pruned(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    make_bridge().write_registry(home, 111)
    stale = FakeBridge(port=free_port()).write_registry(home, 222)
    assert [s.id for s in manager.discover()] == ["111"]
    assert not stale.exists()
    assert (home / "sessions" / "111.json").exists()


def test_busy_but_alive_session_is_kept(home: Path, make_bridge: BridgeFactory) -> None:
    manager = SessionManager(home, label="test-1", ping_timeout=0.3)
    bridge = make_bridge()
    bridge.silent = True
    path = bridge.write_registry(home, 111)
    sessions = manager.discover()
    assert [s.id for s in sessions] == ["111"]
    assert sessions[0].busy
    assert path.exists()


def test_unreadable_registry_file_is_ignored(manager: SessionManager, home: Path) -> None:
    sessions_dir = home / "sessions"
    sessions_dir.mkdir()
    broken = sessions_dir / "5.json"
    broken.write_text("{not json", encoding="utf-8")
    assert manager.discover() == []
    assert broken.exists()


def test_chosen_session_that_vanished_is_reported(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    bridge = make_bridge({"get_scene_info": lambda params: {}})
    bridge.write_registry(home, 111)
    manager.use_session("111")
    manager.call("get_scene_info", {})
    bridge.stop()
    with pytest.raises(SessionError, match="exited or crashed") as info:
        manager.call("get_scene_info", {})
    assert "get_scene_info" in str(info.value)
    assert manager.current is None


def test_session_dying_mid_call_names_command_and_journal(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    bridge = make_bridge()

    def crash(params: dict[str, Any]) -> dict[str, Any]:
        bridge.stop()
        return DROP

    bridge.handlers["execute_maya_code"] = crash
    path = bridge.write_registry(home, 4321)
    with pytest.raises(SessionError) as info:
        manager.call("execute_maya_code", {"code": "boom()"})
    message = str(info.value)
    assert "exited or crashed" in message
    assert "execute_maya_code" in message
    assert str(home / "logs" / "*-4321.log") in message
    assert "boom()" not in message
    assert not path.exists()


def test_lost_session_names_the_real_journal_and_crash_log(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    logs = home / "logs"
    logs.mkdir()
    (logs / "20261112-090000-4321.log").write_text("", encoding="utf-8")
    journal = logs / "20261112-100000-4321.log"
    journal.write_text("", encoding="utf-8")
    crash_log = logs / "20261112-100000-4321.crash.log"
    crash_log.write_text("Fatal Python error: Segmentation fault", encoding="utf-8")
    bridge = make_bridge({"get_scene_info": lambda params: {}})
    bridge.write_registry(home, 4321)
    manager.call("get_scene_info", {})
    bridge.stop()
    with pytest.raises(SessionError) as info:
        manager.call("get_scene_info", {})
    message = str(info.value)
    assert f"Its journal is {journal} and the crash log is {crash_log}." in message
    assert "last command sent to it was get_scene_info" in message


def test_connection_drop_with_live_maya_is_not_called_a_crash(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    bridge = make_bridge({"undo": lambda params: DROP})
    bridge.write_registry(home, 111)
    with pytest.raises(BridgeConnectionError, match="still running"):
        manager.call("undo", {"steps": 1})
    assert (home / "sessions" / "111.json").exists()


def stored(home: Path, override: str = "") -> SessionManager:
    return SessionManager(home, label="test-1", store=StateStore(home, "test-1"), override=override)


def test_chosen_session_is_remembered_by_the_next_process(
    home: Path, make_bridge: BridgeFactory
) -> None:
    first = make_bridge({"get_scene_info": lambda params: {"who": "a"}})
    second = make_bridge({"get_scene_info": lambda params: {"who": "b"}})
    first.write_registry(home, 111)
    second.write_registry(home, 222)
    stored(home).use_session("222")
    assert stored(home).call("get_scene_info", {}) == {"who": "b"}
    other = SessionManager(home, label="test-2", store=StateStore(home, "test-2"))
    with pytest.raises(SessionError, match="Several Maya sessions"):
        other.resolve()


def test_dying_maya_that_drops_a_ping_is_not_called_running(
    manager: SessionManager, home: Path, make_bridge: BridgeFactory
) -> None:
    bridge = make_bridge()
    dropped: list[str] = []

    def drop_and_end(params: dict[str, Any]) -> dict[str, Any]:
        dropped.append("ping")
        bridge.stop()
        return DROP

    def crash(params: dict[str, Any]) -> dict[str, Any]:
        bridge.handlers["ping"] = drop_and_end
        return DROP

    bridge.handlers["execute_maya_code"] = crash
    bridge.write_registry(home, 4321)
    with pytest.raises(SessionError, match="exited or crashed"):
        manager.call("execute_maya_code", {"code": "boom()"})
    assert dropped == ["ping"]


def test_session_flag_wins_for_one_command_only(home: Path, make_bridge: BridgeFactory) -> None:
    first = make_bridge({"get_scene_info": lambda params: {"who": "a"}})
    second = make_bridge({"get_scene_info": lambda params: {"who": "b"}})
    first.write_registry(home, 111)
    second.write_registry(home, 222)
    stored(home).use_session("111")
    assert stored(home, override="222").call("get_scene_info", {}) == {"who": "b"}
    assert stored(home).current == "111"
    with pytest.raises(SessionError, match="No live session '999'"):
        stored(home, override="999").resolve()


def test_lost_session_is_reported_once_across_processes(
    home: Path, make_bridge: BridgeFactory
) -> None:
    bridge = make_bridge({"get_scene_info": lambda params: {}})
    bridge.write_registry(home, 111)
    stored(home).call("get_scene_info", {})
    bridge.stop()
    with pytest.raises(SessionError, match="exited or crashed") as info:
        stored(home).resolve()
    assert "last command sent to it was get_scene_info" in str(info.value)
    assert "bmaya start" in str(info.value)
    with pytest.raises(SessionError, match="No Maya with the bmaya bridge"):
        stored(home).resolve()


def test_session_that_was_stopped_is_not_called_a_crash(
    home: Path, make_bridge: BridgeFactory
) -> None:
    logs = home / "logs"
    logs.mkdir()
    (logs / "20261112-100000-111.log").write_text(
        '{"event": "bridge_start"}\n{"event": "bridge_stop"}\n', encoding="utf-8"
    )
    bridge = make_bridge({"get_scene_info": lambda params: {}})
    bridge.write_registry(home, 111)
    stored(home).call("get_scene_info", {})
    bridge.stop()
    with pytest.raises(SessionError, match="was stopped or closed") as info:
        stored(home).resolve()
    assert "crashed" not in str(info.value)


def write_journal(home: Path, pid: int, *records: dict[str, Any]) -> Path:
    logs = home / "logs"
    logs.mkdir()
    path = logs / f"20261112-100000-{pid}.log"
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("scenes", "expected"),
    [
        (
            [("bridge_start", ""), ("scene_opened", "C:/a.ma"), ("scene_saved", "C:/b/c.ma")],
            "Its scene was C:/b/c.ma; `bmaya file open C:/b/c.ma` opens it",
        ),
        ([("bridge_start", "C:/my work/a.ma")], '`bmaya file open "C:/my work/a.ma"`'),
        ([("bridge_start", "C:/a.ma"), ("scene_new", "")], "Its scene was never saved"),
    ],
)
def test_lost_session_names_its_last_scene(
    home: Path, make_bridge: BridgeFactory, scenes: list[tuple[str, str]], expected: str
) -> None:
    write_journal(home, 111, *({"event": event, "scene": scene} for event, scene in scenes))
    bridge = make_bridge({"get_scene_info": lambda params: {}})
    bridge.write_registry(home, 111)
    stored(home).call("get_scene_info", {})
    bridge.stop()
    with pytest.raises(SessionError, match="exited or crashed") as info:
        stored(home).resolve()
    assert expected in str(info.value)


def test_interrupted_caller_waits_for_the_record_of_the_kill(
    home: Path, make_bridge: BridgeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_journal(home, 111, {"event": "bridge_start", "scene": ""})
    bridge = make_bridge()

    def killed(params: dict[str, Any]) -> dict[str, Any]:
        bridge.stop()
        return DROP

    def record_late(records: list[dict[str, Any]]) -> dict[str, Any] | None:
        looks.append(1)
        if len(looks) == 2:
            append_record(path, "killed", client="agent-b", command="undo")
        return ending(records)

    looks: list[int] = []
    monkeypatch.setattr(sessions, "ending", record_late)
    bridge.handlers["undo"] = killed
    bridge.write_registry(home, 111)
    with pytest.raises(SessionError, match="was ended by client 'agent-b'"):
        stored(home).call("undo", {})


def ago(minutes: float) -> str:
    return (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="milliseconds")


STUCK_PID = 222


def own_command_hangs() -> dict[str, Any]:
    return {"t": ago(1), "event": "start", "id": 1, "client": "test-1", "command": "views"}


@pytest.fixture
def ended(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    pids: list[int] = []

    def fake_end(pid: int, running_at: float, wait: float) -> bool:
        pids.append(pid)
        return pid != STUCK_PID

    monkeypatch.setattr(sessions, "end_process", fake_end)
    return pids


@pytest.mark.parametrize(
    ("client", "minutes", "finished", "force", "refused"),
    [
        ("agent-b", 9, True, False, "ran undo in this Maya"),
        ("agent-b", 9, True, True, ""),
        ("agent-b", 11, True, False, ""),
        ("agent-b", 60, False, False, "is running undo in this Maya"),
        ("test-1", 1, False, False, ""),
    ],
)
def test_kill_is_refused_while_another_client_works_there(
    home: Path,
    make_bridge: BridgeFactory,
    ended: list[int],
    client: str,
    minutes: float,
    finished: bool,
    force: bool,
    refused: str,
) -> None:
    records = [
        {"t": ago(90), "event": "bridge_start", "scene": ""},
        {"t": ago(minutes), "event": "start", "id": 1, "client": client, "command": "undo"},
    ]
    if finished:
        records += [{"t": ago(minutes), "event": "end", "id": 1}, own_command_hangs()]
    write_journal(home, 111, *records)
    bridge = make_bridge()
    bridge.headless = True
    bridge.write_registry(home, 111)
    if refused:
        with pytest.raises(SessionError, match=refused) as info:
            stored(home).kill(force, 1.0)
        assert "Client 'agent-b'" in str(info.value)
        assert ended == []
        return
    reply = stored(home).kill(force, 1.0)
    assert ended == [111]
    assert reply["interrupted"] == ("views" if finished else "undo")


@pytest.mark.parametrize("same_agent", [True, False])
def test_kill_takes_another_label_of_the_same_agent_session_for_the_caller(
    home: Path,
    make_bridge: BridgeFactory,
    ended: list[int],
    monkeypatch: pytest.MonkeyPatch,
    same_agent: bool,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "48d81738")
    agent = sessions.agent_session() if same_agent else "0ther"
    start = {"t": ago(1), "event": "start", "id": 1, "client": "second-name", "command": "undo"}
    write_journal(home, 111, {**start, "agent": agent})
    bridge = make_bridge()
    bridge.headless = True
    bridge.write_registry(home, 111)
    if same_agent:
        assert stored(home).kill(False, 1.0)["killed"] is True
        return
    with pytest.raises(SessionError, match="'second-name'"):
        stored(home).kill(False, 1.0)
    assert ended == []


def test_kill_of_an_idle_maya_is_left_to_stop(
    home: Path, make_bridge: BridgeFactory, ended: list[int]
) -> None:
    done = {"t": ago(1), "event": "end", "id": 1}
    write_journal(home, 111, {"event": "bridge_start"}, own_command_hangs(), done)
    bridge = make_bridge()
    bridge.headless = True
    bridge.write_registry(home, 111)
    with pytest.raises(SessionError, match="No command is running") as info:
        stored(home).kill(False, 1.0)
    assert "`bmaya stop`" in str(info.value)
    assert "`bmaya stop --kill --force`" in str(info.value)
    assert ended == []
    assert stored(home).kill(True, 1.0)["interrupted"] is None


def test_process_that_does_not_end_stays_a_session(
    home: Path, make_bridge: BridgeFactory, ended: list[int]
) -> None:
    journal = write_journal(home, STUCK_PID, {"event": "bridge_start"}, own_command_hangs())
    before = journal.read_bytes()
    bridge = make_bridge()
    bridge.headless = True
    registry = bridge.write_registry(home, STUCK_PID)
    stored(home).use_session(str(STUCK_PID))
    with pytest.raises(SessionError, match="still there after 1 seconds"):
        stored(home).kill(False, 1.0)
    assert ended == [STUCK_PID]
    assert journal.read_bytes() == before
    assert registry.exists()
    assert stored(home).current == str(STUCK_PID)


@pytest.fixture
def sleeper() -> Iterator[subprocess.Popen[bytes]]:
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    threading.Thread(target=process.wait, daemon=True).start()
    yield process
    process.kill()
    process.wait(5)


def test_kill_needs_no_answer_from_the_bridge(
    home: Path, make_bridge: BridgeFactory, sleeper: subprocess.Popen[bytes]
) -> None:
    bridge = make_bridge()
    bridge.headless = True
    bridge.silent = True
    write_journal(home, sleeper.pid, {"event": "bridge_start", "scene": ""}, own_command_hangs())
    now = datetime.now().isoformat(timespec="seconds")
    registry = bridge.write_registry(home, sleeper.pid, started=now)
    manager = SessionManager(home, label="test-1", ping_timeout=0.2)
    assert manager.kill(False, 5.0)["exited"] is True
    assert not pid_alive(sleeper.pid)
    assert not registry.exists()


def test_kill_leaves_a_process_that_only_reused_the_pid(
    home: Path, make_bridge: BridgeFactory, sleeper: subprocess.Popen[bytes]
) -> None:
    bridge = make_bridge()
    bridge.headless = True
    hour_ago = (datetime.now() - timedelta(hours=1)).isoformat(timespec="seconds")
    bridge.write_registry(home, sleeper.pid, started=hour_ago)
    with pytest.raises(SessionError, match="it is another program now"):
        stored(home).kill(True, 5.0)
    assert pid_alive(sleeper.pid)


def test_forgetting_a_session_clears_the_stored_choice(
    home: Path, make_bridge: BridgeFactory
) -> None:
    make_bridge().write_registry(home, 111)
    manager = stored(home)
    manager.use_session("111")
    manager.forget("111")
    assert stored(home).current is None


def test_reply_that_never_comes_says_not_to_resend(home: Path, make_bridge: BridgeFactory) -> None:
    bridge = make_bridge()
    bridge.write_registry(home, 111)
    manager = SessionManager(home, label="test-1", ping_timeout=0.3)
    session = manager.resolve()
    error = manager._explain_failure(session, BridgeConnectionError("late", timed_out=True))
    assert isinstance(error, BridgeConnectionError)
    assert error.timed_out
    assert "do not send it again" in str(error)
