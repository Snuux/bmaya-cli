"""The modal dialog that holds a Maya with a window. Read from a socket thread while the main
thread may not be handling messages, so no call here may send a message to a window."""

from __future__ import annotations

import ctypes
import os
import sys
import traceback
from collections.abc import Sequence
from typing import NamedTuple

UNTITLED = "(no title)"
# Enabled beside a dialog without being one: the Output Window and tooltips.
NOT_DIALOGS = ("consolewindowclass", "tooltip")


class Window(NamedTuple):
    title: str
    class_name: str
    enabled: bool


def blocking_dialog() -> str:
    """Title of the modal dialog of this process, or "". Windows only."""
    if sys.platform != "win32":
        return ""
    try:
        return blocking_title(_visible_windows(os.getpid()))
    except Exception:
        traceback.print_exc()
        return ""


def blocking_title(windows: Sequence[Window]) -> str:
    """`windows` are the visible top-level windows of one process, topmost first. A modal
    dialog disables the others."""
    if all(window.enabled for window in windows):
        return ""

    dialogs = []
    for window in windows:
        class_name = window.class_name.lower()
        if window.enabled and not any(part in class_name for part in NOT_DIALOGS):
            dialogs.append(window)

    if not dialogs:
        return ""
    return next((window.title for window in dialogs if window.title), UNTITLED)


def _visible_windows(pid: int) -> list[Window]:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowEnabled.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    # Not GetWindowText: within one process it sends WM_GETTEXT and waits for the main thread.
    user32.InternalGetWindowText.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

    found: list[Window] = []

    def visit(window: int, _: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value != pid or not user32.IsWindowVisible(window):
            return True
        title = ctypes.create_unicode_buffer(256)
        user32.InternalGetWindowText(window, title, len(title))
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(window, class_name, len(class_name))
        enabled = bool(user32.IsWindowEnabled(window))
        found.append(Window(title.value, class_name.value, enabled))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found
