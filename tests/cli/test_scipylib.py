import hashlib
import io
import os
import stat
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from urllib.error import URLError

import pytest
from bmaya_bridge import scipypath

from bmaya_cli import admin, scipylib
from bmaya_cli.cli import main
from bmaya_cli.launch import MayaInstall

PINNED = scipylib.PINNED["2027"]
DIST_INFO = f"scipy-{PINNED.version}.dist-info"
FILES = {
    "scipy/__init__.py": "\n",
    "scipy/_lib/array_api_compat/numpy/__init__.py": "\n",
    "scipy/spatial/_kdtree.pyd": "binary",
    "scipy.libs/libscipy_openblas.dll": "binary",
    f"{DIST_INFO}/METADATA": f"Name: scipy\nVersion: {PINNED.version}\n",
    f"{DIST_INFO}/LICENSE.txt": "BSD\n",
    "numpy/__init__.py": "raise AssertionError\n",
}


def archive(files: dict[str, str]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as writer:
        for name, text in files.items():
            writer.writestr(name, text)
    return data.getvalue()


def serve(monkeypatch: pytest.MonkeyPatch, data: bytes, sha256: str = "") -> list[str]:
    fetched: list[str] = []

    def fetch(url: str) -> bytes:
        fetched.append(url)
        return data

    wheel = replace(PINNED, sha256=sha256 or hashlib.sha256(data).hexdigest())
    monkeypatch.setitem(scipylib.PINNED, "2027", wheel)
    monkeypatch.setattr(scipylib, "download", fetch)
    return fetched


def use_maya(monkeypatch: pytest.MonkeyPatch, version: str | None) -> None:
    maya = None if version is None else MayaInstall(Path("bin"), version)
    monkeypatch.setattr(admin, "find_maya", lambda: maya)


@pytest.fixture(autouse=True)
def maya_2027(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    use_maya(monkeypatch, "2027")


@pytest.fixture
def app_dir(tmp_path: Path) -> Path:
    return tmp_path / "maya"


def run(command: str, app_dir: Path, capsys: pytest.CaptureFixture[str]) -> str:
    assert main([command, "--maya-app-dir", str(app_dir)]) == 0
    return capsys.readouterr().out


def folder_of(app_dir: Path) -> Path:
    return app_dir / "modules" / "bmaya_scipy" / "py313"


def test_the_folder_is_the_one_the_bridge_looks_in(app_dir: Path) -> None:
    looked = scipypath.scipy_folder(str(app_dir), (3, 13))
    assert scipylib.scipy_folder(app_dir, PINNED) == Path(os.path.normpath(looked))


def test_install_adds_scipy_without_numpy(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetched = serve(monkeypatch, archive(FILES))
    out = run("install", app_dir, capsys)
    folder = folder_of(app_dir)
    assert f"Installed scipy {PINNED.version}" in out
    assert fetched == [PINNED.url]
    assert sorted(path.name for path in folder.iterdir()) == ["scipy", DIST_INFO, "scipy.libs"]
    assert (folder / "scipy" / "_lib" / "array_api_compat" / "numpy" / "__init__.py").is_file()
    assert (folder / DIST_INFO / "LICENSE.txt").is_file()
    assert [path.name for path in folder.parent.iterdir()] == ["py313"]
    assert f"Wrap: ready, scipy {PINNED.version} in {folder}" in run("doctor", app_dir, capsys)


def test_a_second_install_downloads_nothing(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetched = serve(monkeypatch, archive(FILES))
    run("install", app_dir, capsys)
    assert "is already in" in run("install", app_dir, capsys)
    assert len(fetched) == 1


def test_a_wrong_checksum_installs_the_module_only(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    serve(monkeypatch, archive(FILES), sha256="0" * 64)
    out = run("install", app_dir, capsys)
    assert "checksum" in out
    assert "Run `bmaya install` again" in out
    assert (app_dir / "modules" / "bmaya.mod").is_file()
    assert not folder_of(app_dir).parent.exists()


def test_without_a_network_the_module_is_installed(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def offline(url: str) -> bytes:
        raise URLError("no route to host")

    monkeypatch.setattr(scipylib, "download", offline)
    out = run("install", app_dir, capsys)
    assert "no route to host" in out
    assert "Run `bmaya install` again" in out
    assert (app_dir / "modules" / "bmaya.mod").is_file()
    assert not folder_of(app_dir).parent.exists()
    assert "`bmaya install` adds it" in run("doctor", app_dir, capsys)


@pytest.mark.parametrize(
    ("version", "why"), [("2026", "none for Maya 2026"), (None, "no Maya installation")]
)
def test_an_unsupported_maya_gets_the_module_only(
    app_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    version: str | None,
    why: str,
) -> None:
    fetched = serve(monkeypatch, archive(FILES))
    use_maya(monkeypatch, version)
    out = run("install", app_dir, capsys)
    assert "`wrap`, `skin --bind`, `--fix` and `--fold` stay without scipy" in out
    assert why in out
    assert fetched == []
    assert (app_dir / "modules" / "bmaya.mod").is_file()
    main(["doctor", "--maya-app-dir", str(app_dir)])
    assert "Wrap: not supported" in capsys.readouterr().out


def test_outside_windows_nothing_is_downloaded(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetched = serve(monkeypatch, archive(FILES))
    monkeypatch.setattr(sys, "platform", "linux")
    assert "only on Windows" in run("install", app_dir, capsys)
    assert fetched == []


def old_scipy(app_dir: Path) -> Path:
    folder = folder_of(app_dir)
    (folder / "scipy-1.0.0.dist-info").mkdir(parents=True)
    (folder / "scipy-1.0.0.dist-info" / "METADATA").write_text("Version: 1.0.0\n", encoding="utf-8")
    (folder / "scipy").mkdir()
    (folder / "scipy" / "loaded.pyd").write_bytes(b"old")
    return folder


def files_of(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def test_another_version_is_replaced(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = old_scipy(app_dir)
    serve(monkeypatch, archive(FILES))
    assert "scipy 1.0.0 is installed" in run("doctor", app_dir, capsys)
    run("install", app_dir, capsys)
    assert scipylib.installed_version(folder) == PINNED.version
    assert not (folder / "scipy" / "loaded.pyd").exists()
    assert [path.name for path in folder.parent.iterdir()] == ["py313"]


def test_a_locked_folder_is_left_as_it_is(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = old_scipy(app_dir)
    before = files_of(folder)
    fetched = serve(monkeypatch, archive(FILES))
    locked = folder / "scipy" / "loaded.pyd"
    locked.chmod(stat.S_IREAD)
    try:
        out = run("install", app_dir, capsys)
        assert "a running Maya" in out
        assert "Run `bmaya install` again" in out
        assert fetched == []
        assert files_of(folder) == before
        assert [path.name for path in folder.parent.iterdir()] == ["py313"]

        assert main(["uninstall", "--maya-app-dir", str(app_dir)]) == 1
        assert "`bmaya stop`" in capsys.readouterr().err
        assert files_of(folder) == before
    finally:
        locked.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_a_swap_refused_by_the_system_leaves_no_staging_folder(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = old_scipy(app_dir)
    before = files_of(folder)
    serve(monkeypatch, archive(FILES))

    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "rename", refuse)
    assert "a running Maya" in run("install", app_dir, capsys)
    assert files_of(folder) == before
    assert [path.name for path in folder.parent.iterdir()] == ["py313"]


@pytest.mark.parametrize("name", ["scipy/../../evil.py", "/scipy/x.py", "scipy/..\\x", "C:/x"])
def test_an_unsafe_path_in_the_wheel_is_refused(
    app_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    serve(monkeypatch, archive(FILES | {name: "\n"}))
    assert "unsafe path" in run("install", app_dir, capsys)
    assert not folder_of(app_dir).parent.exists()


def test_uninstall_removes_only_our_folder(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    theirs = app_dir / "2027" / "scripts" / "site-packages" / "scipy" / "__init__.py"
    theirs.parent.mkdir(parents=True)
    theirs.write_text("theirs\n", encoding="utf-8")
    other = app_dir / "modules" / "other" / "tool.py"
    other.parent.mkdir(parents=True)
    other.write_text("other\n", encoding="utf-8")
    serve(monkeypatch, archive(FILES))
    run("install", app_dir, capsys)
    out = run("uninstall", app_dir, capsys)
    assert f"Removed {app_dir / 'modules' / 'bmaya.mod'}" in out
    assert f"Removed {app_dir / 'modules' / 'bmaya_scipy'}" in out
    assert not (app_dir / "modules" / "bmaya_scipy").exists()
    assert theirs.is_file()
    assert other.is_file()


@pytest.mark.parametrize("flag", ["--agents", "--gltf", "--draco"])
def test_other_installs_leave_scipy_alone(
    app_dir: Path, monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    fetched = serve(monkeypatch, archive(FILES))
    monkeypatch.setattr(admin, "install_gltf", lambda target, draco: 0)
    words = ["install", flag]
    if flag != "--agents":
        words += ["--maya-app-dir", str(app_dir)]
    assert main(words) == 0
    assert fetched == []
