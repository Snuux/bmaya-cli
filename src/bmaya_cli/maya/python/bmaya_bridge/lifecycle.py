from __future__ import annotations

import threading
from collections.abc import Callable

from bmaya_bridge.ownership import LaunchedWindow

REPLY_GRACE_SECONDS = 0.5

_exit: Callable[[], None] | None = None
_window: LaunchedWindow | None = None


def set_exit(callback: Callable[[], None] | None, window: LaunchedWindow | None = None) -> None:
    """Only a Maya that bmaya itself runs registers one: one without a window, and with `window`
    one that `bmaya start --gui` started. A Maya the user opened never does."""
    global _exit, _window
    _exit = callback
    _window = window


def can_exit() -> bool:
    return _exit is not None


def launched_window() -> LaunchedWindow | None:
    return _window


def request_exit() -> None:
    if _exit is not None:
        _exit()


def quit_window() -> None:
    """Ends a Maya with a window from inside the `stop` handler: a moment later, so that the
    reply leaves first."""
    threading.Timer(REPLY_GRACE_SECONDS, _quit_on_main_thread).start()


def _quit_on_main_thread() -> None:
    import maya.utils
    from maya import cmds

    # force: no question about unsaved changes, the handler has settled that.
    maya.utils.executeDeferred(cmds.quit, force=True)
