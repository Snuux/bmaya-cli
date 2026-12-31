from __future__ import annotations

import traceback
from typing import Any

FALLBACK_HINT = (
    "`bmaya logs --tail 2` prints the full traceback; a Maya with a window also has it in "
    "the Script Editor."
)

BRIDGE_ERROR = "BridgeError"
TIMEOUT = "Timeout"
UNAUTHORIZED = "Unauthorized"
UNKNOWN_COMMAND = "UnknownCommand"
BAD_REQUEST = "BadRequest"

# Any other error type is a Python exception name. bmaya_cli/commands.py keeps a copy of this
# set; a test checks that they match.
BRIDGE_ERROR_TYPES = frozenset({BRIDGE_ERROR, TIMEOUT, UNAUTHORIZED, UNKNOWN_COMMAND, BAD_REQUEST})

WAIT_HINT = (
    "It was not cancelled, so do not send it again. `bmaya wait` prints its result when it "
    "ends; it waits up to --wait seconds (default 100), so repeat it while it exits with code 3."
)
DIALOG_HINT = (
    "Ask the user to answer or close that dialog in Maya, then run `bmaya wait`. The command "
    "was not cancelled, so do not send it again."
)

# The file name `exec` compiles the submitted code under.
AGENT_FILE = "<agent>"
MAX_ERROR_STDOUT = 2000
_STDOUT_ATTR = "bmaya_stdout"


class BridgeError(Exception):
    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


def stop_dialog(dialog: str) -> BridgeError:
    return BridgeError(
        f"Maya waits for an answer to the dialog '{dialog}', so 'stop' was refused.",
        hint="Ask the user to answer or close that dialog, then run `bmaya stop` again.",
    )


def attach_stdout(exc: BaseException, stdout: str) -> None:
    if stdout:
        setattr(exc, _STDOUT_ATTR, stdout)


def user_code_line(exc: BaseException) -> int | None:
    """Line of the submitted code the error came from or passed through."""
    if isinstance(exc, SyntaxError) and exc.filename == AGENT_FILE:
        return exc.lineno
    line = None
    for frame in traceback.extract_tb(exc.__traceback__):
        if frame.filename == AGENT_FILE:
            line = frame.lineno
    return line


def exec_text_line(exc: BaseException) -> int | None:
    """Line of the error when it is in other text that exec() or eval() ran."""
    filename, line = _origin(exc)
    if filename == AGENT_FILE or not _is_pseudo_file(filename):
        return None
    return line


def raised_in(exc: BaseException) -> str:
    """File and line of an error that came from a real file, such as an imported module."""
    filename, line = _origin(exc)
    if not filename or _is_pseudo_file(filename):
        return ""
    return f"{filename} line {line}"


def _origin(exc: BaseException) -> tuple[str, int | None]:
    if isinstance(exc, SyntaxError) and exc.filename:
        return exc.filename, exc.lineno
    frames = traceback.extract_tb(exc.__traceback__)
    frames = [frame for frame in frames if not frame.filename.startswith("<frozen")]
    if not frames:
        return "", None
    return frames[-1].filename, frames[-1].lineno


def error_payload(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, BridgeError):
        payload = {"type": BRIDGE_ERROR, "message": exc.message, "hint": exc.hint}
    else:
        line = user_code_line(exc)
        if line is None:
            hint = FALLBACK_HINT
        else:
            hint = _line_hint(exc, line)
        payload = {"type": type(exc).__name__, "message": str(exc), "hint": hint}
    stdout = getattr(exc, _STDOUT_ATTR, "")
    if stdout:
        payload["stdout"] = clip_tail(stdout, MAX_ERROR_STDOUT)
    return payload


def _line_hint(exc: BaseException, line: int) -> str:
    inner = exec_text_line(exc)
    if inner is not None:
        return (
            f"The error is on line {inner} of text run by exec() or eval(), reached from line "
            f"{line} of the submitted code. `bmaya exec -f FILE` runs a file and names its own "
            "lines."
        )
    where = f"The error is on line {line} of the submitted code"
    outside = raised_in(exc)
    return f"{where}; it was raised in {outside}." if outside else f"{where}."


def clip_tail(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"[{len(text) - limit} chars cut] ...\n{text[-limit:]}"


def _is_pseudo_file(filename: str | None) -> bool:
    return bool(filename) and filename.startswith("<") and not filename.startswith("<frozen")
