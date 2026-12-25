"""Where `bmaya install` puts scipy, the one package Maya lacks: for `wrap` and `skin --bind`."""

from __future__ import annotations

import os
import sys

FOLDER = "bmaya_scipy"


def python_tag(version: tuple[int, int]) -> str:
    major, minor = version
    return f"py{major}{minor}"


def scipy_folder(app_dir: str, version: tuple[int, int]) -> str:
    """The folder that goes on sys.path. It has no .mod file: only `wrap` adds it, so the rest
    of Maya never sees this scipy."""
    return os.path.join(app_dir, "modules", FOLDER, python_tag(version))


def add_scipy(app_dir: str) -> None:
    """Puts bmaya's scipy first on sys.path, unless this Maya has already loaded one."""
    folder = scipy_folder(app_dir, sys.version_info[:2])
    if "scipy" not in sys.modules and folder not in sys.path and os.path.isdir(folder):
        sys.path.insert(0, folder)
