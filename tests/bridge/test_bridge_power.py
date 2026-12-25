from __future__ import annotations

import ctypes
import sys

import pytest
from bmaya_bridge import headless, power


@pytest.mark.skipif(sys.platform != "win32", reason="power throttling is a Windows thing")
def test_windows_is_told_to_leave_the_speed_of_the_process_alone() -> None:
    power.full_speed()

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    found = power.Throttling(version=1)
    asked = kernel32.GetProcessInformation(
        ctypes.c_void_p(kernel32.GetCurrentProcess()),
        power.PROCESS_POWER_THROTTLING,
        ctypes.byref(found),
        ctypes.sizeof(found),
    )

    assert asked and found.control == power.EXECUTION_SPEED and found.state == 0


def test_a_windowless_maya_asks_for_it_before_it_loads_maya(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = []
    monkeypatch.setattr(power, "full_speed", lambda: asked.append(True))

    with pytest.raises(ModuleNotFoundError, match="maya"):
        headless.main([])

    assert asked
