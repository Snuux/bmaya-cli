import os
import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import ctypes

POLL_SECONDS = 0.1
# `ps` counts whole seconds, and so does the registry the caller compares with.
CREATED_SLACK_SECONDS = 2.0


class PidReused(Exception):
    pass


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        return _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def end_process(pid: int, running_at: float, wait: float) -> bool:
    """Ends the process that had this pid at `running_at` (epoch seconds) without asking it.
    True once it is gone, False when it is still there after `wait` seconds. A process created
    later only got the same pid: it is left alone and PidReused is raised."""
    if sys.platform == "win32":
        return _windows_end_process(pid, running_at, wait)
    created = _posix_created(pid)
    if created is None:
        return True
    _check_created(pid, created, running_at)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    deadline = time.monotonic() + wait
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
    return not pid_alive(pid)


def _check_created(pid: int, created: float, running_at: float) -> None:
    if created > running_at + CREATED_SLACK_SECONDS:
        raise PidReused(f"process {pid} was started later")


def _posix_created(pid: int) -> float | None:
    done = subprocess.run(["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True)
    elapsed = done.stdout.strip()
    if not elapsed:
        return None
    return time.time() - elapsed_seconds(elapsed)


def elapsed_seconds(etime: str) -> int:
    """Seconds in what `ps -o etime` prints: [[days-]hours:]minutes:seconds."""
    days, _, clock = etime.rpartition("-")
    seconds = 0
    for part in clock.split(":"):
        seconds = seconds * 60 + int(part)
    return int(days or 0) * 86400 + seconds


def _kernel32() -> "ctypes.WinDLL":
    # Imported here: it would add about 30 ms to every command.
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + 4 * [ctypes.POINTER(wintypes.FILETIME)]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel32


def _windows_pid_alive(pid: int) -> bool:
    # Never os.kill on Windows: any signal there terminates the process.
    import ctypes
    from ctypes import wintypes

    query_limited_information = 0x1000
    still_active = 259
    access_denied = 5
    kernel32 = _kernel32()

    handle = kernel32.OpenProcess(query_limited_information, False, pid)
    if not handle:
        return ctypes.get_last_error() == access_denied
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def _windows_end_process(pid: int, running_at: float, wait: float) -> bool:
    import ctypes

    terminate = 0x0001
    synchronize = 0x00100000
    query_limited_information = 0x1000
    no_such_process = 87
    wait_done = 0
    kernel32 = _kernel32()

    # One handle for the check and the end: while it is open the pid cannot be reused.
    access = terminate | synchronize | query_limited_information
    handle = kernel32.OpenProcess(access, False, pid)
    if not handle:
        if ctypes.get_last_error() == no_such_process:
            return True
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if kernel32.WaitForSingleObject(handle, 0) == wait_done:
            return True
        _check_created(pid, _windows_created(kernel32, handle), running_at)
        if not kernel32.TerminateProcess(handle, 1):
            error = ctypes.get_last_error()
            if kernel32.WaitForSingleObject(handle, 0) != wait_done:
                raise ctypes.WinError(error)
        return kernel32.WaitForSingleObject(handle, int(wait * 1000)) == wait_done
    finally:
        kernel32.CloseHandle(handle)


def _windows_created(kernel32: "ctypes.WinDLL", handle: int) -> float:
    import ctypes
    from ctypes import wintypes

    hundred_ns_per_second = 10_000_000
    seconds_from_1601_to_1970 = 11_644_473_600
    created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
    times = [ctypes.byref(each) for each in (created, exited, kernel, user)]
    if not kernel32.GetProcessTimes(handle, *times):
        raise ctypes.WinError(ctypes.get_last_error())
    ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
    return ticks / hundred_ns_per_second - seconds_from_1601_to_1970
