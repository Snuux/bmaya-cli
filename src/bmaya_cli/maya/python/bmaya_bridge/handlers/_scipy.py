"""Loads the parts of the bridge that need scipy, on use, with the way out when it is missing."""

from __future__ import annotations

import importlib

from maya import cmds

from bmaya_bridge import scipypath
from bmaya_bridge.errors import BridgeError


def load(modules: tuple[str, ...], command: str) -> None:
    scipypath.add_scipy(cmds.internalVar(userAppDir=True))
    try:
        for name in modules:
            importlib.import_module(f"bmaya_bridge.{name}")
    except ImportError as exc:
        if (exc.name or "").partition(".")[0] not in ("scipy", "numpy"):
            raise
        raise BridgeError(
            f"`{command}` needs scipy, and this Maya does not have it.",
            hint="Run `bmaya install`, then the same command again; Maya can stay open.",
        ) from exc
