"""Runs a command on a Win32 desktop of its own, so that no window it opens is ever shown:

    python tests/maya/hidden_desktop.py .venv/Scripts/bmaya.exe start --gui

Its children inherit that desktop, which lives as long as one of them does. The output and the
exit code are the command's own. Point BMAYA_HOME and MAYA_APP_DIR at scratch folders first.
"""

import ctypes
import shutil
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

DESKTOP = "bmaya-checks"
GENERIC_ALL = 0x10000000
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x100
STD_HANDLES = (-10, -11, -12)
HANDLE_FLAG_INHERIT = 1
INFINITE = 0xFFFFFFFF


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def libraries() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    user32.CreateDesktopW.restype = wintypes.HANDLE

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(StartupInfo),
        ctypes.POINTER(ProcessInformation),
    ]
    return user32, kernel32


def run_hidden(command: list[str]) -> int:
    program = shutil.which(command[0])
    if program is None:
        raise FileNotFoundError(command[0])
    command = [str(Path(program).resolve()), *command[1:]]

    user32, kernel32 = libraries()
    if not user32.CreateDesktopW(DESKTOP, None, None, 0, GENERIC_ALL, None):
        raise ctypes.WinError(ctypes.get_last_error())

    startup = StartupInfo()
    startup.cb = ctypes.sizeof(StartupInfo)
    startup.lpDesktop = f"WinSta0\\{DESKTOP}"
    startup.dwFlags = STARTF_USESTDHANDLES
    handles = [kernel32.GetStdHandle(number & 0xFFFFFFFF) for number in STD_HANDLES]
    for handle in handles:
        kernel32.SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT)
    startup.hStdInput, startup.hStdOutput, startup.hStdError = handles

    process = ProcessInformation()
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    started = kernel32.CreateProcessW(
        None,
        line,
        None,
        None,
        True,
        CREATE_NO_WINDOW,
        None,
        None,
        ctypes.byref(startup),
        ctypes.byref(process),
    )
    if not started:
        raise ctypes.WinError(ctypes.get_last_error())

    kernel32.WaitForSingleObject(process.hProcess, INFINITE)
    code = wintypes.DWORD()
    kernel32.GetExitCodeProcess(process.hProcess, ctypes.byref(code))
    return code.value


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(run_hidden(sys.argv[1:]))
