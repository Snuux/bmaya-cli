"""Windows 11 saves power on a process without a window and runs it two to three times slower."""

from __future__ import annotations

import ctypes
import sys

PROCESS_POWER_THROTTLING = 4
EXECUTION_SPEED = 1


class Throttling(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_ulong),
        ("control", ctypes.c_ulong),
        ("state", ctypes.c_ulong),
    ]


def full_speed() -> None:
    """Asks Windows not to slow this process down; a system that cannot is left as it is."""
    if sys.platform != "win32":
        return
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    wanted = Throttling(version=1, control=EXECUTION_SPEED, state=0)
    kernel32.SetProcessInformation(
        ctypes.c_void_p(kernel32.GetCurrentProcess()),
        PROCESS_POWER_THROTTLING,
        ctypes.byref(wanted),
        ctypes.sizeof(wanted),
    )
