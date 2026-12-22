from __future__ import annotations

from pathlib import Path

import pytest
from bmaya_bridge.errors import (
    AGENT_FILE,
    FALLBACK_HINT,
    MAX_ERROR_STDOUT,
    BridgeError,
    attach_stdout,
    error_payload,
    user_code_line,
)


def raise_from_agent_code(code: str) -> BaseException:
    try:
        exec(compile(code, AGENT_FILE, "exec"), {})
    except BaseException as exc:
        return exc
    raise AssertionError("code did not raise")


def test_bridge_error_keeps_message_and_hint() -> None:
    error = BridgeError("Nothing selected.", hint="Select a mesh first.")
    assert str(error) == "Nothing selected."
    assert error_payload(error) == {
        "type": "BridgeError",
        "message": "Nothing selected.",
        "hint": "Select a mesh first.",
    }


def test_line_of_innermost_agent_frame() -> None:
    code = "def inner():\n    return 1 / 0\n\ninner()\n"
    exc = raise_from_agent_code(code)
    assert user_code_line(exc) == 2
    payload = error_payload(exc)
    assert payload["type"] == "ZeroDivisionError"
    assert payload["hint"] == "The error is on line 2 of the submitted code."


def test_error_in_an_imported_module_names_its_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "tree_roots.py").write_text("def grow():\n    return [][1]\n")
    (tmp_path / "broken_roots.py").write_text("def grow(:\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    exc = raise_from_agent_code("import tree_roots\ntree_roots.grow()\n")
    hint = error_payload(exc)["hint"]
    assert hint.startswith("The error is on line 2 of the submitted code; it was raised in ")
    assert hint.endswith("tree_roots.py line 2."), hint
    broken = error_payload(raise_from_agent_code("import broken_roots\n"))
    assert broken["type"] == "SyntaxError"
    assert broken["hint"].endswith("broken_roots.py line 1."), broken


def test_syntax_error_in_the_submitted_code_names_only_its_line() -> None:
    payload = error_payload(raise_from_agent_code("x = 1\ndef f(:\n"))
    assert payload["type"] == "SyntaxError"
    assert payload["hint"] == "The error is on line 2 of the submitted code."


@pytest.mark.parametrize(
    ("code", "inner", "outer"),
    [
        ("a = 1\nexec('b = 2\\n\\n1 / 0')\n", 3, 2),
        ("exec('def f(:')\n", 1, 1),
        ("a = 1\neval('1 +')\n", 1, 2),
        ("ns = {}\nexec('def f():\\n    1 / 0', ns)\nns['f']()\n", 2, 3),
    ],
)
def test_error_in_text_run_by_exec_is_not_a_line_of_the_submitted_code(
    code: str, inner: int, outer: int
) -> None:
    assert error_payload(raise_from_agent_code(code))["hint"] == (
        f"The error is on line {inner} of text run by exec() or eval(), reached from line "
        f"{outer} of the submitted code. `bmaya exec -f FILE` runs a file and names its own lines."
    )


def test_exception_outside_agent_code_gets_fallback_hint() -> None:
    try:
        int("nope")
    except ValueError as exc:
        payload = error_payload(exc)
    assert payload["type"] == "ValueError"
    assert payload["hint"] == FALLBACK_HINT


def test_system_exit_in_agent_code_is_reported() -> None:
    exc = raise_from_agent_code("import sys\nsys.exit(3)\n")
    assert error_payload(exc)["type"] == "SystemExit"
    assert user_code_line(exc) == 2


def test_stdout_is_kept_and_clipped_from_the_start() -> None:
    exc = raise_from_agent_code("raise KeyError('k')\n")
    attach_stdout(exc, "a" * 10 + "b" * MAX_ERROR_STDOUT)
    payload = error_payload(exc)
    assert payload["type"] == "KeyError"
    assert payload["stdout"].endswith("b" * MAX_ERROR_STDOUT)
    assert payload["stdout"].startswith("[10 chars cut]")
    assert "stdout" not in error_payload(BridgeError("no output"))
