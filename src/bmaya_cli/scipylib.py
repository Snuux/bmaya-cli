"""scipy for `bmaya wrap`, the one package Maya lacks: the pinned wheel, installed and removed.

It goes where `bmaya_bridge/scipypath.py` looks, with no .mod file, so only `wrap` sees it.
The wheel holds no numpy: Maya's own stays in use.
"""

from __future__ import annotations

import io
import shutil
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

from bmaya_cli.fetching import Fetch, checked, download, safe_member
from bmaya_cli.install import InstallError, refuse_link
from bmaya_cli.launch import MAYA_ENV, MayaInstall

FOLDER = "bmaya_scipy"
BINARIES = (".pyd", ".dll")


@dataclass(frozen=True)
class Wheel:
    version: str
    python: str
    url: str
    sha256: str


# By Maya version. Only what was run in that Maya is listed.
PINNED = {
    "2027": Wheel(
        version="1.18.1",
        python="py313",
        url="https://files.pythonhosted.org/packages/93/0e/"
        "e0348fbc0dbab65c114cf78957e7dfeb49f8e8b556b4d930cc12ff195e18/"
        "scipy-1.18.1-cp313-cp313-win_amd64.whl",
        sha256="559ed65f60c1af5a03f3912605a1b5114f522c7c32fb23c3376ae8f03219fe28",
    ),
}


def pinned_for(maya: MayaInstall | None) -> Wheel:
    if sys.platform != "win32":
        raise InstallError("bmaya installs it only on Windows.")
    if maya is None:
        raise InstallError(
            f"no Maya installation was found; set {MAYA_ENV} to its folder and run "
            "`bmaya install` again."
        )
    if maya.version not in PINNED:
        known = ", ".join(PINNED)
        found = maya.version or "of an unknown version"
        raise InstallError(f"bmaya has none for Maya {found}, only for {known}.")
    return PINNED[maya.version]


def scipy_folder(app_dir: Path, wheel: Wheel) -> Path:
    return app_dir / "modules" / FOLDER / wheel.python


def installed_version(folder: Path) -> str | None:
    for metadata in folder.glob("scipy-*.dist-info/METADATA"):
        for line in metadata.read_text(encoding="utf-8").splitlines():
            if line.startswith("Version: "):
                return line.removeprefix("Version: ")
    return None


def unpack(data: bytes, target: Path, version: str) -> None:
    kept = ("scipy", "scipy.libs", f"scipy-{version}.dist-info")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            inner = safe_member(info.filename, "scipy")
            if info.is_dir() or inner.parts[0] not in kept:
                continue
            destination = target.joinpath(*inner.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(info))
    if not (target / "scipy" / "__init__.py").is_file() or installed_version(target) != version:
        raise InstallError(f"The archive is not a wheel of scipy {version}.")


def refuse_in_use(folder: Path) -> None:
    """Raises PermissionError while a process has a library of this folder loaded. Removing such
    a folder would delete the .py files first and stop half way."""
    for path in folder.rglob("*"):
        if path.suffix in BINARIES:
            # Windows gives no write access to a library that is loaded.
            with open(path, "r+b"):
                pass


def install_scipy(app_dir: Path, wheel: Wheel, fetch: Fetch | None = None) -> Path:
    target = scipy_folder(app_dir, wheel)
    staging = target.with_name(target.name + ".new")
    old = target.with_name(target.name + ".old")
    refuse_link(target.parent)
    refuse_in_use(target)
    data = checked((fetch or download)(wheel.url), wheel.sha256, "scipy")
    for leftover in (staging, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    try:
        unpack(data, staging, wheel.version)
        if target.exists():
            target.rename(old)
        staging.rename(target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        if target.parent.is_dir() and not any(target.parent.iterdir()):
            target.parent.rmdir()
    shutil.rmtree(old, ignore_errors=True)
    return target


def uninstall_scipy(app_dir: Path) -> list[Path]:
    root = app_dir / "modules" / FOLDER
    refuse_link(root)
    if not root.is_dir():
        return []
    refuse_in_use(root)
    shutil.rmtree(root)
    return [root]
