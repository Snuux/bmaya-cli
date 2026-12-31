import re
import shutil
from pathlib import Path

import pytest

from bmaya_cli import agents
from bmaya_cli.cli import build_parser, main

SHARED = Path(".agents/skills/bmaya/SKILL.md")
CLAUDE = Path(".claude/skills/bmaya/SKILL.md")
CRAFT = Path(".agents/skills/bmaya-craft/SKILL.md")
CLAUDE_CRAFT = Path(".claude/skills/bmaya-craft/SKILL.md")


@pytest.fixture
def user(home: Path) -> Path:
    """A machine with Claude Code on it, and none of the other agents with their own folder."""
    user = home / "user"
    (user / ".claude").mkdir(parents=True)
    return user


def update_bmaya(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    newer = tmp_path / "newer"
    shutil.copytree(agents.PACKAGED, newer)
    text = agents.packaged_text(agents.TOOL) + "- One more rule.\n"
    (newer / agents.TOOL / "SKILL.md").write_text(text, encoding="utf-8")
    monkeypatch.setattr(agents, "PACKAGED", newer)
    return text


def test_both_skills_go_to_the_shared_folder_and_to_agents_found_here(user: Path) -> None:
    assert main(["install", "--agents"]) == 0
    for file in (SHARED, CLAUDE, CRAFT, CLAUDE_CRAFT):
        assert agents.state_of(user / file) == agents.CURRENT
    assert not (user / ".trae").exists()


def test_a_copy_keeps_its_front_matter_valid(user: Path) -> None:
    main(["install", "--agents"])
    _, front, body = (user / SHARED).read_text(encoding="utf-8").split("---\n", 2)
    assert front.startswith("name: bmaya\ndescription: ")
    assert '\nmetadata:\n  installed-by: bmaya install --agents\n  checksum: "' in front
    assert body == agents.packaged_text(agents.TOOL).split("---\n", 2)[2]


def test_claude_code_with_a_folder_of_its_own(user: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    moved = user / "elsewhere"
    moved.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(moved))
    main(["install", "--agents"])
    assert (moved / "skills" / "bmaya" / "SKILL.md").is_file()
    assert not (user / CLAUDE).exists()


def test_named_folders_get_the_skill_and_the_others_do_not(
    user: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = user / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    assert main(["install", "--agents", ".claude/skills"]) == 0
    assert agents.state_of(project / CLAUDE) == agents.CURRENT
    assert not (user / SHARED).exists()
    assert main(["uninstall", "--agents", ".claude/skills"]) == 0
    assert not (project / CLAUDE).exists()


def test_a_folder_that_holds_no_skills_is_refused(
    user: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["install", "--agents", str(user)]) == 2
    assert "takes skills folders" in capsys.readouterr().err
    assert main(["install", "--agents", "--gltf"]) == 2
    assert "goes alone" in capsys.readouterr().err


def test_a_plain_install_updates_the_copies_it_wrote(
    user: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plain = ["install", "--maya-app-dir", str(tmp_path / "maya")]
    main(plain)
    assert "`bmaya install --agents`" in capsys.readouterr().out
    assert not (user / SHARED).exists()

    main(["install", "--agents"])
    text = update_bmaya(monkeypatch, tmp_path)
    assert agents.state_of(user / CLAUDE) == agents.OUTDATED
    main(plain)
    assert (user / CLAUDE).read_text(encoding="utf-8") == agents.stamped(text)


def test_an_update_adds_the_craft_skill_beside_ours_only(
    user: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["install", "--agents"])
    (user / CRAFT).unlink()
    (user / CLAUDE_CRAFT).unlink()
    (user / CLAUDE).unlink()
    main(["install", "--maya-app-dir", str(tmp_path / "maya")])
    assert agents.state_of(user / CRAFT) == agents.CURRENT
    assert "Added the agent skill" in capsys.readouterr().out
    assert not (user / CLAUDE_CRAFT).exists()


def test_a_copy_changed_by_hand_is_never_lost(
    user: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["install", "--agents"])
    copy = user / SHARED
    mine = copy.read_text(encoding="utf-8") + "- My own rule.\n"
    copy.write_text(mine, encoding="utf-8")
    update_bmaya(monkeypatch, tmp_path)

    main(["install", "--maya-app-dir", str(tmp_path / "maya")])
    assert copy.read_text(encoding="utf-8") == mine
    capsys.readouterr()
    main(["uninstall", "--agents"])
    assert "changed by hand" in capsys.readouterr().out
    assert copy.read_text(encoding="utf-8") == mine

    main(["install", "--agents"])
    assert agents.state_of(copy) == agents.CURRENT
    assert copy.with_name("SKILL.md.old").read_text(encoding="utf-8") == mine
    copy.write_text("again", encoding="utf-8")
    main(["install", "--agents"])
    assert copy.with_name("SKILL.md.old").read_text(encoding="utf-8") == mine
    assert copy.with_name("SKILL.md.old2").read_text(encoding="utf-8") == "again"


def test_uninstall_leaves_other_skills_alone(
    user: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = user / ".agents" / "skills" / "other" / "SKILL.md"
    other.parent.mkdir(parents=True)
    other.write_text("other", encoding="utf-8")
    main(["install", "--agents"])
    assert main(["uninstall", "--agents"]) == 0
    assert not (user / SHARED).parent.exists()
    assert not (user / CRAFT).parent.exists()
    assert other.is_file()
    capsys.readouterr()
    assert main(["uninstall", "--agents"]) == 0
    assert "not installed for any agent" in capsys.readouterr().out


def test_doctor_names_the_state_of_every_copy(
    user: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    doctor = ["doctor", "--maya-app-dir", str(tmp_path / "maya")]
    main(["install", "--agents"])
    for file in (SHARED, CRAFT):
        (user / file).unlink()
    capsys.readouterr()
    main(doctor)
    out = capsys.readouterr().out
    assert out.count("bmaya: up to date") == out.count("bmaya-craft: up to date") == 1
    assert out.count("bmaya: not there") == out.count("bmaya-craft: not there") == 1


def test_the_skill_names_a_command_for_each_common_job_and_stays_short() -> None:
    text = agents.packaged_text(agents.TOOL)
    for command in (
        "bmaya skin NAME",
        "--bend",
        "--fix ZONE",
        "bmaya diff NAME --mark",
        "bmaya topo NAME",
        "bmaya file open PATH",
        "bmaya views NAME",
        "bmaya shot",
    ):
        assert command in text, command
    assert len(text.splitlines()) < 60


def test_every_command_in_the_craft_skill_is_real() -> None:
    text = agents.packaged_text(agents.CRAFT)
    calls = re.findall(r"`bmaya ([^`]+)`", text)
    assert len(calls) > 10
    for call in calls:
        assert build_parser().parse_args(call.split()), call
    assert len(text.splitlines()) < 80


def test_the_command_table_opens_the_manual(capsys: pytest.CaptureFixture[str]) -> None:
    """Agents read the first 40 lines of the manual and stop."""
    main(["guide"])
    lines = capsys.readouterr().out.splitlines()
    sections = [line for line in lines if line.startswith("## ")]
    assert sections[0] == "## Which command"
    table = [number for number, line in enumerate(lines, 1) if line.startswith("| ")]
    assert table[-1] <= 40
    for option in ("skin NAME --bend", "skin NAME --fix"):
        assert any(option in lines[number - 1] for number in table), option
